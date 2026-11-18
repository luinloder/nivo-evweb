"""La tarjeta que llega a Telegram por cada caso.

Privacidad: los chats con bots de Telegram no tienen cifrado de punta a punta. La
tarjeta lleva el NOMBRE del paciente (Arturo, 17/11/2026: «me sirve más poder ver el nombre
concreto»; los PDF y las fotos que manda por Telegram ya lo traen), pero NO el documento ni
el número de afiliado: de esos marca ✓ / ✗. El registro del robot (en disco) sigue con
iniciales.
"""
from __future__ import annotations

import datetime as dt
import html
import re

from .casos import CAMPOS_CORREGIBLES, corto

ICONO_ESTADO = {'nuevo': '🆕', 'listo': '🆕', 'ignorado': '🗑', 'cargado': '📥', 'enviado': '✅'}
NOMBRE_ESTADO = {'nuevo': 'Para cargar en EvWeb', 'listo': 'Para cargar en EvWeb', 'ignorado': 'Ignorado',
                 'cargado': 'En EvWeb, sin enviar', 'enviado': 'Enviado a la asociación'}


# Lo fija el robot con «nombre_en_telegram» de config.json (por defecto, iniciales).
NOMBRE_EN_TELEGRAM = False


def nombre_tg(v: dict) -> str:
    """Lo que va en Telegram: el nombre, si está prendido; si no, las iniciales."""
    return nombre_de(v) if NOMBRE_EN_TELEGRAM else iniciales_de(v)


def paciente_tg(i: dict) -> str:
    """Lo mismo para una intervención de la lista de EvWeb."""
    if NOMBRE_EN_TELEGRAM:
        return i.get('paciente') or i.get('iniciales') or '¿?'
    return (iniciales(i.get('paciente')) if i.get('paciente') else None) or i.get('iniciales') or '¿?'


def nombre_de(v: dict) -> str:
    """Lo que se muestra en Telegram: el nombre; si no hay (cargada a mano), las iniciales."""
    return (v.get('paciente') or '').strip() or v.get('iniciales') or '¿?'


def iniciales_de(v: dict) -> str:
    """De un caso: las iniciales del nombre; si se cargó a mano en EvWeb, las de su lista."""
    return iniciales(v.get('paciente')) if v.get('paciente') else (v.get('iniciales') or '¿?')


def iniciales(paciente: str | None) -> str:
    """«Paez Arce, Gonzalo Ivan» -> «G. I. P. A.»"""
    if not paciente:
        return '¿?'
    if ',' in paciente:
        apellido, nombres = paciente.split(',', 1)
    else:
        apellido, nombres = paciente, ''
    partes = nombres.split() + apellido.split()
    return ' '.join(p[0].upper() + '.' for p in partes if p[:1].isalpha()) or '¿?'


def _min(h: str | None) -> int | None:
    if not h:
        return None
    hh, mm = h.split(':')
    return int(hh) * 60 + int(mm)


def duracion(inicio: str | None, fin: str | None) -> int | None:
    a, b = _min(inicio), _min(fin)
    if a is None or b is None:
        return None
    return (b - a) % (24 * 60)  # cruza la medianoche


def _fmt_dur(m: int | None) -> str:
    if m is None:
        return '¿?'
    return f'{m // 60} h {m % 60:02d} min' if m >= 60 else f'{m} min'


def documento_numerico(doc: str | None) -> bool:
    return bool(doc) and re.fullmatch(r'\d{6,9}', re.sub(r'[.\s]', '', doc)) is not None


def es_osep(obra_social: str | None) -> bool:
    return 'osep' in re.sub(r'[^a-z]+', ' ', (obra_social or '').lower()).split()


def faltantes(v: dict, documentos: list[dict]) -> list[str]:
    """Lo que EvWeb pide y el caso todavía no tiene. La autorización y el documento SISAO
    sólo los pide OSEP (Arturo, 17/11/2026)."""
    f = []
    tipos = {d['tipo'] for d in documentos}
    if es_osep(v.get('obra_social')):
        if not v.get('autorizacion'):
            f.append('n.º de autorización (OSEP)')
        if 'sisao' not in tipos:
            f.append('SISAO (OSEP)')
    if 'quirurgico' not in tipos:
        f.append('protocolo quirúrgico')
    if not documento_numerico(v.get('documento')):
        f.append('DNI numérico' + (' (NIVO tiene una HC)' if v.get('documento') else ''))
    os_ = (v.get('obra_social') or '').strip()
    if not os_ or 'sin obra social' in os_.lower():
        f.append('obra social')
    if not v.get('afiliado'):
        f.append('n.º de afiliado')
    if not v.get('codigos'):
        f.append('códigos (el protocolo vino sin nomenclar)')
    if not v.get('inicio_anestesia') or not v.get('fin_anestesia'):
        f.append('horario de anestesia')
    if not v.get('cirujanos'):
        f.append('cirujano')
    if not any(d['tipo'] == 'preanestesico' for d in documentos):
        f.append('preanestésico (todavía no llegó)')
    return f


def texto(caso: dict, v: dict) -> str:
    e = html.escape
    fecha = v.get('fecha')
    try:
        fecha = dt.date.fromisoformat(fecha).strftime('%d/%m/%Y')
    except (TypeError, ValueError):
        fecha = fecha or '¿?'
    docs = {d['tipo'] for d in caso['documentos']}
    marca = lambda t: '✓' if t in docs else '✗'
    dur = duracion(v.get('inicio_anestesia'), v.get('fin_anestesia'))

    lineas = [
        f"{ICONO_ESTADO.get(caso['estado'], '')} <b>Caso NIVO · {e(fecha)}</b> · {e(v.get('institucion') or '¿institución?')}",
        f"<b>Paciente:</b> {e(nombre_tg(v))}"
        + (f" · {v['edad']} {e((v.get('edad_unidad') or 'años').lower())}" if v.get('edad') is not None else '')
        + f" · DNI {'✓' if documento_numerico(v.get('documento')) else '✗'}"
        + f" · afiliado {'✓' if v.get('afiliado') else '✗'}",
        f"<b>Obra social:</b> {e(v.get('obra_social') or '✗')}",
        f"<b>Práctica:</b> {e(v.get('practica') or '✗')}",
    ]
    if v.get('codigos'):
        cods = []
        for c in v['codigos']:
            s = f"{c['codigo']} {c.get('descripcion') or ''}".strip()
            if c.get('complejidad'):
                s += f" (C{c['complejidad']})"
            if c.get('porcentaje'):
                s += f" {c['porcentaje']} %"
            cods.append(e(s))
        lineas.append('<b>Códigos:</b> ' + ' · '.join(cods))
    else:
        lineas.append('<b>Códigos:</b> ✗ sin nomenclar')
    lineas.append(
        f"<b>Anestesia:</b> {e(v.get('inicio_anestesia') or '¿?')} → {e(v.get('fin_anestesia') or '¿?')}"
        f" ({_fmt_dur(dur)})" + (' · <b>más de 5 h</b>' if dur and dur > 300 else '')
    )
    if v.get('cirujanos'):
        lineas.append(f"<b>Cirujano:</b> {e(v['cirujanos'])}")
    if v.get('autorizacion'):
        lineas.append(f"<b>Autorización:</b> {e(v['autorizacion'])}")
    if v.get('nota'):
        lineas.append(f"<b>Nota:</b> {e(v['nota'])}")
    lineas.append(f"<b>Documentos:</b> Pre {marca('preanestesico')} · Protocolo {marca('protocolo')} · Post {marca('post')}"
                  f" · PQ {marca('quirurgico')}" + (f" · SISAO {marca('sisao')}" if es_osep(v.get('obra_social')) else ''))
    falta = faltantes(v, caso['documentos'])
    if falta:
        lineas.append('<b>Falta para EvWeb:</b> ' + ' · '.join(e(x) for x in falta))
    if caso['estado'] != 'nuevo':
        lineas.append(f"<i>Estado: {NOMBRE_ESTADO.get(caso['estado'], caso['estado'])}</i>")
    return '\n'.join(lineas)


def botones(caso: dict) -> dict:
    cid = corto(caso['id'])
    estado = caso['estado']
    if estado in ('nuevo', 'listo'):
        fila = [{'text': '✏️ Corregir', 'callback_data': f'cor|{cid}'},
                {'text': '🗑 Ignorar', 'callback_data': f'ign|{cid}'}]
    elif estado == 'cargado':
        fila = [{'text': '📤 Ya la envié', 'callback_data': f'env|{cid}'},
                {'text': '✏️ Corregir', 'callback_data': f'cor|{cid}'}]
    elif estado == 'enviado':
        fila = [{'text': '↩️ No la envié', 'callback_data': f'rev|{cid}'}]
    else:
        fila = [{'text': '↩️ Volver a «para cargar»', 'callback_data': f'rev|{cid}'},
                {'text': '✏️ Corregir', 'callback_data': f'cor|{cid}'}]
    return {'inline_keyboard': [fila]}


def linea_sin_enviar(caso: dict, v: dict, doc: dict) -> str:
    """Un renglón del recordatorio de lo que está en EvWeb sin enviar."""
    fecha = v.get('fecha')
    try:
        f = dt.date.fromisoformat(fecha)
        dias = (dt.date.today() - f).days
        fecha = f.strftime('%d/%m')
    except (TypeError, ValueError):
        dias = None
    base = f"{html.escape(fecha or '¿?')} · {html.escape(nombre_tg(v))} · {html.escape(v.get('obra_social') or '¿OS?')}"
    if doc['falta']:
        estado = 'falta ' + ', '.join(doc['falta'])
    elif doc['por_subir']:
        estado = 'llegó todo: falta subir ' + ', '.join(TIPO_CORTO.get(t, t) for t in doc['por_subir']) + ' a EvWeb'
    else:
        estado = '<b>completa: lista para enviar</b>'
    return f"• {base}{f' ({dias} d)' if dias is not None else ''} — {estado}"


def linea_evweb(i: dict) -> str:
    """Un renglón del recordatorio para una intervención que no pasó por el robot."""
    try:
        f = dt.datetime.strptime(i.get('fecha') or '', '%d/%m/%Y').date()
        dias = f' ({(dt.date.today() - f).days} d)'
        fecha = f.strftime('%d/%m')
    except ValueError:
        fecha, dias = i.get('fecha') or '¿?', ''
    importe = f" · ${html.escape(i['importe'])}" if i.get('importe') else ''
    return (f"• {html.escape(fecha)} · {html.escape(paciente_tg(i))} · "
            f"{html.escape((i.get('obra_social') or '¿OS?')[:22])}{importe}{dias}")


TIPO_CORTO = {'preanestesico': 'pre', 'protocolo': 'protocolo', 'post': 'post', 'quirurgico': 'PQ', 'sisao': 'SISAO'}


def botones_campos(cid: str) -> dict:
    cid = corto(cid)
    items = [{'text': nombre, 'callback_data': f'campo|{cid}|{clave}'} for clave, nombre in CAMPOS_CORREGIBLES.items()]
    filas = [items[i:i + 3] for i in range(0, len(items), 3)]
    filas.append([{'text': '← Volver', 'callback_data': f'volver|{cid}'}])
    return {'inline_keyboard': filas}
