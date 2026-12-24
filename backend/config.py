"""Đọc/ghi config.json; khóa nào thiếu thì dùng giá trị mặc định."""
import copy
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"

DEFAULT_PHRASES = [
    {"label": "Thanks!", "text": "Thank you so much for the follow!", "hotkey": "ctrl+alt+1"},
    {"label": "Welcome", "text": "Welcome to the stream, everyone.", "hotkey": "ctrl+alt+2"},
    {"label": "One sec", "text": "Give me one second, I will be right back.", "hotkey": "ctrl+alt+3"},
    {"label": "Good game", "text": "Good game, well played everyone.", "hotkey": "ctrl+alt+4"},
]
DEFAULT_STOP_HOTKEY = "ctrl+alt+s"

DEFAULT_OVERLAY = {
    "font_size": 44,
    "font_family": "Segoe UI",
    "color": "#ffffff",
    "outline_color": "#000000",
    "position": "bottom",         # "bottom" | "top"
}

DEFAULT_ABBREVIATIONS = [{"word": w, "full": f} for w, f in (
    ("ko", "không"), ("đc", "được"), ("dc", "được"), ("mn", "mọi người"), ("mng", "mọi người"),
    ("ae", "anh em"), ("ace", "anh chị em"), ("mk", "mình"), ("cx", "cũng"), ("vs", "với"),
    ("trc", "trước"), ("ntn", "như thế nào"), ("nma", "nhưng mà"), ("hnay", "hôm nay"),
    ("tks", "cảm ơn"), ("sn", "sinh nhật"), ("kb", "kết bạn"), ("ib", "inbox"),
)]

# Thông số giọng: speed (>1 nhanh hơn), noise_scale (biến thiên của giọng), noise_w (biến thiên của nhịp đọc),
# pause_ms (nghỉ giữa các câu), loudness (độ lớn trung bình, dBFS).
VOICE_PRESETS = {
    "default": {"speed": 1.0, "noise_scale": 0.667, "noise_w": 0.8, "pause_ms": 200, "loudness": -16.0},
    "stable": {"speed": 1.0, "noise_scale": 0.25, "noise_w": 0.35, "pause_ms": 200, "loudness": -16.0},
    "slow": {"speed": 0.72, "noise_scale": 0.25, "noise_w": 0.35, "pause_ms": 350, "loudness": -16.0},
    "expressive": {"speed": 1.0, "noise_scale": 0.8, "noise_w": 1.0, "pause_ms": 200, "loudness": -16.0},
}
DEFAULT_VOICE = {"preset": "default", "fine_tune": False, "custom": VOICE_PRESETS["default"]}


def voice_params(voice):
    """Thông số đang có hiệu lực: tự chỉnh nếu bật fine_tune, không thì theo kiểu giọng đã chọn."""
    base = VOICE_PRESETS.get(voice.get("preset"), VOICE_PRESETS["default"])
    return {**base, **(voice.get("custom") or {})} if voice.get("fine_tune") else dict(base)


DEFAULTS = {
    "host": "127.0.0.1",          # đổi thành "0.0.0.0" nếu muốn mở control panel từ điện thoại
    "port": 8765,
    "pin": "1234",                # ĐỔI mã này nếu mở ra mạng LAN
    "model_path": "voices/en_US-lessac-medium.onnx",
    "output_device": "CABLE Input",   # số thứ tự, một phần tên thiết bị, hoặc null = loa mặc định
    "speed": 1.0,                 # >1 nói nhanh hơn
    "max_chars": 400,             # giới hạn độ dài một lần nói
    "max_queue": 5,               # số lệnh tối đa xếp hàng chờ
    "log_latency": True,          # ghi logs/latency.csv để làm số liệu cho báo cáo
    "phrases": DEFAULT_PHRASES,
    "stop_hotkey": DEFAULT_STOP_HOTKEY,
    "hotkeys_enabled": True,
    "overlay": DEFAULT_OVERLAY,
    "english_words": True,        # giọng tiếng Việt: Việt hóa từ tiếng Anh
    "pronunciations": [],         # từ điển: [{"word": "...", "reading": "..."}], reading trống = cách đọc mặc định
    "abbreviations": DEFAULT_ABBREVIATIONS,   # từ viết tắt: [{"word": "mn", "full": "mọi người"}]
    "voice": DEFAULT_VOICE,       # kiểu giọng và thông số tự chỉnh
}

# Các khóa người dùng chỉnh được từ giao diện cài đặt.
SETTINGS_KEYS = ("phrases", "stop_hotkey", "hotkeys_enabled", "overlay", "english_words", "pronunciations",
                 "abbreviations", "voice")


def load_config(path=None):
    path = Path(path) if path else CONFIG_PATH
    cfg = copy.deepcopy(DEFAULTS)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        overlay = data.pop("overlay", None)
        cfg.update(data)
        if isinstance(overlay, dict):
            cfg["overlay"].update(overlay)
    cfg["config_path"] = str(path)
    model = Path(cfg["model_path"])
    if not model.is_absolute():
        cfg["model_path"] = str(ROOT / model)
    return cfg


def save_settings(path, updates):
    """Ghi các khóa cài đặt vào file JSON gốc, giữ nguyên mọi khóa khác (vd. model_path tương đối)."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for key in SETTINGS_KEYS:
        if key in updates:
            data[key] = updates[key]
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
