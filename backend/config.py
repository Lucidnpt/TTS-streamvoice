"""Đọc/ghi config.json; khóa nào thiếu thì dùng giá trị mặc định.

Chương trình (ROOT) và dữ liệu người dùng (DATA_DIR) nằm riêng: bản cài đặt có thể không ghi được vào thư mục
chương trình, và cập nhật không được làm mất cấu hình, lịch sử.
"""
import copy
import json
import logging
import os
import secrets
import shutil
import sqlite3
import sys
import threading
from pathlib import Path

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent


def data_dir():
    """%APPDATA%\\StreamVoice trên Windows; đặt biến môi trường STREAMVOICE_HOME để dùng thư mục khác."""
    if os.environ.get("STREAMVOICE_HOME"):
        return Path(os.environ["STREAMVOICE_HOME"]).resolve()
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "StreamVoice"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "StreamVoice"


DATA_DIR = data_dir()
CONFIG_PATH = DATA_DIR / "config.json"
OLD_DEFAULT_PIN = "1234"          # PIN mặc định của các bản trước: không được dùng khi mở ra mạng
_file_lock = threading.Lock()     # đọc-sửa-ghi config.json phải trọn vẹn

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
    ("ae", "anh em"), ("mk", "mình"), ("cx", "cũng"), ("vs", "với"),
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
    "host": "127.0.0.1",          # giữ nguyên; điện thoại dùng phone_access (xem lan.py)
    "port": 8765,
    "pin": None,                  # để trống: tự sinh 6 số ở lần chạy đầu
    "phone_access": False,        # cho điện thoại trong cùng mạng Wi-Fi/LAN điều khiển
    "phone_adapter": None,        # tên card mạng dùng cho điện thoại; null = tự chọn
    "model_path": "voices/streamvoice.onnx",   # giọng tự fine-tune của dự án
    "output_device": "CABLE Input",   # số thứ tự, một phần tên thiết bị, hoặc null = loa mặc định
    "speed": 1.0,                 # >1 nói nhanh hơn
    "max_chars": 400,             # giới hạn độ dài một lần nói
    "max_queue": 5,               # số lệnh tối đa xếp hàng chờ
    "log_latency": True,          # ghi logs/latency.csv để làm số liệu cho báo cáo
    "history_path": "data/history.db",   # lịch sử mọi lần đọc (SQLite); null = tắt
    "history_days": None,         # xóa lịch sử cũ hơn số ngày này khi khởi động; null = giữ mãi
    "theme": "dark",              # giao diện cửa sổ app: "dark" | "light"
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


def merge(base, extra):
    """Ghép dict lồng nhau: khóa thiếu trong file thì giữ giá trị mặc định."""
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value)
        else:
            base[key] = value
    return base


def new_pin():
    while True:
        pin = f"{secrets.randbelow(10 ** 6):06d}"
        if len(set(pin)) > 2 and pin not in ("123456", "654321"):       # bỏ các mã quá dễ đoán
            return pin


def _import_old_data(names):
    """Bản cũ để dữ liệu cạnh mã nguồn: chép sang DATA_DIR nếu bên đó chưa có. Bản gốc giữ nguyên."""
    for name in names:
        src, dst = ROOT / name, DATA_DIR / name
        if dst.exists() or not src.is_file() or src.resolve() == dst.resolve():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".tmp")
        try:
            if src.suffix == ".db":             # backup: gồm cả phần còn nằm trong file -wal
                tmp.unlink(missing_ok=True)
                a, b = sqlite3.connect(src), sqlite3.connect(tmp)
                try:
                    a.backup(b)
                finally:
                    a.close()
                    b.close()
            else:
                shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            log.info("Đã chép %s sang %s", src, dst)
        except (OSError, sqlite3.Error) as exc:
            log.warning("Không chép được %s sang %s: %s", src, dst, exc)


def init_config(path=None):
    """Chuẩn bị cho lần chạy đầu: tạo config.json (từ file mẫu) và PIN ngẫu nhiên. Đã có đủ thì không ghi gì."""
    from .schemas import ConfigError

    names = ["data/history.db", "logs/latency.csv"]
    if path is None:
        names.insert(0, "config.json")
    path = Path(path) if path else CONFIG_PATH
    try:
        _import_old_data(names)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict) and not data.get("pin"):
                save_values(path, {"pin": new_pin()})
            return
        example = ROOT / "config.example.json"
        data = json.loads(example.read_text(encoding="utf-8-sig")) if example.exists() else {}
        path.parent.mkdir(parents=True, exist_ok=True)
        save_values(path, {**data, "pin": new_pin()})
    except OSError as exc:
        raise ConfigError(f"Không ghi được cấu hình ({path}): {exc}") from None
    except ValueError:
        pass                    # file hỏng: load_config báo lỗi rõ ràng hơn


def load_config(path=None):
    """Đọc config.json, ghép với mặc định, kiểm tra kiểu và miền giá trị.
    Ném schemas.ConfigError (thông báo dễ đọc) nếu file sai, thay vì để lỗi xảy ra giữa buổi stream."""
    from .schemas import ConfigError, validate_config

    path = Path(path) if path else CONFIG_PATH
    cfg = copy.deepcopy(DEFAULTS)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))      # -sig: chấp nhận file có BOM (PowerShell, Notepad)
        except UnicodeDecodeError:
            raise ConfigError(f"config.json phải được lưu với mã hóa UTF-8 ({path}).") from None
        except json.JSONDecodeError as exc:
            raise ConfigError(f"config.json không phải JSON hợp lệ ({path}): {exc}") from None
        if not isinstance(data, dict):
            raise ConfigError(f"config.json phải là một object JSON ({path}).")
        merge(cfg, data)
    if not cfg["pin"]:
        cfg["pin"] = new_pin()              # chưa qua init_config: PIN tạm, không bao giờ dùng mã chung
    cfg = validate_config(cfg, path)
    cfg["config_path"] = str(path)
    for key, base in (("model_path", ROOT), ("history_path", DATA_DIR)):
        if cfg.get(key) and not Path(cfg[key]).is_absolute():
            cfg[key] = str(base / cfg[key])
    return cfg


def check_model(cfg):
    """Ném ConfigError có hướng dẫn nếu thiếu file giọng, thay vì để Piper báo lỗi thô."""
    from .schemas import ConfigError

    model = Path(cfg["model_path"])
    missing = [str(p) for p in (model, Path(f"{model}.json")) if not p.is_file()]
    if missing:
        raise ConfigError("Không tìm thấy file giọng:\n" + "\n".join(f"  - {m}" for m in missing) +
                          '\nTải giọng rồi sửa "model_path" trong config.json (xem mục "Thêm giọng đọc" trong README), '
                          "hoặc chạy thử không cần giọng: python run.py --dry-run")


def save_values(path, values):
    """Ghi các khóa trong values vào file JSON gốc, giữ nguyên mọi khóa khác (vd. model_path tương đối)."""
    path = Path(path)
    with _file_lock:
        data = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        data.update(values)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)


def save_settings(path, updates):
    """Như save_values, nhưng chỉ nhận các khóa chỉnh được từ giao diện cài đặt."""
    save_values(path, {key: updates[key] for key in SETTINGS_KEYS if key in updates})
