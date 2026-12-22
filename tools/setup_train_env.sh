#!/usr/bin/env bash
# Cài môi trường huấn luyện Piper một lần (Ubuntu trên WSL2, hoặc Linux có GPU NVIDIA).
#
#   bash tools/setup_train_env.sh
#
# Tạo ~/piper1-gpl (mã nguồn Piper đã ghim phiên bản) với môi trường ảo .venv bên trong.
# Sau đó mỗi lần dùng:  source ~/piper1-gpl/.venv/bin/activate
set -euo pipefail

PIPER_DIR="${PIPER_DIR:-$HOME/piper1-gpl}"
# Phiên bản Piper đã chạy thử thành công (18/12/2026). Đổi nếu muốn bản mới hơn.
PIPER_REF="${PIPER_REF:-cb32f9bd2cbb308aa01bb2c5503190654d22641d}"

echo "== 1/5 Gói hệ thống (cần mật khẩu sudo)"
if [ "${SKIP_APT:-0}" != "1" ]; then
    sudo apt-get update -qq
    sudo apt-get install -y -qq build-essential cmake ninja-build git python3-venv python3-dev
fi

echo "== 2/5 Mã nguồn Piper ($PIPER_REF)"
if [ ! -d "$PIPER_DIR/.git" ]; then
    mkdir -p "$PIPER_DIR"
    git -C "$PIPER_DIR" init -q
    git -C "$PIPER_DIR" remote add origin https://github.com/OHF-Voice/piper1-gpl.git
fi
git -C "$PIPER_DIR" fetch -q --depth 1 origin "$PIPER_REF"
git -C "$PIPER_DIR" checkout -q FETCH_HEAD
cd "$PIPER_DIR"

echo "== 3/5 Môi trường Python"
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
python -m pip install -q --upgrade pip
# PyTorch 2.16 đã bỏ torch.jit.script mà mã huấn luyện Piper còn dùng, nên ghim dưới 2.16.
python -m pip install -q "torch>=2.5,<2.16"
python -m pip install -q -e '.[train]'
python -m pip install -q "transformers>=4.56" jiwer huggingface_hub soundfile

echo "== 4/5 Biên dịch phần mở rộng (monotonic_align, espeakbridge)"
./build_monotonic_align.sh > /dev/null 2>&1
python setup.py build_ext --inplace > /dev/null 2>&1

echo "== 5/5 Kiểm tra"
python - <<'EOF'
import torch
from piper_tts import espeakbridge  # noqa: F401
from piper_tts.train.vits.monotonic_align import maximum_path  # noqa: F401
print("torch", torch.__version__, "| espeakbridge OK | monotonic_align OK")
if torch.cuda.is_available():
    p = torch.cuda.get_device_properties(0)
    print(f"GPU: {p.name}, {p.total_memory / 2**30:.1f} GB VRAM")
else:
    print("CẢNH BÁO: PyTorch không thấy GPU. Cập nhật driver NVIDIA trên Windows rồi chạy `nvidia-smi` trong Ubuntu.")
EOF
echo
echo "Xong. Mỗi lần mở Ubuntu để huấn luyện:  source $PIPER_DIR/.venv/bin/activate"
