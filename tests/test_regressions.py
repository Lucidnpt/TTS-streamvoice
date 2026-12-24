"""Chống tái phát các lỗi tìm thấy khi rà soát: mỗi test tương ứng một lỗi đã từng xảy ra."""
import importlib.util
import json
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import hotkeys as hk
from backend.app import create_app
from backend.audio_out import SoundDeviceSink
from backend.auth import AuthManager
from backend.config import DEFAULT_ABBREVIATIONS, check_model, load_config, save_settings
from backend.history import HistoryStore
from backend.pronounce import Abbreviations, Pronouncer
from backend.schemas import ConfigError
from backend.speaker import Speaker
from backend.spoken import expand_titles, replace_links
from backend.text_utils import split_segments
from backend.tts_engine import PiperEngine

from .conftest import SlowSink, TinyEngine, wait_until

ROOT = Path(__file__).resolve().parent.parent
PIN = {"X-Pin": "4321"}


def idle(sp):
    return wait_until(lambda: sp.status()["pending"] == 0)


# ---- Speaker ---------------------------------------------------------------------------
def test_unwritable_latency_log_does_not_kill_playback(tmp_path):
    log = tmp_path / "latency.csv"
    log.mkdir()                                        # mở để ghi sẽ lỗi, giống file đang mở trong Excel
    sp = Speaker(TinyEngine(), SlowSink(), lambda e: None, log_path=log)
    try:
        for text in ("một", "hai"):
            assert sp.submit(text)[0]
            assert idle(sp)
        assert len(sp.sink.played) == 2
    finally:
        sp.close()


def test_latency_log_is_still_written(tmp_path):
    log = tmp_path / "logs" / "latency.csv"
    sp = Speaker(TinyEngine(), SlowSink(), lambda e: None, log_path=log)
    try:
        sp.submit("một")
        assert idle(sp)
        assert len(log.read_text(encoding="utf-8").splitlines()) == 2
    finally:
        sp.close()


def test_silent_job_does_not_stay_queued_in_history(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.speaker.SILENT_CAPTION_S", 0)
    class Silent(TinyEngine):
        def synthesize(self, text, params=None):
            return np.zeros(0, dtype=np.float32)
    store = HistoryStore(str(tmp_path / "h.db"))
    sp = Speaker(Silent(), SlowSink(), lambda e: None, max_queue=30)
    sp.add_listener(store.on_job)
    try:
        for _ in range(20):
            assert sp.submit(":))")[0]
        assert idle(sp)
        assert wait_until(lambda: store.stats()["by_status"] == {"done": 20})
    finally:
        sp.close()
        store.close()


def test_stopped_job_counts_audio_already_played():
    store = HistoryStore(":memory:")
    sp = Speaker(TinyEngine(), SlowSink(), lambda e: None)
    sp.add_listener(store.on_job)
    try:
        sp.submit("a" * 130 + ". " + "b" * 130 + ". " + "c" * 130)       # mỗi đoạn dài khoảng 0,13 giây
        assert wait_until(lambda: len(sp.sink.played) == 1)
        time.sleep(0.03)
        sp.stop()
        row = store.recent()[0]
        assert row["status"] == "cancelled" and 0.13 <= row["audio_s"] < 0.39
    finally:
        sp.close()
        store.close()


# ---- thiết bị âm thanh -------------------------------------------------------------------
class PortAudioError(Exception):
    pass


@pytest.fixture
def fake_sd(monkeypatch):
    """sounddevice giả: `broken` = số luồng đầu tiên sẽ lỗi khi ghi."""
    state = types.SimpleNamespace(opened=0, broken=0, written=0, rescans=0)

    class Stream:
        latency = 0

        def __init__(self, **kw):
            state.opened += 1
            self.id = state.opened

        def start(self):
            pass

        def close(self):
            pass

        def write(self, block):
            if self.id <= state.broken:
                raise PortAudioError("device unavailable")
            state.written += len(block)

    def rescan():
        state.rescans += 1
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(
        OutputStream=Stream, PortAudioError=PortAudioError, _terminate=lambda: None, _initialize=rescan,
        query_devices=lambda *a: {"name": "x", "hostapi": 0}, query_hostapis=lambda *a: {"name": "MME"}))
    return state


def test_lost_device_is_reopened_without_losing_audio(fake_sd):
    sink = SoundDeviceSink(None)
    sink.prepare(8000)
    fake_sd.broken = 1
    assert sink.play(np.zeros(800, np.float32), 8000, lambda: False) is True
    assert (fake_sd.opened, fake_sd.rescans, fake_sd.written) == (2, 1, 800)


def test_device_back_later_works_again(fake_sd):
    sink = SoundDeviceSink(None)
    sink.prepare(8000)
    fake_sd.broken = 2                                 # mở lại lần đầu vẫn lỗi
    with pytest.raises(PortAudioError):
        sink.play(np.zeros(80, np.float32), 8000, lambda: False)
    assert sink.play(np.zeros(80, np.float32), 8000, lambda: False) is True


# ---- phím tắt ------------------------------------------------------------------------------
class FakeKeyboard:
    def __init__(self):
        self.hotkeys, self.hooks = {}, []

    def parse_hotkey(self, hotkey):
        return (tuple((ord(part[0]),) for part in hotkey.split("+")),)

    def add_hotkey(self, hotkey, fn, args=()):
        self.hotkeys[hotkey] = lambda: fn(*args)

    def hook(self, fn):
        self.hooks.append(fn)
        return lambda: self.hooks.remove(fn)

    def unhook_all_hotkeys(self):
        self.hotkeys.clear()

    def release(self, key):
        for fn in list(self.hooks):
            fn(types.SimpleNamespace(event_type="up", scan_code=ord(key)))


def test_holding_a_hotkey_speaks_once(monkeypatch):
    kb = FakeKeyboard()
    monkeypatch.setattr(hk, "keyboard", kb)
    said = []
    speaker = types.SimpleNamespace(submit=lambda *a: said.append(a[0]), stop=lambda: None)
    manager = hk.HotkeyManager(speaker)
    phrases = [{"text": "chào", "hotkey": "ctrl+alt+1"}]
    assert manager.apply(phrases, "ctrl+alt+s", True) == []
    press = kb.hotkeys["ctrl+alt+1"]
    for _ in range(6):
        press()
    assert said == ["chào"]
    kb.release("1")
    press()
    assert said == ["chào"] * 2                        # nhả ra rồi bấm lại ngay vẫn nhận
    manager.apply(phrases, "", True)
    assert len(kb.hooks) == 1                          # áp dụng lại không để sót hook cũ
    manager.clear()
    assert kb.hooks == []


def test_hotkey_modifier_order_is_canonical():
    assert hk.normalize_hotkey("Alt + Ctrl + 1") == hk.normalize_hotkey("control+alt+1") == "ctrl+alt+1"
    assert hk.normalize_hotkey("ctrl+k, ctrl+b") == "ctrl+k, ctrl+b"


# ---- cấu hình ----------------------------------------------------------------------------
def test_config_values_are_coerced(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"port": "8765", "log_latency": "false", "max_chars": "400", "my_key": 1}', encoding="utf-8")
    cfg = load_config(p)
    assert (cfg["port"], cfg["log_latency"], cfg["max_chars"], cfg["my_key"]) == (8765, False, 400, 1)


def test_config_with_bom_loads_and_saves(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"port": 9000}', encoding="utf-8-sig")
    assert load_config(p)["port"] == 9000
    save_settings(p, {"stop_hotkey": "f9"})
    assert json.loads(p.read_text(encoding="utf-8")) == {"port": 9000, "stop_hotkey": "f9"}


def test_config_in_other_encoding_has_readable_error(tmp_path):
    p = tmp_path / "c.json"
    p.write_bytes('{"pin": "caféé"}'.encode("cp1252"))
    with pytest.raises(ConfigError, match="UTF-8"):
        load_config(p)


def test_missing_voice_file_has_readable_error(tmp_path):
    model = tmp_path / "v.onnx"
    model.touch()
    with pytest.raises(ConfigError, match="v.onnx.json"):
        check_model({"model_path": str(model)})
    (tmp_path / "v.onnx.json").touch()
    check_model({"model_path": str(model)})


def test_example_config_is_valid():
    cfg = load_config(ROOT / "config.example.json")
    assert cfg["pin"] != "1234" and len(cfg["pin"]) == 6 and not cfg["phone_access"]


def test_requirements_are_ascii():
    for name in ("requirements.txt", "requirements-dev.txt"):
        (ROOT / name).read_bytes().decode("ascii")     # pip cũ trên Windows đọc file theo mã hóa của máy


# ---- phiên -------------------------------------------------------------------------------
def test_session_is_extended_while_used(monkeypatch):
    now = [0.0]
    monkeypatch.setattr("backend.auth.time", types.SimpleNamespace(monotonic=lambda: now[0]))
    auth = AuthManager(lambda: "9999", ttl_s=100)
    token = auth.login("9999")
    for _ in range(5):
        now[0] += 90
        assert auth.valid(token)
    now[0] += 101
    assert not auth.valid(token)


# ---- API ---------------------------------------------------------------------------------
@pytest.fixture
def client(config_file):
    with TestClient(create_app(dry_run=True, cfg=load_config(config_file))) as c:
        yield c


def test_partial_settings_keep_everything_else(client):
    before = client.get("/api/settings", headers=PIN).json()
    r = client.put("/api/settings", headers=PIN, json={"voice": {"preset": "slow"}, "overlay": {"font_size": 60}})
    assert r.status_code == 200
    after = client.get("/api/settings", headers=PIN).json()
    assert after["voice"] == {**before["voice"], "preset": "slow"}
    assert after["overlay"] == {**before["overlay"], "font_size": 60}
    for key in ("phrases", "stop_hotkey", "hotkeys_enabled", "abbreviations"):
        assert after[key] == before[key]
    client.put("/api/settings", headers=PIN, json={"phrases": []})             # gửi rỗng rõ ràng thì vẫn xóa được
    assert client.get("/api/settings", headers=PIN).json()["phrases"] == []


def test_rejected_settings_change_nothing(client):
    before = client.get("/api/settings", headers=PIN).json()
    bad = {"phrases": [{"text": "a", "hotkey": "alt+ctrl+1"}], "stop_hotkey": "ctrl+alt+1"}
    assert client.put("/api/settings", headers=PIN, json=bad).status_code == 400
    assert client.get("/api/settings", headers=PIN).json() == before


@pytest.mark.parametrize("first", ["[1]", "1", '{"type": "auth", "token": ["x"]}'])
def test_ws_rejects_odd_first_message(client, first):
    with client.websocket_connect("/ws/control") as ws:
        ws.send_text(first)
        assert json.loads(ws.receive_text())["type"] == "auth_failed"


def test_ws_ignores_non_object_and_returns_rejected_draft(client):
    token = client.post("/api/login", json={"pin": "4321"}).json()["token"]
    with client.websocket_connect("/ws/control") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": token}))
        ws.receive_text(), ws.receive_text()
        ws.send_text("[1]")
        for _ in range(12):                            # hơn sức chứa: hàng đợi chắc chắn đầy
            ws.send_text(json.dumps({"type": "speak", "text": "câu dài " * 20, "draft": True}))
        while True:
            msg = json.loads(ws.receive_text())
            if msg["type"] == "error":
                break
        assert msg["draft"] == "câu dài " * 20
        ws.send_text(json.dumps({"type": "stop"}))


def test_clear_history(client):
    assert client.delete("/api/history").status_code == 401
    client.post("/api/speak", headers=PIN, json={"text": "a"})
    assert wait_until(lambda: client.get("/api/history", headers=PIN).json()["items"][0]["status"] == "done")
    assert client.delete("/api/history", headers=PIN).json()["deleted"] == 1
    assert client.get("/api/history", headers=PIN).json()["items"] == []


def test_history_retention(tmp_path):
    path = str(tmp_path / "h.db")
    store = HistoryStore(path)
    for i, age in enumerate((40, 1)):
        store.on_job("queued", {"id": i, "source": "api", "text": str(age)})
        store._db.execute("UPDATE speech SET ts=? WHERE text=?", (time.time() - age * 86400, str(age)))
    store._db.commit()
    store.close()
    for days, left in ((None, ["1", "40"]), (30, ["1"])):
        store = HistoryStore(path, days)
        assert [r["text"] for r in store.recent()] == left
        store.close()


# ---- cách đọc tiếng Việt -------------------------------------------------------------------
def vi_engine():
    engine = PiperEngine.__new__(PiperEngine)          # chỉ cần phần xử lý văn bản, không nạp model
    engine.abbreviations, engine.pronouncer = Abbreviations(DEFAULT_ABBREVIATIONS), Pronouncer()
    return engine


@pytest.mark.parametrize("text, spoken", [
    ("xem tại https://youtube.com/@abc nhé", "xem tại đường linh nhé."),
    ("vào www.abc.vn/ib, rồi bấm", "vào đường linh, rồi bấm."),
    ("TP. Hồ Chí Minh đẹp", "thành phố Hồ Chí Minh đẹp."),
])
def test_spoken_text(text, spoken):
    assert vi_engine().spoken_text(text) == spoken


def test_ace_is_not_an_abbreviation():
    assert "anh chị em" not in Abbreviations(DEFAULT_ABBREVIATIONS).apply("bắn được ace rồi")


def test_replace_links():
    assert replace_links("(https://a.b/c?x=1).", "link") == "(link)."
    assert replace_links("youtube.com/@abc hay lắm", "link") == "link hay lắm"
    for text in ("vào shopee.vn mua", "24/7", "1/2", "bản 1.2", "TP.HCM/Hà Nội"):
        assert replace_links(text, "link") == text


@pytest.mark.parametrize("text, spoken", [
    ("ở TP.HCM", "ở thành phố Hồ Chí Minh"), ("TP HCM", "thành phố Hồ Chí Minh"),
    ("TS. Nam", "tiến sĩ Nam"), ("Q. 1, P.5", "quận 1, phường 5"), ("https. abc", "https. abc"),
])
def test_expand_titles(text, spoken):
    assert expand_titles(text) == spoken


def test_titles_do_not_split_sentences():
    assert split_segments("Mình ở TP. Hồ Chí Minh. Còn bạn?") == ["Mình ở TP. Hồ Chí Minh.", "Còn bạn?"]
    assert split_segments("Nhà ở Q. 1 nhé.") == ["Nhà ở Q. 1 nhé."]
    assert split_segments("Đạt top 1. Chơi tiếp.") == ["Đạt top 1.", "Chơi tiếp."]


def test_long_link_is_not_cut():
    link = "https://a.vn/" + "x" * 200
    assert split_segments(f"Xem {link} nhé") == ["Xem", link, "nhé"]


# ---- tools ---------------------------------------------------------------------------------
def test_adjust_voice_refuses_to_mix_settings(tmp_path, monkeypatch):
    if importlib.util.find_spec("soundfile") is None:
        monkeypatch.setitem(sys.modules, "soundfile", types.ModuleType("soundfile"))
    spec = importlib.util.spec_from_file_location("adjust_voice", ROOT / "tools" / "adjust_voice.py")
    av = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(av)
    out = tmp_path / "macro-output"
    out.mkdir()
    (tmp_path / "1.wav").touch()
    (out / "1.wav").touch()
    old = json.dumps(av.settings_of(av.make_params(pitch=1.0)))
    (out / av.SETTINGS_FILE).write_text(old, encoding="utf-8")
    with pytest.raises(av.SettingsMismatch):
        av.run_batch(tmp_path, av.make_params(pitch=2.0), log=lambda m: None)
    assert (out / av.SETTINGS_FILE).read_text(encoding="utf-8") == old
    av.check_settings(out, [tmp_path / "1.wav"], json.loads(old))              # cùng thông số: chạy tiếp được
