# Arranca el robot NIVO -> EvWeb en esta ventana. Ctrl+C para cortarlo.
Set-Location $PSScriptRoot
[Console]::OutputEncoding = [Text.Encoding]::UTF8
if (Test-Path .venv) { uv run python robot.py } else { python robot.py }
