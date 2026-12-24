from fastapi.testclient import TestClient

from server import app as appmod
from server.app import create_app
from server.config import hash_password
from server.wol import broadcast_targets, magic_packet, normalize_mac

CFG = {"dashboard_password_hash": hash_password("rahsia123"), "agent_token": "svc", "ui_token": "ui",
       "install_code": "123456"}


def make(tmp_path):
    cfg = dict(CFG, db_path=str(tmp_path / "t.db"))
    c = TestClient(create_app(cfg, enable_telegram=False, enable_network=False,
                              downloads_dir=tmp_path, app_dir=tmp_path))
    c.__enter__()
    c.post("/api/login", json={"password": "rahsia123"})
    return c


def connect(c, pc, macs):
    ws = c.websocket_connect(f"/ws/agent?token=svc&pc={pc}&role=service")
    ws.__enter__()
    ws.receive_json()
    ws.send_json({"type": "hello", "version": "dev", "macs": macs})
    ws.send_json({"type": "log", "msg": "sync"})
    return ws


def test_magic_packet():
    assert normalize_mac("00-1A-2B-3C-4D-5E") == "001a2b3c4d5e"
    assert normalize_mac("ff:ff:ff:ff:ff:ff") is None
    pkt = magic_packet("00:1a:2b:3c:4d:5e")
    assert len(pkt) == 102 and pkt[:6] == b"\xff" * 6 and pkt[6:12] == bytes.fromhex("001a2b3c4d5e")
    assert broadcast_targets(["192.168.110.37", None, "127.0.0.1"]) == ["255.255.255.255", "192.168.110.255"]


def test_offline_pc_remembered_and_woken(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(appmod, "send_wake", lambda macs, targets: sent.append((list(macs), list(targets))) or 1)
    c = make(tmp_path)
    ws = connect(c, "PC01", ["00-1A-2B-3C-4D-5E"])
    ws.__exit__(None, None, None)
    c.__exit__(None, None, None)
    # server dimulakan semula: PC offline masih diingati
    c2 = make(tmp_path)
    pcs = c2.get("/api/state").json()["pcs"]
    assert pcs[0]["name"] == "PC01" and pcs[0]["online"] is False
    # PC lain yang online membantu ulang siaran
    relay = connect(c2, "PC02", ["0a0b0c0d0e0f"])
    r = c2.post("/api/wake", json={"targets": ["PC01"]}).json()
    assert r["pcs"] == ["PC01"] and r["no_mac"] == []
    assert sent[-1][0] == ["001a2b3c4d5e"]
    msg = relay.receive_json()
    while msg["type"] != "wake":
        msg = relay.receive_json()
    assert msg["macs"] == ["001a2b3c4d5e"]
    relay.__exit__(None, None, None)
    c2.__exit__(None, None, None)


def test_wake_without_mac(tmp_path, monkeypatch):
    monkeypatch.setattr(appmod, "send_wake", lambda *a: 0)
    c = make(tmp_path)
    ws = connect(c, "PC03", [])
    r = c.post("/api/wake", json={"targets": "*"}).json()
    assert r["pcs"] == [] and r["no_mac"] == ["PC03"]
    ws.__exit__(None, None, None)
    c.__exit__(None, None, None)


def test_folders(tmp_path):
    c = make(tmp_path)
    for pc in ("PC01", "PC02", "PC03"):
        connect(c, pc, []).__exit__(None, None, None)
    g1 = c.post("/api/groups", json={"name": "Makmal Komputer 1"}).json()
    g2 = c.post("/api/groups", json={"name": "Makmal 2"}).json()
    assert c.post("/api/groups", json={"name": "  "}).status_code == 400
    c.post("/api/groups/move", json={"pcs": ["PC01", "PC02", "PCXX"], "group": g1["id"]})
    groups = c.get("/api/state").json()["groups"]
    assert groups[0]["pcs"] == ["PC01", "PC02"]  # PC tidak dikenali diabaikan
    # satu PC hanya dalam satu folder
    c.post("/api/groups/move", json={"pcs": ["PC02"], "group": g2["id"]})
    groups = {g["name"]: g["pcs"] for g in c.get("/api/state").json()["groups"]}
    assert groups == {"Makmal Komputer 1": ["PC01"], "Makmal 2": ["PC02"]}
    c.post("/api/groups/move", json={"pcs": ["PC01"], "group": None})
    assert c.get("/api/state").json()["groups"][0]["pcs"] == []
    assert c.post(f"/api/groups/{g2['id']}", json={"name": "Makmal B"}).json()["name"] == "Makmal B"
    c.post(f"/api/groups/{g1['id']}/delete")
    assert [g["name"] for g in c.get("/api/state").json()["groups"]] == ["Makmal B"]
    assert c.post("/api/groups/move", json={"pcs": ["PC01"], "group": "tiada"}).status_code == 404
    # lupakan PC: dikeluarkan dari folder juga
    c.post("/api/pc/PC02/forget")
    assert c.get("/api/state").json()["groups"][0]["pcs"] == []
    c.__exit__(None, None, None)
