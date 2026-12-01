import json

import pytest
from fastapi.testclient import TestClient

from server.app import create_app
from server.config import Config, check_password, load_config


@pytest.fixture()
def fresh(tmp_path):
    """Server baru dipasang: belum ada password."""
    cfg = load_config(tmp_path / "config.json")
    (tmp_path / "PCMonitorMaster.apk").write_bytes(b"apk")
    app = create_app(cfg, enable_telegram=False, enable_network=False,
                     downloads_dir=tmp_path, app_dir=tmp_path)
    with TestClient(app) as c:
        c.cfg = cfg
        yield c


def test_first_run_setup_creates_password(fresh, tmp_path):
    assert fresh.get("/api/setup_status").json() == {"needs_setup": True, "local": True}
    assert fresh.post("/api/login", json={"password": "x"}).status_code == 409
    assert fresh.post("/api/setup", json={"password": "123"}).status_code == 400
    assert fresh.post("/api/setup", json={"password": "cikgu123"}).status_code == 200
    # setup terus log masuk
    assert fresh.get("/api/state").status_code == 200
    saved = json.loads((tmp_path / "config.json").read_text())
    assert "cikgu123" not in json.dumps(saved)
    assert check_password(saved, "cikgu123")
    # tidak boleh setup dua kali
    assert fresh.post("/api/setup", json={"password": "lain1234"}).status_code == 409


def test_setup_refused_through_tunnel(fresh):
    r = fresh.post("/api/setup", json={"password": "cikgu123"}, headers={"cf-connecting-ip": "1.2.3.4"})
    assert r.status_code == 403
    assert fresh.get("/api/setup_status", headers={"x-forwarded-for": "1.2.3.4"}).json()["local"] is False


def test_change_password(fresh):
    fresh.post("/api/setup", json={"password": "cikgu123"})
    assert fresh.post("/api/password", json={"old": "salah", "new": "baru12345"}).status_code == 400
    assert fresh.post("/api/password", json={"old": "cikgu123", "new": "baru12345"}).status_code == 200
    assert check_password(fresh.cfg, "baru12345")


def test_agent_register_with_install_code(fresh):
    code = fresh.cfg["install_code"]
    assert len(code) == 6
    bad = fresh.post("/api/agent/register", json={"code": "000000" if code != "000000" else "111111", "pc_name": "PC01"})
    assert bad.status_code == 403
    r = fresh.post("/api/agent/register", json={"code": code, "pc_name": "PC01"})
    assert r.status_code == 200
    data = r.json()
    assert data["agent_token"] == fresh.cfg["agent_token"] and data["ui_token"] == fresh.cfg["ui_token"]
    with fresh.websocket_connect(f"/ws/agent?token={data['agent_token']}&pc=PC01&role=service") as ws:
        assert ws.receive_json()["type"] == "policy"


def test_register_rate_limited(fresh):
    for _ in range(10):
        fresh.post("/api/agent/register", json={"code": "zzz", "pc_name": "PC01"})
    r = fresh.post("/api/agent/register", json={"code": fresh.cfg["install_code"], "pc_name": "PC01"})
    assert r.status_code == 429


def test_new_install_code(fresh):
    fresh.post("/api/setup", json={"password": "cikgu123"})
    old = fresh.cfg["install_code"]
    for _ in range(3):  # elak kebetulan kod sama
        new = fresh.post("/api/install_code/new").json()["install_code"]
        if new != old:
            break
    assert new != old


def test_downloads_public(fresh):
    assert fresh.get("/api/downloads").json() == {"pelajar": False, "android": True}
    r = fresh.get("/download/android")
    assert r.status_code == 200 and r.content == b"apk"
    assert "android.package-archive" in r.headers["content-type"]
    assert fresh.get("/download/pelajar").status_code == 404
    assert fresh.get("/download/../config.json").status_code == 404
    assert fresh.get("/pasang").status_code == 200


def test_phone_qr_requires_login(fresh):
    assert fresh.get("/api/phone_qr.svg").status_code == 401
    fresh.post("/api/setup", json={"password": "cikgu123"})
    r = fresh.get("/api/phone_qr.svg")
    assert r.status_code == 200 and r.content.startswith(b"<?xml")


def test_remote_without_cloudflared(fresh):
    fresh.post("/api/setup", json={"password": "cikgu123"})
    assert fresh.get("/api/state").json()["system"]["remote_available"] is False
    assert fresh.post("/api/remote", json={"on": True}).status_code == 400


def test_telegram_requires_token(fresh):
    fresh.post("/api/setup", json={"password": "cikgu123"})
    assert fresh.post("/api/telegram", json={}).status_code == 400
    assert fresh.post("/api/telegram/test").status_code == 400


def test_config_save_roundtrip(tmp_path):
    cfg = load_config(tmp_path / "c.json")
    cfg.update_and_save(telegram_chat_id="42")
    again = load_config(tmp_path / "c.json")
    assert again["telegram_chat_id"] == "42" and again["agent_token"] == cfg["agent_token"]
    assert isinstance(again, Config)
