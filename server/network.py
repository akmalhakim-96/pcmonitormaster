"""Penemuan automatik (PC pelajar cari PC guru) dan terowong akses luar sekolah."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Awaitable, Callable

log = logging.getLogger("pcmm.net")

DISCOVERY_PORT = 47800
DISCOVERY_QUERY = b"PCMM_DISCOVER"
TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
TUNNEL_READY_RE = re.compile(r"Registered tunnel connection|Connection [0-9a-f-]+ registered", re.I)


class _DiscoveryProtocol(asyncio.DatagramProtocol):
    def __init__(self, port: int):
        self.port = port
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport):  # type: ignore[override]
        self.transport = transport

    def datagram_received(self, data, addr):  # type: ignore[override]
        if data.strip() == DISCOVERY_QUERY and self.transport:
            reply = json.dumps({"pcmm": 1, "port": self.port, "name": socket.gethostname()})
            self.transport.sendto(reply.encode(), addr)


async def start_discovery(port: int) -> asyncio.DatagramTransport | None:
    """Jawab siaran UDP daripada setup PC pelajar supaya mereka jumpa PC guru."""
    loop = asyncio.get_running_loop()
    try:
        transport, _ = await loop.create_datagram_endpoint(
            lambda: _DiscoveryProtocol(port), local_addr=("0.0.0.0", DISCOVERY_PORT),
        )
        return transport
    except OSError as exc:
        log.warning("Penemuan automatik tidak aktif: %s", exc)
        return None


def find_cloudflared(app_dir: Path) -> Path | None:
    for name in ("cloudflared.exe", "cloudflared"):
        p = app_dir / name
        if p.is_file():
            return p
    from shutil import which
    found = which("cloudflared")
    return Path(found) if found else None


class Tunnel:
    """Jalankan Cloudflare Tunnel dan laporkan URL https awam.

    Tanpa token: "quick tunnel" percuma dengan link rawak *.trycloudflare.com (bertukar setiap restart).
    Dengan token + domain cikgu: link tetap, contohnya https://pcmonitor.domaincikgu.com.
    """

    def __init__(self, exe: Path, port: int, on_url: Callable[[str | None], Awaitable[None]],
                 token: str | None = None, fixed_url: str | None = None):
        self.exe = exe
        self.port = port
        self.on_url = on_url
        self.token = token or None
        self.fixed_url = fixed_url if token else None
        self.url: str | None = None
        self._proc: subprocess.Popen | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def start(self) -> None:
        if self.running:
            return
        self._loop = asyncio.get_running_loop()
        # Event baharu untuk setiap pusingan: thread lama yang masih berhenti tidak mengganggu
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(self._stop,), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        proc = self._proc
        if proc and proc.poll() is None:
            proc.terminate()
        self._set_url(None)

    def _set_url(self, url: str | None) -> None:
        if url == self.url:
            return
        self.url = url
        if self._loop and not self._loop.is_closed():
            fut = asyncio.run_coroutine_threadsafe(self.on_url(url), self._loop)
            fut.add_done_callback(_log_failure)

    def _run(self, stop: threading.Event) -> None:
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
        while not stop.is_set():
            try:
                env = None
                if self.token:
                    # Token melalui env (bukan baris arahan) supaya tidak kelihatan dalam senarai proses
                    cmd = [str(self.exe), "tunnel", "--no-autoupdate", "run"]
                    env = {**os.environ, "TUNNEL_TOKEN": self.token}
                else:
                    cmd = [str(self.exe), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.port}"]
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                    errors="replace", creationflags=flags, env=env,
                )
                self._proc = proc
                assert proc.stderr is not None
                for line in proc.stderr:
                    if self.fixed_url:
                        if TUNNEL_READY_RE.search(line) and not stop.is_set():
                            log.info("Domain sendiri aktif: %s", self.fixed_url)
                            self._set_url(self.fixed_url)
                        continue
                    m = TUNNEL_URL_RE.search(line)
                    if m and not stop.is_set():
                        log.info("Akses luar sekolah: %s", m.group(0))
                        self._set_url(m.group(0))
                proc.wait()
            except Exception as exc:  # noqa: BLE001
                log.warning("cloudflared gagal: %s", exc)
            if stop.is_set():
                break
            self._set_url(None)
            if stop.wait(15):
                break


def _log_failure(fut) -> None:
    exc = fut.exception()
    if exc:
        log.error("Ralat semasa kemas kini link luar: %r", exc)
