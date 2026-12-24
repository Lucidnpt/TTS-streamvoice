# StreamVoice

Ứng dụng đọc văn bản thành tiếng (TTS) cho người livestream. Bạn gõ chữ hoặc bấm phím tắt, StreamVoice đọc câu đó vào micro ảo và hiện phụ đề trong OBS. Giọng nói được tổng hợp bằng [Piper](https://github.com/OHF-Voice/piper1-gpl) ngay trên máy, không cần GPU hay dịch vụ đám mây.

Dự án gồm hai phần:

- **Ứng dụng** (`run.py`, `backend/`, `web/`): dùng khi livestream, chạy trên Windows.
- **Bộ công cụ tạo giọng** (`tools/`): sinh dữ liệu, chỉnh giọng, lọc lỗi và fine-tune giọng Piper tiếng Việt.

## Tính năng

- Cửa sổ desktop, hoặc điều khiển bằng trình duyệt trên máy tính.
- Điều khiển từ điện thoại: bật một công tắc rồi quét mã QR.
- Câu nói nhanh kèm phím tắt toàn cục, dùng được cả khi đang trong game.
- Nút Dừng ngắt câu đang đọc và xóa hàng đợi.
- Văn bản được chia theo câu; câu sau được tổng hợp trong lúc câu trước đang phát để giảm khoảng lặng.
- Đọc được câu tiếng Việt lẫn từ tiếng Anh, có từ điển để tự chỉnh cách đọc.
- Tự đọc và hiện phụ đề đầy đủ từ viết tắt ("mn" thành "mọi người"), danh sách chỉnh được trong ứng dụng.
- Bốn kiểu giọng có sẵn, hoặc tự chỉnh tốc độ, độ biến thiên, khoảng nghỉ và âm lượng.
- Đọc số, giờ, ngày, tiền thành chữ và bỏ qua emoji.
- Giao diện sáng và tối, đổi bằng nút ở góc trên bên phải.
- Overlay phụ đề cho OBS: chỉnh cỡ chữ, font, màu, viền và vị trí, cập nhật ngay khi lưu.
- Ghi độ trễ từng câu vào `logs/latency.csv`, và lưu lịch sử mọi lần đọc (SQLite) kèm thống kê trong tab **Lịch sử**.

## Cách hoạt động

Kiến trúc, sơ đồ UML và các quyết định thiết kế: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```
Cửa sổ app / trình duyệt ──WebSocket──┐
Phím tắt toàn cục ────────────────────┼─► hàng đợi ─► tổng hợp (Piper) ─► phát ─► VB-CABLE ─► OBS
REST API ─────────────────────────────┘                                    │
                                                                           └─► phụ đề ─► overlay OBS
```

## Cài đặt

Cần có:

- Windows và Python 3 (đã chạy với Python 3.12).
- [VB-CABLE](https://vb-audio.com/Cable/) để đưa giọng vào OBS.
- OBS Studio.

```powershell
git clone https://github.com/Lucidnpt/TTS-streamvoice.git
cd TTS-streamvoice
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### Thêm giọng đọc

Giọng chính của dự án là `streamvoice`, giọng tiếng Việt tự fine-tune (xem [Giọng `streamvoice` hiện tại](#giọng-streamvoice-hiện-tại)). File giọng không nằm trong repo: chép `streamvoice.onnx` và `streamvoice.onnx.json` vào `voices/`.

Nếu chưa có hai file đó, có thể dùng tạm một giọng Piper có sẵn, cũng là cách để so sánh với giọng `streamvoice`:

```powershell
python -m piper.download_voices vi_VN-vais1000-medium --data-dir voices
```

Lần chạy đầu, StreamVoice tự tạo `config.json` từ `config.example.json` kèm một mã PIN ngẫu nhiên 6 số. Cấu hình và dữ liệu nằm riêng với chương trình, trong `%APPDATA%\StreamVoice`:

| File | Nội dung |
|---|---|
| `config.json` | Cấu hình và mã PIN của máy này |
| `data\history.db` | Lịch sử đọc |
| `logs\latency.csv` | Số liệu độ trễ |

Nếu dùng bản cũ có các file này trong thư mục dự án, chúng được chép sang ở lần chạy đầu và bản gốc được giữ nguyên; từ đó chỉ bản trong `%APPDATA%` được dùng. Đặt biến môi trường `STREAMVOICE_HOME` nếu muốn dùng thư mục khác.

File mẫu đã trỏ tới giọng `streamvoice`. Kiểm tra hai mục sau cho đúng máy bạn (dùng giọng khác thì sửa `model_path`):

```json
"model_path": "voices/streamvoice.onnx",
"output_device": "CABLE Input"
```

Nên ghi `output_device` bằng tên. Số thứ tự thiết bị khác nhau giữa các máy và có thể thay đổi khi cắm thêm thiết bị.

## Chạy

```powershell
python run.py             # mở cửa sổ ứng dụng
python run.py --web       # chỉ chạy server, điều khiển tại http://127.0.0.1:8765/control
python run.py --dry-run   # thử giao diện, không cần giọng và không phát ra tiếng
python run.py --config duong/dan/config.json
```

Kiểm tra thiết bị phát và giọng:

```powershell
python -m backend.audio_out                # liệt kê thiết bị phát
python -m backend.audio_out "CABLE Input"  # phát thử tiếng bíp
python tools/01_test_piper.py --model voices/streamvoice.onnx --text "Xin chào các bạn."
```

## Điều khiển từ điện thoại

1. Trên máy tính, mở tab **Điện thoại** và bật **Điều khiển từ điện thoại**.
2. Cho điện thoại vào cùng mạng Wi-Fi rồi quét mã QR, hoặc mở địa chỉ hiện ở đó và nhập PIN.

- Mở được trên máy tính và điện thoại cùng lúc. Tiếng luôn phát từ máy tính.
- StreamVoice chỉ mở cổng trên một mạng: tự chọn Wi-Fi hoặc mạng dây, không tự chọn VPN (Radmin, ZeroTier...). Muốn dùng mạng khác thì chọn trong tab này. Khi đổi Wi-Fi, địa chỉ được cập nhật sau tối đa 10 giây.
- **Đổi PIN** đăng xuất mọi thiết bị khác. Tab này chỉ dùng được trên máy đang chạy StreamVoice.
- Điện thoại không mở được trang: cho phép Python (hoặc StreamVoice) qua Windows Firewall ở mạng **Private**, và kiểm tra Wi-Fi không chặn các thiết bị thấy nhau (hay gặp ở mạng khách, trường học).
- Kết nối là HTTP, không mã hóa. Không nên bật trên Wi-Fi công cộng.

## Kết nối với OBS

1. **Âm thanh:** thêm nguồn **Audio Input Capture**, chọn **CABLE Output**.
2. **Phụ đề:** thêm nguồn **Browser**, URL `http://127.0.0.1:8765/overlay`, kích thước 1920 × 1080.

Kiểu chữ chỉnh trong tab **Phụ đề** của ứng dụng. URL overlay nhận thêm các tham số sau, được ưu tiên hơn cài đặt trong ứng dụng:

| Tham số | Ý nghĩa |
|---|---|
| `hold=1000` | Thời gian giữ phụ đề sau khi đọc xong (ms) |
| `delay=200` | Hiện phụ đề trễ đi (ms), dùng khi phụ đề hiện sớm hơn tiếng |
| `size`, `font`, `color`, `outline`, `pos` | Kiểu chữ, ví dụ `?size=60&color=ffffff&pos=top` |
| `demo=1` | Luôn hiện một câu mẫu để căn chỉnh |

## Cấu hình

Câu nói nhanh, phím tắt, kiểu giọng, cách đọc, từ viết tắt và kiểu phụ đề chỉnh được trong ứng dụng. Các mục còn lại sửa trong `%APPDATA%\StreamVoice\config.json` rồi khởi động lại:

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `host` | `127.0.0.1` | Nên giữ nguyên. Đặt `0.0.0.0` sẽ mở trên mọi mạng, kể cả VPN, và công tắc điện thoại không còn tác dụng |
| `port` | `8765` | Cổng server |
| `pin` | tự sinh 6 số | Mã PIN cho trang điều khiển và API (ít nhất 4 ký tự). Xem và đổi trong tab **Điện thoại** |
| `phone_access` | `false` | Công tắc **Điều khiển từ điện thoại** |
| `phone_adapter` | `null` | Tên card mạng dùng cho điện thoại; `null` là tự chọn |
| `model_path` | `voices/streamvoice.onnx` | File giọng |
| `output_device` | `CABLE Input` | Tên, một phần tên hoặc số thứ tự thiết bị; `null` là loa mặc định |
| `speed` | `1.0` | Tốc độ đọc chung, nhân với tốc độ của kiểu giọng |
| `max_chars` | `400` | Số ký tự tối đa mỗi lần đọc, phần thừa bị cắt |
| `max_queue` | `5` | Số câu tối đa trong hàng đợi |
| `log_latency` | `true` | Ghi `logs/latency.csv` |
| `history_path` | `data/history.db` | File lịch sử đọc (SQLite); `null` để tắt |
| `history_days` | `null` | Xóa lịch sử cũ hơn số ngày này mỗi lần khởi động; `null` là giữ mãi |
| `theme` | `dark` | Giao diện cửa sổ app: `dark` hoặc `light`. Trình duyệt và điện thoại nhớ lựa chọn riêng |
| `english_words` | `true` | Đọc từ tiếng Anh theo kiểu Việt hóa (chỉ với giọng tiếng Việt) |
| `voice` | kiểu `default` | Kiểu giọng (`default`, `stable`, `slow`, `expressive`) và thông số tự chỉnh |
| `abbreviations` | 17 từ hay gặp | Từ viết tắt: `[{"word": "mn", "full": "mọi người"}]` |
| `pronunciations` | `[]` | Từ điển cách đọc: `[{"word": "animation", "reading": "a ni mây sần"}]` |

Cột "Mặc định" là giá trị dùng khi khóa không có trong `config.json`. Khi khởi động, `config.json` được kiểm tra kiểu và miền giá trị; nếu có mục sai, chương trình dừng và chỉ ra mục đó thay vì lỗi giữa buổi stream.

> **Lưu ý:** PIN `1234` của bản cũ bị thay bằng mã ngẫu nhiên khi bật điều khiển từ điện thoại; nếu tự mở bằng `host` mà PIN vẫn là `1234` thì StreamVoice không chạy. Trang overlay không yêu cầu PIN nên ai trong mạng LAN cũng xem được phụ đề, nhưng overlay chỉ nhận phụ đề và kiểu chữ, không nhận trạng thái hay cài đặt.

Phím tắt mặc định: `Ctrl+Alt+1` đến `Ctrl+Alt+4` cho câu nói nhanh, `Ctrl+Alt+S` để dừng.

### Kiểu giọng

Tab **Giọng nói** có bốn kiểu: Mặc định, Ổn định, Chậm rãi và Biểu cảm. Đánh dấu **Fine tune** để tự chỉnh từng thông số. Nút **Nghe thử** dùng được trước khi lưu.

Mọi câu được đưa về cùng một độ lớn và chừa khoảng trống 1 dB ở đỉnh.

### Số và ký hiệu

Với giọng tiếng Việt, số được đọc thành chữ: "20k" là "hai mươi nghìn", "20h30" là "hai mươi giờ ba mươi phút", "50%" là "năm mươi phần trăm". Emoji và mặt cười như ":)))", ":>>" không được đọc nhưng vẫn hiện trên phụ đề, đường link đọc là "đường link", "TP. HCM" là "thành phố Hồ Chí Minh". Câu không có dấu kết được thêm dấu chấm để nghe không bị cụt. Xuống dòng (Shift+Enter) được nghỉ như dấu chấm. Trên phụ đề, số và ký hiệu vẫn như bạn gõ.

### Từ tiếng Anh và cách đọc

Với giọng tiếng Việt, StreamVoice tự nhận ra từ tiếng Anh trong câu và đọc theo kiểu Việt hóa, ví dụ "animation này thú vị đấy" đọc là "a ni mây sần này thú vị đấy". Phụ đề vẫn giữ nguyên chữ gốc.

Cách đọc được chọn theo thứ tự:

1. Từ điển của bạn trong tab **Cách đọc**. Để trống cách đọc nếu chỉ muốn một từ viết giống tiếng Việt, như "can" hay "me", luôn được coi là tiếng Anh.
2. Từ điển có sẵn `backend/loanwords_vi.txt`, khoảng 380 từ hay gặp khi stream.
3. Tự chuyển từ phiên âm Anh sang âm tiết Việt gần nhất. Cách này kém tự nhiên hơn từ viết tay.

Từ viết tắt có tab **Viết tắt** riêng và được đổi thành nội dung đầy đủ trước các bước trên. Phụ đề cũng hiện nội dung đầy đủ.

Xem một câu được chuyển thành gì (không tính từ viết tắt và từ điển của bạn):

```powershell
python -m backend.pronounce "Bạn có skill tốt đấy"
```

### REST API

| Phương thức | Đường dẫn | Nội dung |
|---|---|---|
| POST | `/api/login` | `{"pin": "..."}`, trả `{"token": "..."}` |
| POST | `/api/logout` | Thu hồi token đang dùng |
| POST | `/api/speak` | `{"text": "..."}` |
| POST | `/api/stop` | Không có |
| GET | `/api/status` | Đang đọc hay rảnh, số câu đang chờ |
| GET | `/api/reading?word=skill` | Cách đọc mặc định của một từ |
| GET, PUT | `/api/settings` | Câu nói nhanh, phím tắt, kiểu phụ đề, kiểu giọng, cách đọc, từ viết tắt. PUT chỉ đổi các trường được gửi |
| GET, PUT | `/api/phone` | Điều khiển từ điện thoại: `{"enabled": true, "adapter": null}`. Chỉ gọi được từ chính máy tính |
| POST | `/api/phone/pin` | Đổi PIN, đăng xuất thiết bị khác. Chỉ gọi được từ chính máy tính |
| GET | `/api/history?limit=100` | Các lần đọc gần nhất |
| DELETE | `/api/history` | Xóa lịch sử |
| GET | `/api/stats?hours=24` | Thống kê: số lần đọc theo trạng thái và nguồn, độ trễ p50/p95 |

Mọi yêu cầu (trừ `/api/login`) cần một trong hai header:

- `Authorization: Bearer <token>`: token lấy từ `/api/login`. Trang điều khiển dùng cách này, trình duyệt chỉ lưu token chứ không lưu PIN.
- `X-Pin: <pin>`: tiện cho Stream Deck, AutoHotkey và các công cụ tự động.

Nhập sai PIN 5 lần trong 1 phút thì địa chỉ đó bị khóa 1 phút (HTTP 429).

```powershell
Invoke-RestMethod http://127.0.0.1:8765/api/stop -Method Post -Headers @{ "X-Pin" = "1234" }
```

## Tạo giọng tiếng Việt riêng

Phần này không cần thiết nếu bạn chỉ dùng giọng có sẵn. Bước 1 đến 4 chạy trên Windows. Bước 5 cần GPU NVIDIA và Ubuntu trên WSL2.

```powershell
pip install zerotts pedalboard pyloudnorm soundfile

# 1. Tạo kịch bản đọc: câu mẫu có sẵn, thêm câu lọc từ một file văn bản
python tools/make_script.py --lang vi --book vanban.txt --n 600

# 2. Sinh âm thanh bằng ZeroTTS từ file zip giọng (thử 10 câu trước, rồi sinh toàn bộ)
python tools/gen_zerotts.py --voice "C:/duong/dan/giong.zip" --test 10
python tools/gen_zerotts.py --voice "C:/duong/dan/giong.zip"

# 3. Chỉnh giọng: nghe thử bằng giao diện, hoặc xử lý cả thư mục bằng dòng lệnh
python tools/adjust_voice_gui.py --in dataset/wavs
python tools/adjust_voice.py --in dataset/wavs --pitch 0.5 --bass -0.5 --treble 0.5

# 4. Đóng gói
python tools/pack_dataset.py --wavs dataset/wavs/macro-output --meta dataset/metadata.csv --out dataset.zip
```

```bash
# 5. Trong Ubuntu (WSL2): cài môi trường, lọc bằng ASR, huấn luyện và xuất vào voices/
bash /mnt/d/project/streamvoice/tools/run_all.sh    # sửa theo đường dẫn trên máy bạn
```

`run_all.sh` chạy trong tmux, tự giảm batch khi hết bộ nhớ GPU và chạy tiếp từ checkpoint cuối khi bạn chạy lại lệnh. Bấm `Ctrl+C` một lần để tạm dừng huấn luyện. Bước lọc dùng PhoWhisper, cần token Hugging Face; nếu không có, script chuyển sang `openai/whisper-medium`.

Script chỉ tự xuất giọng khi chạy đủ số epoch. Để xuất sớm hơn từ một checkpoint:

```bash
source ~/piper1-gpl/.venv/bin/activate
python tools/train_local.py export --run-dir ~/sv/run --checkpoint duong/dan/file.ckpt --out voices
```

Không có GPU phù hợp thì dùng `tools/finetune_piper.ipynb` trên Google Colab.

### Giọng `streamvoice` hiện tại

| Mục | Giá trị |
|---|---|
| Giọng nền | `vi_VN` vais1000, mức medium |
| Dữ liệu | Giọng tổng hợp bằng ZeroTTS |
| Sau khi lọc ASR | 590/652 câu, 28,3 phút |
| Cấu hình huấn luyện | Batch 4, đặt tối đa 2000 epoch, tạm dừng trước khi đủ |
| Checkpoint đã lưu | Epoch 436, `val_mel` 0,3905 |
| Tốc độ đọc | RTF khoảng 0,04; có câu đầu tiên sau khoảng 0,12 giây (đo một lần trên máy phát triển, chưa tính độ trễ thiết bị phát) |

Dữ liệu huấn luyện không có chữ số và từ mượn, nên ứng dụng tự đổi số thành chữ và Việt hóa từ tiếng Anh trước khi đọc.

## Cấu trúc thư mục

```
run.py                     điểm khởi chạy
config.example.json        cấu hình mẫu, chép thành config.json
backend/
  app.py                   tầng API (FastAPI) và nơi lắp ráp các thành phần
  auth.py                  đăng nhập bằng PIN, token phiên, khóa khi dò PIN
  hub.py                   đẩy sự kiện tới trang điều khiển và overlay (tách kênh)
  schemas.py               mô hình dữ liệu, kiểm tra API và config.json
  settings_service.py      nghiệp vụ cài đặt: kiểm tra, lưu, áp dụng
  history.py               lịch sử đọc và thống kê (SQLite)
  interfaces.py            giao diện TTSEngine, AudioSink
  speaker.py               hàng đợi, luồng tổng hợp và luồng phát
  tts_engine.py            gọi Piper
  audio_out.py             phát ra thiết bị âm thanh
  hotkeys.py               phím tắt toàn cục
  text_utils.py            chuẩn hóa và chia câu
  pronounce.py             cách đọc từ tiếng Anh và từ điển
  spoken.py                đọc số, đơn vị, bỏ emoji
  loanwords_vi.txt         cách đọc có sẵn của từ tiếng Anh hay gặp
  config.py                đọc và ghi cấu hình
tests/                     kiểm thử tự động (pytest)
docs/ARCHITECTURE.md       kiến trúc, sơ đồ UML, quyết định thiết kế
web/
  control.html             trang điều khiển
  overlay.html             phụ đề cho OBS
tools/
  01_test_piper.py         đo tốc độ và nghe thử giọng
  make_script.py           tạo kịch bản đọc
  gen_zerotts.py           sinh âm thanh bằng ZeroTTS
  adjust_voice.py, adjust_voice_gui.py   chỉnh giọng hàng loạt
  pack_dataset.py          đóng gói dữ liệu
  asr_filter.py            lọc câu đọc sai bằng ASR
  setup_train_env.sh       cài môi trường huấn luyện
  train_local.py           huấn luyện và xuất ONNX
  run_all.sh               chạy tự động toàn bộ bước huấn luyện
  finetune_piper.ipynb     huấn luyện trên Colab
voices/                    file giọng (không đưa lên Git)
```

## Kiểm thử

Bộ test chạy ở chế độ không cần giọng hay loa, trên Windows lẫn Linux:

```powershell
pip install -r requirements-dev.txt
pytest
```

GitHub Actions chạy lại toàn bộ test mỗi lần push (`.github/workflows/ci.yml`).

## Sự cố thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| Không tìm thấy thiết bị phát | Chạy `python -m backend.audio_out` rồi sửa `output_device` |
| Không mở được thiết bị phát | Chọn số thứ tự của dòng MME, tắt "Allow applications to take exclusive control" trong Sound settings |
| "Không tìm thấy file giọng" | Kiểm tra `model_path` và file `.onnx.json` nằm cạnh file `.onnx` |
| "config.json không hợp lệ" khi khởi động | Sửa mục được nêu trong thông báo; xóa mục đó để dùng giá trị mặc định |
| "Nhập sai PIN quá nhiều lần" | Đợi 1 phút rồi nhập lại |
| Phụ đề hiện sớm hơn tiếng | Thêm `?delay=200` vào URL overlay |
| Hết bộ nhớ GPU khi huấn luyện | `train_local.py`: thêm `--batch-size 2` hoặc `--segment-size 4096` |
