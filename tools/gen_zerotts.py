"""Sinh dữ liệu giọng tiếng Việt bằng ZeroTTS (chạy trên CPU) từ file zip giọng tải ở zeroweight.ai.

    pip install zerotts
    python tools/gen_zerotts.py --voice "C:/duong/dan/Mai-Chi-xxxx.zip" --test 10   # thử giọng -> dataset_test/
    python tools/gen_zerotts.py --voice "C:/duong/dan/Mai-Chi-xxxx.zip"             # sinh toàn bộ -> dataset/

Đọc dataset/script.txt (tạo bằng make_script.py), ghi <thư mục ra>/wavs/0001.wav, ... (48 kHz, 16-bit)
và <thư mục ra>/metadata.csv (dòng "0001.wav|nội dung đã chuẩn hóa"). Chạy lại sẽ tiếp tục:
câu đã sinh được bỏ qua. Lần chạy đầu tải trọng số mô hình khoảng 900 MB.
"""
import argparse
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", required=True, help="file .zip giọng (nguyên bản tải về, không cần giải nén)")
    ap.add_argument("--script", default=str(ROOT / "dataset" / "script.txt"))
    ap.add_argument("--out", help="thư mục ra (mặc định dataset/, hoặc dataset_test/ khi dùng --test)")
    ap.add_argument("--test", type=int, default=0, help="chỉ sinh N câu đầu để thử giọng")
    ap.add_argument("--n", type=int, default=700, help="số câu tối đa khi sinh toàn bộ")
    ap.add_argument("--threads", type=int, default=os.cpu_count() or 4, help="số luồng CPU")
    ap.add_argument("--temperature", type=float, default=0.8, help="audio_temperature của ZeroTTS")
    args = ap.parse_args()

    from zerotts import ZeroTTS, normalize_vi_text

    lines = [s.strip() for s in Path(args.script).read_text(encoding="utf-8").splitlines() if s.strip()]
    lines = lines[: args.test or args.n]
    out = Path(args.out) if args.out else ROOT / ("dataset_test" if args.test else "dataset")
    wavs = out / "wavs"
    wavs.mkdir(parents=True, exist_ok=True)
    meta = out / "metadata.csv"
    done = set()
    if meta.exists():
        done = {row.split("|", 1)[0] for row in meta.read_text(encoding="utf-8").splitlines() if row}

    print("Nạp mô hình (lần đầu sẽ tải khoảng 900 MB)...")
    tts = ZeroTTS.from_pretrained("zeroweight-ai/ZeroTTS", intra_op_num_threads=args.threads)
    voice = tts.add_voices(args.voice)[0]
    print(f"Giọng: {tts.load_voice(voice).display_name} (id {voice}) | {tts.sample_rate} Hz | {args.threads} luồng")

    t_start, synth_s, audio_s, new = time.time(), 0.0, 0.0, 0
    for i, text in enumerate(lines, 1):
        name = f"{i:04d}.wav"
        if name in done:
            continue
        spoken = normalize_vi_text(text)          # chữ số, ngày tháng, viết tắt -> chữ; transcript = đúng thứ được đọc
        t0 = time.time()
        audio = tts.synthesize(spoken, voice=voice, audio_temperature=args.temperature)
        synth_s += time.time() - t0
        secs = audio.shape[-1] / tts.sample_rate
        rate = len(spoken) / secs if secs else 0
        if not (1.0 <= secs <= 20.0) or not (6 <= rate <= 30):
            print(f"  bỏ câu {i} ({secs:.1f}s, {rate:.0f} ký tự/giây, nghi đọc lỗi): {spoken}")
            continue
        tts.save_audio(audio, str(wavs / name))
        with meta.open("a", encoding="utf-8", newline="") as f:
            f.write(f"{name}|{spoken}\n")
        audio_s += secs
        new += 1
        if new % 10 == 0 or i == len(lines):
            left = (len(lines) - i) * (synth_s / new)
            print(f"{i}/{len(lines)} | RTF {synth_s / audio_s:.2f} | còn khoảng {left / 60:.0f} phút")

    total = sum(1 for _ in meta.read_text(encoding="utf-8").splitlines() if _) if meta.exists() else 0
    print(f"\nXong: thêm {new} câu mới, tổng {total} câu trong {out}. Mất {(time.time() - t_start) / 60:.1f} phút.")
    if args.test:
        print("Mở thư mục wavs, nghe thử rồi thử chỉnh bằng Audacity (xem hướng dẫn macro).")


if __name__ == "__main__":
    main()
