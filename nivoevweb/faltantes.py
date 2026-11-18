"""El listado de casos a los que les falta documentación para enviar a la asociación, para bajar y abrir en Excel.

Qué entra:
- los casos que todavía no se enviaron (sin cargar en EvWeb, o cargados y sin enviar) a los que les falta algo según
  las reglas de Arturo (`Almacen.documentacion`: sin protocolo quirúrgico no se envía; OSEP pide además el SISAO y el
  número de autorización), o con documentos que llegaron y falta subir a EvWeb;
- las intervenciones «SIN ENVIAR» de EvWeb cargadas a mano: de esas el robot no sabe qué documentación tienen.

Sin DNI ni afiliado. El nombre del paciente va si quien pide lo puede ver (en Telegram, según «nombre_en_telegram»).
El archivo es CSV con «;» y UTF-8 con BOM: así lo abre Excel en castellano con un doble clic.
"""
from __future__ import annotations

import csv
import datetime as dt
import io

from . import tarjeta

ESTADO = {'nuevo': 'Sin cargar en EvWeb', 'listo': 'Sin cargar en EvWeb', 'cargado': 'En EvWeb, sin enviar'}
DOCUMENTOS = [('preanestesico', 'Pre'), ('protocolo', 'Protocolo'), ('post', 'Post'), ('quirurgico', 'PQ'),
              ('sisao', 'SISAO')]
COLUMNAS = (['Fecha', 'Días', 'Paciente', 'Obra social', 'Institución', 'Práctica', 'Estado', 'N.º EvWeb', 'Falta',
             'Falta subir a EvWeb'] + [nombre for _, nombre in DOCUMENTOS] + ['Autorización'])


def _fecha(iso: str | None) -> tuple[str, int | None]:
    try:
        f = dt.date.fromisoformat(iso or '')
    except ValueError:
        return iso or '', None
    return f.strftime('%d/%m/%Y'), (dt.date.today() - f).days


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
        fecha, dias = _fecha(v.get('fecha'))
        out.append({
            'Fecha': fecha, 'Días': dias, '_orden': v.get('fecha') or '',
            'Paciente': tarjeta.nombre_de(v) if con_nombre else tarjeta.iniciales_de(v),
            'Obra social': v.get('obra_social') or '', 'Institución': v.get('institucion') or '',
            'Práctica': v.get('practica') or '', 'Estado': ESTADO[caso['estado']], 'N.º EvWeb': caso.get('evweb_id') or '',
            'Falta': ', '.join(doc['falta']),
            'Falta subir a EvWeb': ', '.join(tarjeta.TIPO_CORTO.get(t, t) for t in doc['por_subir']),
            **{nombre: 'Sí' if tipo in tipos else 'No' for tipo, nombre in DOCUMENTOS},
            'Autorización': 'Sí' if v.get('autorizacion') else 'No',
        })
    otras, _ = alm.sin_enviar_en_evweb()
    for i in otras:
        f = i.get('fecha') or ''
        iso = f'{f[6:10]}-{f[3:5]}-{f[:2]}' if len(f) >= 10 else ''
        fecha, dias = _fecha(iso)
        paciente = (i.get('paciente') or i.get('iniciales') or '') if con_nombre else tarjeta.paciente_tg(i)
        out.append({
            'Fecha': fecha, 'Días': dias, '_orden': iso, 'Paciente': paciente, 'Obra social': i.get('obra_social') or '',
            'Institución': '', 'Práctica': '', 'Estado': 'Cargada a mano en EvWeb, sin enviar', 'N.º EvWeb': i.get('id') or '',
            'Falta': 'no sé: la cargaste a mano (revisala en EvWeb)', 'Falta subir a EvWeb': '',
            **{nombre: '' for _, nombre in DOCUMENTOS}, 'Autorización': '',
        })
    out.sort(key=lambda r: r['_orden'])  # lo más viejo primero: es lo que más apura
    return out


def csv_de(filas_: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=';', lineterminator='\r\n')
    w.writerow(COLUMNAS)
    for r in filas_:
        w.writerow(['' if r.get(c) is None else r.get(c) for c in COLUMNAS])
    return ('﻿' + buf.getvalue()).encode('utf-8')


def nombre_archivo() -> str:
    return f'documentacion-faltante-{dt.date.today().isoformat()}.csv'


def resumen(filas_: list[dict]) -> str:
    """Una línea para Telegram: cuántos, y qué falta más."""
    if not filas_:
        return 'No hay casos con documentación faltante. 👌'
    cuenta: dict[str, int] = {}
    for r in filas_:
        for f in (r['Falta'] or '').split(', '):
            if f and not f.startswith('no sé'):
                cuenta[f] = cuenta.get(f, 0) + 1
    a_mano = sum(1 for r in filas_ if r['Falta'].startswith('no sé'))
    subir = sum(1 for r in filas_ if r['Falta subir a EvWeb'])
    partes = [f'{n} sin {que}' for que, n in sorted(cuenta.items(), key=lambda kv: -kv[1])]
    if subir:
        partes.append(f'{subir} con documentos para subir a EvWeb')
    if a_mano:
        partes.append(f'{a_mano} cargada{"s" if a_mano > 1 else ""} a mano (sin datos)')
    viejo = max((r['Días'] for r in filas_ if r['Días'] is not None), default=None)
    return (f"📎 <b>Documentación faltante: {len(filas_)} caso{'s' if len(filas_) > 1 else ''}</b>\n"
            + ' · '.join(partes)
            + (f'\nEl más viejo es de hace {viejo} días.' if viejo is not None else '')
            + '\nTe paso el listado para abrir en Excel.')
