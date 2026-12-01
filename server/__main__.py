"""Mulakan server:  python -m server   (atau PCMonitorMasterServer.exe)"""
from __future__ import annotations

import argparse
import logging
import sys
from logging.handlers import RotatingFileHandler


def main() -> None:
    from . import config as C

    parser = argparse.ArgumentParser(description="PC Monitor Master server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    cfg = C.load_config()
    if args.port:
        cfg["port"] = args.port
    port = int(cfg.get("port", 8000))

    log_dir = cfg.path.parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(log_dir / "server.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    ]
    if C.FROZEN or sys.stderr is None:
        # Tiada tetingkap konsol: hantar semua output ke fail log
        stream = open(log_dir / "console.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stderr = stream
    else:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    import uvicorn

    from .app import create_app

    print(f"\n  Dashboard (PC guru) : http://localhost:{port}")
    print(f"  Dashboard (WiFi)    : http://{C.lan_ip()}:{port}\n")
    uvicorn.run(create_app(cfg), host=args.host, port=port, proxy_headers=True,
                forwarded_allow_ips="127.0.0.1", ws_max_size=8 * 1024 * 1024,
                log_config=None)


if __name__ == "__main__":
    main()
