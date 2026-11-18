"""Los arreglos de la revisión de seguridad del 17/11/2026. Sin red; datos inventados."""
import datetime as dt
import ssl
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import configurar  # noqa: E402
import robot as rb  # noqa: E402
from nivoevweb import config, entradas, tarjeta  # noqa: E402
from nivoevweb.casos import Almacen  # noqa: E402
from test_dialogo import CHAT, BotFalso, msg  # noqa: E402
from test_robot import pdf_protocolo  # noqa: E402


class ImapQueAnota:
    contextos = []

    def __init__(self, servidor, timeout=None, ssl_context=None):
        ImapQueAnota.contextos.append(ssl_context)

    def login(self, u, c):
        return 'OK', [b'']

    def select(self, c):
        return 'OK', [b'0']

    def uid(self, *a):
        return 'OK', [b'']

    def logout(self):
        pass


class Tls(unittest.TestCase):
    def test_el_mail_verifica_el_certificado(self):
        ImapQueAnota.contextos = []
        with mock.patch.object(entradas.imaplib, 'IMAP4_SSL', ImapQueAnota), \
             mock.patch.object(configurar.imaplib, 'IMAP4_SSL', ImapQueAnota):
            entradas.Casilla('imap.gmail.com', 'yo@gmail.com', 'x').nuevos(lambda d: False)
            configurar.probar_casilla('imap.gmail.com', 'yo@gmail.com', 'x')
        self.assertEqual(len(ImapQueAnota.contextos), 2)
        for ctx in ImapQueAnota.contextos:
            self.assertIsInstance(ctx, ssl.SSLContext)
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(ctx.check_hostname)


class Descargas(unittest.TestCase):
    def test_solo_pdf_con_nombre_de_nivo(self):
        for nombre in ('Preanestesico-202611171428-Prueba_Ana_0.pdf', '202611171652-Prueba Ana.pdf',
                       'Protocolo-202611171652-X.pdf'):
            self.assertTrue(entradas.nombre_de_nivo(nombre), nombre)
        for nombre in ('Sistema_quirurgico_v9.pdf', 'Modulo_hemodialisis.pdf', 'factura_2026.pdf', 'DNI 30111222.pdf'):
            self.assertFalse(entradas.nombre_de_nivo(nombre), nombre)

    def test_descargas_filtra_y_la_carpeta_de_entrada_no(self):
        with tempfile.TemporaryDirectory() as t:
            descargas, entrada = Path(t) / 'Downloads', Path(t) / 'entrada'
            descargas.mkdir()
            entrada.mkdir()
            for d in (descargas, entrada):
                (d / 'cualquiera.pdf').write_bytes(b'%PDF-1.4 x')
                (d / 'Protocolo-202611171652-X.pdf').write_bytes(b'%PDF-1.4 y')
            c = entradas.Carpetas([descargas, entrada], time.time() - 60, sin_filtro=[entrada])
            c.nuevos()  # primera vuelta: anota el tamaño
            nombres = sorted((origen, n) for _, n, origen in c.nuevos())
        self.assertEqual(nombres, [('carpeta:Downloads', 'Protocolo-202611171652-X.pdf'),
                                   ('carpeta:entrada', 'Protocolo-202611171652-X.pdf'),
                                   ('carpeta:entrada', 'cualquiera.pdf')])


class Retencion(unittest.TestCase):
    def test_lo_enviado_viejo_queda_sin_datos_personales(self):
        with tempfile.TemporaryDirectory() as t:
            alm = Almacen(Path(t))
            alm.ingresar_pdf(pdf_protocolo(), 'p.pdf', 'prueba')
            cid = next(iter(alm.casos))
            alm.cambiar_estado(cid, 'enviado')
            self.assertEqual(alm.anonimizar_viejos(dias=10_000), 0)  # todavía no
            # la cirugía del caso sintético es del 16/11/2026: con 0 días de margen ya pasó
            self.assertLess(dt.date(2026, 11, 16), dt.date.today() + dt.timedelta(days=1))
            self.assertEqual(alm.anonimizar_viejos(dias=0), 1)
            self.assertEqual(alm.anonimizar_viejos(dias=0), 0)  # una sola vez
            self.assertNotIn(cid, alm.casos)  # el id viejo llevaba el DNI
            nuevo_id, c = next(iter(alm.casos.items()))
            self.assertTrue(c['anonimizado'])
            self.assertEqual(c['id'], nuevo_id)
            self.assertEqual(set(c['datos']), {'fecha', 'obra_social', 'institucion'})
            self.assertEqual(c['documentos'], [])
            guardado = (Path(t) / 'estado.json').read_text(encoding='utf-8')
            self.assertNotIn('30111222', guardado)  # ni en la clave ni en los datos
            self.assertNotIn('Juana', guardado)

    def test_sueltos_vacios_se_limpian(self):
        with tempfile.TemporaryDirectory() as t:
            alm = Almacen(Path(t))
            (Path(t) / 'pdfs' / 'x.pdf').write_bytes(b'%PDF')
            alm.e['sueltos'] = [{'tipo': 'post', 'archivo': 'x.pdf', 'datos': {'codigos': []}}]
            self.assertEqual(alm.limpiar_sueltos_vacios(), 1)
            self.assertEqual(alm.e['sueltos'], [])
            self.assertFalse((Path(t) / 'pdfs' / 'x.pdf').exists())


class CodigoEnArchivo(unittest.TestCase):
    """Con el robot sin ventana, el código de vinculación lo muestra verificar.py desde un archivo."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._datos = config.DATOS
        config.DATOS = Path(self.tmp.name)
        config.RUTA_CONFIG = config.DATOS / 'config.json'
        config.ENTRADA = config.DATOS / 'entrada'

    def tearDown(self):
        config.DATOS = self._datos
        self.tmp.cleanup()

    def test_el_codigo_queda_en_la_carpeta_de_datos_y_se_borra_al_vincular(self):
        r = rb.Robot(sin_telegram=True)
        r.bot = BotFalso()
        r.codigo = '654321'
        r._anotar_codigo()
        self.assertEqual(config.ruta_vincular().read_text(encoding='utf-8'), '654321')
        self.assertTrue(str(config.ruta_vincular()).startswith(self.tmp.name))  # nunca en la carpeta de verdad
        r.atender(msg('/start 654321'))
        self.assertTrue(r.tg.get('chat_id'))
        self.assertFalse(config.ruta_vincular().exists())


class Vinculacion(unittest.TestCase):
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

    def test_cinco_codigos_equivocados_cambian_el_codigo(self):
        with mock.patch('builtins.print'):
            for i in range(5):
                self.r.atender(msg(f'/start 00000{i}', chat=999))
        self.assertNotEqual(self.r.codigo, '123456')
        self.r.atender(msg('/start 123456', chat=999))  # el viejo ya no sirve
        self.assertIsNone(self.r.tg.get('chat_id'))
        with mock.patch('builtins.print'):
            self.r.atender(msg(f'/start {self.r.codigo}'))
        self.assertEqual(self.r.tg['chat_id'], CHAT)

    def test_no_se_vincula_desde_un_grupo(self):
        self.r.atender({'message': {'chat': {'id': -100, 'type': 'group'}, 'text': '/start 123456'}})
        self.assertIsNone(self.r.tg.get('chat_id'))

    def test_un_nombre_con_signos_no_rompe_los_mensajes(self):
        tarjeta.NOMBRE_EN_TELEGRAM = True  # con el nombre prendido, que es donde pueden aparecer los signos
        self.addCleanup(setattr, tarjeta, 'NOMBRE_EN_TELEGRAM', False)
        self.r.tg['chat_id'] = CHAT
        self.r.ingresar([(pdf_protocolo(), 'p.pdf', 'prueba')])
        cid = next(iter(self.r.alm.casos))
        self.r.alm.corregir(cid, 'nota', 'x')
        self.r.alm.casos[cid]['datos']['paciente'] = 'Pérez <b>&</b>, Ana'
        rotulo = self.r._rotulo(cid)
        self.assertIn('<b>&</b>', rotulo)  # el texto plano (botones) queda tal cual
        import html
        self.assertIn('&lt;b&gt;&amp;&lt;/b&gt;', html.escape(rotulo))


if __name__ == '__main__':
    unittest.main()
