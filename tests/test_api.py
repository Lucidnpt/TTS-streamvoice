"""Kiểm thử tích hợp qua HTTP/WebSocket ở chế độ --dry-run (không cần Piper hay loa)."""
import json

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import load_config

from .conftest import wait_until


@pytest.fixture
def client(config_file):
    with TestClient(create_app(dry_run=True, cfg=load_config(config_file))) as c:
        yield c


def login(c, pin="4321"):
    r = c.post("/api/login", json={"pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_everything_requires_auth(client):
    for method, path in [("get", "/api/settings"), ("post", "/api/stop"), ("get", "/api/history"),
                         ("get", "/api/stats"), ("get", "/api/status")]:
        assert getattr(client, method)(path).status_code == 401, path
    assert client.post("/api/speak", json={"text": "hi"}).status_code == 401
    assert client.post("/api/login", json={"pin": "0000"}).status_code == 401


def test_x_pin_still_works_for_automation(client):
    assert client.post("/api/speak", json={"text": "xin chào"}, headers={"X-Pin": "4321"}).status_code == 200
    assert client.post("/api/stop", headers={"X-Pin": "nope"}).status_code == 401


def test_bruteforce_is_locked_out(client):
    for _ in range(5):
        client.post("/api/login", json={"pin": "0000"})
    r = client.post("/api/login", json={"pin": "4321"})
    assert r.status_code == 429 and "Retry-After" in r.headers
    assert client.post("/api/stop", headers={"X-Pin": "4321"}).status_code == 429


def test_logout_revokes_token(client):
    h = login(client)
    assert client.get("/api/status", headers=h).status_code == 200
    client.post("/api/logout", headers=h)
    assert client.get("/api/status", headers=h).status_code == 401


def test_speak_is_recorded_in_history(client):
    h = login(client)
    assert client.post("/api/speak", headers=h, json={"text": "Xin chào."}).json()["ok"]
    assert client.post("/api/speak", headers=h, json={"text": "   "}).status_code == 400

    def done():
        items = client.get("/api/history", headers=h).json()["items"]
        return items and items[0]["status"] == "done"
    assert wait_until(done)
    item = client.get("/api/history", headers=h).json()["items"][0]
    assert (item["source"], item["text"]) == ("api", "Xin chào.") and item["start_ms"] >= 0
    stats = client.get("/api/stats", headers=h).json()
    assert stats["by_status"] == {"done": 1} and stats["start_ms"]["count"] == 1


def test_settings_roundtrip_and_validation(client, config_file):
    h = login(client)
    cur = client.get("/api/settings", headers=h).json()
    assert cur["phrases"][0]["text"] == "Xin chào" and "default" in cur["voice_presets"]
    body = {k: cur[k] for k in ("phrases", "stop_hotkey", "hotkeys_enabled", "overlay")}
    body["overlay"]["font_size"] = 60
    assert client.put("/api/settings", headers=h, json=body).status_code == 200
    assert json.loads(config_file.read_text(encoding="utf-8"))["overlay"]["font_size"] == 60
    body["stop_hotkey"] = body["phrases"][0]["hotkey"] = "ctrl+alt+9"
    r = client.put("/api/settings", headers=h, json=body)
    assert r.status_code == 400 and "trùng" in r.json()["detail"]
    body["overlay"]["font_family"] = "x;}body{display:none"
    assert client.put("/api/settings", headers=h, json=body).status_code == 422


def test_overlay_only_gets_display_events(client):
    h = login(client)
    token = h["Authorization"].split()[1]
    with client.websocket_connect("/ws/overlay") as ov, client.websocket_connect("/ws/control") as ctl:
        assert json.loads(ov.receive_text())["type"] == "overlay_style"
        ctl.send_text(json.dumps({"type": "auth", "token": token}))
        assert json.loads(ctl.receive_text())["type"] == "ready"
        ctl.send_text(json.dumps({"type": "speak", "text": "Chào."}))
        seen = set()
        while "caption" not in seen:
            seen.add(json.loads(ctl.receive_text())["type"])
        assert "status" in seen                                     # bảng điều khiển nhận trạng thái
        assert json.loads(ov.receive_text())["type"] == "caption"   # overlay: sự kiện đầu tiên là phụ đề


def test_ws_rejects_bad_token_and_old_pin_auth(client):
    for first in ({"type": "auth", "token": "nope"}, {"type": "auth", "pin": "4321"}):
        with client.websocket_connect("/ws/control") as ws:
            ws.send_text(json.dumps(first))
            assert json.loads(ws.receive_text())["type"] == "auth_failed"


def test_preview_with_invalid_voice(client):
    token = login(client)["Authorization"].split()[1]
    with client.websocket_connect("/ws/control") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": token}))
        ws.receive_text(), ws.receive_text()
        ws.send_text(json.dumps({"type": "speak", "text": "thử", "voice": {"preset": "robot"}}))
        assert json.loads(ws.receive_text()) == {"type": "error", "message": "Thông số giọng không hợp lệ."}
