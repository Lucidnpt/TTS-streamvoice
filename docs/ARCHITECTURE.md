# Kiến trúc StreamVoice

StreamVoice là ứng dụng chuyển văn bản thành giọng nói (TTS) thời gian thực cho người livestream. Streamer gõ chữ, bấm nút hoặc phím tắt; StreamVoice tổng hợp giọng bằng Piper ngay trên máy, phát vào thiết bị âm thanh ảo (VB-CABLE) để OBS thu, và đẩy phụ đề tới trang overlay trong OBS.

Tài liệu gồm: yêu cầu → kiến trúc tổng thể → sơ đồ UML → quyết định thiết kế → bảo mật → kiểm thử và đánh giá → kết quả review và các thay đổi.

---

## 1. Yêu cầu

**Chức năng**

| Mã | Yêu cầu |
|---|---|
| F1 | Gõ chữ hoặc bấm câu nói nhanh để đọc, kèm phụ đề trên OBS |
| F2 | Phím tắt toàn cục, dùng được cả khi đang trong game |
| F3 | Dừng ngay câu đang đọc và xóa hàng đợi |
| F4 | Đọc đúng câu tiếng Việt có từ tiếng Anh, từ viết tắt, số, giờ, ngày, tiền |
| F5 | Chỉnh kiểu giọng, từ điển cách đọc, từ viết tắt, kiểu phụ đề ngay trong ứng dụng |
| F6 | Điều khiển từ trình duyệt hoặc điện thoại trong mạng LAN; REST API cho công cụ ngoài (Stream Deck...) |
| F7 | Lưu lịch sử mọi lần đọc và thống kê độ trễ |

**Phi chức năng**

| Mã | Yêu cầu | Cách đáp ứng |
|---|---|---|
| N1 | Độ trễ thấp từ lúc gửi tới lúc nghe thấy | Model nạp sẵn và chạy khởi động; luồng âm thanh mở sẵn; chia câu; tổng hợp song song với phát |
| N2 | Dừng gần như tức thì | Biến đếm thế hệ, kiểm tra sau mỗi khối âm thanh 30 ms |
| N3 | Chạy offline, không cần GPU | Piper (ONNX Runtime) chạy trên CPU |
| N4 | Không ai khác trong mạng LAN điều khiển được | Mặc định chỉ nghe ở máy cục bộ; PIN ngẫu nhiên → token phiên, khóa khi dò PIN |
| N5 | Lỗi cấu hình phát hiện lúc khởi động, không phải giữa buổi stream | `config.json` được kiểm tra bằng Pydantic khi nạp |
| N6 | Dễ thay thế engine TTS hay thiết bị phát; test được không cần phần cứng | Giao diện `TTSEngine` / `AudioSink`; engine và sink giả |

---

## 2. Kiến trúc tổng thể

Kiến trúc phân lớp. Mỗi lớp chỉ gọi lớp ngay dưới, và tầng nghiệp vụ không phụ thuộc FastAPI.

```mermaid
flowchart TB
    subgraph UI["Giao diện"]
        CP["control.html<br/>(app desktop / trình duyệt / điện thoại)"]
        OV["overlay.html<br/>(OBS Browser Source)"]
        HKEY["Phím tắt toàn cục"]
        EXT["Công cụ ngoài<br/>(Stream Deck, AutoHotkey)"]
    end
    subgraph API["Tầng API"]
        APP["app.py<br/>định tuyến, đổi lỗi -> mã HTTP"]
        AUTH["auth.py<br/>PIN -> token, khóa khi dò PIN"]
        HUB["hub.py<br/>kênh control / overlay"]
    end
    subgraph Domain["Tầng nghiệp vụ"]
        SET["SettingsService<br/>kiểm tra, lưu, áp dụng cài đặt"]
        SP["Speaker<br/>hàng đợi + 2 luồng"]
        HIS["HistoryStore<br/>lịch sử, thống kê"]
        HKM["HotkeyManager"]
    end
    subgraph Infra["Tầng hạ tầng"]
        ENG["PiperEngine / FakeEngine<br/>+ pronounce, spoken"]
        SINK["SoundDeviceSink / NullSink"]
        DB[("SQLite<br/>data/history.db")]
        CFG[("config.json<br/>kiểm tra bằng schemas.py")]
    end

    CP -- "HTTP + WebSocket" --> APP
    EXT -- "REST + X-Pin" --> APP
    OV -- "WebSocket" --> HUB
    HKEY --> HKM --> SP
    APP --> AUTH
    APP --> SET & SP & HIS
    SET --> CFG
    SET --> ENG
    SET --> HKM
    SP --> ENG & SINK
    SP -. "sự kiện job (Observer)" .-> HIS
    HIS --> DB
    SP -. "phụ đề, trạng thái" .-> HUB
    HUB --> CP & OV
```

| Module | Tầng | Trách nhiệm |
|---|---|---|
| `run.py` | khởi chạy | Đọc tham số, cấu hình logging, nạp và kiểm tra cấu hình, mở cửa sổ app hoặc chỉ chạy server |
| `backend/app.py` | API | Định tuyến HTTP/WebSocket, xác thực, đổi lỗi nghiệp vụ thành mã HTTP. `build_services()` là nơi duy nhất lắp ráp các thành phần |
| `backend/auth.py` | API | Đăng nhập bằng PIN → token; kiểm tra `X-Pin`; khóa tạm địa chỉ nhập sai nhiều lần |
| `backend/hub.py` | API | Gửi sự kiện thời gian thực, tách kênh overlay (không đăng nhập) và control (đã đăng nhập) |
| `backend/schemas.py` | dùng chung | Mô hình Pydantic cho API và cho `config.json` |
| `backend/settings_service.py` | nghiệp vụ | Chuẩn hóa, kiểm tra trùng phím/từ, lưu xuống file, áp dụng cho engine và phím tắt |
| `backend/speaker.py` | nghiệp vụ | Hàng đợi, luồng tổng hợp, luồng phát, dừng; phát sự kiện vòng đời job |
| `backend/history.py` | nghiệp vụ | Ghi lịch sử từ sự kiện job vào SQLite; truy vấn và thống kê |
| `backend/hotkeys.py` | nghiệp vụ | Đăng ký phím tắt toàn cục |
| `backend/lan.py` | nghiệp vụ | Điều khiển từ điện thoại: chọn card mạng, mở/đóng cổng nghe thứ hai, đổi PIN, mã QR |
| `backend/interfaces.py` | hợp đồng | Giao diện `TTSEngine`, `AudioSink` |
| `backend/tts_engine.py` | hạ tầng | Piper: tạo văn bản để đọc (viết tắt, Việt hóa từ tiếng Anh, số), tổng hợp, chuẩn hóa độ lớn |
| `backend/pronounce.py`, `spoken.py`, `text_utils.py` | hạ tầng | Xử lý văn bản tiếng Việt |
| `backend/audio_out.py` | hạ tầng | Mở và phát ra thiết bị âm thanh, ngắt được |
| `backend/config.py` | hạ tầng | Giá trị mặc định, đọc/ghi `config.json`; thư mục dữ liệu, lần chạy đầu, chép dữ liệu từ bản cũ |

---

## 3. Sơ đồ UML

### 3.1 Use case

```mermaid
flowchart LR
    S(("Streamer"))
    T(("Công cụ ngoài<br/>(Stream Deck)"))
    O(("OBS"))
    subgraph System["StreamVoice"]
        U1([Gõ chữ / bấm câu nói nhanh để đọc])
        U2([Bấm phím tắt toàn cục])
        U3([Dừng đọc])
        U4([Chỉnh câu nói nhanh, phím tắt])
        U5([Chỉnh kiểu giọng, cách đọc, viết tắt])
        U6([Chỉnh kiểu phụ đề])
        U7([Xem lịch sử và thống kê])
        U8([Hiển thị phụ đề])
        U9([Đăng nhập / đăng xuất])
    end
    S --> U1 & U2 & U3 & U4 & U5 & U6 & U7 & U9
    T --> U1 & U3
    O --> U8
```

### 3.2 Sơ đồ lớp

```mermaid
classDiagram
    class TTSEngine {
        <<interface>>
        sample_rate
        params
        synthesize(text, params)
        set_pronunciations(entries, english_words, abbreviations)
        default_reading(word)
    }
    class AudioSink {
        <<interface>>
        prepare(sample_rate)
        play(audio, sample_rate, should_stop)
        latency_ms()
        close()
    }
    class PiperEngine
    class FakeEngine
    class SoundDeviceSink
    class NullSink
    TTSEngine <|.. PiperEngine
    TTSEngine <|.. FakeEngine
    AudioSink <|.. SoundDeviceSink
    AudioSink <|.. NullSink

    class Speaker {
        submit(text, params, source)
        stop()
        status()
        add_listener(fn)
    }
    class HistoryStore {
        on_job(event, job)
        recent(limit)
        stats(hours)
    }
    class SettingsService {
        current()
        update(data)
        apply_runtime()
    }
    class HotkeyManager {
        apply(phrases, stop_hotkey, enabled)
        clear()
    }
    class AuthManager {
        login(pin, client)
        check_pin(pin, client)
        valid(token)
        logout(token)
    }
    class Hub {
        overlays
        controls
        broadcast(event)
    }
    class Services {
        speaker
        settings
        hotkeys
        history
    }

    Speaker --> TTSEngine
    Speaker --> AudioSink
    Speaker ..> HistoryStore : sự kiện job
    SettingsService --> TTSEngine
    SettingsService --> HotkeyManager
    HotkeyManager --> Speaker
    Services *-- Speaker
    Services *-- SettingsService
    Services *-- HotkeyManager
    Services *-- HistoryStore
```

### 3.3 Tuần tự: streamer gõ một câu

```mermaid
sequenceDiagram
    autonumber
    participant UI as control.html
    participant API as app.py
    participant SP as Speaker
    participant SY as luồng tổng hợp
    participant PL as luồng phát
    participant ENG as PiperEngine
    participant HIS as HistoryStore
    participant OBS as overlay.html

    UI->>API: POST /api/login {pin}
    API-->>UI: {token}
    UI->>API: WebSocket /ws/control {auth, token}
    API-->>UI: ready + status
    UI->>API: {type: speak, text}
    API->>SP: submit(text, source="panel")
    SP-->>HIS: on_job("queued")
    SP-->>UI: status (speaking)
    SY->>SP: lấy job khỏi hàng đợi, chia câu
    SY->>ENG: synthesize(câu 1)
    ENG-->>SY: âm thanh câu 1
    SY->>PL: đưa vào hàng chờ phát
    PL-->>HIS: on_job("started"), ghi start_ms
    PL-->>OBS: caption câu 1
    PL->>PL: phát ra CABLE Input
    SY->>ENG: synthesize(câu 2) trong lúc câu 1 đang phát
    PL-->>OBS: caption câu 2
    PL-->>HIS: on_job("done"), ghi audio_s
    PL-->>UI: status (idle)
```

### 3.4 Trạng thái một lần đọc

```mermaid
stateDiagram-v2
    [*] --> queued: submit()
    queued --> speaking: bắt đầu phát đoạn đầu
    queued --> cancelled: Dừng
    speaking --> done: phát xong
    speaking --> failed: lỗi tổng hợp / phát
    speaking --> cancelled: Dừng
    done --> [*]
    failed --> [*]
    cancelled --> [*]
```

Hàng đợi đầy hoặc nội dung rỗng thì `submit()` từ chối ngay, không tạo job. Khi khởi động, các dòng còn `queued`/`speaking` từ lần chạy trước được đánh dấu `cancelled`.

### 3.5 Triển khai

```mermaid
flowchart LR
    subgraph PC["Máy streamer (Windows)"]
        APP["StreamVoice<br/>python run.py<br/>FastAPI :8765"]
        CABLE["VB-CABLE"]
        OBS["OBS Studio"]
        FILES[("%APPDATA%/StreamVoice<br/>config.json<br/>data/history.db<br/>logs/latency.csv")]
        VOICES[("voices/*.onnx")]
        APP --- FILES
        APP --- VOICES
        APP -- "âm thanh" --> CABLE -- "Audio Input Capture" --> OBS
        APP -- "ws /ws/overlay" --> OBS
    end
    PHONE["Điện thoại / máy khác<br/>trong mạng LAN"] -- "HTTP + ws /ws/control" --> APP
    DECK["Stream Deck / AutoHotkey"] -- "REST + X-Pin" --> APP
    OBS -- "RTMP" --> PLATFORM["Twitch / YouTube"]
```

---

## 4. Quyết định thiết kế

### D1. Tổng hợp và phát chạy song song

Hai luồng nối với nhau bằng hàng đợi `_ready` (tối đa 2 đoạn). Trong lúc đoạn *n* đang phát, luồng tổng hợp đã làm sẵn đoạn *n+1*, nên giữa các câu không có khoảng lặng chờ tổng hợp. Giới hạn 2 đoạn để không tổng hợp thừa khi người dùng bấm Dừng.

### D2. Chia câu

Câu đầu tiên được tổng hợp và phát ngay, không chờ cả đoạn văn. Thời gian tới lúc nghe thấy phụ thuộc độ dài câu đầu chứ không phụ thuộc tổng độ dài. Phụ đề cũng hiện theo từng câu nên khớp với tiếng.

### D3. Dừng bằng biến đếm thế hệ

`stop()` chỉ tăng `_gen` và xóa hàng đợi. Mọi việc mang thế hệ cũ tự bỏ qua ở điểm kiểm tra gần nhất (sau mỗi khối âm thanh 30 ms). Không cần khóa phức tạp hay giết luồng.

### D4. Observer cho vòng đời job

`Speaker` chỉ phát sự kiện `queued / started / done / cancelled` cho các listener đã đăng ký. `HistoryStore` là một listener. Nhờ vậy `Speaker` không phụ thuộc SQLite, và test được với engine và thiết bị phát giả.

### D5. Strategy cho engine và thiết bị phát

`Speaker` chỉ biết `TTSEngine` và `AudioSink` (`interfaces.py`). Chế độ `--dry-run` và toàn bộ bộ test dùng `FakeEngine`/`NullSink` hoặc engine giả trong test. Đổi sang engine TTS khác chỉ cần một lớp có cùng các phương thức.

### D6. Composition root và tầng nghiệp vụ tách khỏi FastAPI

`build_services()` trong `app.py` là nơi duy nhất tạo và nối các thành phần, trả về `Services`. Route chỉ gọi dịch vụ. `SettingsService` báo lỗi bằng `SettingsError`, tầng API mới đổi thành HTTP 400. Logic cài đặt vì vậy test được trực tiếp, không cần chạy server. `create_app()` nhận `services_factory` để test có thể thay toàn bộ phần dưới.

### D7. Kiểm tra cấu hình khi khởi động

`schemas.AppConfig` dùng chung các mô hình với API. `load_config()` ghép giá trị mặc định (kể cả các mục lồng nhau như `overlay`, `voice`) rồi kiểm tra. Giá trị sai làm chương trình dừng với thông báo chỉ rõ mục nào, thay vì lỗi khó hiểu khi đang stream.

### D8. Tách kênh sự kiện

Overlay chạy trong OBS, không đăng nhập, nên chỉ nhận `caption`, `caption_clear`, `overlay_style`. Trạng thái, lỗi và danh sách câu nói nhanh chỉ gửi tới trang điều khiển đã đăng nhập.

### D9. Cổng nghe thứ hai cho điện thoại

Server chính luôn nghe ở `127.0.0.1`. Khi bật công tắc, `LanListener` mở thêm một `uvicorn.Server` cho cùng app ASGI, trong cùng event loop, gắn vào IP của một card mạng. So với đổi `host` thành `0.0.0.0` rồi khởi động lại: cửa sổ app và OBS không bị ngắt, và các mạng VPN không bị mở theo. Hai server phải chung event loop vì `Hub` gửi sự kiện tới WebSocket của cả hai.

Cấu hình lưu tên card thay vì IP. Cứ 10 giây `PhoneAccess` so địa chỉ hiện tại với địa chỉ đang nghe và gắn lại nếu khác. Lỗi (không có mạng, cổng bận) hiện trong giao diện, không làm dừng app.

### D10. Tách dữ liệu người dùng khỏi chương trình

Cấu hình, lịch sử và log nằm trong `%APPDATA%\StreamVoice`, vì thư mục cài đặt có thể không ghi được và bị thay khi cập nhật. `init_config()` tạo cấu hình và PIN ở lần chạy đầu, đồng thời chép dữ liệu của bản cũ sang mà không xóa bản gốc.

---

## 5. Bảo mật

| Rủi ro | Biện pháp |
|---|---|
| Người khác trong mạng LAN điều khiển máy đọc | Mọi API trừ `/api/login` cần token phiên hoặc `X-Pin`. WebSocket điều khiển chỉ nhận token |
| Dò PIN | Sai 5 lần trong 60 giây → khóa địa chỉ đó 60 giây (HTTP 429, áp dụng cho cả đăng nhập lẫn `X-Pin`). So sánh PIN bằng `secrets.compare_digest` |
| PIN lộ từ trình duyệt | Trình duyệt chỉ lưu token ngẫu nhiên 192 bit (hết hạn sau 12 giờ không dùng, thu hồi được bằng nút Thoát), không lưu PIN |
| Mở ra mạng với PIN ai cũng biết | PIN sinh ngẫu nhiên cho từng máy. PIN `1234` của bản cũ bị thay khi bật điều khiển từ điện thoại; `run.py` không chạy nếu tự mở bằng `host` với PIN này |
| Lộ ra mạng VPN | Chỉ gắn vào một card mạng; không tự chọn card VPN hay máy ảo |
| Điện thoại đã đăng nhập đọc PIN hoặc đổi cấu hình mạng | `/api/phone*` chỉ nhận yêu cầu từ chính máy tính |
| Thiết bị lạ còn phiên cũ | Đổi PIN thu hồi mọi phiên khác và ngắt WebSocket của chúng ngay |
| PIN trong mã QR | Nằm sau dấu `#` nên không được gửi trong URL tới server; trang xóa nó khỏi thanh địa chỉ |
| Nghe lén trên mạng (giới hạn đã biết) | Kết nối là HTTP, chưa mã hóa: chỉ nên dùng trong mạng tin cậy |
| Overlay lộ thông tin | Overlay chỉ nhận sự kiện hiển thị (D8) |
| Chèn CSS qua tên font | Pydantic: mẫu regex chặn `;{}<>"` |
| Dữ liệu vào quá lớn | Giới hạn độ dài cho mọi trường văn bản và số phần tử danh sách |

---

## 6. Kiểm thử và đánh giá

```bash
pip install -r requirements-dev.txt
pytest
```

| Tệp | Phạm vi |
|---|---|
| `tests/test_regressions.py` | Mỗi test ứng với một lỗi đã sửa ở mục 7.1 |
| `tests/test_text.py` | Chia câu; đọc số, giờ, ngày, đơn vị; bỏ emoji; nhận diện âm tiết Việt; từ viết tắt; Việt hóa từ tiếng Anh và từ điển người dùng |
| `tests/test_speaker.py` | Vòng đời job, thứ tự phát, Dừng, hàng đợi đầy, lỗi tổng hợp không làm chết luồng, thông số nghe thử, ghi lịch sử |
| `tests/test_config_auth_settings.py` | Ghép và kiểm tra `config.json`; đăng nhập, token, khóa khi dò PIN; `SettingsService` (lưu, áp dụng, báo trùng); thống kê |
| `tests/test_api.py` | Tích hợp đầu cuối qua HTTP/WebSocket ở chế độ `--dry-run`: xác thực, `X-Pin`, khóa, đăng xuất, lịch sử, cài đặt, tách kênh overlay |
| `tests/test_phone.py` | Lần chạy đầu, PIN ngẫu nhiên, chép dữ liệu cũ; chọn mạng, mở/đóng cổng thật, đổi IP, quyền chỉ trên máy tính, đổi PIN |

GitHub Actions chạy toàn bộ test trên Windows và Ubuntu, Python 3.10 và 3.12, mỗi lần push.

**Số liệu cho báo cáo.**

- `GET /api/stats`: số lần đọc theo trạng thái và theo nguồn; độ trễ tới lúc bắt đầu phát (`start_ms`) và thời gian tổng hợp câu đầu (`synth_ms`) với trung bình, p50, p95, max. Tab **Lịch sử** hiển thị cùng số liệu.
- Bảng `speech` trong `data/history.db`: một dòng mỗi lần đọc, xuất được ra CSV bằng bất kỳ công cụ SQLite nào.
- `logs/latency.csv`: chi tiết từng đoạn câu (`synth_ms`, `queue_ms`, `start_ms`, `device_ms`).

Thí nghiệm gợi ý: so sánh `start_ms` khi có và không chia câu, giữa các kiểu giọng, và giữa các mức `max_queue`.

---

## 7. Kết quả review và các thay đổi

| # | Vấn đề trong code trước đây | Ảnh hưởng | Đã sửa |
|---|---|---|---|
| 1 | Trình duyệt lưu PIN dạng chữ thường trong `localStorage`, gửi PIN ở mọi yêu cầu | Ai mở được trình duyệt là có PIN | Đăng nhập một lần lấy token; chỉ lưu token; có Thoát |
| 2 | Không giới hạn số lần nhập sai PIN | Dò được PIN 4 số qua mạng LAN | Khóa tạm theo địa chỉ |
| 3 | Overlay và trang điều khiển dùng chung một kênh WebSocket | Trang overlay không đăng nhập vẫn nhận lỗi, trạng thái, danh sách câu nói nhanh | Tách kênh (`hub.py`) |
| 4 | Chạy trên LAN với PIN `1234` chỉ in cảnh báo | Dễ bỏ qua | Không cho chạy |
| 5 | `app.py` vừa định tuyến, vừa chứa mô hình dữ liệu, vừa chứa nghiệp vụ cài đặt, vừa lắp ráp thành phần qua một dict `box` | Khó đọc, khó test, khó thay đổi | Tách `schemas.py`, `settings_service.py`, `hub.py`; `build_services()` trả `Services` có kiểu |
| 6 | Tầng API chọc thẳng vào `speaker.engine` để đổi cài đặt | Phụ thuộc chéo giữa các tầng | Mọi thay đổi đi qua `SettingsService.apply_runtime()` |
| 7 | `config.json` không được kiểm tra; chỉ `overlay` được ghép với mặc định | Giá trị sai gây lỗi giữa chừng; thiếu một khóa trong `voice` làm mất mặc định | Kiểm tra bằng Pydantic khi nạp, ghép mọi mục lồng nhau |
| 8 | Không có lịch sử hay thống kê, chỉ có CSV thô | Thiếu số liệu đánh giá | `HistoryStore` (SQLite) + `/api/history`, `/api/stats` + tab Lịch sử |
| 9 | `Speaker` chỉ đếm số job, không biết job nào đang chạy | Không ghi được trạng thái từng lần đọc | Theo dõi từng job, phát sự kiện vòng đời (Observer) |
| 10 | Khi server tắt, `emit()` để lại coroutine chưa chạy | Cảnh báo `coroutine was never awaited` | Đóng coroutine khi event loop đã dừng |
| 11 | `close()` không dừng đoạn đang phát | Tắt app phải chờ hết câu | Tăng thế hệ và chờ luồng kết thúc |
| 12 | Thông báo bằng `print` rải rác | Không lọc được mức độ, không có thời gian | Dùng `logging`, thêm `--verbose` |
| 13 | Không có test và CI | Sửa một chỗ có thể hỏng chỗ khác mà không biết | 55 test + GitHub Actions trên Windows và Ubuntu |

### 7.1 Rà soát lần hai

| # | Vấn đề | Đã sửa |
|---|---|---|
| 1 | `latency.csv` bị khóa (đang mở trong Excel) làm chết luồng phát | Lỗi ghi log chỉ cảnh báo và bỏ dòng đó |
| 2 | Thiết bị âm thanh lỗi một lần là không phát được nữa | Quét lại thiết bị, mở lại luồng và phát tiếp; chưa được thì câu sau thử lại |
| 3 | `PUT /api/settings` thiếu trường làm mất cài đặt | Chỉ đổi trường được gửi, kể cả trong `overlay` và `voice` |
| 4 | Giữ phím tắt làm câu bị đọc nhiều lần | Chỉ nhận một lần cho tới khi nhả phím |
| 5 | Cấu hình sai kiểu vẫn qua kiểm tra | Dùng giá trị đã ép kiểu; chấp nhận UTF-8 có BOM; báo rõ khi thiếu file giọng |
| 6 | Lịch sử kẹt ở `queued`; câu bị dừng ghi 0 giây | Báo `queued` trước khi đưa job vào hàng đợi; cộng phần đã phát khi Dừng |
| 7 | Mất chữ vừa gõ khi mất kết nối hoặc hàng đợi đầy | Giữ lại hoặc trả chữ về ô nhập |
| 8 | Phiên hết hạn giữa buổi stream | Gia hạn mỗi lần dùng; trang điều khiển tự giữ phiên |
| 9 | `config.json` chứa PIN nằm trong Git | Chỉ đưa `config.example.json` lên Git |
| 10 | Lịch sử tăng mãi | Nút xóa, `DELETE /api/history`, `history_days` |
| 11 | Đọc sai link, "TP.", "ace" | Thay link, mở rộng chức danh và địa danh, bỏ "ace" khỏi danh sách mặc định |
| 12 | `adjust_voice.py` trộn hai bộ thông số trong một thư mục | Dừng và yêu cầu `--overwrite` |
