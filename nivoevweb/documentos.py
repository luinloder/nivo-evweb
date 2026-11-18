"""Los documentos que no salen de NIVO: el protocolo quirúrgico (PQ) y el SISAO de OSEP.

Llegan por Telegram como foto, imagen o PDF. El robot:
1. los pasa a PDF (así se suben a EvWeb);
2. lee el texto: con el OCR del sistema, sin instalar nada (Windows: `ocr.ps1`; macOS: el Vision de Apple,
   `ocr_mac.js`), o la capa de texto del PDF;
3. reconoce qué es («SISTEMA DE SALUD OSEP - SISAO» o «PROTOCOLO QUIRÚRGICO») y, del SISAO,
   el número de autorización (el «N° 0000007…» de arriba a la izquierda);
4. busca de qué caso es, cruzando DNI, afiliado, nombre y fecha con los casos que tiene.

Si no está seguro de qué es o de qué caso es, pregunta en Telegram.
"""
from __future__ import annotations

import datetime as dt
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pymupdf as fitz

from . import pdf as nivo

PS1 = Path(__file__).with_name('ocr.ps1')
JXA = Path(__file__).with_name('ocr_mac.js')  # macOS: Vision por JavaScript for Automation (osascript)


def orden_ocr(ruta: Path) -> list[str] | None:
    """El comando de OCR del sistema; None si no hay (ni Windows ni macOS)."""
    if sys.platform == 'darwin':
        return ['osascript', '-l', 'JavaScript', str(JXA), str(ruta)]
    if sys.platform == 'win32':
        return ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(PS1), str(ruta)]
    return None
TIPOS = {'quirurgico': 'Protocolo quirúrgico', 'sisao': 'SISAO'}


class SinTexto(Exception):
    pass


# ------------------------------------------------------------------ a PDF y a texto
def es_imagen(datos: bytes) -> bool:
    return datos[:3] == b'\xff\xd8\xff' or datos[:8] == b'\x89PNG\r\n\x1a\n'


def a_pdf(datos: bytes) -> bytes:
    """Una imagen (JPG o PNG) pasa a un PDF de una página; un PDF queda como está."""
    if datos[:5] == b'%PDF-':
        return datos
    with fitz.open(stream=datos) as img:
        return img.convert_to_pdf()


def ocr_imagen(datos: bytes) -> str:
    """Texto de una imagen con el OCR del sistema. Lanza SinTexto si no se puede."""
    with tempfile.TemporaryDirectory() as tmp:
        ruta = Path(tmp) / ('foto.png' if datos[:4] == b'\x89PNG' else 'foto.jpg')
        ruta.write_bytes(datos)
        orden = orden_ocr(ruta)
        if not orden:
            raise SinTexto('no hay OCR en este sistema')
        try:
            r = subprocess.run(orden, capture_output=True, timeout=120)
        except Exception as ex:
            raise SinTexto(type(ex).__name__) from None
    texto = r.stdout.decode('utf-8', 'replace')
    if r.returncode != 0 or not texto.strip():
        raise SinTexto(f'OCR devolvió {r.returncode}')
    return texto


def texto_de(datos: bytes) -> str:
    """Texto de una imagen o de un PDF (capa de texto; si no tiene, OCR de la primera página)."""
    if not datos[:5] == b'%PDF-':
        return ocr_imagen(datos)
    with fitz.open(stream=datos, filetype='pdf') as doc:
        texto = '\n'.join(p.get_text() for p in doc)
        if len(texto.strip()) > 40:
            return texto
        png = doc[0].get_pixmap(dpi=200).tobytes('png')
    return ocr_imagen(png)


# ------------------------------------------------------------------ qué es y qué dice
def analizar(texto: str) -> dict:
    plano = ' '.join(texto.split())
    tipo = None
    if re.search(r'S\s*I\s*S\s*A\s*O', plano) or re.search(r'ORDEN\s+DE\s+INTERNACI', plano, re.I):
        tipo = 'sisao'
    elif re.search(r'PROTOCOLO\s+QUIR', plano, re.I):
        tipo = 'quirurgico'
    autorizacion = None
    if tipo == 'sisao':
        # «N° 000000703786»: el OCR suele leer «N°» como «NO».
        m = re.search(r'\bN\s*[°ºOo0]?\s*[:.]?\s*(\d{9,14})\b', plano)
        if m:
            autorizacion = m.group(1)
    fechas = set()
    for d, m_, a in re.findall(r'\b(\d{2})[-/.](\d{2})[-/.](20\d{2})\b', plano):
        try:
            fechas.add(dt.date(int(a), int(m_), int(d)).isoformat())
        except ValueError:
            pass
    numeros = set(re.findall(r'\d{6,14}', re.sub(r'(?<=\d)[.\s](?=\d{3}\b)', '', plano)))
    return {'tipo': tipo, 'autorizacion': autorizacion, 'fechas': fechas, 'numeros': numeros,
            'palabras': set(nivo.normalizar(plano).split())}


# ------------------------------------------------------------------ de qué caso es
def _digitos(s: str | None) -> str:
    return re.sub(r'\D', '', s or '')


def puntaje(caso_vista: dict, a: dict) -> float:
    """Qué tanto se parece el documento a un caso. DNI o afiliado: casi seguro; nombre y
    fecha suman."""
    p = 0.0
    dni = _digitos(caso_vista.get('documento'))
    if len(dni) >= 7 and any(dni in n for n in a['numeros']):
        p += 3
    afil = _digitos(caso_vista.get('afiliado'))
    if len(afil) >= 6 and any(afil in n or (len(n) >= 6 and n in afil) for n in a['numeros']):
        p += 2
    nombre = [w for w in nivo.normalizar((caso_vista.get('paciente') or '').replace(',', ' ')).split() if len(w) > 2]
    if nombre:
        p += 2 * sum(w in a['palabras'] for w in nombre) / len(nombre)
    if caso_vista.get('fecha') in a['fechas']:
        p += 1
    return p


def puntaje_evweb(intervencion: dict, a: dict) -> float:
    """Para una intervención cargada a mano en EvWeb sólo se sabe el primer apellido y la fecha."""
    p = 0.0
    if intervencion.get('apellido') and intervencion['apellido'] in a['palabras']:
        p += 3
    try:
        if dt.datetime.strptime(intervencion.get('fecha') or '', '%d/%m/%Y').date().isoformat() in a['fechas']:
            p += 1
    except ValueError:
        pass
    return p


def elegir_caso(candidatos: list[tuple[float, str]]) -> str | None:
    """El caso, si hay uno claramente mejor; si no, None (se pregunta)."""
    if not candidatos:
        return None
    candidatos = sorted(candidatos, reverse=True)
    mejor = candidatos[0]
    segundo = candidatos[1][0] if len(candidatos) > 1 else 0
    return mejor[1] if mejor[0] >= 3 and mejor[0] - segundo >= 1.5 else None
