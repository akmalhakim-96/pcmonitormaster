"""Cari PC guru dalam rangkaian & daftar PC pelajar (tiada kebergantungan Windows)."""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from typing import Any

DISCOVERY_PORT = 47800
QUERY = b"PCMM_DISCOVER"


def discover(timeout: float = 2.5, targets: list[str] | None = None) -> list[dict[str, Any]]:
    """Siarkan UDP dan kumpul jawapan server. Pulangkan [{"host", "port", "name"}]."""
    found: dict[str, dict[str, Any]] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.3)
        for t in targets or ["255.255.255.255"] + _subnet_broadcasts():
            try:
                sock.sendto(QUERY, (t, DISCOVERY_PORT))
            except OSError:
                pass
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                data, (ip, _port) = sock.recvfrom(2048)
            except (socket.timeout, OSError):
                continue
            try:
                info = json.loads(data)
            except ValueError:
                continue
            if info.get("pcmm") == 1:
                found[ip] = {"host": ip, "port": int(info.get("port", 8000)), "name": info.get("name", "")}
    finally:
        sock.close()
    return list(found.values())


def _subnet_broadcasts() -> list[str]:
    """Anggaran alamat siaran /24 untuk setiap IP tempatan (jika 255.255.255.255 disekat)."""
    out = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                out.add(ip.rsplit(".", 1)[0] + ".255")
    except OSError:
        pass
    return sorted(out)


def normalize_server(text: str) -> str:
    """'192.168.1.10' / '192.168.1.10:8000' / 'http://...' -> 'http://host:port'."""
    text = text.strip().rstrip("/")
    if not text:
        raise ValueError("Alamat PC guru kosong")
    if "://" in text:
        scheme, rest = text.split("://", 1)
        scheme = {"ws": "http", "wss": "https"}.get(scheme.lower(), scheme.lower())
    else:
        scheme, rest = "http", text
    rest = rest.split("/", 1)[0]
    if ":" not in rest:
        rest += ":8000"
    return f"{scheme}://{rest}"


def to_ws(http_url: str) -> str:
    return "ws" + http_url[4:] if http_url.startswith("http") else http_url


class RegisterError(Exception):
    pass


def register(server_http: str, code: str, pc_name: str, timeout: float = 8) -> dict[str, Any]:
    body = json.dumps({"code": code.strip(), "pc_name": pc_name.strip()}).encode()
    req = urllib.request.Request(server_http + "/api/agent/register", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get("detail")
        except Exception:  # noqa: BLE001
            detail = None
        raise RegisterError(detail or f"Ralat server {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RegisterError("Tidak dapat hubungi PC guru. Pastikan PC guru hidup & dalam rangkaian sama.") from exc
