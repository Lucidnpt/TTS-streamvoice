"""Gửi sự kiện thời gian thực tới các trang đang mở, tách theo kênh.

- overlay: trang phụ đề trong OBS, KHÔNG cần đăng nhập -> chỉ nhận sự kiện hiển thị.
- control: bảng điều khiển đã đăng nhập -> nhận thêm trạng thái, lỗi, danh sách câu nói nhanh.
Nếu dùng chung một kênh, bất kỳ ai trong mạng LAN mở /overlay cũng đọc được thông báo lỗi và cài đặt.
"""
import json

OVERLAY_EVENTS = {"caption", "caption_clear", "overlay_style"}


class Hub:
    def __init__(self):
        self.overlays = set()
        self.controls = set()

    async def broadcast(self, event):
        targets = set(self.controls)
        if event.get("type") in OVERLAY_EVENTS:
            targets |= self.overlays
        data = json.dumps(event, ensure_ascii=False)
        for ws in targets:
            try:
                await ws.send_text(data)
            except Exception:
                self.overlays.discard(ws)
                self.controls.discard(ws)
