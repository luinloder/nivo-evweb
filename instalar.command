#!/bin/bash
# Instala el robot NIVO -> EvWeb en esta Mac, sólo para tu usuario y sin permisos de administrador.
# Lo podés correr de nuevo cuando quieras: actualiza lo que haga falta y no borra tus datos.
#
#   bash instalar.command        (desde la Terminal, en esta carpeta)
#
# Opciones (para probar sin tocar una instalación de verdad):
#   --sin-arranque   no instala el arranque automático (LaunchAgent)
#   --sin-pruebas    no corre las pruebas
#
# Qué hace, en orden: uv (Python y librerías sólo para este programa, con las versiones fijas de uv.lock),
# las pruebas, la extensión de Chrome, el arranque automático al iniciar sesión y la verificación.
set -euo pipefail
cd "$(dirname "$0")"

SIN_ARRANQUE=0
SIN_PRUEBAS=0
for a in "$@"; do
    case "$a" in
        --sin-arranque) SIN_ARRANQUE=1 ;;
        --sin-pruebas) SIN_PRUEBAS=1 ;;
    esac
done
paso() { printf '\n== %s\n' "$1"; }

paso 'uv (Python y librerías sólo para este programa)'
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
    echo 'No está uv: lo instalo desde astral.sh (el instalador oficial, para tu usuario).'
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi
uv --version

paso 'Python y librerías (versiones fijas de uv.lock)'
uv sync --frozen

if [ "$SIN_PRUEBAS" = 0 ]; then
    paso 'Pruebas'
    uv run python -m unittest discover -s tests
fi

paso 'Extensión de Chrome'
uv run python instalar_extension.py

if [ "$SIN_ARRANQUE" = 0 ]; then
    paso 'Arranque automático'
    uv run python -m nivoevweb.arranque instalar
    sleep 6
fi

paso 'Verificación'
uv run python verificar.py || true
echo
echo 'Lo que falta se hace una sola vez: ver INSTALAR.md (o pedírselo a tu IA, que sigue AGENTS.md).'
