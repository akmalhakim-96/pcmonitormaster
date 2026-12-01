"""PC Monitor Master - server web app.

Jalankan:  python -m server            (atau start_server.bat di PC guru)
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .policy import build_policy, normalize_url
from .store import Store
from .telegram_bot import TelegramBot, esc

log = logging.getLogger("pcmm")
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
CONFIG_PATH = BASE_DIR / "config.json"
SESSION_COOKIE = "pcmm_session"
SESSION_TTL = 30 * 86400
APP_ALERT_COOLDOWN = 300  # saat; elak spam alert untuk app yang sama


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Baca config.json. Jika tiada, cipta satu dengan password & token rawak."""
    if not path.exists():
        cfg = {
            "dashboard_password": secrets.token_urlsafe(9),
            "agent_token": secrets.token_urlsafe(24),
            "ui_token": secrets.token_urlsafe(24),
            "telegram_bot_token": "",
            "telegram_chat_id": "",
            "db_path": "pcmm.db",
        }
        path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        print("=" * 60)
        print("config.json baharu dicipta di", path)
        print("Password dashboard :", cfg["dashboard_password"])
        print("=" * 60)
    return json.loads(path.read_text(encoding="utf-8"))


class Hub:
    """Keadaan semasa: PC yang bersambung, dashboard yang dibuka, dan arahan."""

    def __init__(self, store: Store, telegram: TelegramBot | None):
        self.store = store
        self.telegram = telegram
        self.pcs: dict[str, dict[str, Any]] = {}
        self.agents: dict[tuple[str, str], WebSocket] = {}
        self.dashboards: dict[WebSocket, str | None] = {}  # ws -> PC yang sedang difokus
        self.thumbs: dict[str, dict[str, Any]] = {}
        self.live_mode: dict[str, tuple] = {}
        self.tg_messages: dict[str, int] = {}
        self.app_alerts: dict[tuple[str, str], float] = {}

    # ---------- utiliti ----------
    def pc(self, name: str) -> dict[str, Any]:
        if name not in self.pcs:
            self.pcs[name] = {
                "name": name, "service_online": False, "ui_online": False,
                "user": None, "active_window": None, "active_process": None,
                "apps": [], "last_seen": None, "locked": False, "ip": None,
                "is_admin": False, "version": None,
            }
        return self.pcs[name]

    def pc_view(self, name: str) -> dict[str, Any]:
        data = dict(self.pc(name))
        pc_flags = self.store.get_pc_full_access()
        settings = self.store.get_settings()
        data["full_access"] = pc_flags.get(name, False) or settings["global_full_access"]
        data["pc_full_access"] = pc_flags.get(name, False)
        data["online"] = data["service_online"] or data["ui_online"]
        return data

    def all_pcs(self) -> list[dict[str, Any]]:
        return [self.pc_view(n) for n in sorted(self.pcs, key=_natural_key)]

    def resolve_targets(self, targets: Any) -> list[str]:
        if targets in (None, "*", "all") or targets == ["*"]:
            return sorted(self.pcs, key=_natural_key)
        if isinstance(targets, str):
            targets = [targets]
        return [t for t in targets if t in self.pcs]

    async def broadcast(self, msg: dict[str, Any]) -> None:
        dead = []
        for ws in list(self.dashboards):
            try:
                await ws.send_json(msg)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.dashboards.pop(ws, None)

    async def send_agent(self, pc: str, role: str, msg: dict[str, Any]) -> bool:
        ws = self.agents.get((pc, role))
        if not ws:
            return False
        try:
            await ws.send_json(msg)
            return True
        except Exception:  # noqa: BLE001
            return False

    async def pc_changed(self, name: str) -> None:
        await self.broadcast({"type": "pc", "pc": self.pc_view(name)})

    async def event(self, pc: str | None, kind: str, detail: dict[str, Any]) -> dict[str, Any]:
        ev = self.store.add_event(pc, kind, detail)
        await self.broadcast({"type": "event", "event": ev})
        return ev

    # ---------- polisi ----------
    def policy_for(self, name: str) -> dict[str, Any]:
        start_of_day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        links = self.store.links_since(start_of_day.timestamp())
        return build_policy(
            self.store.get_settings(),
            self.store.get_pc_full_access().get(name, False),
            links,
        )

    async def push_policy(self, names: list[str] | None = None) -> None:
        for name in names if names is not None else list(self.pcs):
            policy = self.policy_for(name)
            await self.send_agent(name, "service", policy)
            await self.send_agent(name, "ui", policy)
            await self.pc_changed(name)

    # ---------- skrin live ----------
    async def update_live(self) -> None:
        settings = self.store.get_settings()
        focused = {pc for pc in self.dashboards.values() if pc}
        for name in list(self.pcs):
            if (name, "ui") not in self.agents:
                self.live_mode.pop(name, None)
                continue
            if name in focused:
                mode = ("hi", 1)
            elif self.dashboards:
                mode = ("thumb", settings["screenshot_interval"])
            else:
                mode = ("off", 0)
            if self.live_mode.get(name) != mode:
                self.live_mode[name] = mode
                await self.send_agent(
                    name, "ui",
                    {"type": "live", "mode": mode[0], "interval": mode[1]},
                )

    # ---------- permohonan install ----------
    async def new_install_request(self, pc: str, msg: dict[str, Any]) -> None:
        req = self.store.add_install_request({
            "id": msg.get("id") or uuid.uuid4().hex, "pc": pc,
            "user": msg.get("user") or self.pc(pc).get("user"),
            "name": str(msg.get("name") or Path(str(msg.get("path", ""))).name)[:200],
            "path": str(msg.get("path", ""))[:1000],
            "sha256": msg.get("sha256"), "size": msg.get("size"),
        })
        await self.event(pc, "install_request", {"name": req["name"], "id": req["id"]})
        await self.broadcast({"type": "install_request", "request": req})
        await self.send_agent(pc, "ui", {
            "type": "message",
            "text": f"Pemasangan '{req['name']}' memerlukan kebenaran cikgu.\n"
                    f"Permohonan telah dihantar. Sila tunggu.",
        })
        if self.telegram:
            size = f"{req['size'] / 1_048_576:.1f} MB" if req.get("size") else "-"
            msg_id = await self.telegram.send(
                f"🔐 <b>Permohonan install</b>\n"
                f"PC: <b>{esc(pc)}</b>\nPengguna: {esc(req['user'])}\n"
                f"Fail: <code>{esc(req['name'])}</code> ({size})\n"
                f"Lokasi: <code>{esc(req['path'])}</code>",
                buttons=[[("✅ Proceed", f"approve:{req['id']}"),
                          ("❌ Tolak", f"deny:{req['id']}")]],
            )
            if msg_id:
                self.tg_messages[req["id"]] = msg_id

    async def decide_install(self, req_id: str, approve: bool, by: str) -> tuple[bool, str]:
        req = self.store.get_install_request(req_id)
        if not req:
            return False, "Permohonan tidak dijumpai"
        if req["status"] != "pending":
            return False, f"Sudah diputuskan ({req['status']})"
        if approve and (req["pc"], "service") not in self.agents:
            return False, f"{req['pc']} tidak online"
        req = self.store.decide_install_request(req_id, "approved" if approve else "denied", by)
        if not req:
            return False, "Sudah diputuskan"
        if approve:
            await self.send_agent(req["pc"], "service", {
                "type": "run_installer", "id": req["id"], "path": req["path"],
                "sha256": req["sha256"], "name": req["name"],
            })
            text = f"Diluluskan oleh {by}. Sedang memasang..."
        else:
            await self.send_agent(req["pc"], "ui", {
                "type": "message",
                "text": f"Permohonan pemasangan '{req['name']}' DITOLAK oleh cikgu.",
            })
            text = f"Ditolak oleh {by}."
        await self.event(req["pc"], "install_" + req["status"], {"name": req["name"], "by": by})
        await self.broadcast({"type": "install_update", "request": req})
        if self.telegram and req_id in self.tg_messages:
            await self.telegram.edit(
                self.tg_messages[req_id],
                f"{'✅' if approve else '❌'} <b>{esc(req['name'])}</b> di {esc(req['pc'])}\n{esc(text)}",
            )
        return True, text

    async def install_result(self, pc: str, msg: dict[str, Any]) -> None:
        req_id = str(msg.get("id"))
        ok = bool(msg.get("ok"))
        req = self.store.get_install_request(req_id)
        if not req:
            return
        self.store.set_install_status(req_id, "installed" if ok else "failed")
        req = self.store.get_install_request(req_id)
        await self.broadcast({"type": "install_update", "request": req})
        await self.event(pc, "install_started" if ok else "install_failed",
                         {"name": req["name"], "msg": msg.get("msg", "")})
        await self.send_agent(pc, "ui", {
            "type": "message",
            "text": (f"Cikgu telah meluluskan '{req['name']}'. Pemasangan bermula."
                     if ok else f"Pemasangan '{req['name']}' gagal: {msg.get('msg', '')}"),
        })
        if self.telegram and not ok:
            await self.telegram.send(
                f"⚠️ Pemasangan <b>{esc(req['name'])}</b> di {esc(pc)} gagal: {esc(msg.get('msg', ''))}"
            )

    # ---------- tindakan lain ----------
    async def set_full_access(self, targets: Any, on: bool) -> list[str]:
        if targets in ("*", "all", None):
            self.store.update_settings({"global_full_access": on})
            if not on:
                for name in list(self.store.get_pc_full_access()):
                    self.store.set_pc_full_access(name, False)
            names = list(self.pcs)
            label = "SEMUA PC"
        else:
            names = self.resolve_targets(targets)
            for name in names:
                self.store.set_pc_full_access(name, on)
            label = ", ".join(names)
        await self.push_policy(names)
        await self.broadcast({"type": "settings", "settings": self.store.get_settings()})
        await self.event(None, "full_access", {"on": on, "targets": label})
        return names

    async def open_url(self, targets: Any, url: str) -> list[str]:
        url = normalize_url(url)
        names = self.resolve_targets(targets)
        self.store.add_link(url, targets if isinstance(targets, str) else names)
        await self.push_policy(names)  # benarkan link ini walaupun laman disekat
        sent = []
        for name in names:
            if await self.send_agent(name, "ui", {"type": "open_url", "url": url}):
                sent.append(name)
        await self.event(None, "link_sent", {"url": url, "count": len(sent)})
        await self.broadcast({"type": "links", "links": self.store.recent_links()})
        return sent

    async def lock(self, targets: Any, on: bool, message: str = "") -> list[str]:
        names = self.resolve_targets(targets)
        for name in names:
            self.pc(name)["locked"] = on
            await self.send_agent(name, "ui", {
                "type": "lock", "on": on,
                "message": message or "Sila pandang ke hadapan 👀",
            })
            await self.pc_changed(name)
        await self.event(None, "lock" if on else "unlock", {"count": len(names)})
        return names

    async def message(self, targets: Any, text: str) -> list[str]:
        names = self.resolve_targets(targets)
        for name in names:
            await self.send_agent(name, "ui", {"type": "message", "text": text})
        await self.event(None, "message", {"text": text[:200], "count": len(names)})
        return names

    async def alert_blocked_app(self, pc: str, app_name: str) -> None:
        key = (pc, app_name.lower())
        now = time.time()
        if now - self.app_alerts.get(key, 0) < APP_ALERT_COOLDOWN:
            return
        self.app_alerts[key] = now
        if self.telegram and self.store.get_settings()["telegram_alert_blocked_apps"]:
            user = self.pc(pc).get("user") or "-"
            await self.telegram.send(
                f"🚫 <b>{esc(pc)}</b> ({esc(user)}) cuba buka <code>{esc(app_name)}</code>. "
                f"Program telah ditutup."
            )


def _natural_key(name: str) -> list[Any]:
    import re
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name)]


# =====================================================================
def create_app(config: dict[str, Any] | None = None, enable_telegram: bool = True) -> FastAPI:
    cfg = config if config is not None else load_config()
    db_path = Path(cfg.get("db_path", "pcmm.db"))
    if str(db_path) != ":memory:" and not db_path.is_absolute():
        db_path = BASE_DIR / db_path
    store = Store(db_path)
    telegram = None
    if enable_telegram and cfg.get("telegram_bot_token"):
        telegram = TelegramBot(cfg["telegram_bot_token"], cfg.get("telegram_chat_id"))
    hub = Hub(store, telegram)
    sessions: dict[str, float] = {}
    login_failures: dict[str, list[float]] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if telegram:
            telegram.on_callback = handle_tg_callback
            telegram.on_command = handle_tg_command
            telegram.start()
            await telegram.send("✅ PC Monitor Master telah dihidupkan. Taip /help untuk arahan.")
        store.prune_events()
        yield
        if telegram:
            await telegram.stop()

    app = FastAPI(title="PC Monitor Master", lifespan=lifespan)
    app.state.hub = hub
    app.state.store = store

    # ---------- auth ----------
    def is_logged_in(token: str | None) -> bool:
        if not token:
            return False
        expiry = sessions.get(token)
        if not expiry or expiry < time.time():
            sessions.pop(token, None)
            return False
        return True

    def require_login(request: Request) -> None:
        if not is_logged_in(request.cookies.get(SESSION_COOKIE)):
            raise HTTPException(401, "Sila log masuk")

    @app.post("/api/login")
    async def login(request: Request, response: Response):
        ip = request.client.host if request.client else "?"
        now = time.time()
        recent = [t for t in login_failures.get(ip, []) if now - t < 600]
        if len(recent) >= 5:
            raise HTTPException(429, "Terlalu banyak cubaan. Cuba lagi dalam 10 minit.")
        body = await request.json()
        password = str(body.get("password", ""))
        if not hmac.compare_digest(password.encode(), str(cfg["dashboard_password"]).encode()):
            recent.append(now)
            login_failures[ip] = recent
            if telegram and len(recent) >= 3:
                await telegram.send(f"⚠️ {len(recent)} cubaan log masuk dashboard gagal (IP {esc(ip)}).")
            raise HTTPException(401, "Password salah")
        login_failures.pop(ip, None)
        token = secrets.token_urlsafe(32)
        sessions[token] = now + SESSION_TTL
        response.set_cookie(
            SESSION_COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="lax",
            secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
        )
        return {"ok": True}

    @app.post("/api/logout")
    async def logout(request: Request, response: Response):
        sessions.pop(request.cookies.get(SESSION_COOKIE, ""), None)
        response.delete_cookie(SESSION_COOKIE)
        return {"ok": True}

    # ---------- API dashboard ----------
    @app.get("/api/state")
    async def state(request: Request):
        require_login(request)
        return {
            "pcs": hub.all_pcs(),
            "settings": store.get_settings(),
            "events": store.recent_events(80),
            "install_requests": store.install_requests(30),
            "links": store.recent_links(),
            "thumbs": {k: v for k, v in hub.thumbs.items()},
            "telegram": bool(telegram and telegram.chat_id),
        }

    @app.get("/api/events")
    async def events(request: Request, pc: str | None = None, limit: int = 200):
        require_login(request)
        return store.recent_events(min(limit, 1000), pc)

    @app.post("/api/settings")
    async def update_settings(request: Request):
        require_login(request)
        body = await request.json()
        body.pop("global_full_access", None)  # guna /api/full_access
        settings = store.update_settings(body)
        await hub.push_policy()
        await hub.update_live()
        await hub.broadcast({"type": "settings", "settings": settings})
        await hub.event(None, "settings_changed", {"keys": sorted(body)})
        return settings

    @app.post("/api/full_access")
    async def full_access(request: Request):
        require_login(request)
        body = await request.json()
        names = await hub.set_full_access(body.get("targets", "*"), bool(body.get("on")))
        if telegram:
            label = "SEMUA PC" if body.get("targets", "*") in ("*", "all") else ", ".join(names)
            await telegram.send(
                f"{'🔓' if body.get('on') else '🔒'} Full Access "
                f"{'DIHIDUPKAN' if body.get('on') else 'DIMATIKAN'} untuk {esc(label)}"
            )
        return {"ok": True, "pcs": names}

    @app.post("/api/open_url")
    async def open_url(request: Request):
        require_login(request)
        body = await request.json()
        try:
            sent = await hub.open_url(body.get("targets", "*"), str(body.get("url", "")))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "sent": sent}

    @app.post("/api/lock")
    async def lock(request: Request):
        require_login(request)
        body = await request.json()
        names = await hub.lock(body.get("targets", "*"), bool(body.get("on")), str(body.get("message", "")))
        return {"ok": True, "pcs": names}

    @app.post("/api/message")
    async def message(request: Request):
        require_login(request)
        body = await request.json()
        text = str(body.get("text", "")).strip()
        if not text:
            raise HTTPException(400, "Mesej kosong")
        return {"ok": True, "pcs": await hub.message(body.get("targets", "*"), text)}

    @app.post("/api/install/{req_id}/{action}")
    async def decide(req_id: str, action: str, request: Request):
        require_login(request)
        if action not in ("approve", "deny"):
            raise HTTPException(404)
        ok, text = await hub.decide_install(req_id, action == "approve", "Dashboard")
        if not ok:
            raise HTTPException(409, text)
        return {"ok": True, "message": text}

    @app.post("/api/pc/{name}/forget")
    async def forget_pc(name: str, request: Request):
        require_login(request)
        info = hub.pcs.get(name)
        if info and (info["service_online"] or info["ui_online"]):
            raise HTTPException(409, "PC masih online")
        hub.pcs.pop(name, None)
        hub.thumbs.pop(name, None)
        await hub.broadcast({"type": "pc_removed", "name": name})
        return {"ok": True}

    # ---------- WebSocket dashboard ----------
    @app.websocket("/ws/dashboard")
    async def ws_dashboard(ws: WebSocket):
        if not is_logged_in(ws.cookies.get(SESSION_COOKIE)):
            await ws.close(code=4401)
            return
        await ws.accept()
        hub.dashboards[ws] = None
        await hub.update_live()
        try:
            while True:
                msg = await ws.receive_json()
                if msg.get("type") == "focus":
                    pc = msg.get("pc")
                    hub.dashboards[ws] = pc if pc in hub.pcs else None
                    await hub.update_live()
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001
            log.exception("Ralat WebSocket dashboard")
        finally:
            hub.dashboards.pop(ws, None)
            await hub.update_live()

    # ---------- WebSocket agent ----------
    @app.websocket("/ws/agent")
    async def ws_agent(ws: WebSocket):
        token = ws.query_params.get("token", "")
        name = (ws.query_params.get("pc") or "").strip()[:40]
        role = ws.query_params.get("role", "")
        expected = cfg["agent_token"] if role == "service" else cfg.get("ui_token") or cfg["agent_token"]
        if role not in ("service", "ui") or not name \
                or not hmac.compare_digest(token.encode(), str(expected).encode()):
            await ws.close(code=4401)
            return
        await ws.accept()
        old = hub.agents.get((name, role))
        if old:
            try:
                await old.close(code=4409)
            except Exception:  # noqa: BLE001
                pass
        hub.agents[(name, role)] = ws
        info = hub.pc(name)
        was_online = info["service_online"] or info["ui_online"]
        info[f"{role}_online"] = True
        info["ip"] = ws.client.host if ws.client else None
        info["last_seen"] = time.time()
        await ws.send_json(hub.policy_for(name))
        if role == "ui" and info["locked"]:
            await ws.send_json({"type": "lock", "on": True, "message": "Sila pandang ke hadapan 👀"})
        if not was_online:
            await hub.event(name, "online", {})
        await hub.pc_changed(name)
        await hub.update_live()
        try:
            while True:
                msg = await ws.receive_json()
                info["last_seen"] = time.time()
                await handle_agent_msg(name, role, msg)
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001
            log.exception("Ralat WebSocket agent %s/%s", name, role)
        finally:
            if hub.agents.get((name, role)) is ws:
                hub.agents.pop((name, role), None)
                info[f"{role}_online"] = False
                if role == "ui":
                    info["active_window"] = None
                    hub.live_mode.pop(name, None)
                if not (info["service_online"] or info["ui_online"]):
                    await hub.event(name, "offline", {})
                await hub.pc_changed(name)

    async def handle_agent_msg(name: str, role: str, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        info = hub.pc(name)
        if kind == "hello":
            for key in ("user", "version", "is_admin"):
                if key in msg:
                    info[key] = msg[key]
            await hub.pc_changed(name)
        elif kind == "status":
            prev_window = info.get("active_window")
            info["user"] = msg.get("user", info.get("user"))
            info["active_window"] = str(msg.get("active_window") or "")[:300]
            info["active_process"] = str(msg.get("active_process") or "")[:100]
            info["apps"] = [str(a)[:100] for a in (msg.get("apps") or [])][:40]
            if info["active_window"] and info["active_window"] != prev_window:
                store.add_event(name, "window", {
                    "title": info["active_window"], "process": info["active_process"],
                })
            await hub.pc_changed(name)
        elif kind == "screenshot":
            data = msg.get("data")
            if isinstance(data, str) and len(data) < 3_000_000:
                shot = {"pc": name, "data": data, "hi": bool(msg.get("hi")), "ts": time.time()}
                if not shot["hi"]:
                    hub.thumbs[name] = shot
                await hub.broadcast({"type": "screenshot", **shot})
        elif kind == "blocked_app":
            app_name = str(msg.get("name", "?"))[:100]
            await hub.event(name, "blocked_app", {"name": app_name})
            await hub.alert_blocked_app(name, app_name)
        elif kind == "install_request":
            await hub.new_install_request(name, msg)
        elif kind == "uac_blocked":
            await hub.event(name, "uac_blocked", {})
            await hub.send_agent(name, "ui", {"type": "pick_installer"})
        elif kind == "install_result":
            await hub.install_result(name, msg)
        elif kind == "log":
            await hub.event(name, "agent_log", {"msg": str(msg.get("msg", ""))[:500]})

    # ---------- Telegram ----------
    async def handle_tg_callback(data: str, who: str) -> str:
        action, _, req_id = data.partition(":")
        if action in ("approve", "deny"):
            _ok, text = await hub.decide_install(req_id, action == "approve", who)
            return text
        return "Arahan tidak dikenali"

    async def handle_tg_command(text: str, who: str) -> str:
        parts = text.split(maxsplit=1)
        cmd = parts[0].lower().split("@")[0]
        arg = parts[1].strip() if len(parts) > 1 else ""
        target = arg if arg else "*"
        if cmd in ("/start", "/help"):
            return (
                "<b>PC Monitor Master</b>\n"
                "/status - ringkasan makmal\n"
                "/pc - senarai PC & aktiviti\n"
                "/full_on [PC] - matikan semua sekatan\n"
                "/full_off [PC] - hidupkan semula sekatan\n"
                "/link URL - buka link di semua PC\n"
                "/lock - kunci skrin semua PC\n"
                "/unlock - buka kunci skrin\n"
                "/pending - permohonan install menunggu"
            )
        if cmd == "/status":
            pcs = hub.all_pcs()
            online = sum(1 for p in pcs if p["online"])
            settings = store.get_settings()
            pending = sum(1 for r in store.install_requests() if r["status"] == "pending")
            return (f"🖥 Online: <b>{online}/{len(pcs)}</b>\n"
                    f"Full Access global: <b>{'HIDUP' if settings['global_full_access'] else 'MATI'}</b>\n"
                    f"Permohonan install menunggu: <b>{pending}</b>")
        if cmd == "/pc":
            lines = []
            for p in hub.all_pcs():
                icon = "🟢" if p["online"] else "⚫"
                extra = " 🔓" if p["full_access"] else ""
                lines.append(f"{icon} <b>{esc(p['name'])}</b>{extra} {esc(p['active_window'] or '')[:60]}")
            return "\n".join(lines) or "Tiada PC berdaftar lagi."
        if cmd in ("/full_on", "/full_off"):
            on = cmd == "/full_on"
            names = await hub.set_full_access(target, on)
            label = "SEMUA PC" if target == "*" else (", ".join(names) or "tiada PC sepadan")
            return f"{'🔓' if on else '🔒'} Full Access {'DIHIDUPKAN' if on else 'DIMATIKAN'}: {esc(label)}"
        if cmd == "/link":
            if not arg:
                return "Contoh: /link https://forms.gle/abc"
            try:
                sent = await hub.open_url("*", arg)
            except ValueError as exc:
                return f"Link tidak sah: {esc(exc)}"
            return f"🔗 Link dibuka di {len(sent)} PC."
        if cmd in ("/lock", "/unlock"):
            names = await hub.lock("*", cmd == "/lock")
            return f"{'🔒 Dikunci' if cmd == '/lock' else '🔓 Dibuka'}: {len(names)} PC"
        if cmd == "/pending":
            pend = [r for r in store.install_requests() if r["status"] == "pending"]
            if not pend:
                return "Tiada permohonan menunggu."
            for r in pend[:10]:
                await telegram.send(  # type: ignore[union-attr]
                    f"🔐 {esc(r['pc'])}: <code>{esc(r['name'])}</code>",
                    buttons=[[("✅ Proceed", f"approve:{r['id']}"), ("❌ Tolak", f"deny:{r['id']}")]],
                )
            return ""
        return "Arahan tidak dikenali. Taip /help"

    # ---------- fail statik (dashboard) ----------
    @app.get("/")
    async def index():
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/sw.js")
    async def service_worker():
        return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript",
                            headers={"Cache-Control": "no-cache"})

    @app.get("/healthz")
    async def health():
        return JSONResponse({"ok": True})

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
