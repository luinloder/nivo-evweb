"""Dónde vive cada cosa.

- Código: este repositorio.
- Datos (casos, PDF, registro): %LOCALAPPDATA%\\NivoEvweb en Windows y ~/Library/Application Support/NivoEvweb
  en Mac — en el perfil local, fuera de Drive, OneDrive y el vault. Tienen datos de pacientes. La variable
  NIVOEVWEB_DATOS la cambia (para probar una instalación sin tocar la de verdad).
- Secretos (token del bot, contraseña del mail): Administrador de credenciales de
  Windows, por `keyring`. Nunca en un archivo.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
from pathlib import Path

import keyring

# El nombre en el almacén de credenciales. NIVOEVWEB_CREDENCIALES lo cambia, para probar sin ver los secretos de verdad.
SERVICIO = os.environ.get('NIVOEVWEB_CREDENCIALES', 'NivoEvweb')
def _carpeta_de_datos() -> Path:
    if os.environ.get('NIVOEVWEB_DATOS'):
        return Path(os.environ['NIVOEVWEB_DATOS'])
    if os.name == 'nt':
        return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'NivoEvweb'
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'NivoEvweb'
    return Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share')) / 'NivoEvweb'


DATOS = _carpeta_de_datos()
ENTRADA = DATOS / 'entrada'
RUTA_CONFIG = DATOS / 'config.json'

POR_DEFECTO = {
    'carpetas': [str(Path.home() / 'Downloads'), str(ENTRADA)],
    'imap': None,  # {'servidor': 'imap.gmail.com', 'usuario': '...', 'carpeta': 'INBOX'}
    'cada_cuanto_carpetas': 15,
    'cada_cuanto_mail': 60,
    'dias_de_pdf': 60,
    'puerto_puente': 8765,  # la extensión de Chrome le pide los casos al robot en 127.0.0.1
    # El nombre del paciente en Telegram: Telegram no cifra los chats con bots (SEGURIDAD.md). Por defecto van las
    # iniciales; quien quiera el nombre lo prende acá (Arturo lo tiene prendido por decisión suya, 17/11/2026).
    'nombre_en_telegram': False,
}
def ruta_vincular() -> Path:
    """El código «/start NNNNNN» mientras el bot no está vinculado (lo lee verificar.py). Se calcula en cada uso:
    las pruebas cambian DATOS."""
    return DATOS / 'vincular.txt'
EXTENSION = DATOS / 'extension'  # la copia que se carga en Chrome, con la clave del puente


def cargar() -> dict:
    DATOS.mkdir(parents=True, exist_ok=True)
    ENTRADA.mkdir(exist_ok=True)
    cfg = dict(POR_DEFECTO)
    if RUTA_CONFIG.exists():
        cfg.update(json.loads(RUTA_CONFIG.read_text(encoding='utf-8-sig')))
    return cfg


def guardar(cfg: dict):
    DATOS.mkdir(parents=True, exist_ok=True)
    RUTA_CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')


def secreto(nombre: str) -> str | None:
    return keyring.get_password(SERVICIO, nombre)


def guardar_secreto(nombre: str, valor: str):
    keyring.set_password(SERVICIO, nombre, valor)


def borrar_secreto(nombre: str):
    try:
        keyring.delete_password(SERVICIO, nombre)
    except keyring.errors.PasswordDeleteError:
        pass


def clave_puente() -> str:
    """La clave que comparten el robot y la extensión. Se crea la primera vez."""
    clave = secreto('puente_clave')
    if not clave:
        clave = secrets.token_urlsafe(32)
        guardar_secreto('puente_clave', clave)
    return clave
