"""Fine-tune giọng Piper trên GPU của máy bạn (Ubuntu/WSL2), tự tiếp tục khi bị dừng giữa chừng.

Cài môi trường một lần bằng tools/setup_train_env.sh, rồi:

    source ~/piper1-gpl/.venv/bin/activate
    python tools/train_local.py train  --dataset ~/sv/dataset            # bắt đầu hoặc chạy tiếp
    python tools/train_local.py export --out ~/sv/voices                  # xuất .onnx + .onnx.json

Dừng bất cứ lúc nào bằng Ctrl+C; chạy lại đúng lệnh train là tiếp tục từ epoch đã lưu.
Dữ liệu: <dataset>/wavs + <dataset>/metadata_filtered.csv (từ asr_filter.py) hoặc metadata.csv.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

LANGS = {"vi": ("vi", "vi/vi_VN/"), "en": ("en-us", "en/en_US/")}
DEFAULT_RUN = Path.home() / "piper_runs" / "streamvoice"


def newest_last_ckpt(run_dir):
    found = sorted(Path(run_dir).glob("lightning_logs/version_*/checkpoints/last.ckpt"),
                   key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def download_base(lang, voice, dest):
    """Tải checkpoint nền mức medium từ rhasspy/piper-checkpoints (bản có số bước lớn nhất)."""
    from huggingface_hub import hf_hub_download, list_repo_files

    repo, prefix = "rhasspy/piper-checkpoints", LANGS[lang][1]
    files = [f for f in list_repo_files(repo, repo_type="dataset") if f.endswith(".ckpt")]
    medium = [f for f in files if f.startswith(prefix) and "/medium/" in f]
    names = sorted({f.split("/")[2] for f in medium})
    pick = [f for f in medium if f.split("/")[2] == voice]
    if not pick:
        raise SystemExit(f"Không có checkpoint medium '{voice}'. Các giọng {prefix} medium có sẵn: {names}")
    step = lambda f: int((re.search(r"step=(\d+)", f) or [0, "0"])[1])
    print("Tải checkpoint nền:", max(pick, key=step))
    return Path(hf_hub_download(repo, max(pick, key=step), repo_type="dataset", local_dir=str(dest)))


def gpu_report():
    import torch

    if not torch.cuda.is_available():
        return None
    p = torch.cuda.get_device_properties(0)
    gb = p.total_memory / 2**30
    print(f"GPU: {p.name}, {gb:.1f} GB VRAM")
    return gb


def cmd_train(a):
    ds = Path(a.dataset).expanduser()
    wavs = Path(a.wavs).expanduser() if a.wavs else ds / "wavs"
    csv = Path(a.csv).expanduser() if a.csv else (ds / "metadata_filtered.csv" if (ds / "metadata_filtered.csv").exists()
                                                    else ds / "metadata.csv")
    run = Path(a.run_dir).expanduser()
    for p in (csv, wavs):
        if not p.exists():
            raise SystemExit(f"Không thấy {p}")
    run.mkdir(parents=True, exist_ok=True)
    print(f"Dữ liệu: {csv} ({sum(1 for _ in csv.open(encoding='utf-8'))} câu) | âm thanh: {wavs}")

    vram = None if a.cpu else gpu_report()
    if not a.cpu and vram is None:
        raise SystemExit("PyTorch không thấy GPU. Kiểm tra `nvidia-smi` trong Ubuntu, hoặc thêm --cpu (rất chậm).")
    if vram is not None and vram < 6 and a.batch_size > 8:
        print(f"GPU dưới 6 GB: hạ batch từ {a.batch_size} xuống 8 để tránh hết bộ nhớ.")
        a.batch_size = 8

    resume = None if a.fresh else newest_last_ckpt(run)
    fit = [sys.executable, "-m", "piper_tts.train", "fit",
           "--data.voice_name", a.voice_name,
           "--data.csv_path", str(csv), "--data.audio_dir", str(wavs),
           "--data.espeak_voice", LANGS[a.lang][0],
           "--data.cache_dir", str(run / "cache"), "--data.config_path", str(run / "config.json"),
           "--data.batch_size", str(a.batch_size), "--data.num_workers", str(a.num_workers),
           "--data.validation_split", str(a.validation_split), "--data.length_bucketing", "true",
           "--model.sample_rate", "22050",
           "--trainer.max_epochs", str(a.max_epochs), "--trainer.precision", a.precision,
           "--trainer.default_root_dir", str(run)]
    if a.cpu:
        fit += ["--trainer.accelerator", "cpu"]
    if a.segment_size:
        fit += ["--model.segment_size", str(a.segment_size)]
    if resume:
        print(f"Tiếp tục từ {resume} (giữ nguyên lịch học, tổng số epoch {a.max_epochs}).")
        fit += ["--ckpt_path", str(resume)]
    else:
        base = Path(a.base_ckpt).expanduser() if a.base_ckpt else download_base(a.lang, a.base_voice, run / "base")
        print(f"Bắt đầu mới, khởi động ấm từ {base}.")
        fit += ["--model.warmstart_ckpt", str(base)]

    env = dict(os.environ, PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True")
    print("\nLệnh:", " ".join(fit[1:]), "\n")
    print(f"Theo dõi: tensorboard --logdir {run}/lightning_logs   (mở http://localhost:6006)\n")
    try:
        code = subprocess.call(fit, env=env)
    except KeyboardInterrupt:
        code = 130
    last = newest_last_ckpt(run)
    if code == 0:
        print(f"\nĐã chạy đủ {a.max_epochs} epoch. Xuất mô hình bằng lệnh export.")
    else:
        print(f"\nHuấn luyện dừng (mã {code}). Checkpoint mới nhất: {last}. Chạy lại lệnh train để tiếp tục.")
        print("Nếu lỗi CUDA out of memory: thêm --batch-size 4 (rồi 2), hoặc --segment-size 4096.")
    return code


def cmd_export(a):
    run = Path(a.run_dir).expanduser()
    ckpt = Path(a.checkpoint).expanduser() if a.checkpoint else newest_last_ckpt(run)
    if not ckpt or not ckpt.exists():
        raise SystemExit(f"Không tìm thấy checkpoint trong {run}")
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    onnx = out / f"{a.voice_name}.onnx"
    print(f"Xuất {ckpt} -> {onnx}")
    subprocess.check_call([sys.executable, "-m", "piper_tts.train.export_onnx",
                           "--checkpoint", str(ckpt), "--output-file", str(onnx)])
    shutil.copy(run / "config.json", f"{onnx}.json")
    print(f"Xong: {onnx} và {onnx}.json. Chép cả hai vào thư mục voices/ của dự án.")


def main():
    ap = argparse.ArgumentParser(description="Fine-tune Piper trên GPU của máy bạn.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--run-dir", default=str(DEFAULT_RUN), help=f"thư mục lưu checkpoint (mặc định {DEFAULT_RUN})")
    common.add_argument("--voice-name", default="streamvoice")

    t = sub.add_parser("train", parents=[common], help="bắt đầu hoặc tiếp tục huấn luyện")
    t.add_argument("--dataset", required=True, help="thư mục có wavs/ và metadata(_filtered).csv")
    t.add_argument("--wavs", help="thư mục wav (mặc định <dataset>/wavs)")
    t.add_argument("--csv", help="file danh mục (mặc định metadata_filtered.csv nếu có, không thì metadata.csv)")
    t.add_argument("--lang", choices=LANGS, default="vi")
    t.add_argument("--base-voice", default="vais1000", help="giọng nền mức medium (tiếng Anh: lessac)")
    t.add_argument("--base-ckpt", help="dùng checkpoint nền đã tải sẵn thay vì tải từ Hugging Face")
    t.add_argument("--max-epochs", type=int, default=2000,
                   help="tổng số epoch, cố định từ đầu đến cuối (Piper khuyên 2000 cho dữ liệu dưới 5 giờ)")
    t.add_argument("--batch-size", type=int, default=8)
    t.add_argument("--precision", default="16-mixed", help='"16-mixed" (mặc định) hoặc "32-true" nếu loss thành NaN')
    t.add_argument("--segment-size", type=int, help="giảm (vd. 4096) nếu vẫn hết bộ nhớ GPU ở batch nhỏ")
    t.add_argument("--num-workers", type=int, default=2)
    t.add_argument("--validation-split", type=float, default=0.05)
    t.add_argument("--fresh", action="store_true", help="bỏ qua checkpoint cũ, bắt đầu lại từ giọng nền")
    t.add_argument("--cpu", action="store_true", help="chạy trên CPU (chỉ để thử, rất chậm)")

    e = sub.add_parser("export", parents=[common], help="xuất mô hình ONNX")
    e.add_argument("--checkpoint", help="checkpoint cần xuất (mặc định last.ckpt mới nhất)")
    e.add_argument("--out", default="voices", help="thư mục ra")

    a = ap.parse_args()
    sys.exit(cmd_train(a) if a.cmd == "train" else cmd_export(a))


if __name__ == "__main__":
    main()
