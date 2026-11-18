"""La casilla de mail y la lectura de la contraseña de aplicación, sin red."""
import email.message
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import configurar  # noqa: E402
from nivoevweb import entradas  # noqa: E402
from robot import es_de_nivo  # noqa: E402
from test_robot import pdf_protocolo  # noqa: E402

import pymupdf as fitz  # noqa: E402


def mail_con_pdf(datos, nombre='reporte.pdf'):
    m = email.message.EmailMessage()
    m['Subject'] = 'Reporte'
    m.set_content('adjunto')
    m.add_attachment(datos, maintype='application', subtype='pdf', filename=nombre)
    return m.as_bytes()


class ImapFalso:
    buzon: dict = {}
    marcados: list = []
    buscados: list = []

    def __init__(self, servidor, timeout=None, ssl_context=None):
        pass

    def login(self, u, c):
        return 'OK', [b'']

    def select(self, carpeta):
        return 'OK', [b'1']

    def uid(self, cmd, *args):
        if cmd == 'search':
            ImapFalso.buscados.append(args)
            return 'OK', [b' '.join(ImapFalso.buzon.keys())]
        if cmd == 'fetch':
            return 'OK', [(b'1 (BODY[] {1}', ImapFalso.buzon[args[0]])]
        if cmd == 'store':
            ImapFalso.marcados.append(args[0])
            return 'OK', [b'']

    def logout(self):
        pass


class Casilla(unittest.TestCase):
    def test_marca_solo_los_de_nivo_y_no_rebaja_los_otros(self):
        otro = fitz.open()
        otro.new_page().insert_text((50, 50), 'Factura B')
        ImapFalso.buzon = {b'1': mail_con_pdf(pdf_protocolo()), b'2': mail_con_pdf(otro.tobytes())}
        ImapFalso.marcados, ImapFalso.buscados = [], []
        with mock.patch.object(entradas.imaplib, 'IMAP4_SSL', ImapFalso):
            c = entradas.Casilla('imap.gmail.com', 'yo@gmail.com', 'x')
            lote = c.nuevos(es_de_nivo)
            self.assertEqual(len(lote), 1)
            self.assertEqual(ImapFalso.marcados, [b'1'])
            self.assertIn(b'2', c.vistos)
            self.assertEqual(ImapFalso.buscados[0][1], 'X-GM-RAW')  # Gmail filtra en el servidor
            ImapFalso.buzon.pop(b'1')
            self.assertEqual(c.nuevos(es_de_nivo), [])  # el 2 no se vuelve a bajar


class ClaveApp(unittest.TestCase):
    def test_formatos(self):
        self.assertEqual(configurar.extraer_clave_app('abcd efgh ijkl mnop'), 'abcdefghijklmnop')
        self.assertEqual(configurar.extraer_clave_app(' abcd\xa0efgh\xa0ijkl\xa0mnop\n'), 'abcdefghijklmnop')
        self.assertEqual(configurar.extraer_clave_app('ABCDEFGHIJKLMNOP'), 'abcdefghijklmnop')
        self.assertIsNone(configurar.extraer_clave_app('hola'))
        self.assertIsNone(configurar.extraer_clave_app('123456789:' + 'A' * 35))


if __name__ == '__main__':
    unittest.main()
