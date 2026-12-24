"""Xử lý văn bản: chia câu, đọc số, viết tắt, nhận diện và Việt hóa từ tiếng Anh."""
import pytest

from backend.pronounce import Abbreviations, Pronouncer, classify, is_vi_syllable
from backend.spoken import end_sentence, expand_numbers, expand_units, int_to_words, strip_emoji, tidy_punctuation
from backend.text_utils import normalize, split_segments


# ---- text_utils ----------------------------------------------------------------------
def test_normalize_strips_control_chars_and_truncates():
    assert normalize("a\x00b\n\n  c") == "a b\nc"
    assert normalize("x" * 500, 10) == "x" * 10


def test_split_by_sentence():
    assert split_segments("Xin chào! Bạn khỏe không? Tốt.") == ["Xin chào!", "Bạn khỏe không?", "Tốt."]


def test_split_long_sentence_keeps_every_word():
    long = ", ".join(["một hai ba bốn năm"] * 12)
    segs = split_segments(long, max_chars=60)
    assert all(len(s) <= 60 for s in segs)
    assert " ".join(segs).replace(",", "").split() == long.replace(",", "").split()


# ---- spoken: số, đơn vị, emoji -------------------------------------------------------
@pytest.mark.parametrize("n, words", [
    ("0", "không"), ("5", "năm"), ("15", "mười lăm"), ("21", "hai mươi mốt"), ("105", "một trăm lẻ năm"),
    ("1005", "một nghìn không trăm lẻ năm"), ("2000000", "hai triệu"), ("0912", "không chín một hai"),
])
def test_int_to_words(n, words):
    assert int_to_words(n) == words


@pytest.mark.parametrize("text, spoken", [
    ("20k", "hai mươi nghìn"),
    ("20h30", "hai mươi giờ ba mươi phút"),
    ("50%", "năm mươi phần trăm"),
    ("ngày 2/9", "ngày hai tháng chín"),
    ("4K", "bốn ca"),
])
def test_expand_units(text, spoken):
    assert expand_units(text) == spoken


def test_expand_numbers_skips_raw_phonetics():
    assert expand_numbers("1.000.000 người") == "một triệu người"
    assert expand_numbers("[[a 1]] 2") == "[[a 1]] hai"


def test_emoji_and_punctuation():
    assert strip_emoji("hay quá 😀 :))") == "hay quá"
    assert tidy_punctuation("ừ... được!!!") == "ừ, được!"
    assert end_sentence("xin chào") == "xin chào."
    assert end_sentence("😀") == ""


# ---- pronounce -----------------------------------------------------------------------
def test_vietnamese_syllables():
    assert is_vi_syllable("người") and is_vi_syllable("quốc") and not is_vi_syllable("skill")


def test_classify_words():
    assert classify("được", accented=True) == "vi"
    assert classify("skill", accented=True) == "en"
    assert classify("can", accented=False) == "maybe"         # trùng cả hai tiếng


def test_abbreviations_whole_word_case_insensitive():
    a = Abbreviations([{"word": "mn", "full": "mọi người"}, {"word": "ko", "full": "không"}])
    assert a.apply("Chào MN, ko sao") == "Chào mọi người, không sao"
    assert a.apply("mnx konnichiwa") == "mnx konnichiwa"


def test_pronouncer_uses_lexicon_and_user_dictionary():
    p = Pronouncer()
    assert p.apply("Bạn có skill tốt đấy") == "Bạn có xì kiu tốt đấy"
    p.update([{"word": "skill", "reading": "kỹ năng"}], True)
    assert p.apply("Bạn có skill tốt đấy") == "Bạn có kỹ năng tốt đấy"
    p.update([], False)                                   # tắt Việt hóa: giữ nguyên chữ
    assert p.apply("Bạn có skill tốt đấy") == "Bạn có skill tốt đấy"
