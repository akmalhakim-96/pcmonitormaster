# Cipta PCMM-Agent\agent_settings.json daripada server\config.json dan IP PC guru.
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$cfgPath = Join-Path $root "server\config.json"
if (-not (Test-Path $cfgPath)) {
    Write-Host "server\config.json belum wujud. Jalankan start_server.bat sekali dahulu." -ForegroundColor Red
    exit 1
}
$cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json
$ip = (Get-NetIPAddress -AddressFamily IPv4 |
       Where-Object { $_.PrefixOrigin -in @("Dhcp", "Manual") -and $_.IPAddress -notlike "169.254.*" } |
       Select-Object -First 1).IPAddress
$answer = Read-Host "IP PC guru (Enter untuk '$ip')"
if ($answer) { $ip = $answer.Trim() }
$out = Join-Path $root "PCMM-Agent\agent_settings.json"
[ordered]@{ server = "ws://${ip}:8000"; agent_token = $cfg.agent_token; ui_token = $cfg.ui_token } |
    ConvertTo-Json | Set-Content $out -Encoding UTF8
Write-Host "Ditulis: $out (server ws://${ip}:8000)" -ForegroundColor Green
