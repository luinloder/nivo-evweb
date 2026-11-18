"""Revisa la instalación paso por paso y dice qué falta. No cambia nada y no muestra ningún secreto.

    uv run python verificar.py          para leer
    uv run python verificar.py --json   para la IA que guía la instalación (ver AGENTS.md)

Sale con 0 si está todo lo necesario, y con 1 si falta algo.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nivoevweb import config  # noqa: E402

TAREA = 'Robot NIVO EvWeb'
REPO = Path(__file__).resolve().parent


def paso(clave, titulo, ok, detalle='', hacer='', obligatorio=True):
    return {'clave': clave, 'titulo': titulo, 'ok': ok, 'detalle': detalle, 'hacer': hacer, 'obligatorio': obligatorio}


def entorno():
    try:
        import keyring  # noqa: F401
        import pymupdf
        import requests  # noqa: F401
        return paso('entorno', 'Python y librerías', True,
                    f'Python {sys.version.split()[0]} · PyMuPDF {pymupdf.VersionBind}')
    except ImportError as e:
        return paso('entorno', 'Python y librerías', False, str(e), 'Correr el instalador (instalar.ps1).')


def datos():
    try:
        config.DATOS.mkdir(parents=True, exist_ok=True)
        prueba = config.DATOS / '.escritura'
        prueba.write_text('ok', encoding='utf-8')
        prueba.unlink()
        return paso('datos', 'Carpeta de datos', True, str(config.DATOS))
    except OSError as e:
        return paso('datos', 'Carpeta de datos', False, f'{config.DATOS}: {e}', 'Revisar permisos de esa carpeta.')


def carpetas(cfg):
    faltan = [c for c in cfg['carpetas'] if not Path(c).is_dir()]
    if faltan:
        return paso('carpetas', 'Carpetas donde llegan los PDF de NIVO', False, 'No existen: ' + ', '.join(faltan),
                    'Corregir «carpetas» en config.json de la carpeta de datos.')
    return paso('carpetas', 'Carpetas donde llegan los PDF de NIVO', True, ', '.join(cfg['carpetas']))


def estado_guardado() -> dict:
    p = config.DATOS / 'estado.json'
    try:
        return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def bot():
    if not config.secreto('telegram_token'):
        return paso('bot', 'Bot de Telegram', False, 'Todavía no hay token guardado.',
                    'Crear el bot en @BotFather, copiar el token y correr: uv run python configurar.py')
    return paso('bot', 'Bot de Telegram', True, 'Token guardado en el almacén de credenciales del sistema.')


def vinculo(robot_ok: bool, hay_bot: bool):
    if (estado_guardado().get('telegram') or {}).get('chat_id'):
        return paso('vinculo', 'Telegram vinculado a tu chat', True)
    if not hay_bot:
        return paso('vinculo', 'Telegram vinculado a tu chat', False, 'Primero hace falta el bot.',
                    'Primero, el bot de Telegram (el paso anterior).')
    if config.ruta_vincular().exists():
        codigo = config.ruta_vincular().read_text(encoding='utf-8').strip()
        return paso('vinculo', 'Telegram vinculado a tu chat', False, 'El bot espera el código de vinculación.',
                    f'En Telegram, abrir el bot y mandarle exactamente: /start {codigo}')
    return paso('vinculo', 'Telegram vinculado a tu chat', False, 'El robot todavía no generó el código.',
                'Arrancar el robot (el arranque automático o iniciar.ps1) y volver a verificar.' if not robot_ok else
                'Volver a verificar en unos segundos.')


def robot():
    cfg = config.cargar()
    clave = config.secreto('puente_clave')  # sin crearla: verificar no cambia nada
    if not clave:
        return paso('robot', 'Robot andando (puente para la extensión)', False, 'Falta la clave del puente.',
                    'Correr: uv run python instalar_extension.py')
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{int(cfg['puerto_puente'])}/estado", headers={'X-Clave': clave})
        with urllib.request.urlopen(req, timeout=4) as r:
            v = json.loads(r.read().decode('utf-8'))
        return paso('robot', 'Robot andando (puente para la extensión)', True, f"versión {v.get('version', '¿?')}")
    except Exception as e:  # noqa: BLE001 — cualquier falla es «no anda»
        return paso('robot', 'Robot andando (puente para la extensión)', False, f'No responde ({type(e).__name__}).',
                    'Arrancar el robot: el arranque automático (instalar.ps1) o, para ver qué pasa, iniciar.ps1.')


def arranque():
    if os.name == 'nt':
        r = subprocess.run(['schtasks', '/Query', '/TN', TAREA], capture_output=True, text=True)
        ok = r.returncode == 0
        return paso('arranque', 'Arranque automático al iniciar sesión', ok,
                    f'Tarea «{TAREA}» del Programador de tareas' if ok else 'No está la tarea.',
                    '' if ok else 'Correr instalar.ps1 (o instalar_inicio.ps1).', obligatorio=False)
    plist = Path.home() / 'Library' / 'LaunchAgents' / 'ar.ama.nivoevweb.plist'
    return paso('arranque', 'Arranque automático al iniciar sesión', plist.exists(), str(plist),
                '' if plist.exists() else 'Todavía no hay instalador para Mac.', obligatorio=False)


def perfiles_de_chrome():
    if os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA', '')) / 'Google' / 'Chrome' / 'User Data'
    elif sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support' / 'Google' / 'Chrome'
    else:
        base = Path.home() / '.config' / 'google-chrome'
    return [p for p in base.glob('*') if (p / 'Secure Preferences').exists()] if base.exists() else []


def extension():
    carpeta = config.EXTENSION
    if not (carpeta / 'manifest.json').exists() or not (carpeta / 'clave.json').exists():
        return paso('extension', 'Extensión de Chrome', False, 'Falta la copia de la extensión.',
                    'Correr: uv run python instalar_extension.py')
    version = json.loads((carpeta / 'manifest.json').read_text(encoding='utf-8')).get('version')
    del_repo = json.loads((REPO / 'extension' / 'manifest.json').read_text(encoding='utf-8')).get('version')
    if version != del_repo:
        return paso('extension', 'Extensión de Chrome', False, f'La copia es la {version} y el código, la {del_repo}.',
                    'Correr: uv run python instalar_extension.py, y tocar ↻ en chrome://extensions.')
    destino = os.path.normcase(os.path.abspath(carpeta))
    for perfil in perfiles_de_chrome():
        try:
            prefs = json.loads((perfil / 'Secure Preferences').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        for ext in ((prefs.get('extensions') or {}).get('settings') or {}).values():
            if os.path.normcase(os.path.abspath(str(ext.get('path') or ''))) == destino:
                # la versión que Chrome tiene corriendo (la registra con el service worker)
                corriendo = (ext.get('service_worker_registration_info') or {}).get('version')
                if corriendo and corriendo != version:
                    return paso('extension', 'Extensión de Chrome', False,
                                f'Chrome tiene corriendo la {corriendo} y la copia es la {version}.',
                                'En chrome://extensions, tocar ↻ en «NIVO → EvWeb» y recargar EvWeb.')
                return paso('extension', 'Extensión de Chrome', True, f'{version}, cargada en el perfil «{perfil.name}» de Chrome.')
    return paso('extension', 'Extensión de Chrome', False, f'La {version} está lista pero Chrome no la tiene cargada.',
                f'En Chrome: chrome://extensions → «Modo de desarrollador» → «Cargar descomprimida» → elegir {carpeta}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--json', action='store_true', help='salida en JSON, para la IA que guía la instalación')
    a = ap.parse_args()
    cfg = config.cargar()
    b = bot()
    pasos = [entorno(), datos(), carpetas(cfg), b]
    r = robot()
    pasos += [r, vinculo(r['ok'], b['ok']), arranque(), extension()]
    falta = [p for p in pasos if p['obligatorio'] and not p['ok']]
    if a.json:
        print(json.dumps({'ok': not falta, 'pasos': pasos, 'datos': str(config.DATOS)}, ensure_ascii=False, indent=1))
    else:
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8')
        for p in pasos:
            marca = '✓' if p['ok'] else ('✗' if p['obligatorio'] else '·')
            print(f"{marca} {p['titulo']}" + (f" — {p['detalle']}" if p['detalle'] else ''))
            if not p['ok'] and p['hacer']:
                print(f"    → {p['hacer']}")
        print('\nTodo listo.' if not falta else f"\nSiguiente paso: {falta[0]['hacer']}")
    sys.exit(0 if not falta else 1)


if __name__ == '__main__':
    main()
