# Hace que el robot NIVO -> EvWeb arranque solo al iniciar sesión en Windows, sin ventana.
# Es una tarea del Programador de tareas, sólo para tu usuario. Para sacarla: quitar_inicio.ps1
#
# Uso: .\instalar_inicio.ps1            (instala y arranca ya)
#
# El robot corre con python.exe dentro de «conhost --headless» (la consola de Windows, sin ventana). Hasta el
# 02/12/2026 corría con pythonw.exe, pero el Control de aplicaciones de Windows empezó a bloquearlo («Una directiva de
# Control de aplicaciones bloqueó este archivo») y la tarea no arrancaba (0x800710E0). python.exe, en la misma carpeta,
# sí corre.

$ErrorActionPreference = 'Stop'
$nombre = 'Robot NIVO EvWeb'
$carpeta = $PSScriptRoot
# El Python del paquete (.venv, lo arma instalar.ps1 con uv). Si no está, el del sistema.
$python = Join-Path $carpeta '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $python = & python -c "import sys; print(sys.executable)"
    # En scoop, «current» no cambia de ruta al actualizar Python.
    $python = $python -replace '\\apps\\python\\[^\\]+\\', '\apps\python\current\'
}
if (-not (Test-Path $python)) { throw "No encontré python.exe ($python)" }
$consola = Join-Path $env:WINDIR 'System32\conhost.exe'

$accion = New-ScheduledTaskAction -Execute $consola -Argument "--headless `"$python`" `"$carpeta\robot.py`"" `
    -WorkingDirectory $carpeta
$disparador = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew
$quien = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $nombre -Action $accion -Trigger $disparador -Settings $ajustes -Principal $quien `
    -Description "Lee los PDF de NIVO y avisa por Telegram ($carpeta)." -Force | Out-Null
Start-ScheduledTask -TaskName $nombre
Write-Output "Tarea «$nombre» instalada y arrancada con $python (sin ventana)"
Write-Output "Registro: $env:LOCALAPPDATA\NivoEvweb\robot.log"
