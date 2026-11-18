"""El diálogo con Telegram, con un bot simulado (no sale nada a internet)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import robot as rb  # noqa: E402
from nivoevweb import config  # noqa: E402
from nivoevweb.casos import corto  # noqa: E402
from test_robot import pdf_protocolo  # noqa: E402

CHAT = 777


class BotFalso:
    def __init__(self):
        self.enviados, self.editados, self.archivos = [], [], {}
        self.n = 100

    def quien_soy(self):
        return {'username': 'prueba_bot'}

    def enviar(self, chat, texto, botones=None):
        self.n += 1
        self.enviados.append((chat, texto, botones))
        return {'message_id': self.n}

    def editar(self, chat, mid, texto, botones=None):
        self.editados.append((chat, mid, texto, botones))

    def responder_boton(self, cid, texto=''):
        pass

    def bajar_archivo(self, file_id):
        return self.archivos[file_id]


def msg(texto=None, chat=CHAT, **extra):
    m = {'chat': {'id': chat}, **extra}
    if texto is not None:
        m['text'] = texto
    return {'message': m}


def boton(data, mid):
    return {'callback_query': {'id': 'q', 'data': data, 'message': {'chat': {'id': CHAT}, 'message_id': mid}}}


class Dialogo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._datos = config.DATOS
        config.DATOS = Path(self.tmp.name)
        config.RUTA_CONFIG = config.DATOS / 'config.json'
        config.ENTRADA = config.DATOS / 'entrada'
        self.r = rb.Robot(sin_telegram=True)
        self.r.bot = BotFalso()
        self.r.codigo = '123456'

    def tearDown(self):
        config.DATOS = self._datos
        self.tmp.cleanup()

    def test_flujo_completo(self):
        r, bot = self.r, self.r.bot
        # Un desconocido no vincula; el código correcto sí.
        r.atender(msg('/start 000000', chat=999))
        self.assertIsNone(r.tg.get('chat_id'))
        r.atender(msg('/start 123456'))
        self.assertEqual(r.tg['chat_id'], CHAT)
        # Llega un PDF por Telegram -> tarjeta con botones.
        bot.archivos['f1'] = pdf_protocolo(con_codigos=False)
        r.atender(msg(document={'file_id': 'f1', 'file_name': 'x.pdf', 'mime_type': 'application/pdf'}))
        tarjeta_msg = [e for e in bot.enviados if e[2] and 'inline_keyboard' in e[2]][-1]
        self.assertIn('Caso NIVO', tarjeta_msg[1])
        self.assertNotIn('30111222', tarjeta_msg[1])
        cid = next(iter(r.alm.casos))
        mid = r.alm.casos[cid]['mensaje_id']
        c = corto(cid)
        # Corregir la autorización.
        r.atender(boton(f'cor|{c}', mid))
        r.atender(boton(f'campo|{c}|autorizacion', mid))
        r.atender(msg('AUT-998'))
        self.assertEqual(r.alm.vista(cid)['autorizacion'], 'AUT-998')
        self.assertIn('AUT-998', bot.editados[-1][2])
        # Aprobar.
        r.atender(boton(f'ok|{c}', mid))
        self.assertEqual(r.alm.casos[cid]['estado'], 'listo')
        # Pendientes y resumen.
        r.atender(msg('/pendientes'))
        self.assertIn('No hay casos sin revisar', bot.enviados[-1][1])
        r.atender(msg('/resumen'))
        self.assertIn('Para cargar en EvWeb: 1', bot.enviados[-1][1])
        # Un chat ajeno, ya vinculado el robot, no puede tocar nada.
        r.atender({'callback_query': {'id': 'q', 'data': f'ign|{c}',
                                      'message': {'chat': {'id': 999}, 'message_id': mid}}})
        self.assertEqual(r.alm.casos[cid]['estado'], 'listo')

    def test_pdf_que_no_es_de_nivo(self):
        import pymupdf as fitz
        d = fitz.open()
        d.new_page().insert_text((50, 50), 'Factura B')
        r, bot = self.r, self.r.bot
        r.atender(msg('/start 123456'))
        bot.archivos['f2'] = d.tobytes()
        from unittest import mock
        from nivoevweb import documentos
        with mock.patch.object(documentos, 'texto_de', return_value='Factura B'):
            r.atender(msg(document={'file_id': 'f2', 'file_name': 'f.pdf', 'mime_type': 'application/pdf'}))
        # No es de NIVO ni se reconoce: pregunta si es PQ, SISAO o nada.
        self.assertIn('no reconocí qué es', bot.enviados[-1][1])
        self.assertEqual(r.alm.casos, {})
        self.assertEqual(len(r.tg['adjuntos']), 1)


if __name__ == '__main__':
    unittest.main()
