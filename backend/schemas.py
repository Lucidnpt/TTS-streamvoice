"""Mô hình dữ liệu (Pydantic): kiểm tra mọi dữ liệu đi vào hệ thống, từ API lẫn từ config.json.

Tách khỏi app.py để tầng nghiệp vụ (settings_service.py) và tầng cấu hình (config.py) dùng chung
một định nghĩa, không phụ thuộc vào FastAPI.
"""
from typing import List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import VOICE_PRESETS


# ---- API -------------------------------------------------------------------------------
class SpeakBody(BaseModel):
    text: str = Field(..., max_length=4000)


class LoginBody(BaseModel):
    pin: str = Field(..., max_length=100)


class Phrase(BaseModel):
    label: str = Field("", max_length=60)
    text: str = Field(..., min_length=1, max_length=400)
    hotkey: str = Field("", max_length=60)


class Pronunciation(BaseModel):
    word: str = Field(..., min_length=1, max_length=60)
    reading: str = Field("", max_length=200)


class Abbreviation(BaseModel):
    word: str = Field(..., max_length=60)
    full: str = Field(..., max_length=200)


class OverlayStyle(BaseModel):
    font_size: int = Field(44, ge=12, le=200)
    font_family: str = Field("Segoe UI", min_length=1, max_length=60, pattern=r"^[^;{}<>\"]+$")
    color: str = Field("#ffffff", pattern=r"^#[0-9a-fA-F]{6}$")
    outline_color: str = Field("#000000", pattern=r"^#[0-9a-fA-F]{6}$")
    position: Literal["top", "bottom"] = "bottom"


class VoiceParams(BaseModel):
    speed: float = Field(1.0, ge=0.5, le=2.0)
    noise_scale: float = Field(0.667, ge=0, le=1.2)
    noise_w: float = Field(0.8, ge=0, le=1.5)
    pause_ms: int = Field(200, ge=0, le=1500)
    loudness: float = Field(-16.0, ge=-30, le=-10)


class VoiceStyle(BaseModel):
    preset: Literal[tuple(VOICE_PRESETS)] = "default"
    fine_tune: bool = False
    custom: VoiceParams = Field(default_factory=VoiceParams)


class Settings(BaseModel):
    """Trường nào không gửi (hoặc null) thì giữ nguyên giá trị đang có."""
    phrases: Optional[List[Phrase]] = Field(None, max_length=50)
    stop_hotkey: Optional[str] = Field(None, max_length=60)
    hotkeys_enabled: Optional[bool] = None
    overlay: Optional[OverlayStyle] = None
    english_words: Optional[bool] = None
    pronunciations: Optional[List[Pronunciation]] = Field(None, max_length=500)
    abbreviations: Optional[List[Abbreviation]] = Field(None, max_length=500)
    voice: Optional[VoiceStyle] = None


class PhoneBody(BaseModel):
    """Trường nào không gửi thì giữ nguyên; adapter = null là tự chọn mạng."""
    enabled: Optional[bool] = None
    adapter: Optional[str] = Field(None, max_length=200)


# ---- config.json -----------------------------------------------------------------------
class AppConfig(BaseModel):
    """Toàn bộ config.json sau khi đã ghép giá trị mặc định. Khóa lạ được giữ nguyên (tương thích ngược)."""
    model_config = ConfigDict(extra="allow")

    host: str = Field(..., min_length=1)
    port: int = Field(..., ge=1, le=65535)
    pin: str = Field(..., min_length=4, max_length=100)
    phone_access: bool
    phone_adapter: Optional[str] = None
    model_path: str
    output_device: Optional[Union[int, str]] = None
    speed: float = Field(..., gt=0.2, le=3)
    max_chars: int = Field(..., ge=10, le=5000)
    max_queue: int = Field(..., ge=1, le=100)
    log_latency: bool
    theme: Literal["dark", "light"] = "dark"
    history_path: Optional[str] = None
    history_days: Optional[int] = Field(None, ge=1, le=36500)
    phrases: List[Phrase] = Field(..., max_length=50)
    stop_hotkey: str = Field("", max_length=60)
    hotkeys_enabled: bool
    overlay: OverlayStyle
    english_words: bool
    pronunciations: List[Pronunciation] = Field(..., max_length=500)
    abbreviations: List[Abbreviation] = Field(..., max_length=500)
    voice: VoiceStyle


class ConfigError(ValueError):
    """config.json có giá trị sai; thông báo đã viết sẵn cho người dùng."""


def validate_config(cfg, path=""):
    """Trả cấu hình đã ép về đúng kiểu ("8765" -> 8765, "false" -> False)."""
    try:
        return AppConfig.model_validate(cfg).model_dump()
    except ValidationError as exc:
        lines = [f"  - {'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
        raise ConfigError(f"config.json không hợp lệ ({path}):\n" + "\n".join(lines)) from None
