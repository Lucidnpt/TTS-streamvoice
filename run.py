"""Khởi chạy StreamVoice.

    python run.py                   # mở app desktop (cửa sổ riêng) + server cho overlay OBS
    python run.py --dry-run         # như trên nhưng chưa cần Piper và loa (thử giao diện)
    python run.py --web             # chỉ chạy server, điều khiển bằng trình duyệt / điện thoại
"""
import argparse
import logging
import sys
import threading
import time
import webbrowser
from urllib.parse import urlencode

import uvicorn

from backend.app import create_app
from backend.config import OLD_DEFAULT_PIN, check_model, init_config, load_config, save_values
from backend.schemas import ConfigError

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
WINDOW_COLORS = {"dark": "#23272d", "light": "#f3f5f8"}      # như --base trong control.html, để lúc mở không nháy màu


class DesktopApi:
    """Hàm JavaScript gọi được qua window.pywebview.api trong cửa sổ app."""

    def __init__(self, config_path):
        self._config_path = config_path

    def set_theme(self, theme):
        if theme in WINDOW_COLORS:
            try:
                save_values(self._config_path, {"theme": theme})
            except (OSError, ValueError) as exc:
                logging.warning("Không lưu được giao diện sáng/tối: %s", exc)

    def open_url(self, url):
        if str(url).startswith(("http://127.0.0.1", "http://localhost")):
            webbrowser.open(url)


def run_desktop(server, local_base, cfg):
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise SystemExit("Server không khởi động được (xem lỗi phía trên).")
        time.sleep(0.05)

    url = f"{local_base}/control#" + urlencode({"pin": cfg["pin"], "theme": cfg["theme"]})
    try:
        import webview
    except ImportError:
        logging.warning("Chưa cài pywebview (pip install pywebview), mở bằng trình duyệt thay thế.")
        webbrowser.open(url)
        try:
            thread.join()
        except KeyboardInterrupt:
            pass
    else:
        webview.create_window("StreamVoice", url, width=920, height=780, min_size=(640, 520),
                              js_api=DesktopApi(cfg["config_path"]), background_color=WINDOW_COLORS[cfg["theme"]])
        webview.start()            # chặn tới khi đóng cửa sổ

    server.should_exit = True
    thread.join(timeout=5)


def main():
    # Console Windows / output chuyển hướng ra file có thể không phải UTF-8 -> print tiếng Việt bị lỗi.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="không dùng Piper/loa")
    ap.add_argument("--web", action="store_true", help="chỉ chạy server, không mở cửa sổ app")
    ap.add_argument("--config", help="đường dẫn config.json khác")
    ap.add_argument("--verbose", action="store_true", help="ghi log chi tiết (DEBUG)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")

    try:
        init_config(args.config)
        cfg = load_config(args.config)
        if not args.dry_run:
            check_model(cfg)
    except ConfigError as exc:
        raise SystemExit(str(exc))
    shown = "127.0.0.1" if cfg["host"] in ("0.0.0.0", "") else cfg["host"]
    base = f"http://{shown}:{cfg['port']}"
    if cfg["host"] not in LOCAL_HOSTS and cfg["pin"] == OLD_DEFAULT_PIN:
        # Mở ra mạng LAN với PIN mặc định = ai trong mạng cũng điều khiển được máy đọc: không cho chạy.
        raise SystemExit('Đang mở ra mạng LAN ("host": "%s") nhưng PIN vẫn là 1234. '
                         'Hãy đổi "pin" trong %s rồi chạy lại.' % (cfg["host"], cfg["config_path"]))
    print(f"Control panel : {base}/control")
    print(f"Overlay (OBS) : {base}/overlay")
    print(f"Cấu hình      : {cfg['config_path']}")
    if args.web:
        print(f"Mã PIN        : {cfg['pin']}")      # cửa sổ app tự đăng nhập; trình duyệt thì phải nhập

    app = create_app(args.dry_run, cfg)
    if args.web:
        uvicorn.run(app, host=cfg["host"], port=cfg["port"], log_level="warning")
        return
    server = uvicorn.Server(uvicorn.Config(app, host=cfg["host"], port=cfg["port"], log_level="warning"))
    run_desktop(server, base, cfg)


if __name__ == "__main__":
    main()
