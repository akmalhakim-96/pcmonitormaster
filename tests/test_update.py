import json
import stat

import pytest
from fastapi.testclient import TestClient

from server.app import create_app
from server.config import hash_password
from server.updater import is_newer, parse_version, read_bundle_info

CFG = {"dashboard_password_hash": hash_password("rahsia123"), "agent_token": "svc", "ui_token": "ui",
       "db_path": ":memory:", "install_code": "123456"}


def test_version_compare():
    assert parse_version("1.0.42") == (1, 0, 42)
    assert parse_version("dev") is None
    assert is_newer("1.0.10", "1.0.9")
    assert not is_newer("1.0.9", "1.0.10")
    assert not is_newer("1.0.9", "1.0.9")
    assert not is_newer("1.0.9", "dev")      # agent pembangunan tidak dikemas kini
    assert not is_newer(None, "1.0.1")


def test_bundle_info_tolerates_bom(tmp_path):
    (tmp_path / "version.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"version": "1.0.7"}).encode())
    assert read_bundle_info(tmp_path)["version"] == "1.0.7"
    assert read_bundle_info(tmp_path / "tiada") == {}


@pytest.fixture()
def client(tmp_path):
    (tmp_path / "version.json").write_text(json.dumps({"version": "1.0.20", "pelajar_sha256": "ab" * 32}))
    (tmp_path / "PCMM-Pelajar-Setup.exe").write_bytes(b"setup")
    app = create_app(dict(CFG), enable_telegram=False, enable_network=False, downloads_dir=tmp_path, app_dir=tmp_path)
    with TestClient(app) as c:
        c.post("/api/login", json={"password": "rahsia123"})
        yield c


def hello(c, pc, version):
    ws = c.websocket_connect(f"/ws/agent?token=svc&pc={pc}&role=service")
    ws.__enter__()
    ws.receive_json()  # polisi
    ws.send_json({"type": "hello", "version": version, "user": "ali"})
    return ws


def test_outdated_agent_gets_update_offer(client):
    ws = hello(client, "PC01", "1.0.19")
    msg = ws.receive_json()
    while msg["type"] != "update":
        msg = ws.receive_json()
    assert msg == {"type": "update", "path": "/download/pelajar", "version": "1.0.20", "sha256": "ab" * 32}
    info = client.get("/api/update").json()
    assert info["agent_bundle"] == "1.0.20" and info["agents_outdated"] == ["PC01"]
    ws.__exit__(None, None, None)


def test_current_and_dev_agents_not_updated(client):
    for pc, ver in (("PC02", "1.0.20"), ("PC03", "dev")):
        ws = hello(client, pc, ver)
        ws.send_json({"type": "log", "msg": "x"})  # pastikan hello sudah diproses
        kinds = [e["kind"] for e in client.get(f"/api/events?pc={pc}").json()]
        assert "agent_update" not in kinds
        ws.__exit__(None, None, None)


def test_auto_update_can_be_disabled(client):
    assert client.post("/api/update/auto", json={"on": False}).json()["auto"] is False
    ws = hello(client, "PC04", "1.0.1")
    ws.send_json({"type": "log", "msg": "x"})
    assert "agent_update" not in [e["kind"] for e in client.get("/api/events?pc=PC04").json()]
    # cikgu masih boleh tekan "Kemas kini PC pelajar"
    assert client.post("/api/update/agents").json()["pcs"] == ["PC04"]
    ws.__exit__(None, None, None)


def test_update_install_without_new_version(client):
    assert client.post("/api/update/install").status_code == 400


def test_domain_validation(client):
    token = "eyJhIjoiYWJjZGVmIiwidCI6IjEyMzQ1Njc4OTAiLCJzIjoieHl6In0" + "x" * 20
    assert client.post("/api/domain", json={"url": "pcmonitor.sekolah.my", "token": "pendek"}).status_code == 400
    assert client.post("/api/domain", json={"url": "http://a b", "token": token}).status_code == 400
    assert client.post("/api/domain", json={"url": "https://x.my/path/lain", "token": token}).status_code == 400
    r = client.post("/api/domain", json={"url": "pcmonitor.sekolah.my", "token": f"cloudflared service install {token}"})
    assert r.status_code == 200 and r.json()["custom_url"] == "https://pcmonitor.sekolah.my"
    assert client.app.state.config["tunnel_token"] == token
    assert client.post("/api/domain/remove").json()["custom_url"] is None


def test_named_tunnel_reports_fixed_url(tmp_path):
    import asyncio

    from server.network import Tunnel
    fake = tmp_path / "cloudflared"
    fake.write_text('#!/bin/sh\n[ "$TUNNEL_TOKEN" = "tok" ] || exit 1\n'
                    'echo "INF Registered tunnel connection connIndex=0" >&2\nsleep 30\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    urls = []

    async def run():
        got = asyncio.Event()

        async def on_url(u):
            urls.append(u)
            got.set()

        t = Tunnel(fake, 8000, on_url, token="tok", fixed_url="https://pcmonitor.sekolah.my")
        t.start()
        await asyncio.wait_for(got.wait(), 5)
        t.stop()

    asyncio.run(run())
    assert urls[0] == "https://pcmonitor.sekolah.my"


def test_installer_task_allows_battery_and_logs(tmp_path):
    from server.updater import installer_task_script
    script = installer_task_script(tmp_path / "PCMM-Guru-Setup-1.0.14.exe", tmp_path / "logs" / "u.log")
    assert "-AllowStartIfOnBatteries" in script and "-DontStopIfGoingOnBatteries" in script
    assert "/VERYSILENT" in script and "/LOG=" in script and "Start-ScheduledTask" in script


def test_install_not_run_twice(tmp_path):
    import asyncio

    from server.updater import Updater
    u = Updater("1.0.12", "http://example.invalid", tmp_path / "updates")
    u.latest = {"version": "1.0.13"}

    async def run():
        async with u._lock:  # pemasangan pertama sedang berjalan
            info = await u.install()
        return info

    info = asyncio.run(run())
    assert info["error"] is None  # panggilan kedua tidak cuba muat turun / tulis fail
