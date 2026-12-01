"""Mulakan server:  python -m server [--port 8000]

Cipta fail tetapan untuk pemasangan agent di PC pelajar:
    python -m server --export-agent-settings agent_settings.json
"""
import argparse
import json
import logging
import socket

import uvicorn

from .app import create_app, load_config


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="PC Monitor Master server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--export-agent-settings", metavar="FAIL",
                        help="tulis agent_settings.json untuk dipasang di PC pelajar, kemudian keluar")
    args = parser.parse_args()
    cfg = load_config()

    if args.export_agent_settings:
        settings = {
            "server": f"ws://{lan_ip()}:{args.port}",
            "agent_token": cfg["agent_token"],
            "ui_token": cfg.get("ui_token") or cfg["agent_token"],
        }
        with open(args.export_agent_settings, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        print("Ditulis:", args.export_agent_settings, "->", settings["server"])
        return

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    print(f"\n  Dashboard (PC guru) : http://localhost:{args.port}")
    print(f"  Dashboard (WiFi)    : http://{lan_ip()}:{args.port}\n")
    uvicorn.run(create_app(cfg), host=args.host, port=args.port, proxy_headers=True,
                forwarded_allow_ips="127.0.0.1", ws_max_size=8 * 1024 * 1024)


if __name__ == "__main__":
    main()
