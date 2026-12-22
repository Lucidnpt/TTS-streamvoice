"""Lọc dữ liệu huấn luyện bằng nhận dạng tiếng nói (ASR): bỏ câu bị đọc sai, quá ngắn hoặc quá dài.

Chạy được trên GPU (nhanh) hoặc CPU (chậm), trên máy bạn (WSL2/Linux/Windows) hoặc Colab:

    pip install transformers jiwer librosa soundfile torch
    python tools/asr_filter.py --dataset dataset                 # đọc dataset/metadata.csv + dataset/wavs
    python tools/asr_filter.py --dataset dataset --wavs dataset/wavs/macro-output

Mô hình mặc định là vinai/PhoWhisper-small. Mô hình này yêu cầu đăng nhập Hugging Face:
  1. Mở https://huggingface.co/vinai/PhoWhisper-small, đăng nhập, bấm đồng ý điều kiện truy cập.
  2. Tạo token loại Read ở https://huggingface.co/settings/tokens
  3. Đặt biến môi trường HF_TOKEN=<token> trước khi chạy (Colab: thêm HF_TOKEN vào mục Secrets).
Không có quyền truy cập thì script tự chuyển sang openai/whisper-medium (kém chính xác hơn với
tiếng Việt, nên ngưỡng WER mặc định được nới lên 0,3).

Kết quả: <dataset>/metadata_filtered.csv (dùng để huấn luyện) và <dataset>/asr_filter_report.csv.
"""
import argparse
import csv
import os
import re
import time
import unicodedata
from pathlib import Path

DEFAULT_MODELS = ["vinai/PhoWhisper-small", "openai/whisper-medium"]
WER_BY_MODEL = {"vinai/PhoWhisper-small": 0.2}     # mô hình khác: 0.3


def normalize(text):
    text = unicodedata.normalize("NFC", text).lower()
    return " ".join(re.sub(r"[^\w\s]", " ", text).replace("_", " ").split())


def load_asr(models, device):
    """Thử lần lượt từng mô hình; trả về (pipeline, tên mô hình)."""
    import torch
    from transformers import pipeline

    token = os.environ.get("HF_TOKEN") or None
    dtype = torch.float16 if device.startswith("cuda") else torch.float32
    for name in models:
        try:
            print(f"Nạp mô hình ASR {name} ({device})...")
            asr = pipeline("automatic-speech-recognition", model=name, device=device,
                           dtype=dtype, token=token)
            return asr, name
        except Exception as exc:                     # GatedRepoError (401), mất mạng, hết bộ nhớ...
            msg = str(exc).splitlines()[0][:200]
            print(f"  Không dùng được {name}: {type(exc).__name__}: {msg}")
            if "401" in msg or "gated" in msg.lower() or "GatedRepo" in type(exc).__name__:
                print("  -> Cần đồng ý điều kiện trên trang mô hình và đặt HF_TOKEN (xem đầu file).")
    raise SystemExit("Không nạp được mô hình ASR nào.")


def main():
    ap = argparse.ArgumentParser(description="Lọc dữ liệu huấn luyện bằng ASR.")
    ap.add_argument("--dataset", required=True, help="thư mục chứa metadata.csv")
    ap.add_argument("--wavs", help="thư mục chứa file wav (mặc định <dataset>/wavs)")
    ap.add_argument("--meta", help="file danh mục (mặc định <dataset>/metadata.csv)")
    ap.add_argument("--models", nargs="+", default=DEFAULT_MODELS, help="các mô hình ASR, thử theo thứ tự")
    ap.add_argument("--wer-max", type=float, help="ngưỡng WER (mặc định 0,2 với PhoWhisper, 0,3 với mô hình khác)")
    ap.add_argument("--min-sec", type=float, default=1.0, help="bỏ câu ngắn hơn (giây)")
    ap.add_argument("--max-sec", type=float, default=15.0, help="bỏ câu dài hơn (giây); câu dài tốn bộ nhớ GPU khi train")
    ap.add_argument("--cpu", action="store_true", help="chạy ASR trên CPU")
    args = ap.parse_args()

    import jiwer
    import librosa
    import soundfile as sf
    import torch

    ds = Path(args.dataset)
    meta = Path(args.meta) if args.meta else ds / "metadata.csv"
    wavs = Path(args.wavs) if args.wavs else ds / "wavs"
    rows = [r.split("|", 1) for r in meta.read_text(encoding="utf-8").splitlines() if "|" in r]
    if not rows:
        raise SystemExit(f"{meta} không có dòng nào dạng 'tên.wav|nội dung'.")

    device = "cpu" if args.cpu or not torch.cuda.is_available() else "cuda:0"
    asr, model_name = load_asr(args.models, device)
    wer_max = args.wer_max if args.wer_max is not None else WER_BY_MODEL.get(model_name, 0.3)
    print(f"Dùng {model_name}, ngưỡng WER {wer_max}, độ dài {args.min_sec}-{args.max_sec} giây, {len(rows)} câu.")

    report, kept, kept_sec = [], [], 0.0
    t0 = time.time()
    for i, (name, text) in enumerate(rows, 1):
        path = wavs / name
        if not path.exists():
            report.append([name, text, "", "", "", "thiếu file"])
            continue
        secs = sf.info(str(path)).duration
        if not args.min_sec <= secs <= args.max_sec:
            report.append([name, text, "", "", round(secs, 2), "độ dài ngoài khoảng"])
            continue
        audio, _ = librosa.load(str(path), sr=16000)
        hyp = asr({"raw": audio, "sampling_rate": 16000},
                  generate_kwargs={"language": "vietnamese", "task": "transcribe"})["text"].strip()
        ref_n, hyp_n = normalize(text), normalize(hyp)
        wer = jiwer.wer(ref_n, hyp_n) if ref_n and hyp_n else 1.0
        ok = wer <= wer_max
        report.append([name, text, hyp, round(wer, 3), round(secs, 2), "giữ" if ok else "ASR nghe sai nhiều"])
        if ok:
            kept.append((name, text))
            kept_sec += secs
        if i % 50 == 0:
            print(f"{i}/{len(rows)} | giữ {len(kept)} | {(time.time() - t0) / i:.2f}s mỗi câu")

    out_meta = ds / "metadata_filtered.csv"
    out_meta.write_text("".join(f"{n}|{t}\n" for n, t in kept), encoding="utf-8")
    with (ds / "asr_filter_report.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "text", "asr", "wer", "seconds", "result"])
        w.writerows(report)

    reasons = {}
    for r in report:
        if r[5] != "giữ":
            reasons[r[5]] = reasons.get(r[5], 0) + 1
    print(f"\nGiữ {len(kept)}/{len(rows)} câu, {kept_sec / 60:.1f} phút audio. Bị loại: {reasons or 'không'}")
    scored = [r for r in report if r[3] != ""]
    for name, text, hyp, wer, secs, result in sorted(scored, key=lambda r: -r[3])[:5]:
        print(f"  {name} WER={wer} [{result}]\n    gốc : {text}\n    nghe: {hyp}")
    print(f"\nĐã ghi {out_meta} và {ds / 'asr_filter_report.csv'}")
    if kept_sec < 30 * 60:
        print("Lưu ý: dưới 30 phút audio sau khi lọc; nên sinh thêm câu.")
    if len(kept) < 0.3 * len(rows):
        print("Cảnh báo: bị loại quá nhiều. Kiểm tra chỉnh giọng có quá tay không, hoặc nới --wer-max.")


if __name__ == "__main__":
    main()
