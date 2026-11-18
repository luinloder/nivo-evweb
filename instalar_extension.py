"""Deja lista la extensión de Chrome «NIVO → EvWeb» para cargarla.

    python instalar_extension.py

Copia la extensión a %LOCALAPPDATA%\\NivoEvweb\\extension y le escribe la clave del
puente (clave.json), que es lo que le permite pedirle los casos al robot. La clave no va
al repositorio ni a Drive.

La primera vez, en Chrome: chrome://extensions -> «Modo de desarrollador» (arriba a la
derecha) -> «Cargar descomprimida» -> elegir esa carpeta.
Cada vez que se actualice el código: correr esto de nuevo y tocar ↻ en la extensión.
"""
import json
import shutil
import sys
from pathlib import Path

from nivoevweb import config

ORIGEN = Path(__file__).resolve().parent / 'extension'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    destino = config.EXTENSION
    destino.mkdir(parents=True, exist_ok=True)
    for f in ORIGEN.iterdir():
        if f.is_file() and f.name != 'clave.json':
            shutil.copy2(f, destino / f.name)
    cfg = config.cargar()
    (destino / 'clave.json').write_text(
        json.dumps({'puerto': int(cfg['puerto_puente']), 'clave': config.clave_puente()}), encoding='utf-8')
    print(f'Extensión lista en:\n\n    {destino}\n')
    print('Si es la primera vez, en Chrome: chrome://extensions -> «Modo de desarrollador» -> «Cargar descomprimida»')
    print('-> elegí esa carpeta. Si ya estaba cargada, tocá ↻ en la tarjeta de la extensión.')
    print('Después, reiniciá el robot para que abra el puente: Stop-ScheduledTask / Start-ScheduledTask "Robot NIVO EvWeb".')


if __name__ == '__main__':
    main()
