"""Phím tắt toàn cục (chạy trong cùng tiến trình với server): bấm tổ hợp phím, kể cả khi
đang chơi game, để nói câu nhanh hoặc dừng."""
import logging
import threading
import time

log = logging.getLogger(__name__)

try:
    import keyboard
except Exception as exc:          # thiếu thư viện / không có quyền hook bàn phím
    keyboard = None
    _IMPORT_ERROR = exc


_MODIFIERS = ("ctrl", "alt", "shift", "windows")
_ALIASES = {"control": "ctrl", "win": "windows"}
REPEAT_S = 1.5      # Windows lặp phím cách nhau tối đa 1 giây; lâu hơn là lần bấm mới (phòng khi lỡ sự kiện nhả phím)


def normalize_hotkey(hotkey):
    """Viết thường, bỏ khoảng trắng thừa, xếp phím bổ trợ theo một thứ tự để "alt+ctrl+1" trùng "ctrl+alt+1"."""
    parts = [p.strip() for p in str(hotkey or "").lower().split("+") if p.strip()]
    if not any("," in p for p in parts):        # "ctrl+k, ctrl+b" là chuỗi nhiều bước: giữ nguyên thứ tự
        parts = [_ALIASES.get(p, p) for p in parts]
        parts.sort(key=lambda p: _MODIFIERS.index(p) if p in _MODIFIERS else len(_MODIFIERS))
    return "+".join(parts)


def validate(hotkey):
    """Trả None nếu hợp lệ, ngược lại trả thông báo lỗi."""
    if keyboard is None:
        return None               # không kiểm tra được; apply() sẽ bỏ qua
    try:
        keyboard.parse_hotkey(hotkey)
        return None
    except Exception:
        return f"Tổ hợp phím không hợp lệ: '{hotkey}'"


class HotkeyManager:
    def __init__(self, speaker):
        self.speaker = speaker
        self.available = keyboard is not None
        self._held = {}                       # phím tắt đang giữ -> lần cuối hệ điều hành báo nhấn
        self._codes = {}                      # phím tắt -> mã các phím của nó
        self._held_lock = threading.Lock()
        self._unhook = None
        if not self.available:
            log.warning("Không dùng được phím tắt toàn cục (%s).", _IMPORT_ERROR)

    def apply(self, phrases, stop_hotkey, enabled):
        """Gỡ toàn bộ phím tắt cũ rồi đăng ký lại theo cài đặt mới. Trả danh sách lỗi."""
        if not self.available:
            return []
        self.clear()
        if not enabled:
            return []
        errors = []
        bindings = [(p.get("hotkey"), self.speaker.submit, (p.get("text", ""), None, "hotkey")) for p in phrases]
        bindings.append((stop_hotkey, self.speaker.stop, ()))
        for hotkey, fn, args in bindings:
            hotkey = normalize_hotkey(hotkey)
            if not hotkey:
                continue
            try:
                keyboard.add_hotkey(hotkey, self._press, args=(hotkey, fn, args))
                self._codes[hotkey] = {c for step in keyboard.parse_hotkey(hotkey) for key in step for c in key}
            except Exception as exc:
                errors.append(f"{hotkey}: {exc}")
        if self._codes:
            self._unhook = keyboard.hook(self._on_event)
        for err in errors:
            log.warning("Lỗi phím tắt: %s", err)
        return errors

    def _press(self, hotkey, fn, args):
        """Giữ phím thì hệ điều hành báo nhấn liên tục: chỉ chạy lần đầu, tới khi nhả phím."""
        now = time.monotonic()
        with self._held_lock:
            last = self._held.get(hotkey)
            self._held[hotkey] = now
        if last is None or now - last > REPEAT_S:
            fn(*args)

    def _on_event(self, event):
        if event.event_type == "up":
            with self._held_lock:
                for hotkey in [h for h in self._held if event.scan_code in self._codes.get(h, ())]:
                    del self._held[hotkey]

    def clear(self):
        if self.available:
            if self._unhook:
                try:
                    self._unhook()
                except Exception:
                    pass
                self._unhook = None
            self._codes, self._held = {}, {}
            try:
                keyboard.unhook_all_hotkeys()
            except Exception:
                pass
