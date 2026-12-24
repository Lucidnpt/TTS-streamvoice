"""Cấu hình, xác thực và nghiệp vụ cài đặt."""
import json

import pytest

from backend.auth import AuthManager, LockedOut
from backend.config import DEFAULTS, load_config
from backend.history import HistoryStore, summarize
from backend.schemas import ConfigError, Settings
from backend.settings_service import SettingsError, SettingsService

from .conftest import TinyEngine


# ---- config ----------------------------------------------------------------------------
def write(tmp_path, data):
    p = tmp_path / "config.json"
    p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return p


def test_missing_file_uses_defaults(tmp_path):
    cfg = load_config(tmp_path / "nope.json")
    assert cfg["port"] == DEFAULTS["port"] and cfg["voice"]["preset"] == "default"


def test_nested_keys_are_merged(tmp_path):
    cfg = load_config(write(tmp_path, {"overlay": {"font_size": 60}, "voice": {"preset": "slow"}}))
    assert cfg["overlay"]["font_size"] == 60 and cfg["overlay"]["color"] == "#ffffff"
    assert cfg["voice"]["preset"] == "slow" and cfg["voice"]["custom"]["pause_ms"] == 200


@pytest.mark.parametrize("bad, field", [
    ({"port": 99999}, "port"),
    ({"max_queue": 0}, "max_queue"),
    ({"pin": "12"}, "pin"),
    ({"overlay": {"color": "red"}}, "overlay.color"),
    ({"voice": {"preset": "robot"}}, "voice.preset"),
])
def test_invalid_config_has_readable_error(tmp_path, bad, field):
    with pytest.raises(ConfigError, match=field):
        load_config(write(tmp_path, bad))


def test_broken_json(tmp_path):
    with pytest.raises(ConfigError, match="JSON"):
        load_config(write(tmp_path, "{oops"))


# ---- auth ------------------------------------------------------------------------------
def test_login_and_token():
    auth = AuthManager(lambda: "9999")
    assert auth.login("0000") is None
    token = auth.login("9999")
    assert auth.valid(token) and not auth.valid("") and not auth.valid("x")
    auth.logout(token)
    assert not auth.valid(token)


def test_lockout_per_client():
    auth = AuthManager(lambda: "9999", max_fails=3, lock_s=60)
    for _ in range(3):
        assert auth.check_pin("0000", "1.2.3.4") is False
    with pytest.raises(LockedOut):
        auth.check_pin("9999", "1.2.3.4")            # đúng PIN vẫn bị khóa
    assert auth.check_pin("9999", "5.6.7.8")         # máy khác không bị ảnh hưởng


def test_token_expires_and_pin_change_applies():
    pin = {"v": "9999"}
    auth = AuthManager(lambda: pin["v"], ttl_s=-1)
    assert not auth.valid(auth.login("9999"))
    pin["v"] = "8888"
    assert auth.login("9999") is None


# ---- settings service ------------------------------------------------------------------
class FakeHotkeys:
    available = True

    def __init__(self):
        self.applied = None

    def apply(self, phrases, stop, enabled):
        self.applied = (phrases, stop, enabled)
        return []


def service(tmp_path):
    cfg = load_config(write(tmp_path, {"pin": "4321"}))
    return SettingsService(cfg, TinyEngine(), FakeHotkeys()), cfg


def body(**kw):
    return Settings(**{"phrases": [{"label": "A", "text": "a", "hotkey": "Ctrl + Alt + 1"}],
                       "stop_hotkey": "ctrl+alt+s", **kw}).model_dump()


def test_update_saves_and_applies(tmp_path):
    svc, cfg = service(tmp_path)
    svc.update(body(voice={"preset": "slow"}, abbreviations=[{"word": " mn ", "full": "mọi  người"}]))
    saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert saved["pin"] == "4321"                                   # khóa khác giữ nguyên
    assert saved["phrases"][0]["hotkey"] == "ctrl+alt+1"
    assert saved["abbreviations"] == [{"word": "mn", "full": "mọi người"}]
    assert svc.engine.params["speed"] == 0.72                       # kiểu giọng "slow" đã áp dụng
    assert svc.hotkeys.applied[1] == "ctrl+alt+s"


def test_update_keeps_fields_not_sent(tmp_path):
    svc, cfg = service(tmp_path)
    before = cfg["abbreviations"]
    svc.update(body())
    assert cfg["abbreviations"] == before


@pytest.mark.parametrize("kw, msg", [
    ({"stop_hotkey": "ctrl+alt+1"}, "trùng"),
    ({"pronunciations": [{"word": "Skill", "reading": ""}, {"word": "skill", "reading": "x"}]}, "trùng"),
    ({"abbreviations": [{"word": "mn", "full": ""}]}, "chưa có nội dung"),
])
def test_update_rejects_invalid(tmp_path, kw, msg):
    svc, _ = service(tmp_path)
    with pytest.raises(SettingsError, match=msg):
        svc.update(body(**kw))


def test_summarize():
    assert summarize([]) == {"count": 0, "avg": None, "p50": None, "p95": None, "max": None}
    s = summarize(list(range(1, 101)))
    assert (s["count"], s["p50"], s["max"]) == (100, 51, 100)


def test_history_marks_unfinished_as_cancelled_on_restart(tmp_path):
    path = str(tmp_path / "h.db")
    h = HistoryStore(path)
    h.on_job("queued", {"id": 1, "source": "api", "text": "x"})
    h.close()
    h = HistoryStore(path)
    assert h.recent()[0]["status"] == "cancelled"
    h.close()
