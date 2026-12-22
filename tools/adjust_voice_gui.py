"""Giao diện tạm thời cho adjust_voice.py: kéo thanh trượt là nghe thử ngay (so sánh A/B).

    pip install pedalboard pyloudnorm soundfile numpy sounddevice
    python tools/adjust_voice_gui.py                       # mở dataset_test/wavs (hoặc dataset/wavs)
    python tools/adjust_voice_gui.py --in dataset/wavs

Phím tắt: A = nghe bản gốc, B = nghe bản đã chỉnh, Space = dừng, mũi tên lên/xuống = đổi câu.
Nút "Áp dụng cho cả thư mục" ghi kết quả vào <thư mục>/macro-output, giống hệt lệnh dòng lệnh.
"""
import argparse
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np

from adjust_voice import DEFAULTS, Processor, command_of, load_mono, make_params, run_batch

ROOT = Path(__file__).resolve().parent.parent
SYSTEM_DEFAULT = "Mặc định của hệ thống"


class PreviewWorker(threading.Thread):
    """Xử lý xem trước ở luồng nền; chỉ làm yêu cầu mới nhất, bỏ các yêu cầu cũ."""

    def __init__(self, results):
        super().__init__(daemon=True)
        self.results = results
        self._job = None
        self._lock = threading.Lock()
        self._wake = threading.Event()

    def submit(self, job):
        with self._lock:
            self._job = job
        self._wake.set()

    def run(self):
        while True:
            self._wake.wait()
            with self._lock:
                job, self._job = self._job, None
                self._wake.clear()
            if job is None:
                continue
            gen, audio, sr, params = job
            t0 = time.perf_counter()
            try:
                out, lb, la, lim = Processor(params)(audio, sr)
                self.results.put(("preview", gen, out, lb, la, lim, time.perf_counter() - t0, None))
            except Exception as exc:
                self.results.put(("preview", gen, None, None, None, None, 0, exc))


class App:
    def __init__(self, root, folder=None):
        self.root = root
        self.results = queue.Queue()
        self.worker = PreviewWorker(self.results)
        self.worker.start()
        self.gen = 0
        self.orig = self.proc = None
        self.sr = None
        self.files, self.texts = [], {}
        self.folder = None
        self._debounce = None
        self._play_after = False
        self._batch_stop = False
        self._batch_running = False

        root.title("Chỉnh giọng: xem trước")
        root.minsize(900, 560)
        self._build()
        self._bind_keys()
        root.after(40, self._poll)
        if folder:
            self.open_folder(folder)

    # ------------------------------------------------------------------ giao diện
    def _build(self):
        pad = {"padx": 8, "pady": 4}
        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)
        ttk.Label(top, text="Thư mục:").pack(side="left")
        self.folder_var = tk.StringVar(value="(chưa chọn)")
        ttk.Label(top, textvariable=self.folder_var, foreground="#555").pack(side="left", padx=6)
        ttk.Button(top, text="Chọn thư mục…", command=self.choose_folder).pack(side="left")
        self.device_var = tk.StringVar(value=SYSTEM_DEFAULT)
        self.device_box = ttk.Combobox(top, textvariable=self.device_var, state="readonly", width=38)
        self.device_box["values"] = self._output_devices()
        self.device_box.pack(side="right")
        ttk.Label(top, text="Nghe bằng:").pack(side="right", padx=4)

        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True, **pad)

        left = ttk.Frame(body)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="Câu (mũi tên lên/xuống để đổi)").pack(anchor="w")
        lf = ttk.Frame(left)
        lf.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(lf, exportselection=False, activestyle="dotbox", width=34)
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.listbox.bind("<<ListboxSelect>>", lambda e: self.load_selected())
        self.text_var = tk.StringVar()
        ttk.Label(left, textvariable=self.text_var, wraplength=330, justify="left").pack(anchor="w", pady=(6, 0))

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        sliders = ttk.Frame(right)
        sliders.pack(fill="x")
        self.vars = {}
        self._slider(sliders, 0, "pitch", "Cao độ (semitone)", -6, 6, 0.1)
        self.formants_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(sliders, text="Giữ formant (tự nhiên hơn khi đổi cao độ)",
                        variable=self.formants_var, command=self.changed).grid(row=1, column=1, sticky="w")
        self._slider(sliders, 2, "bass", "Âm trầm < 200 Hz (dB)", -6, 6, 0.5)
        self._slider(sliders, 3, "treble", "Âm cao > 4 kHz (dB)", -6, 6, 0.5)
        self._slider(sliders, 4, "highpass", "Lọc trầm (Hz, 0 = tắt)", 0, 150, 5)
        self._slider(sliders, 5, "lufs", "Độ lớn mục tiêu (LUFS)", -30, -12, 0.5)
        self.lufs_on = tk.BooleanVar(value=True)
        ttk.Checkbutton(sliders, text="Chuẩn hóa độ lớn", variable=self.lufs_on,
                        command=self.changed).grid(row=6, column=1, sticky="w")
        self._slider(sliders, 7, "peak", "Trần đỉnh (dBFS)", -6, 0, 0.5)
        ttk.Button(sliders, text="Đặt lại", command=self.reset).grid(row=8, column=1, sticky="w", pady=(4, 8))

        play = ttk.Frame(right)
        play.pack(fill="x")
        ttk.Button(play, text="Nghe gốc (A)", command=lambda: self.play("A")).pack(side="left")
        ttk.Button(play, text="Nghe đã chỉnh (B)", command=lambda: self.play("B")).pack(side="left", padx=6)
        ttk.Button(play, text="Dừng (Space)", command=self.stop).pack(side="left")
        self.autoplay = tk.BooleanVar(value=True)
        ttk.Checkbutton(right, text="Tự phát bản đã chỉnh khi đổi thông số hoặc đổi câu",
                        variable=self.autoplay).pack(anchor="w", pady=(6, 0))
        self.info_var = tk.StringVar(value="Chọn một câu để bắt đầu.")
        ttk.Label(right, textvariable=self.info_var, foreground="#333", justify="left").pack(anchor="w", pady=(6, 0))

        bottom = ttk.Frame(self.root)
        bottom.pack(fill="x", **pad)
        ttk.Button(bottom, text="Sao chép lệnh", command=self.copy_command).pack(side="left")
        self.overwrite = tk.BooleanVar(value=False)
        ttk.Checkbutton(bottom, text="Ghi đè file đã có", variable=self.overwrite).pack(side="left", padx=10)
        self.apply_btn = ttk.Button(bottom, text="Áp dụng cho cả thư mục", command=self.apply_all)
        self.apply_btn.pack(side="left")
        self.stop_btn = ttk.Button(bottom, text="Dừng xử lý", command=self.stop_batch, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        self.progress = ttk.Progressbar(bottom, mode="determinate", length=200)
        self.progress.pack(side="left", padx=6, fill="x", expand=True)
        self.status_var = tk.StringVar()
        ttk.Label(self.root, textvariable=self.status_var, foreground="#555").pack(anchor="w", padx=8, pady=(0, 6))

    def _slider(self, parent, row, key, label, lo, hi, step):
        var = tk.DoubleVar(value=DEFAULTS[key])
        self.vars[key] = var
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="sw", padx=(0, 10), pady=(0, 4))
        tk.Scale(parent, variable=var, from_=lo, to=hi, resolution=step, orient="horizontal", length=300,
                 command=lambda v: self.changed()).grid(row=row, column=1, sticky="w")

    def _bind_keys(self):
        self.root.bind("<KeyPress-a>", lambda e: self.play("A"))
        self.root.bind("<KeyPress-b>", lambda e: self.play("B"))
        self.root.bind("<space>", lambda e: self.stop())

    @staticmethod
    def _output_devices():
        try:
            import sounddevice as sd

            names = [f"{i}: {d['name']}" for i, d in enumerate(sd.query_devices()) if d["max_output_channels"] > 0]
        except Exception:
            names = []
        return [SYSTEM_DEFAULT] + names

    # ------------------------------------------------------------------ dữ liệu
    def params(self):
        v = {k: round(float(var.get()), 2) for k, var in self.vars.items()}
        return make_params(pitch=v["pitch"], no_formants=not self.formants_var.get(), highpass=v["highpass"],
                           bass=v["bass"], treble=v["treble"], lufs=v["lufs"] if self.lufs_on.get() else None,
                           peak=v["peak"])

    def choose_folder(self):
        folder = filedialog.askdirectory(title="Chọn thư mục chứa file .wav", initialdir=str(ROOT))
        if folder:
            self.open_folder(folder)

    def open_folder(self, folder):
        folder = Path(folder)
        files = sorted(p for p in folder.glob("*.wav") if p.is_file())
        if not files:
            messagebox.showwarning("Không có file", f"Không có file .wav nào trong\n{folder}")
            return
        self.folder, self.files = folder, files
        self.texts = {}
        meta = folder.parent / "metadata.csv"
        if meta.exists():
            for row in meta.read_text(encoding="utf-8").splitlines():
                if "|" in row:
                    name, text = row.split("|", 1)
                    self.texts[name] = text
        self.folder_var.set(f"{folder}  ({len(files)} file)")
        self.listbox.delete(0, "end")
        for p in files:
            self.listbox.insert("end", p.name)
        self.listbox.selection_set(0)
        self.listbox.focus_set()
        self.load_selected()

    def load_selected(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        path = self.files[sel[0]]
        try:
            self.orig, self.sr = load_mono(path)
        except Exception as exc:
            self.status_var.set(f"Không đọc được {path.name}: {exc}")
            return
        self.text_var.set(self.texts.get(path.name, ""))
        self.proc = None
        self.stop()
        self.submit(play=self.autoplay.get())

    # ------------------------------------------------------------------ xem trước
    def changed(self):
        if self._debounce:
            self.root.after_cancel(self._debounce)
        self._debounce = self.root.after(150, lambda: self.submit(play=self.autoplay.get()))

    def submit(self, play=False):
        self._debounce = None
        if self.orig is None:
            return
        self.gen += 1
        self._play_after = play
        self.info_var.set("Đang xử lý…")
        self.worker.submit((self.gen, self.orig, self.sr, self.params()))

    def _poll(self):
        try:
            while True:
                msg = self.results.get_nowait()
                kind = msg[0]
                if kind == "preview":
                    self._on_preview(*msg[1:])
                elif kind == "log":
                    self.status_var.set(msg[1].strip().splitlines()[-1] if msg[1].strip() else "")
                elif kind == "progress":
                    self.progress.configure(maximum=msg[2], value=msg[1])
                elif kind == "batch_done":
                    self._on_batch_done(msg[1], msg[2])
        except queue.Empty:
            pass
        self.root.after(40, self._poll)

    def _on_preview(self, gen, out, lb, la, lim, secs, err):
        if gen != self.gen:                      # kết quả của thông số cũ, bỏ qua
            return
        if err is not None:
            self.info_var.set(f"Lỗi xử lý: {err}")
            return
        self.proc = out
        fmt = lambda x: "n/a (câu quá ngắn)" if x is None or not np.isfinite(x) else f"{x:.1f} LUFS"
        self.info_var.set(f"Dài {len(out) / self.sr:.2f} s · xử lý {secs * 1000:.0f} ms\n"
                          f"Độ lớn: gốc {fmt(lb)} → đã chỉnh {fmt(la)}"
                          + ("\nĐỉnh vượt trần nên cả câu đã được hạ âm lượng" if lim else ""))
        if self._play_after:
            self.play("B")

    # ------------------------------------------------------------------ phát
    def play(self, which):
        audio = self.orig if which == "A" else self.proc
        if audio is None:
            return
        try:
            import sounddevice as sd

            choice = self.device_var.get()
            device = None if choice == SYSTEM_DEFAULT else int(choice.split(":", 1)[0])
            sd.stop()
            sd.play(np.column_stack([audio, audio]), self.sr, device=device)
            self.status_var.set("Đang phát: " + ("bản gốc (A)" if which == "A" else "bản đã chỉnh (B)"))
        except Exception as exc:
            self.status_var.set(f"Không phát được âm thanh: {exc}")

    def stop(self):
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    # ------------------------------------------------------------------ thao tác khác
    def reset(self):
        for key, var in self.vars.items():
            var.set(DEFAULTS[key])
        self.formants_var.set(True)
        self.lufs_on.set(True)
        self.changed()

    def copy_command(self):
        if not self.folder:
            return
        try:
            src = self.folder.relative_to(ROOT)
        except ValueError:
            src = self.folder
        cmd = command_of(self.params(), src.as_posix())
        self.root.clipboard_clear()
        self.root.clipboard_append(cmd)
        self.status_var.set("Đã sao chép: " + cmd)

    def apply_all(self):
        if not self.folder or self._batch_running:
            return
        out = self.folder / "macro-output"
        if not messagebox.askokcancel(
                "Áp dụng cho cả thư mục",
                f"Xử lý {len(self.files)} file với thông số hiện tại?\nKết quả ghi vào:\n{out}\n\n"
                + ("File đã có sẽ bị ghi đè." if self.overwrite.get() else "File đã có sẽ được bỏ qua.")):
            return
        self._batch_running, self._batch_stop = True, False
        self.apply_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        params, overwrite, folder = self.params(), self.overwrite.get(), self.folder

        def work():
            try:
                summary = run_batch(folder, params, overwrite=overwrite,
                                    log=lambda m: self.results.put(("log", m)),
                                    progress=lambda i, n: self.results.put(("progress", i, n)),
                                    should_stop=lambda: self._batch_stop)
                self.results.put(("batch_done", summary, None))
            except Exception as exc:
                self.results.put(("batch_done", None, exc))

        threading.Thread(target=work, daemon=True).start()

    def stop_batch(self):
        self._batch_stop = True

    def _on_batch_done(self, summary, err):
        self._batch_running = False
        self.apply_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        if err:
            messagebox.showerror("Lỗi", str(err))
            return
        messagebox.showinfo("Xong", f"Đã xử lý {summary['done']} file, bỏ qua {summary['skipped']}, "
                                    f"lỗi {summary['errors']}.\nKết quả: {summary['out']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", help="thư mục chứa file .wav")
    args = ap.parse_args()
    folder = args.src
    if not folder:
        for cand in (ROOT / "dataset_test" / "wavs", ROOT / "dataset" / "wavs"):
            if any(cand.glob("*.wav")):
                folder = cand
                break
    root = tk.Tk()
    App(root, folder)
    root.mainloop()


if __name__ == "__main__":
    main()