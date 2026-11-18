#!/bin/bash
# Arranca el robot NIVO -> EvWeb en esta ventana, para ver qué hace. Ctrl+C para cortarlo.
# (Si el arranque automático está andando, paralo antes: uv run python -m nivoevweb.arranque quitar)
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
uv run python robot.py
