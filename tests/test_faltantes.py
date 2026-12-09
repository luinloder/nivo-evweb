"""El listado de la documentación faltante: qué entra, el Excel con formato, el comando /faltantes y el reporte semanal."""
import datetime as dt
import io
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import robot as rb  # noqa: E402
from nivoevweb import config, faltantes, tarjeta, xlsx  # noqa: E402
from nivoevweb.casos import Almacen  # noqa: E402
from test_dialogo import CHAT, BotFalso, msg  # noqa: E402
from test_robot import pdf_pre, pdf_protocolo  # noqa: E402

F = faltantes


def hoja(datos: bytes) -> str:
    """El XML de la hoja. Antes, comprueba que el .xlsx sea un zip con todas sus partes bien formadas."""
    with zipfile.ZipFile(io.BytesIO(datos)) as z:
        nombres = set(z.namelist())
        for parte in ('[Content_Types].xml', '_rels/.rels', 'xl/workbook.xml', 'xl/_rels/workbook.xml.rels',
                      'xl/styles.xml', 'xl/worksheets/sheet1.xml'):
            assert parte in nombres, parte
        for n in nombres:
            ET.fromstring(z.read(n))  # cada parte es XML bien formado
        return z.read('xl/worksheets/sheet1.xml').decode('utf-8')


class Listado(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.alm = Almacen(Path(self.tmp.name))
        self.alm.ingresar_pdf(pdf_pre(), 'pre.pdf', 'prueba')
        self.alm.ingresar_pdf(pdf_protocolo(), 'proto.pdf', 'prueba')  # OSEP: falta PQ, SISAO y autorización
        self.cid = next(iter(self.alm.casos))

    def tearDown(self):
        self.tmp.cleanup()

    def test_un_caso_de_osep_sin_pq_ni_sisao(self):
        filas = F.filas(self.alm)
        self.assertEqual(len(filas), 1)
        f = filas[0]
        self.assertEqual(f['Falta'], 'protocolo quirúrgico, SISAO, n.º de autorización')
        self.assertEqual(f['Qué falta'], 'Protocolo quirúrgico · SISAO · N.º de autorización')
        self.assertEqual(f['docs'], {'Preanestésico': F.ESTA, 'Protocolo anestésico': F.ESTA, 'Post': F.NO_HACE_FALTA,
                                     'Protocolo quirúrgico': F.FALTA, 'SISAO': F.FALTA, 'Autorización': F.FALTA})
        self.assertIn('Juana', f['Paciente'])
        self.assertIsInstance(f['fecha'], dt.date)

    def test_lo_que_falta_subir_a_evweb(self):
        self.alm.cambiar_estado(self.cid, 'cargado')  # en EvWeb, con los PDF sin subir
        f = F.filas(self.alm)[0]
        self.assertEqual((f['docs']['Preanestésico'], f['docs']['Protocolo anestésico']), (F.SUBIR, F.SUBIR))
        self.assertTrue(f['Qué falta'].endswith('Subir a EvWeb: preanestésico, protocolo anestésico'))

    def test_el_excel_trae_institucion_fecha_paciente_y_documentos(self):
        texto = hoja(F.xlsx_de(F.filas(self.alm)))
        for columna in ['Institución', 'Fecha', 'Días', 'Paciente', 'Qué falta'] + F.COLUMNAS_DOC:
            self.assertIn(f'>{columna}<', texto)
        v = self.alm.vista(self.cid)
        fuera = ['Obra social', 'Práctica', '$'] + [v[c] for c in ('obra_social', 'practica') if v.get(c)]
        self.assertGreater(len(fuera), 3)  # el caso de prueba trae obra social o práctica
        datos = re.search(r'<row r="5".*?</row><row r="6".*?</row>', texto).group(0)  # los títulos y la fila del caso
        for x in fuera:
            self.assertNotIn(x, datos)
        self.assertIn('>Clínica Prueba<', datos)
        self.assertIn('Clínica Prueba 1', texto)  # el subtítulo cuenta por institución
        self.assertIn('state="frozen"', texto)
        self.assertIn('<autoFilter ref="A5:K6"/>', texto)
        self.assertTrue(F.nombre_archivo().endswith('.xlsx'))

    def test_sin_dni_ni_afiliado_y_con_iniciales_si_se_pide(self):
        texto = hoja(F.xlsx_de(F.filas(self.alm, con_nombre=False)))
        for prohibido in ('30111222', '998877', 'Juana'):
            self.assertNotIn(prohibido, texto)
        self.assertIn('J. A. P. G.', texto)

    def test_completo_no_entra(self):
        self.alm.agregar_extra(self.cid, 'quirurgico', pdf_protocolo(), 'telegram')
        self.alm.agregar_extra(self.cid, 'sisao', pdf_pre(), 'telegram')
        self.alm.corregir(self.cid, 'autorizacion', '123456')
        self.assertEqual(F.filas(self.alm), [])
        self.assertIn('No hay casos', F.resumen([]))
        self.assertIn('No hay casos', hoja(F.xlsx_de([])))

    def test_las_cargadas_a_mano_entran_sin_datos(self):
        self.alm.registrar_listado([{'id': '700001', 'fecha': '10/11/2026', 'paciente': 'Otro Paciente',
                                     'obra_social': 'OSDE', 'estado': 'SIN ENVIAR'}])
        filas = F.filas(self.alm)
        a_mano = [f for f in filas if f['evweb_id'] == '700001']
        self.assertEqual(len(a_mano), 1)
        self.assertTrue(a_mano[0]['a_mano'])
        self.assertEqual(set(a_mano[0]['docs'].values()), {F.NO_SE})
        self.assertIn('cargada a mano', F.resumen(filas))
        hoja(F.xlsx_de(filas))

    def test_por_institucion_y_lo_mas_viejo_primero(self):
        self.alm.registrar_listado([
            {'id': '700001', 'fecha': '01/01/2020', 'paciente': 'Muy Viejo', 'obra_social': 'OSDE', 'estado': 'SIN ENVIAR'},
            {'id': '700002', 'fecha': '01/01/2021', 'paciente': 'Otro Viejo', 'obra_social': 'OSDE', 'estado': 'SIN ENVIAR'}])
        orden = lambda: [(f['evweb_id'], f['Institución']) for f in F.filas(self.alm)]  # noqa: E731
        # las cargadas a mano no traen institución: van al final, en «Sin dato», lo más viejo primero
        self.assertEqual(orden(), [('', 'Clínica Prueba'), ('700001', 'Sin dato'), ('700002', 'Sin dato')])
        # la extensión la leyó en EvWeb, sin equivalencia aprendida: el nombre de EvWeb sin el código
        self.alm.registrar_sanatorios({'700002': {'id': '70', 'texto': '70 - CLINICA ORL'}})
        self.assertEqual(orden(), [('700002', 'CLINICA ORL'), ('', 'Clínica Prueba'), ('700001', 'Sin dato')])
        # con la equivalencia aprendida al cargar, el nombre de NIVO: queda en el mismo grupo, por fecha
        self.alm.e.setdefault('equivalencias', {})['sanatorio'] = {'clinica prueba': {'id': '70', 'texto': '70 - CLINICA ORL'}}
        self.assertEqual(orden(), [('700002', 'Clínica Prueba'), ('', 'Clínica Prueba'), ('700001', 'Sin dato')])
        self.assertIn('Por institución: Clínica Prueba 2 · Sin dato 1', F.resumen(F.filas(self.alm)))

    def test_que_sanatorios_faltan_leer_en_evweb(self):
        self.alm.registrar_listado([{'id': '700001', 'fecha': '10/11/2026', 'paciente': 'Otro Paciente',
                                     'obra_social': 'OSDE', 'estado': 'SIN ENVIAR'},
                                    {'id': '700003', 'fecha': '10/11/2026', 'paciente': 'Ya Enviada',
                                     'obra_social': 'OSDE', 'estado': 'ENVIADA'}])
        self.assertEqual(self.alm.faltan_sanatorio(), ['700001'])  # sólo las sin enviar de las que no se sabe
        self.alm.registrar_sanatorios({'700001': None})  # la página no lo mostró: se vuelve a probar mañana
        self.assertEqual(self.alm.faltan_sanatorio(), [])
        self.alm.e['sanatorios_evweb']['700001']['cuando'] = '2026-01-01T00:00:00'
        self.assertEqual(self.alm.faltan_sanatorio(), ['700001'])
        self.assertEqual(self.alm.registrar_sanatorios({'700001': {'id': '70', 'texto': '70 - CLINICA ORL'}, 'x': {}}), 1)
        self.assertEqual(self.alm.faltan_sanatorio(), [])
        self.assertEqual(self.alm.institucion_de(evweb_id='700001'), 'CLINICA ORL')
        # un caso del robot con institución en el PDF no se pregunta
        self.alm.casos[self.cid]['evweb_id'] = '700004'
        self.alm.registrar_listado([{'id': '700004', 'fecha': '10/11/2026', 'paciente': 'X', 'obra_social': 'OSEP',
                                     'estado': 'SIN ENVIAR'}])
        self.assertEqual(self.alm.faltan_sanatorio(), [])


class Xlsx(unittest.TestCase):
    def test_columnas_fechas_y_caracteres(self):
        self.assertEqual([xlsx.columna(n) for n in (1, 10, 26, 27, 28)], ['A', 'J', 'Z', 'AA', 'AB'])
        libro = xlsx.Libro('Prueba')
        libro.celda(1, 1, dt.date(2026, 12, 2), formato='dd/mm/yyyy')
        libro.celda(1, 2, 'con <menor> & control \x07')
        libro.celda(1, 3, 41)
        texto = hoja(libro.bytes())
        self.assertIn('<v>46358</v>', texto)  # el número de serie de Excel para el 02/12/2026
        self.assertIn('con &lt;menor&gt; &amp; control ', texto)
        self.assertIn('<v>41</v>', texto)

    def test_los_estilos_no_se_repiten(self):
        libro = xlsx.Libro('Prueba')
        a = libro.estilos.indice(negrita=True, fondo='FDE2E1')
        b = libro.estilos.indice(negrita=True, fondo='#fde2e1')
        self.assertEqual(a, b)
        self.assertNotEqual(a, libro.estilos.indice(negrita=False, fondo='FDE2E1'))


class BotConArchivos(BotFalso):
    def __init__(self):
        super().__init__()
        self.documentos = []

    def enviar_documento(self, chat, nombre, datos, texto='', tipo='text/csv'):
        self.documentos.append((chat, nombre, datos, texto, tipo))
        return {'message_id': 1}


class Telegram(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._datos = config.DATOS
        config.DATOS = Path(self.tmp.name)
        config.RUTA_CONFIG = config.DATOS / 'config.json'
        config.ENTRADA = config.DATOS / 'entrada'
        self.r = rb.Robot(sin_telegram=True)
        self.r.bot = BotConArchivos()
        self.r.tg['chat_id'] = CHAT

    def tearDown(self):
        config.DATOS = self._datos
        tarjeta.NOMBRE_EN_TELEGRAM = False
        self.tmp.cleanup()

    def test_faltantes_manda_el_excel(self):
        self.r.alm.ingresar_pdf(pdf_protocolo(), 'p.pdf', 'prueba')
        self.r.atender(msg('/faltantes'))
        chat, nombre, datos, texto, tipo = self.r.bot.documentos[-1]
        self.assertEqual(chat, CHAT)
        self.assertTrue(nombre.endswith('.xlsx'))
        self.assertEqual(tipo, F.MIME)
        self.assertIn('Documentación faltante: 1 caso', texto)
        self.assertNotIn('Juana', hoja(datos))  # en Telegram, iniciales salvo que se prenda el nombre

    def test_sin_faltantes_contesta_sin_archivo(self):
        self.r.atender(msg('/faltantes'))
        self.assertEqual(self.r.bot.documentos, [])
        self.assertIn('No hay casos', self.r.bot.enviados[-1][1])

    def test_el_reporte_semanal_sale_una_vez_y_no_si_no_hay_nada(self):
        self.r.cfg['hora_recordatorio'] = '00:00'
        self.r.cfg['dia_reporte_faltantes'] = dt.date.today().weekday()
        self.r.reportar_faltantes_si_toca()
        self.assertEqual(self.r.bot.documentos, [])  # sin nada que reportar, no manda nada
        self.r.tg.pop('reporte_faltantes')
        self.r.alm.ingresar_pdf(pdf_protocolo(), 'p.pdf', 'prueba')
        self.r.reportar_faltantes_si_toca()
        self.r.reportar_faltantes_si_toca()
        self.assertEqual(len(self.r.bot.documentos), 1)


if __name__ == '__main__':
    unittest.main()
