"""PC Monitor Master - server web app.

Jalankan:  python -m server   (atau PCMonitorMasterServer.exe selepas dipasang)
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
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import config as C
from .network import Tunnel, find_cloudflared, start_discovery
from .policy import build_policy, normalize_url
from .store import Store
from .telegram_bot import TelegramBot, esc
from .wol import broadcast_targets, normalize_mac, send_wake
from .updater import DEFAULT_UPDATE_URL, Updater, is_newer, read_bundle_info

try:
    from pcmm_version import VERSION
except ImportError:  # pragma: no cover
    VERSION = "dev"

log = logging.getLogger("pcmm")
SESSION_COOKIE = "pcmm_session"
SESSION_TTL = 30 * 86400
APP_ALERT_COOLDOWN = 300  # saat; elak spam alert untuk app yang sama
FRAME_ACK_TIMEOUT = 1.5  # saat; jika dashboard lambat, teruskan strim
QUALITY_RANK = {"low": 0, "med": 1, "high": 2}
POWER_ACTIONS = {"shutdown": "Tutup PC", "restart": "Restart", "logoff": "Log keluar"}
PROTECTED_PROCESSES = {
    "system", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe",
    "svchost.exe", "dwm.exe", "fontdrvhost.exe", "pcmm_agent.exe", "consent.exe", "lsaiso.exe",
}
INPUT_TYPES = {"move", "down", "up", "wheel", "key", "text", "keys"}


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
        self.remote_url: str | None = None
        self.quality: dict[WebSocket, str] = {}  # kualiti skrin live yang diminta setiap dashboard
        self.controllers: dict[str, set[WebSocket]] = {}  # dashboard yang sedang mengawal PC
        self.waiting: dict[str, set[WebSocket]] = {}  # dashboard yang belum terima bingkai terakhir
        self.frame_seq: dict[str, int] = {}

    # ---------- utiliti ----------
    def pc(self, name: str) -> dict[str, Any]:
        if name not in self.pcs:
            self.pcs[name] = {
                "name": name, "service_online": False, "ui_online": False,
                "user": None, "active_window": None, "active_process": None,
                "apps": [], "last_seen": None, "locked": False, "ip": None,
                "is_admin": False, "version": None, "macs": [],
            }
        return self.pcs[name]

    def pc_view(self, name: str) -> dict[str, Any]:
        data = dict(self.pc(name))
        pc_flags = self.store.get_pc_full_access()
        settings = self.store.get_settings()
        data["full_access"] = pc_flags.get(name, False) or settings["global_full_access"]
        data["pc_full_access"] = pc_flags.get(name, False)
        data["online"] = data["service_online"] or data["ui_online"]
        data["controlled"] = bool(self.controllers.get(name))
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
                wanted = [self.quality.get(ws, "med") for ws, pc in self.dashboards.items() if pc == name]
                mode = ("stream", max(wanted, key=QUALITY_RANK.get))
            elif self.dashboards:
                mode = ("thumb", settings["screenshot_interval"])
            else:
                mode = ("off", 0)
            if self.live_mode.get(name) != mode:
                self.live_mode[name] = mode
                msg: dict[str, Any] = {"type": "live", "mode": mode[0]}
                if mode[0] == "stream":
                    msg["quality"] = mode[1]
                else:
                    msg["interval"] = mode[1]
                await self.send_agent(name, "ui", msg)

    # ---------- strim skrin (bingkai binari) ----------
    async def relay_frame(self, name: str, jpeg: bytes) -> None:
        """Hantar bingkai ke dashboard yang sedang melihat PC ini; minta bingkai seterusnya bila sedia."""
        viewers = [ws for ws, pc in self.dashboards.items() if pc == name]
        if not viewers:
            return
        raw = name.encode()[:255]
        packet = bytes([1, len(raw)]) + raw + jpeg
        self.waiting[name] = set(viewers)
        seq = self.frame_seq[name] = self.frame_seq.get(name, 0) + 1
        for ws in viewers:
            try:
                await ws.send_bytes(packet)
            except Exception:  # noqa: BLE001
                self.waiting[name].discard(ws)
        if not self.waiting[name]:
            await self.next_frame(name)
        else:
            asyncio.get_running_loop().call_later(
                FRAME_ACK_TIMEOUT, lambda: asyncio.ensure_future(self._ack_timeout(name, seq)))

    async def _ack_timeout(self, name: str, seq: int) -> None:
        if self.frame_seq.get(name) == seq and self.waiting.get(name):
            self.waiting[name].clear()
            await self.next_frame(name)

    async def frame_ack(self, ws: WebSocket, name: str) -> None:
        pending = self.waiting.get(name)
        if pending and ws in pending:
            pending.discard(ws)
            if not pending:
                await self.next_frame(name)

    async def next_frame(self, name: str) -> None:
        await self.send_agent(name, "ui", {"type": "next"})

    # ---------- kawalan jauh ----------
    async def set_control(self, ws: WebSocket, name: str | None, on: bool) -> None:
        changed = []
        for pc, ctrls in list(self.controllers.items()):
            if ws in ctrls and (not on or pc != name):
                ctrls.discard(ws)
                changed.append(pc)
        if on and name in self.pcs:
            self.controllers.setdefault(name, set()).add(ws)
            changed.append(name)
        for pc in set(changed):
            active = bool(self.controllers.get(pc))
            if self.pc(pc).get("controlled") != active:
                self.pc(pc)["controlled"] = active
                await self.send_agent(pc, "ui", {"type": "control", "on": active})
                await self.event(pc, "control_on" if active else "control_off", {})
                await self.pc_changed(pc)

    def is_controller(self, ws: WebSocket, name: str) -> bool:
        return ws in self.controllers.get(name, set()) and self.dashboards.get(ws) == name

    async def forget_dashboard(self, ws: WebSocket) -> None:
        self.dashboards.pop(ws, None)
        self.quality.pop(ws, None)
        await self.set_control(ws, None, False)
        for name, pending in list(self.waiting.items()):
            if ws in pending:
                pending.discard(ws)
                if not pending:
                    await self.next_frame(name)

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


def sanitize_input(ev: Any) -> dict[str, Any] | None:
    """Benarkan hanya peristiwa tetikus/papan kekunci yang sah daripada dashboard."""
    if not isinstance(ev, dict) or ev.get("t") not in INPUT_TYPES:
        return None
    t = ev["t"]
    out: dict[str, Any] = {"t": t}

    def unit(v: Any) -> float:
        try:
            return min(1.0, max(0.0, float(v)))
        except (TypeError, ValueError):
            return 0.0

    if t in ("move", "down", "up", "wheel"):
        out["x"], out["y"] = unit(ev.get("x")), unit(ev.get("y"))
    if t in ("down", "up"):
        out["b"] = ev.get("b") if ev.get("b") in (0, 1, 2) else 0
    if t == "wheel":
        try:
            out["dy"] = max(-2400, min(2400, int(ev.get("dy", 0))))
        except (TypeError, ValueError):
            return None
    if t == "key":
        code = str(ev.get("code", ""))[:24]
        if not code:
            return None
        out["code"], out["down"] = code, bool(ev.get("down"))
    if t == "text":
        text = str(ev.get("s", ""))[:500]
        if not text:
            return None
        out["s"] = text
    if t == "keys":
        seq = [str(k)[:24] for k in (ev.get("seq") or [])][:4]
        if not seq:
            return None
        out["seq"] = seq
    return out


def _natural_key(name: str) -> list[Any]:
    import re
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name)]




# =====================================================================
DOWNLOAD_FILES = {
    "pelajar": "PCMM-Pelajar-Setup.exe",
    "android": "PCMonitorMaster.apk",
}
MIN_PASSWORD = 6
UPDATE_CHECK_INTERVAL = 3 * 3600  # saat


def create_app(
    config: dict[str, Any] | None = None,
    enable_telegram: bool = True,
    enable_network: bool = True,
    downloads_dir: Path | None = None,
    app_dir: Path | None = None,
) -> FastAPI:
    if isinstance(config, C.Config):
        cfg = config
    elif config is not None:
        cfg = C.Config(config)
    else:
        cfg = C.load_config()
    cfg.setdefault("install_code", C.new_install_code())
    data_dir = cfg.path.parent if cfg.path else C.default_data_dir()
    downloads = Path(downloads_dir) if downloads_dir else C.DOWNLOADS_DIR
    app_dir = Path(app_dir) if app_dir else C.APP_DIR
    port = int(cfg.get("port", 8000))
    db_path = str(cfg.get("db_path", "pcmm.db"))
    if db_path != ":memory:" and not Path(db_path).is_absolute():
        db_path = str(data_dir / db_path)
    store = Store(db_path)
    hub = Hub(store, None)
    updater = Updater(VERSION, cfg.get("update_url") or DEFAULT_UPDATE_URL, data_dir / "updates")
    for _name, _data in store.known_pcs().items():  # PC offline tetap dipaparkan (dan boleh dihidupkan)
        hub.pc(_name).update({k: _data[k] for k in ("macs", "ip", "version", "user", "last_seen") if k in _data})

    def persist_pc(name: str) -> None:
        info = hub.pc(name)
        store.save_pc(name, {k: info.get(k) for k in ("macs", "ip", "version", "user", "last_seen")})

    def groups_view() -> list[dict[str, Any]]:
        return store.get_groups()

    async def broadcast_groups() -> None:
        await hub.broadcast({"type": "groups", "groups": groups_view()})

    async def wake(names: list[str]) -> dict[str, Any]:
        """Hantar Wake-on-LAN dari PC guru, dan minta PC pelajar yang online ulang siaran (rangkaian lain)."""
        macs: list[str] = []
        ips: list[str | None] = []
        woken, no_mac = [], []
        for n in names:
            info = hub.pc(n)
            pc_macs = [m for m in (normalize_mac(x) for x in info.get("macs") or []) if m]
            if not pc_macs:
                no_mac.append(n)
                continue
            woken.append(n)
            macs += pc_macs
            ips.append(info.get("ip"))
        if macs:
            await asyncio.to_thread(send_wake, macs, broadcast_targets(ips))
            relays = [n for n, p in hub.pcs.items() if p.get("service_online")][:5]
            for r in relays:
                await hub.send_agent(r, "service", {"type": "wake", "macs": macs})
        await hub.event(None, "wake", {"count": len(woken), "no_mac": len(no_mac)})
        return {"ok": True, "pcs": woken, "no_mac": no_mac}
    sessions: dict[str, float] = {}
    failures: dict[str, list[float]] = {}
    net: dict[str, Any] = {"tunnel": None, "discovery": None}

    # ---------- Telegram ----------
    def make_bot() -> TelegramBot | None:
        token = cfg.get("telegram_bot_token")
        if not (enable_telegram and token):
            return None
        bot = TelegramBot(token, cfg.get("telegram_chat_id"))
        bot.on_callback = handle_tg_callback
        bot.on_command = handle_tg_command
        bot.on_link = on_tg_link
        return bot

    async def start_bot(announce: bool = True) -> None:
        if hub.telegram:
            await hub.telegram.stop()
        hub.telegram = make_bot()
        if not hub.telegram:
            return
        hub.telegram.start()
        try:
            await hub.telegram.get_me()
        except Exception as exc:  # noqa: BLE001
            log.warning("Token Telegram bermasalah: %s", exc)
        if announce:
            await hub.telegram.send("✅ PC Monitor Master telah dihidupkan. Taip /help untuk arahan.")
        if hub.remote_url:
            await publish_remote()

    async def on_tg_link(chat_id: str) -> None:
        cfg.update_and_save(telegram_chat_id=chat_id, telegram_pinned_id=None)
        await broadcast_system()
        await publish_remote()

    async def publish_remote() -> None:
        if not (hub.telegram and hub.telegram.chat_id):
            return
        url = hub.remote_url
        text = (f"🌐 <b>Link dashboard (luar sekolah)</b>\n{esc(url)}\n\n"
                f"<i>Mesej ini dikemas kini automatik bila link bertukar.</i>"
                if url else "🌐 Akses luar sekolah: <b>tidak aktif</b>")
        msg_id = await hub.telegram.set_pinned(text, cfg.get("telegram_pinned_id"))
        if msg_id and msg_id != cfg.get("telegram_pinned_id"):
            cfg.update_and_save(telegram_pinned_id=msg_id)

    # ---------- akses luar sekolah ----------
    async def on_remote_url(url: str | None) -> None:
        hub.remote_url = url
        await broadcast_system()
        await publish_remote()

    def set_remote(on: bool, restart: bool = False) -> None:
        tunnel: Tunnel | None = net["tunnel"]
        if tunnel and (restart or not on):
            tunnel.stop()
            if restart:
                tunnel = net["tunnel"] = None
        if on:
            exe = find_cloudflared(app_dir)
            if not exe:
                raise HTTPException(400, "Komponen akses luar (cloudflared) tidak dijumpai")
            if tunnel is None:
                tunnel = net["tunnel"] = Tunnel(exe, port, on_remote_url,
                                                token=cfg.get("tunnel_token"), fixed_url=cfg.get("custom_url"))
            tunnel.start()

    def update_info() -> dict[str, Any]:
        bundle = read_bundle_info(downloads)
        agents = [p for p in hub.pcs.values() if p.get("service_online")]
        outdated = [p["name"] for p in agents if is_newer(bundle.get("version"), p.get("version"))]
        return {**updater.info(), "auto": store.get_settings()["auto_update"],
                "agent_bundle": bundle.get("version"), "agents_outdated": outdated}

    async def offer_agent_update(name: str) -> bool:
        bundle = read_bundle_info(downloads)
        version = hub.pc(name).get("version")
        if not (bundle.get("pelajar_sha256") and is_newer(bundle.get("version"), version)):
            return False
        return await hub.send_agent(name, "service", {
            "type": "update", "path": "/download/pelajar", "version": bundle["version"],
            "sha256": bundle["pelajar_sha256"]})

    async def update_loop() -> None:
        await asyncio.sleep(90)
        while True:
            await updater.check()
            await broadcast_system()
            if updater.available and store.get_settings()["auto_update"] and not hub.dashboards:
                if hub.telegram:
                    await hub.telegram.send(f"🔄 Mengemas kini PC Monitor Master ke versi "
                                            f"<b>{esc(updater.latest.get('version'))}</b>…")
                await updater.install()
            await asyncio.sleep(UPDATE_CHECK_INTERVAL)

    def system_info() -> dict[str, Any]:
        bot = hub.telegram
        return {
            "ts": time.monotonic(),  # dashboard abaikan maklumat yang lebih lama
            "lan_url": f"http://{C.lan_ip()}:{port}",
            "remote_url": hub.remote_url,
            "remote_access": store.get_settings()["remote_access"],
            "remote_available": find_cloudflared(app_dir) is not None,
            "custom_url": cfg.get("custom_url") if cfg.get("tunnel_token") else None,
            "version": VERSION,
            "update": update_info(),
            "install_code": cfg["install_code"],
            "telegram": {
                "configured": bool(bot),
                "username": bot.username if bot else None,
                "linked": bool(bot and bot.chat_id),
                "linking": bool(bot and not bot.chat_id and bot.link_until > time.time()),
            },
            "downloads": {k: (downloads / v).is_file() for k, v in DOWNLOAD_FILES.items()},
        }

    async def broadcast_system() -> None:
        await hub.broadcast({"type": "system", "system": system_info()})

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await start_bot()
        if enable_network:
            net["discovery"] = await start_discovery(port)
            if store.get_settings()["remote_access"]:
                try:
                    set_remote(True)
                except HTTPException as exc:
                    log.warning(exc.detail)
        store.prune_events()
        if cfg.get("last_version") != VERSION:
            if cfg.get("last_version") and hub.telegram:
                await hub.telegram.send(f"✅ PC Monitor Master dikemas kini ke versi <b>{esc(VERSION)}</b>.")
            cfg.update_and_save(last_version=VERSION)
        if enable_network:
            net["updates"] = asyncio.create_task(update_loop())
        yield
        if net.get("updates"):
            net["updates"].cancel()
        if net["discovery"]:
            net["discovery"].close()
        if net["tunnel"]:
            net["tunnel"].stop()
        if hub.telegram:
            await hub.telegram.stop()

    app = FastAPI(title="PC Monitor Master", lifespan=lifespan)
    app.state.hub = hub
    app.state.store = store
    app.state.config = cfg
    app.state.updater = updater

    # ---------- auth ----------
    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "?"

    def is_local(request: Request) -> bool:
        """Benar hanya jika dibuka terus di PC guru (bukan melalui terowong internet)."""
        if request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for"):
            return False
        return client_ip(request) in ("127.0.0.1", "::1", "localhost", "testclient")

    def rate_limited(key: str, limit: int, window: int = 600) -> bool:
        now = time.time()
        recent = [t for t in failures.get(key, []) if now - t < window]
        failures[key] = recent
        return len(recent) >= limit

    def record_failure(key: str) -> int:
        failures.setdefault(key, []).append(time.time())
        return len(failures[key])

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

    def new_session(request: Request, response: Response) -> None:
        token = secrets.token_urlsafe(32)
        sessions[token] = time.time() + SESSION_TTL
        response.set_cookie(
            SESSION_COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="lax",
            secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
        )

    @app.get("/api/setup_status")
    async def setup_status(request: Request):
        return {"needs_setup": C.needs_setup(cfg), "local": is_local(request)}

    @app.post("/api/setup")
    async def setup(request: Request, response: Response):
        if not C.needs_setup(cfg):
            raise HTTPException(409, "Password sudah dicipta")
        if not is_local(request):
            raise HTTPException(403, "Setup pertama mesti dibuat di PC guru")
        body = await request.json()
        password = str(body.get("password", ""))
        if len(password) < MIN_PASSWORD:
            raise HTTPException(400, f"Password mesti sekurang-kurangnya {MIN_PASSWORD} aksara")
        cfg.pop("dashboard_password", None)
        cfg.update_and_save(dashboard_password_hash=C.hash_password(password))
        new_session(request, response)
        return {"ok": True}

    @app.post("/api/login")
    async def login(request: Request, response: Response):
        if C.needs_setup(cfg):
            raise HTTPException(409, "Setup belum dibuat. Buka dashboard di PC guru.")
        key = "login:" + client_ip(request)
        if rate_limited(key, 5):
            raise HTTPException(429, "Terlalu banyak cubaan. Cuba lagi dalam 10 minit.")
        body = await request.json()
        if not C.check_password(cfg, str(body.get("password", ""))):
            count = record_failure(key)
            if hub.telegram and count >= 3:
                await hub.telegram.send(
                    f"⚠️ {count} cubaan log masuk dashboard gagal (IP {esc(client_ip(request))}).")
            raise HTTPException(401, "Password salah")
        failures.pop(key, None)
        new_session(request, response)
        return {"ok": True}

    @app.post("/api/logout")
    async def logout(request: Request, response: Response):
        sessions.pop(request.cookies.get(SESSION_COOKIE, ""), None)
        response.delete_cookie(SESSION_COOKIE)
        return {"ok": True}

    @app.post("/api/password")
    async def change_password(request: Request):
        require_login(request)
        body = await request.json()
        if not C.check_password(cfg, str(body.get("old", ""))):
            raise HTTPException(400, "Password lama salah")
        new = str(body.get("new", ""))
        if len(new) < MIN_PASSWORD:
            raise HTTPException(400, f"Password mesti sekurang-kurangnya {MIN_PASSWORD} aksara")
        cfg.pop("dashboard_password", None)
        cfg.update_and_save(dashboard_password_hash=C.hash_password(new))
        current = request.cookies.get(SESSION_COOKIE)
        for tok in list(sessions):  # log keluar semua peranti lain
            if tok != current:
                sessions.pop(tok, None)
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
            "thumbs": dict(hub.thumbs),
            "system": system_info(),
            "groups": groups_view(),
        }

    @app.get("/api/events")
    async def events(request: Request, pc: str | None = None, limit: int = 200):
        require_login(request)
        return store.recent_events(min(limit, 1000), pc)

    @app.post("/api/settings")
    async def update_settings(request: Request):
        require_login(request)
        body = await request.json()
        for key in ("global_full_access", "remote_access", "auto_update"):  # ada endpoint khas
            body.pop(key, None)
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
        on = bool(body.get("on"))
        targets = body.get("targets", "*")
        names = await hub.set_full_access(targets, on)
        if hub.telegram:
            label = "SEMUA PC" if targets in ("*", "all") else ", ".join(names)
            await hub.telegram.send(
                f"{'🔓' if on else '🔒'} Full Access {'DIHIDUPKAN' if on else 'DIMATIKAN'} untuk {esc(label)}")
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

    @app.post("/api/wake")
    async def wake_api(request: Request):
        require_login(request)
        body = await request.json()
        return await wake(hub.resolve_targets(body.get("targets", "*")))

    @app.post("/api/groups")
    async def group_create(request: Request):
        require_login(request)
        name = str((await request.json()).get("name", "")).strip()[:60]
        if not name:
            raise HTTPException(400, "Nama folder kosong")
        groups = groups_view()
        group = {"id": uuid.uuid4().hex[:8], "name": name, "pcs": []}
        groups.append(group)
        store.save_groups(groups)
        await broadcast_groups()
        return group

    @app.post("/api/groups/move")
    async def group_move(request: Request):
        require_login(request)
        body = await request.json()
        pcs = [str(x) for x in (body.get("pcs") or [])][:500]
        target = body.get("group")
        groups = groups_view()
        if target is not None and not any(g["id"] == target for g in groups):
            raise HTTPException(404, "Folder tidak dijumpai")
        for g in groups:  # satu PC hanya dalam satu folder
            g["pcs"] = [x for x in g["pcs"] if x not in pcs]
            if g["id"] == target:
                g["pcs"] += [x for x in pcs if x in hub.pcs]
        store.save_groups(groups)
        await broadcast_groups()
        return {"ok": True, "groups": groups}

    @app.post("/api/groups/{gid}")
    async def group_rename(gid: str, request: Request):
        require_login(request)
        name = str((await request.json()).get("name", "")).strip()[:60]
        groups = groups_view()
        for g in groups:
            if g["id"] == gid:
                if name:
                    g["name"] = name
                store.save_groups(groups)
                await broadcast_groups()
                return g
        raise HTTPException(404, "Folder tidak dijumpai")

    @app.post("/api/groups/{gid}/delete")
    async def group_delete(gid: str, request: Request):
        require_login(request)
        groups = [g for g in groups_view() if g["id"] != gid]
        store.save_groups(groups)
        await broadcast_groups()
        return {"ok": True}

    @app.post("/api/power")
    async def power(request: Request):
        require_login(request)
        body = await request.json()
        action = body.get("action")
        if action not in POWER_ACTIONS:
            raise HTTPException(400, "Tindakan tidak sah")
        names = hub.resolve_targets(body.get("targets", "*"))
        sent = [n for n in names if await hub.send_agent(n, "service", {"type": "power", "action": action})]
        label = "SEMUA PC" if body.get("targets", "*") in ("*", "all") else ", ".join(sent)
        await hub.event(None, "power", {"action": POWER_ACTIONS[action], "targets": label, "count": len(sent)})
        return {"ok": True, "pcs": sent}

    @app.post("/api/pc/{name}/kill")
    async def kill_app(name: str, request: Request):
        require_login(request)
        proc = str((await request.json()).get("process", "")).strip()[:100]
        if not proc or proc.lower() in PROTECTED_PROCESSES:
            raise HTTPException(400, "Program ini tidak boleh ditutup")
        if not await hub.send_agent(name, "service", {"type": "kill", "name": proc}):
            raise HTTPException(409, f"{name} tidak online")
        await hub.event(name, "app_killed", {"name": proc})
        return {"ok": True}

    @app.post("/api/pc/{name}/forget")
    async def forget_pc(name: str, request: Request):
        require_login(request)
        info = hub.pcs.get(name)
        if info and (info["service_online"] or info["ui_online"]):
            raise HTTPException(409, "PC masih online")
        hub.pcs.pop(name, None)
        hub.thumbs.pop(name, None)
        store.forget_pc(name)
        await broadcast_groups()
        await hub.broadcast({"type": "pc_removed", "name": name})
        return {"ok": True}

    # ---------- tetapan sistem ----------
    @app.post("/api/telegram")
    async def telegram_connect(request: Request):
        require_login(request)
        body = await request.json()
        token = str(body.get("token", "")).strip()
        if token:
            probe = TelegramBot(token, None)
            try:
                await probe.get_me()
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(400, "Token bot tidak sah. Semak semula token dari @BotFather.") from exc
            finally:
                await probe.stop()
            cfg.update_and_save(telegram_bot_token=token, telegram_chat_id="", telegram_pinned_id=None)
        elif not cfg.get("telegram_bot_token"):
            raise HTTPException(400, "Masukkan token bot")
        else:  # sambung semula dengan bot sedia ada
            cfg.update_and_save(telegram_chat_id="", telegram_pinned_id=None)
        await start_bot(announce=False)
        if hub.telegram:
            hub.telegram.link_until = time.time() + 900
        await broadcast_system()
        return system_info()

    @app.post("/api/telegram/test")
    async def telegram_test(request: Request):
        require_login(request)
        if not (hub.telegram and hub.telegram.chat_id):
            raise HTTPException(400, "Telegram belum disambung")
        await hub.telegram.send("🔔 Ujian dari PC Monitor Master. Telegram berfungsi!")
        return {"ok": True}

    @app.post("/api/telegram/remove")
    async def telegram_remove(request: Request):
        require_login(request)
        cfg.update_and_save(telegram_bot_token="", telegram_chat_id="", telegram_pinned_id=None)
        await start_bot(announce=False)
        await broadcast_system()
        return system_info()

    @app.post("/api/remote")
    async def remote(request: Request):
        require_login(request)
        on = bool((await request.json()).get("on"))
        set_remote(on)
        store.update_settings({"remote_access": on})
        await broadcast_system()
        return system_info()

    @app.get("/api/update")
    async def update_status(request: Request):
        require_login(request)
        return update_info()

    @app.post("/api/update/check")
    async def update_check(request: Request):
        require_login(request)
        await updater.check()
        await broadcast_system()
        return update_info()

    @app.post("/api/update/install")
    async def update_install(request: Request):
        require_login(request)
        if not updater.available:
            raise HTTPException(400, "Tiada versi baharu")
        await hub.event(None, "server_update", {"version": updater.latest.get("version")})
        await updater.install()
        await broadcast_system()
        return update_info()

    @app.post("/api/update/agents")
    async def update_agents(request: Request):
        require_login(request)
        sent = [n for n in list(hub.pcs) if await offer_agent_update(n)]
        await hub.event(None, "agent_update", {"count": len(sent)})
        return {"ok": True, "pcs": sent}

    @app.post("/api/update/auto")
    async def update_auto(request: Request):
        require_login(request)
        store.update_settings({"auto_update": bool((await request.json()).get("on"))})
        await broadcast_system()
        return update_info()

    @app.post("/api/domain")
    async def domain_set(request: Request):
        require_login(request)
        body = await request.json()
        token = str(body.get("token", "")).strip()
        url = str(body.get("url", "")).strip().rstrip("/")
        if token.lower().startswith("cloudflared"):  # cikgu paste seluruh arahan pemasangan
            token = token.split()[-1]
        if len(token) < 40 or " " in token:
            raise HTTPException(400, "Token tidak sah. Salin token tunnel dari Cloudflare.")
        if "://" not in url:
            url = "https://" + url
        try:
            normalize_url(url)
        except ValueError as exc:
            raise HTTPException(400, "Alamat domain tidak sah") from exc
        if not url.startswith("https://") or url.count("/") > 2:
            raise HTTPException(400, "Masukkan alamat seperti https://pcmonitor.domaincikgu.com")
        cfg.update_and_save(tunnel_token=token, custom_url=url)
        store.update_settings({"remote_access": True})
        if enable_network:
            set_remote(True, restart=True)
        await hub.event(None, "domain_set", {"url": url})
        await broadcast_system()
        return system_info()

    @app.post("/api/domain/remove")
    async def domain_remove(request: Request):
        require_login(request)
        cfg.pop("tunnel_token", None)
        cfg.pop("custom_url", None)
        cfg.save()
        if enable_network and store.get_settings()["remote_access"]:
            set_remote(True, restart=True)
        await broadcast_system()
        return system_info()

    @app.post("/api/install_code/new")
    async def install_code_new(request: Request):
        require_login(request)
        cfg.update_and_save(install_code=C.new_install_code())
        await broadcast_system()
        return system_info()

    def qr_svg(text: str) -> Response:
        import io

        import qrcode
        import qrcode.image.svg
        img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=2)
        buf = io.BytesIO()
        img.save(buf)
        return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    @app.get("/api/phone_qr.svg")
    async def phone_qr(request: Request):
        require_login(request)
        payload: dict[str, Any] = {"v": 1, "lan": f"http://{C.lan_ip()}:{port}", "remote": hub.remote_url}
        if hub.telegram and hub.telegram.chat_id:
            # Membolehkan app phone cari link luar sekolah terkini (mesej dipin di Telegram)
            payload["tg"] = [cfg["telegram_bot_token"], hub.telegram.chat_id]
        return qr_svg("PCMM:" + json.dumps(payload, separators=(",", ":")))

    @app.get("/api/qr.svg")
    async def any_qr(request: Request, text: str):
        require_login(request)
        if len(text) > 300:
            raise HTTPException(400, "Teks terlalu panjang")
        return qr_svg(text)

    # ---------- pendaftaran PC pelajar ----------
    @app.post("/api/agent/register")
    async def agent_register(request: Request):
        key = "register:" + client_ip(request)
        if rate_limited(key, 10):
            raise HTTPException(429, "Terlalu banyak cubaan. Tunggu 10 minit.")
        body = await request.json()
        code = str(body.get("code", "")).strip()
        pc_name = str(body.get("pc_name", "")).strip()[:40]
        if not hmac.compare_digest(code.encode(), str(cfg["install_code"]).encode()):
            record_failure(key)
            raise HTTPException(403, "Kod pemasangan salah")
        if not pc_name:
            raise HTTPException(400, "Nama PC kosong")
        await hub.event(pc_name, "registered", {})
        return {"agent_token": cfg["agent_token"], "ui_token": cfg.get("ui_token") or cfg["agent_token"],
                "pc_name": pc_name}

    # ---------- muat turun ----------
    @app.get("/api/downloads")
    async def downloads_list():
        return {k: (downloads / v).is_file() for k, v in DOWNLOAD_FILES.items()}

    @app.get("/download/{key}")
    async def download(key: str):
        name = DOWNLOAD_FILES.get(key)
        if not name or not (downloads / name).is_file():
            raise HTTPException(404, "Fail tidak tersedia")
        media = "application/vnd.android.package-archive" if name.endswith(".apk") else "application/octet-stream"
        return FileResponse(downloads / name, filename=name, media_type=media)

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
                kind = msg.get("type")
                if kind == "focus":
                    pc = msg.get("pc")
                    hub.dashboards[ws] = pc if pc in hub.pcs else None
                    if msg.get("quality") in QUALITY_RANK:
                        hub.quality[ws] = msg["quality"]
                    if hub.dashboards[ws] is None:
                        await hub.set_control(ws, None, False)
                    await hub.update_live()
                elif kind == "ack":
                    await hub.frame_ack(ws, str(msg.get("pc")))
                elif kind == "control":
                    pc = str(msg.get("pc"))
                    on = bool(msg.get("on")) and hub.dashboards.get(ws) == pc
                    await hub.set_control(ws, pc, on)
                    await ws.send_json({"type": "control_state", "pc": pc, "on": on})
                elif kind == "input":
                    pc = str(msg.get("pc"))
                    ev = sanitize_input(msg.get("ev"))
                    if ev and hub.is_controller(ws, pc):
                        await hub.send_agent(pc, "ui", {"type": "input", **ev})
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001
            log.exception("Ralat WebSocket dashboard")
        finally:
            await hub.forget_dashboard(ws)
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
                raw = await ws.receive()
                if raw["type"] == "websocket.disconnect":
                    raise WebSocketDisconnect(raw.get("code", 1000))
                info["last_seen"] = time.time()
                if raw.get("bytes") is not None:
                    data = raw["bytes"]
                    if role == "ui" and data[:1] == b"\x01" and len(data) < 4_000_000:
                        await hub.relay_frame(name, data[1:])
                    continue
                try:
                    msg = json.loads(raw.get("text") or "")
                except ValueError:
                    continue
                if isinstance(msg, dict):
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
                    hub.waiting.pop(name, None)
                if not (info["service_online"] or info["ui_online"]):
                    await hub.event(name, "offline", {})
                    persist_pc(name)
                await hub.pc_changed(name)

    async def handle_agent_msg(name: str, role: str, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        info = hub.pc(name)
        if kind == "hello":
            for key in ("user", "version", "is_admin"):
                if key in msg:
                    info[key] = msg[key]
            await hub.pc_changed(name)
            if role == "service":
                macs = [m for m in (normalize_mac(x) for x in (msg.get("macs") or [])[:8]) if m]
                if macs:
                    info["macs"] = macs
                persist_pc(name)
            if role == "service" and store.get_settings()["auto_update"]:
                if await offer_agent_update(name):
                    await hub.event(name, "agent_update", {"version": read_bundle_info(downloads).get("version")})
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
        elif kind == "policy_status":
            info["policy_status"] = {k: msg.get(k) for k in ("full_access", "expected", "browsers", "error",
                                                              "admin_user", "accounts")}
            await hub.pc_changed(name)
        elif kind == "blocked_site":
            site = str(msg.get("name", "?"))[:60]
            await hub.event(name, "blocked_site", {"name": site, "title": str(msg.get("title", ""))[:200]})
            await hub.alert_blocked_app(name, site)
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
        elif kind == "action_result":
            await hub.event(name, "action_result", {
                "action": str(msg.get("action", ""))[:30], "ok": bool(msg.get("ok")),
                "msg": str(msg.get("msg", ""))[:200]})
        elif kind == "log":
            await hub.event(name, "agent_log", {"msg": str(msg.get("msg", ""))[:500]})

    # ---------- arahan Telegram ----------
    async def handle_tg_callback(data: str, who: str) -> str:
        action, _, req_id = data.partition(":")
        if action in ("approve", "deny"):
            _ok, text = await hub.decide_install(req_id, action == "approve", who)
            return text
        if action == "power" and req_id in POWER_ACTIONS:
            sent = [n for n in hub.resolve_targets("*")
                    if await hub.send_agent(n, "service", {"type": "power", "action": req_id})]
            await hub.event(None, "power", {"action": POWER_ACTIONS[req_id], "targets": "SEMUA PC",
                                            "count": len(sent), "by": who})
            return f"{POWER_ACTIONS[req_id]}: {len(sent)} PC"
        if action == "cancel":
            return "Dibatalkan"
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
                "/pending - permohonan install menunggu\n"
                "/hidup - hidupkan semua PC (Wake-on-LAN)\n"
                "/restart - restart semua PC\n"
                "/tutup - tutup semua PC\n"
                "/web - link dashboard"
            )
        if cmd == "/status":
            pcs = hub.all_pcs()
            online = sum(1 for p in pcs if p["online"])
            settings = store.get_settings()
            pending = sum(1 for r in store.install_requests() if r["status"] == "pending")
            return (f"🖥 Online: <b>{online}/{len(pcs)}</b>\n"
                    f"Full Access global: <b>{'HIDUP' if settings['global_full_access'] else 'MATI'}</b>\n"
                    f"Permohonan install menunggu: <b>{pending}</b>")
        if cmd == "/web":
            lines = [f"🏫 Dalam WiFi sekolah: {esc(system_info()['lan_url'])}"]
            lines.append(f"🌐 Luar sekolah: {esc(hub.remote_url)}" if hub.remote_url
                         else "🌐 Luar sekolah: tidak aktif (hidupkan di Tetapan)")
            return "\n".join(lines)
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
        if cmd in ("/hidup", "/wake"):
            r = await wake(hub.resolve_targets("*"))
            extra = f" ({len(r['no_mac'])} PC belum pernah bersambung)" if r["no_mac"] else ""
            return f"⚡ Isyarat hidupkan dihantar ke {len(r['pcs'])} PC{extra}."
        if cmd in ("/restart", "/tutup", "/shutdown"):
            action = "restart" if cmd == "/restart" else "shutdown"
            if hub.telegram:
                await hub.telegram.send(
                    f"⚠️ {POWER_ACTIONS[action]} <b>SEMUA PC</b> pelajar? Kerja yang belum disimpan akan hilang.",
                    buttons=[[(f"✅ Ya, {POWER_ACTIONS[action].lower()}", f"power:{action}"),
                              ("❌ Batal", "cancel:x")]],
                )
            return ""
        if cmd == "/pending":
            pend = [r for r in store.install_requests() if r["status"] == "pending"]
            if not pend:
                return "Tiada permohonan menunggu."
            for r in pend[:10]:
                if hub.telegram:
                    await hub.telegram.send(
                        f"🔐 {esc(r['pc'])}: <code>{esc(r['name'])}</code>",
                        buttons=[[("✅ Proceed", f"approve:{r['id']}"), ("❌ Tolak", f"deny:{r['id']}")]],
                    )
            return ""
        return "Arahan tidak dikenali. Taip /help"

    app.state.tg_handlers = {"command": handle_tg_command, "callback": handle_tg_callback}

    # ---------- fail statik ----------
    nocache = {"Cache-Control": "no-cache"}

    def asset_tag() -> str:
        """Tanda versi untuk fail statik supaya browser tidak guna salinan lama selepas kemas kini."""
        if VERSION != "dev":
            return VERSION
        newest = max((f.stat().st_mtime for f in C.STATIC_DIR.glob("*.*")), default=0)
        return f"dev{int(newest)}"

    def page(name: str) -> HTMLResponse:
        tag = asset_tag()
        html = (C.STATIC_DIR / name).read_text(encoding="utf-8")
        for asset in ("/static/app.js", "/static/style.css"):
            html = html.replace(f'"{asset}"', f'"{asset}?v={tag}"')
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    @app.get("/")
    async def index():
        return page("index.html")

    @app.get("/pasang")
    async def pasang():
        return page("pasang.html")

    @app.get("/p")
    async def pasang_short():
        return RedirectResponse("/pasang")

    @app.get("/sw.js")
    async def service_worker():
        return FileResponse(C.STATIC_DIR / "sw.js", media_type="application/javascript", headers=nocache)

    @app.get("/healthz")
    async def health():
        return JSONResponse({"ok": True, "app": "pcmm", "version": VERSION})

    @app.middleware("http")
    async def revalidate_static(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            # sentiasa semak dengan server (ETag) supaya kemas kini terus kelihatan
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/static", StaticFiles(directory=C.STATIC_DIR), name="static")
    return app
