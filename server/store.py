"""Penyimpanan data (SQLite) untuk PC Monitor Master."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_SETTINGS: dict[str, Any] = {
    # Corak URL mengikut format polisi Chrome/Edge (URLBlocklist).
    "blocked_sites": [
        "youtube.com",
        "m.youtube.com",
        "tiktok.com",
        "facebook.com",
        "instagram.com",
        "twitter.com",
        "x.com",
        "roblox.com",
        "poki.com",
        "crazygames.com",
        "friv.com",
        "y8.com",
    ],
    "allowed_sites": [],
    # Nama proses yang akan ditutup serta-merta (boleh guna * dan ?).
    "blocked_apps": [
        "steam.exe",
        "epicgameslauncher.exe",
        "robloxplayerbeta.exe",
        "robloxplayerlauncher.exe",
        "minecraft*.exe",
        "riotclient*.exe",
        "valorant*.exe",
        "leagueclient*.exe",
        "battle.net.exe",
        "genshinimpact.exe",
        "firefox.exe",
        "opera.exe",
        "brave.exe",
        "tor.exe",
    ],
    "global_full_access": False,
    "safe_search": True,
    "block_installs": True,
    "block_admins": True,
    "block_other_browsers": True,
    "hide_admin_accounts": True,
    "auto_login": False,
    "student_account": "",
    "student_password": "",
    "screenshot_interval": 5,
    "telegram_alert_blocked_apps": True,
    "remote_access": True,
    "auto_update": True,
}


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._init()

    def _init(self) -> None:
        with self._lock:
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL, pc TEXT, kind TEXT NOT NULL, detail TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
                CREATE TABLE IF NOT EXISTS install_requests (
                    id TEXT PRIMARY KEY, ts REAL NOT NULL, pc TEXT NOT NULL,
                    user TEXT, name TEXT NOT NULL, path TEXT NOT NULL,
                    sha256 TEXT, size INTEGER, status TEXT NOT NULL,
                    decided_ts REAL, decided_by TEXT
                );
                CREATE TABLE IF NOT EXISTS links (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
                    url TEXT NOT NULL, targets TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pc_flags (
                    pc TEXT PRIMARY KEY, full_access INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS known_pcs (
                    pc TEXT PRIMARY KEY, data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, expires REAL NOT NULL
                );
                """
            )
            self._db.commit()

    # ---------- settings ----------
    def get_settings(self) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute("SELECT v FROM kv WHERE k='settings'").fetchone()
        saved = json.loads(row["v"]) if row else {}
        merged = dict(DEFAULT_SETTINGS)
        merged.update({k: v for k, v in saved.items() if k in DEFAULT_SETTINGS})
        return merged

    def update_settings(self, changes: dict[str, Any]) -> dict[str, Any]:
        current = self.get_settings()
        for key, value in changes.items():
            if key not in DEFAULT_SETTINGS:
                continue
            expected = type(DEFAULT_SETTINGS[key])
            if expected is list:
                value = [str(x).strip() for x in value if str(x).strip()]
            elif expected is bool:
                value = bool(value)
            elif expected is int:
                value = max(1, int(value))
            current[key] = value
        with self._lock:
            self._db.execute(
                "INSERT INTO kv(k, v) VALUES('settings', ?) "
                "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                (json.dumps(current),),
            )
            self._db.commit()
        return current

    # ---------- per-PC full access ----------
    def get_pc_full_access(self) -> dict[str, bool]:
        with self._lock:
            rows = self._db.execute("SELECT pc, full_access FROM pc_flags").fetchall()
        return {r["pc"]: bool(r["full_access"]) for r in rows}

    def set_pc_full_access(self, pc: str, on: bool) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO pc_flags(pc, full_access) VALUES(?, ?) "
                "ON CONFLICT(pc) DO UPDATE SET full_access=excluded.full_access",
                (pc, int(on)),
            )
            self._db.commit()

    # ---------- PC yang pernah bersambung (kekal selepas restart) ----------
    def known_pcs(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT pc, data FROM known_pcs").fetchall()
        return {r["pc"]: json.loads(r["data"]) for r in rows}

    def save_pc(self, pc: str, data: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO known_pcs(pc, data) VALUES(?, ?) "
                "ON CONFLICT(pc) DO UPDATE SET data=excluded.data",
                (pc, json.dumps(data)),
            )
            self._db.commit()

    def forget_pc(self, pc: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM known_pcs WHERE pc=?", (pc,))
            self._db.commit()
        groups = self.get_groups()
        for g in groups:
            if pc in g["pcs"]:
                g["pcs"].remove(pc)
        self.save_groups(groups)

    # ---------- sesi log masuk dashboard (kekal selepas restart) ----------
    # Hanya hash token disimpan, jadi fail database tidak boleh dipakai untuk log masuk.
    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def add_session(self, token: str, expires: float) -> None:
        with self._lock:
            self._db.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
            self._db.execute(
                "INSERT OR REPLACE INTO sessions(token_hash, expires) VALUES(?, ?)",
                (self._token_hash(token), expires),
            )
            self._db.commit()

    def session_valid(self, token: str) -> bool:
        with self._lock:
            row = self._db.execute(
                "SELECT expires FROM sessions WHERE token_hash=?", (self._token_hash(token),)
            ).fetchone()
        if not row:
            return False
        if row["expires"] < time.time():
            self.drop_session(token)
            return False
        return True

    def drop_session(self, token: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM sessions WHERE token_hash=?", (self._token_hash(token),))
            self._db.commit()

    def drop_other_sessions(self, keep: str | None) -> None:
        with self._lock:
            self._db.execute(
                "DELETE FROM sessions WHERE token_hash != ?", (self._token_hash(keep or ""),)
            )
            self._db.commit()

    # ---------- folder (kumpulan PC) ----------
    def get_groups(self) -> list[dict[str, Any]]:
        with self._lock:
            row = self._db.execute("SELECT v FROM kv WHERE k='groups'").fetchone()
        return json.loads(row["v"]) if row else []

    def save_groups(self, groups: list[dict[str, Any]]) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO kv(k, v) VALUES('groups', ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                (json.dumps(groups),),
            )
            self._db.commit()

    # ---------- events ----------
    def add_event(self, pc: str | None, kind: str, detail: dict[str, Any]) -> dict[str, Any]:
        ts = time.time()
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO events(ts, pc, kind, detail) VALUES(?, ?, ?, ?)",
                (ts, pc, kind, json.dumps(detail)),
            )
            self._db.commit()
            event_id = cur.lastrowid
        return {"id": event_id, "ts": ts, "pc": pc, "kind": kind, "detail": detail}

    def recent_events(self, limit: int = 100, pc: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM events"
        args: list[Any] = []
        if pc:
            query += " WHERE pc=?"
            args.append(pc)
        query += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._db.execute(query, args).fetchall()
        return [
            {"id": r["id"], "ts": r["ts"], "pc": r["pc"], "kind": r["kind"],
             "detail": json.loads(r["detail"])}
            for r in rows
        ]

    def prune_events(self, keep_days: int = 30) -> None:
        cutoff = time.time() - keep_days * 86400
        with self._lock:
            self._db.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
            self._db.commit()

    # ---------- install requests ----------
    def add_install_request(self, req: dict[str, Any]) -> dict[str, Any]:
        row = {
            "id": req["id"], "ts": time.time(), "pc": req["pc"], "user": req.get("user"),
            "name": req["name"], "path": req["path"], "sha256": req.get("sha256"),
            "size": req.get("size"), "status": "pending", "decided_ts": None,
            "decided_by": None,
        }
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO install_requests VALUES "
                "(:id, :ts, :pc, :user, :name, :path, :sha256, :size, :status, "
                ":decided_ts, :decided_by)",
                row,
            )
            self._db.commit()
        return row

    def get_install_request(self, req_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM install_requests WHERE id=?", (req_id,)
            ).fetchone()
        return dict(row) if row else None

    def decide_install_request(self, req_id: str, status: str, by: str) -> dict[str, Any] | None:
        """Tukar status 'pending' kepada approved/denied. Pulangkan None jika sudah diputuskan."""
        with self._lock:
            cur = self._db.execute(
                "UPDATE install_requests SET status=?, decided_ts=?, decided_by=? "
                "WHERE id=? AND status='pending'",
                (status, time.time(), by, req_id),
            )
            self._db.commit()
            if cur.rowcount == 0:
                return None
        return self.get_install_request(req_id)

    def set_install_status(self, req_id: str, status: str) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE install_requests SET status=? WHERE id=?", (status, req_id)
            )
            self._db.commit()

    def install_requests(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM install_requests ORDER BY ts DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------- links ----------
    def add_link(self, url: str, targets: list[str] | str) -> dict[str, Any]:
        ts = time.time()
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO links(ts, url, targets) VALUES(?, ?, ?)",
                (ts, url, json.dumps(targets)),
            )
            self._db.commit()
        return {"id": cur.lastrowid, "ts": ts, "url": url, "targets": targets}

    def recent_links(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM links ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {"id": r["id"], "ts": r["ts"], "url": r["url"], "targets": json.loads(r["targets"])}
            for r in rows
        ]

    def links_since(self, since_ts: float) -> list[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT url FROM links WHERE ts >= ?", (since_ts,)
            ).fetchall()
        return [r["url"] for r in rows]
