"""Đổi những thứ khó đọc thành lời: emoji, số, giờ, ngày, tiền, đơn vị; thêm dấu kết câu."""
import re
import unicodedata

from .text_utils import LINK, TITLES

_DIGITS = "không một hai ba bốn năm sáu bảy tám chín".split()
_SCALES = ("", " nghìn", " triệu", " tỷ")

_FACE = re.compile(r"(?<!\w)(?:[:=;]['-]?[()DPpvV]+|\^_*\^|<3|[xX]D+)(?!\w)|[:=;]['-]?[()]{2,}")
_DOTS = re.compile(r"(?:\.{2,}|…+)(?![.…])\s*(?=\S)")
_REPEAT = re.compile(r"([!?])[!?]+")


def strip_emoji(text):
    """Bỏ emoji và mặt cười gõ bằng dấu, nếu không giọng đọc sẽ đọc tên của chúng."""
    text = _FACE.sub(" ", text)
    keep = []
    for c in text:
        cat, code = unicodedata.category(c), ord(c)
        emoji = (cat == "So" and c not in "°©®™") or 0x1F000 <= code <= 0x1FFFF or c in "\u200d\u20e3\ufe0e\ufe0f"
        keep.append(" " if emoji else c)
    text = " ".join("".join(keep).split())
    return re.sub(r"\s+(?=[.,!?])", "", text)


def replace_links(text, word):
    """Đường link -> một từ, giữ dấu câu đứng ngay sau link."""
    def one(m):
        link = m.group()
        return word + link[len(link.rstrip(".,!?;:…)\"'")):]
    return LINK.sub(one, text)


_TITLE = re.compile(rf"(?<!\w)({'|'.join(TITLES)})\.\s*(?=(\w))")


def expand_titles(text):
    """"TP. Hồ Chí Minh" -> "thành phố Hồ Chí Minh", "Q. 1" -> "quận 1"."""
    text = re.sub(r"(?<!\w)TP\.?\s*HCM(?!\w)", "thành phố Hồ Chí Minh", text)
    text = _TITLE.sub(lambda m: TITLES[m[1]] + " " if m[2].isupper() else m.group(), text)
    return re.sub(r"(?<!\w)([QP])\.\s*(?=\d)", lambda m: {"Q": "quận ", "P": "phường "}[m[1]], text)


def tidy_punctuation(text):
    """"!!!" -> "!", dấu ba chấm giữa câu -> dấu phẩy."""
    return _DOTS.sub(", ", _REPEAT.sub(r"\1", text))


def end_sentence(text):
    """Câu không có dấu kết nghe bị cụt: thêm dấu chấm."""
    text = text.rstrip()
    if not any(c.isalnum() for c in text):
        return ""
    if text.endswith("]]"):                 # [[phiên âm]] tự gõ: dấu chấm đứng lẻ sẽ bị đọc thành tiếng
        return text
    core = text.rstrip("\"'”’)")
    if core.endswith((".", "!", "?", "…")):
        return text
    return text.rstrip(",;:- ") + "."


# ---- số tiếng Việt ------------------------------------------------------------------
def _below_1000(n, full):
    """full: đọc đủ hàng trăm ("không trăm lẻ năm") khi phía trước còn nhóm khác."""
    h, t, u = n // 100, n // 10 % 10, n % 10
    out = []
    if h or full:
        out.append(_DIGITS[h] + " trăm")
    if t == 0:
        if u:
            out.append(("lẻ " if out else "") + _DIGITS[u])
    else:
        out.append("mười" if t == 1 else _DIGITS[t] + " mươi")
        if u:
            out.append("mốt" if u == 1 and t > 1 else "lăm" if u == 5 else _DIGITS[u])
    return " ".join(out)


def digits_to_words(s):
    return " ".join(_DIGITS[int(c)] for c in s)


def int_to_words(s):
    """Chuỗi chữ số -> chữ. Số bắt đầu bằng 0 hoặc quá dài (số điện thoại, mã) đọc từng số."""
    if len(s) > 12 or (len(s) > 1 and s[0] == "0"):
        return digits_to_words(s)
    n = int(s)
    if n == 0:
        return _DIGITS[0]
    groups = []
    while n:
        n, g = divmod(n, 1000)
        groups.append(g)
    out = []
    for i in range(len(groups) - 1, -1, -1):
        if groups[i]:
            out.append(_below_1000(groups[i], full=bool(out)) + _SCALES[i])
    return " ".join(out)


def number_to_words(s):
    """'1.000.000', '1,5', '2.0.1', '25' -> chữ."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+|\d{1,3}(?:,\d{3})+", s):
        return int_to_words(re.sub(r"[.,]", "", s))
    parts = re.split(r"([.,])", s)
    out = [int_to_words(parts[0])]
    for sep, frac in zip(parts[1::2], parts[2::2]):
        out += ["phẩy" if sep == "," else "chấm", int_to_words(frac) if len(frac) <= 2 else digits_to_words(frac)]
    return " ".join(out)


_NUM = r"\d+(?:[.,]\d+)*"
_TIGHT = {"k": "nghìn", "K": "nghìn", "tr": "triệu", "M": "triệu", "p": "phút", "s": "giây", "m": "mét", "g": "gam"}
_LOOSE = {"%": "phần trăm", "kg": "ki lô gam", "km": "ki lô mét", "cm": "xen ti mét", "mm": "mi li mét",
          "ms": "mi li giây", "đ": "đồng", "vnđ": "đồng", "vnd": "đồng", "₫": "đồng", "$": "đô", "usd": "đô",
          "gb": "ghê ga bai", "mb": "mê ga bai", "tb": "tê ra bai", "hz": "héc", "°c": "độ xê"}
_UNIT = re.compile(rf"(?<![\w.,])({_NUM})(?:({'|'.join(_TIGHT)})|\s?((?i:{'|'.join(map(re.escape, sorted(_LOOSE, key=len, reverse=True)))})))(?!\w)")
_TIME = re.compile(r"(?<![\w.,:])([01]?\d|2[0-4])(?:(?:h|g|:)([0-5]\d)|h)(?![\w:])")
_DATE = re.compile(r"(?<![\w./-])(\d{1,2})[/-](\d{1,2})(?:[/-](\d{4}))?(?![\w/-])")
_DATE_WORD = re.compile(r"(?:ngày|mùng|hôm|sáng|trưa|chiều|tối|đêm|thứ \w+|chủ nhật)\s*$", re.IGNORECASE)
_NUMBER = re.compile(_NUM)


def expand_units(text):
    """Số có đơn vị, giờ, ngày... -> chữ. Chạy trước khi xử lý từ tiếng Anh để "20k", "5kg" không bị tách."""
    def date(m):
        d, mo, y = m.groups()
        valid = 1 <= int(d) <= 31 and 1 <= int(mo) <= 12
        named = _DATE_WORD.search(text[:m.start()])
        if valid and (y or named or (int(d) > 12 and m.group() != "24/7" and "/" in m.group())):
            words = f"{int_to_words(str(int(d)))} tháng {int_to_words(str(int(mo)))}"
            return words + (f" năm {int_to_words(y)}" if y else "")
        if "/" in m.group() and not y:
            return f"{int_to_words(d)} trên {int_to_words(mo)}"
        return m.group()

    def time(m):
        minute = m.group(2)
        out = int_to_words(str(int(m.group(1)))) + " giờ"
        return out if not minute or minute == "00" else f"{out} {int_to_words(str(int(minute)))} phút"

    def unit(m):
        num, tight, loose = m.groups()
        if tight == "K" and num in ("2", "4", "8"):         # độ phân giải 4K
            return f"{number_to_words(num)} ca"
        return f"{number_to_words(num)} {_TIGHT[tight] if tight else _LOOSE[loose.lower()]}"

    text = _DATE.sub(date, text)
    text = _TIME.sub(time, text)
    text = re.sub(r"(?<!\w)(\d+)tr(\d)(?!\w)",
                  lambda m: f"{int_to_words(m[1])} triệu {_DIGITS[int(m[2])]}", text)          # 1tr5
    text = re.sub(rf"\$({_NUM})(?!\w)", lambda m: f"{number_to_words(m[1])} đô", text)
    text = _UNIT.sub(unit, text)
    text = re.sub(r"(?<!\w)[xX](?=\d+(?!\w))", "nhân ", text)                                  # x2
    text = re.sub(r"(?<=\w)-(?=\d)", " ", text)                       # tỉ số 3-0, covid-19
    text = re.sub(r"(?<![\w)])-(?=\d)", "âm ", text)
    return text.replace("&", " và ")


def expand_numbers(text):
    """Các số còn lại -> chữ, trừ trong [[phiên âm]]."""
    out = []
    for chunk in re.split(r"(\[\[.*?\]\])", text):
        if not chunk.startswith("[["):
            chunk = _NUMBER.sub(lambda m: f" {number_to_words(m.group())} ", chunk)
            chunk = re.sub(r"\s+(?=[.,!?;:)\"])", "", re.sub(r" {2,}", " ", chunk))
        out.append(chunk)
    return "".join(out).strip()
