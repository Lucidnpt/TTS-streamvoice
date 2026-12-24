"""Chuẩn hóa văn bản và chia thành các đoạn ngắn để phát sớm, phụ đề từng câu."""
import re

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


def normalize(text, max_chars=400):
    """Bỏ ký tự điều khiển, gộp khoảng trắng, cắt theo độ dài tối đa."""
    text = " ".join(_CONTROL.sub(" ", text).split())
    return text[:max_chars].strip()


def _sentences(text):
    out = []
    for part in _SENT_END.split(text):
        if out and part and (_TITLE_END.search(out[-1]) and part[0].isupper()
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
