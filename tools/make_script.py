
import argparse
import json
import random
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import CONFIG_PATH  # noqa: E402

SEEDS_EN = """Welcome to the stream, everyone.
Thanks so much for stopping by today.
Thank you for the follow, I really appreciate it.
Give me one second, I will be right back.
That was an amazing play, well done.
I cannot believe that just happened.
Okay, let me try that again.
Good game, everyone, that was a lot of fun.
Let me read the chat for a moment.
Welcome in, glad you could join us tonight.
We are going to start with something easy.
Does anyone have a suggestion for what to play next?
That is a great question, let me think about it.
I am going to need a little more coffee for this one.
Please be kind to each other in the chat.
Thanks for the gift, you are all too generous.
Oh no, I did not see that coming at all.
We are almost at the end of the level.
Let's see what happens if I go this way.
That was way harder than it looked.
I think we can win this one together.
Sorry about that, my mistake.
Wait, did you hear that noise?
Nice shot, I could not have done it better.
Today we are trying something a little different.
I will be streaming again tomorrow evening.
Thank you all for hanging out with me.
Remember to drink some water and take a break.
That boss fight was a real challenge.
Alright, here we go, wish me luck.
Please remind me if I forget to answer your question.
I love the energy in the chat tonight.
Let me check the settings real quick.
Is the sound okay for everyone?
It looks like we have some new faces today.
I appreciate every single one of you.
We made it, that was incredible.
Let us take a short break and come right back.
This part of the game is my favorite.
Hang on, I think I found a secret passage.
Sorry, I am having a bit of trouble with my microphone.
That is hilarious, thanks for sharing it.
I will answer your question as soon as I can.
Stay safe out there, and see you next time.
Whoa, that was close.
No way, you have to be kidding me.
Let me explain what is going on here.
We are going to try a different strategy this time.
Thank you for the raid, welcome everyone.
Goodnight, everyone, take care of yourselves.""".splitlines()

SEEDS_VI = """Chào mừng mọi người đã đến với buổi phát trực tiếp hôm nay.
Cảm ơn bạn đã theo dõi kênh của mình.
Mọi người chờ mình một chút nhé, mình quay lại ngay.
Pha xử lý vừa rồi đỉnh thật sự.
Mình không thể tin được chuyện vừa xảy ra.
Để mình thử lại lần nữa nhé.
Chơi hay lắm, cảm ơn cả đội.
Để mình đọc bình luận một chút.
Chào mừng bạn đã ghé qua, chúc bạn xem vui vẻ.
Hôm nay mình sẽ bắt đầu bằng một màn dễ.
Có ai muốn gợi ý trò chơi tiếp theo không?
Câu hỏi hay đấy, để mình suy nghĩ một chút.
Mình cần thêm một ly cà phê cho màn này.
Mọi người nhớ giữ văn minh trong phần bình luận nhé.
Cảm ơn món quà của bạn, mọi người tốt với mình quá.
Ôi không, mình không ngờ lại như vậy.
Sắp tới cuối màn chơi rồi.
Thử đi hướng này xem sao nhé.
Màn này khó hơn mình tưởng nhiều.
Mình nghĩ cả đội sẽ thắng được trận này.
Xin lỗi mọi người, đó là lỗi của mình.
Khoan đã, mọi người có nghe thấy tiếng động đó không?
Cú bắn đẹp lắm, mình làm cũng không bằng.
Hôm nay mình sẽ thử một điều hơi khác một chút.
Mai mình sẽ lên sóng lại vào buổi tối nhé.
Cảm ơn mọi người đã ở lại trò chuyện cùng mình.
Nhớ uống nước và nghỉ ngơi một chút nhé.
Trận đánh trùm vừa rồi thật sự rất căng.
Được rồi, bắt đầu thôi, chúc mình may mắn.
Nếu mình quên trả lời câu hỏi của bạn thì nhắc mình nhé.
Mình rất thích không khí trong phòng chat tối nay.
Để mình kiểm tra lại cài đặt một chút.
Âm thanh ổn với mọi người chứ?
Có vẻ hôm nay có nhiều gương mặt mới.
Mình trân trọng từng người trong số các bạn.
Mình làm được rồi, thật không thể tin nổi.
Mình nghỉ giải lao một chút rồi quay lại ngay.
Đây là đoạn mình thích nhất trong trò chơi.
Khoan, hình như mình tìm thấy lối đi bí mật.
Xin lỗi, thiết bị thu âm của mình đang gặp chút trục trặc.
Vui quá, cảm ơn bạn đã chia sẻ điều đó.
Mình sẽ trả lời câu hỏi của bạn ngay khi có thể.
Giữ gìn sức khỏe và hẹn gặp lại lần sau nhé.
Trời ơi, suýt nữa thì thua rồi.
Không thể nào, bạn đang đùa mình đấy à?
Để mình giải thích chuyện gì đang xảy ra ở đây.
Lần này mình sẽ thử một chiến thuật khác.
Cảm ơn bạn đã chia sẻ kênh, chào mừng tất cả mọi người.
Chúc mọi người ngủ ngon, nhớ giữ gìn sức khỏe nhé.
Chào buổi tối, rất vui được gặp lại mọi người.""".splitlines()

_EN_OK = re.compile(r"^[A-Za-z' ,.!?;:-]+$")
_PUNCT = " ,.!?;:'-"
# Âm tiết tiếng Việt hợp lệ (sau khi bỏ dấu): phụ âm đầu + nguyên âm + phụ âm cuối. Loại từ mượn như "game", "email".
_VI_SYL = re.compile(r"^(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnrstvx])?[aeiouy]+(?:ch|ng|nh|[cmnpt])?$")


def _strip_tones(w):
    w = unicodedata.normalize("NFD", w.lower().replace("\u0111", "d"))
    return "".join(c for c in w if not unicodedata.combining(c))


def vi_syllables_ok(s):
    return all(_VI_SYL.match(_strip_tones(w)) for w in re.findall(r"[^\W\d_]+", s))


def clean(s):
    s = unicodedata.normalize("NFC", s)
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u2014", ", ").replace("\u2013", "-")
    s = re.sub(r'["\u201c\u201d_*\[\]()|]', "", s)
    return " ".join(s.split())


def ok_sentence(s, lang):
    words = s.split()
    if not (5 <= len(words) <= 22) or not s[0].isupper() or s[-1] not in ".!?":
        return False
    if any(w.isupper() and len(w) > 1 for w in words):          # CHƯƠNG, tên viết tắt...
        return False
    if lang == "en":
        return bool(_EN_OK.match(s))
    # tiếng Việt: chỉ chữ cái (có dấu) + dấu câu cơ bản, không chữ số, mọi âm tiết hợp lệ (không từ mượn)
    return all(c.isalpha() or c in _PUNCT for c in s) and vi_syllables_ok(s)


def book_sentences(path, lang):
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    start = re.search(r"\*\*\* ?START OF.*?\*\*\*", text)
    end = re.search(r"\*\*\* ?END OF", text)
    if start and end and start.end() < end.start():
        text = text[start.end():end.start()]
    out = set()
    for para in re.split(r"\n\s*\n", text):
        for s in re.split(r"(?<=[.!?])\s+", clean(para)):
            if s and ok_sentence(s, lang):
                out.add(s)
    return sorted(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=["en", "vi"], default="en")
    ap.add_argument("--book", help="file .txt UTF-8 để lấy thêm câu")
    ap.add_argument("--n", type=int, default=450, help="số câu lấy từ file văn bản")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=str(ROOT / "dataset" / "script.txt"))
    args = ap.parse_args()

    lines = []
    cfg = CONFIG_PATH
    if cfg.exists():
        lines += [clean(p["text"]) for p in json.loads(cfg.read_text(encoding="utf-8")).get("phrases", [])]
    lines += SEEDS_VI if args.lang == "vi" else SEEDS_EN
    if args.book:
        pool = book_sentences(args.book, args.lang)
        random.Random(args.seed).shuffle(pool)
        lines += pool[: args.n]
        print(f"Văn bản: lọc được {len(pool)} câu phù hợp, lấy {min(args.n, len(pool))}.")
    seen, final = set(), []
    for s in lines:
        if s and s not in seen:
            seen.add(s)
            final.append(s)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(final) + "\n", encoding="utf-8")
    words = sum(len(s.split()) for s in final)
    rate = 3.0 if args.lang == "vi" else 2.5          # từ (âm tiết) mỗi giây khi đọc
    print(f"Đã ghi {len(final)} câu vào {out} (ước tính {words / rate / 60:.0f} phút khi đọc).")


if __name__ == "__main__":
    main()
