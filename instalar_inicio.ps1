# Hace que el robot NIVO -> EvWeb arranque solo al iniciar sesión en Windows, sin ventana.
# Es una tarea del Programador de tareas, sólo para tu usuario. Para sacarla: quitar_inicio.ps1
#
# Uso: .\instalar_inicio.ps1            (instala y arranca ya)

$ErrorActionPreference = 'Stop'
$nombre = 'Robot NIVO EvWeb'
$carpeta = $PSScriptRoot
# El Python del paquete (.venv, lo arma instalar.ps1 con uv). Si no está, el del sistema.
$pythonw = Join-Path $carpeta '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) {
    $pythonw = Join-Path (Split-Path (Get-Command python).Source) 'pythonw.exe'
    $real = & python -c "import sys, os; print(os.path.join(os.path.dirname(sys.executable), 'pythonw.exe'))"
    if (Test-Path $real) { $pythonw = $real }
    # En scoop, «current» no cambia de ruta al actualizar Python.
    $pythonw = $pythonw -replace '\\apps\\python\\[^\\]+\\', '\apps\python\current\'
}
if (-not (Test-Path $pythonw)) { throw "No encontré pythonw.exe ($pythonw)" }

$accion = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$carpeta\robot.py`"" -WorkingDirectory $carpeta
$disparador = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew
$quien = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $nombre -Action $accion -Trigger $disparador -Settings $ajustes -Principal $quien `
    -Description "Lee los PDF de NIVO y avisa por Telegram ($carpeta)." -Force | Out-Null
Start-ScheduledTask -TaskName $nombre
Write-Output "Tarea «$nombre» instalada y arrancada con $pythonw"
Write-Output "Registro: $env:LOCALAPPDATA\NivoEvweb\robot.log"
