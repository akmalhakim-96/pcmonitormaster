"""Kemas kini automatik dari GitHub Releases.

- PC guru: semak version.json di halaman Releases. Jika ada versi baharu, muat turun
  PCMM-Guru-Setup.exe, semak SHA-256, dan pasang secara senyap (/VERYSILENT).
- PC pelajar: server memberitahu agent bila setup pelajar yang dibundel lebih baharu;
  agent memuat turun dari PC guru (melalui WiFi sekolah) dan memasang sendiri.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger("pcmm.update")

DEFAULT_UPDATE_URL = "https://github.com/akmalhakim-96/pcmonitormaster/releases/download/terkini"
TASK_NAME = "PCMM_Update"
SILENT_ARGS = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"


def parse_version(v: Any) -> tuple[int, ...] | None:
    """'1.0.42' -> (1, 0, 42). 'dev' atau tidak sah -> None (tidak dikemas kini secara automatik)."""
    try:
        parts = tuple(int(x) for x in str(v).strip().lstrip("v").split("."))
        return parts if parts else None
    except ValueError:
        return None


def is_newer(candidate: Any, current: Any) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    return a is not None and b is not None and a > b


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_bundle_info(downloads: Path) -> dict[str, Any]:
    """Maklumat versi setup pelajar yang dibundel bersama pemasangan PC guru."""
    try:
        return json.loads((downloads / "version.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def installer_task_script(installer: Path, log_file: Path, task: str = TASK_NAME) -> str:
    """Skrip PowerShell: daftar & mula tugas SYSTEM yang menjalankan pemasang secara senyap.

    Berjalan walaupun laptop guna bateri (lalai Task Scheduler menghalangnya).
    """
    exe = str(installer).replace("'", "''")
    args = f'{SILENT_ARGS} /LOG="{log_file}"'.replace("'", "''")
    return (
        f"$a = New-ScheduledTaskAction -Execute '{exe}' -Argument '{args}'; "
        "$p = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest; "
        "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew; "
        f"Register-ScheduledTask -TaskName '{task}' -Action $a -Principal $p -Settings $s -Force | Out-Null; "
        f"Start-ScheduledTask -TaskName '{task}'"
    )


def run_detached_installer(installer: Path, log_file: Path) -> None:
    """Jalankan pemasang di luar proses server (pemasang akan menutup server semasa memasang)."""
    if sys.platform != "win32":
        raise RuntimeError("Kemas kini automatik hanya untuk Windows")
    res = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-Command", installer_task_script(installer, log_file)],
        capture_output=True, text=True, creationflags=0x08000000)
    if res.returncode != 0:
        raise RuntimeError("Gagal mula pemasang: " + (res.stderr or res.stdout).strip()[:300])


class Updater:
    def __init__(self, current: str, update_url: str, work_dir: Path):
        self.current = current
        self.update_url = update_url.rstrip("/")
        self.work_dir = work_dir
        self.latest: dict[str, Any] | None = None
        self.state = "idle"  # idle | checking | downloading | installing | error
        self.error: str | None = None
        self._lock = asyncio.Lock()

    @property
    def available(self) -> bool:
        return bool(self.latest) and is_newer(self.latest.get("version"), self.current)

    def info(self) -> dict[str, Any]:
        return {
            "current": self.current,
            "latest": (self.latest or {}).get("version"),
            "available": self.available,
            "state": self.state,
            "error": self.error,
            "dev": parse_version(self.current) is None,
        }

    async def check(self) -> dict[str, Any]:
        self.state, self.error = "checking", None
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                r = await client.get(f"{self.update_url}/version.json")
                r.raise_for_status()
                self.latest = json.loads(r.content.decode("utf-8-sig"))
            self.state = "idle"
        except httpx.HTTPStatusError as exc:
            self.state = "error"
            self.error = ("Maklumat versi belum ada di GitHub Releases." if exc.response.status_code == 404
                          else f"GitHub menjawab ralat {exc.response.status_code}. Cuba lagi nanti.")
            log.warning("Semak kemas kini: %s", exc)
        except Exception as exc:  # noqa: BLE001
            self.state, self.error = "error", "Tidak dapat semak kemas kini. Pastikan PC guru ada internet."
            log.warning("Semak kemas kini: %s", exc)
        return self.info()

    async def install(self) -> dict[str, Any]:
        """Muat turun & pasang versi terkini PC guru. Server akan restart sendiri."""
        if not self.available:
            return self.info()
        if self._lock.locked():  # sudah sedang berjalan (butang ditekan dua kali / semakan automatik)
            return self.info()
        async with self._lock:
            latest = self.latest or {}
            name = latest.get("guru_file", "PCMM-Guru-Setup.exe")
            expected = latest.get("guru_sha256")
            self.work_dir.mkdir(parents=True, exist_ok=True)
            target = self.work_dir / f"PCMM-Guru-Setup-{latest['version']}.exe"
            log_file = self.work_dir.parent / "logs" / "update-install.log"
            log_file.parent.mkdir(parents=True, exist_ok=True)
            self.error = None
            try:
                # Fail yang sudah dimuat turun dengan betul digunakan semula (mungkin sedang dibuka pemasang)
                if not (target.is_file() and expected and sha256_file(target) == expected):
                    self.state = "downloading"
                    part = target.with_suffix(".part")
                    async with httpx.AsyncClient(timeout=600, follow_redirects=True) as client:
                        async with client.stream("GET", f"{self.update_url}/{name}") as r:
                            r.raise_for_status()
                            with open(part, "wb") as f:
                                async for chunk in r.aiter_bytes(1 << 20):
                                    f.write(chunk)
                    if expected and sha256_file(part) != expected:
                        part.unlink(missing_ok=True)
                        raise RuntimeError("Fail kemas kini rosak (SHA-256 tidak sepadan)")
                    part.replace(target)
                self.state = "installing"
                run_detached_installer(target, log_file)
                log.info("Memasang versi %s", latest["version"])
            except PermissionError:
                self.state = "installing"
                self.error = "Pemasang sedang berjalan. Tunggu 1–2 minit, kemudian muat semula halaman."
            except Exception as exc:  # noqa: BLE001
                self.state, self.error = "error", str(exc)
                log.warning("Kemas kini gagal: %s", exc)
            return self.info()
