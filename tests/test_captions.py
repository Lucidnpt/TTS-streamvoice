"""Phụ đề: từ viết tắt hiện đầy đủ, mặt cười và emoji vẫn hiện (nhưng không được đọc)."""
import time

import pytest

from backend.config import DEFAULT_ABBREVIATIONS
from backend.pronounce import Abbreviations
from backend.speaker import Speaker
from backend.text_utils import normalize, split_segments, strip_emoji
from backend.tts_engine import FakeEngine

from .conftest import SlowSink, wait_until


@pytest.mark.parametrize("face", [
    ":)", ":))", ":)))", ":>", ":>>", ":>>>", ":<", ":<<", ":(((", "=))", "=)))", ":D", ":v", ":3", ":'(", ":-)", ":o", ":|",
    "^^", "^_^", "T_T", "T.T", "-_-", "=.=", ">.<", ">:(", "<3", "</3", "xD", "XDDD", "o_o", "😂", "❤️", "👨‍👩‍👧"])
def test_faces_are_not_spoken(face):
    assert strip_emoji(f"hay quá {face}") == "hay quá"
    assert strip_emoji(f"hay {face} quá") == "hay quá"
    assert strip_emoji(face) == ""


@pytest.mark.parametrize("text", ["tỉ số 2:3", "tỉ số 2 :3 nhé", "lúc 20:30", "vd: a, b", "(hay lắm)", "a-b", "email a@b.vn",
                                  "TT Huế", "x < 5", "tên: Nam"])
def test_normal_text_is_untouched(text):
    assert strip_emoji(text) == text


def test_glued_faces_are_not_spoken():
    assert strip_emoji("vui:)))") == "vui" and strip_emoji("vui:>>") == "vui"


def test_face_stays_with_its_sentence():
    assert split_segments("Vui ghê!!! :))) Chơi tiếp nào") == ["Vui ghê!!! :)))", "Chơi tiếp nào"]
    assert split_segments("Hay quá. :>> 😂") == ["Hay quá. :>> 😂"]
    assert split_segments(":)))") == [":)))"]
    assert split_segments(":)) đi thôi. Nhanh!") == [":)) đi thôi.", "Nhanh!"]


def test_caption_expands_abbreviations():
    cap = Abbreviations(DEFAULT_ABBREVIATIONS).caption
    assert cap("chào mn :)))") == "chào mọi người :)))"
    assert cap("Mn ơi, ko sao đâu :>>") == "Mọi người ơi, không sao đâu :>>"
    assert cap("20k nha, skill tốt") == "20k nha, skill tốt"                    # số, tiếng Anh giữ như đã gõ
    assert cap("ko xem https://a.vn/ko/mn nha mn") == "không xem https://a.vn/ko/mn nha mọi người"
    assert Abbreviations().caption("ko") == "ko"


@pytest.fixture
def run():
    emitted, sink, engine = [], SlowSink(0.01), FakeEngine()
    engine.set_pronunciations([], True, DEFAULT_ABBREVIATIONS)
    sp = Speaker(engine, sink, emitted.append)
    yield sp, emitted, sink
    sp.close()


def captions(emitted):
    return [e["text"] for e in emitted if e["type"] == "caption"]


def idle(sp):
    return lambda: sp.status()["state"] == "idle"


def test_captions_end_to_end(run):
    sp, emitted, sink = run
    jobs = []
    sp.add_listener(lambda event, job: jobs.append((event, job["text"])))
    sp.submit("Chào mn! :))) ko sao :>>")
    assert wait_until(idle(sp))
    assert captions(emitted) == ["Chào mọi người! :)))", "không sao :>>"]
    assert len(sink.played) == 2
    assert jobs[-1] == ("done", "Chào mn! :))) ko sao :>>")                     # lịch sử giữ chữ gốc


def test_face_only_message_shows_silently(run, monkeypatch):
    monkeypatch.setattr("backend.speaker.SILENT_CAPTION_S", 0.2)
    sp, emitted, sink = run
    t = time.perf_counter()
    sp.submit(":)))")
    sp.submit("😂")
    assert wait_until(idle(sp))
    assert captions(emitted) == [":)))", "😂"] and not sink.played
    assert time.perf_counter() - t >= 0.4                                       # câu sau không đè mất ngay


def test_stop_ends_silent_caption(run):
    sp, emitted, _ = run
    sp.submit(":)))")
    assert wait_until(lambda: captions(emitted))
    t = time.perf_counter()
    sp.stop()
    sp.submit("alo")
    assert wait_until(lambda: "alo" in captions(emitted)) and time.perf_counter() - t < 1


# ---- xuống dòng = nghỉ như dấu chấm -------------------------------------------------------------
@pytest.mark.parametrize("typed, expected", [
    ("Chào mn\nhôm nay chơi game", ["Chào mn", "hôm nay chơi game"]),
    ("một\r\n\r\n  hai  \n", ["một", "hai"]),                                 # dòng trống không nghỉ thêm
    ("Một.\nHai", ["Một.", "Hai"]),
    ("vui quá\n:)))\nđi thôi", ["vui quá :)))", "đi thôi"]),
    ("ở TP.\nHôm nay", ["ở TP.", "Hôm nay"]),
    ("một hai", ["một hai"]),
])
def test_new_line_splits_like_a_period(typed, expected):
    assert split_segments(normalize(typed)) == expected


def test_new_line_pause_equals_period_pause():
    def total(text):
        sink = SlowSink(0.01)
        sp = Speaker(FakeEngine(), sink, lambda e: None)
        try:
            sp.submit(text)
            assert wait_until(idle(sp))
            return sink.played
        finally:
            sp.close()
    line, period, plain = total("abc\ndef"), total("abc. def"), total("abc def")
    letter = int(FakeEngine.sample_rate * 0.06)
    pause = int(FakeEngine.sample_rate * FakeEngine.params["pause_ms"] / 1000)
    assert len(plain) == 1 and len(line) == len(period) == 2
    assert abs(line[0] - 3 * letter - pause) < 10 and abs(period[0] - 4 * letter - pause) < 10
