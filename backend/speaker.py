"""Hàng đợi + 2 luồng xử lý: [tổng hợp] -> [phát].

Trong lúc đoạn n đang phát ra loa, luồng tổng hợp đã làm sẵn đoạn n+1,
nên giữa các câu không có khoảng lặng chờ tổng hợp.

Vòng đời một lệnh nói (job), báo cho các listener qua listener(event, job) (mẫu Observer):

    queued ──► started ──► done
       │          │
       └──────────┴──► cancelled   (Dừng)

Speaker không biết gì về WebSocket hay cơ sở dữ liệu: tầng trên đăng ký listener để ghi lịch sử,
còn sự kiện hiển thị (phụ đề, trạng thái) đi qua hàm emit.
"""
import csv
import itertools
import logging
import queue
import threading
import time
from pathlib import Path

import numpy as np

from .text_utils import normalize, split_segments

log = logging.getLogger(__name__)

SILENT_CAPTION_S = 1.5         # đoạn chỉ có mặt cười, emoji: không có tiếng, phụ đề hiện chừng này
LOG_FIELDS = ["time", "job", "seg", "chars", "audio_s", "synth_ms", "queue_ms", "start_ms", "device_ms"]


class Speaker:
    def __init__(self, engine, sink, emit, max_queue=5, max_chars=400, log_path=None):
        self.engine, self.sink, self.emit = engine, sink, emit
        self.max_chars = max_chars
        self.log_path = Path(log_path) if log_path else None
        self._jobs = queue.Queue(maxsize=max_queue)   # lệnh nói đang chờ
        self._ready = queue.Queue(maxsize=2)          # đoạn đã tổng hợp, chờ phát
        self._gen = 0                                 # tăng mỗi lần Stop để huỷ mọi việc đang dở
        self._live = {}                               # job id -> job chưa xong (đang chờ + đang làm)
        self._listeners = []
        self._lock = threading.Lock()
        self._submit_lock = threading.Lock()          # chỉ một lệnh được thêm vào hàng đợi tại một thời điểm
        self._ids = itertools.count(1)
        self._running = True
        sink.prepare(engine.sample_rate)
        self._threads = [threading.Thread(target=t, daemon=True, name=n)
                         for t, n in ((self._synth_loop, "tts-synth"), (self._play_loop, "tts-play"))]
        for t in self._threads:
            t.start()

    # ---- listener ------------------------------------------------------------
    def add_listener(self, fn):
        self._listeners.append(fn)

    def _notify(self, event, job):
        for fn in self._listeners:
            try:
                fn(event, job)
            except Exception:                         # listener lỗi không được làm chết luồng phát
                log.exception("Listener lỗi khi xử lý sự kiện %s", event)

    # ---- API cho tầng trên ----------------------------------------------------
    def status(self):
        with self._lock:
            n = len(self._live)
        return {"type": "status", "state": "speaking" if n else "idle", "pending": n}

    def submit(self, text, params=None, source="api"):
        """Trả (True, job_id) hoặc (False, 'empty' | 'queue_full').
        params: thông số giọng riêng cho câu này (nghe thử); source: nơi gửi, để ghi lịch sử."""
        text = normalize(text, self.max_chars)
        if not text:
            return False, "empty"
        with self._submit_lock:                       # chỉ submit() thêm vào _jobs, nên đã còn chỗ thì put không thể đầy
            if self._jobs.full():
                return False, "queue_full"
            job = {"id": next(self._ids), "text": text, "t_submit": time.perf_counter(),
                   "params": params, "source": source, "audio_s": 0.0, "error": None}
            self._notify("queued", job)               # trước khi luồng tổng hợp thấy job, để "queued" luôn tới đầu tiên
            with self._lock:
                job["gen"] = self._gen
                self._live[job["id"]] = job
                self._jobs.put_nowait(job)
        self.emit(self.status())
        return True, job["id"]

    def stop(self):
        """Ngắt ngay: huỷ lệnh đang chờ, đoạn đã tổng hợp và đoạn đang phát."""
        with self._lock:
            self._gen += 1
            for q in (self._jobs, self._ready):
                while True:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
            cancelled = list(self._live.values())
            self._live.clear()
            now = time.perf_counter()
            for job in cancelled:                     # đoạn đang phát dở: tính phần đã phát
                t_play, secs = job.pop("playing", (now, 0.0))
                job["audio_s"] += min(secs, now - t_play)
        for job in cancelled:
            self._notify("cancelled", job)
        self.emit({"type": "caption_clear"})
        self.emit(self.status())

    def close(self):
        self._running = False
        self._gen += 1                                # để đoạn đang phát dừng ngay
        for t in self._threads:
            t.join(timeout=1)
        self.sink.close()

    # ---- luồng 1: tổng hợp ---------------------------------------------------
    def _synth_loop(self):
        while self._running:
            try:
                job = self._jobs.get(timeout=0.2)
            except queue.Empty:
                continue
            gen = job["gen"]
            if gen != self._gen:
                continue
            segments = split_segments(job["text"])
            if not segments:
                self._finish_job(gen, job)
                continue
            for idx, text in enumerate(segments):
                if gen != self._gen:
                    break
                t_start = time.perf_counter()
                audio, error, caption = None, None, text
                try:
                    params = job["params"] or self.engine.params
                    caption = self.engine.caption_text(text)
                    audio = self.engine.synthesize(text, params)
                    if idx < len(segments) - 1 and len(audio):          # nghỉ giữa các câu
                        pause = np.zeros(int(self.engine.sample_rate * params["pause_ms"] / 1000), np.float32)
                        audio = np.concatenate([audio, pause])
                except Exception as exc:                      # không để một lỗi làm chết luồng
                    error = exc
                    job["error"] = f"{type(exc).__name__}: {exc}"
                    log.exception("Lỗi tổng hợp job %s", job["id"])
                item = {"gen": gen, "job": job, "seg": idx, "text": text, "caption": caption, "audio": audio,
                        "last": error is not None or idx == len(segments) - 1,
                        "t_synth_start": t_start, "t_synth_done": time.perf_counter()}
                if error is not None:
                    self.emit({"type": "error", "message": f"Lỗi tổng hợp giọng nói: {error}"})
                if not self._put(item, gen) or error is not None:
                    break

    def _put(self, item, gen):
        while gen == self._gen and self._running:
            try:
                self._ready.put(item, timeout=0.1)
                return True
            except queue.Full:
                pass
        return False

    # ---- luồng 2: phát + gửi phụ đề -------------------------------------------
    def _play_loop(self):
        while self._running:
            try:
                item = self._ready.get(timeout=0.2)
            except queue.Empty:
                continue
            gen, job = item["gen"], item["job"]
            if gen != self._gen:
                continue
            audio, rate = item["audio"], self.engine.sample_rate
            if audio is not None and len(audio):
                t_play = time.perf_counter()
                if "t_start" not in job:
                    job["t_start"] = t_play
                    job["synth_ms"] = round((item["t_synth_done"] - item["t_synth_start"]) * 1000)
                    self._notify("started", job)
                self.emit({"type": "caption", "text": item["caption"], "job": job["id"],
                           "seg": item["seg"], "duration": round(len(audio) / rate, 2)})
                with self._lock:
                    if gen != self._gen:
                        continue
                    job["playing"] = (time.perf_counter(), len(audio) / rate)
                finished = False
                try:
                    finished = self.sink.play(audio, rate, lambda: gen != self._gen)
                except Exception as exc:
                    job["error"] = f"{type(exc).__name__}: {exc}"
                    log.exception("Lỗi phát âm thanh job %s", job["id"])
                    self.emit({"type": "error", "message": f"Lỗi phát âm thanh: {exc}"})
                with self._lock:                      # stop() đã lấy "playing" thì phần đã phát được tính ở đó
                    if job.pop("playing", None) and finished:
                        job["audio_s"] += len(audio) / rate
                self._log(item, len(audio) / rate, t_play)
            elif audio is not None:                   # chỉ có mặt cười: hiện phụ đề, không phát gì
                self.emit({"type": "caption", "text": item["caption"], "job": job["id"],
                           "seg": item["seg"], "duration": SILENT_CAPTION_S})
                end = time.perf_counter() + SILENT_CAPTION_S
                while gen == self._gen and time.perf_counter() < end:
                    time.sleep(0.02)
            if item["last"]:
                self._finish_job(gen, job)

    def _finish_job(self, gen, job):
        with self._lock:
            if gen != self._gen or self._live.pop(job["id"], None) is None:
                return
        self._notify("done", job)
        self.emit(self.status())

    def _log(self, item, audio_s, t_play):
        """start_ms của seg 0 = độ trễ phần mềm từ lúc nhận lệnh đến lúc bắt đầu phát;
        nghe thấy thật ≈ start_ms + device_ms (độ trễ bộ đệm thiết bị)."""
        if not self.log_path:
            return
        try:
            self._write_log(item, audio_s, t_play)
        except Exception as exc:                      # vd. file đang mở trong Excel: bỏ dòng này, không làm chết luồng phát
            log.warning("Không ghi được %s: %s", self.log_path, exc)

    def _write_log(self, item, audio_s, t_play):
        job = item["job"]
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.log_path.exists()
        with self.log_path.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(LOG_FIELDS)
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), job["id"], item["seg"], len(item["text"]),
                        round(audio_s, 2),
                        round((item["t_synth_done"] - item["t_synth_start"]) * 1000),
                        round((item["t_synth_start"] - job["t_submit"]) * 1000),
                        round((t_play - job["t_submit"]) * 1000),
                        self.sink.latency_ms()])
