"""Cách đọc từ tiếng Anh lẫn trong câu tiếng Việt.

Giọng tiếng Việt chưa học các tổ hợp âm tiếng Anh, nên từ tiếng Anh được viết lại bằng âm tiết Việt
trước khi tổng hợp ("animation" -> "a ni mây sần"). Phụ đề không bị ảnh hưởng. Thứ tự ưu tiên:
từ điển người dùng, loanwords_vi.txt, rồi tự chuyển từ phiên âm Anh.
"""
import re
import threading
import unicodedata
from pathlib import Path

from .text_utils import LINK

# Vần tiếng Việt đã bỏ dấu (ă, â -> a; ê -> e; ô, ơ -> o; ư -> u).
_RIMES = set("""
a ac ach ai am an ang anh ao ap at au ay
e ec ech em en eng enh eo ep et eu
i ia ich iec iem ien ieng iep iet ieu im in inh ip it iu
o oa oac oach oai oam oan oang oanh oao oap oat oay oc oe oen oeo oet oi om on ong ooc oong op ot
u ua uan uang uat uay uc ue uech uenh ui um un ung uo uoc uoi uom uon uong uop uot uou up ut uu
uy uya uych uyen uyet uynh uyt uyu
y yem yen yet yeu
""".split())
_ONSET = re.compile(r"^(ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnrstvx])?(.*)$")
_STOP = re.compile(r"(?:c|ch|p|t)$")
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
_RAW = re.compile(r"(\[\[.*?\]\])")

# Từ viết giống âm tiết Việt; chỉ đọc kiểu Anh khi nằm giữa hai từ tiếng Anh.
_EN_FUNCTION = set("a an can do go he i in it me my no not on so the to too up us".split())

_LETTERS = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "ây", "bi", "xi", "đi", "i", "ép", "di", "hát", "ai", "giây", "cây", "eo", "em", "en", "ô", "bi", "kiu", "a",
    "ét", "ti", "diu", "vi", "đắp liu", "ích", "oai", "dét")))


def load_lexicon(path=Path(__file__).with_name("loanwords_vi.txt")):
    table = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        word, eq, reading = line.partition("=")
        if eq and not line.startswith("#"):
            table[word.strip().lower()] = reading.strip()
    return table


LEXICON = load_lexicon()


def _split_marks(word):
    """Trả (chữ không dấu, các dấu tổ hợp); đ được coi là có dấu."""
    word = word.lower()
    nfd = unicodedata.normalize("NFD", word.replace("đ", "d"))
    marks = "".join(c for c in nfd if unicodedata.combining(c))
    if "đ" in word:
        marks += "đ"
    return "".join(c for c in nfd if not unicodedata.combining(c)), marks


def is_vi_syllable(word):
    base, _ = _split_marks(word)
    onset, rime = _ONSET.match(base).groups()
    if rime in _RIMES:
        return True
    # "gi", "gìn", "quốc": chữ i/u vừa thuộc phụ âm đầu vừa thuộc vần
    return (onset == "gi" and "i" + rime in _RIMES) or (onset == "qu" and "u" + rime in _RIMES)


def classify(word, accented):
    """'vi', 'en', hoặc 'maybe' (trùng cả hai tiếng). accented: câu có chữ mang dấu tiếng Việt."""
    base, marks = _split_marks(word)
    if marks:
        return "vi"
    if len(word) == 1 and base not in _EN_FUNCTION:     # "nhóm B": để giọng đọc tên chữ cái tiếng Việt
        return "vi"
    if not is_vi_syllable(word):
        return "en"
    if accented and _STOP.search(base):     # tiếng Việt: vần tận cùng c/ch/p/t luôn có dấu sắc hoặc nặng
        return "en"
    return "maybe" if base in _EN_FUNCTION else "vi"


# ---- phiên âm Anh (espeak en-us) -> âm tiết Việt -----------------------------------
# Mỗi nguyên âm: (vần mở, {phụ âm cuối: vần}); phụ âm cuối không có trong bảng thì dùng vần mở.
def _rimes(open_, m="", n="", ng="", p="", t="", k="", l=""):
    return open_, {c: r for c, r in zip("mnŋptkl", (m, n, ng, p, t, k, l)) if r}


_I = _rimes("i", "im", "in", "inh", "íp", "ít", "ích", "iu")
_E = _rimes("e", "em", "en", "eng", "ép", "ét", "éc", "eo")
_A = _rimes("a", "am", "an", "ang", "áp", "át", "ác", "an")
_O = _rimes("o", "ôm", "on", "ong", "óp", "ót", "óc", "on")
_OO = _rimes("ô", "ôm", "ôn", "ông", "ốp", "ốt", "ốc", "ôn")
_U = _rimes("u", "um", "un", "ung", "úp", "út", "úc", "un")
_UH = _rimes("ơ", "ăm", "ăn", "ăng", "ắp", "ắt", "ắc", "ân")
_ER = _rimes("ơ", "ơm", "ơn", "ơn", "ớp", "ớt", "ớt", "ơn")
_SCHWA = _rimes("ơ", "ầm", "ần", "ần", "ớp", "ớt", "ấc", "ồ")
_EY = _rimes("ây", "êm", "ên", "ên", "ếp", "ết", "ếch", "êu")
_VOWELS = {
    "aɪɚ": _rimes("ai ơ"), "aɪə": _rimes("ai ơ"), "aʊɚ": _rimes("ao ơ"), "juː": _rimes("iu"), "ju": _rimes("iu"),
    "ɑːɹ": _A, "ɔːɹ": _O, "oːɹ": _O, "ɛɹ": _E, "ɪɹ": _rimes("ia"), "ʊɹ": _rimes("ua"), "iə": _rimes("i ơ"),
    "eɪ": _EY, "aɪ": _rimes("ai"), "aʊ": _rimes("ao"), "ɔɪ": _rimes("oi"), "oʊ": _OO,
    "iː": _I, "uː": _U, "ɑː": _O, "ɔː": _O, "ɜː": _ER, "ɪ": _I, "i": _I, "ᵻ": _I, "ɛ": _E, "e": _E, "æ": _A, "a": _A,
    "ɑ": _O, "ɔ": _O, "ɒ": _O, "o": _OO, "ʊ": _U, "u": _U, "ʌ": _UH, "ə": _SCHWA, "ɐ": _SCHWA, "ɚ": _ER, "ɝ": _ER,
}
_CODA = {"m": "m", "n": "n", "ŋ": "ŋ", "l": "l", "p": "p", "b": "p", "f": "p", "v": "p", "k": "k", "ɡ": "k",
         **dict.fromkeys(("t", "d", "ɾ", "s", "z", "ʃ", "ʒ", "tʃ", "dʒ", "θ", "ð"), "t")}
_ONSETS = {"b": "b", "p": "b", "t": "t", "ɾ": "t", "d": "đ", "k": "c", "ɡ": "g", "f": "ph", "v": "v", "θ": "th", "ð": "đ",
           "s": "x", "z": "d", "ʃ": "s", "ʒ": "gi", "tʃ": "ch", "dʒ": "gi", "m": "m", "n": "n", "ŋ": "ng", "l": "l",
           "ɹ": "r", "h": "h", "w": "u", "j": "d"}
_UNITS = re.compile("|".join(sorted([*_VOWELS, *_ONSETS], key=len, reverse=True)))


_W_O = {"o": "oa", "on": "oan", "ong": "oang", "ót": "oát", "óc": "oác"}


def _join(onset, rime):
    """Ghép âm đầu với vần theo chính tả; tránh các âm giọng chưa học ("ghi", "gi" + i)."""
    front = _split_marks(rime)[0][0] in "ie"
    if onset == "u":                                    # /w/
        if rime[0] in "aá" or rime in _W_O:
            return _W_O.get(rime, "o" + rime)
        if rime[0] in "ií" and rime != "iu":
            return "u" + ("y" if rime[0] == "i" else "ý") + rime[1:]
        if rime[0] in "eé":
            return "o" + rime
        return "uây" if rime == "ây" else "u " + rime
    if onset == "qu":
        return "quy" + rime[1:] if rime[0] == "i" else "qu" + rime
    if front and onset == "c":
        return "k" + rime
    if front and onset == "ng":
        return "ngh" + rime
    if front and onset == "g":
        return "gh" + {"i": "ê", "im": "êm", "in": "ên", "inh": "ên", "iu": "êu", "ia": "ê ơ",
                       "íp": "ếp", "ít": "ết", "ích": "ếch"}.get(rime, rime)
    if onset == "gi" and _split_marks(rime)[0][0] == "i":
        return "d" + rime
    return onset + rime


def ipa_to_vi(ipa):
    """Một từ: 'skˈɪl' -> 'xì kiu'. Trả '' nếu không có nguyên âm."""
    units = _UNITS.findall(re.sub("[ˈˌʲ\u0329]", "", ipa).replace("ʔ", "t").replace("ɫ", "l"))
    nuclei = [i for i, u in enumerate(units) if u in _VOWELS]
    if not nuclei:
        return ""
    out, onset = [], units[:nuclei[0]]
    for n, i in enumerate(nuclei):
        # âm đầu: phụ âm cuối cùng ghép với vần, các phụ âm trước thành âm tiết phụ ("xì", "cờ")
        if onset[-2:] == ["t", "ɹ"]:
            onset[-2:] = ["tr"]
        elif onset[-2:] == ["k", "w"]:
            onset[-2:] = ["qu"]
        for c in onset[:-1]:
            out.append("xì" if c in ("s", "z", "ʃ") else _join(_ONSETS[c], "ờ"))
        head = _ONSETS.get(onset[-1], onset[-1]) if onset else ""      # "tr", "qu" giữ nguyên
        end = nuclei[n + 1] if n + 1 < len(nuclei) else len(units)
        cons = units[i + 1:end]
        if units[i].endswith("ɹ") and not cons and end < len(units):
            cons = ["ɹ"]                                # "forest": ɔːɹ + ɪ, r đọc sang âm tiết sau
        if end == len(units):
            coda, onset = cons, []
        else:
            take = 1
            if len(cons) >= 2 and cons[-1] in ("ɹ", "l", "w") and cons[-2] in "p b t d k ɡ f θ".split():
                take = 2
            if len(cons) > take and cons[-take - 1] == "s" and cons[-take] in ("p", "t", "k"):
                take += 1
            coda, onset = cons[:-take], cons[-take:]
        open_, closed = _VOWELS[units[i]]
        final = next((_CODA[c] for c in coda if c in _CODA), None)
        rime = closed.get(final, open_)
        if units[i] in ("juː", "ju"):
            head = head or "d"
        out.append(_join(head, rime) if head else rime)
    return " ".join(out)


def _espeak_lock():
    """espeak dùng chung trạng thái toàn cục, nên phải dùng chung khóa với Piper."""
    from piper import voice
    return getattr(voice, "_ESPEAK_PHONEMIZER_LOCK", _LOCK)


_LOCK = threading.Lock()


def _key(text):
    return " ".join(unicodedata.normalize("NFC", text).lower().split())


def _phrase_pattern(keys):
    """Khớp nguyên từ, không phân biệt hoa thường, cụm dài trước. None nếu không có gì để khớp."""
    if not keys:
        return None
    alts = "|".join(map(re.escape, sorted(keys, key=len, reverse=True)))
    return re.compile(rf"(?<!\w)(?:{alts})(?!\w)", re.IGNORECASE)


class Abbreviations:
    """Đổi từ viết tắt thành cụm đầy đủ ("mn" -> "mọi người"), dùng cho mọi giọng."""

    def __init__(self, entries=()):
        self.update(entries)

    def update(self, entries):
        table = {_key(e["word"]): " ".join(e["full"].split()) for e in entries if _key(e["word"])}
        self._state = (table, _phrase_pattern(table))

    def apply(self, text):
        table, pattern = self._state
        if not pattern:
            return text
        text = unicodedata.normalize("NFC", text)
        return pattern.sub(lambda m: table[_key(m.group())], text)

    def caption(self, text):
        """Như apply(), dành cho phụ đề: giữ chữ hoa đầu ("Mn ơi" -> "Mọi người ơi") và không đụng vào đường link."""
        table, pattern = self._state
        if not pattern:
            return text

        def one(m):
            full = table[_key(m.group())]
            return full[:1].upper() + full[1:] if m.group()[0].isupper() else full

        out, pos = [], 0
        text = unicodedata.normalize("NFC", text)
        for link in LINK.finditer(text):
            out += [pattern.sub(one, text[pos:link.start()]), link.group()]
            pos = link.end()
        return "".join(out) + pattern.sub(one, text[pos:])


class Pronouncer:
    def __init__(self, entries=(), enabled=True):
        self._espeak = None
        self._cache = {}
        self.update(entries, enabled)

    def update(self, entries, enabled):
        """Gọi được từ luồng khác: gán một lần nên apply() luôn thấy một bộ nhất quán."""
        user = {}
        for e in entries:
            key = _key(e["word"])
            if key:
                user[key] = " ".join(e.get("reading", "").split())
        table = {w: r for w, r in LEXICON.items() if " " in w} if enabled else {}      # cụm từ có sẵn
        table.update(user)
        self._state = (table, _phrase_pattern(table), enabled)

    def _ipa(self, word):
        if self._espeak is None:
            from piper.phonemize_espeak import EspeakPhonemizer
            self._espeak = EspeakPhonemizer()
        with _espeak_lock():
            return "".join("".join(s) for s in self._espeak.phonemize("en-us", word))

    def reading(self, phrase):
        """Cách đọc mặc định của một từ hoặc cụm từ tiếng Anh (không xét từ điển người dùng)."""
        phrase = " ".join(unicodedata.normalize("NFC", phrase).replace("’", "'").split())
        if phrase.lower() in LEXICON:
            return LEXICON[phrase.lower()]
        return " ".join(self._word(w) for w in phrase.split())

    def _word(self, word):
        low = word.lower()
        if low in LEXICON:
            return LEXICON[low]
        for suffix in ("'s", "s"):                      # số nhiều, sở hữu: "skills" -> "skill"
            if low.endswith(suffix) and low[:-len(suffix)] in LEXICON:
                return LEXICON[low[:-len(suffix)]]
        letters = _split_marks(word)[0]
        if letters.isalpha() and letters.isascii() and (
                len(word) == 1 or not re.search("[aeiouy]", letters)
                or len(word) <= 3 and word.isupper() and not is_vi_syllable(word)):
            return " ".join(_LETTERS[c] for c in letters)       # viết tắt: đọc từng chữ cái
        if low not in self._cache:
            if len(self._cache) > 5000:
                self._cache.clear()
            self._cache[low] = ipa_to_vi(self._ipa(low)) or word
        return self._cache[low]

    def apply(self, text, accents_from=None):
        """accents_from: câu gốc để xét có gõ dấu hay không, khi `text` đã được đổi số thành chữ."""
        table, pattern, enabled = self._state
        text = unicodedata.normalize("NFC", text).replace("\u00d0", "Đ").replace("’", "'")   # Ð kiểu cũ trông giống Đ
        accented = any(_split_marks(w)[1] for w in _WORD.findall(
            text if accents_from is None else accents_from))

        # Mỗi phần: [loại, chữ]; loại 'fixed' đã xong, 'en' cần đổi cách đọc, còn lại giữ nguyên.
        parts = []
        for chunk in _RAW.split(text):                  # [[phiên âm]] người dùng tự gõ: để nguyên cho Piper
            if chunk.startswith("[["):
                parts.append(["fixed", chunk])
                continue
            pos = 0
            for m in pattern.finditer(chunk) if pattern else ():
                parts += self._tokens(chunk[pos:m.start()], accented, enabled)
                reading = table[" ".join(m.group().lower().split())]
                parts.append(["en", m.group(), reading or self.reading(m.group())])
                pos = m.end()
            parts += self._tokens(chunk[pos:], accented, enabled)

        self._resolve_maybe(parts)
        out, after_en = "", False
        for part in parts:
            value = part[1]
            if part[0] == "en":
                value = part[2] if len(part) > 2 else self._word(value)
                if out and out[-1].isalnum():
                    out += " "
            elif after_en and value[:1].isdigit():      # "mp3" -> "em bi 3"
                out += " "
            out += value
            after_en = part[0] == "en"
        return out

    @staticmethod
    def _tokens(chunk, accented, enabled):
        out, pos = [], 0
        for m in _WORD.finditer(chunk):
            if m.start() > pos:
                out.append(["sep", chunk[pos:m.start()]])
            out.append([classify(m.group(), accented) if enabled else "vi", m.group()])
            pos = m.end()
        if pos < len(chunk):
            out.append(["sep", chunk[pos:]])
        return out

    @staticmethod
    def _resolve_maybe(parts):
        """Dãy từ 'maybe' liền nhau thành tiếng Anh khi hai đầu đều là từ tiếng Anh."""
        words = [p for p in parts if p[0] != "sep"]
        i = 0
        while i < len(words):
            j = i
            while j < len(words) and words[j][0] == "maybe":
                j += 1
            if j > i:
                between = i > 0 and j < len(words) and words[i - 1][0] == "en" and words[j][0] == "en"
                for p in words[i:j]:
                    p[0] = "en" if between else "vi"
            i = max(j, i + 1)


if __name__ == "__main__":      # python -m backend.pronounce "câu cần thử"
    import sys

    sys.stdout.reconfigure(encoding="utf-8")
    print(Pronouncer().apply(" ".join(sys.argv[1:]) or "animation này thú vị đấy"))
