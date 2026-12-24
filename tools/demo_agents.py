"""Simulasi PC pelajar untuk mencuba dashboard tanpa makmal sebenar.

  python tools/demo_agents.py --server ws://localhost:8000 --count 25
(token dibaca dari server/config.json)
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import random
import sys
import time
import uuid
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.link import Link  # noqa: E402

WINDOWS = [
    ("Google Docs - Karangan Bahasa Melayu - Google Chrome", "chrome.exe", "#4285f4"),
    ("Canva - Poster Sains - Google Chrome", "chrome.exe", "#7d2ae8"),
    ("Scratch 3.0 - Projek Permainan", "scratch.exe", "#ff8c1a"),
    ("Microsoft Word - Tugasan Sejarah.docx", "winword.exe", "#2b579a"),
    ("Google Classroom - Google Chrome", "chrome.exe", "#1e8e3e"),
    ("Microsoft Excel - Markah.xlsx", "excel.exe", "#217346"),
    ("Tinkercad - Google Chrome", "chrome.exe", "#1477d1"),
]
QUIET = False
STUDENTS = ["Aiman", "Nurul", "Haziq", "Siti", "Danish", "Aisyah", "Irfan", "Balqis", "Hakim",
            "Sofea", "Adam", "Iman", "Rayyan", "Alya", "Harith", "Qistina", "Zarif", "Hana",
            "Luqman", "Damia", "Fahmi", "Wani", "Syafiq", "Puteri", "Amir"]


def fake_screen(title: str, color: str, width: int) -> str:
    h = width * 9 // 16
    img = Image.new("RGB", (width, h), "#f1f3f4")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, width, h // 9], fill=color)
    d.text((10, h // 30), title[:60], fill="white")
    for i in range(6):
        y = h // 5 + i * h // 10
        d.rectangle([width // 10, y, width // 10 + random.randint(width // 4, width * 3 // 4), y + h // 30],
                    fill="#c4c7c5")
    d.rectangle([0, h - h // 14, width, h], fill="#202124")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=50)
    return base64.b64encode(buf.getvalue()).decode()


def fake_live_frame(title, color, cursor, typed, controlled) -> bytes:
    w, h = 1280, 720
    img = Image.new("RGB", (w, h), "#f1f3f4")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, 64], fill=color)
    d.text((16, 24), title[:80], fill="white")
    t = time.time()
    # elemen bergerak supaya kelihatan "live"
    x = int((t * 160) % (w - 200))
    d.rounded_rectangle([x, 300, x + 200, 360], radius=12, fill="#14b8a6")
    d.text((x + 20, 322), time.strftime("%H:%M:%S") + f".{int(t * 10) % 10}", fill="white")
    for i in range(5):
        d.rectangle([120, 110 + i * 34, 120 + 300 + (i * 97) % 500, 126 + i * 34], fill="#c4c7c5")
    d.rectangle([120, 420, 900, 470], outline="#5d6b78", fill="white")
    d.text((132, 438), "Taip: " + typed + "|", fill="#17202a")
    if controlled:
        d.rectangle([w // 2 - 190, 0, w // 2 + 190, 26], fill="#b45309")
        d.text((w // 2 - 170, 7), "Komputer ini sedang dikawal oleh cikgu", fill="white")
    cx, cy = int(cursor[0] * (w - 1)), int(cursor[1] * (h - 1))
    d.polygon([(cx, cy), (cx, cy + 20), (cx + 5, cy + 15), (cx + 9, cy + 23), (cx + 12, cy + 22),
               (cx + 8, cy + 14), (cx + 14, cy + 14)], fill="white", outline="black")
    d.rectangle([0, h - 40, w, h], fill="#202124")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=55)
    return buf.getvalue()


class FakePc:
    def __init__(self, server: str, cfg: dict, name: str, user: str):
        self.name, self.user = name, user
        self.window = random.choice(WINDOWS)
        self.live = ("off", 5)
        self.next_evt = asyncio.Event()
        self.cursor = (0.5, 0.5)
        self.typed = ""
        self.controlled = False
        self.svc = Link(server, cfg["agent_token"], name, "service", self.on_svc, self.svc_hello)
        self.ui = Link(server, cfg["ui_token"], name, "ui", self.on_ui, self.ui_hello)

    async def on_svc(self, msg):
        if msg.get("type") == "policy":
            n = len(msg.get("blocked_sites", []))
            await self.svc.send({"type": "policy_status", "full_access": msg.get("full_access"), "expected": n,
                                 "browsers": {"Chrome": {"blocked": n, "installed": True},
                                              "Edge": {"blocked": n, "installed": True}},
                                 "error": None, "admin_user": self.name == "PC07"})
        if msg.get("type") == "run_installer":
            await asyncio.sleep(1)
            await self.svc.send({"type": "install_result", "id": msg["id"], "ok": True, "msg": "ok"})

    async def on_ui(self, msg):
        if msg.get("type") == "live":
            self.live = (msg["mode"], msg.get("interval", 0))
            self.next_evt.set()
        elif msg.get("type") == "next":
            self.next_evt.set()
        elif msg.get("type") == "control":
            self.controlled = bool(msg.get("on"))
        elif msg.get("type") == "input":
            if "x" in msg:
                self.cursor = (msg["x"], msg["y"])
            if msg.get("t") == "text":
                self.typed = (self.typed + msg["s"])[-40:]
            if msg.get("t") == "keys" and msg.get("seq") == ["backspace"]:
                self.typed = self.typed[:-1]
        elif msg.get("type") in ("open_url", "message", "lock"):
            print(f"[{self.name}] terima {msg}")

    async def svc_hello(self):
        num = int("".join(ch for ch in self.name if ch.isdigit()) or 0)
        await self.svc.send({"type": "hello", "version": "dev", "user": self.user,
                             "macs": [f"02-00-00-00-00-{num:02x}"]})

    async def ui_hello(self):
        await self.ui.send({"type": "hello", "user": self.user})

    async def loop(self):
        while True:
            if random.random() < 0.05:
                self.window = random.choice(WINDOWS)
            title, proc, color = self.window
            await self.ui.send({"type": "status", "user": self.user, "active_window": title,
                                "active_process": proc, "apps": sorted({proc, "chrome.exe"})})
            mode, interval = self.live
            if mode == "stream":
                started = time.monotonic()
                frame = fake_live_frame(title, color, self.cursor, self.typed, self.controlled)
                self.next_evt.clear()
                await self.ui.send_bytes(b"\x01" + frame)
                try:
                    await asyncio.wait_for(self.next_evt.wait(), 3)
                except asyncio.TimeoutError:
                    pass
                await asyncio.sleep(max(0, 1 / 12 - (time.monotonic() - started)))
                continue
            if mode != "off":
                await self.ui.send({"type": "screenshot", "hi": mode == "hi",
                                    "data": fake_screen(title, color, 1280 if mode == "hi" else 400)})
            if not QUIET and random.random() < 0.004:
                await self.svc.send({"type": "blocked_app", "name": random.choice(
                    ["RobloxPlayerBeta.exe", "steam.exe", "MinecraftLauncher.exe"])})
            if not QUIET and random.random() < 0.002:
                await self.svc.send({"type": "install_request", "id": uuid.uuid4().hex,
                                     "name": "FreeFireSetup.exe", "size": 52_000_000,
                                     "path": rf"C:\Users\{self.user}\Downloads\FreeFireSetup.exe"})
            self.next_evt.clear()
            try:  # bangun serta-merta bila mod live bertukar
                await asyncio.wait_for(self.next_evt.wait(), interval if mode == "thumb" else 3)
            except asyncio.TimeoutError:
                pass

    async def seed(self, events):
        """Hantar peristiwa contoh (untuk demo/gambar skrin)."""
        await asyncio.sleep(4)
        for ev in events:
            await self.svc.send(ev)
            await asyncio.sleep(0.5)

    async def run(self, events=None):
        tasks = [self.svc.run(), self.ui.run(), self.loop()]
        if events:
            tasks.append(self.seed(events))
        await asyncio.gather(*tasks)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="ws://localhost:8000")
    ap.add_argument("--count", type=int, default=25)
    ap.add_argument("--seed", action="store_true", help="hantar contoh alert & permohonan install")
    ap.add_argument("--quiet", action="store_true", help="tiada peristiwa rawak")
    ap.add_argument("--config", default=str(Path(__file__).resolve().parent.parent / "server" / "config.json"))
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text())
    pcs = [FakePc(args.server, cfg, f"PC{i + 1:02d}", STUDENTS[i % len(STUDENTS)]) for i in range(args.count)]
    seeds = {}
    if args.seed:
        seeds = {
            "PC12": [{"type": "blocked_app", "name": "RobloxPlayerBeta.exe"}],
            "PC03": [{"type": "uac_blocked"}],
            "PC07": [{"type": "install_request", "id": uuid.uuid4().hex, "name": "FreeFireSetup.exe",
                      "size": 52_000_000, "path": r"C:\Users\Irfan\Downloads\FreeFireSetup.exe"}],
            "PC18": [{"type": "install_request", "id": uuid.uuid4().hex, "name": "Scratch Desktop Setup 3.29.exe",
                      "size": 98_000_000, "path": r"C:\Users\Hana\Downloads\Scratch Desktop Setup 3.29.exe"}],
            "PC21": [{"type": "blocked_app", "name": "steam.exe"}],
        }
    global QUIET
    QUIET = args.quiet
    await asyncio.gather(*(p.run(seeds.get(p.name)) for p in pcs))


if __name__ == "__main__":
    asyncio.run(main())
