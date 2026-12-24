import json
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ["STREAMVOICE_HOME"] = tempfile.mkdtemp(prefix="streamvoice-test-")   # không đụng dữ liệu thật

from backend.config import VOICE_PRESETS  # noqa: E402


class TinyEngine:
    """Engine giả cực nhanh: mỗi ký tự = 1 ms âm thanh im lặng. Có thể cho lỗi theo ý muốn."""
    sample_rate = 8000

    def __init__(self, fail_on=None):
        self.params = dict(VOICE_PRESETS["default"], pause_ms=0)
        self.fail_on = fail_on
        self.seen = []

    def synthesize(self, text, params=None):
        self.seen.append((text, params))
        if self.fail_on and self.fail_on in text:
            raise RuntimeError("boom")
        return np.zeros(8 * len(text), dtype=np.float32)

    def caption_text(self, text):
        return text

    def set_pronunciations(self, entries, english_words, abbreviations=()):
        self.pron = (list(entries), english_words, list(abbreviations))

    def default_reading(self, word):
        return ""


class SlowSink:
    """Thiết bị phát giả: 'phát' đúng thời lượng âm thanh nhân hệ số, ngắt được."""

    def __init__(self, factor=1.0):
        self.factor = factor
        self.played = []

    def prepare(self, sample_rate):
        pass

    def play(self, audio, sample_rate, should_stop):
        end = time.perf_counter() + self.factor * len(audio) / sample_rate
        while time.perf_counter() < end:
            if should_stop():
                return False
            time.sleep(0.002)
        self.played.append(len(audio))
        return True

    def latency_ms(self):
        return 0

    def close(self):
        pass


def wait_until(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


@pytest.fixture
def config_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "pin": "4321", "history_path": str(tmp_path / "history.db"),
        "hotkeys_enabled": False, "log_latency": False,
        "phrases": [{"label": "Hi", "text": "Xin chào", "hotkey": ""}],
    }), encoding="utf-8")
    return path
