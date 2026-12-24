"""Speaker: vòng đời job, dừng, hàng đợi đầy, lỗi tổng hợp, và ghi lịch sử qua listener."""
import threading

from backend.history import HistoryStore
from backend.speaker import Speaker

from .conftest import SlowSink, TinyEngine, wait_until


def make(engine=None, factor=1.0, max_queue=5):
    events, lock = [], threading.Lock()
    emitted = []
    sp = Speaker(engine or TinyEngine(), SlowSink(factor), emitted.append, max_queue=max_queue)

    def on_job(event, job):
        with lock:
            events.append((event, job["text"]))
    sp.add_listener(on_job)
    return sp, events, emitted


def test_jobs_play_in_order_with_lifecycle_events():
    sp, events, emitted = make()
    try:
        assert sp.submit("Một.", source="panel")[0]
        assert sp.submit("Hai.")[0]
        assert wait_until(lambda: [e for e in events if e[0] == "done"] == [("done", "Một."), ("done", "Hai.")])
        assert [e for e, t in events if t == "Một."] == ["queued", "started", "done"]
        assert sp.status() == {"type": "status", "state": "idle", "pending": 0}
        assert any(e.get("type") == "caption" and e["text"] == "Một." for e in emitted)
    finally:
        sp.close()


def test_stop_cancels_queued_and_playing():
    sp, events, emitted = make(factor=5)
    try:
        for i in range(3):
            sp.submit(f"Câu số {i} " * 5)
        assert wait_until(lambda: any(e == "started" for e, _ in events))
        sp.stop()
        assert sum(e == "cancelled" for e, _ in events) == 3
        assert sp.status()["pending"] == 0
        assert {"type": "caption_clear"} in emitted
        assert not wait_until(lambda: any(e == "done" for e, _ in events), timeout=0.3)
    finally:
        sp.close()


def test_queue_full_and_empty():
    sp, events, _ = make(factor=20, max_queue=1)
    try:
        assert sp.submit("đang phát " * 10)[0]
        assert wait_until(lambda: any(e == "started" for e, _ in events))
        assert sp.submit("chờ")[0]
        assert sp.submit("thêm") == (False, "queue_full")
        assert sp.submit("   ") == (False, "empty")
    finally:
        sp.stop()
        sp.close()


def test_synth_error_does_not_kill_worker():
    engine = TinyEngine(fail_on="hỏng")
    sp, events, emitted = make(engine)
    try:
        sp.submit("câu hỏng")
        sp.submit("câu tốt")
        assert wait_until(lambda: ("done", "câu tốt") in events)
        assert any(e.get("type") == "error" for e in emitted)
    finally:
        sp.close()


def test_preview_params_are_used_for_that_job_only():
    engine = TinyEngine()
    sp, events, _ = make(engine)
    try:
        custom = dict(engine.params, speed=1.5)
        sp.submit("nghe thử", custom, "preview")
        sp.submit("bình thường")
        assert wait_until(lambda: ("done", "bình thường") in events)
        assert engine.seen[0] == ("nghe thử", custom) and engine.seen[1][1] is engine.params
    finally:
        sp.close()


def test_history_records_status_and_latency():
    store = HistoryStore(":memory:")
    sp, events, _ = make(factor=3)
    sp.add_listener(store.on_job)
    try:
        sp.submit("đọc xong", source="hotkey")
        assert wait_until(lambda: ("done", "đọc xong") in events)
        sp.submit("bị dừng " * 20, source="panel")
        assert wait_until(lambda: ("started", ("bị dừng " * 20).strip()) in events)
        sp.stop()
        rows = {r["source"]: r for r in store.recent()}
        assert rows["hotkey"]["status"] == "done" and rows["hotkey"]["start_ms"] is not None
        assert rows["hotkey"]["audio_s"] > 0
        assert rows["panel"]["status"] == "cancelled"
        stats = store.stats()
        assert stats["by_status"] == {"done": 1, "cancelled": 1}
        assert stats["by_source"] == {"hotkey": 1, "panel": 1}
        assert stats["start_ms"]["count"] == 2
    finally:
        sp.close()
        store.close()
