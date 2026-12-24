"""Lịch sử đọc (SQLite): mỗi lệnh nói là một dòng, kèm nguồn gửi, trạng thái và độ trễ.

Dùng làm số liệu cho báo cáo (độ trễ p50/p95 theo nguồn, tỉ lệ bị huỷ...) và để streamer xem lại
những gì đã đọc. Ghi qua listener của Speaker nên Speaker không phụ thuộc vào cơ sở dữ liệu.
"""
import logging
import sqlite3
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS speech (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        REAL    NOT NULL,              -- thời điểm nhận lệnh (epoch, giây)
    source    TEXT    NOT NULL,              -- panel | hotkey | api | preview
    text      TEXT    NOT NULL,
    chars     INTEGER NOT NULL,
    status    TEXT    NOT NULL,              -- queued | speaking | done | cancelled | failed
    start_ms  INTEGER,                       -- nhận lệnh -> bắt đầu phát
    synth_ms  INTEGER,                       -- thời gian tổng hợp đoạn đầu tiên
    audio_s   REAL,                          -- tổng thời lượng đã phát
    error     TEXT
);
CREATE INDEX IF NOT EXISTS idx_speech_ts ON speech(ts);
"""

STATUS = {"queued": "queued", "started": "speaking", "done": "done", "cancelled": "cancelled"}


class HistoryStore:
    def __init__(self, path, keep_days=None):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._rows = {}                           # job id -> rowid
        with self._lock:
            if path != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)
            # Lần chạy trước tắt giữa chừng: lệnh chưa xong coi như bị huỷ.
            self._db.execute("UPDATE speech SET status='cancelled' WHERE status IN ('queued','speaking')")
            if keep_days:
                self._db.execute("DELETE FROM speech WHERE ts<?", (time.time() - keep_days * 86400,))
            self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()

    # ---- listener của Speaker ------------------------------------------------------
    def on_job(self, event, job):
        if event == "queued":
            with self._lock:
                cur = self._db.execute(
                    "INSERT INTO speech (ts, source, text, chars, status) VALUES (?,?,?,?,?)",
                    (time.time(), job["source"], job["text"], len(job["text"]), "queued"))
                self._db.commit()
                self._rows[job["id"]] = cur.lastrowid
            return
        row = self._rows.get(job["id"])
        if row is None:
            return
        status = STATUS.get(event)
        if status is None:
            return
        if event == "done" and job.get("error"):
            status = "failed"
        fields = {"status": status, "error": job.get("error")}
        if "t_start" in job:
            fields["start_ms"] = round((job["t_start"] - job["t_submit"]) * 1000)
            fields["synth_ms"] = job.get("synth_ms")
        if event in ("done", "cancelled"):
            fields["audio_s"] = round(job.get("audio_s", 0.0), 2)
            self._rows.pop(job["id"], None)
        cols = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            self._db.execute(f"UPDATE speech SET {cols} WHERE id=?", (*fields.values(), row))
            self._db.commit()

    def clear(self):
        """Xóa lịch sử, trừ các câu đang chờ hoặc đang đọc. Trả số dòng đã xóa."""
        with self._lock:
            n = self._db.execute("DELETE FROM speech WHERE status NOT IN ('queued','speaking')").rowcount
            self._db.commit()
        return n

    # ---- truy vấn ------------------------------------------------------------------
    def recent(self, limit=100):
        limit = max(1, min(int(limit), 1000))
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM speech ORDER BY id DESC LIMIT ?", (limit,))]

    def stats(self, hours=24):
        since = time.time() - hours * 3600
        with self._lock:
            by_status = dict(self._db.execute(
                "SELECT status, COUNT(*) FROM speech WHERE ts>=? GROUP BY status", (since,)).fetchall())
            by_source = dict(self._db.execute(
                "SELECT source, COUNT(*) FROM speech WHERE ts>=? GROUP BY source", (since,)).fetchall())
            start = [r[0] for r in self._db.execute(
                "SELECT start_ms FROM speech WHERE ts>=? AND start_ms IS NOT NULL", (since,))]
            synth = [r[0] for r in self._db.execute(
                "SELECT synth_ms FROM speech WHERE ts>=? AND synth_ms IS NOT NULL", (since,))]
            audio = self._db.execute("SELECT COALESCE(SUM(audio_s), 0) FROM speech WHERE ts>=?",
                                     (since,)).fetchone()[0]
        return {"hours": hours, "by_status": by_status, "by_source": by_source,
                "start_ms": summarize(start), "synth_ms": summarize(synth), "audio_s": round(audio, 1)}


def summarize(values):
    """Số lượng, trung bình và các phân vị (lấy theo hạng gần nhất)."""
    if not values:
        return {"count": 0, "avg": None, "p50": None, "p95": None, "max": None}
    v = sorted(values)

    def pick(q):
        return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]
    return {"count": len(v), "avg": round(sum(v) / len(v)), "p50": pick(.5), "p95": pick(.95), "max": v[-1]}
