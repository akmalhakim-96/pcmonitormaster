"""Fungsi khusus Windows (registry, sesi pengguna, lancar proses).

Perlu pywin32. Modul ini hanya diimport di Windows.
"""
from __future__ import annotations

import ctypes
import logging
import os
import string
import winreg
from typing import Any

import win32api
import win32con
import win32file
import win32net
import win32netcon
import win32process
import win32profile
import win32security
import win32ts

log = logging.getLogger("pcmm.win")
NO_SESSION = 0xFFFFFFFF


# ---------------- registry polisi pelayar ----------------
def _delete_tree(root: Any, path: str) -> None:
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS) as key:
            while True:
                try:
                    sub = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_tree(root, path + "\\" + sub)
        winreg.DeleteKey(root, path)
    except FileNotFoundError:
        pass


def apply_browser_policies(policies: dict[str, dict[str, Any]]) -> None:
    root = winreg.HKEY_LOCAL_MACHINE
    for base, spec in policies.items():
        with winreg.CreateKeyEx(root, base, 0, winreg.KEY_ALL_ACCESS) as key:
            for name, value in spec["dwords"].items():
                if value is None:
                    _delete_value(key, name)
                else:
                    winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, int(value))
            for name, value in spec["strings"].items():
                if value is None:
                    _delete_value(key, name)
                else:
                    winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))
        for name, values in spec["lists"].items():
            _delete_tree(root, base + "\\" + name)
            if values:
                with winreg.CreateKeyEx(root, base + "\\" + name, 0, winreg.KEY_ALL_ACCESS) as lk:
                    for i, v in enumerate(values, start=1):
                        winreg.SetValueEx(lk, str(i), 0, winreg.REG_SZ, v)


def _delete_value(key: Any, name: str) -> None:
    try:
        winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


CHROME_EXE = [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
              r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"]
EDGE_EXE = [r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
            r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"]


def browser_policy_counts() -> dict[str, dict[str, Any]]:
    """Bilangan laman dalam URLBlocklist yang benar-benar ada dalam registry, bagi setiap pelayar."""
    out: dict[str, dict[str, Any]] = {}
    for name, base, exes in (("Chrome", r"SOFTWARE\Policies\Google\Chrome", CHROME_EXE),
                             ("Edge", r"SOFTWARE\Policies\Microsoft\Edge", EDGE_EXE)):
        count = 0
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + r"\URLBlocklist") as key:
                count = winreg.QueryInfoKey(key)[1]
        except FileNotFoundError:
            count = 0
        installed = any(os.path.isfile(os.path.expandvars(e)) for e in exes)
        out[name] = {"blocked": count, "installed": installed}
    return out


USERLIST = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList"
WINLOGON = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"


def local_accounts() -> list[dict[str, Any]]:
    """Akaun pengguna tempatan: [{"name", "admin", "disabled"}]."""
    out = []
    resume = 0
    while True:
        users, _total, resume = win32net.NetUserEnum(None, 1, win32netcon.FILTER_NORMAL_ACCOUNT, resume)
        for u in users:
            out.append({"name": u["name"], "admin": is_user_admin(u["name"]),
                        "disabled": bool(u["flags"] & win32netcon.UF_ACCOUNTDISABLE)})
        if not resume:
            break
    return out


def set_account_hidden(name: str, hidden: bool) -> None:
    """Sorok / papar akaun di skrin log masuk Windows."""
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, USERLIST, 0, winreg.KEY_ALL_ACCESS) as key:
        if hidden:
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 0)
        else:
            _delete_value(key, name)


def set_autologon(user: str | None, password: str = "") -> None:
    """Log masuk automatik ke akaun pelajar semasa PC dihidupkan (None = matikan)."""
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, WINLOGON, 0, winreg.KEY_ALL_ACCESS) as key:
        if user:
            winreg.SetValueEx(key, "AutoAdminLogon", 0, winreg.REG_SZ, "1")
            winreg.SetValueEx(key, "DefaultUserName", 0, winreg.REG_SZ, user)
            winreg.SetValueEx(key, "DefaultDomainName", 0, winreg.REG_SZ, os.environ.get("COMPUTERNAME", "."))
            winreg.SetValueEx(key, "DefaultPassword", 0, winreg.REG_SZ, password or "")
            _delete_value(key, "AutoLogonCount")  # kekal, bukan sekali sahaja
        else:
            winreg.SetValueEx(key, "AutoAdminLogon", 0, winreg.REG_SZ, "0")
            _delete_value(key, "DefaultPassword")
    if user:
        # Windows 11: "Windows Hello sahaja" menghalang log masuk automatik bagi akaun tempatan
        try:
            with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE,
                                    r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\PasswordLess\Device",
                                    0, winreg.KEY_ALL_ACCESS) as key:
                winreg.SetValueEx(key, "DevicePasswordLessBuildVersion", 0, winreg.REG_DWORD, 0)
        except OSError:
            pass


def set_task_manager_disabled(user_sid: str, disabled: bool) -> None:
    """Sekat Task Manager untuk pelajar supaya tidak boleh tutup agent UI."""
    path = user_sid + r"\Software\Microsoft\Windows\CurrentVersion\Policies\System"
    try:
        with winreg.CreateKeyEx(winreg.HKEY_USERS, path, 0, winreg.KEY_ALL_ACCESS) as key:
            if disabled:
                winreg.SetValueEx(key, "DisableTaskMgr", 0, winreg.REG_DWORD, 1)
            else:
                _delete_value(key, "DisableTaskMgr")
    except OSError as exc:
        log.warning("Tidak dapat ubah DisableTaskMgr: %s", exc)


# ---------------- sesi pengguna ----------------
def active_session() -> int:
    return win32ts.WTSGetActiveConsoleSessionId()


def session_user(session: int) -> str | None:
    if session == NO_SESSION:
        return None
    try:
        user = win32ts.WTSQuerySessionInformation(None, session, win32ts.WTSUserName)
        return user or None
    except Exception:  # noqa: BLE001
        return None


def logoff_session(session: int) -> None:
    win32ts.WTSLogoffSession(win32ts.WTS_CURRENT_SERVER_HANDLE, session, False)


def user_token(session: int):
    return win32ts.WTSQueryUserToken(session)


def token_sid(token) -> str:
    sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    return win32security.ConvertSidToStringSid(sid)


def is_user_admin(username: str) -> bool:
    """Semak keahlian kumpulan Administrators (nama kumpulan ikut bahasa Windows)."""
    try:
        admin_sid = win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid)
        admin_group = win32security.LookupAccountSid(None, admin_sid)[0].lower()
        groups = win32net.NetUserGetLocalGroups(None, username, win32netcon.LG_INCLUDE_INDIRECT)
        return admin_group in (g.lower() for g in groups)
    except Exception:  # noqa: BLE001
        return False


def process_session(pid: int) -> int | None:
    try:
        return win32ts.ProcessIdToSessionId(pid)
    except Exception:  # noqa: BLE001
        return None


def user_folders(session: int) -> list[str]:
    """Folder Downloads & Desktop pengguna sesi ini."""
    user = session_user(session)
    if not user:
        return []
    profile = os.path.join(os.environ.get("SystemDrive", "C:") + "\\", "Users", user)
    folders = [os.path.join(profile, "Downloads"), os.path.join(profile, "Desktop")]
    onedrive = os.path.join(profile, "OneDrive")
    if os.path.isdir(onedrive):
        folders += [os.path.join(onedrive, "Desktop"), os.path.join(onedrive, "Downloads")]
    return folders


def removable_drives() -> list[str]:
    drives = []
    mask = win32api.GetLogicalDrives()
    for i, letter in enumerate(string.ascii_uppercase):
        if mask & (1 << i):
            root = f"{letter}:\\"
            try:
                if win32file.GetDriveType(root) == win32file.DRIVE_REMOVABLE:
                    drives.append(root)
            except Exception:  # noqa: BLE001
                pass
    return drives


# ---------------- lancar proses ----------------
def launch_as_user(cmdline: str, session: int) -> None:
    """Lancar proses sebagai pengguna yang sedang log masuk (contoh: agent UI)."""
    token = user_token(session)
    env = win32profile.CreateEnvironmentBlock(token, False)
    si = win32process.STARTUPINFO()
    si.lpDesktop = "winsta0\\default"
    flags = win32con.CREATE_UNICODE_ENVIRONMENT | win32con.CREATE_NO_WINDOW
    win32process.CreateProcessAsUser(token, None, cmdline, None, None, False, flags, env, None, si)


def launch_elevated_in_session(cmdline: str, session: int, cwd: str | None = None) -> None:
    """Lancar installer yang diluluskan cikgu dengan kuasa admin pada skrin pelajar."""
    own = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_ALL_ACCESS)
    dup = win32security.DuplicateTokenEx(
        own, win32security.SecurityImpersonation, win32security.TOKEN_ALL_ACCESS,
        win32security.TokenPrimary,
    )
    win32security.SetTokenInformation(dup, win32security.TokenSessionId, session)
    si = win32process.STARTUPINFO()
    si.lpDesktop = "winsta0\\default"
    win32process.CreateProcessAsUser(
        dup, None, cmdline, None, None, False, win32con.CREATE_NEW_CONSOLE, None, cwd, si,
    )


def single_instance(name: str) -> bool:
    """Pulangkan False jika satu lagi salinan sudah berjalan."""
    import win32event
    import winerror
    handle = win32event.CreateMutex(None, False, name)
    single_instance._handles = getattr(single_instance, "_handles", []) + [handle]  # type: ignore[attr-defined]
    return win32api.GetLastError() != winerror.ERROR_ALREADY_EXISTS


def set_dpi_aware() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        pass
