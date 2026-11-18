"""QA visual de la pantalla «Débitos» con datos inventados (nombres falsos)."""
import json
import random
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, r'C:\Proyectos\NivoEvweb')
from nivoevweb import debitos as deb  # noqa: E402
from nivoevweb.casos import Almacen  # noqa: E402

AQUI = Path(__file__).parent
EXT = Path(r'C:\Proyectos\NivoEvweb\extension')
random.seed(7)

NOMBRES = ['GARCIA LUCIA', 'FERNANDEZ TOMAS', 'MARTINEZ SOFIA BELEN', 'LOPEZ MATEO', 'DIAZ VALENTINA', 'ROMERO BENJAMIN',
           'SUAREZ EMMA', 'TORRES JOAQUIN', 'ALVAREZ OLIVIA', 'RUIZ SANTINO', 'FLORES ISABELLA', 'ACOSTA THIAGO',
           'MEDINA CATALINA', 'HERRERA BAUTISTA', 'AGUIRRE MIA', 'MOLINA FELIPE', 'CASTRO AMPARO', 'ORTIZ LORENZO']
OS = ['OSEP - EFECTORES EXTERNOS', 'OSDE', 'Galeno Argentina SA', 'OSPRERA', 'Swiss Medical', 'OSECAC', 'PAMI', 'Medife', 'OSPE']
ADM = ' - RELACIONADOS A ERRORES ADMINISTRATIVOS EN LA CARGA O FACTURACIÓN DE LA PRESTACION'
CRI = ' - RELACIONADOS A LOS CRITERIOS DE LA CARGA DE PRESTACON O DE LA AUDITORIÍA MÉDICA DEL AGENTE FINANCIADOR'
ACU = ' - RELACIONADOS AL ACUERDO VIGENTE, ACTUALIZACION DE VALORES, NAF, ETC.'
MOTIVOS = [
    ('DIFERENCIA DE VALORES' + ACU, []),
    ('DIFERENCIA DE VALORES.' + ACU, []),
    ('DEBITO / EV SIN FIRMA NI ACLARACION DEL AFILIADO' + ADM, [{'descripcion': 'Evaluación Anestesiológica', 'honorario': '21853,00'}]),
    ('NO CORRESP. ARANCEL PEDIATRICO. SOCIO DE 11 AÑOS. NOMENCLADOR VIGENTE CONTEMPLA HASTA LOS 3 AÑOS' + CRI, [{'descripcion': 'Paciente Pediatrico', 'honorario': '90947,85'}]),
    ('AFILIADO VOLUNTARIO. SE REFACTURA CON IVA' + ADM, []),
    ('FACTURAN 090211 CORRESPONDE AL 50% SE ACEPTA DEBITO' + ACU, [{'descripcion': 'TURBINECTOMÍA PARCIAL', 'honorario': '100000,00'}]),
    ('NO ES AFILIADO DE NUESTRA OBRA SOCIAL' + ADM, []),
    ('PRACTICA NO AUTORIZADA' + CRI, []),
    ('FALTA PROTOCOLO QUIRURGICO' + CRI, []),
    ('MOTIVO SIN CATEGORIA DE EVWEB', []),
]

debitos, detalles, refacturadas = [], {}, []
for i in range(46):
    did = str(76000 - i * 37)
    dia = 1 + (i * 7) % 27
    mes_d = 12 - (i // 5) % 12 or 12
    anio = 2026 if i < 30 else 2025
    fi = f'{dia:02d}/{max(1, mes_d - 2):02d}/{anio}'
    fd = f'{min(28, dia + 3):02d}/{mes_d:02d}/{anio}'
    pac = NOMBRES[i % len(NOMBRES)] + (' ' + 'ABCDEFGHIJ'[i % 10] + 'X' if i >= len(NOMBRES) else '')
    os_ = OS[i % len(OS)] if i % 3 else OS[0]
    imp = random.choice([23383.0, 21853.0, 90947.85, 41520.5, 150000.0, 64000.0, 12500.0])
    debitos.append({'id_debito': did, 'id_intervencion': str(600000 - i * 911), 'fecha_debito': fd, 'paciente': pac,
                    'fecha_intervencion': fi, 'obra_social': os_, 'importe': f'{imp:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')})
    if i % 9 != 8:  # algunos sin motivo leído
        motivo, practicas = MOTIVOS[i % len(MOTIVOS)]
        edad = 11 if 'PEDIATRICO' in motivo else (6 if i % 4 == 0 else 40)
        detalles[did] = (motivo, edad, practicas + [{'descripcion': 'Anestesia general', 'honorario': '150000,00'}])
    r = i % 5
    if r in (0, 1, 2):  # refacturado
        refacturadas.append({'id': str(700000 - i * 13), 'paciente': ' '.join(reversed(pac.split()[:2])), 'fecha': fi,
                             'obra_social': os_[:20] + '...', 'importe': debitos[-1]['importe'] if r else f'{imp * 1.21:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.'),
                             'facturada': True, 'cobrada': r != 2})
refacturadas.append({'id': '512345', 'paciente': 'OTRA PERSONA', 'fecha': '01/02/2025', 'obra_social': 'OSDE',
                     'importe': '10.000,00', 'facturada': True, 'cobrada': True})

tmp = Path(tempfile.mkdtemp())
alm = Almacen(tmp)
alm.registrar_debitos(debitos)
for k, (m, e, p) in detalles.items():
    alm.registrar_detalle_debito(k, m, p, e)
alm.registrar_refacturadas(refacturadas)
# matrículas inventadas (como las opciones del filtro de EvWeb); dos débitos quedan sin matrícula
ids = [d['id_intervencion'] for d in debitos[:-2]] + [r['id'] for r in refacturadas]
alm.registrar_matriculas([{'id': '1', 'texto': '1111PRUEBA', 'intervenciones': ids[0::3]},
                          {'id': '2', 'texto': '2222-1 OTRA HU', 'intervenciones': ids[1::3]},
                          {'id': '3', 'texto': '3333', 'intervenciones': ids[2::3]}])
alm.marcar_debito(debitos[4]['id_debito'], 'aceptado')
t = deb.tablero(alm.e['evweb_debitos'])
shutil.rmtree(tmp, ignore_errors=True)

sitio = AQUI / 'sitio'
sitio.mkdir(exist_ok=True)
for f in ('debitos.html', 'debitos.css', 'debitos.js'):
    shutil.copy(EXT / f, sitio / f)
simulado = """
window.__datos = %s;
window.chrome = { runtime: { lastError: null, sendMessage(m, cb) { setTimeout(() => cb({ ok: true, datos: m.tipo === 'debitos' ? window.__datos : {} }), 5); } },
  storage: { local: { async get(k) { return { 'nivoevweb.idUsuario': '520' }; }, async set() {}, async remove() {} }, onChanged: { addListener() {} } },
  tabs: { async create() {} } };
""" % json.dumps(t, ensure_ascii=False)
(sitio / 'simulado.js').write_text(simulado, encoding='utf-8')
html = (sitio / 'debitos.html').read_text(encoding='utf-8').replace('<script src="debitos.js">', '<script src="simulado.js"></script>\n  <script src="debitos.js">')
(sitio / 'debitos.html').write_text(html, encoding='utf-8')
print('items', len(t['items']), 'estados', {e: sum(1 for x in t['items'] if x['estado'] == e) for e in ('pendiente', 'sin_cobrar', 'recuperado', 'aceptado')})
