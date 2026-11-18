# Para el robot y saca la tarea de inicio de Windows. Los datos y el token no se tocan.
$nombre = 'Robot NIVO EvWeb'
if (Get-ScheduledTask -TaskName $nombre -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $nombre
    Unregister-ScheduledTask -TaskName $nombre -Confirm:$false
    Write-Output "Tarea «$nombre» quitada."
} else {
    Write-Output "No había tarea «$nombre»."
}
Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -match 'NivoEvweb\\robot\.py' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force; Write-Output "Robot detenido (proceso $($_.ProcessId))." }
