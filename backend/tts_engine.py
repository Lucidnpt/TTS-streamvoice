"""Lớp bọc Piper. FakeEngine dùng cho --dry-run (không cần model)."""
import time

import numpy as np

from .config import VOICE_PRESETS
from .pronounce import Abbreviations, Pronouncer
from .spoken import (end_sentence, expand_numbers, expand_titles, expand_units, replace_links, strip_emoji,
                     tidy_punctuation)

LINK_VI = "đường link"
PEAK = 0.89     # -1 dBFS: chừa khoảng trống để không vỡ tiếng


def level(audio, loudness):
    """Đưa câu về cùng độ lớn (RMS của phần có tiếng, dBFS), không để đỉnh vượt PEAK."""
    frame = 512
    n = len(audio) // frame * frame
    if not n:
        return audio
    rms = np.sqrt((audio[:n].reshape(-1, frame) ** 2).mean(axis=1))
    voiced = rms[rms > rms.max() * 0.05]
    if not len(voiced) or not rms.max():
        return audio
    gain = 10 ** (loudness / 20) / np.sqrt((voiced ** 2).mean())
    return audio * np.float32(min(gain, PEAK / np.abs(audio).max()))


class PiperEngine:
    """Nạp model một lần, tổng hợp một đoạn văn bản thành mảng float32 mono."""

    def __init__(self, model_path, speed=1.0):
        from piper import PiperVoice, SynthesisConfig

        t0 = time.perf_counter()
        self.voice = PiperVoice.load(model_path)
        self.sample_rate = self.voice.config.sample_rate
        self._config_class, self._speed = SynthesisConfig, speed      # speed trong config.json nhân với speed của kiểu giọng
        self.params = dict(VOICE_PRESETS["default"])
        self.abbreviations = Abbreviations()
        # Chỉ giọng tiếng Việt mới cần xử lý từ tiếng Anh lẫn trong câu.
        self.pronouncer = Pronouncer() if self.voice.config.espeak_voice.split("-")[0] == "vi" else None
        list(self.voice.synthesize("Warm up."))   # khởi động ONNX Runtime
        self.load_seconds = time.perf_counter() - t0

    def set_pronunciations(self, entries, english_words, abbreviations=()):
        self.abbreviations.update(abbreviations)
        if self.pronouncer:
            self.pronouncer.update(entries, english_words)

    def default_reading(self, word):
        return self.pronouncer.reading(word) if self.pronouncer else ""

    def caption_text(self, text):
        """Chữ người dùng gõ, từ viết tắt được viết đầy đủ; số, từ tiếng Anh và mặt cười giữ nguyên."""
        return self.abbreviations.caption(text)

    def spoken_text(self, text):
        """Câu người dùng gõ -> câu đưa cho Piper."""
        text = replace_links(text, LINK_VI if self.pronouncer else "link")      # trước tiên, khi link còn nguyên vẹn
        text = tidy_punctuation(strip_emoji(text))
        text = self.abbreviations.apply(text)       # trước, để cụm đầy đủ có từ tiếng Anh vẫn được Việt hóa
        if self.pronouncer:
            typed = text.replace(LINK_VI, " ")      # xét dấu trên chữ người dùng gõ, không tính chữ vừa thay vào
            text = expand_numbers(self.pronouncer.apply(expand_units(expand_titles(text)), accents_from=typed))
        return end_sentence(text)

    def synthesize(self, text, params=None):
        p = params or self.params
        text = self.spoken_text(text)
        if not text:
            return np.zeros(0, dtype=np.float32)
        # normalize_audio của Piper kéo từng câu lên đỉnh tối đa nên câu to câu nhỏ; dùng level() thay thế.
        config = self._config_class(length_scale=self.voice.config.length_scale / (self._speed * p["speed"]),
                                    noise_scale=p["noise_scale"], noise_w_scale=p["noise_w"], normalize_audio=False)
        chunks = [c.audio_float_array for c in self.voice.synthesize(text, config)]
        return level(np.concatenate(chunks), p["loudness"]) if chunks else np.zeros(0, dtype=np.float32)


class FakeEngine:
    """Sinh im lặng, độ dài tỉ lệ số ký tự (~60 ms/ký tự) để thử toàn bộ luồng."""

    sample_rate = 22050
    params = dict(VOICE_PRESETS["default"])

    def __init__(self):
        self.abbreviations = Abbreviations()

    def set_pronunciations(self, entries, english_words, abbreviations=()):
        self.abbreviations.update(abbreviations)

    def caption_text(self, text):
        return self.abbreviations.caption(text)

    def default_reading(self, word):
        return ""

    def synthesize(self, text, params=None):
        time.sleep(0.05)
        text = strip_emoji(text)
        return np.zeros(int(self.sample_rate * 0.06 * len(text)), dtype=np.float32)


if __name__ == "__main__":      # python -m backend.tts_engine <model.onnx> [câu]
    import sys

    engine = PiperEngine(sys.argv[1])
    text = sys.argv[2] if len(sys.argv) > 2 else "Hello everyone, welcome to my stream."
    t0 = time.perf_counter()
    audio = engine.synthesize(text)
    took = time.perf_counter() - t0
    secs = len(audio) / engine.sample_rate
    print(f"nạp model {engine.load_seconds:.2f}s | {secs:.2f}s audio trong {took:.3f}s (RTF {took / secs:.2f})")
