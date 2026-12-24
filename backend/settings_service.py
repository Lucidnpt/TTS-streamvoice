"""Nghiệp vụ cài đặt: kiểm tra, chuẩn hóa, lưu xuống config.json rồi áp dụng cho engine và phím tắt.

Không phụ thuộc FastAPI: lỗi được báo bằng SettingsError, tầng API đổi thành HTTP 400.
Nhờ vậy logic này test được trực tiếp và dùng lại được ở nơi khác (vd. công cụ dòng lệnh).
"""
import copy
import threading
import unicodedata

from . import hotkeys as hk
from .config import (DEFAULT_ABBREVIATIONS, DEFAULT_OVERLAY, DEFAULT_PHRASES, DEFAULT_STOP_HOTKEY, DEFAULT_VOICE,
                     SETTINGS_KEYS, VOICE_PRESETS, merge, save_settings, voice_params)
from .schemas import Settings


class SettingsError(ValueError):
    """Cài đặt người dùng gửi lên không hợp lệ; thông báo đã viết sẵn để hiển thị."""


def clean_words(entries, tab):
    """Gộp khoảng trắng; báo lỗi nếu có từ trống hoặc trùng."""
    entries = [{k: " ".join(v.split()) for k, v in e.items()} for e in entries]
    seen = set()
    for e in entries:
        key = unicodedata.normalize("NFC", e["word"]).lower()
        if not key:
            raise SettingsError(f"Có dòng trong tab {tab} đang để trống từ.")
        if key in seen:
            raise SettingsError(f"Từ '{e['word']}' bị trùng trong tab {tab}.")
        seen.add(key)
    return entries


class SettingsService:
    def __init__(self, cfg, engine, hotkeys):
        self.cfg, self.engine, self.hotkeys = cfg, engine, hotkeys
        self._lock = threading.Lock()         # hai lần lưu cùng lúc không được ghi đè lẫn nhau

    def current(self):
        return {key: self.cfg[key] for key in SETTINGS_KEYS}

    @staticmethod
    def defaults():
        return {"phrases": DEFAULT_PHRASES, "stop_hotkey": DEFAULT_STOP_HOTKEY, "overlay": DEFAULT_OVERLAY,
                "english_words": True, "pronunciations": [], "abbreviations": DEFAULT_ABBREVIATIONS,
                "voice": DEFAULT_VOICE}

    def apply_runtime(self):
        """Đẩy cài đặt hiện tại vào engine và phím tắt. Trả danh sách cảnh báo phím tắt."""
        cfg = self.cfg
        self.engine.set_pronunciations(cfg["pronunciations"], cfg["english_words"], cfg["abbreviations"])
        self.engine.params = voice_params(cfg["voice"])
        return self.hotkeys.apply(cfg["phrases"], cfg["stop_hotkey"], cfg["hotkeys_enabled"])

    def update(self, data):
        """data: các trường cần đổi (Settings.model_dump(exclude_unset=True)); trường thiếu, kể cả trong
        overlay và voice, giữ nguyên. Trả danh sách cảnh báo; ném SettingsError nếu không hợp lệ."""
        with self._lock:
            changes = {k: v for k, v in data.items() if v is not None}
            full = merge(copy.deepcopy(self.current()), changes)
            data = self._normalize(Settings.model_validate(full).model_dump())
            save_settings(self.cfg["config_path"], data)
            self.cfg.update(data)
            return self.apply_runtime()

    def _normalize(self, data):
        for p in data["phrases"]:
            p["label"], p["text"] = p["label"].strip(), p["text"].strip()
            p["hotkey"] = hk.normalize_hotkey(p["hotkey"])
        data["stop_hotkey"] = hk.normalize_hotkey(data["stop_hotkey"])
        data["overlay"]["font_family"] = data["overlay"]["font_family"].strip()

        if any(not p["text"] for p in data["phrases"]):
            raise SettingsError("Có câu nói nhanh đang để trống nội dung.")
        seen = {}
        named = [(p["hotkey"], p["label"] or p["text"][:20]) for p in data["phrases"]]
        named.append((data["stop_hotkey"], "Dừng"))
        for key, who in named:
            if not key:
                continue
            err = hk.validate(key)
            if err:
                raise SettingsError(err)
            if key in seen:
                raise SettingsError(f"Phím '{key}' bị trùng giữa '{seen[key]}' và '{who}'.")
            seen[key] = who

        data["pronunciations"] = clean_words(data["pronunciations"], "Cách đọc")
        data["abbreviations"] = clean_words(data["abbreviations"], "Viết tắt")
        for a in data["abbreviations"]:
            if not a["full"]:
                raise SettingsError(f"Từ viết tắt '{a['word']}' chưa có nội dung đầy đủ.")
        if data["voice"].get("preset") not in VOICE_PRESETS:
            raise SettingsError("Kiểu giọng không hợp lệ.")
        return data
