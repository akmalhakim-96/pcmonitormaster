# ==== Buang agent PC Monitor Master (perlu Administrator) ====
$ErrorActionPreference = "SilentlyContinue"
schtasks /End /TN PCMonitorMaster | Out-Null
Unregister-ScheduledTask -TaskName PCMonitorMaster -Confirm:$false
Get-Process pcmm_agent | Stop-Process -Force
Start-Sleep 1
foreach ($b in "HKLM:\SOFTWARE\Policies\Google\Chrome", "HKLM:\SOFTWARE\Policies\Microsoft\Edge") {
    foreach ($k in "URLBlocklist", "URLAllowlist", "ExtensionInstallBlocklist") { Remove-Item "$b\$k" -Recurse -Force }
    foreach ($v in "BrowserGuestModeEnabled", "ForceGoogleSafeSearch", "ForceYouTubeRestrict", "DnsOverHttpsMode",
                   "IncognitoModeAvailability", "InPrivateModeAvailability", "ForceBingSafeSearch") {
        Remove-ItemProperty $b -Name $v
    }
}
Get-ChildItem Registry::HKEY_USERS | ForEach-Object {
    Remove-ItemProperty "Registry::$($_.Name)\Software\Microsoft\Windows\CurrentVersion\Policies\System" -Name DisableTaskMgr
}
Remove-Item (Join-Path $env:ProgramFiles "PCMonitorMaster") -Recurse -Force
Remove-Item (Join-Path $env:ProgramData "PCMonitorMaster") -Recurse -Force
Write-Host "Agent telah dibuang." -ForegroundColor Green
pause
