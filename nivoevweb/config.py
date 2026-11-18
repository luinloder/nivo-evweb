"""Dónde vive cada cosa.

- Código: este repositorio.
- Datos (casos, PDF, registro): %LOCALAPPDATA%\\NivoEvweb — en el perfil local de
  Windows, fuera de Drive, OneDrive y el vault. Tienen datos de pacientes.
- Secretos (token del bot, contraseña del mail): Administrador de credenciales de
  Windows, por `keyring`. Nunca en un archivo.
"""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

import keyring

SERVICIO = 'NivoEvweb'
DATOS = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'NivoEvweb'
ENTRADA = DATOS / 'entrada'
RUTA_CONFIG = DATOS / 'config.json'

POR_DEFECTO = {
    'carpetas': [str(Path.home() / 'Downloads'), str(ENTRADA)],
    'imap': None,  # {'servidor': 'imap.gmail.com', 'usuario': '...', 'carpeta': 'INBOX'}
    'cada_cuanto_carpetas': 15,
    'cada_cuanto_mail': 60,
    'dias_de_pdf': 60,
    'puerto_puente': 8765,  # la extensión de Chrome le pide los casos al robot en 127.0.0.1
}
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
