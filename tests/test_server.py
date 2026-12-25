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


def test_dashboard_ws_and_live_stream(client):
    login(client)
    with agent(client, "PC08", "ui") as ui:
        ui.receive_json()
        with client.websocket_connect("/ws/dashboard") as dash:
            live = recv_until(ui, "live")
            if live["mode"] == "off":  # dihantar semasa agent bersambung sebelum dashboard dibuka
                live = recv_until(ui, "live")
            assert live["mode"] == "thumb"
            dash.send_json({"type": "focus", "pc": "PC08", "quality": "high"})
            live = recv_until(ui, "live")
            assert live == {"type": "live", "mode": "stream", "quality": "high"}
            # bingkai binari diteruskan ke dashboard yang sedang melihat
            ui.send_bytes(b"\x01JPEGDATA")
            frame = dash.receive_bytes()
            assert frame == bytes([1, 4]) + b"PC08" + b"JPEGDATA"
            # dashboard sahkan terima -> agent diminta bingkai seterusnya
            dash.send_json({"type": "ack", "pc": "PC08"})
            assert recv_until(ui, "next")["type"] == "next"
        assert recv_until(ui, "live")["mode"] == "off"


def test_thumbnail_screenshot_still_broadcast(client):
    login(client)
    with agent(client, "PC11", "ui") as ui:
        ui.receive_json()
        with client.websocket_connect("/ws/dashboard") as dash:
            ui.send_json({"type": "screenshot", "data": "QUJD", "hi": False})
            shot = recv_until(dash, "screenshot")
            assert shot["pc"] == "PC11" and shot["data"] == "QUJD"


def test_remote_control_requires_control_mode(client):
    login(client)
    with agent(client, "PC12", "ui") as ui:
        ui.receive_json()
        with client.websocket_connect("/ws/dashboard") as dash:
            dash.send_json({"type": "focus", "pc": "PC12"})
            # tanpa mod kawalan: input diabaikan
            dash.send_json({"type": "input", "pc": "PC12", "ev": {"t": "move", "x": 0.5, "y": 0.5}})
            dash.send_json({"type": "control", "pc": "PC12", "on": True})
            assert recv_until(dash, "control_state")["on"] is True
            ctl = recv_until(ui, "control")
            assert ctl["on"] is True
            dash.send_json({"type": "input", "pc": "PC12", "ev": {"t": "down", "b": 2, "x": 9, "y": -1}})
            msg = recv_until(ui, "input")
            assert msg == {"type": "input", "t": "down", "b": 2, "x": 1.0, "y": 0.0}
            dash.send_json({"type": "input", "pc": "PC12", "ev": {"t": "rm -rf", "x": 1}})
            dash.send_json({"type": "input", "pc": "PC12", "ev": {"t": "text", "s": "Hai"}})
            assert recv_until(ui, "input")["s"] == "Hai"
            assert client.get("/api/state").json()["pcs"][0]["controlled"] is True
        # dashboard ditutup -> kawalan tamat & pelajar dimaklumkan
        assert recv_until(ui, "control")["on"] is False
        kinds = [e["kind"] for e in client.get("/api/events?pc=PC12").json()]
        assert "control_on" in kinds and "control_off" in kinds


def test_control_needs_focus_on_same_pc(client):
    login(client)
    with agent(client, "PC13", "ui") as ui:
        ui.receive_json()
        with client.websocket_connect("/ws/dashboard") as dash:
            dash.send_json({"type": "control", "pc": "PC13", "on": True})
            assert recv_until(dash, "control_state")["on"] is False


def test_power_and_kill(client):
    login(client)
    with agent(client, "PC14", "service") as svc:
        svc.receive_json()
        r = client.post("/api/power", json={"targets": ["PC14"], "action": "restart"})
        assert r.json()["pcs"] == ["PC14"]
        assert recv_until(svc, "power")["action"] == "restart"
        assert client.post("/api/power", json={"targets": "*", "action": "format_c"}).status_code == 400
        assert client.post("/api/pc/PC14/kill", json={"process": "chrome.exe"}).status_code == 200
        assert recv_until(svc, "kill")["name"] == "chrome.exe"
        assert client.post("/api/pc/PC14/kill", json={"process": "lsass.exe"}).status_code == 400
    assert client.post("/api/pc/PC99/kill", json={"process": "x.exe"}).status_code == 409


def test_sanitize_input():
    from server.app import sanitize_input
    assert sanitize_input({"t": "wheel", "dy": 99999, "x": 0.2, "y": 0.3}) == {"t": "wheel", "x": 0.2, "y": 0.3, "dy": 2400}
    assert sanitize_input({"t": "key", "code": "KeyA", "down": 1}) == {"t": "key", "code": "KeyA", "down": True}
    assert sanitize_input({"t": "keys", "seq": ["alt", "tab", "x", "y", "z"]})["seq"] == ["alt", "tab", "x", "y"]
    assert sanitize_input({"t": "key"}) is None
    assert sanitize_input("hello") is None


def test_settings_update_pushes_policy(client):
    login(client)
    with agent(client, "PC09", "service") as svc:
        svc.receive_json()
        client.post("/api/settings", json={"blocked_sites": ["  netflix.com ", ""], "blocked_apps": ["game.exe"]})
        policy = recv_until(svc, "policy")
        assert policy["blocked_sites"] == ["netflix.com"]
        assert policy["blocked_apps"][0] == "game.exe" and "firefox.exe" in policy["blocked_apps"]


def test_lock_and_message(client):
    login(client)
    with agent(client, "PC10", "ui") as ui:
        ui.receive_json()
        client.post("/api/lock", json={"targets": ["PC10"], "on": True, "message": "Dengar!"})
        msg = recv_until(ui, "lock")
        assert msg["on"] is True and msg["message"] == "Dengar!"
        client.post("/api/message", json={"targets": "*", "text": "Hai"})
        assert recv_until(ui, "message")["text"] == "Hai"
    # PC yang bersambung semula semasa dikunci dapat mesej guru yang sama
    with agent(client, "PC10", "ui") as ui:
        assert recv_until(ui, "lock")["message"] == "Dengar!"


def test_session_survives_server_restart(tmp_path):
    cfg = dict(CFG, db_path=str(tmp_path / "pcmm.db"))
    kw = dict(enable_telegram=False, enable_network=False, downloads_dir=tmp_path, app_dir=tmp_path)
    with TestClient(create_app(dict(cfg), **kw)) as c:
        login(c)
        token = c.cookies.get("pcmm_session")
    with TestClient(create_app(dict(cfg), **kw)) as c:  # server dimulakan semula
        c.cookies.set("pcmm_session", token)
        assert c.get("/api/state").status_code == 200
        c.post("/api/logout")
        c.cookies.set("pcmm_session", token)
        assert c.get("/api/state").status_code == 401


def test_telegram_power_needs_confirmation(client):
    hub = client.app.state.hub
    sent = []

    class FakeBot:
        chat_id = "1"

        async def send(self, text, buttons=None):
            sent.append((text, buttons))

    hub.telegram = FakeBot()
    with agent(client, "PC15", "service") as svc:
        svc.receive_json()
        handlers = client.app.state.tg_handlers
        reply = client.portal.call(handlers["command"], "/tutup", "Cikgu")
        assert reply == "" and "SEMUA PC" in sent[-1][0]
        assert sent[-1][1][0][0][1] == "power:shutdown"
        text = client.portal.call(handlers["callback"], "power:shutdown", "Cikgu")
        assert "1 PC" in text
        assert recv_until(svc, "power")["action"] == "shutdown"
    hub.telegram = None


def test_policy_status_and_blocked_site(client):
    login(client)
    with agent(client, "PC16", "service") as svc, agent(client, "PC16", "ui") as ui:
        svc.receive_json()
        ui.receive_json()
        svc.send_json({"type": "policy_status", "full_access": False, "expected": 12,
                       "browsers": {"Chrome": {"blocked": 12, "installed": True}}, "error": None, "admin_user": True})
        ui.send_json({"type": "blocked_site", "name": "youtube", "title": "Lagu - YouTube - Google Chrome"})
        ui.send_json({"type": "log", "msg": "sync"})
        pc = [p for p in client.get("/api/state").json()["pcs"] if p["name"] == "PC16"][0]
        assert pc["policy_status"]["browsers"]["Chrome"]["blocked"] == 12 and pc["policy_status"]["admin_user"]
        kinds = [e["kind"] for e in client.get("/api/events?pc=PC16").json()]
        assert "blocked_site" in kinds


def test_pages_bust_browser_cache(client):
    r = client.get("/")
    assert r.headers["cache-control"] == "no-store"
    assert '/static/app.js?v=' in r.text and '/static/style.css?v=' in r.text
    assert '/static/style.css?v=' in client.get("/pasang").text
    assert client.get("/static/app.js").headers["cache-control"] == "no-cache"


def test_short_install_address(client):
    r = client.get("/p", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/pasang"
