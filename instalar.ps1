# Instala el robot NIVO -> EvWeb en esta PC (Windows 10 u 11), sólo para tu usuario y sin permisos de administrador.
# Lo podés correr de nuevo cuando quieras: actualiza lo que haga falta y no borra tus datos.
#
#   powershell -ExecutionPolicy Bypass -File instalar.ps1
#
# Opciones (para probar sin tocar una instalación de verdad):
#   -SinArranque     no registra el arranque automático
#   -SinPruebas      no corre las pruebas
#
# Qué hace, en orden:
#   1. uv: instala Python y las librerías sólo para este programa, con las versiones fijas de uv.lock.
#   2. Corre las pruebas.
#   3. Deja lista la extensión de Chrome (con la clave del puente) en la carpeta de datos.
#   4. Registra el arranque automático al iniciar sesión (Programador de tareas) y lo arranca.
#   5. Verifica y dice el siguiente paso (configurar el bot de Telegram, cargar la extensión en Chrome).
param([switch]$SinArranque, [switch]$SinPruebas)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
[Console]::OutputEncoding = [Text.Encoding]::UTF8
function Paso($t) { Write-Host "`n== $t" -ForegroundColor Cyan }

Paso 'uv (Python y librerías sólo para este programa)'
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host 'No está uv: lo instalo desde astral.sh (el instalador oficial, para tu usuario).'
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'No pude instalar uv. Ver INSTALAR.md, «Si algo falla».' }
}
uv --version

Paso 'Python y librerías (versiones fijas de uv.lock)'
uv sync --frozen
if ($LASTEXITCODE -ne 0) { throw 'uv sync falló.' }

if (-not $SinPruebas) {
    Paso 'Pruebas'
    uv run python -m unittest discover -s tests
    if ($LASTEXITCODE -ne 0) { throw 'Fallaron pruebas: no sigo. Ver INSTALAR.md, «Si algo falla».' }
}

Paso 'Extensión de Chrome'
uv run python instalar_extension.py
if ($LASTEXITCODE -ne 0) { throw 'No pude preparar la extensión.' }

if (-not $SinArranque) {
    Paso 'Arranque automático'
    & (Join-Path $PSScriptRoot 'instalar_inicio.ps1')
    Start-Sleep -Seconds 6
}

Paso 'Verificación'
uv run python verificar.py
Write-Host "`nLo que falta se hace una sola vez: ver INSTALAR.md (o pedírselo a tu IA, que sigue AGENTS.md)."
