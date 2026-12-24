"""Chỉnh giọng hàng loạt cho dữ liệu huấn luyện (thay cho macro Audacity).

Áp cùng một chuỗi xử lý cho mọi file WAV trong một thư mục:
    đổi cao độ -> lọc trầm (tùy chọn) -> chỉnh âm trầm/âm cao (tùy chọn) -> chuẩn hóa độ lớn (LUFS) -> chặn đỉnh

    pip install pedalboard pyloudnorm soundfile numpy

    # Có giao diện và nghe thử ngay khi kéo thanh trượt:
    python tools/adjust_voice_gui.py

    # Dòng lệnh: thử trên 10 file, rồi chạy toàn bộ với cùng thông số
    python tools/adjust_voice.py --in dataset_test/wavs --pitch -1.5
    python tools/adjust_voice.py --in dataset/wavs --pitch -1.5

Kết quả ghi vào <thư mục vào>/macro-output (đúng chỗ pack_dataset.py đang đọc), file gốc giữ nguyên.
Chạy lại sẽ bỏ qua file đã xử lý; đổi thông số thì thêm --overwrite. Thông số được lưu ở
macro-output/adjust_settings.json để ghi vào báo cáo và chạy lại giống hệt.
"""
import argparse
import json
import time
import warnings
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import soundfile as sf

DEFAULTS = dict(pitch=0.0, no_formants=False, highpass=0.0, bass=0.0, treble=0.0, lufs=-20.0, peak=-1.0)
SETTINGS_FILE = "adjust_settings.json"


def make_params(**kw):
    """Thông số xử lý; lufs=None nghĩa là không chuẩn hóa độ lớn."""
    p = dict(DEFAULTS)
    p.update(kw)
    return SimpleNamespace(**p)


def settings_of(p):
    return {"pitch": p.pitch, "formants_preserved": not p.no_formants, "highpass": p.highpass,
            "bass": p.bass, "treble": p.treble, "lufs": p.lufs, "peak": p.peak}


def command_of(p, src):
    """Lệnh dòng lệnh tương đương, để chạy lại hoặc ghi vào báo cáo."""
    parts = ["python tools/adjust_voice.py", f'--in "{src}"']
    if p.pitch:
        parts.append(f"--pitch {p.pitch:g}")
    if p.no_formants:
        parts.append("--no-formants")
    if p.highpass:
        parts.append(f"--highpass {p.highpass:g}")
    if p.bass:
        parts.append(f"--bass {p.bass:g}")
    if p.treble:
        parts.append(f"--treble {p.treble:g}")
    if p.lufs is None:
        parts.append("--no-lufs")
    elif p.lufs != DEFAULTS["lufs"]:
        parts.append(f"--lufs {p.lufs:g}")
    if p.peak != DEFAULTS["peak"]:
        parts.append(f"--peak {p.peak:g}")
    return " ".join(parts)


def load_mono(path):
    audio, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return audio.mean(axis=1).astype(np.float32), sr


def build_effects(p, sr):
    from pedalboard import HighpassFilter, HighShelfFilter, LowShelfFilter, Pedalboard

    fx = []
    if p.highpass > 0:
        fx.append(HighpassFilter(cutoff_frequency_hz=p.highpass))
    if p.bass:
        fx.append(LowShelfFilter(cutoff_frequency_hz=200, gain_db=p.bass))
    if p.treble:
        fx.append(HighShelfFilter(cutoff_frequency_hz=4000, gain_db=p.treble))
    return Pedalboard(fx) if fx else None


def loudness(meter, audio, sr):
    """Độ lớn tích hợp (LUFS); NaN với đoạn ngắn hơn 0,4 giây hoặc im lặng."""
    if len(audio) < int(0.4 * sr):
        return float("nan")
    value = meter.integrated_loudness(audio)
    return value if np.isfinite(value) else float("nan")


class Processor:
    """Áp một bộ thông số cố định cho nhiều đoạn âm thanh (giữ sẵn bộ lọc theo từng sample rate)."""

    def __init__(self, params):
        import pyloudnorm as pyln

        warnings.filterwarnings("ignore", message="Possible clipped samples")
        self.p = params
        self._pyln = pyln
        self._boards, self._meters = {}, {}

    def meter(self, sr):
        if sr not in self._meters:
            self._meters[sr] = self._pyln.Meter(sr)
            self._boards[sr] = build_effects(self.p, sr)
        return self._meters[sr]

    def __call__(self, audio, sr):
        """audio: float32 mono 1-D. Trả về (âm thanh đã xử lý, độ lớn trước, độ lớn sau, có phải hạ đỉnh)."""
        from pedalboard import time_stretch

        p, meter = self.p, self.meter(sr)
        board = self._boards[sr]
        loud_before = loudness(meter, audio, sr)
        if p.pitch:
            audio = time_stretch(audio[None, :], sr, stretch_factor=1.0, pitch_shift_in_semitones=p.pitch,
                                 preserve_formants=not p.no_formants)[0]
        if board is not None:
            audio = board(audio[None, :], sr)[0]
        if p.lufs is not None:
            current = loudness(meter, audio, sr)
            if np.isfinite(current):
                audio = audio * 10 ** ((p.lufs - current) / 20)
        ceiling = 10 ** (p.peak / 20)
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        limited = peak > ceiling
        if limited:                                     # hạ cả câu cho đỉnh vừa chạm trần, không méo
            audio = audio * (ceiling / peak)
        return audio.astype(np.float32), loud_before, loudness(meter, audio, sr), limited


class SettingsMismatch(ValueError):
    """Thư mục ra có file làm bằng thông số khác; chạy tiếp sẽ trộn hai bộ thông số."""


def check_settings(out, files, settings):
    saved = out / SETTINGS_FILE
    if not saved.exists() or not any((out / f.name).exists() for f in files):
        return
    if json.loads(saved.read_text(encoding="utf-8")) != settings:
        raise SettingsMismatch(f"{out} đã có file xử lý bằng thông số khác (xem {SETTINGS_FILE}). "
                               "Thêm --overwrite (hoặc chọn \"Ghi đè file đã có\") để xử lý lại, hoặc chọn thư mục ra khác.")


def run_batch(src, params, out=None, test=0, overwrite=False, log=print, progress=None, should_stop=None):
    """Xử lý cả thư mục. progress(i, n) được gọi sau mỗi file; should_stop() = True thì dừng sớm."""
    src = Path(src)
    out = Path(out) if out else src / "macro-output"
    files = sorted(p for p in src.glob("*.wav") if p.is_file())
    if test:
        files = files[:test]
    if not files:
        raise FileNotFoundError(f"Không có file .wav nào trong {src}")
    out.mkdir(parents=True, exist_ok=True)
    settings = settings_of(params)
    if not overwrite:
        check_settings(out, files, settings)
    (out / SETTINGS_FILE).write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    log("Thông số: " + json.dumps(settings, ensure_ascii=False))

    proc = Processor(params)
    done = skipped = limited = errors = 0
    before, after = [], []
    t0 = time.time()
    for i, path in enumerate(files, 1):
        if should_stop and should_stop():
            log("Đã dừng theo yêu cầu.")
            break
        dest = out / path.name
        if dest.exists() and not overwrite:
            skipped += 1
        else:
            try:
                audio, sr = load_mono(path)
                audio, lb, la, lim = proc(audio, sr)
                sf.write(str(dest), audio, sr, subtype="PCM_16")
                done += 1
                limited += lim
                if np.isfinite(lb):
                    before.append(lb)
                if np.isfinite(la):
                    after.append(la)
            except Exception as exc:
                errors += 1
                log(f"  lỗi {path.name}: {exc}")
            if done and done % 50 == 0:
                log(f"{i}/{len(files)} file | {(time.time() - t0) / done:.2f}s mỗi file")
        if progress:
            progress(i, len(files))

    def stat(xs):
        return f"{np.mean(xs):.1f} LUFS (từ {np.min(xs):.1f} đến {np.max(xs):.1f})" if xs else "n/a"

    log(f"\nXong: xử lý {done}, bỏ qua {skipped} (đã có), lỗi {errors}, trong {time.time() - t0:.0f}s.")
    log("Độ lớn trước: " + stat(before))
    log("Độ lớn sau  : " + stat(after))
    if limited:
        log(f"{limited} file bị hạ âm lượng để đỉnh không vượt {params.peak} dBFS (độ lớn các file đó thấp hơn "
            "mục tiêu một chút; nhiều file như vậy thì giảm bass/treble hoặc hạ LUFS).")
    log(f"Kết quả: {out}")
    return {"done": done, "skipped": skipped, "errors": errors, "limited": limited, "out": str(out)}


def main():
    ap = argparse.ArgumentParser(description="Chỉnh giọng hàng loạt cho dữ liệu huấn luyện Piper.")
    ap.add_argument("--in", dest="src", required=True, help="thư mục chứa file .wav gốc")
    ap.add_argument("--out", help="thư mục ra (mặc định <thư mục vào>/macro-output)")
    ap.add_argument("--pitch", type=float, default=0.0, help="đổi cao độ, đơn vị semitone (âm = trầm hơn), vd. -1.5")
    ap.add_argument("--no-formants", action="store_true",
                    help="không giữ formant khi đổi cao độ (giọng đổi 'chất' nhiều hơn, dễ thiếu tự nhiên)")
    ap.add_argument("--highpass", type=float, default=0.0, help="lọc bỏ tần số thấp hơn mức này (Hz), vd. 70; 0 = tắt")
    ap.add_argument("--bass", type=float, default=0.0, help="tăng/giảm âm trầm dưới 200 Hz (dB), vd. 2 hoặc -2")
    ap.add_argument("--treble", type=float, default=0.0, help="tăng/giảm âm cao trên 4 kHz (dB), vd. 1.5 hoặc -1.5")
    ap.add_argument("--lufs", type=float, default=DEFAULTS["lufs"], help="độ lớn mục tiêu (LUFS), mặc định -20")
    ap.add_argument("--no-lufs", action="store_true", help="không chuẩn hóa độ lớn")
    ap.add_argument("--peak", type=float, default=DEFAULTS["peak"], help="trần đỉnh (dBFS), mặc định -1")
    ap.add_argument("--test", type=int, default=0, help="chỉ xử lý N file đầu để thử thông số")
    ap.add_argument("--overwrite", action="store_true", help="xử lý lại cả file đã có trong thư mục ra")
    a = ap.parse_args()
    params = make_params(pitch=a.pitch, no_formants=a.no_formants, highpass=a.highpass, bass=a.bass,
                         treble=a.treble, lufs=None if a.no_lufs else a.lufs, peak=a.peak)
    try:
        run_batch(a.src, params, out=a.out, test=a.test, overwrite=a.overwrite)
    except (FileNotFoundError, SettingsMismatch) as exc:
        raise SystemExit(str(exc))


if __name__ == "__main__":
    main()