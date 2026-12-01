"""Lokasi fail dan tetapan server (config.json)."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import sys
from pathlib import Path
from typing import Any

FROZEN = bool(getattr(sys, "frozen", False))
# Fail dashboard (dibundel dalam .exe bila FROZEN)
RES_DIR = Path(getattr(sys, "_MEIPASS", "")) / "server" if FROZEN else Path(__file__).resolve().parent
STATIC_DIR = RES_DIR / "static"
# Folder program: downloads/ (setup pelajar & APK) dan cloudflared.exe
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
DOWNLOADS_DIR = APP_DIR / "downloads"


def default_data_dir() -> Path:
    env = os.environ.get("PCMM_DATA")
    if env:
        return Path(env)
    if FROZEN:
        return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "PCMonitorMasterServer"
    return Path(__file__).resolve().parent


def new_install_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


class Config(dict):
    """dict biasa yang tahu cara menyimpan dirinya sendiri."""

    def __init__(self, data: dict[str, Any], path: Path | None = None):
        super().__init__(data)
        self.path = path

    def save(self) -> None:
        if self.path is None:
            return
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(self), indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def update_and_save(self, **changes: Any) -> None:
        self.update(changes)
        self.save()


def load_config(path: Path | None = None) -> Config:
    path = path or default_data_dir() / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    defaults = {
        "agent_token": secrets.token_urlsafe(24),
        "ui_token": secrets.token_urlsafe(24),
        "install_code": new_install_code(),
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "db_path": "pcmm.db",
        "port": 8000,
    }
    changed = False
    for key, value in defaults.items():
        if key not in data:
            data[key] = value
            changed = True
    cfg = Config(data, path)
    if changed:
        cfg.save()
    return cfg


# ---------------- password ----------------
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return f"pbkdf2${salt}${digest.hex()}"


def check_password(cfg: dict[str, Any], password: str) -> bool:
    stored = cfg.get("dashboard_password_hash")
    if stored:
        try:
            _, salt, digest = stored.split("$")
        except ValueError:
            return False
        test = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
        return hmac.compare_digest(test.hex(), digest)
    plain = cfg.get("dashboard_password")  # format lama
    return bool(plain) and hmac.compare_digest(password.encode(), str(plain).encode())


def needs_setup(cfg: dict[str, Any]) -> bool:
    return not (cfg.get("dashboard_password_hash") or cfg.get("dashboard_password"))


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()
