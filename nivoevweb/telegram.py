"""Cliente mínimo de la Bot API de Telegram, con `requests` y sondeo largo.

No usa webhooks: el robot corre en la PC, detrás de la red de la casa, y le pregunta
a Telegram cada pocos segundos si hay mensajes nuevos.
"""
from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger('nivoevweb.telegram')


class ErrorTelegram(Exception):
    pass


def _motivo(ex: Exception) -> str:
    """El tipo del error y su causa, sin el mensaje: el mensaje trae la URL, que lleva el token."""
    razon = getattr(ex.args[0], 'reason', None) if ex.args else None
    return type(ex).__name__ + (f'/{type(razon).__name__}' if razon is not None else '')


class Bot:
    def __init__(self, token: str):
        self.base = f'https://api.telegram.org/bot{token}/'
        self.s = requests.Session()

    def _renovar(self):
        """Después de un corte, la conexión guardada puede quedar rota y fallar en cada intento
        (pasó el 17/11: más de una hora sin Telegram). Se descarta y se abre otra."""
        try:
            self.s.close()
        except Exception:
            pass
        self.s = requests.Session()

    def _llamar(self, metodo: str, espera_http: float = 30, **params):
        try:
            r = self.s.post(self.base + metodo, json=params, timeout=espera_http)
        except requests.RequestException as ex:
            self._renovar()
            raise ErrorTelegram(f'{metodo}: sin conexión ({_motivo(ex)})') from None
        return self._resultado(metodo, r)

    def enviar_documento(self, chat_id: int, nombre: str, datos: bytes, texto: str = '',
                         tipo: str = 'text/csv') -> dict:
        """Un archivo, con su leyenda. sendDocument no acepta el contenido en JSON: va como formulario."""
        try:
            r = self.s.post(self.base + 'sendDocument', timeout=60,
                            data={'chat_id': chat_id, 'caption': texto[:1000], 'parse_mode': 'HTML'},
                            files={'document': (nombre, datos, tipo)})
        except requests.RequestException as ex:
            self._renovar()
            raise ErrorTelegram(f'sendDocument: sin conexión ({_motivo(ex)})') from None
        return self._resultado('sendDocument', r)

    def _resultado(self, metodo: str, r):
        try:
            datos = r.json()
        except ValueError:
            raise ErrorTelegram(f'{metodo}: respuesta inválida ({r.status_code})') from None
        if not datos.get('ok'):
            desc = datos.get('description', '')
            # Editar con el mismo texto no es un error que importe.
            if 'message is not modified' in desc:
                return None
            raise ErrorTelegram(f'{metodo}: {desc}')
        return datos['result']

    def quien_soy(self) -> dict:
        return self._llamar('getMe')

    def novedades(self, offset: int | None, espera: int = 20) -> list[dict]:
        params = {'timeout': espera, 'allowed_updates': ['message', 'callback_query']}
        if offset is not None:
            params['offset'] = offset
        return self._llamar('getUpdates', espera_http=espera + 10, **params) or []

    def enviar(self, chat_id: int, texto: str, botones: dict | None = None) -> dict:
        params = {'chat_id': chat_id, 'text': texto, 'parse_mode': 'HTML', 'disable_web_page_preview': True}
        if botones:
            params['reply_markup'] = botones
        return self._llamar('sendMessage', **params)

    def editar(self, chat_id: int, mensaje_id: int, texto: str, botones: dict | None = None):
        params = {'chat_id': chat_id, 'message_id': mensaje_id, 'text': texto, 'parse_mode': 'HTML',
                  'disable_web_page_preview': True}
        if botones:
            params['reply_markup'] = botones
        return self._llamar('editMessageText', **params)

    def responder_boton(self, callback_id: str, texto: str = ''):
        try:
            self._llamar('answerCallbackQuery', callback_query_id=callback_id, text=texto[:190])
        except ErrorTelegram as ex:  # un botón viejo ya vencido no es grave
            log.debug('answerCallbackQuery: %s', ex)

    def bajar_archivo(self, file_id: str) -> bytes:
        info = self._llamar('getFile', file_id=file_id)
        url = self.base.replace('/bot', '/file/bot') + info['file_path']
        for intento in range(3):
            try:
                r = self.s.get(url, timeout=60)
                r.raise_for_status()
                return r.content
            except requests.RequestException:
                self._renovar()
                time.sleep(2 * (intento + 1))
        raise ErrorTelegram('getFile: no se pudo bajar el archivo')
