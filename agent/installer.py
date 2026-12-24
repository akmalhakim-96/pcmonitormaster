"""Pasang / buang agent di PC pelajar (dijalankan oleh setup sebagai Administrator)."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import winreg
from pathlib import Path
from typing import Any

from . import rules, winutil

log = logging.getLogger("pcmm.install")
DATA_DIR = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "PCMonitorMaster"
TASK = "PCMonitorMaster"
NO_WINDOW = 0x08000000

SYSTEM_SID = "*S-1-5-18"
ADMINS_SID = "*S-1-5-32-544"
USERS_SID = "*S-1-5-32-545"


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, creationflags=NO_WINDOW)


def _ps(script: str) -> subprocess.CompletedProcess:
    return _run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-Command", script])


def existing_config() -> dict[str, Any] | None:
    try:
        return json.loads((DATA_DIR / "config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def stop_agent() -> None:
    _run(["schtasks", "/End", "/TN", TASK])
    me = os.getpid()
    import psutil
    for p in psutil.process_iter(["pid", "name"]):
        if (p.info.get("name") or "").lower() == "pcmm_agent.exe" and p.info["pid"] != me:
            try:
                p.kill()
            except psutil.Error:
                pass


def install(server_ws: str, agent_token: str, ui_token: str, pc_name: str, exe: str | None = None) -> None:
    exe = exe or sys.executable
    stop_agent()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Pelajar hanya boleh baca folder data
    _run(["icacls", str(DATA_DIR), "/inheritance:r", "/grant:r",
          f"{SYSTEM_SID}:(OI)(CI)F", f"{ADMINS_SID}:(OI)(CI)F", f"{USERS_SID}:(OI)(CI)RX"])

    cfg_path = DATA_DIR / "config.json"
    cfg_path.write_text(json.dumps({"server": server_ws, "agent_token": agent_token,
                                    "ui_token": ui_token, "pc_name": pc_name}, indent=2), encoding="utf-8")
    # Token servis hanya untuk SYSTEM & Administrators
    _run(["icacls", str(cfg_path), "/inheritance:r", "/grant:r", f"{SYSTEM_SID}:F", f"{ADMINS_SID}:F"])
    (DATA_DIR / "ui.json").write_text(json.dumps({"server": server_ws, "ui_token": ui_token,
                                                  "pc_name": pc_name}, indent=2), encoding="utf-8")

    # UAC: pengguna biasa diminta password admin (agent kesan & minta kebenaran cikgu)
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System",
                            0, winreg.KEY_ALL_ACCESS) as key:
        winreg.SetValueEx(key, "EnableLUA", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "ConsentPromptBehaviorUser", 0, winreg.REG_DWORD, 3)

    enable_wake_on_lan()

    # Task Scheduler: SYSTEM, setiap kali PC hidup, mula semula jika ditutup
    exe_ps = exe.replace("'", "''")
    script = f"""
$a = New-ScheduledTaskAction -Execute '{exe_ps}' -Argument '--mode service'
$t = New-ScheduledTaskTrigger -AtStartup
$p = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
     -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
     -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName '{TASK}' -Action $a -Trigger $t -Principal $p -Settings $s -Force | Out-Null
Start-ScheduledTask -TaskName '{TASK}'
"""
    res = _ps(script)
    if res.returncode != 0:
        raise RuntimeError("Gagal daftar Task Scheduler: " + (res.stderr or res.stdout).strip()[:300])


def enable_wake_on_lan() -> None:
    """Benarkan PC dihidupkan dari jauh (Wake-on-LAN). BIOS juga perlu 'Wake on LAN' = Enabled."""
    # Fast Startup menghalang Wake-on-LAN selepas Shut down pada banyak PC
    try:
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE,
                                r"SYSTEM\CurrentControlSet\Control\Session Manager\Power",
                                0, winreg.KEY_ALL_ACCESS) as key:
            winreg.SetValueEx(key, "HiberbootEnabled", 0, winreg.REG_DWORD, 0)
    except OSError as exc:
        log.warning("Gagal matikan Fast Startup: %s", exc)
    _ps("Get-NetAdapter -Physical -ErrorAction SilentlyContinue | ForEach-Object { "
        "Set-NetAdapterPowerManagement -Name $_.Name -WakeOnMagicPacket Enabled -ErrorAction SilentlyContinue; "
        "Set-NetAdapterAdvancedProperty -Name $_.Name -RegistryKeyword '*WakeOnMagicPacket' "
        "-RegistryValue 1 -ErrorAction SilentlyContinue; "
        "Set-NetAdapterAdvancedProperty -Name $_.Name -DisplayName 'Wake on Magic Packet' "
        "-DisplayValue 'Enabled' -ErrorAction SilentlyContinue }")
    # benarkan kad rangkaian (bukan tetikus/papan kekunci) membangunkan PC
    _ps("Get-NetAdapter -Physical -ErrorAction SilentlyContinue | ForEach-Object { "
        "powercfg /deviceenablewake $_.InterfaceDescription 2>$null }")


def uninstall() -> None:
    _run(["schtasks", "/End", "/TN", TASK])
    _run(["schtasks", "/Delete", "/TN", TASK, "/F"])
    stop_agent()
    try:  # buang semua sekatan pelayar
        winutil.apply_browser_policies(rules.browser_policies({"full_access": True}))
    except Exception:  # noqa: BLE001
        log.exception("Gagal buang polisi pelayar")
    try:
        i = 0
        while True:
            sid = winreg.EnumKey(winreg.HKEY_USERS, i)
            i += 1
            if sid.startswith("S-1-5-21-") and not sid.endswith("_Classes"):
                winutil.set_task_manager_disabled(sid, False)
    except OSError:
        pass
    try:  # papar semula akaun admin & matikan log masuk automatik yang ditetapkan oleh agent
        state = json.loads((DATA_DIR / "accounts_state.json").read_text(encoding="utf-8"))
        for name in state.get("hidden", []):
            winutil.set_account_hidden(name, False)
        if state.get("autologon"):
            winutil.set_autologon(None)
    except (OSError, ValueError):
        pass
    shutil.rmtree(DATA_DIR, ignore_errors=True)
