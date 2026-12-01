import pytest
from fastapi.testclient import TestClient

from server.app import create_app

CFG = {
    "dashboard_password_hash": None,  # diisi di bawah
    "agent_token": "svc-token",
    "ui_token": "ui-token",
    "db_path": ":memory:",
}


from server.config import hash_password

CFG["dashboard_password_hash"] = hash_password("rahsia123")
CFG["install_code"] = "123456"


@pytest.fixture()
def client(tmp_path):
    app = create_app(dict(CFG), enable_telegram=False, enable_network=False,
                     downloads_dir=tmp_path, app_dir=tmp_path)
    with TestClient(app) as c:
        yield c


def login(c):
    r = c.post("/api/login", json={"password": "rahsia123"})
    assert r.status_code == 200


def agent(c, pc, role, token=None):
    token = token or ("svc-token" if role == "service" else "ui-token")
    return c.websocket_connect(f"/ws/agent?token={token}&pc={pc}&role={role}")


def recv_until(ws, kind, limit=10):
    for _ in range(limit):
        msg = ws.receive_json()
        if msg.get("type") == kind:
            return msg
    raise AssertionError(f"tiada mesej {kind}")


def test_requires_login(client):
    assert client.get("/api/state").status_code == 401
    assert client.post("/api/login", json={"password": "salah"}).status_code == 401
    login(client)
    assert client.get("/api/state").status_code == 200


def test_login_rate_limited(client):
    for _ in range(5):
        client.post("/api/login", json={"password": "salah"})
    assert client.post("/api/login", json={"password": "rahsia123"}).status_code == 429


def test_agent_wrong_token_rejected(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with agent(client, "PC01", "service", token="ui-token") as ws:
            ws.receive_json()


def test_agent_gets_policy_and_shows_in_state(client):
    login(client)
    with agent(client, "PC01", "service") as ws:
        policy = ws.receive_json()
        assert policy["type"] == "policy"
        assert "youtube.com" in policy["blocked_sites"]
        assert policy["full_access"] is False
        state = client.get("/api/state").json()
        assert state["pcs"][0]["name"] == "PC01"
        assert state["pcs"][0]["online"] is True


def test_open_url_goes_to_ui_and_is_allowlisted(client):
    login(client)
    with agent(client, "PC02", "ui") as ui:
        ui.receive_json()  # polisi awal
        r = client.post("/api/open_url", json={"url": "youtube.com/watch?v=abc", "targets": "*"})
        assert r.json()["sent"] == ["PC02"]
        policy = recv_until(ui, "policy")
        assert "youtube.com/watch?v=abc" in policy["allowed_sites"]
        msg = recv_until(ui, "open_url")
        assert msg["url"] == "https://youtube.com/watch?v=abc"


def test_open_url_rejects_bad_scheme(client):
    login(client)
    for bad in ("javascript:alert(1)", "file:///C:/x", "https://a b.com", ""):
        assert client.post("/api/open_url", json={"url": bad}).status_code == 400, bad
    assert client.post("/api/open_url", json={"url": "localhost:8000/x"}).status_code == 200


def test_full_access_per_pc(client):
    login(client)
    with agent(client, "PC03", "service") as ws:
        ws.receive_json()
        client.post("/api/full_access", json={"targets": ["PC03"], "on": True})
        policy = recv_until(ws, "policy")
        assert policy["full_access"] is True
        assert policy["blocked_sites"] == [] and policy["blocked_apps"] == []
        assert policy["block_installs"] is False
        client.post("/api/full_access", json={"targets": ["PC03"], "on": False})
        assert recv_until(ws, "policy")["full_access"] is False


def test_global_full_access(client):
    login(client)
    with agent(client, "PC04", "service") as ws:
        ws.receive_json()
        client.post("/api/full_access", json={"targets": "*", "on": True})
        assert recv_until(ws, "policy")["full_access"] is True
        assert client.get("/api/state").json()["settings"]["global_full_access"] is True


def test_install_request_approve_flow(client):
    login(client)
    with agent(client, "PC05", "service") as svc, agent(client, "PC05", "ui") as ui:
        svc.receive_json()
        ui.receive_json()
        svc.send_json({"type": "install_request", "id": "a" * 32, "path": r"C:\Users\s\Downloads\setup.exe",
                       "name": "setup.exe", "sha256": "abc", "size": 1000})
        recv_until(ui, "message")  # pelajar diberitahu permohonan dihantar
        reqs = client.get("/api/state").json()["install_requests"]
        assert reqs[0]["status"] == "pending"
        r = client.post(f"/api/install/{'a' * 32}/approve")
        assert r.status_code == 200
        cmd = recv_until(svc, "run_installer")
        assert cmd["path"].endswith("setup.exe") and cmd["sha256"] == "abc"
        # keputusan kedua ditolak
        assert client.post(f"/api/install/{'a' * 32}/deny").status_code == 409
        svc.send_json({"type": "install_result", "id": "a" * 32, "ok": True, "msg": "ok"})
        recv_until(ui, "message")
        reqs = client.get("/api/state").json()["install_requests"]
        assert reqs[0]["status"] == "installed"


def test_install_request_deny_notifies_student(client):
    login(client)
    with agent(client, "PC06", "service") as svc, agent(client, "PC06", "ui") as ui:
        svc.receive_json()
        ui.receive_json()
        svc.send_json({"type": "install_request", "id": "b" * 32, "path": "x.exe", "name": "game.exe"})
        recv_until(ui, "message")
        assert client.post(f"/api/install/{'b' * 32}/deny").status_code == 200
        msg = recv_until(ui, "message")
        assert "DITOLAK" in msg["text"]


def test_uac_blocked_asks_ui_to_pick_installer(client):
    with agent(client, "PC07", "service") as svc, agent(client, "PC07", "ui") as ui:
        svc.receive_json()
        ui.receive_json()
        svc.send_json({"type": "uac_blocked"})
        recv_until(ui, "pick_installer")


def test_dashboard_ws_and_live_screens(client):
    login(client)
    with agent(client, "PC08", "ui") as ui:
        ui.receive_json()
        with client.websocket_connect("/ws/dashboard") as dash:
            live = recv_until(ui, "live")
            if live["mode"] == "off":  # dihantar semasa agent bersambung sebelum dashboard dibuka
                live = recv_until(ui, "live")
            assert live["mode"] == "thumb"
            dash.send_json({"type": "focus", "pc": "PC08"})
            live = recv_until(ui, "live")
            assert live["mode"] == "hi" and live["interval"] == 1
            ui.send_json({"type": "screenshot", "data": "QUJD", "hi": True})
            shot = recv_until(dash, "screenshot")
            assert shot["pc"] == "PC08" and shot["hi"] is True
        assert recv_until(ui, "live")["mode"] == "off"


def test_settings_update_pushes_policy(client):
    login(client)
    with agent(client, "PC09", "service") as svc:
        svc.receive_json()
        client.post("/api/settings", json={"blocked_sites": ["  netflix.com ", ""], "blocked_apps": ["game.exe"]})
        policy = recv_until(svc, "policy")
        assert policy["blocked_sites"] == ["netflix.com"]
        assert policy["blocked_apps"] == ["game.exe"]


def test_lock_and_message(client):
    login(client)
    with agent(client, "PC10", "ui") as ui:
        ui.receive_json()
        client.post("/api/lock", json={"targets": ["PC10"], "on": True, "message": "Dengar!"})
        msg = recv_until(ui, "lock")
        assert msg["on"] is True and msg["message"] == "Dengar!"
        client.post("/api/message", json={"targets": "*", "text": "Hai"})
        assert recv_until(ui, "message")["text"] == "Hai"
