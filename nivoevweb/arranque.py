"""Arranque automático del robot al iniciar sesión: Programador de tareas en Windows, LaunchAgent en Mac.

    python -m nivoevweb.arranque estado | instalar | quitar | reiniciar

Lo usan instalar.ps1 / instalar.command, configurar.py (para reiniciar después de guardar el token) y verificar.py.
El robot corre con el Python del paquete (.venv, lo arma uv), sin ventana.
"""
from __future__ import annotations

import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

from . import config

TAREA = 'Robot NIVO EvWeb'      # Windows: el nombre de la tarea
ETIQUETA = 'ar.ama.nivoevweb'   # Mac: la etiqueta del LaunchAgent
REPO = Path(__file__).resolve().parents[1]
ES_MAC = sys.platform == 'darwin'


def python_del_paquete() -> Path:
    if os.name == 'nt':
        return REPO / '.venv' / 'Scripts' / 'pythonw.exe'
    return REPO / '.venv' / 'bin' / 'python'


def ruta_plist() -> Path:
    return Path.home() / 'Library' / 'LaunchAgents' / f'{ETIQUETA}.plist'


def _ps(orden: str, timeout: int = 90) -> subprocess.CompletedProcess:
    return subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', orden],
                          capture_output=True, text=True, timeout=timeout)


def _dominio() -> str:
    return f'gui/{os.getuid()}'


def plist() -> dict:
    """El LaunchAgent: arranca al iniciar sesión y vuelve a arrancar si el robot se cae (no si se lo para)."""
    salida = str(config.DATOS / 'robot.salida.log')
    return {
        'Label': ETIQUETA,
        'ProgramArguments': [str(python_del_paquete()), str(REPO / 'robot.py')],
        'WorkingDirectory': str(REPO),
        'RunAtLoad': True,
        'KeepAlive': {'SuccessfulExit': False},
        'ThrottleInterval': 60,
        'ProcessType': 'Background',
        'StandardOutPath': salida,
        'StandardErrorPath': salida,
    }


def instalado() -> bool:
    if os.name == 'nt':
        return subprocess.run(['schtasks', '/Query', '/TN', TAREA], capture_output=True).returncode == 0
    if ES_MAC:
        return ruta_plist().exists()
    return False


def instalar() -> str:
    if os.name == 'nt':
        r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                            str(REPO / 'instalar_inicio.ps1')], capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or 'No pude registrar la tarea')
        return r.stdout.strip()
    if not ES_MAC:
        raise RuntimeError('El arranque automático está hecho para Windows y Mac.')
    if not python_del_paquete().exists():
        raise RuntimeError('Falta el entorno del paquete: correr instalar.command')
    config.DATOS.mkdir(parents=True, exist_ok=True)
    ruta = ruta_plist()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(['launchctl', 'bootout', f'{_dominio()}/{ETIQUETA}'], capture_output=True)  # si ya estaba
    with open(ruta, 'wb') as f:
        plistlib.dump(plist(), f)
    r = subprocess.run(['launchctl', 'bootstrap', _dominio(), str(ruta)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f'launchctl bootstrap: {r.stderr.strip()}')
    return f'LaunchAgent «{ETIQUETA}» instalado y arrancado ({ruta}).'


def quitar() -> str:
    if os.name == 'nt':
        r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                            str(REPO / 'quitar_inicio.ps1')], capture_output=True, text=True, timeout=120)
        return r.stdout.strip()
    if ES_MAC:
        subprocess.run(['launchctl', 'bootout', f'{_dominio()}/{ETIQUETA}'], capture_output=True)
        if ruta_plist().exists():
            ruta_plist().unlink()
        return f'LaunchAgent «{ETIQUETA}» quitado. Los datos y el token no se tocan.'
    return 'No había arranque automático.'


def reiniciar() -> bool:
    """Para el robot y lo vuelve a arrancar (para que tome la configuración nueva). False si no hay arranque."""
    if not instalado():
        return False
    if os.name == 'nt':
        # parar, esperar a que pare de verdad y arrancar: un Start pegado al Stop a veces no arranca (17/11/2026)
        orden = (f"Stop-ScheduledTask -TaskName '{TAREA}';"
                 f" for ($i = 0; $i -lt 40 -and (Get-ScheduledTask -TaskName '{TAREA}').State -eq 'Running'; $i++)"
                 " { Start-Sleep -Milliseconds 250 };"
                 f" Start-ScheduledTask -TaskName '{TAREA}'; 'ok'")
        return 'ok' in (_ps(orden).stdout or '')
    r = subprocess.run(['launchctl', 'kickstart', '-k', f'{_dominio()}/{ETIQUETA}'], capture_output=True)
    time.sleep(1)
    return r.returncode == 0


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    orden = sys.argv[1] if len(sys.argv) > 1 else 'estado'
    if orden == 'instalar':
        print(instalar())
    elif orden == 'quitar':
        print(quitar())
    elif orden == 'reiniciar':
        print('Robot reiniciado.' if reiniciar() else 'No hay arranque automático: arrancalo a mano.')
    else:
        print('Arranque automático:', 'instalado' if instalado() else 'no instalado')


if __name__ == '__main__':
    main()
