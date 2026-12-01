# ==== PC Monitor Master - pasang agent di PC pelajar (perlu Administrator) ====
param(
    [string]$PcName = $env:COMPUTERNAME
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Sila jalankan sebagai Administrator." -ForegroundColor Red; pause; exit 1
}

$settings = Get-Content (Join-Path $here "agent_settings.json") -Raw | ConvertFrom-Json
$name = Read-Host "Nama PC ini (tekan Enter untuk '$PcName')"
if ($name) { $PcName = $name.Trim() }

$prog = Join-Path $env:ProgramFiles "PCMonitorMaster"
$data = Join-Path $env:ProgramData "PCMonitorMaster"
$task = "PCMonitorMaster"

# Hentikan versi lama jika ada
schtasks /End /TN $task 2>$null | Out-Null
Get-Process pcmm_agent -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep 1

New-Item -ItemType Directory -Force $prog, $data | Out-Null
Copy-Item (Join-Path $here "pcmm_agent.exe") $prog -Force

# Folder data: pelajar hanya boleh baca
icacls $data /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX" | Out-Null

$cfg = [ordered]@{ server = $settings.server; agent_token = $settings.agent_token; ui_token = $settings.ui_token; pc_name = $PcName }
$cfgPath = Join-Path $data "config.json"
$cfg | ConvertTo-Json | Set-Content $cfgPath -Encoding UTF8
# config.json (token servis) hanya untuk SYSTEM & Administrators
icacls $cfgPath /inheritance:r /grant:r "*S-1-5-18:F" "*S-1-5-32-544:F" | Out-Null

[ordered]@{ server = $settings.server; ui_token = $settings.ui_token; pc_name = $PcName } |
    ConvertTo-Json | Set-Content (Join-Path $data "ui.json") -Encoding UTF8

# UAC: pengguna biasa diminta password admin (supaya agent dapat kesan & minta kebenaran cikgu)
$uac = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System"
Set-ItemProperty $uac -Name EnableLUA -Value 1 -Type DWord
Set-ItemProperty $uac -Name ConsentPromptBehaviorUser -Value 3 -Type DWord

# Task Scheduler: jalan sebagai SYSTEM setiap kali PC dihidupkan, mula semula jika ditutup
$exe = Join-Path $prog "pcmm_agent.exe"
$action = New-ScheduledTaskAction -Execute $exe -Argument "--mode service"
$trigger = New-ScheduledTaskTrigger -AtStartup
$principalTask = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principalTask `
    -Settings $set -Force | Out-Null
Start-ScheduledTask -TaskName $task

Write-Host ""
Write-Host "Siap! '$PcName' kini dipantau oleh PC Monitor Master." -ForegroundColor Green
Write-Host "Server: $($settings.server)"
Write-Host "Log: $data\logs\service.log"
pause
