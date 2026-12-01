import asyncio
import threading

import pytest
from fastapi.testclient import TestClient

from agent import discover
from server.app import create_app
from server.network import start_discovery


def test_normalize_server():
    assert discover.normalize_server("192.168.1.10") == "http://192.168.1.10:8000"
    assert discover.normalize_server(" 10.0.0.5:9000/ ") == "http://10.0.0.5:9000"
    assert discover.normalize_server("ws://10.0.0.5:8000") == "http://10.0.0.5:8000"
    assert discover.to_ws("http://10.0.0.5:8000") == "ws://10.0.0.5:8000"
    with pytest.raises(ValueError):
        discover.normalize_server("  ")


def test_agent_discovers_server():
    loop = asyncio.new_event_loop()
    transport = loop.run_until_complete(start_discovery(8555))
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    try:
        found = discover.discover(timeout=1.0, targets=["127.0.0.1"])
    finally:
        loop.call_soon_threadsafe(transport.close)
        loop.call_soon_threadsafe(loop.stop)
        t.join(2)
        loop.run_until_complete(asyncio.sleep(0.05))  # biar soket ditutup sepenuhnya
        loop.close()
    assert found and found[0]["port"] == 8555 and found[0]["host"] == "127.0.0.1"


def test_register_error_message(monkeypatch):
    with pytest.raises(discover.RegisterError, match="Tidak dapat hubungi"):
        discover.register("http://127.0.0.1:9", "123456", "PC01", timeout=1)
