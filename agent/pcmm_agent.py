"""PC Monitor Master - agent untuk PC pelajar.

  pcmm_agent.exe --mode service   (dijalankan sebagai SYSTEM oleh Task Scheduler)
  pcmm_agent.exe --mode ui        (dilancarkan automatik oleh servis dalam sesi pelajar)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import winutil  # noqa: E402

DATA_DIR = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "PCMonitorMaster"


def setup_logging(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handlers: list[logging.Handler] = [handler]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def load(path: Path) -> dict:
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    cfg.setdefault("pc_name", socket.gethostname())
    cfg["pc_name"] = str(cfg["pc_name"]).strip() or socket.gethostname()
    return cfg


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["service", "ui"])
    parser.add_argument("--setup", action="store_true", help="tetingkap setup (dijalankan oleh installer)")
    parser.add_argument("--uninstall", action="store_true", help="buang agent (dijalankan oleh uninstaller)")
    parser.add_argument("--reinstall", action="store_true", help="pasang semula guna tetapan sedia ada (kemas kini senyap)")
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()

    if args.setup or args.uninstall or args.reinstall:
        local = Path(os.environ.get("TEMP", str(Path.home())))
        setup_logging(local / "pcmm_setup.log")
        if args.reinstall:
            from agent.installer import existing_config, install
            cfg = existing_config()
            if not cfg:
                sys.exit(2)
            install(cfg["server"], cfg["agent_token"], cfg["ui_token"], cfg["pc_name"])
            sys.exit(0)
        if args.uninstall:
            from agent.installer import uninstall
            uninstall()
            sys.exit(0)
        winutil.set_dpi_aware()
        from agent.setup_wizard import run_setup
        sys.exit(run_setup())
    if not args.mode:
        parser.error("perlu --mode service/ui, --setup atau --uninstall")

    if args.mode == "service":
        setup_logging(DATA_DIR / "logs" / "service.log")
        if not winutil.single_instance("Global\\PCMM_SERVICE"):
            return
        from agent.service import ServiceAgent
        import asyncio
        cfg = load(args.config or DATA_DIR / "config.json")
        asyncio.run(ServiceAgent(cfg, DATA_DIR).run())
    else:
        local = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "PCMonitorMaster"
        setup_logging(local / "ui.log")
        if not winutil.single_instance("Local\\PCMM_UI"):
            return
        winutil.set_dpi_aware()
        from agent.ui import UiAgent
        cfg = load(args.config or DATA_DIR / "ui.json")
        UiAgent(cfg).run()


if __name__ == "__main__":
    main()
