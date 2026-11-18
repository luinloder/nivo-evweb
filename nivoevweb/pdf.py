"""Lectura de los PDF que genera NIVO+ (preanestésico, protocolo y postanestésico).

El PDF se convierte en líneas tal como se ven en la página. Las celdas de una misma
línea se separan con SEP, y de ahí salen pares «Etiqueta: valor». La lógica es la
misma del lector de la app de residentes (`C:\\Proyectos\\RRHH\\app\\src\\lib\\residencias\\nivo.ts`),
pero acá se leen también los datos del paciente: los necesita EvWeb.

Un PDF puede traer un solo documento (la descarga de NIVO) o varios juntos (el
mail de «Exportar»). Cada página se clasifica por su encabezado.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field

import pymupdf as fitz  # PyMuPDF

SEP = '  |  '
HUECO_DE_CELDA = 12  # puntos: más que esto entre dos palabras = otra celda
ALTO_DE_LINEA = 3    # puntos: tolerancia vertical para la misma línea


def normalizar(texto: str) -> str:
    """Sin acentos ni mayúsculas, con espacios simples."""
    t = unicodedata.normalize('NFD', texto or '')
    t = ''.join(c for c in t if unicodedata.category(c) != 'Mn')
    return re.sub(r'\s+', ' ', t).strip().lower()


# --------------------------------------------------------------------------- líneas

def lineas_de_pagina(page) -> list[str]:
    words = page.get_text('words')  # x0, y0, x1, y1, texto, bloque, línea, n.º
    words.sort(key=lambda w: (round(w[1] / ALTO_DE_LINEA), w[0]))
    filas: list[list] = []
    for w in words:
        if filas and abs(filas[-1][0] - w[1]) < ALTO_DE_LINEA:
            filas[-1][1].append(w)
        else:
            filas.append([w[1], [w]])
    out = []
    for _, ws in filas:
        ws.sort(key=lambda w: w[0])
        celdas, actual, fin = [], [], None
        for w in ws:
            if fin is not None and w[0] - fin > HUECO_DE_CELDA:
                celdas.append(' '.join(actual))
                actual = []
            actual.append(w[4].replace('\u00ad', '-'))  # algunas fuentes devuelven el guion como «soft hyphen»
            fin = w[2]
        if actual:
            celdas.append(' '.join(actual))
        out.append(SEP.join(celdas))
    return out


def tipo_de_pagina(lineas: list[str]) -> str | None:
    """'protocolo', 'preanestesico' o 'post', según el encabezado de la página."""
    cabeza = normalizar(' '.join(lineas[:2]))
    if 'protocolo anestesico' in cabeza:
        return 'protocolo'
    if 'evaluacion pre' in cabeza or 'preanestesic' in cabeza:
        return 'preanestesico'
    if 'post' in cabeza or 'recuperacion' in cabeza:
        return 'post'
    return None


# --------------------------------------------------------------------------- documentos

@dataclass
class Documento:
    tipo: str                      # protocolo | preanestesico | post
    paginas: list[int]             # páginas del PDF de origen (base 0)
    campos: dict[str, str] = field(default_factory=dict)
    codigos: list[dict] = field(default_factory=list)
    matricula: str | None = None


def _celdas(linea: str) -> list[str]:
    return [c.strip() for c in linea.split(SEP) if c.strip()]


def _etiqueta_valor(celda: str):
    i = celda.find(':')
    if i <= 0:
        return None
    return normalizar(celda[:i]), celda[i + 1:].strip()


def _pares(lineas: list[str]) -> dict[str, str]:
    """Etiqueta normalizada -> valor. El primero gana."""
    out: dict[str, str] = {}
    for linea in lineas:
        cs = _celdas(linea)
        i = 0
        while i < len(cs):
            par = _etiqueta_valor(cs[i])
            if par:
                et, val = par
                # «Alergias:  |  No refiere»: el valor quedó en la celda siguiente.
                if not val and i + 1 < len(cs) and not _etiqueta_valor(cs[i + 1]):
                    i += 1
                    val = cs[i]
                if val and et not in out:
                    out[et] = val
            i += 1
    return out


# «12.01.03 - Amigdalectomía (C3) — 100 %»: así escribe NIVO cada práctica nomenclada.
PATRON_CODIGO = re.compile(
    r'^(?P<codigo>\d[\w.\-/]*)\s+[-\u2010\u2011\u2013\u2014]\s+(?P<descripcion>.+?)'
    r'(?:\s*\(C(?P<complejidad>\d+)\))?'
    r'(?:\s*[—–-]\s*(?P<porcentaje>\d+(?:[.,]\d+)?)\s*%)?\s*$'
)


def _codigos(lineas: list[str]) -> list[dict]:
    """Prácticas nomencladas: las líneas con forma de código después de un título con «nomencl»."""
    out, dentro, vistas = [], 0, set()
    for linea in lineas:
        norm = normalizar(linea)
        if 'nomencl' in norm:
            dentro = 15
            # El valor puede venir en la misma línea: «Nomenclador: 12.01 - …»
            resto = linea.split(':', 1)[1] if ':' in linea else ''
            candidatos = _celdas(resto)
        elif dentro:
            dentro -= 1
            candidatos = _celdas(linea)
        else:
            continue
        for c in candidatos:
            m = PATRON_CODIGO.match(c.strip())
            if m and m['codigo'] not in vistas:
                vistas.add(m['codigo'])
                out.append({
                    'codigo': m['codigo'],
                    'descripcion': m['descripcion'].strip(),
                    'complejidad': m['complejidad'],
                    'porcentaje': m['porcentaje'],
                })
    return out


def leer_pdf(ruta_o_bytes) -> list[Documento]:
    """Lee un PDF y devuelve sus documentos de NIVO, en orden. [] si no es de NIVO."""
    if isinstance(ruta_o_bytes, (bytes, bytearray)):
        doc = fitz.open(stream=bytes(ruta_o_bytes), filetype='pdf')
    else:
        doc = fitz.open(ruta_o_bytes)
    try:
        documentos: list[Documento] = []
        lineas_por_doc: list[list[str]] = []
        for page in doc:
            lineas = lineas_de_pagina(page)
            tipo = tipo_de_pagina(lineas)
            if tipo is None:
                if documentos:  # página de continuación sin encabezado
                    documentos[-1].paginas.append(page.number)
                    lineas_por_doc[-1].extend(lineas)
                continue
            norm = normalizar(' '.join(lineas))
            nueva = (
                not documentos
                or documentos[-1].tipo != tipo
                or re.search(r'pagina 1 de \d+', norm) is not None
            )
            if nueva:
                documentos.append(Documento(tipo=tipo, paginas=[page.number]))
                lineas_por_doc.append(list(lineas))
            else:
                documentos[-1].paginas.append(page.number)
                lineas_por_doc[-1].extend(lineas)
        for d, lineas in zip(documentos, lineas_por_doc):
            d.campos = _pares(lineas)
            d.codigos = _codigos(lineas)
            mat = d.campos.get('matriculas') or d.campos.get('matricula')
            d.matricula = re.sub(r'\D', '', mat) if mat else None
        return documentos
    finally:
        doc.close()


# --------------------------------------------------------------------------- caso

ORDEN = {'protocolo': 0, 'preanestesico': 1, 'post': 2}


def _hora(valor: str | None) -> str | None:
    m = re.search(r'(\d{1,2}):(\d{2})', valor or '')
    return f'{int(m[1]):02d}:{m[2]}' if m else None


def _fecha(valor: str | None) -> str | None:
    m = re.search(r'(\d{1,2})/(\d{1,2})/(\d{4})', valor or '')
    return f'{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}' if m else None


def _edad(valor: str | None):
    m = re.search(r'(\d+)\s*([a-zA-Záéíóú]*)', valor or '')
    if not m:
        return None, None
    u = normalizar(m[2])
    unidad = 'Meses' if u.startswith('mes') else 'Días' if u.startswith('dia') else 'Años'
    return int(m[1]), unidad


def datos_del_caso(documentos: list[Documento]) -> dict:
    """Junta los documentos de un caso: el protocolo manda y los otros completan."""
    docs = sorted(documentos, key=lambda d: ORDEN.get(d.tipo, 9))

    def campo(*etiquetas):
        for d in docs:
            for et in etiquetas:
                v = d.campos.get(et)
                if v:
                    return v
        return None

    edad, unidad = _edad(campo('edad'))
    codigos = next((d.codigos for d in docs if d.codigos), [])
    return {
        'fecha': _fecha(campo('fecha')),
        'institucion': campo('institucion'),
        'paciente': campo('paciente'),
        'documento': campo('documento'),
        'edad': edad,
        'edad_unidad': unidad,
        'genero': campo('genero'),
        'obra_social': campo('obra social'),
        'afiliado': campo('nro afiliado', 'nro de afiliado', 'nro. afiliado', 'afiliado'),
        'practica': campo('practica realizada', 'cirugia planeada'),
        'urgencia': campo('urgencia'),
        'cirujanos': campo('cirujanos', 'cirujano'),
        'anestesiologos': campo('anestesiologos'),
        'inicio_anestesia': _hora(campo('inicio de anestesia')),
        'fin_anestesia': _hora(campo('fin de anestesia')),
        'inicio_cirugia': _hora(campo('inicio de cirugia')),
        'fin_cirugia': _hora(campo('fin de cirugia')),
        'codigos': codigos,
        'matricula': next((d.matricula for d in docs if d.matricula), None),
    }


def clave_del_caso(datos: dict) -> str | None:
    """Mismo paciente y misma fecha = mismo caso. El número del nombre del archivo
    es la hora de la descarga y cambia entre el preanestésico y el protocolo."""
    doc = re.sub(r'[^0-9A-Za-z]', '', datos.get('documento') or '').upper()
    if not doc:  # sin documento: una huella del nombre, para no llevar el nombre en el id
        nombre = normalizar(datos.get('paciente') or '').replace(' ', '')
        doc = 'N' + hashlib.sha256(nombre.encode('utf-8')).hexdigest()[:10] if nombre else ''
    fecha = datos.get('fecha')
    if not doc or not fecha:
        return None
    return f'{fecha}_{doc}'
