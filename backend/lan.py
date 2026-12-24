"""Điều khiển từ điện thoại: mở thêm một cổng nghe trên địa chỉ Wi-Fi/LAN khi người dùng bật.

Server chính luôn ở 127.0.0.1 (cửa sổ app, OBS). Khi bật, một uvicorn.Server thứ hai chạy cùng app, cùng event
loop, gắn vào đúng IP của một card mạng; nhờ vậy bật/tắt không làm ngắt app hay OBS, và không mở ra các mạng VPN
như khi dùng 0.0.0.0. Cấu hình lưu tên card chứ không lưu IP, vì IP đổi theo từng mạng Wi-Fi.
"""
import asyncio
import contextlib
import ipaddress
import logging
import re
import socket
import sys

import segno
import uvicorn

from .config import OLD_DEFAULT_PIN, new_pin, save_values

log = logging.getLogger(__name__)

WATCH_S = 10             # bao lâu kiểm tra lại địa chỉ mạng một lần
ANY_HOSTS = ("0.0.0.0", "::", "")
VIRTUAL = re.compile(r"radmin|zerotier|tailscale|hamachi|wireguard|openvpn|vpn|virtualbox|vmware|vmnet|vbox|"
                     r"vethernet|hyper-v|wsl|docker|virbr|^br-|^veth|^(tap|tun|wg|zt)", re.I)
WIFI = re.compile(r"wi-?fi|wlan|wireless|^wl", re.I)


def is_loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def list_networks():
    """Các card mạng đang bật có IPv4: [{"name", "ip", "recommended"}], nên dùng đứng trước.
    recommended = mạng nội bộ thật (Wi-Fi, dây), không phải VPN hay máy ảo."""
    import psutil

    stats = psutil.net_if_stats()
    found = []
    for name, addrs in psutil.net_if_addrs().items():
        if name in stats and not stats[name].isup:
            continue
        for a in addrs:
            if a.family != socket.AF_INET:
                continue
            ip = ipaddress.ip_address(a.address)
            if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
                continue
            found.append({"name": name, "ip": a.address,
                          "recommended": ip.is_private and not VIRTUAL.search(name)})
    return sorted(found, key=lambda n: (not n["recommended"], not WIFI.search(n["name"]), n["name"]))


def choose(networks, preferred=None):
    """Card người dùng đã chọn nếu còn đó, không thì mạng nội bộ thật đầu tiên. Không tự chọn VPN."""
    for n in networks:
        if n["name"] == preferred:
            return n
    return next((n for n in networks if n["recommended"]), None)


class _Server(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):      # Ctrl+C do server chính xử lý
        yield


class LanListener:
    """Cổng nghe thứ hai cho cùng một app ASGI."""

    def __init__(self, app, port):
        self.app, self.port = app, port
        self.ip = None
        self._server = self._task = None

    @property
    def running(self):
        return self._task is not None and not self._task.done()

    async def start(self, ip):
        """Ném OSError nếu không mở được cổng."""
        # Tự mở socket: uvicorn gặp lỗi bind sẽ gọi sys.exit() và kéo sập cả app.
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((ip, self.port))
        except OSError:
            sock.close()
            raise
        config = uvicorn.Config(self.app, log_level="warning", lifespan="off", timeout_graceful_shutdown=2)
        self._server = _Server(config)
        self._task = asyncio.create_task(self._server.serve(sockets=[sock]))
        while not self._server.started:
            if self._task.done():
                sock.close()
                raise OSError("máy chủ không khởi động được")
            await asyncio.sleep(0.01)
        self.ip = ip

    async def stop(self):
        if self._task:
            self._server.should_exit = True
            await asyncio.gather(self._task, return_exceptions=True)
        self._server = self._task = self.ip = None


class PhoneAccess:
    """Nghiệp vụ của tab Điện thoại: bật/tắt, chọn mạng, đổi PIN, tạo mã QR."""

    def __init__(self, cfg, app, networks=list_networks):
        self.cfg, self._networks = cfg, networks
        self.listener = LanListener(app, cfg["port"])
        self.error = ""
        self._lock = asyncio.Lock()
        self._watcher = None
        # "host" trong config.json đã mở ra mạng (cách cũ): server chính lo việc này, công tắc không có tác dụng.
        self.fixed = not is_loopback(cfg["host"])

    async def open(self):
        if self.cfg["phone_access"] and self.cfg["pin"] == OLD_DEFAULT_PIN:      # bật bằng cách sửa tay config.json
            await self.change_pin()
        await self.sync()
        self._watcher = asyncio.create_task(self._watch())

    async def close(self):
        if self._watcher:
            self._watcher.cancel()
            await asyncio.gather(self._watcher, return_exceptions=True)
        async with self._lock:
            await self.listener.stop()

    async def _watch(self):
        """Đổi Wi-Fi, rút dây mạng, bật máy trước khi có mạng: tự gắn lại vào địa chỉ mới."""
        while True:
            await asyncio.sleep(WATCH_S)
            if self.cfg["phone_access"]:
                try:
                    await self.sync()
                except Exception:
                    log.exception("Không kiểm tra lại được địa chỉ mạng")

    async def sync(self):
        """Đưa cổng nghe về đúng trạng thái mong muốn. Lỗi được giữ trong self.error để giao diện hiển thị."""
        if self.fixed:
            return
        async with self._lock:
            target, error = None, ""
            if self.cfg["phone_access"]:
                net = choose(await asyncio.to_thread(self._networks), self.cfg["phone_adapter"])
                target = net["ip"] if net else None
                error = "" if net else "Không tìm thấy mạng Wi-Fi/LAN. Hãy kết nối mạng hoặc chọn mạng khác."
            if self.listener.ip != target or (target and not self.listener.running):
                await self.listener.stop()
                if target:
                    try:
                        await self.listener.start(target)
                        log.info("Điện thoại truy cập tại http://%s:%d/control", target, self.cfg["port"])
                    except OSError as exc:
                        error = f"Không mở được {target}:{self.cfg['port']} ({exc.strerror or exc})."
            if error and error != self.error:
                log.warning("Điều khiển từ điện thoại: %s", error)
            self.error = error

    async def update(self, changes):
        """changes: {"enabled": bool, "adapter": str | None}, thiếu khóa nào thì giữ nguyên khóa đó.
        Trả True nếu PIN đã bị thay (đang dùng PIN mặc định cũ mà mở ra mạng)."""
        values = {}
        if changes.get("enabled") is not None:
            values["phone_access"] = changes["enabled"]
        if "adapter" in changes:
            values["phone_adapter"] = changes["adapter"]
        renew = bool(values.get("phone_access")) and self.cfg["pin"] == OLD_DEFAULT_PIN
        if renew:
            values["pin"] = new_pin()
        await self._save(values)
        await self.sync()
        return renew

    async def change_pin(self):
        await self._save({"pin": new_pin()})

    async def _save(self, values):
        await asyncio.to_thread(save_values, self.cfg["config_path"], values)
        self.cfg.update(values)

    async def info(self):
        """Trạng thái cho giao diện. Có PIN nên chỉ được trả cho chính máy tính này."""
        networks = await asyncio.to_thread(self._networks)
        ip = self.listener.ip if self.listener.running else None
        if self.fixed:
            net = choose(networks, self.cfg["phone_adapter"])
            ip = self.cfg["host"] if self.cfg["host"] not in ANY_HOSTS else net and net["ip"]
        url = f"http://{ip}:{self.cfg['port']}/control" if ip else None
        # PIN nằm sau dấu # nên trình duyệt không gửi nó trong URL tới server.
        qr = segno.make(f"{url}#pin={self.cfg['pin']}", micro=False).svg_data_uri(scale=6, border=4, light="#fff") \
            if url and re.fullmatch(r"[\w.-]+", self.cfg["pin"], re.A) else None
        return {"enabled": self.fixed or self.cfg["phone_access"], "fixed": self.fixed, "url": url, "qr": qr,
                "pin": self.cfg["pin"], "adapter": self.cfg["phone_adapter"], "networks": networks,
                "error": self.error}
