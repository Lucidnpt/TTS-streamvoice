"""Chuẩn hóa văn bản và chia thành các đoạn ngắn để phát sớm, phụ đề từng câu."""
import re
import unicodedata

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_SENT_END = re.compile(r"(?<=[.!?…])\s+")
# Chức danh, địa danh viết tắt có dấu chấm: không phải hết câu. "Q. 1", "P. 5" chỉ tính khi đứng trước số.
TITLES = {"TP": "thành phố", "Tp": "thành phố", "PGS": "phó giáo sư", "GS": "giáo sư", "ThS": "thạc sĩ",
          "TS": "tiến sĩ", "BS": "bác sĩ"}
_TITLE_END = re.compile(rf"(?<!\w)(?:{'|'.join(TITLES)})\.$")
_WARD_END = re.compile(r"(?<!\w)[QP]\.$")
# Có http(s)://, www. hoặc đường dẫn phía sau tên miền; "shopee.vn" đứng một mình vẫn đọc bình thường.
LINK = re.compile(r"(?<![\w@.])(?:(?i:https?://|www\.)\S+|(?:[a-zA-Z0-9-]+\.)+[a-z]{2,}/\S*)")
_CLAUSE = re.compile(r"(?<=[,;:])\s+")


# Mặt cười gõ bằng dấu. Dạng ngắn phải đứng riêng (không dính chữ, số); dạng lặp ":))", ":>>" được dính vào chữ.
_FACE = re.compile(r"""
    (?<!\w)(?:
        >?[:=;]['-]?[()\[\]DPpvV]+  | [:;]['-]?(?:[<>]+|[oO*|/\\])  | (?<!\d\s):3+
      | \^[_.]*\^+ | </?3+ | [xX]D+ | T[_.]+T | [oO][_.][oO] | >[_.]+< | -[_.]+- | =[_.]+= | \._+\. | @@+
    )(?!\w)
  | [:=;]['-]?[()]{2,} | [:;]['-]?(?:>{2,}|<{2,})
""", re.X)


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


def normalize(text, max_chars=400):
    """Bỏ ký tự điều khiển, gộp khoảng trắng, cắt theo độ dài tối đa. Giữ chỗ xuống dòng, bỏ dòng trống."""
    lines = (" ".join(_CONTROL.sub(" ", line).split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)[:max_chars].strip()


def _leading_faces(text):
    """Tách mặt cười, emoji ở đầu: ":))) đi thôi" -> (":)))", "đi thôi")."""
    words = text.split(" ")
    n = 0
    while n < len(words) and not strip_emoji(words[n]):
        n += 1
    return " ".join(words[:n]), " ".join(words[n:])


def _sentences(text):
    """Hết câu khi gặp dấu kết câu hoặc xuống dòng, nên xuống dòng cũng được nghỉ như dấu chấm."""
    out = []
    parts = [(part, i == 0) for line in text.split("\n") for i, part in enumerate(_SENT_END.split(line))]
    for part, new_line in parts:
        if out:                                       # "Vui ghê! :))) Đi thôi": mặt cười thuộc về câu trước
            faces, part = _leading_faces(part)
            if faces:
                out[-1] += " " + faces
            if not part:
                continue
        if out and part and not new_line and (_TITLE_END.search(out[-1]) and part[0].isupper()
                             or _WARD_END.search(out[-1]) and part[0].isdigit()):
            out[-1] += " " + part                     # "TP. Hồ Chí Minh": vẫn cùng một câu
        else:
            out.append(part)
    return out


def split_segments(text, max_chars=140):
    """Chia theo câu; câu quá dài thì chia tiếp theo dấu phẩy, cuối cùng theo từ."""
    pieces = []
    for sentence in _sentences(text):
        sentence = sentence.strip()
        if len(sentence) <= max_chars:
            pieces.append(sentence)
            continue
        buf = ""
        for part in _CLAUSE.split(sentence):
            if buf and len(buf) + 1 + len(part) > max_chars:
                pieces.append(buf)
                buf = part
            else:
                buf = f"{buf} {part}".strip()
        pieces.append(buf)

    segments = []
    for piece in pieces:
        while len(piece) > max_chars:                 # không có dấu phẩy: cắt theo từ
            cut = piece.rfind(" ", 0, max_chars)
            if cut <= 0:
                link = LINK.match(piece)              # không cắt đôi đường link: nửa sau sẽ bị đọc từng chữ
                cut = link.end() if link else max_chars
            segments.append(piece[:cut].strip())
            piece = piece[cut:].strip()
        if piece:
            segments.append(piece)
    return segments


if __name__ == "__main__":      # python -m backend.text_utils
    demo = "Hello everyone, welcome to my stream! Thanks for the follow. " + "This is a very long sentence, " * 8
    for seg in split_segments(normalize(demo)):
        print(f"{len(seg):>4} | {seg}")
