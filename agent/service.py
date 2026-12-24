"""Agent SERVIS: berjalan sebagai SYSTEM. Pelajar tidak boleh menutupnya.

Tugas:
- tulis polisi sekatan web ke Chrome & Edge
- tutup program/game yang disekat
- sekat installer & prompt password admin, hantar permohonan kepada cikgu
- jalankan installer yang diluluskan cikgu
- pastikan agent UI sentiasa berjalan dalam sesi pelajar
"""
from __future__ import annotations

import asyncio
import json
import logging
import ntpath
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import psutil

from . import rules, winutil, wol
from .link import Link

log = logging.getLogger("pcmm.service")
try:
    from pcmm_version import VERSION
except ImportError:  # pragma: no cover
    VERSION = "dev"
CONSENT = "consent.exe"
RUNNABLE_EXTS = (".exe", ".msi")


class ServiceAgent:
    def __init__(self, cfg: dict[str, Any], data_dir: Path):
        self.cfg = cfg
        self.data_dir = data_dir
        self.pc = cfg["pc_name"]
        self.policy_file = data_dir / "policy_cache.json"
        self.policy: dict[str, Any] = self._load_policy()
        self.link = Link(cfg["server"], cfg["agent_token"], self.pc, "service",
                         self.on_message, self.on_connect)
        self.seen_pids: set[int] = set()
        self.app_reported: dict[str, float] = {}
        self.install_reported: dict[str, float] = {}
        self.consent_reported = 0.0
        self.admin_cache: dict[str, bool] = {}
        self.usb_cache: tuple[float, list[str]] = (0.0, [])
        self.taskmgr_user: str | None = None

    # ---------------- polisi ----------------
    def _load_policy(self) -> dict[str, Any]:
        try:
            return json.loads(self.policy_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def apply_policy(self) -> None:
        if not self.policy:
            return
        self.policy_error = None
        try:
            winutil.apply_browser_policies(rules.browser_policies(self.policy))
        except Exception as exc:  # noqa: BLE001
            self.policy_error = str(exc)[:200]
            log.exception("Gagal tulis polisi pelayar")
        self.taskmgr_user = None  # paksa semak semula Task Manager
        try:
            self.apply_accounts()
        except Exception as exc:  # noqa: BLE001
            self.accounts_info = {"error": str(exc)[:200]}
            log.exception("Gagal tetapkan akaun Windows")

    def apply_accounts(self) -> None:
        """Sorok akaun admin dari skrin log masuk & log masuk automatik ke akaun pelajar."""
        state_file = self.data_dir / "accounts_state.json"
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {"hidden": [], "autologon": False}
        accounts = winutil.local_accounts()
        want = rules.accounts_to_hide(accounts) if self.policy.get("hide_admins") else []
        for name in state["hidden"]:  # papar semula yang tidak lagi perlu disorok
            if name not in want:
                winutil.set_account_hidden(name, False)
        for name in want:
            winutil.set_account_hidden(name, True)
        auto = self.policy.get("autologon") or None
        names = {a["name"].lower(): a for a in accounts}
        warning = None
        if auto and auto.get("user"):
            acct = names.get(auto["user"].lower())
            if not acct:
                warning = f"Akaun '{auto['user']}' tiada di PC ini"
                auto = None
            elif acct["admin"]:
                warning = f"Akaun '{auto['user']}' ialah Administrator; tukar kepada Standard User"
        if auto:
            winutil.set_autologon(auto["user"], auto.get("password", ""))
        elif state.get("autologon"):
            winutil.set_autologon(None)
        state = {"hidden": want, "autologon": bool(auto)}
        state_file.write_text(json.dumps(state), encoding="utf-8")
        self.accounts_info = {"hidden": want, "autologon": auto["user"] if auto else None, "warning": warning,
                              "admins": [a["name"] for a in accounts if a["admin"] and not a["disabled"]
                                         and a["name"].lower() not in rules.BUILTIN_ACCOUNTS]}

    def policy_status(self) -> dict[str, Any]:
        """Semak semula registry: adakah sekatan web benar-benar tertulis untuk Chrome & Edge?"""
        status: dict[str, Any] = {"type": "policy_status", "full_access": bool(self.policy.get("full_access")),
                                  "expected": len(self.policy.get("blocked_sites", [])),
                                  "error": getattr(self, "policy_error", None)}
        try:
            status["browsers"] = winutil.browser_policy_counts()
        except Exception as exc:  # noqa: BLE001
            status["error"] = status["error"] or str(exc)[:200]
        session = winutil.active_session()
        user = winutil.session_user(session)
        status["admin_user"] = bool(user and self._is_admin(user))
        status["accounts"] = getattr(self, "accounts_info", None)
        return status

    async def on_connect(self) -> None:
        session = winutil.active_session()
        user = winutil.session_user(session)
        await self.link.send({
            "type": "hello", "version": VERSION, "user": user, "macs": local_macs(),
            "is_admin": bool(user and self._is_admin(user)),
        })

    async def on_message(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "policy":
            changed = msg != self.policy
            self.policy = msg
            if changed:
                self.policy_file.write_text(json.dumps(msg), encoding="utf-8")
                await asyncio.to_thread(self.apply_policy)
                log.info("Polisi dikemas kini (full_access=%s)", msg.get("full_access"))
            await self.link.send(await asyncio.to_thread(self.policy_status))
        elif kind == "wake":
            # ulang siaran Wake-on-LAN dari rangkaian PC ini (membantu jika PC guru di rangkaian lain)
            macs = [str(m) for m in (msg.get("macs") or [])][:500]
            await asyncio.to_thread(wol.send_wake, macs, wol.broadcast_targets(_local_ipv4()))
        elif kind == "update":
            ok, text = await asyncio.to_thread(self.self_update, msg)
            await self.link.send({"type": "action_result", "action": "update", "ok": ok, "msg": text})
        elif kind == "power":
            ok, text = await asyncio.to_thread(self.power, str(msg.get("action")))
            await self.link.send({"type": "action_result", "action": msg.get("action"), "ok": ok, "msg": text})
        elif kind == "kill":
            ok, text = await asyncio.to_thread(self.kill_app, str(msg.get("name", "")))
            await self.link.send({"type": "action_result", "action": "kill", "ok": ok, "msg": text})
        elif kind == "run_installer":
            ok, text = await asyncio.to_thread(self.run_installer, msg)
            await self.link.send({"type": "install_result", "id": msg.get("id"), "ok": ok, "msg": text})

    # ---------------- pemantauan proses ----------------
    def _is_admin(self, user: str) -> bool:
        if user not in self.admin_cache:
            self.admin_cache[user] = winutil.is_user_admin(user)
        return self.admin_cache[user]

    def _usb(self) -> list[str]:
        ts, drives = self.usb_cache
        if time.time() - ts > 10:
            drives = winutil.removable_drives()
            self.usb_cache = (time.time(), drives)
        return drives

    def scan(self) -> list[dict[str, Any]]:
        """Satu pusingan semakan proses. Pulangkan mesej untuk dihantar ke server."""
        out: list[dict[str, Any]] = []
        session = winutil.active_session()
        user = winutil.session_user(session)
        if not user or (self._is_admin(user) and not self.policy.get("enforce_admins")):
            self.seen_pids.clear()
            return out
        self._ensure_taskmgr(session, user)

        blocked_apps = self.policy.get("blocked_apps", [])
        block_installs = self.policy.get("block_installs", False)
        watch = winutil.user_folders(session)
        usb = self._usb()
        now = time.time()
        alive: set[int] = set()

        for p in psutil.process_iter(["pid", "name", "exe", "username"]):
            info = p.info
            pid, name = info["pid"], info.get("name") or ""
            alive.add(pid)
            lname = name.lower()

            # 1) Prompt password admin (UAC) dalam sesi pelajar
            if block_installs and lname == CONSENT and winutil.process_session(pid) == session:
                if pid not in self.seen_pids:
                    _kill(p)
                    log.info("Prompt UAC disekat")
                    if now - self.consent_reported > 10:
                        self.consent_reported = now
                        out.append({"type": "uac_blocked"})
                self.seen_pids.add(pid)
                continue

            owner = (info.get("username") or "").split("\\")[-1].lower()
            if owner != user.lower():
                continue

            # 2) Program / game disekat
            pattern = rules.match_blocked_app(name, blocked_apps)
            if pattern:
                _kill(p)
                if now - self.app_reported.get(lname, 0) > 30:
                    self.app_reported[lname] = now
                    out.append({"type": "blocked_app", "name": name})
                continue

            if pid in self.seen_pids:
                continue
            self.seen_pids.add(pid)

            # 3) Installer atau program dari Downloads/USB
            if block_installs:
                cmdline = _cmdline(p) if lname == "msiexec.exe" else None
                path = rules.installer_path(name, info.get("exe"), cmdline, watch, usb)
                if path:
                    _kill_tree(p)
                    key = path.lower()
                    if now - self.install_reported.get(key, 0) > 120:
                        self.install_reported[key] = now
                        out.append(self._install_request(path, user))

        self.seen_pids &= alive
        return out

    def _install_request(self, path: str, user: str) -> dict[str, Any]:
        req: dict[str, Any] = {"type": "install_request", "id": uuid.uuid4().hex,
                               "path": path, "name": ntpath.basename(path), "user": user}
        try:
            req["size"] = os.path.getsize(path)
            req["sha256"] = rules.sha256_file(path)
        except OSError:
            pass
        log.info("Installer disekat: %s", path)
        return req

    def _ensure_taskmgr(self, session: int, user: str) -> None:
        if self.taskmgr_user == user:
            return
        try:
            sid = winutil.token_sid(winutil.user_token(session))
            winutil.set_task_manager_disabled(sid, not self.policy.get("full_access", False))
            self.taskmgr_user = user
        except Exception:  # noqa: BLE001
            log.exception("Gagal set Task Manager")

    async def enforce_loop(self) -> None:
        while True:
            try:
                for msg in await asyncio.to_thread(self.scan):
                    await self.link.send(msg)
            except Exception:  # noqa: BLE001
                log.exception("Ralat semakan proses")
            await asyncio.sleep(1)

    # ---------------- agent UI ----------------
    def ui_cmdline(self) -> str:
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}" --mode ui'
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        script = Path(__file__).resolve().parent / "pcmm_agent.py"
        return f'"{pythonw}" "{script}" --mode ui'

    def ensure_ui(self) -> None:
        session = winutil.active_session()
        if session == winutil.NO_SESSION or not winutil.session_user(session):
            return
        for p in psutil.process_iter(["pid", "cmdline"]):
            cmd = p.info.get("cmdline") or []
            if "--mode" in cmd and "ui" in cmd and winutil.process_session(p.info["pid"]) == session:
                return
        log.info("Melancarkan agent UI dalam sesi %s", session)
        winutil.launch_as_user(self.ui_cmdline(), session)

    async def ui_watchdog(self) -> None:
        await asyncio.sleep(5)
        while True:
            try:
                await asyncio.to_thread(self.ensure_ui)
            except Exception:  # noqa: BLE001
                log.exception("Gagal lancar agent UI")
            await asyncio.sleep(10)

    # ---------------- kemas kini automatik ----------------
    def self_update(self, msg: dict[str, Any]) -> tuple[bool, str]:
        """Muat turun setup pelajar terkini dari PC guru dan pasang secara senyap."""
        import urllib.request

        version = str(msg.get("version", ""))
        expected = str(msg.get("sha256", ""))
        path = str(msg.get("path", "/download/pelajar"))
        if not path.startswith("/download/") or not expected:
            return False, "Arahan kemas kini tidak sah"
        base = self.cfg["server"].rstrip("/")
        base = "http" + base[2:] if base.startswith("ws") else base
        target_dir = self.data_dir / "updates"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"PCMM-Pelajar-Setup-{version or 'baru'}.exe"
        try:
            if not (target.is_file() and rules.sha256_file(str(target)) == expected):
                part = target.with_suffix(".part")
                with urllib.request.urlopen(base + path, timeout=300) as resp, open(part, "wb") as f:
                    shutil.copyfileobj(resp, f)
                if rules.sha256_file(str(part)) != expected:
                    part.unlink(missing_ok=True)
                    return False, "Fail kemas kini rosak (SHA-256 tidak sepadan)"
                part.replace(target)
        except OSError as exc:
            return False, f"Gagal muat turun kemas kini: {exc}"
        log_file = self.data_dir / "logs" / "update-install.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        exe = str(target).replace("'", "''")
        script = (
            f"$a = New-ScheduledTaskAction -Execute '{exe}' "
            f"-Argument '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=\"{log_file}\"'; "
            "$p = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest; "
            "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
            "-ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew; "
            "Register-ScheduledTask -TaskName 'PCMM_Update' -Action $a -Principal $p -Settings $s -Force | Out-Null; "
            "Start-ScheduledTask -TaskName 'PCMM_Update'"
        )
        res = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                              "-Command", script], capture_output=True, text=True, creationflags=0x08000000)
        if res.returncode != 0:
            return False, "Gagal mula pemasangan: " + (res.stderr or res.stdout).strip()[:200]
        log.info("Kemas kini ke versi %s bermula", version)
        return True, f"Mengemas kini ke versi {version}"

    # ---------------- kuasa & tutup aplikasi ----------------
    def power(self, action: str) -> tuple[bool, str]:
        flags = 0x08000000  # CREATE_NO_WINDOW
        note = "PC ini akan ditutup oleh cikgu. Simpan kerja anda."
        if action == "shutdown":
            cmd = ["shutdown", "/s", "/f", "/t", "15", "/c", note]
        elif action == "restart":
            cmd = ["shutdown", "/r", "/f", "/t", "15", "/c", note.replace("ditutup", "dihidupkan semula")]
        elif action == "logoff":
            session = winutil.active_session()
            if session == winutil.NO_SESSION or not winutil.session_user(session):
                return False, "Tiada pengguna log masuk"
            winutil.logoff_session(session)
            return True, "Pengguna dilog keluar"
        else:
            return False, "Tindakan tidak dikenali"
        res = subprocess.run(cmd, capture_output=True, text=True, creationflags=flags)
        return res.returncode == 0, (res.stderr or res.stdout or "OK").strip()[:200]

    def kill_app(self, name: str) -> tuple[bool, str]:
        session = winutil.active_session()
        user = (winutil.session_user(session) or "").lower()
        lname = name.lower()
        count = 0
        for p in psutil.process_iter(["pid", "name", "username"]):
            owner = (p.info.get("username") or "").split("\\")[-1].lower()
            if (p.info.get("name") or "").lower() == lname and owner == user:
                _kill(p)
                count += 1
        return count > 0, f"{count} proses {name} ditutup" if count else f"{name} tidak berjalan"

    # ---------------- pasang yang diluluskan ----------------
    def run_installer(self, msg: dict[str, Any]) -> tuple[bool, str]:
        src = str(msg.get("path", ""))
        if not os.path.isfile(src):
            return False, "Fail installer tidak dijumpai (mungkin telah dipadam)"
        ext = os.path.splitext(src)[1].lower()
        if ext not in RUNNABLE_EXTS:
            return False, f"Jenis fail {ext} tidak disokong"
        dest_dir = self.data_dir / "approved" / str(uuid.UUID(str(msg.get("id")))).replace("-", "")
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / ntpath.basename(src)
        shutil.copyfile(src, dest)
        expected = msg.get("sha256")
        if expected and rules.sha256_file(str(dest)) != expected:
            dest.unlink(missing_ok=True)
            return False, "Fail telah diubah selepas permohonan dibuat. Pemasangan dibatalkan."
        session = winutil.active_session()
        if session == winutil.NO_SESSION:
            return False, "Tiada pengguna log masuk"
        cmd = f'msiexec.exe /i "{dest}"' if ext == ".msi" else f'"{dest}"'
        winutil.launch_elevated_in_session(cmd, session, str(dest_dir))
        log.info("Installer diluluskan dijalankan: %s", dest)
        self._cleanup_approved()
        return True, "Installer dijalankan"

    def _cleanup_approved(self) -> None:
        cutoff = time.time() - 7 * 86400
        for d in (self.data_dir / "approved").glob("*"):
            try:
                if d.stat().st_mtime < cutoff:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass

    async def run(self) -> None:
        await asyncio.to_thread(self.apply_policy)
        await asyncio.gather(self.link.run(), self.enforce_loop(), self.ui_watchdog())


def _local_ipv4() -> list[str]:
    out = []
    for addrs in psutil.net_if_addrs().values():
        for a in addrs:
            if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254.")):
                out.append(a.address)
    return out


def local_macs() -> list[str]:
    """Alamat MAC kad rangkaian yang aktif (untuk Wake-on-LAN)."""
    stats = psutil.net_if_stats()
    macs = []
    for name, addrs in psutil.net_if_addrs().items():
        st = stats.get(name)
        if not (st and st.isup):
            continue
        has_ip = any(a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254."))
                     for a in addrs)
        for a in addrs:
            if has_ip and a.family == psutil.AF_LINK:
                m = wol.normalize_mac(a.address)
                if m and m not in macs:
                    macs.append(m)
    return macs


def _cmdline(p: psutil.Process) -> list[str]:
    try:
        return p.cmdline()
    except psutil.Error:
        return []


def _kill(p: psutil.Process) -> None:
    try:
        p.kill()
    except psutil.Error:
        pass


def _kill_tree(p: psutil.Process) -> None:
    try:
        children = p.children(recursive=True)
    except psutil.Error:
        children = []
    for c in children:
        _kill(c)
    _kill(p)
