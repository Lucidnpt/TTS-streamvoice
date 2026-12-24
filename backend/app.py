"""Tầng API (FastAPI): định tuyến HTTP/WebSocket, xác thực, đổi lỗi nghiệp vụ thành mã HTTP.

Kiến trúc phân lớp (chi tiết trong docs/ARCHITECTURE.md):

    web/*.html, phím tắt, công cụ ngoài        (giao diện)
        │ HTTP / WebSocket
    app.py + auth.py + hub.py                   (API: xác thực, định tuyến, đẩy sự kiện)
        │
    SettingsService, Speaker, HistoryStore, PhoneAccess      (nghiệp vụ)
        │
    PiperEngine / FakeEngine, SoundDeviceSink / NullSink, SQLite, config.json   (hạ tầng)

build_services() là nơi duy nhất lắp ráp các thành phần (composition root); các route chỉ gọi dịch vụ.
"""
import asyncio
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import ValidationError

from . import hotkeys as hk
from .audio_out import NullSink, SoundDeviceSink
from .auth import AuthManager, LockedOut
from .config import DATA_DIR, ROOT, VOICE_PRESETS, voice_params
from .history import HistoryStore
from .hub import Hub
from .lan import PhoneAccess, is_loopback, list_networks
from .schemas import LoginBody, PhoneBody, Settings, SpeakBody, VoiceStyle
from .settings_service import SettingsError, SettingsService
from .speaker import Speaker
from .tts_engine import FakeEngine, PiperEngine

log = logging.getLogger(__name__)

WEB = ROOT / "web"
MESSAGES = {
    "queue_full": "Hàng đợi đầy, hãy đợi hoặc nhấn Dừng.",
    "empty": "Chưa có nội dung để nói.",
}


@dataclass
class Services:
    speaker: Speaker
    settings: SettingsService
    hotkeys: hk.HotkeyManager
    history: Optional[HistoryStore]

    def close(self):
        self.hotkeys.clear()
        self.speaker.close()
        if self.history:
            self.history.close()


def build_services(cfg, emit, dry_run=False):
    """Composition root: tạo và nối các thành phần theo cấu hình."""
    if dry_run:
        engine, sink = FakeEngine(), NullSink()
        log.info("Chế độ chạy thử (--dry-run): không dùng Piper, không phát ra loa.")
    else:
        engine = PiperEngine(cfg["model_path"], cfg["speed"])
        sink = SoundDeviceSink(cfg["output_device"])
        log.info("Đã nạp model trong %.1fs, sample rate %d Hz", engine.load_seconds, engine.sample_rate)
    log_path = DATA_DIR / "logs" / "latency.csv" if cfg["log_latency"] else None
    speaker = Speaker(engine, sink, emit, cfg["max_queue"], cfg["max_chars"], log_path)
    history = HistoryStore(cfg["history_path"], cfg.get("history_days")) if cfg.get("history_path") else None
    if history:
        speaker.add_listener(history.on_job)
    hotkeys = hk.HotkeyManager(speaker)
    settings = SettingsService(cfg, engine, hotkeys)
    settings.apply_runtime()
    return Services(speaker, settings, hotkeys, history)


def create_app(dry_run=False, cfg=None, services_factory=build_services, networks=list_networks):
    from .config import load_config

    cfg = cfg or load_config()
    hub = Hub()
    auth = AuthManager(lambda: cfg["pin"])
    state = {}

    @asynccontextmanager
    async def lifespan(app):
        loop = asyncio.get_running_loop()

        def quiet(loop_, context):  # Windows: trình duyệt/cửa sổ app đóng đột ngột -> lỗi vô hại
            if isinstance(context.get("exception"), ConnectionResetError):
                return
            loop_.default_exception_handler(context)
        loop.set_exception_handler(quiet)

        def emit(event):    # gọi từ các luồng TTS -> chuyển sang event loop để gửi qua WebSocket
            coro = hub.broadcast(event)
            try:
                asyncio.run_coroutine_threadsafe(coro, loop)
            except RuntimeError:
                coro.close()        # đang tắt server

        state["svc"] = services_factory(cfg, emit, dry_run)
        state["phone"] = PhoneAccess(cfg, app, networks)
        try:
            await state["phone"].open()
            yield
        finally:
            await state["phone"].close()
            state["svc"].close()

    app = FastAPI(lifespan=lifespan, title="StreamVoice")

    def svc() -> Services:
        return state["svc"]

    # ---- xác thực -------------------------------------------------------------------
    def client_of(conn):
        return conn.client.host if conn.client else "?"

    def locked(exc):
        return HTTPException(429, f"Nhập sai PIN quá nhiều lần, thử lại sau {exc.seconds} giây.",
                             headers={"Retry-After": str(exc.seconds)})

    def require_auth(request: Request, authorization: str = Header(default=""), x_pin: str = Header(default="")):
        """Token phiên (giao diện) hoặc header X-Pin (công cụ tự động như Stream Deck)."""
        if auth.valid(authorization.removeprefix("Bearer ").strip()):
            return
        if x_pin:
            try:
                if auth.check_pin(x_pin, client_of(request)):
                    return
            except LockedOut as exc:
                raise locked(exc)
        raise HTTPException(401, "Chưa đăng nhập, phiên đã hết hạn hoặc sai mã PIN")

    authed = [Depends(require_auth)]

    @app.post("/api/login")
    def login(body: LoginBody, request: Request):
        try:
            token = auth.login(body.pin, client_of(request))
        except LockedOut as exc:
            raise locked(exc)
        if token is None:
            raise HTTPException(401, "Sai mã PIN")
        return {"token": token}

    @app.post("/api/logout")
    def logout(authorization: str = Header(default="")):
        auth.logout(authorization.removeprefix("Bearer ").strip())
        return {"ok": True}

    # ---- điện thoại -------------------------------------------------------------------
    def is_local(conn):
        """Yêu cầu đến từ chính máy tính này: qua 127.0.0.1, hoặc qua IP mạng của chính nó."""
        server = conn.scope.get("server")
        return is_loopback(client_of(conn)) or bool(server and server[0] == client_of(conn))

    def require_local(request: Request):
        if not is_local(request):
            raise HTTPException(403, "Chỉ chỉnh được mục này trên máy tính đang chạy StreamVoice.")

    local_only = [*authed, Depends(require_local)]

    async def pin_changed(authorization):
        """Đăng xuất mọi thiết bị khác, kể cả các trang đang mở."""
        auth.revoke_others(keep=authorization.removeprefix("Bearer ").strip())
        for ws in [w for w in hub.controls if not auth.valid(w.state.token)]:
            hub.controls.discard(ws)
            try:
                await send(ws, {"type": "auth_failed"})
                await ws.close(code=4401)
            except Exception:
                pass                # thiết bị đó vừa tự ngắt

    @app.get("/api/phone", dependencies=local_only)
    async def get_phone():
        return await state["phone"].info()

    @app.put("/api/phone", dependencies=local_only)
    async def put_phone(body: PhoneBody, authorization: str = Header(default="")):
        if await state["phone"].update(body.model_dump(exclude_unset=True)):
            await pin_changed(authorization)
        return await state["phone"].info()

    @app.post("/api/phone/pin", dependencies=local_only)
    async def change_pin(authorization: str = Header(default="")):
        await state["phone"].change_pin()
        await pin_changed(authorization)
        return await state["phone"].info()

    # ---- trang web -------------------------------------------------------------
    @app.get("/")
    def index():
        return RedirectResponse("/control")

    @app.get("/control")
    def control_page():
        return FileResponse(WEB / "control.html")

    @app.get("/overlay")
    def overlay_page():
        return FileResponse(WEB / "overlay.html")

    # ---- điều khiển -----------------------------------------------------------------
    @app.post("/api/speak", dependencies=authed)
    def api_speak(body: SpeakBody):
        ok, info = svc().speaker.submit(body.text, source="api")
        if not ok:
            raise HTTPException(429 if info == "queue_full" else 400, MESSAGES[info])
        return {"ok": True, "job": info}

    @app.post("/api/stop", dependencies=authed)
    def api_stop():
        svc().speaker.stop()
        return {"ok": True}

    @app.get("/api/status", dependencies=authed)
    def api_status():
        return svc().speaker.status()

    # ---- cài đặt -------------------------------------------------------------------
    @app.get("/api/settings", dependencies=authed)
    def get_settings():
        s = svc()
        return {**s.settings.current(), "hotkeys_available": s.hotkeys.available,
                "defaults": s.settings.defaults(), "voice_presets": VOICE_PRESETS}

    @app.get("/api/reading", dependencies=authed)
    def get_reading(word: str = Query(max_length=60)):
        """Cách đọc mặc định của một từ tiếng Anh, để gợi ý trong tab Cách đọc."""
        return {"word": word, "reading": svc().settings.engine.default_reading(word)}

    @app.put("/api/settings", dependencies=authed)
    async def put_settings(body: Settings):
        s = svc()
        try:
            warnings = await asyncio.to_thread(s.settings.update, body.model_dump(exclude_unset=True))
        except SettingsError as exc:
            raise HTTPException(400, str(exc))
        await hub.broadcast({"type": "phrases", "phrases": cfg["phrases"]})
        await hub.broadcast({"type": "overlay_style", **cfg["overlay"]})
        return {"ok": True, "warnings": warnings, **s.settings.current()}

    # ---- lịch sử & thống kê ------------------------------------------------------------
    def history():
        h = svc().history
        if h is None:
            raise HTTPException(404, "Lịch sử đang tắt (history_path = null trong config.json).")
        return h

    @app.get("/api/history", dependencies=authed)
    def get_history(limit: int = Query(100, ge=1, le=1000)):
        return {"items": history().recent(limit)}

    @app.delete("/api/history", dependencies=authed)
    def clear_history():
        return {"ok": True, "deleted": history().clear()}

    @app.get("/api/stats", dependencies=authed)
    def get_stats(hours: float = Query(24, gt=0, le=24 * 365)):
        return history().stats(hours)

    # ---- WebSocket ----------------------------------------------------------------
    @app.websocket("/ws/overlay")
    async def ws_overlay(ws: WebSocket):
        await ws.accept()
        await ws.send_text(json.dumps({"type": "overlay_style", **cfg["overlay"]}, ensure_ascii=False))
        hub.overlays.add(ws)
        try:
            while True:
                await ws.receive_text()     # overlay chỉ nhận; mọi thứ nó gửi đều bị bỏ qua
        except WebSocketDisconnect:
            pass
        finally:
            hub.overlays.discard(ws)

    async def send(ws, event):
        await ws.send_text(json.dumps(event, ensure_ascii=False))

    @app.websocket("/ws/control")
    async def ws_control(ws: WebSocket):
        await ws.accept()
        try:
            first = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=10))
        except Exception:
            await ws.close(code=4400)
            return
        token = first.get("token", "") if isinstance(first, dict) and first.get("type") == "auth" else ""
        if not isinstance(token, str) or not auth.valid(token):
            await send(ws, {"type": "auth_failed"})
            await ws.close(code=4401)
            return
        ws.state.token = token
        speaker = svc().speaker
        await send(ws, {"type": "ready", "phrases": cfg["phrases"], "local": is_local(ws)})
        await send(ws, speaker.status())
        hub.controls.add(ws)
        try:
            while True:
                try:
                    msg = json.loads(await ws.receive_text())
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if not auth.valid(token):                   # đã đăng xuất ở nơi khác
                    await send(ws, {"type": "auth_failed"})
                    await ws.close(code=4401)
                    return
                if msg.get("type") == "speak":
                    params, source = None, "panel"
                    if msg.get("voice") is not None:        # nghe thử kiểu giọng chưa lưu
                        try:
                            params = voice_params(VoiceStyle.model_validate(msg["voice"]).model_dump())
                            source = "preview"
                        except ValidationError:
                            await send(ws, {"type": "error", "message": "Thông số giọng không hợp lệ."})
                            continue
                    ok, info = speaker.submit(str(msg.get("text", "")), params, source)
                    if not ok:
                        error = {"type": "error", "message": MESSAGES[info]}
                        if msg.get("draft"):                # chữ vừa gõ: trả lại để giao diện điền lại vào ô nhập
                            error["draft"] = str(msg.get("text", ""))
                        await send(ws, error)
                elif msg.get("type") == "stop":
                    speaker.stop()
        except WebSocketDisconnect:
            pass
        finally:
            hub.controls.discard(ws)

    return app
