"""Los casos que llegan de NIVO y su estado, guardados en un JSON local.

Un caso nace con un **protocolo**: es lo que se factura. El preanestésico (que puede
ser de otro día) y el postanestésico se le pegan si son del mismo paciente y caen en
una ventana de fechas. Si llegan antes que el protocolo, esperan en «sueltos».

Estados: nuevo (o listo, de la versión anterior) -> cargado (guardado en EvWeb, sin enviar)
-> enviado (Arturo lo envió a la asociación cuando tuvo toda la documentación) | ignorado.
Además de los documentos de NIVO, un caso junta el protocolo quirúrgico y el SISAO que
llegan por Telegram (`documentos.py`).

Las **equivalencias** (obra social, sanatorio, matrícula y práctica de NIVO -> opción de
EvWeb) se aprenden de lo que Arturo elige la primera vez en la extensión.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path

import pymupdf as fitz

from . import pdf as nivo

VENTANA_PRE_DIAS = 7   # el preanestésico puede ser hasta 7 días antes
VENTANA_POST_DIAS = 1  # el post, el mismo día o el siguiente
ORDEN_DOC = {'preanestesico': 0, 'protocolo': 1, 'post': 2, 'quirurgico': 3, 'sisao': 4}
# Regla de Arturo (18/11/2026): «Si se carga preanestésico deberiamos cargar automáticamente el código de EV».
# La EV (evaluación anestesiológica, «EV» en EvWeb, al 100 %) va si y sólo si el caso trae el preanestésico; por
# eso no se aprende con las demás prácticas (si no, aparecería en un caso sin preanestésico).
CODIGO_EV = 'EV'
ESTADOS_CON_PDF = ('nuevo', 'listo', 'cargado')  # cargado = en EvWeb sin enviar: todavía se suben documentos
TIPOS_EQUIVALENCIA = ('obra_social', 'sanatorio', 'matricula', 'practica')
MAX_FALLOS_DETALLE = 3  # veces que se pide el detalle de un débito que no se puede leer o verificar

CAMPOS_CORREGIBLES = {
    'autorizacion': 'N.º de autorización',
    'afiliado': 'N.º de afiliado',
    'documento': 'Documento',
    'obra_social': 'Obra social',
    'codigos': 'Códigos',
    'cirujanos': 'Cirujano',
    'inicio_anestesia': 'Inicio de anestesia',
    'fin_anestesia': 'Fin de anestesia',
    'nota': 'Nota',
}


def corto(cid: str) -> str:
    """Id opaco del caso para los botones de Telegram: el id real lleva el DNI."""
    return hashlib.sha256(cid.encode('utf-8')).hexdigest()[:12]


def ahora() -> str:
    return dt.datetime.now().isoformat(timespec='seconds')


def sha256(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def _doc_id(documento: str | None) -> str:
    return re.sub(r'[^0-9A-Za-z]', '', documento or '').upper()


def clave_texto(s: str | None) -> str:
    """Clave de equivalencia: sin acentos, mayúsculas ni signos."""
    return re.sub(r'[^0-9a-z]+', ' ', nivo.normalizar(s or '')).strip()


def clave_codigo(s: str | None) -> str:
    """«12.01.03» y «120103» son el mismo código."""
    return re.sub(r'[^0-9A-Za-z]', '', s or '').upper()


def _fecha(s: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


class Almacen:
    def __init__(self, carpeta: Path):
        self.carpeta = Path(carpeta)
        self.carpeta.mkdir(parents=True, exist_ok=True)
        (self.carpeta / 'pdfs').mkdir(exist_ok=True)
        self.ruta = self.carpeta / 'estado.json'
        if self.ruta.exists():
            self.e = json.loads(self.ruta.read_text(encoding='utf-8'))
        else:
            self.e = {}
        for k, v in {'casos': {}, 'sueltos': [], 'procesados': {}, 'telegram': {}, 'config': {},
                     'equivalencias': {}}.items():
            self.e.setdefault(k, v)

    # ----------------------------------------------------------------- persistencia
    def guardar(self):
        self.rev = getattr(self, 'rev', 0) + 1  # cada cambio guardado: el puente recalcula lo que tenga en caché
        tmp = self.ruta.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.e, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.ruta)

    @property
    def casos(self) -> dict:
        return self.e['casos']

    def por_corto(self, c: str) -> str | None:
        return next((cid for cid in self.casos if corto(cid) == c), None)

    def ya_procesado(self, huella: str) -> bool:
        return huella in self.e['procesados']

    # ----------------------------------------------------------------- ingreso
    def ingresar_pdf(self, datos: bytes, nombre: str, origen: str) -> list[str]:
        """Lee un PDF y lo reparte en casos. Devuelve los ids de los casos que cambiaron.

        Un PDF que no es de NIVO queda registrado como procesado (para no releerlo) y no
        genera nada.
        """
        huella = sha256(datos)
        if self.ya_procesado(huella):
            return []
        documentos = nivo.leer_pdf(datos)
        self.e['procesados'][huella] = {
            'nombre_tipo': re.sub(r'-.*', '', nombre)[:40],  # sólo el prefijo: el resto es el paciente
            'origen': origen,
            'cuando': ahora(),
            'nivo': bool(documentos),
            'documentos': [d.tipo for d in documentos],
        }
        if not documentos:
            self.guardar()
            return []
        archivo = self.carpeta / 'pdfs' / f'{huella}.pdf'
        if not archivo.exists():
            archivo.write_bytes(datos)

        cambiados: list[str] = []
        for d in documentos:
            datos_doc = nivo.datos_del_caso([d])
            entrada = {
                'tipo': d.tipo,
                'archivo': archivo.name,
                'paginas': d.paginas,
                'origen': origen,
                'recibido': ahora(),
                'datos': datos_doc,
            }
            if d.tipo == 'protocolo':
                cid = nivo.clave_del_caso(datos_doc)
                if not cid:
                    continue
                caso = self.casos.get(cid)
                if caso is None:
                    caso = self.casos[cid] = {
                        'id': cid, 'estado': 'nuevo', 'datos': datos_doc, 'correcciones': {},
                        'documentos': [], 'mensaje_id': None, 'creado': ahora(),
                    }
                else:
                    caso['datos'] = datos_doc  # un protocolo nuevo del mismo caso lo reemplaza
                caso['documentos'] = [x for x in caso['documentos'] if x['tipo'] != 'protocolo'] + [entrada]
                caso['actualizado'] = ahora()
                self._adoptar_sueltos(caso)
                cambiados.append(cid)
            else:
                if not any(v for k, v in datos_doc.items() if k != 'codigos'):
                    continue  # no trae ningún dato: no es un documento de NIVO de verdad
                cid = self._caso_para(entrada)
                if cid:
                    caso = self.casos[cid]
                    caso['documentos'] = [x for x in caso['documentos'] if x['tipo'] != d.tipo] + [entrada]
                    caso['actualizado'] = ahora()
                    cambiados.append(cid)
                else:
                    self.e['sueltos'].append(entrada)
        self.guardar()
        return list(dict.fromkeys(cambiados))

    def _encaja(self, caso: dict, entrada: dict) -> bool:
        if _doc_id(caso['datos'].get('documento')) != _doc_id(entrada['datos'].get('documento')):
            return False
        f_caso, f_doc = _fecha(caso['datos'].get('fecha')), _fecha(entrada['datos'].get('fecha'))
        if not f_caso or not f_doc:
            return False
        dias = (f_caso - f_doc).days
        if entrada['tipo'] == 'preanestesico':
            return 0 <= dias <= VENTANA_PRE_DIAS
        return -VENTANA_POST_DIAS <= dias <= 0

    def _caso_para(self, entrada: dict) -> str | None:
        candidatos = [c for c in self.casos.values() if self._encaja(c, entrada)]
        candidatos.sort(key=lambda c: c['datos'].get('fecha') or '')
        return candidatos[0]['id'] if candidatos else None

    def _adoptar_sueltos(self, caso: dict):
        quedan = []
        for s in self.e['sueltos']:
            if self._encaja(caso, s) and not any(x['tipo'] == s['tipo'] for x in caso['documentos']):
                caso['documentos'].append(s)
            else:
                quedan.append(s)
        self.e['sueltos'] = quedan

    # ----------------------------------------------------------------- vista y cambios
    def vista(self, cid: str) -> dict:
        """Datos del caso con las correcciones de Arturo aplicadas encima."""
        caso = self.casos[cid]
        v = dict(caso['datos'])
        for k, val in caso.get('correcciones', {}).items():
            v[k] = val
        return v

    def corregir(self, cid: str, campo: str, valor: str):
        caso = self.casos[cid]
        if campo == 'codigos':
            codigos = []
            for parte in re.split(r'[,;\n]+', valor):
                parte = parte.strip()
                if not parte:
                    continue
                m = nivo.PATRON_CODIGO.match(parte)
                codigos.append({'codigo': m['codigo'], 'descripcion': m['descripcion'],
                                'complejidad': m['complejidad'], 'porcentaje': m['porcentaje']}
                               if m else {'codigo': parte.split()[0], 'descripcion': ' '.join(parte.split()[1:]),
                                          'complejidad': None, 'porcentaje': None})
            caso['correcciones']['codigos'] = codigos
        else:
            caso['correcciones'][campo] = valor.strip()
        caso['actualizado'] = ahora()
        self.guardar()

    def borrar_caso(self, cid: str) -> dict | None:
        """Saca un caso del todo (uno de prueba o de muestra): el caso, sus PDF y el registro de esos PDF como
        procesados, así el mismo PDF exportado de nuevo vuelve a entrar. Los PDF que use otro caso se quedan.
        Devuelve el caso borrado (para avisar en Telegram) o None si no estaba."""
        caso = self.casos.pop(cid, None)
        if caso is None:
            return None
        propios = {d['archivo'] for d in caso['documentos']}
        en_uso = ({d['archivo'] for c in self.casos.values() for d in c['documentos']}
                  | {s['archivo'] for s in self.e['sueltos']}
                  | {a['archivo'] for a in self.e['telegram'].get('adjuntos', {}).values()})
        for archivo in propios - en_uso:
            (self.carpeta / 'pdfs' / archivo).unlink(missing_ok=True)
            self.e['procesados'].pop(Path(archivo).stem, None)
        self.guardar()
        return caso

    def cambiar_estado(self, cid: str, estado: str):
        self.casos[cid]['estado'] = estado
        self.casos[cid]['actualizado'] = ahora()
        self.guardar()

    # ----------------------------------------------------------------- archivos para EvWeb
    def archivos(self, cid: str) -> list[dict]:
        """Un PDF por documento (pre -> protocolo -> post), aunque NIVO los haya exportado juntos:
        así los carga Arturo a mano, y EvWeb clasifica cada archivo por separado."""
        docs = sorted(self.casos[cid]['documentos'], key=lambda d: ORDEN_DOC.get(d['tipo'], 9))
        return [{'n': n, 'archivo': d['archivo'], 'tipos': [d['tipo']], 'paginas': sorted(set(d.get('paginas') or []))}
                for n, d in enumerate(docs)]

    def pdf_para_evweb(self, cid: str, n: int) -> tuple[str, bytes]:
        """(nombre, bytes) del PDF n del caso. Si el archivo de origen trae páginas de otros
        documentos, se arma uno nuevo sólo con las de este caso."""
        a = self.archivos(cid)[n]
        datos = (self.carpeta / 'pdfs' / a['archivo']).read_bytes()
        with fitz.open(stream=datos, filetype='pdf') as doc:
            if a['paginas'] and len(a['paginas']) < doc.page_count:
                with fitz.open() as nuevo:
                    for p in a['paginas']:
                        nuevo.insert_pdf(doc, from_page=p, to_page=p)
                    datos = nuevo.tobytes()
        fecha = self.casos[cid]['datos'].get('fecha') or 'sin-fecha'
        return f"NIVO_{'-'.join(a['tipos'])}_{fecha}.pdf", datos

    # ----------------------------------------------------------------- equivalencias
    def _claves_equivalencia(self, cid: str, tipo: str, codigo: str | None = None, os_id: str | None = None) -> list[str]:
        v = self.vista(cid)
        if tipo == 'obra_social':
            os_, inst = clave_texto(v.get('obra_social')), clave_texto(v.get('institucion'))
            return [f'{os_}|{inst}', os_] if os_ else []
        if tipo == 'sanatorio':
            inst = clave_texto(v.get('institucion'))
            return [inst] if inst else []
        if tipo == 'matricula':
            mat = re.sub(r'\D', '', v.get('matricula') or '')
            return [mat] if mat else []
        if tipo == 'practica':
            cod = clave_codigo(codigo)
            return [f'{os_id}|{cod}'] if cod and os_id else []
        raise ValueError(tipo)

    def sugerencia(self, cid: str, tipo: str, codigo: str | None = None, os_id: str | None = None) -> dict | None:
        tabla = self.e['equivalencias'].get(tipo, {})
        for k in self._claves_equivalencia(cid, tipo, codigo, os_id):
            if k in tabla:
                return tabla[k]
        return None

    def practicas_aprendidas(self, codigo: str | None) -> list[dict]:
        """Todo lo aprendido para ese código de NIVO, de cualquier obra social."""
        cod = clave_codigo(codigo)
        return [dict(v, os_id=k.split('|', 1)[0]) for k, v in self.e['equivalencias'].get('practica', {}).items()
                if cod and k.split('|', 1)[1] == cod]

    def aprender(self, cid: str, tipo: str, valor: dict, codigo: str | None = None, os_id: str | None = None):
        if tipo not in TIPOS_EQUIVALENCIA:
            raise ValueError(tipo)
        valor = {'id': str(valor['id']), 'texto': str(valor.get('texto') or '')[:200]}
        tabla = self.e['equivalencias'].setdefault(tipo, {})
        for k in self._claves_equivalencia(cid, tipo, codigo, os_id):
            tabla[k] = valor
        self.guardar()

    # Cuando NIVO no trae códigos (lo más común), se aprende qué prácticas cargó Arturo en EvWeb
    # para ese texto de «Práctica realizada» y esa obra social de EvWeb.
    def practicas_por_texto(self, cid: str) -> list[dict]:
        p = clave_texto(self.vista(cid).get('practica'))
        if not p:
            return []
        tabla = self.e['equivalencias'].get('practicas_texto', {})
        # la EV la decide el preanestésico (CODIGO_EV), no lo aprendido: se saca también de lo aprendido antes
        return [{'os_id': k.split('|', 1)[0], 'practicas': [x for x in v if clave_codigo(x.get('codigo')) != CODIGO_EV]}
                for k, v in tabla.items() if k.split('|', 1)[1] == p]

    def aprender_practicas_texto(self, cid: str, os_id, practicas) -> int:
        p = clave_texto(self.vista(cid).get('practica'))
        limpias = [{'codigo': str(x.get('codigo') or '')[:20],
                    'descripcion': str(x.get('descripcion') or '')[:200],
                    'porcentaje': str(x.get('porcentaje') or '')[:5]}
                   for x in (practicas or []) if isinstance(x, dict) and x.get('codigo')
                   and clave_codigo(x.get('codigo')) != CODIGO_EV]
        if not p or not os_id or not limpias:
            return 0
        self.e['equivalencias'].setdefault('practicas_texto', {})[f'{os_id}|{p}'] = limpias
        self.guardar()
        return len(limpias)

    # ----------------------------------------------------------------- PQ y SISAO
    def agregar_extra(self, cid: str, tipo: str, pdf: bytes, origen: str, autorizacion: str | None = None) -> bool:
        """Suma el protocolo quirúrgico o el SISAO al caso. Del SISAO toma la autorización si el
        caso no tenía. Devuelve False si ese mismo archivo ya estaba."""
        caso = self.casos[cid]
        huella = sha256(pdf)
        archivo = self.carpeta / 'pdfs' / f'{huella}.pdf'
        if any(d['archivo'] == archivo.name for d in caso['documentos']):
            return False
        if not archivo.exists():
            archivo.write_bytes(pdf)
        with fitz.open(stream=pdf, filetype='pdf') as doc:
            paginas = list(range(doc.page_count))
        caso['documentos'].append({'tipo': tipo, 'archivo': archivo.name, 'paginas': paginas, 'origen': origen,
                                   'recibido': ahora(), 'datos': {}, 'subido': False})
        if tipo == 'sisao' and autorizacion and not self.vista(cid).get('autorizacion'):
            caso['correcciones']['autorizacion'] = autorizacion
        caso['actualizado'] = ahora()
        self.guardar()
        return True

    def quitar_extra(self, cid: str, archivo: str):
        caso = self.casos[cid]
        caso['documentos'] = [d for d in caso['documentos'] if d['archivo'] != archivo]
        self.guardar()

    def marcar_subidos(self, cid: str, nombres: list[str]) -> int:
        """La extensión avisa qué PDF quedaron en EvWeb («NIVO_<tipo>_…»)."""
        tipos = {t for n in nombres or [] if (m := re.match(r'NIVO_([a-z-]+)_', str(n))) for t in m.group(1).split('-')}
        n = 0
        for d in self.casos[cid]['documentos']:
            if d['tipo'] in tipos and not d.get('subido'):
                d['subido'] = True
                n += 1
        self.guardar()
        return n

    def tiene_preanestesico(self, cid: str) -> bool:
        return any(d['tipo'] == 'preanestesico' for d in self.casos[cid]['documentos'])

    def documentacion(self, cid: str) -> dict:
        """Lo que falta para poder enviar a la asociación, y lo que llegó y todavía no se subió.
        Reglas de Arturo (17/11/2026): sin el protocolo quirúrgico no se envía; OSEP pide además la
        autorización y el SISAO."""
        caso, v = self.casos[cid], self.vista(cid)
        tipos = {d['tipo'] for d in caso['documentos']}
        falta = []
        if 'quirurgico' not in tipos:
            falta.append('protocolo quirúrgico')
        if 'osep' in clave_texto(v.get('obra_social')).split():
            if 'sisao' not in tipos:
                falta.append('SISAO')
            if not v.get('autorizacion'):
                falta.append('n.º de autorización')
        por_subir = [d['tipo'] for d in caso['documentos'] if caso['estado'] == 'cargado' and not d.get('subido')]
        return {'falta': falta, 'por_subir': sorted(set(por_subir), key=lambda t: ORDEN_DOC.get(t, 9))}

    # ----------------------------------------------------------------- la lista de EvWeb
    def _intervencion_del_caso(self, cid: str, lista: list[dict]) -> dict | None:
        """La intervención de EvWeb que corresponde al caso: misma fecha y mismo primer apellido
        (EvWeb muestra «Apellido Nombre»); si hay más de una, la de la misma obra social."""
        caso, v = self.casos[cid], self.vista(cid)
        if caso.get('evweb_id'):
            por_id = [i for i in lista if i.get('id') == caso['evweb_id']]
            if por_id:
                return por_id[0]
        try:
            fecha = dt.date.fromisoformat(v.get('fecha')).strftime('%d/%m/%Y')
        except (TypeError, ValueError):
            return None
        apellido = clave_texto((v.get('paciente') or '').split(',')[0]).split(' ')[0] if v.get('paciente') else ''
        mismos = [i for i in lista if i.get('fecha') == fecha and i.get('apellido') and i['apellido'] == apellido]
        if len(mismos) > 1:
            os_ = set(clave_texto(v.get('obra_social')).split())
            mismos = [i for i in mismos if os_ & set(clave_texto(i.get('obra_social')).split())] or mismos
        return mismos[0] if len(mismos) == 1 else None

    def registrar_listado(self, intervenciones: list[dict]) -> dict:
        """Lo que leyó la extensión en la lista de EvWeb («intervenciones no facturadas»). Pone al
        día los casos del robot: EvWeb manda. Si ya no está «SIN ENVIAR», se envió; si está «SIN
        ENVIAR» y el robot la tenía como enviada (se tocó «Ya la envié» antes de enviarla, o se
        volvió a abrir para editar), vuelve a «sin enviar» y al recordatorio."""
        campos = ('id', 'fecha', 'obra_social', 'importe', 'estado', 'apellido', 'iniciales', 'paciente')
        lista = [{k: str(i.get(k) or '')[:80] for k in campos} for i in intervenciones or [] if isinstance(i, dict)]
        self.e['evweb'] = {'cuando': ahora(), 'intervenciones': lista}
        cambios = {'enviados': 0, 'cargados': 0, 'reabiertos': 0, 'ids': []}
        for cid, caso in self.casos.items():
            if caso['estado'] not in ('nuevo', 'listo', 'cargado', 'enviado'):
                continue
            i = self._intervencion_del_caso(cid, lista)
            if not i:
                continue
            caso['evweb_id'] = i['id']
            sin_enviar = 'sin enviar' in clave_texto(i['estado'])
            if not sin_enviar:
                if caso['estado'] != 'enviado':
                    caso['estado'] = 'enviado'
                    cambios['enviados'] += 1
                    cambios['ids'].append(cid)
            elif caso['estado'] == 'enviado':
                caso['estado'] = 'cargado'
                cambios['reabiertos'] += 1
                cambios['ids'].append(cid)
            elif caso['estado'] != 'cargado':
                caso['estado'] = 'cargado'  # lo cargó a mano
                cambios['cargados'] += 1
                cambios['ids'].append(cid)
        self.guardar()
        return cambios

    def sin_enviar_en_evweb(self) -> tuple[list[dict], str | None]:
        """Las intervenciones «SIN ENVIAR» de la última lectura que no son casos del robot."""
        ev = self.e.get('evweb') or {}
        propios = {c.get('evweb_id') for c in self.casos.values() if c.get('evweb_id')}
        otras = [i for i in ev.get('intervenciones', [])
                 if 'sin enviar' in clave_texto(i.get('estado')) and i.get('id') not in propios]
        return otras, ev.get('cuando')

    # ----------------------------------------------------------------- la institución
    def institucion_de(self, cid: str | None = None, evweb_id: str | None = None) -> str | None:
        """La institución de un caso o de una intervención de EvWeb: la del PDF de NIVO; si no, la que la extensión
        leyó en EvWeb (modo «ver», `registrar_sanatorios`), con el nombre de NIVO si el robot aprendió la
        equivalencia (EvWeb dice «70 - CLINICA ORL»; NIVO, «Clínica ORL»). None si no se sabe."""
        if cid and cid in self.casos:
            propia = (self.vista(cid).get('institucion') or '').strip()
            if propia:
                return propia
            evweb_id = evweb_id or self.casos[cid].get('evweb_id')
        leido = (self.e.get('sanatorios_evweb') or {}).get(str(evweb_id or ''))
        if not leido or not (leido.get('id') or leido.get('texto')):
            return None
        nombres = {}  # el nombre de NIVO de cada institución, por su clave
        for c in self.casos:
            n = (self.vista(c).get('institucion') or '').strip()
            if n:
                nombres.setdefault(clave_texto(n), n)
        for clave, eq in ((self.e.get('equivalencias') or {}).get('sanatorio') or {}).items():
            if leido.get('id') and str(eq.get('id')) == leido['id']:
                return nombres.get(clave) or re.sub(r'^\s*\d+\s*-\s*', '', eq.get('texto') or '') or None
        return re.sub(r'^\s*\d+\s*-\s*', '', leido.get('texto') or '').strip() or None

    def faltan_sanatorio(self) -> list[str]:
        """Las intervenciones «SIN ENVIAR» de EvWeb de las que no se sabe la institución (las cargadas a mano, y casos
        del robot sin institución en el PDF): la extensión la lee en el modo «ver» de cada una. Una lectura que no
        encontró el sanatorio se vuelve a intentar al día siguiente."""
        leidos = self.e.get('sanatorios_evweb') or {}
        ayer = (dt.datetime.now() - dt.timedelta(days=1)).isoformat(timespec='seconds')
        de_casos = {c.get('evweb_id'): cid for cid, c in self.casos.items() if c.get('evweb_id')}
        out = []
        for i in self.intervenciones_evweb(True):
            k = str(i.get('id') or '')
            if not k.isdigit() or (de_casos.get(k) and (self.vista(de_casos[k]).get('institucion') or '').strip()):
                continue
            leido = leidos.get(k)
            if leido and (leido.get('id') or leido.get('texto') or (leido.get('cuando') or '') > ayer):
                continue
            out.append(k)
        return out

    def registrar_sanatorios(self, leidos: dict) -> int:
        """{n.º EvWeb: {'id': '70', 'texto': '70 - CLINICA ORL'} o None si la página no lo mostró}."""
        guardados = self.e.setdefault('sanatorios_evweb', {})
        n = 0
        for k, v in (leidos or {}).items():
            if not str(k).isdigit():
                continue
            if isinstance(v, dict) and (v.get('id') or v.get('texto')):
                guardados[str(k)] = {'id': str(v.get('id') or '')[:20], 'texto': str(v.get('texto') or '')[:120],
                                     'cuando': ahora()}
                n += 1
            else:
                guardados[str(k)] = {'cuando': ahora()}
        self.guardar()
        return n

    def intervenciones_evweb(self, solo_sin_enviar: bool = True) -> list[dict]:
        ev = self.e.get('evweb') or {}
        return [i for i in ev.get('intervenciones', [])
                if not solo_sin_enviar or 'sin enviar' in clave_texto(i.get('estado'))]

    def caso_de_evweb(self, evweb_id: str) -> str | None:
        """El caso del robot para una intervención de EvWeb. Si Arturo la cargó a mano, se crea uno
        con lo poco que dice la lista (fecha, obra social, iniciales): alcanza para juntarle el
        PQ y el SISAO y recordarle que está sin enviar."""
        evweb_id = str(evweb_id or '')
        for cid, c in self.casos.items():
            if c.get('evweb_id') == evweb_id:
                return cid
        i = next((x for x in self.intervenciones_evweb(False) if x.get('id') == evweb_id), None)
        if not i:
            return None
        try:
            fecha = dt.datetime.strptime(i.get('fecha') or '', '%d/%m/%Y').date().isoformat()
        except ValueError:
            fecha = None
        cid = f'evweb_{evweb_id}'
        self.casos[cid] = {
            'id': cid, 'manual': True, 'evweb_id': evweb_id, 'creado': ahora(), 'actualizado': ahora(),
            'estado': 'cargado' if 'sin enviar' in clave_texto(i.get('estado')) else 'enviado',
            'datos': {'fecha': fecha, 'obra_social': i.get('obra_social'), 'iniciales': i.get('iniciales'),
                      'paciente': i.get('paciente') or None, 'documento': None, 'codigos': []},
            'correcciones': {}, 'documentos': [], 'mensaje_id': None,
        }
        self.guardar()
        return cid

    def buscar(self, documento: str | None, fecha_evweb: str | None, evweb_id: str | None = None) -> str | None:
        """El caso de una intervención abierta en EvWeb: por su número, o por DNI y fecha (dd/mm/aaaa)."""
        if evweb_id:
            cid = self.caso_de_evweb(evweb_id) if any(c.get('evweb_id') == str(evweb_id) for c in self.casos.values()) else None
            if cid:
                return cid
        doc = _doc_id(documento)
        if not doc:
            return None
        try:
            fecha = dt.datetime.strptime(fecha_evweb or '', '%d/%m/%Y').date().isoformat()
        except ValueError:
            fecha = None
        mismos = [c for c in self.casos.values() if _doc_id(c['datos'].get('documento')) == doc
                  or _doc_id(self.vista(c['id']).get('documento')) == doc]
        exactos = [c for c in mismos if c['datos'].get('fecha') == fecha]
        elegidos = exactos or mismos
        elegidos.sort(key=lambda c: c['datos'].get('fecha') or '')
        return elegidos[-1]['id'] if elegidos else None

    # ----------------------------------------------------------------- débitos de EvWeb
    # Copia local de lo que EvWeb ya tiene (lista de débitos, motivo de cada uno, refacturadas),
    # más lo que corrige Arturo (enlaces y estados). Ver `debitos.py`.
    def _ev_debitos(self) -> dict:
        return self.e.setdefault('evweb_debitos', {'debitos': {}, 'refacturadas': [], 'enlaces': {}, 'estados': {}, 'leido': {}})

    def registrar_debitos(self, filas: list[dict]) -> list[str]:
        """La lista de «Débitos por intervención». Devuelve los n.º de débito a los que todavía
        les falta el detalle (el motivo)."""
        ev = self._ev_debitos()
        # `detalle`: la dirección del detalle en /MisDebitos (desde el 19/11/2026; antes, `control`, el botón de la
        # página vieja que EvWeb cerró)
        campos = ('id_intervencion', 'fecha_debito', 'paciente', 'fecha_intervencion', 'obra_social', 'importe', 'detalle')
        # las marcas que EvWeb pone en cada débito desde /MisDebitos: «Liquidado» y «Refacturado»
        marcas = (('liquidado', 'liquidado'), ('refacturado', 'refacturado_evweb'))
        vistos = set()
        for f in filas or []:
            k = str(f.get('id_debito') or '').strip()
            if not k.isdigit():
                continue
            vistos.add(k)
            d = ev['debitos'].setdefault(k, {'id_debito': k})
            if d.get('fallos') and (str(f.get('importe')) != d.get('importe') or str(f.get('paciente')) != d.get('paciente')):
                d.pop('fallos', None)  # la fila cambió en EvWeb: vale la pena volver a intentar
            for c in campos:
                if f.get(c) is not None:
                    d[c] = str(f[c])[:200]
            for c, destino in marcas:
                if isinstance(f.get(c), bool):
                    d[destino] = f[c]
            if f.get('detalle'):
                d.pop('control', None)
        # la lista llega entera: los que ya no están (anulados) se marcan y dejan de mostrarse. Si llegara mucho más
        # corta que lo conocido, no se marca nada (sería una lectura incompleta).
        if len(vistos) >= 0.9 * len(ev['debitos']):
            for k, d in ev['debitos'].items():
                d['en_lista'] = k in vistos
        ev['leido']['debitos'] = ahora()
        self.guardar()
        # los que no tienen el detalle verificado; si falló MAX_FALLOS_DETALLE veces, se reintenta a los 7 días
        hace_una_semana = (dt.datetime.now() - dt.timedelta(days=7)).isoformat(timespec='seconds')
        return [k for k, d in ev['debitos'].items()
                if d.get('en_lista', True) and (d.get('motivo') is None or not d.get('verificado'))
                and (d.get('fallos', 0) < MAX_FALLOS_DETALLE or (d.get('fallo_cuando') or '') < hace_una_semana)]

    def registrar_detalle_debito(self, id_debito: str, motivo: str, practicas: list[dict], edad=None,
                                 verificado: bool = False) -> bool:
        """`verificado`: la extensión comprobó que el detalle es de este débito (mismo importe y paciente)."""
        from . import debitos as deb
        ev = self._ev_debitos()
        d = ev['debitos'].get(str(id_debito))
        if d is None:
            return False
        d['motivo'] = str(motivo or '')[:3000]
        d['dictamen'] = deb.dictamen(d['motivo'])
        d['practicas'] = [{'descripcion': str(p.get('descripcion') or '')[:200], 'honorario': str(p.get('honorario') or '')[:30]}
                          for p in (practicas or [])[:30] if isinstance(p, dict)]
        d['edad'] = int(edad) if str(edad or '').isdigit() else None
        d['verificado'] = bool(verificado)
        if verificado:
            for c in ('fallos', 'ultimo_fallo', 'fallo_cuando'):
                d.pop(c, None)
        self.guardar()
        return True

    def fallo_detalle(self, id_debito: str, razon: str) -> bool:
        """La extensión no pudo leer (o no pudo verificar) el detalle de un débito. A las MAX_FALLOS_DETALLE veces
        deja de pedirse: antes, 23 débitos se reintentaban en cada vuelta sin chance de leerse."""
        d = self._ev_debitos()['debitos'].get(str(id_debito))
        if d is None:
            return False
        d['fallos'] = int(d.get('fallos') or 0) + 1
        d['ultimo_fallo'] = str(razon or '')[:120]
        d['fallo_cuando'] = ahora()
        self.guardar()
        return True

    def registrar_refacturadas(self, filas: list[dict]):
        ev = self._ev_debitos()
        ev['refacturadas'] = [{
            'id': str(f.get('id')), 'paciente': str(f.get('paciente') or '')[:120],
            'fecha': str(f.get('fecha') or ''), 'obra_social': str(f.get('obra_social') or '')[:120],
            'importe': str(f.get('importe') or ''), 'facturada': bool(f.get('facturada')),
            'cobrada': bool(f.get('cobrada')), 'auditoria': str(f.get('auditoria') or '')[:60],
        } for f in filas or [] if str(f.get('id') or '').isdigit()]
        ev['leido']['refacturadas'] = ahora()
        self.guardar()

    def faltan_linea(self) -> list[str]:
        """Las intervenciones con débito cuya línea de tiempo de EvWeb hay que leer (desde la 0.5.7), las más nuevas
        primero: las que nunca se leyeron, y las que no tenían refacturación si se leyeron hace más de una semana y
        tienen un débito del último año (una refacturación puede llegar después; pasado un año, ya no). Una que ya
        tiene su refacturación no se vuelve a leer."""
        from . import debitos as deb
        ev = self._ev_debitos()
        lineas = ev.get('lineas') or {}
        hace_una_semana = (dt.datetime.now() - dt.timedelta(days=7)).isoformat(timespec='seconds')
        hace_un_anio = (dt.date.today() - dt.timedelta(days=365)).isoformat()
        out = set()
        for d in ev['debitos'].values():
            i = str(d.get('id_intervencion') or '')
            if not d.get('en_lista', True) or not i.isdigit():
                continue
            linea = lineas.get(i)
            if linea is None:
                out.add(i)
            elif (not linea.get('nuevas') and (linea.get('leida') or '') < hace_una_semana
                  and (deb.fecha_iso(d.get('fecha_debito')) or '') >= hace_un_anio):
                out.add(i)
        return sorted(out, key=int, reverse=True)

    def registrar_lineas(self, lineas: list[dict]) -> int:
        """La línea de tiempo de EvWeb de cada intervención (`/Timeline/Get`): [{'id': '459674', 'eventos': [{'titulo':
        'La intervención se refacturó - ID nueva: 491124', 'fecha': '24/02/2026 a las 10:01'}, ...]}]. Se guardan los
        eventos y las refacturaciones que nombra. Una línea sin eventos es una lectura fallida (toda intervención tiene
        al menos «fue realizada»): no se guarda. Devuelve cuántas guardó."""
        from . import debitos as deb
        guardadas = self._ev_debitos().setdefault('lineas', {})
        n = 0
        for linea in lineas or []:
            i = str((linea or {}).get('id') or '')
            eventos = [{'titulo': str(e.get('titulo') or '')[:120], 'fecha': str(e.get('fecha') or '')[:30]}
                       for e in (linea or {}).get('eventos') or [] if isinstance(e, dict) and e.get('titulo')][:40]
            if not i.isdigit() or not eventos:
                continue
            nuevas = []
            for e in eventos:
                m = re.search(r'se refactur\w*\D*?(\d{4,})', deb.normalizar(e['titulo']))
                if m and m.group(1) != i and m.group(1) not in nuevas:
                    nuevas.append(m.group(1))
            guardadas[i] = {'leida': ahora(), 'nuevas': nuevas, 'eventos': eventos}
            n += 1
        if n:
            self.guardar()
        return n

    def faltan_matricula(self) -> int:
        """Cuántas intervenciones (de un débito o refacturadas) todavía no se buscaron en el filtro de matrícula."""
        ev = self._ev_debitos()
        conocidas = ev.get('matriculas') or {}
        ids = {str(d.get('id_intervencion') or '') for d in ev['debitos'].values()} | {r['id'] for r in ev['refacturadas']}
        return sum(1 for i in ids if i and i not in conocidas)

    def registrar_matriculas(self, por_matricula: list[dict]):
        """La matrícula de cada intervención, según el filtro «Matrícula» de la lista de intervenciones de EvWeb:
        [{'id': '650', 'texto': '1111PRUEBA', 'intervenciones': ['123', ...]}, ...]. Las matrículas salen del
        desplegable de EvWeb, no de una lista escrita acá. Si una intervención apareciera en dos, queda la última."""
        ev = self._ev_debitos()
        mats = ev.setdefault('matriculas', {})
        catalogo = ev.setdefault('catalogo_matriculas', {})
        for m in por_matricula or []:
            valor = str((m or {}).get('id') or '').strip()
            if not valor:
                continue
            catalogo[valor] = str(m.get('texto') or valor)[:80]
            for i in m.get('intervenciones') or []:
                if str(i).isdigit():
                    mats[str(i)] = valor
        # las intervenciones de débitos y refacturadas que EvWeb no lista bajo ninguna matrícula del filtro (el
        # 17/11, 71 de 383 con débito): quedan anotadas sin matrícula, para no volver a leer todo en cada vuelta
        if por_matricula:
            ids = {str(d.get('id_intervencion') or '') for d in ev['debitos'].values()} | {r['id'] for r in ev['refacturadas']}
            for i in ids:
                if i and i not in mats:
                    mats[i] = ''
        ev['leido']['matriculas'] = ahora()
        self.guardar()

    def definir_dictamenes(self, cambios: dict) -> int:
        """Arturo define qué se hace con un texto exacto de motivo ({clave: 'refacturar'|'aceptado'|'segun_caso'}, o
        None para borrar la definición). Vale para todos los débitos con ese texto, también los que vengan."""
        from . import debitos as deb
        tabla = self._ev_debitos().setdefault('dictamenes', {})
        n = 0
        for clave, valor in (cambios or {}).items():
            if not isinstance(clave, str) or '|' not in clave:
                continue
            if valor in deb.DECISIONES:
                tabla[clave] = valor
            elif valor is None:
                tabla.pop(clave, None)
            else:
                continue
            n += 1
        self.guardar()
        return n

    def enlazar_debito(self, id_debito: str, refacturadas: list[str] | None):
        """Arturo corrige el enlace: una lista de refacturadas, [] (no tiene) o None (volver a lo automático)."""
        ev = self._ev_debitos()
        if refacturadas is None:
            ev['enlaces'].pop(str(id_debito), None)
        else:
            ev['enlaces'][str(id_debito)] = [str(r) for r in refacturadas]
        self.guardar()

    def marcar_debito(self, id_debito: str, estado: str | None):
        ev = self._ev_debitos()
        if estado in ('aceptado', 'pendiente'):
            ev['estados'][str(id_debito)] = estado
        else:
            ev['estados'].pop(str(id_debito), None)
        self.guardar()

    def anonimizar_viejos(self, dias: int = 90) -> int:
        """Retención: a los `dias` de la cirugía, un caso enviado o ignorado se queda sólo con lo
        que no identifica al paciente (fecha, obra social, institución, estado y n.º de EvWeb).
        Las equivalencias aprendidas no tienen datos de pacientes y se conservan."""
        limite = (dt.date.today() - dt.timedelta(days=dias)).isoformat()
        nuevos, n = {}, 0
        for cid, c in self.casos.items():
            fecha = c['datos'].get('fecha') or ''
            if c['estado'] in ('enviado', 'ignorado') and fecha and fecha < limite and not c.get('anonimizado'):
                c['datos'] = {k: c['datos'].get(k) for k in ('fecha', 'obra_social', 'institucion')}
                c['correcciones'] = {}
                c['documentos'] = []
                c['anonimizado'] = True
                # el id del caso lleva el DNI («fecha_DNI»): se reemplaza por uno que no lo tiene
                cid = f"anon_{fecha}_{hashlib.sha256(cid.encode('utf-8')).hexdigest()[:10]}"
                c['id'] = cid
                n += 1
            nuevos[cid] = c
        if n:
            self.e['casos'] = nuevos
            self.guardar()
        return n

    def limpiar_sueltos_vacios(self) -> int:
        """Documentos «esperando su protocolo» sin ningún dato: falsos positivos del lector."""
        vacios = [s for s in self.e['sueltos'] if not any(v for k, v in (s.get('datos') or {}).items() if k != 'codigos')]
        if not vacios:
            return 0
        self.e['sueltos'] = [s for s in self.e['sueltos'] if s not in vacios]
        en_uso = {d['archivo'] for c in self.casos.values() for d in c['documentos']} | {s['archivo'] for s in self.e['sueltos']}
        for s in vacios:
            if s['archivo'] not in en_uso:
                (self.carpeta / 'pdfs' / s['archivo']).unlink(missing_ok=True)
        self.guardar()
        return len(vacios)

    def borrar_pdfs_viejos(self, dias: int = 60):
        """Los PDF traen datos del paciente: no se guardan más de lo necesario."""
        limite = dt.datetime.now() - dt.timedelta(days=dias)
        en_uso = {d['archivo'] for c in self.casos.values() if c['estado'] in ESTADOS_CON_PDF
                  for d in c['documentos']} | {s['archivo'] for s in self.e['sueltos']}
        en_uso |= {a['archivo'] for a in self.e['telegram'].get('adjuntos', {}).values()}
        for f in (self.carpeta / 'pdfs').glob('*.pdf'):
            if f.name not in en_uso and dt.datetime.fromtimestamp(f.stat().st_mtime) < limite:
                f.unlink(missing_ok=True)

