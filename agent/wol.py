"""Wake-on-LAN: hidupkan PC pelajar dari jauh dengan "magic packet"."""
from __future__ import annotations

import re
import socket
from typing import Iterable

MAC_RE = re.compile(r"^[0-9a-f]{12}$")


def normalize_mac(mac: str) -> str | None:
    """'00-1A-2B-3C-4D-5E' / '00:1a:2b:3c:4d:5e' -> '001a2b3c4d5e'."""
    m = re.sub(r"[^0-9a-fA-F]", "", str(mac)).lower()
    if not MAC_RE.match(m) or m in ("000000000000", "ffffffffffff"):
        return None
    return m


def magic_packet(mac: str) -> bytes:
    m = normalize_mac(mac)
    if not m:
        raise ValueError(f"MAC tidak sah: {mac}")
    return b"\xff" * 6 + bytes.fromhex(m) * 16


def broadcast_targets(ips: Iterable[str | None]) -> list[str]:
    """Alamat siaran: umum + anggaran siaran /24 bagi setiap IP terakhir PC."""
    out = ["255.255.255.255"]
    for ip in ips:
        if ip and re.match(r"^\d+\.\d+\.\d+\.\d+$", ip) and not ip.startswith("127."):
            b = ip.rsplit(".", 1)[0] + ".255"
            if b not in out:
                out.append(b)
    return out


def send_wake(macs: Iterable[str], targets: Iterable[str], ports: Iterable[int] = (9, 7)) -> int:
    """Hantar magic packet untuk setiap MAC ke setiap alamat siaran. Pulangkan bilangan paket."""
    sent = 0
    packets = [magic_packet(m) for m in macs if normalize_mac(m)]
    if not packets:
        return 0
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for pkt in packets:
            for addr in targets:
                for port in ports:
                    try:
                        sock.sendto(pkt, (addr, port))
                        sent += 1
                    except OSError:
                        pass
    finally:
        sock.close()
    return sent
