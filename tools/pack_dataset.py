"""Đóng gói dataset.zip để tải lên Colab (sau khi chỉnh giọng bằng Audacity).

    python tools/pack_dataset.py --wavs dataset/wavs/macro-output --meta dataset/metadata.csv --out dataset.zip

Chỉ đưa vào những câu có file wav tương ứng trong thư mục --wavs, kiểm tra định dạng và in tổng thời lượng.
"""
import argparse
import zipfile
from pathlib import Path

import soundfile as sf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wavs", required=True, help="thư mục chứa wav đã chỉnh (vd. .../wavs/macro-output)")
    ap.add_argument("--meta", required=True, help="metadata.csv gốc (dòng 'tên.wav|nội dung')")
    ap.add_argument("--out", default="dataset.zip")
    args = ap.parse_args()

    wavs = Path(args.wavs)
    rows = [r.split("|", 1) for r in Path(args.meta).read_text(encoding="utf-8").splitlines() if "|" in r]
    keep, missing, total, formats = [], [], 0.0, set()
    for name, text in rows:
        path = wavs / name
        if not path.exists():
            missing.append(name)
            continue
        info = sf.info(str(path))
        total += info.duration
        formats.add((info.samplerate, info.channels, info.subtype))
        keep.append((name, text))

    if not keep:
        raise SystemExit(f"Không khớp được file nào giữa {args.meta} và {wavs}. Kiểm tra lại đường dẫn và tên file.")
    with zipfile.ZipFile(args.out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("dataset/metadata.csv", "".join(f"{n}|{t}\n" for n, t in keep))
        for name, _ in keep:
            z.write(wavs / name, f"dataset/wavs/{name}")

    print(f"Đã tạo {args.out}: {len(keep)} câu, {total / 60:.1f} phút.")
    print("Định dạng (tần số, số kênh, kiểu mẫu):", sorted(formats))
    if missing:
        print(f"CẢNH BÁO: thiếu {len(missing)} file so với metadata (ví dụ {missing[:3]}).")
    if any(ch != 1 for _, ch, _ in formats):
        print("CẢNH BÁO: có file không phải mono. Trong Audacity hãy Tracks > Mix > Mix Stereo Down to Mono trước khi xuất.")
    if total < 30 * 60:
        print("Lưu ý: dưới 30 phút audio; nên sinh thêm câu nếu có thể.")


if __name__ == "__main__":
    main()
