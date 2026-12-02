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


class FakePc:
    def __init__(self, server: str, cfg: dict, name: str, user: str):
        self.name, self.user = name, user
        self.window = random.choice(WINDOWS)
        self.live = ("off", 5)
        self.svc = Link(server, cfg["agent_token"], name, "service", self.on_svc)
        self.ui = Link(server, cfg["ui_token"], name, "ui", self.on_ui, self.ui_hello)

    async def on_svc(self, msg):
        if msg.get("type") == "run_installer":
            await asyncio.sleep(1)
            await self.svc.send({"type": "install_result", "id": msg["id"], "ok": True, "msg": "ok"})

    async def on_ui(self, msg):
        if msg.get("type") == "live":
            self.live = (msg["mode"], msg["interval"])
        elif msg.get("type") in ("open_url", "message", "lock"):
            print(f"[{self.name}] terima {msg}")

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
            await asyncio.sleep(interval if mode == "thumb" else (1 if mode == "hi" else 3))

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
