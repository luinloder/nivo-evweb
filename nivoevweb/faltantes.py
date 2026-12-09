"""El listado de casos a los que les falta documentación para enviar a la asociación, en Excel con formato.

Qué entra:
- los casos que todavía no se enviaron (sin cargar en EvWeb, o cargados y sin enviar) a los que les falta algo según
  las reglas de Arturo (`Almacen.documentacion`: sin protocolo quirúrgico no se envía; OSEP pide además el SISAO y el
  número de autorización), o con documentos que llegaron y falta subir a EvWeb;
- las intervenciones «SIN ENVIAR» de EvWeb cargadas a mano: de esas el robot no sabe qué documentación tienen.

Qué muestra (pedido de Arturo, 02/12/2026: «sin valores de procedimientos, solo fecha, persona, documentos que faltan.
Pero que tenga formato, colores»): la fecha, los días que pasaron, el paciente, qué falta en palabras y una columna
por documento, coloreada. Nada de obra social, práctica ni importes; sin DNI ni afiliado. El nombre del paciente va
si quien pide lo puede ver (en Telegram, según «nombre_en_telegram»).

Desde el 09/12/2026 también la institución, agrupada (Arturo: «discriminar de que institucion es cada una»): la del
PDF de NIVO o, para las cargadas a mano, la que la extensión lee cuando Arturo abre la intervención en EvWeb
(`Almacen.institucion_de`). Pedírsela a EvWeb trabó su sesión el 09/12: no se hace.
"""
from __future__ import annotations

import datetime as dt

from . import tarjeta
from .casos import clave_texto
from .xlsx import Libro, columna

ESTADO = {'nuevo': 'Sin cargar en EvWeb', 'listo': 'Sin cargar en EvWeb', 'cargado': 'En EvWeb, sin enviar'}
SIN_INSTITUCION = 'Sin dato'
# los documentos, en el orden de las columnas
DOCUMENTOS = [('preanestesico', 'Preanestésico'), ('protocolo', 'Protocolo anestésico'), ('post', 'Post'),
              ('quirurgico', 'Protocolo quirúrgico'), ('sisao', 'SISAO')]
NOMBRE_DOC = dict(DOCUMENTOS)
AUTORIZACION = 'Autorización'
COLUMNAS_DOC = [nombre for _, nombre in DOCUMENTOS] + [AUTORIZACION]

# el estado de cada documento en un caso
FALTA, SUBIR, ESTA, NO_HACE_FALTA, NO_SE = 'falta', 'subir', 'esta', 'no', '?'
ROTULO = {FALTA: 'Falta', SUBIR: 'Subir', ESTA: '✓', NO_HACE_FALTA: '—', NO_SE: '?'}


def _fecha(iso: str | None) -> tuple[dt.date | None, str, int | None]:
    try:
        f = dt.date.fromisoformat(iso or '')
    except ValueError:
        return None, iso or '', None
    return f, f.strftime('%d/%m/%Y'), (dt.date.today() - f).days


def _con_mayuscula(s: str) -> str:
    return s[:1].upper() + s[1:]


def filas(alm, con_nombre: bool = True) -> list[dict]:
    out = []
    for cid, caso in alm.casos.items():
        if caso['estado'] not in ESTADO:
            continue
        doc = alm.documentacion(cid)
        if not doc['falta'] and not doc['por_subir']:
            continue  # completa: está lista para enviar
        v = alm.vista(cid)
        tipos = {d['tipo'] for d in caso['documentos']}
        osep = 'osep' in clave_texto(v.get('obra_social')).split()  # la misma regla que `Almacen.documentacion`
        estados = {}
        for tipo, nombre in DOCUMENTOS:
            if tipo in tipos:
                estados[nombre] = SUBIR if tipo in doc['por_subir'] else ESTA
            elif tipo == 'quirurgico' or (tipo == 'sisao' and osep):
                estados[nombre] = FALTA
            else:
                estados[nombre] = NO_HACE_FALTA
        estados[AUTORIZACION] = (ESTA if v.get('autorizacion') else FALTA) if osep else NO_HACE_FALTA
        subir = [tarjeta.TIPO_CORTO.get(t, t) for t in doc['por_subir']]
        subir_largo = [NOMBRE_DOC.get(t, t) if t == 'sisao' else NOMBRE_DOC.get(t, t).lower() for t in doc['por_subir']]
        que_falta = ([_con_mayuscula(f) for f in doc['falta']]
                     + ([f"Subir a EvWeb: {', '.join(subir_largo)}"] if subir else []))
        fecha, texto_fecha, dias = _fecha(v.get('fecha'))
        out.append({
            'fecha': fecha, 'Fecha': texto_fecha, 'Días': dias, '_orden': v.get('fecha') or '',
            'Paciente': tarjeta.nombre_de(v) if con_nombre else tarjeta.iniciales_de(v),
            'Institución': alm.institucion_de(cid=cid) or SIN_INSTITUCION,
            'Qué falta': ' · '.join(que_falta), 'docs': estados, 'a_mano': False, 'evweb_id': caso.get('evweb_id') or '',
            # para el resumen de Telegram
            'Falta': ', '.join(doc['falta']), 'Falta subir a EvWeb': ', '.join(subir),
        })
    otras, _ = alm.sin_enviar_en_evweb()
    for i in otras:
        f = i.get('fecha') or ''
        iso = f'{f[6:10]}-{f[3:5]}-{f[:2]}' if len(f) >= 10 else ''
        fecha, texto_fecha, dias = _fecha(iso)
        paciente = (i.get('paciente') or i.get('iniciales') or '') if con_nombre else tarjeta.paciente_tg(i)
        out.append({
            'fecha': fecha, 'Fecha': texto_fecha, 'Días': dias, '_orden': iso, 'Paciente': paciente,
            'Institución': alm.institucion_de(evweb_id=i.get('id')) or SIN_INSTITUCION,
            'Qué falta': 'No sé: la cargaste a mano en EvWeb (revisala ahí)', 'docs': {c: NO_SE for c in COLUMNAS_DOC},
            'a_mano': True, 'evweb_id': i.get('id') or '',
            'Falta': 'no sé: la cargaste a mano (revisala en EvWeb)', 'Falta subir a EvWeb': '',
        })
    # por institución (la que no se sabe, al final) y, dentro de cada una, lo más viejo primero: es lo que más apura
    out.sort(key=lambda r: (r['Institución'] == SIN_INSTITUCION, clave_texto(r['Institución']), r['_orden']))
    return out


def por_institucion(filas_: list[dict]) -> list[tuple[str, int]]:
    """[(institución, casos)], en el orden del listado."""
    out: dict[str, int] = {}
    for r in filas_:
        out[r['Institución']] = out.get(r['Institución'], 0) + 1
    return list(out.items())


# ---------------------------------------------------------------------- el Excel
TINTA, TENUE, LINEA = '1F2933', '667085', 'D0D5DD'
COLORES = {  # (fondo, texto, negrita)
    FALTA: ('FDE2E1', 'B42318', True),
    SUBIR: ('FEF0C7', '93370D', True),
    ESTA: ('DCFAE6', '067647', True),
    NO_HACE_FALTA: (None, '98A2B3', False),
    NO_SE: ('F2F4F7', TENUE, False),
}
DIAS_ALERTA, DIAS_CUIDADO = 30, 15
ANCHOS = [26, 12, 7, 30, 38] + [14] * len(COLUMNAS_DOC)
# cada institución con su color, para que los grupos se vean; se repite si hay más de cuatro
BANDAS = [('E8F1FB', '1849A9'), ('EEF4E8', '3B6E22'), ('F4EEFB', '5925A8'), ('FBF1E8', '8A4B0F')]


def _color_dias(dias: int | None) -> tuple[str | None, str, bool]:
    if dias is None:
        return None, TINTA, False
    if dias >= DIAS_ALERTA:
        return COLORES[FALTA]
    if dias >= DIAS_CUIDADO:
        return COLORES[SUBIR]
    return None, TINTA, False


def xlsx_de(filas_: list[dict], hoy: dt.date | None = None) -> bytes:
    hoy = hoy or dt.date.today()
    libro = Libro('Documentación faltante')
    libro.titulo_documento = f'Documentación faltante al {hoy:%d/%m/%Y}'
    columnas = ['Institución', 'Fecha', 'Días', 'Paciente', 'Qué falta'] + COLUMNAS_DOC
    primera_doc = 6  # la columna del primer documento
    n = len(columnas)
    for c, ancho in enumerate(ANCHOS, 1):
        libro.anchos[c] = ancho

    # título, fecha y referencias
    libro.celda(1, 1, 'Documentación faltante', negrita=True, tam=18, color=TINTA)
    libro.combinar(1, 1, n)
    libro.alturas[1] = 30
    cuantos = f"{len(filas_)} caso{'s' if len(filas_) != 1 else ''}"
    grupos = por_institucion(filas_)
    detalle = ' · '.join(f'{nombre} {n}' for nombre, n in grupos)
    libro.celda(2, 1, f'Al {hoy:%d/%m/%Y} · {cuantos}' + (f': {detalle}' if detalle else '')
                + ' · por institución, lo más viejo primero', color=TENUE, tam=11)
    libro.combinar(2, 1, n)
    # las referencias, sobre las columnas de los documentos
    libro.celda(3, primera_doc - 1, 'Referencias', color=TENUE, tam=9, negrita=True, alinear='right')
    referencias = [(FALTA, 'Falta'), (SUBIR, 'Subir: llegó, falta en EvWeb'), (ESTA, '✓  Está'),
                   (NO_HACE_FALTA, '—  No hace falta'), (NO_SE, '?  Cargada a mano')]
    for j, (estado, texto) in enumerate(referencias):
        fondo, color, negrita = COLORES[estado]
        libro.celda(3, primera_doc + j, texto, fondo=fondo, color=color, negrita=negrita, tam=9, alinear='center', ajustar=True,
                    borde=LINEA, cursiva=estado == NO_SE)
    libro.alturas[3] = 28
    libro.alturas[4] = 8

    # la tabla
    cab = 5
    for c, titulo in enumerate(columnas, 1):
        libro.celda(cab, c, titulo, negrita=True, color='FFFFFF', fondo='344054', borde='344054', tam=10,
                    alinear='left' if titulo in ('Institución', 'Paciente', 'Qué falta') else 'center', ajustar=True,
                    sangria=1 if titulo in ('Institución', 'Paciente', 'Qué falta') else 0)
    libro.alturas[cab] = 34
    banda = {nombre: BANDAS[k % len(BANDAS)] for k, (nombre, _) in enumerate(g for g in grupos if g[0] != SIN_INSTITUCION)}
    for k, r in enumerate(filas_):
        fila = cab + 1 + k
        zebra = 'F9FAFB' if k % 2 else None
        base = dict(borde=LINEA, fondo=zebra, color=TINTA, tam=10)
        fondo_inst, color_inst = banda.get(r['Institución'], ('F2F4F7', TENUE))
        libro.celda(fila, 1, r['Institución'], fondo=fondo_inst, color=color_inst, borde=LINEA, tam=10, alinear='left',
                    sangria=1, ajustar=True, negrita=r['Institución'] != SIN_INSTITUCION,
                    cursiva=r['Institución'] == SIN_INSTITUCION)
        if r.get('fecha'):
            libro.celda(fila, 2, r['fecha'], formato='dd/mm/yyyy', alinear='center', **base)
        else:
            libro.celda(fila, 2, r.get('Fecha') or '', alinear='center', **base)
        fondo, color, negrita = _color_dias(r.get('Días'))
        libro.celda(fila, 3, r.get('Días'), borde=LINEA, fondo=fondo or zebra, color=color, negrita=negrita, tam=10,
                    alinear='center')
        libro.celda(fila, 4, r.get('Paciente') or '', negrita=True, alinear='left', sangria=1, **base)
        # en rojo lo que falta; en ámbar si sólo falta subir algo a EvWeb; en gris lo cargado a mano
        color_que = TENUE if r.get('a_mano') else (COLORES[FALTA][1] if r.get('Falta') else COLORES[SUBIR][1])
        libro.celda(fila, 5, r.get('Qué falta') or '', alinear='left', ajustar=True, sangria=1,
                    **{**base, 'color': color_que, 'cursiva': bool(r.get('a_mano'))})
        for j, nombre in enumerate(COLUMNAS_DOC):
            estado = r['docs'].get(nombre, NO_HACE_FALTA)
            fondo, color, negrita = COLORES[estado]
            libro.celda(fila, primera_doc + j, ROTULO[estado], fondo=fondo or zebra, color=color, negrita=negrita, borde=LINEA,
                        tam=10, alinear='center', cursiva=estado == NO_SE)
        largo = len(r.get('Qué falta') or '') > 42 or len(r['Institución']) > 26
        libro.alturas[fila] = 30 if largo else 21
    ultima = cab + max(1, len(filas_))
    if not filas_:
        libro.celda(cab + 1, 1, 'No hay casos con documentación faltante.', color=TENUE, cursiva=True)
        libro.combinar(cab + 1, 1, n)
    libro.fija = cab
    libro.filtro = f'A{cab}:{columna(n)}{ultima}'
    libro.titulos_impresion = (cab, cab)

    # la nota de abajo
    nota = ultima + 2
    libro.celda(nota, 1, 'Reglas: sin protocolo quirúrgico no se envía; en OSEP también hacen falta el SISAO y el n.º '
                'de autorización. «Subir»: el documento llegó al robot pero todavía no está en EvWeb. Institución '
                '«Sin dato»: cargada a mano en EvWeb; aparece la próxima vez que la abras ahí. Los días '
                f'cuentan desde la cirugía: amarillo desde {DIAS_CUIDADO}, rojo desde {DIAS_ALERTA}. '
                'Sin DNI ni n.º de afiliado.', color=TENUE, tam=9, cursiva=True, ajustar=True, vertical='top')
    libro.combinar(nota, 1, n)
    libro.alturas[nota] = 36
    return libro.bytes()


MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def nombre_archivo() -> str:
    return f'documentacion-faltante-{dt.date.today().isoformat()}.xlsx'


def resumen(filas_: list[dict]) -> str:
    """Una línea para Telegram: cuántos, y qué falta más."""
    if not filas_:
        return 'No hay casos con documentación faltante. 👌'
    cuenta: dict[str, int] = {}
    for r in filas_:
        for f in (r['Falta'] or '').split(', '):
            if f and not f.startswith('no sé'):
                cuenta[f] = cuenta.get(f, 0) + 1
    a_mano = sum(1 for r in filas_ if r['a_mano'])
    subir = sum(1 for r in filas_ if r['Falta subir a EvWeb'])
    partes = [f'{n} sin {que}' for que, n in sorted(cuenta.items(), key=lambda kv: -kv[1])]
    if subir:
        partes.append(f'{subir} con documentos para subir a EvWeb')
    if a_mano:
        partes.append(f'{a_mano} cargada{"s" if a_mano > 1 else ""} a mano (sin datos)')
    viejo = max((r['Días'] for r in filas_ if r['Días'] is not None), default=None)
    instituciones = ' · '.join(f'{nombre} {n}' for nombre, n in por_institucion(filas_))
    return (f"📎 <b>Documentación faltante: {len(filas_)} caso{'s' if len(filas_) > 1 else ''}</b>\n"
            + ' · '.join(partes)
            + f'\nPor institución: {instituciones}'
            + (f'\nEl más viejo es de hace {viejo} días.' if viejo is not None else '')
            + '\nTe paso el listado en Excel.')
