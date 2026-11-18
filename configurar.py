"""Configura el robot. Lo corre Arturo, en su consola: los secretos los pone él.

    python configurar.py           token del bot de Telegram (de @BotFather)
    python configurar.py --mail    casilla de Gmail donde NIVO manda los reportes (opcional)
    python configurar.py --borrar  saca los secretos del Administrador de credenciales

Los secretos se toman del PORTAPAPELES: copiás el token o la contraseña de aplicación y
corrés esto. No hace falta pegarlos en la terminal (la terminal de la app los duplica, y
pegados en la línea de PowerShell quedan en el historial). Se prueban antes de guardarse,
van al Administrador de credenciales de Windows (servicio «NivoEvweb») y el portapapeles
se vacía al terminar.
"""
import imaplib
import os
import re
import ssl
import subprocess
import sys

from nivoevweb import config
from nivoevweb.telegram import Bot, ErrorTelegram

PATRON_TOKEN = re.compile(r'\d{6,12}:[A-Za-z0-9_-]{35}')
# Google muestra la contraseña de aplicación como «abcd efgh ijkl mnop».
PATRON_CLAVE_APP = re.compile(r'(?<![a-z])([a-z]{4})\s?([a-z]{4})\s?([a-z]{4})\s?([a-z]{4})(?![a-z])')


def extraer_token(texto: str | None) -> str | None:
    """El primer token con la forma de Telegram. Tolera espacios y un pegado doble."""
    m = PATRON_TOKEN.search(texto or '')
    return m.group(0) if m else None


def extraer_clave_app(texto: str | None) -> str | None:
    """Los 16 caracteres de una contraseña de aplicación de Google, sin espacios."""
    m = PATRON_CLAVE_APP.search((texto or '').strip().lower())
    return ''.join(m.groups()) if m else None


def leer_portapapeles() -> str:
    orden = ['powershell', '-NoProfile', '-Command', 'Get-Clipboard -Raw'] if os.name == 'nt' else ['pbpaste']
    try:
        r = subprocess.run(orden, capture_output=True, text=True, timeout=10)
        return r.stdout or ''
    except Exception:
        return ''


def vaciar_portapapeles():
    try:
        subprocess.run(['clip'] if os.name == 'nt' else ['pbcopy'], input='', text=True, timeout=10)
    except Exception:
        pass


def preguntar(texto, defecto=''):
    r = input(f'{texto}' + (f' [{defecto}]' if defecto else '') + ': ').strip()
    return r or defecto


def configurar_telegram():
    print('\n== Telegram ==')
    actual = config.secreto('telegram_token')
    usado_portapapeles = False
    if actual and preguntar('Ya hay un token guardado. ¿Reemplazarlo? (s/n)', 'n').lower() != 's':
        token = actual
    else:
        token = extraer_token(leer_portapapeles())
        if token and preguntar('Encontré un token de bot en el portapapeles. ¿Usarlo? (s/n)', 's').lower() == 's':
            usado_portapapeles = True
        else:
            print('Copiá el token (en Telegram Desktop, un clic sobre él) y volvé a correr esto.')
            return
    try:
        yo = Bot(token).quien_soy()
        config.guardar_secreto('telegram_token', token)
        print(f"OK: bot @{yo.get('username')} (agregar a grupos: {'sí' if yo.get('can_join_groups') else 'no'})")
        if token != actual:
            reiniciar_robot()  # el robot sin ventana toma el token y genera el código de vinculación
            print('Siguiente: uv run python verificar.py — te dice el código para mandarle al bot (/start …).')
    except ErrorTelegram as ex:
        print(f'Telegram rechazó el token ({ex}). No se guardó.')
    finally:
        if usado_portapapeles:
            vaciar_portapapeles()


def probar_casilla(servidor, usuario, clave) -> str | None:
    """None si entra; si no, el motivo en castellano."""
    try:
        m = imaplib.IMAP4_SSL(servidor, timeout=20, ssl_context=ssl.create_default_context())
    except Exception as ex:
        return f'no se pudo conectar con {servidor} ({type(ex).__name__})'
    try:
        m.login(usuario, clave)
        m.logout()
        return None
    except imaplib.IMAP4.error as ex:
        texto = str(ex)
        if 'Application-specific password required' in texto or 'AUTHENTICATIONFAILED' in texto or 'Invalid credentials' in texto:
            return 'Gmail rechazó usuario o contraseña (tiene que ser una contraseña de APLICACIÓN, no la de la cuenta)'
        return 'Gmail rechazó el acceso'


def configurar_mail(cfg):
    print('\n== Mail de NIVO ==')
    print('1. Contraseña de aplicación: https://myaccount.google.com/apppasswords (con la cuenta del mail que')
    print('   pusiste en NIVO; pide tener la verificación en dos pasos). Creá una llamada «Robot NIVO» y COPIALA.')
    print('2. Volvé acá con la contraseña copiada.\n')
    imap = cfg.get('imap') or {}
    usuario = preguntar('Dirección de Gmail', imap.get('usuario', ''))
    clave = extraer_clave_app(leer_portapapeles())
    if not clave:
        print('No encontré una contraseña de aplicación en el portapapeles (16 letras, «abcd efgh ijkl mnop»).')
        print('Copiala desde la ventana de Google y volvé a correr: python configurar.py --mail')
        return
    print('Encontré una contraseña de aplicación en el portapapeles. Probando…')
    try:
        motivo = probar_casilla('imap.gmail.com', usuario, clave)
    finally:
        vaciar_portapapeles()
    if motivo:
        print(f'No se guardó nada: {motivo}.')
        return
    config.guardar_secreto('imap_clave', clave)
    cfg['imap'] = {'servidor': 'imap.gmail.com', 'usuario': usuario, 'carpeta': 'INBOX'}
    config.guardar(cfg)
    print('OK: Gmail aceptó la contraseña y quedó guardada.')
    print('El robot mira sólo los mails NO LEÍDOS con un PDF adjunto, y marca como leídos sólo los de NIVO.')
    reiniciar_robot()


def reiniciar_robot():
    """Si el robot corre como tarea de Windows, lo reinicia para que tome la configuración nueva."""
    orden = ("if (Get-ScheduledTask -TaskName 'Robot NIVO EvWeb' -ErrorAction SilentlyContinue) {"
             " Stop-ScheduledTask -TaskName 'Robot NIVO EvWeb'; Start-Sleep 2;"
             " Start-ScheduledTask -TaskName 'Robot NIVO EvWeb'; 'reiniciado' }")
    try:
        r = subprocess.run(['powershell', '-NoProfile', '-Command', orden], capture_output=True, text=True, timeout=60)
        if 'reiniciado' in (r.stdout or ''):
            print('Robot reiniciado con la configuración nueva.')
    except Exception:
        print('Reiniciá el robot para que tome la configuración nueva (ver INSTALAR.md).')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if '--borrar' in sys.argv:
        for s in ('telegram_token', 'imap_clave'):
            config.borrar_secreto(s)
        cfg = config.cargar()
        cfg['imap'] = None
        config.guardar(cfg)
        print('Secretos borrados del Administrador de credenciales.')
        return
    cfg = config.cargar()
    if '--mail' in sys.argv:
        return configurar_mail(cfg)
    configurar_telegram()
    config.guardar(cfg)
    print('\nLa casilla de mail (opcional) se configura aparte: python configurar.py --mail')


if __name__ == '__main__':
    main()
