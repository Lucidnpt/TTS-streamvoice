"""Xác thực: PIN -> phiên (token), chống dò PIN.

- Giao diện đăng nhập một lần bằng PIN và nhận token ngẫu nhiên; trình duyệt chỉ lưu token, không lưu PIN.
- Công cụ tự động (Stream Deck, AutoHotkey...) vẫn gọi REST bằng header X-Pin như trước.
- Cả hai đường đều chịu chung giới hạn: sai quá nhiều lần thì khóa tạm địa chỉ đó.
"""
import secrets
import threading
import time


class LockedOut(Exception):
    def __init__(self, seconds):
        super().__init__(seconds)
        self.seconds = seconds


class AuthManager:
    def __init__(self, get_pin, ttl_s=12 * 3600, max_fails=5, window_s=60, lock_s=60):
        self._get_pin = get_pin               # hàm trả PIN hiện tại (đọc từ cấu hình)
        self.ttl_s, self.max_fails, self.window_s, self.lock_s = ttl_s, max_fails, window_s, lock_s
        self._sessions = {}                   # token -> hết hạn (monotonic)
        self._fails = {}                      # client -> [thời điểm nhập sai]
        self._locked = {}                     # client -> bị khóa tới lúc nào
        self._lock = threading.Lock()

    # ---- PIN ---------------------------------------------------------------------------
    def check_pin(self, pin, client="?"):
        """True nếu đúng. Ném LockedOut nếu địa chỉ này đang bị khóa."""
        now = time.monotonic()
        with self._lock:
            until = self._locked.get(client, 0)
            if until > now:
                raise LockedOut(max(1, round(until - now)))
            if secrets.compare_digest(str(pin).encode(), str(self._get_pin()).encode()):
                self._fails.pop(client, None)
                return True
            fails = [t for t in self._fails.get(client, []) if now - t < self.window_s] + [now]
            if len(fails) >= self.max_fails:
                self._locked[client] = now + self.lock_s
                self._fails.pop(client, None)
            else:
                self._fails[client] = fails
            return False

    # ---- phiên ---------------------------------------------------------------------------
    def login(self, pin, client="?"):
        """Trả token, hoặc None nếu sai PIN. Ném LockedOut nếu đang bị khóa."""
        if not self.check_pin(pin, client):
            return None
        token = secrets.token_urlsafe(24)
        with self._lock:
            self._sessions[token] = time.monotonic() + self.ttl_s
        return token

    def valid(self, token):
        """Mỗi lần dùng thì gia hạn thêm ttl_s, để phiên không hết hạn giữa buổi stream dài."""
        if not token:
            return False
        with self._lock:
            expires = self._sessions.get(token)
            if expires is None:
                return False
            if expires < time.monotonic():
                del self._sessions[token]
                return False
            self._sessions[token] = time.monotonic() + self.ttl_s
            return True

    def revoke_others(self, keep=""):
        """Thu hồi mọi phiên trừ keep (dùng khi đổi PIN)."""
        with self._lock:
            self._sessions = {t: exp for t, exp in self._sessions.items() if t == keep}

    def logout(self, token):
        with self._lock:
            self._sessions.pop(token, None)
