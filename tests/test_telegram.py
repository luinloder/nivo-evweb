"""El cliente real de Telegram, con la conexión simulada (no sale nada a internet)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nivoevweb.telegram import Bot, ErrorTelegram  # noqa: E402


class Respuesta:
    def __init__(self, datos, status=200):
        self.datos, self.status_code = datos, status

    def json(self):
        return self.datos


class Sesion:
    def __init__(self, respuesta):
        self.respuesta, self.llamadas = respuesta, []

    def post(self, url, json=None, timeout=None):
        self.llamadas.append((url.rsplit('/', 1)[-1], json, timeout))
        return self.respuesta


class Cliente(unittest.TestCase):
    def bot(self, datos):
        b = Bot('123:ABC')
        b.s = Sesion(Respuesta(datos))
        return b

    def test_novedades_separa_la_espera_de_telegram_de_la_http(self):
        b = self.bot({'ok': True, 'result': [{'update_id': 1}]})
        self.assertEqual(b.novedades(5, espera=10), [{'update_id': 1}])
        metodo, cuerpo, espera_http = b.s.llamadas[0]
        self.assertEqual(metodo, 'getUpdates')
        self.assertEqual(cuerpo['timeout'], 10)
        self.assertEqual(cuerpo['offset'], 5)
        self.assertGreater(espera_http, 10)

    def test_error_de_telegram(self):
        b = self.bot({'ok': False, 'description': 'Unauthorized'})
        with self.assertRaises(ErrorTelegram):
            b.quien_soy()

    def test_editar_sin_cambios_no_es_error(self):
        b = self.bot({'ok': False, 'description': 'Bad Request: message is not modified'})
        self.assertIsNone(b.editar(1, 2, 'x'))

    def test_el_error_no_muestra_el_token(self):
        b = Bot('999:SECRETO')

        class Caida:
            def post(self, *a, **k):
                import requests
                raise requests.ConnectionError('https://api.telegram.org/bot999:SECRETO/getMe')
        b.s = Caida()
        with self.assertRaises(ErrorTelegram) as ctx:
            b.quien_soy()
        self.assertNotIn('SECRETO', str(ctx.exception))

    def test_despues_de_un_corte_abre_otra_conexion(self):
        import requests
        from urllib3.exceptions import MaxRetryError, NewConnectionError

        b = Bot('999:SECRETO')

        class Rota:
            cerrada = False

            def post(self, *a, **k):
                causa = MaxRetryError(None, 'https://api.telegram.org/bot999:SECRETO/getUpdates',
                                      NewConnectionError(None, 'caída'))
                raise requests.ConnectionError(causa)

            def close(self):
                Rota.cerrada = True
        rota = Rota()
        b.s = rota
        with self.assertRaises(ErrorTelegram) as ctx:
            b.novedades(None, espera=1)
        self.assertTrue(Rota.cerrada)
        self.assertIsNot(b.s, rota)
        self.assertIsInstance(b.s, requests.Session)
        self.assertIn('ConnectionError/NewConnectionError', str(ctx.exception))
        self.assertNotIn('SECRETO', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
