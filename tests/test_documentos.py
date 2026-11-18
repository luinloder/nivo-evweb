"""Protocolo quirúrgico y SISAO: lectura, a qué caso van, Telegram y el recordatorio de lo
que queda sin enviar. Datos inventados; el texto imita lo que devuelve el OCR de Windows."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf as fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import robot as rb  # noqa: E402
from nivoevweb import config, documentos  # noqa: E402
from nivoevweb.casos import Almacen, corto  # noqa: E402
from test_dialogo import CHAT, BotFalso, boton, msg  # noqa: E402
from test_robot import pdf_protocolo  # noqa: E402

# Así lee el OCR un SISAO: «N°» como «NO», y a veces la barra del afiliado como apóstrofo.
SISAO = """SISTEMA DE SALUD OSEP - SISAO
INICIO DE ORDEN DE INTERNACION PROGRAMADA
NO 000000701234
CLINICA DE NARIZ, GARGANTA Y OIDO
Mat 001234 - MÉDICO - CIRUJANO INVENTADO
17-11-2026 11:00:00
3'30111222/02 PRUEBA GOMEZ JUANA
01 03-120205-00 REDUCCION DE FRACTURA"""

PQ = """Clínica de Nariz, Garganta y Oido S.A.
PROTOCOLO QUIRURGICO
Nombres: PRUEBA GOMEZ JUANA ANA
DNI:
30111222
Fecha:
16/11/2026
Intervención: Septumplastia + turbinoplastia"""


def png(texto='foto'):
    d = fitz.open()
    p = d.new_page(width=300, height=200)
    p.insert_text((20, 40), texto)
    return p.get_pixmap().tobytes('png')


class Lectura(unittest.TestCase):
    def test_sisao(self):
        a = documentos.analizar(SISAO)
        self.assertEqual(a['tipo'], 'sisao')
        self.assertEqual(a['autorizacion'], '000000701234')
        self.assertIn('2026-11-17', a['fechas'])
        self.assertTrue(any('30111222' in n for n in a['numeros']))

    def test_pq(self):
        a = documentos.analizar(PQ)
        self.assertEqual(a['tipo'], 'quirurgico')
        self.assertIsNone(a['autorizacion'])
        self.assertIn('2026-11-16', a['fechas'])

    def test_otra_cosa(self):
        self.assertIsNone(documentos.analizar('Factura B  N° 0001-00001234')['tipo'])

    def test_imagen_a_pdf(self):
        pdf = documentos.a_pdf(png())
        with fitz.open(stream=pdf, filetype='pdf') as d:
            self.assertEqual(d.page_count, 1)
        self.assertEqual(documentos.a_pdf(pdf), pdf)

    def test_a_que_caso_va(self):
        a = documentos.analizar(PQ)
        juana = {'documento': '30111222', 'paciente': 'Prueba Gómez, Juana Ana', 'fecha': '2026-11-16'}
        otro = {'documento': '27000111', 'paciente': 'Otro Paciente, Pedro', 'fecha': '2026-11-16'}
        puntajes = [(documentos.puntaje(juana, a), 'juana'), (documentos.puntaje(otro, a), 'otro')]
        self.assertEqual(documentos.elegir_caso(puntajes), 'juana')
        # sin DNI ni nombre que coincidan: no adivina
        self.assertIsNone(documentos.elegir_caso([(documentos.puntaje(otro, a), 'otro')]))


class Almacen_(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.alm = Almacen(Path(self.tmp.name))
        self.alm.ingresar_pdf(pdf_protocolo(), 'p.pdf', 'prueba')  # OSEP, 16/11
        self.cid = next(iter(self.alm.casos))

    def tearDown(self):
        self.tmp.cleanup()

    def test_documentacion_osep(self):
        self.assertEqual(self.alm.documentacion(self.cid)['falta'],
                         ['protocolo quirúrgico', 'SISAO', 'n.º de autorización'])
        self.assertTrue(self.alm.agregar_extra(self.cid, 'sisao', documentos.a_pdf(png()), 'telegram', '000000701234'))
        self.assertFalse(self.alm.agregar_extra(self.cid, 'sisao', documentos.a_pdf(png()), 'telegram'))  # el mismo
        self.assertEqual(self.alm.vista(self.cid)['autorizacion'], '000000701234')
        self.alm.agregar_extra(self.cid, 'quirurgico', documentos.a_pdf(png('pq')), 'telegram')
        self.assertEqual(self.alm.documentacion(self.cid)['falta'], [])

    def test_por_subir_y_subidos(self):
        self.alm.cambiar_estado(self.cid, 'cargado')
        self.alm.agregar_extra(self.cid, 'quirurgico', documentos.a_pdf(png('pq')), 'telegram')
        self.assertIn('quirurgico', self.alm.documentacion(self.cid)['por_subir'])
        self.alm.marcar_subidos(self.cid, ['NIVO_protocolo_2026-11-16_0.pdf', 'NIVO_quirurgico_2026-11-16.pdf'])
        self.assertNotIn('quirurgico', self.alm.documentacion(self.cid)['por_subir'])
        nombres = [self.alm.pdf_para_evweb(self.cid, a['n'])[0] for a in self.alm.archivos(self.cid)]
        self.assertIn('NIVO_quirurgico_2026-11-16.pdf', nombres)

    def test_buscar_por_dni_y_fecha(self):
        self.assertEqual(self.alm.buscar('30111222', '16/11/2026'), self.cid)
        self.assertEqual(self.alm.buscar('30.111.222', ''), self.cid)
        self.assertIsNone(self.alm.buscar('99999999', '16/11/2026'))


class Telegram(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._datos = config.DATOS
        config.DATOS = Path(self.tmp.name)
        config.RUTA_CONFIG = config.DATOS / 'config.json'
        config.ENTRADA = config.DATOS / 'entrada'
        self.r = rb.Robot(sin_telegram=True)
        self.r.bot = BotFalso()
        self.r.tg['chat_id'] = CHAT
        self.r.ingresar([(pdf_protocolo(), 'p.pdf', 'prueba')])
        self.cid = next(iter(self.r.alm.casos))

    def tearDown(self):
        config.DATOS = self._datos
        self.tmp.cleanup()

    def mandar_foto(self, texto, fid='foto1'):
        self.r.bot.archivos[fid] = png(fid)
        with mock.patch.object(documentos, 'texto_de', return_value=texto):
            self.r.atender(msg(photo=[{'file_id': 'chica'}, {'file_id': fid}]))

    def test_sisao_va_solo_a_su_caso(self):
        self.mandar_foto(SISAO.replace('17-11-2026', '16-11-2026'))
        ultimo = self.r.bot.enviados[-1][1]
        self.assertIn('SISAO</b> agregado', ultimo)
        self.assertIn('000000701234', ultimo)
        self.assertNotIn('30111222', ultimo)  # nada de DNI en Telegram
        self.assertEqual(self.r.alm.vista(self.cid)['autorizacion'], '000000701234')
        self.assertIn('SISAO ✓', self.r.bot.enviados[-1][1] if 'Caso NIVO' in self.r.bot.enviados[-1][1]
                      else self.r.bot.editados[-1][2])
        # «Quitar»: se va el documento y la autorización que puso
        k = corto(self.cid)
        clave = next(d['archivo'][:12] for d in self.r.alm.casos[self.cid]['documentos'] if d['tipo'] == 'sisao')
        self.r.atender(boton(f'adjq|{k}|{clave}', 999))
        self.assertFalse(any(d['tipo'] == 'sisao' for d in self.r.alm.casos[self.cid]['documentos']))
        self.assertIsNone(self.r.alm.vista(self.cid).get('autorizacion'))

    def test_documento_dudoso_pregunta_que_es_y_de_que_caso(self):
        self.mandar_foto('una foto borrosa')
        self.assertIn('no reconocí qué es', self.r.bot.enviados[-1][1])
        clave = next(iter(self.r.tg['adjuntos']))
        self.r.atender(boton(f'adj|{clave}|t|quirurgico', 500))
        self.assertIn('¿De qué caso es?', self.r.bot.enviados[-1][1])
        self.r.atender(boton(f'adj|{clave}|c|{corto(self.cid)}', 501))
        self.assertTrue(any(d['tipo'] == 'quirurgico' for d in self.r.alm.casos[self.cid]['documentos']))
        self.assertEqual(self.r.tg['adjuntos'], {})

    def test_no_es_para_evweb_se_borra(self):
        self.mandar_foto('una foto borrosa')
        clave = next(iter(self.r.tg['adjuntos']))
        archivo = config.DATOS / 'pdfs' / self.r.tg['adjuntos'][clave]['archivo']
        self.assertTrue(archivo.exists())
        self.r.atender(boton(f'adj|{clave}|x', 500))
        self.assertFalse(archivo.exists())

    def test_lista_de_evweb_suma_las_cargadas_a_mano(self):
        # antes de leer la lista, avisa que no la leyó
        self.r.sin_enviar(CHAT)
        self.assertIn('Todavía no leí la lista de EvWeb', self.r.bot.enviados[-1][1])
        lista = [
            # el caso del robot (Prueba Gómez, 16/11, OSEP), cargado a mano en EvWeb: pasa a «cargado»
            {'id': '700001', 'fecha': '16/11/2026', 'obra_social': 'OSEP - Efectores Externos', 'importe': '1.000,00',
             'estado': 'SIN ENVIAR', 'apellido': 'prueba', 'iniciales': 'P. G. J.'},
            {'id': '700002', 'fecha': '10/11/2026', 'obra_social': 'OSDE', 'importe': '715.991,00',
             'estado': 'SIN ENVIAR', 'apellido': 'otro', 'iniciales': 'O. P.'},
            {'id': '700003', 'fecha': '09/11/2026', 'obra_social': 'OSPRERA', 'importe': '500,00',
             'estado': 'PENDIENTE', 'apellido': 'tercero', 'iniciales': 'T. X.'},
        ]
        cambios = self.r.alm.registrar_listado(lista)
        self.assertEqual((cambios['cargados'], cambios['enviados']), (1, 0))
        self.assertEqual(self.r.alm.casos[self.cid]['estado'], 'cargado')
        otras, _ = self.r.alm.sin_enviar_en_evweb()
        self.assertEqual([i['id'] for i in otras], ['700002'])
        self.r.sin_enviar(CHAT)
        texto = self.r.bot.enviados[-1][1]
        self.assertIn('En EvWeb sin enviar: 2', texto)
        self.assertIn('Cargadas a mano', texto)
        self.assertIn('O. P. · OSDE · $715.991,00', texto)
        self.assertNotIn('700003', texto)
        # cuando en EvWeb ya no está «SIN ENVIAR», el caso del robot queda enviado
        lista[0]['estado'] = 'PENDIENTE'
        self.assertEqual(self.r.alm.registrar_listado(lista)['enviados'], 1)
        self.assertEqual(self.r.alm.casos[self.cid]['estado'], 'enviado')
        # y si vuelve a estar «SIN ENVIAR» (la reabrieron, o se tocó «Ya la envié» antes de tiempo), EvWeb manda
        lista[0]['estado'] = 'SIN ENVIAR'
        self.assertEqual(self.r.alm.registrar_listado(lista)['reabiertos'], 1)
        self.assertEqual(self.r.alm.casos[self.cid]['estado'], 'cargado')

    def test_recordatorio_y_ya_la_envie(self):
        self.r.alm.cambiar_estado(self.cid, 'cargado')
        self.r.cfg['hora_recordatorio'] = '00:00'
        self.r.recordar_si_toca()
        texto, botones = self.r.bot.enviados[-1][1], self.r.bot.enviados[-1][2]
        self.assertIn('En EvWeb sin enviar: 1', texto)
        self.assertIn('falta protocolo quirúrgico, SISAO, n.º de autorización', texto)
        n = len(self.r.bot.enviados)
        self.r.recordar_si_toca()  # una sola vez por día
        self.assertEqual(len(self.r.bot.enviados), n)
        self.r.atender(boton(botones['inline_keyboard'][0][0]['callback_data'], 600))
        self.assertEqual(self.r.alm.casos[self.cid]['estado'], 'enviado')
        self.assertIn('No queda nada', self.r.bot.editados[-1][2])


# Un PQ de una intervención que Arturo cargó a mano en EvWeb (no pasó por el robot).
PQ_MANUAL = PQ.replace('PRUEBA GOMEZ JUANA ANA', 'INVENTADO TERCERO PEDRO').replace('30111222', '27333444') \
    .replace('16/11/2026', '13/11/2026')
LISTA = [{'id': '614400', 'fecha': '13/11/2026', 'obra_social': 'OSDE', 'importe': '1.000,00',
          'estado': 'SIN ENVIAR', 'apellido': 'inventado', 'iniciales': 'I. T. P.'},
         {'id': '614401', 'fecha': '13/11/2026', 'obra_social': 'OSEP', 'importe': '2.000,00',
          'estado': 'SIN ENVIAR', 'apellido': 'otrapellido', 'iniciales': 'O. A.'}]


class CargadasAMano(Telegram):
    def test_pq_antes_de_la_lista_espera_y_se_engancha_solo(self):
        self.r.alm.cambiar_estado(self.cid, 'enviado')  # que no haya casos del robot para ofrecer
        self.mandar_foto(PQ_MANUAL)
        self.assertIn('no encuentro de qué caso es', self.r.bot.enviados[-1][1])
        self.assertIn('abrí EvWeb', self.r.bot.enviados[-1][1])
        # llega la lista de EvWeb (la lee la extensión) y el robot reintenta solo
        self.r.alm.registrar_listado(LISTA)
        with mock.patch.object(documentos, 'texto_de', return_value=PQ_MANUAL):
            self.r.reintentar_adjuntos()
        ultimo = self.r.bot.enviados[-1][1]
        self.assertIn('Protocolo quirúrgico</b> agregado', ultimo)
        self.assertIn('n.º 614400', ultimo)
        cid = self.r.alm.caso_de_evweb('614400')
        self.assertEqual(cid, 'evweb_614400')
        self.assertTrue(self.r.alm.casos[cid]['manual'])
        self.assertEqual(self.r.alm.documentacion(cid)['falta'], [])
        self.assertEqual(self.r.alm.documentacion(cid)['por_subir'], ['quirurgico'])
        self.assertEqual(self.r.tg['adjuntos'], {})
        # en «Editar» la extensión lo encuentra por el n.º de intervención
        self.assertEqual(self.r.alm.buscar('', '13/11/2026', '614400'), cid)

    def test_con_la_lista_va_directo_y_ofrece_las_cargadas_a_mano(self):
        self.r.alm.registrar_listado(LISTA)
        self.mandar_foto(PQ_MANUAL)
        self.assertIn('n.º 614400', self.r.bot.enviados[-1][1])
        # un documento dudoso ofrece también las cargadas a mano
        self.mandar_foto('PROTOCOLO QUIRURGICO sin nombre legible', fid='foto2')
        botones = [b['text'] for f in self.r.bot.enviados[-1][2]['inline_keyboard'] for b in f]
        self.assertTrue(any('n.º 614401' in b for b in botones))
        clave = next(iter(self.r.tg['adjuntos']))
        self.r.atender(boton(f'adj|{clave}|c|m:614401', 700))
        self.assertTrue(any(d['tipo'] == 'quirurgico' for d in self.r.alm.casos['evweb_614401']['documentos']))


if __name__ == '__main__':
    unittest.main()
