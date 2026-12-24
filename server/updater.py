"""Kemas kini automatik dari GitHub Releases.

- PC guru: semak version.json di halaman Releases. Jika ada versi baharu, muat turun
  PCMM-Guru-Setup.exe, semak SHA-256, dan pasang secara senyap (/VERYSILENT).
- PC pelajar: server memberitahu agent bila setup pelajar yang dibundel lebih baharu;
  agent memuat turun dari PC guru (melalui WiFi sekolah) dan memasang sendiri.
"""
from __future__ import annotations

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


def run_detached_installer(installer: Path) -> None:
    """Jalankan pemasang melalui tugas Task Scheduler sekali sahaja (sebagai SYSTEM).

    Pemasang akan menutup server/agent semasa memasang, jadi ia mesti berjalan di luar proses kita.
    """
    if sys.platform != "win32":
        raise RuntimeError("Kemas kini automatik hanya untuk Windows")
    flags = 0x08000000  # CREATE_NO_WINDOW
    tr = f"{installer} {SILENT_ARGS}"
    subprocess.run(["schtasks", "/Create", "/F", "/TN", TASK_NAME, "/SC", "ONCE", "/ST", "23:59",
                    "/RU", "SYSTEM", "/RL", "HIGHEST", "/TR", tr],
                   check=True, capture_output=True, creationflags=flags)
    subprocess.run(["schtasks", "/Run", "/TN", TASK_NAME], check=True, capture_output=True,
                   creationflags=flags)


class Updater:
    def __init__(self, current: str, update_url: str, work_dir: Path):
        self.current = current
        self.update_url = update_url.rstrip("/")
        self.work_dir = work_dir
        self.latest: dict[str, Any] | None = None
        self.state = "idle"  # idle | checking | downloading | installing | error
        self.error: str | None = None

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
        latest = self.latest or {}
        name = latest.get("guru_file", "PCMM-Guru-Setup.exe")
        self.work_dir.mkdir(parents=True, exist_ok=True)
        target = self.work_dir / f"PCMM-Guru-Setup-{latest['version']}.exe"
        try:
            self.state = "downloading"
            async with httpx.AsyncClient(timeout=600, follow_redirects=True) as client:
                async with client.stream("GET", f"{self.update_url}/{name}") as r:
                    r.raise_for_status()
                    with open(target, "wb") as f:
                        async for chunk in r.aiter_bytes(1 << 20):
                            f.write(chunk)
            expected = latest.get("guru_sha256")
            if expected and sha256_file(target) != expected:
                target.unlink(missing_ok=True)
                raise RuntimeError("Fail kemas kini rosak (SHA-256 tidak sepadan)")
            self.state = "installing"
            run_detached_installer(target)
            log.info("Memasang versi %s", latest["version"])
        except Exception as exc:  # noqa: BLE001
            self.state, self.error = "error", str(exc)
            log.warning("Kemas kini gagal: %s", exc)
        return self.info()
