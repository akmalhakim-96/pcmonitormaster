"""Sambungan WebSocket agent -> server, dengan sambung semula automatik."""
from __future__ import annotations

import asyncio
import json
import logging
import random
from typing import Any, Awaitable, Callable
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

log = logging.getLogger("pcmm.link")


class Link:
    def __init__(
        self,
        server: str,
        token: str,
        pc: str,
        role: str,
        on_message: Callable[[dict[str, Any]], Awaitable[None]],
        on_connect: Callable[[], Awaitable[None]] | None = None,
    ):
        server = server.rstrip("/")
        if server.startswith("http"):
            server = "ws" + server[4:]
        self.url = f"{server}/ws/agent?" + urlencode({"token": token, "pc": pc, "role": role})
        self.on_message = on_message
        self.on_connect = on_connect
        self.ws = None
        self.connected = asyncio.Event()

    async def send(self, msg: dict[str, Any]) -> bool:
        ws = self.ws
        if ws is None:
            return False
        try:
            await ws.send(json.dumps(msg))
            return True
        except Exception:  # noqa: BLE001
            return False

    async def send_bytes(self, data: bytes) -> bool:
        ws = self.ws
        if ws is None:
            return False
        try:
            await ws.send(data)  # bytes -> bingkai binari
            return True
        except Exception:  # noqa: BLE001
            return False

    async def run(self) -> None:
        delay = 2.0
        while True:
            try:
                async with connect(self.url, max_size=8 * 1024 * 1024, ping_interval=20,
                                   ping_timeout=20, open_timeout=10) as ws:
                    self.ws = ws
                    self.connected.set()
                    delay = 2.0
                    log.info("Bersambung ke server")
                    if self.on_connect:
                        await self.on_connect()
                    async for raw in ws:
                        try:
                            msg = json.loads(raw)
                        except ValueError:
                            continue
                        try:
                            await self.on_message(msg)
                        except Exception:  # noqa: BLE001
                            log.exception("Ralat semasa proses mesej %s", msg.get("type"))
            except ConnectionClosed as exc:
                code = exc.rcvd.code if exc.rcvd else None
                if code == 4401:
                    log.error("Token salah: server menolak sambungan. Semak config.json.")
                    delay = 60
                elif code == 4409:
                    log.warning("Sambungan diganti oleh salinan lain.")
                else:
                    log.warning("Sambungan terputus (%s)", code)
            except Exception as exc:  # noqa: BLE001
                log.warning("Tidak dapat sambung ke server: %s", exc)
            finally:
                self.ws = None
                self.connected.clear()
            await asyncio.sleep(delay + random.uniform(0, 2))
            delay = min(delay * 1.5, 30)
