# Daftar server PC Monitor Master supaya hidup sendiri setiap kali PC guru dihidupkan.
param([Parameter(Mandatory = $true)][string]$Exe)
$task = "PCMonitorMasterServer"
$a = New-ScheduledTaskAction -Execute $Exe
$t = New-ScheduledTaskTrigger -AtStartup
$p = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
     -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
     -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $task -Action $a -Trigger $t -Principal $p -Settings $s -Force | Out-Null
Start-ScheduledTask -TaskName $task
# Tunggu server sedia sebelum dashboard dibuka
for ($i = 0; $i -lt 30; $i++) {
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://localhost:8000/healthz" | Out-Null; break }
    catch { Start-Sleep -Milliseconds 700 }
}
