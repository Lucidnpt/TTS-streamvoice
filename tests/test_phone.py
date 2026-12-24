"""PIN tự sinh, thư mục dữ liệu, và điều khiển từ điện thoại (công tắc, chọn mạng, QR, đổi PIN)."""
import asyncio
import json
import socket
import sqlite3
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import config, lan
from backend.app import create_app
from backend.config import init_config, load_config
from backend.schemas import ConfigError

from .conftest import wait_until

PC = ("127.0.0.1", 50000)
PHONE = ("192.168.1.50", 50000)
# 127.0.0.2 là địa chỉ thật, bind được trên cả Windows lẫn Linux: đóng vai IP Wi-Fi.
WIFI = {"name": "Wi-Fi", "ip": "127.0.0.2", "recommended": True}
VPN = {"name": "Radmin VPN", "ip": "127.0.0.3", "recommended": False}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.2", 0))
        return s.getsockname()[1]


def reachable(ip, port):
    try:
        with urllib.request.urlopen(f"http://{ip}:{port}/control", timeout=2) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def token_of(c, pin="4321"):
    r = c.post("/api/login", json={"pin": pin})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def bearer(token):
    return {"Authorization": "Bearer " + token}


@pytest.fixture
def nets():
    return [dict(WIFI), dict(VPN)]


@pytest.fixture
def cfg(config_file):
    c = load_config(config_file)
    c["port"] = free_port()
    return c


@pytest.fixture
def pc(cfg, nets):
    with TestClient(create_app(dry_run=True, cfg=cfg, networks=lambda: nets), client=PC) as c:
        c.headers.update(bearer(token_of(c)))
        yield c


# ---- lần chạy đầu ----------------------------------------------------------------------------
@pytest.fixture
def dirs(tmp_path, monkeypatch):
    """ROOT (chương trình) và DATA_DIR (dữ liệu) giả."""
    root, data = tmp_path / "app", tmp_path / "home" / "StreamVoice"
    root.mkdir()
    monkeypatch.setattr(config, "ROOT", root)
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "CONFIG_PATH", data / "config.json")
    return root, data


def test_first_run_creates_config_with_random_pin(dirs):
    root, data = dirs
    (root / "config.example.json").write_text('{"pin": null, "max_chars": 123}', encoding="utf-8")
    init_config()
    saved = json.loads((data / "config.json").read_text(encoding="utf-8"))
    assert len(saved["pin"]) == 6 and saved["pin"].isdigit() and saved["max_chars"] == 123
    init_config()                                                       # lần sau giữ nguyên PIN
    cfg = load_config()
    assert cfg["pin"] == saved["pin"] and not cfg["phone_access"]
    assert cfg["history_path"] == str(data / "data/history.db")


def test_pins_differ_between_machines():
    assert len({config.new_pin() for _ in range(50)}) > 40


def test_config_without_pin_gets_one_and_keeps_the_rest(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"max_chars": 99, "la": 1}', encoding="utf-8")
    init_config(p)
    saved = json.loads(p.read_text(encoding="utf-8"))
    assert saved["max_chars"] == 99 and saved["la"] == 1 and len(saved["pin"]) == 6


def test_broken_config_is_reported_not_overwritten(tmp_path):
    p = tmp_path / "c.json"
    p.write_text("{hỏng", encoding="utf-8")
    init_config(p)
    assert p.read_text(encoding="utf-8") == "{hỏng"
    with pytest.raises(ConfigError):
        load_config(p)


def test_old_data_is_copied_once_and_kept(dirs):
    root, data = dirs
    (root / "data").mkdir()
    (root / "logs").mkdir()
    (root / "config.json").write_text('{"pin": "9876", "max_chars": 50}', encoding="utf-8")
    (root / "logs/latency.csv").write_text("cu", encoding="utf-8")
    db = sqlite3.connect(root / "data/history.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE t (x)")
    db.execute("INSERT INTO t VALUES (7)")
    db.commit()                                                         # còn mở: dữ liệu nằm trong -wal
    init_config()
    db.close()
    copy = sqlite3.connect(data / "data/history.db")
    assert copy.execute("SELECT x FROM t").fetchone() == (7,)
    copy.close()
    assert load_config()["pin"] == "9876" and (data / "logs/latency.csv").read_text() == "cu"
    assert (root / "config.json").exists() and (root / "data/history.db").exists()

    config.save_values(data / "config.json", {"max_chars": 77})
    init_config()
    assert load_config()["max_chars"] == 77                             # không chép đè lần sau


def test_data_dir_follows_platform(monkeypatch, tmp_path):
    monkeypatch.setenv("STREAMVOICE_HOME", str(tmp_path))
    assert config.data_dir() == tmp_path.resolve()
    monkeypatch.delenv("STREAMVOICE_HOME")
    monkeypatch.setattr(config.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert config.data_dir() == tmp_path / "Roaming" / "StreamVoice"


# ---- chọn mạng -------------------------------------------------------------------------------
def test_network_listing_marks_vpn(monkeypatch):
    import types

    import psutil
    addr = lambda ip: [types.SimpleNamespace(family=socket.AF_INET, address=ip)]  # noqa: E731
    monkeypatch.setattr(psutil, "net_if_addrs", lambda: {
        "Radmin VPN": addr("26.180.45.19"), "ZeroTier One [a5]": addr("10.169.141.29"), "Ethernet": addr("10.0.0.5"),
        "Wi-Fi": addr("192.168.39.102"), "Tắt": addr("192.168.5.5"), "Lo": addr("127.0.0.1"), "Rút dây": addr("169.254.1.1")})
    monkeypatch.setattr(psutil, "net_if_stats", lambda: {"Tắt": types.SimpleNamespace(isup=False)})
    found = lan.list_networks()
    assert [n["name"] for n in found] == ["Wi-Fi", "Ethernet", "Radmin VPN", "ZeroTier One [a5]"]
    assert [n["recommended"] for n in found] == [True, True, False, False]


def test_real_network_listing_works():
    for n in lan.list_networks():
        assert set(n) == {"name", "ip", "recommended"}


def test_vpn_is_never_picked_automatically():
    assert lan.choose([VPN, WIFI]) == WIFI
    assert lan.choose([VPN]) is None
    assert lan.choose([WIFI, VPN], "Radmin VPN") == VPN                 # người dùng tự chọn thì được
    assert lan.choose([WIFI], "Radmin VPN") == WIFI                     # card đã chọn không còn


# ---- công tắc --------------------------------------------------------------------------------
def test_switch_opens_and_closes_lan_port(pc, cfg):
    port = cfg["port"]
    off = pc.get("/api/phone").json()
    assert not off["enabled"] and off["url"] is None and off["qr"] is None
    assert not reachable("127.0.0.2", port)

    on = pc.put("/api/phone", json={"enabled": True}).json()
    assert on["url"] == f"http://127.0.0.2:{port}/control" and on["error"] == ""
    assert on["qr"].startswith("data:image/svg+xml") and on["pin"] == "4321"
    assert reachable("127.0.0.2", port) and not reachable("127.0.0.3", port)
    assert load_config(cfg["config_path"])["phone_access"] is True      # nhớ cho lần chạy sau

    assert pc.put("/api/phone", json={"enabled": False}).json()["url"] is None
    assert not reachable("127.0.0.2", port)
    assert pc.put("/api/phone", json={"enabled": True}).json()["url"]   # bật lại ngay được
    assert reachable("127.0.0.2", port)


def test_enabled_at_startup_and_port_closed_on_exit(cfg, nets):
    cfg["phone_access"] = True
    with TestClient(create_app(dry_run=True, cfg=cfg, networks=lambda: nets), client=PC):
        assert reachable("127.0.0.2", cfg["port"])
    assert not reachable("127.0.0.2", cfg["port"])


def test_follows_new_address(cfg, nets, monkeypatch):
    monkeypatch.setattr(lan, "WATCH_S", 0.05)
    cfg["phone_access"] = True
    with TestClient(create_app(dry_run=True, cfg=cfg, networks=lambda: nets), client=PC):
        assert reachable("127.0.0.2", cfg["port"])
        nets[0]["ip"] = "127.0.0.4"                                     # đổi Wi-Fi
        assert wait_until(lambda: reachable("127.0.0.4", cfg["port"]), 5)
        assert not reachable("127.0.0.2", cfg["port"])


def test_choosing_network(pc, cfg):
    pc.put("/api/phone", json={"enabled": True})
    r = pc.put("/api/phone", json={"adapter": "Radmin VPN"}).json()
    assert r["enabled"] and "127.0.0.3" in r["url"] and r["adapter"] == "Radmin VPN"
    assert "127.0.0.2" in pc.put("/api/phone", json={"adapter": None}).json()["url"]


def test_no_network_or_busy_port_is_reported_and_app_survives(pc, cfg, nets):
    saved, nets[:] = list(nets), [dict(VPN)]
    r = pc.put("/api/phone", json={"enabled": True}).json()
    assert r["url"] is None and "Wi-Fi" in r["error"]
    nets[:] = saved
    with socket.socket() as busy:
        busy.bind(("127.0.0.2", cfg["port"]))
        busy.listen()
        r = pc.put("/api/phone", json={"enabled": True}).json()
        assert r["url"] is None and str(cfg["port"]) in r["error"]
    assert pc.get("/api/status").status_code == 200
    assert pc.put("/api/phone", json={"enabled": True}).json()["error"] == ""


def test_manual_host_disables_switch(cfg, nets):
    cfg["host"] = "0.0.0.0"
    with TestClient(create_app(dry_run=True, cfg=cfg, networks=lambda: nets), client=PC) as c:
        r = c.get("/api/phone", headers=bearer(token_of(c))).json()
        assert r["fixed"] and r["enabled"] and "127.0.0.2" in r["url"]
        assert not reachable("127.0.0.2", cfg["port"])                  # không mở thêm cổng thứ hai


# ---- quyền -----------------------------------------------------------------------------------
def test_phone_cannot_see_or_change_phone_settings(cfg, nets):
    with TestClient(create_app(dry_run=True, cfg=cfg, networks=lambda: nets), client=PHONE) as phone:
        h = bearer(token_of(phone))
        assert phone.get("/api/settings", headers=h).status_code == 200
        for r in (phone.get("/api/phone", headers=h), phone.put("/api/phone", headers=h, json={"enabled": True}),
                  phone.post("/api/phone/pin", headers=h)):
            assert r.status_code == 403 and "4321" not in r.text
        with phone.websocket_connect("/ws/control") as ws:
            ws.send_json({"type": "auth", "token": h["Authorization"][7:]})
            assert ws.receive_json()["local"] is False
    assert cfg["pin"] == "4321" and not cfg["phone_access"]


def test_phone_settings_need_login(cfg, nets):
    with TestClient(create_app(dry_run=True, cfg=cfg, networks=lambda: nets), client=PC) as c:
        assert c.get("/api/phone").status_code == 401
        assert c.post("/api/phone/pin").status_code == 401


def test_change_pin_logs_out_other_devices(pc, cfg):
    phone_token = token_of(pc)
    with pc.websocket_connect("/ws/control") as mine, pc.websocket_connect("/ws/control") as phone:
        mine.send_json({"type": "auth", "token": pc.headers["Authorization"][7:]})
        phone.send_json({"type": "auth", "token": phone_token})
        for ws in (mine, phone):
            assert ws.receive_json()["type"] == "ready" and ws.receive_json()["type"] == "status"
        r = pc.post("/api/phone/pin").json()
        assert r["pin"] != "4321" and len(r["pin"]) == 6
        assert phone.receive_json()["type"] == "auth_failed"            # bị ngắt ngay, không đợi bấm gì
        with pytest.raises(WebSocketDisconnect):
            phone.receive_json()
        mine.send_json({"type": "speak", "text": ""})
        assert mine.receive_json()["type"] == "error"                   # máy tính vẫn dùng được
    assert pc.get("/api/status", headers=bearer(phone_token)).status_code == 401
    assert pc.post("/api/login", json={"pin": "4321"}).status_code == 401
    token_of(pc, r["pin"])
    assert load_config(cfg["config_path"])["pin"] == r["pin"]


@pytest.mark.parametrize("at_startup", [False, True])
def test_shared_default_pin_never_reaches_lan(cfg, nets, at_startup):
    cfg["pin"], cfg["phone_access"] = "1234", at_startup
    with TestClient(create_app(dry_run=True, cfg=cfg, networks=lambda: nets), client=PC) as c:
        if not at_startup:
            c.put("/api/phone", headers=bearer(token_of(c, "1234")), json={"enabled": True})
        assert cfg["pin"] != "1234" and reachable("127.0.0.2", cfg["port"])
        assert c.post("/api/login", json={"pin": "1234"}).status_code == 401


def test_settings_and_phone_saves_do_not_overwrite_each_other(pc, cfg):
    pc.put("/api/phone", json={"enabled": True})
    pc.put("/api/settings", json={"stop_hotkey": "f9"})
    pin = pc.post("/api/phone/pin").json()["pin"]
    saved = load_config(cfg["config_path"])
    assert (saved["phone_access"], saved["stop_hotkey"], saved["pin"]) == (True, "f9", pin)


def test_listener_stop_without_start():
    asyncio.run(lan.LanListener(None, 1).stop())
