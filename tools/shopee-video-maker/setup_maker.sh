#!/usr/bin/env bash
# 蝦爆 APP（影片產生）安裝：只要跑一次，重跑沒關係。
#   bash tools/shopee-video-maker/setup_maker.sh
# 需要：Python 3.10 以上、ffmpeg。全部是免費開源套件，不用任何 API 金鑰。
set -u
cd "$(dirname "$0")"
PIP="python3 -m pip install --quiet"
pipi() { $PIP "$@" 2>/dev/null || $PIP --break-system-packages "$@"; }

echo "== 1/4 基本套件（讀 Excel、畫面、檢查 QR Code／文字辨識）"
pipi openpyxl pillow numpy "opencv-python-headless<5" rapidocr-onnxruntime || echo "!! 基本套件安裝失敗"

echo "== 2/4 AI 配音套件（Kokoro 開源中文語音）"
pipi jieba 2>/dev/null || {
  # 有些環境 jieba 編不起來；它是純 Python，直接放進 site-packages
  tmp=$(mktemp -d); python3 -m pip download --quiet --no-deps jieba -d "$tmp" && tar xzf "$tmp"/jieba-*.tar.gz -C "$tmp" \
    && cp -r "$tmp"/jieba-*/jieba "$(python3 -c 'import site;print(site.getsitepackages()[0])')"/ ; }
pipi --no-deps kokoro-onnx
pipi --no-deps --ignore-requires-python "misaki==0.9.4"
pipi onnxruntime soundfile pypinyin pypinyin-dict cn2an addict regex espeakng-loader phonemizer-fork ordered-set || echo "!! 配音套件安裝失敗"

echo "== 3/4 下載 AI 配音模型（約 380MB，只有第一次）"
mkdir -p models
base=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1
for f in kokoro-v1.1-zh.onnx voices-v1.1-zh.bin; do
  [ -s "models/$f" ] || curl -fL --retry 3 -o "models/$f" "$base/$f" || echo "!! 下載 $f 失敗"
done

echo "== 4/4 檢查"
command -v ffmpeg >/dev/null || echo "!! 找不到 ffmpeg：Mac 用 brew install ffmpeg；Windows 到 https://www.gyan.dev/ffmpeg/builds/ 下載"
python3 -W ignore - <<'PY'
import sys; sys.path.insert(0, ".")
from maker import tts, checks
print("AI 配音：", "OK" if tts.available() else "沒裝好（影片會只有字幕＋音樂）")
print("QR Code 檢查：", "OK" if checks._qr_detector() else "沒裝好")
print("文字辨識（浮水印／網址）：", "OK" if checks._ocr_engine() else "沒裝好")
PY
