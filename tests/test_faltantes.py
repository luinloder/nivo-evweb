"""El listado de la documentación faltante: qué entra, el CSV para Excel, el comando /faltantes y el reporte semanal."""
import csv
import datetime as dt
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import robot as rb  # noqa: E402
from nivoevweb import config, faltantes, tarjeta  # noqa: E402
from nivoevweb.casos import Almacen  # noqa: E402
from test_dialogo import CHAT, BotFalso, msg  # noqa: E402
from test_robot import pdf_pre, pdf_protocolo  # noqa: E402


def leer_csv(datos: bytes) -> list[dict]:
    texto = datos.decode('utf-8')
    assert texto.startswith('﻿'), 'sin BOM, Excel lo abre con las tildes rotas'
    return list(csv.DictReader(io.StringIO(texto[1:]), delimiter=';'))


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
        filas = faltantes.filas(self.alm)
        self.assertEqual(len(filas), 1)
        f = filas[0]
        self.assertEqual(f['Falta'], 'protocolo quirúrgico, SISAO, n.º de autorización')
        self.assertEqual((f['Pre'], f['Protocolo'], f['PQ'], f['SISAO']), ('Sí', 'Sí', 'No', 'No'))
        self.assertEqual(f['Estado'], 'Sin cargar en EvWeb')
        self.assertIn('Juana', f['Paciente'])

    def test_sin_dni_ni_afiliado_y_con_iniciales_si_se_pide(self):
        datos = faltantes.csv_de(faltantes.filas(self.alm, con_nombre=False))
        texto = datos.decode('utf-8')
        for prohibido in ('30111222', '998877', 'Juana'):
            self.assertNotIn(prohibido, texto)
        self.assertEqual(leer_csv(datos)[0]['Paciente'], 'J. A. P. G.')

    def test_el_csv_abre_en_excel(self):
        filas = leer_csv(faltantes.csv_de(faltantes.filas(self.alm)))
        self.assertEqual(list(filas[0].keys()), faltantes.COLUMNAS)
        self.assertTrue(faltantes.nombre_archivo().endswith('.csv'))

    def test_completo_no_entra(self):
        self.alm.agregar_extra(self.cid, 'quirurgico', pdf_protocolo(), 'telegram')
        self.alm.agregar_extra(self.cid, 'sisao', pdf_pre(), 'telegram')
        self.alm.corregir(self.cid, 'autorizacion', '123456')
        self.assertEqual(faltantes.filas(self.alm), [])
        self.assertIn('No hay casos', faltantes.resumen([]))

    def test_las_cargadas_a_mano_entran_sin_datos(self):
        self.alm.registrar_listado([{'id': '700001', 'fecha': '10/11/2026', 'paciente': 'Otro Paciente',
                                     'obra_social': 'OSDE', 'estado': 'SIN ENVIAR'}])
        filas = faltantes.filas(self.alm)
        a_mano = [f for f in filas if f['N.º EvWeb'] == '700001']
        self.assertEqual(len(a_mano), 1)
        self.assertTrue(a_mano[0]['Falta'].startswith('no sé'))
        self.assertIn('cargada a mano', faltantes.resumen(filas))

    def test_lo_mas_viejo_primero(self):
        self.alm.registrar_listado([{'id': '700001', 'fecha': '01/01/2020', 'paciente': 'Muy Viejo',
                                     'obra_social': 'OSDE', 'estado': 'SIN ENVIAR'}])
        self.assertEqual(faltantes.filas(self.alm)[0]['N.º EvWeb'], '700001')


class BotConArchivos(BotFalso):
    def __init__(self):
        super().__init__()
        self.documentos = []

    def enviar_documento(self, chat, nombre, datos, texto='', tipo='text/csv'):
        self.documentos.append((chat, nombre, datos, texto))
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

    def test_faltantes_manda_el_listado(self):
        self.r.alm.ingresar_pdf(pdf_protocolo(), 'p.pdf', 'prueba')
        self.r.atender(msg('/faltantes'))
        chat, nombre, datos, texto = self.r.bot.documentos[-1]
        self.assertEqual(chat, CHAT)
        self.assertTrue(nombre.endswith('.csv'))
        self.assertIn('Documentación faltante: 1 caso', texto)
        self.assertNotIn('Juana', datos.decode('utf-8'))  # en Telegram, iniciales salvo que se prenda el nombre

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
