#!/bin/bash
# Para el robot y saca el arranque automático de esta Mac. Los datos y el token no se tocan.
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
uv run python -m nivoevweb.arranque quitar
