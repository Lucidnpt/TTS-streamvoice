"""Hợp đồng giữa các tầng (mẫu Strategy).

Speaker chỉ làm việc với hai giao diện dưới đây, nên có thể thay engine (Piper, engine giả khi chạy
thử, một engine TTS khác) hay thiết bị phát (VB-CABLE, không phát) mà không sửa Speaker.
"""
from typing import Callable, Iterable, Optional, Protocol, runtime_checkable

import numpy as np


@runtime_checkable
class TTSEngine(Protocol):
    sample_rate: int
    params: dict            # thông số giọng đang có hiệu lực (speed, noise_scale, noise_w, pause_ms, loudness)

    def synthesize(self, text: str, params: Optional[dict] = None) -> np.ndarray:
        """Một đoạn văn bản -> âm thanh mono float32."""

    def caption_text(self, text: str) -> str:
        """Chữ hiện trên phụ đề cho đoạn văn bản đó."""

    def set_pronunciations(self, entries: Iterable[dict], english_words: bool,
                           abbreviations: Iterable[dict] = ()) -> None:
        """Cập nhật từ điển cách đọc và từ viết tắt (gọi được từ luồng khác)."""

    def default_reading(self, word: str) -> str:
        """Cách đọc mặc định của một từ tiếng Anh, chuỗi rỗng nếu không áp dụng."""


@runtime_checkable
class AudioSink(Protocol):
    def prepare(self, sample_rate: int) -> None:
        """Mở sẵn thiết bị để lần phát đầu không bị trễ."""

    def play(self, audio: np.ndarray, sample_rate: int, should_stop: Callable[[], bool]) -> bool:
        """Phát hết thì trả True; should_stop() trả True giữa chừng thì dừng và trả False."""

    def latency_ms(self) -> int:
        ...

    def close(self) -> None:
        ...
