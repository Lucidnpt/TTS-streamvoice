#!/usr/bin/env bash
# Chạy tự động toàn bộ: cài môi trường -> giải nén dữ liệu -> lọc ASR -> huấn luyện -> xuất mô hình.
# Chạy được khi bạn để máy đó; bị ngắt thì chạy lại đúng lệnh, các bước đã xong sẽ được bỏ qua.
#
#   bash /mnt/d/DATN/streamvoice/tools/run_all.sh
#
# Lần đầu script hỏi mật khẩu Ubuntu (để cài gói) và token Hugging Face (có thể bỏ trống),
# rồi chạy tiếp trong phiên tmux tên "streamvoice":
#   - Xem lại tiến độ sau khi mở Ubuntu:   tmux attach -t streamvoice
#   - Rời phiên mà không dừng:             bấm Ctrl+B, thả ra, bấm D
#   - Xem nhật ký:                         tail -f ~/sv/run_all.log
#   - Tạm dừng huấn luyện:                 vào phiên tmux, bấm Ctrl+C một lần
#     (giữ checkpoint ở cuối epoch gần nhất; chạy lại lệnh trên để tiếp tục)
set -uo pipefail

# ======================= CẤU HÌNH (sửa cho đúng máy bạn) =======================
TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"     # thư mục chứa script này
PROJECT="${PROJECT:-$(dirname "$TOOLS")}"                   # thư mục dự án streamvoice
DATASET_ZIP="${DATASET_ZIP:-$PROJECT/dataset.zip}"          # file tạo bởi pack_dataset.py
WORK="${WORK:-$HOME/sv}"                                    # nơi để dữ liệu và checkpoint (trong Ubuntu)
PIPER_DIR="${PIPER_DIR:-$HOME/piper1-gpl}"
MAX_EPOCHS="${MAX_EPOCHS:-2000}"
ASR_MAX_SEC="${ASR_MAX_SEC:-10}"                            # bỏ câu dài hơn (giây), đỡ tốn bộ nhớ GPU
EXTRA_TRAIN_ARGS="${EXTRA_TRAIN_ARGS:-}"                    # thêm tham số cho train_local.py nếu cần
# Thứ tự thử khi hết bộ nhớ GPU: "batch" hoặc "batch:segment_size"
OOM_LADDER="${OOM_LADDER:-8 4 2 2:4096}"
# ================================================================================

LOG="$WORK/run_all.log"
TRAIN_PY="${TRAIN_PY:-$TOOLS/train_local.py}"
SESSION=streamvoice

# tee bỏ qua Ctrl+C, để chương trình huấn luyện vẫn in được thông báo khi dừng
safe_tee() { ( trap '' INT; exec tee "$@" ); }
PAUSED=0

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }

worker() {
    mkdir -p "$WORK"
    log "===== BẮT ĐẦU (dự án: $PROJECT) ====="

    # 1. Môi trường huấn luyện
    if [ -x "$PIPER_DIR/.venv/bin/python" ] && "$PIPER_DIR/.venv/bin/python" -c \
        "from piper_tts import espeakbridge; from piper_tts.train.vits.monotonic_align import maximum_path" 2>/dev/null; then
        log "1/5 Môi trường đã có, bỏ qua."
    else
        log "1/5 Cài môi trường huấn luyện..."
        # gói hệ thống đã cài ở phần chạy trước (cần mật khẩu), nên ở đây bỏ qua apt
        SKIP_APT=1 PIPER_DIR="$PIPER_DIR" bash "$TOOLS/setup_train_env.sh" 2>&1 | tee -a "$LOG"
        [ "${PIPESTATUS[0]}" -eq 0 ] || { log "LỖI khi cài môi trường. Xem $LOG"; return 1; }
    fi
    # shellcheck disable=SC1091
    source "$PIPER_DIR/.venv/bin/activate"

    # 2. Dữ liệu
    if [ -f "$WORK/dataset/metadata.csv" ]; then
        log "2/5 Dữ liệu đã giải nén, bỏ qua."
    else
        [ -f "$DATASET_ZIP" ] || { log "LỖI: không thấy $DATASET_ZIP"; return 1; }
        log "2/5 Giải nén $DATASET_ZIP -> $WORK"
        python -m zipfile -e "$DATASET_ZIP" "$WORK/" || { log "LỖI giải nén"; return 1; }
    fi
    DS="$WORK/dataset"

    # 3. Lọc bằng ASR
    if [ -f "$DS/metadata_filtered.csv" ]; then
        log "3/5 Đã lọc ASR trước đó, bỏ qua (xóa $DS/metadata_filtered.csv để lọc lại)."
    else
        log "3/5 Lọc dữ liệu bằng ASR..."
        python "$TOOLS/asr_filter.py" --dataset "$DS" --max-sec "$ASR_MAX_SEC" 2>&1 | tee -a "$LOG"
        [ "${PIPESTATUS[0]}" -eq 0 ] || { log "LỖI khi lọc ASR."; return 1; }
        cp "$DS/asr_filter_report.csv" "$PROJECT/" 2>/dev/null || true
    fi

    # 4. Huấn luyện, tự hạ batch khi hết bộ nhớ GPU, tự thử lại khi lỗi khác
    log "4/5 Huấn luyện tối đa $MAX_EPOCHS epoch... (Ctrl+C một lần để tạm dừng)"
    trap 'PAUSED=1' INT
    local step crashes=0 trainlog="$WORK/train_last.log"
    local -a ladder
    read -r -a ladder <<< "$OOM_LADDER"
    local i=0
    [ -f "$WORK/.oom_level" ] && i=$(cat "$WORK/.oom_level")
    while :; do
        step="${ladder[$i]}"
        local bs="${step%%:*}" seg=""
        [[ "$step" == *:* ]] && seg="--segment-size ${step##*:}"
        log "   batch $bs ${seg:+, $seg}"
        # shellcheck disable=SC2086
        python "$TRAIN_PY" train --dataset "$DS" --run-dir "$WORK/run" --max-epochs "$MAX_EPOCHS" \
            --batch-size "$bs" $seg $EXTRA_TRAIN_ARGS 2>&1 | safe_tee "$trainlog"
        local code="${PIPESTATUS[0]}"
        if [ "$PAUSED" -eq 1 ] || [ "$code" -eq 130 ]; then
            PAUSED=1
            log "   ĐÃ TẠM DỪNG. Chạy lại run_all.sh để tiếp tục từ checkpoint cuối."
            return 0
        elif [ "$code" -eq 0 ]; then
            log "   Huấn luyện xong."
            break
        elif grep -qi "out of memory" "$trainlog"; then
            i=$((i + 1))
            if [ "$i" -ge "${#ladder[@]}" ]; then
                log "LỖI: vẫn hết bộ nhớ GPU ở mức thấp nhất. Cần huấn luyện trên Colab."
                return 1
            fi
            echo "$i" > "$WORK/.oom_level"
            log "   Hết bộ nhớ GPU, thử lại với ${ladder[$i]}."
        else
            crashes=$((crashes + 1))
            if [ "$crashes" -ge 3 ]; then
                log "LỖI: huấn luyện dừng 3 lần liên tiếp (mã $code). Xem $trainlog"
                return 1
            fi
            log "   Huấn luyện dừng (mã $code), thử lại sau 60 giây ($crashes/3)."
            sleep 60
            [ "$PAUSED" -eq 1 ] && { log "   ĐÃ TẠM DỪNG."; return 0; }
        fi
    done
    trap - INT

    # 5. Xuất mô hình vào dự án
    log "5/5 Xuất mô hình vào $PROJECT/voices"
    python "$TRAIN_PY" export --run-dir "$WORK/run" --out "$PROJECT/voices" 2>&1 | tee -a "$LOG"
    [ "${PIPESTATUS[0]}" -eq 0 ] || { log "LỖI khi xuất mô hình."; return 1; }
    log "===== HOÀN TẤT: $PROJECT/voices/streamvoice.onnx ====="
}

if [ "${1:-}" = "--worker" ]; then
    worker
    status=$?
    [ "$PAUSED" -eq 1 ] && exit 0      # tạm dừng: đóng phiên luôn, để chạy lại được ngay
    echo; echo "Kết thúc (mã $status). Nhấn Enter để đóng phiên tmux."; read -r _
    exit $status
fi

# ---------------- Phần chạy trước, cần bạn ở máy ----------------
mkdir -p "$WORK"
[ -f "$DATASET_ZIP" ] || [ -f "$WORK/dataset/metadata.csv" ] || { echo "Không thấy $DATASET_ZIP. Sửa DATASET_ZIP ở đầu script."; exit 1; }

if [ "${SKIP_APT:-0}" != "1" ]; then
    echo "Nhập mật khẩu Ubuntu để cài gói hệ thống (chỉ cần lần này):"
    sudo apt-get update -qq && sudo apt-get install -y -qq \
        build-essential cmake ninja-build git python3-venv python3-dev tmux || exit 1
fi

TOKEN_FILE="${HF_HOME:-$HOME/.cache/huggingface}/token"
if [ -z "${HF_TOKEN:-}" ] && [ ! -s "$TOKEN_FILE" ]; then
    echo "Dán token Hugging Face (để dùng PhoWhisper), hoặc bấm Enter để bỏ qua:"
    read -r -s token; echo
    if [ -n "$token" ]; then
        mkdir -p "$(dirname "$TOKEN_FILE")" && printf '%s' "$token" > "$TOKEN_FILE" && chmod 600 "$TOKEN_FILE"
        echo "Đã lưu token vào $TOKEN_FILE"
    fi
fi

if tmux has-session -t "$SESSION" 2>/dev/null; then
    echo "Phiên '$SESSION' đang chạy. Mở lại bằng: tmux attach -t $SESSION"
    exit 0
fi
tmux new-session -d -s "$SESSION" \
    "PROJECT='$PROJECT' DATASET_ZIP='$DATASET_ZIP' WORK='$WORK' PIPER_DIR='$PIPER_DIR' MAX_EPOCHS='$MAX_EPOCHS' \
     ASR_MAX_SEC='$ASR_MAX_SEC' EXTRA_TRAIN_ARGS='$EXTRA_TRAIN_ARGS' OOM_LADDER='$OOM_LADDER' \
     bash '$TOOLS/run_all.sh' --worker"
echo "Đã chạy nền trong tmux. Đang mở phiên; rời phiên mà không dừng: Ctrl+B rồi D."
sleep 1
tmux attach -t "$SESSION"
echo; echo "--- Nhật ký gần nhất ($LOG) ---"; tail -n 3 "$LOG"
