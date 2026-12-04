"""合規檢查：素材圖片（QR Code、網址、他平台浮水印、療效字）＋成品影片（規格、滿版、QR Code）。

用到的辨識都是離線開源套件（OpenCV、RapidOCR），沒有裝就略過並在報告提醒。
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

from . import TOOL_DIR  # noqa: F401
import video_script as vs

# 圖片上的字：網址、QR 提示、他平台名稱／浮水印、帳號 @
IMG_TEXT_BLOCK = re.compile(
    r"https?|www\.?|\.com|\.tw\b|\.cn\b|\.net|QR|掃碼|掃描|加賴|LINE\s*ID|@[A-Za-z0-9_.]{3,}|"
    r"抖音|douyin|tiktok|小紅書|xiaohongshu|淘寶|taobao|天貓|tmall|1688|拼多多|pinduoduo|"
    r"露天|momo|pchome|蝦皮|shopee|instagram|facebook|youtube|快手|微信|wechat|微博|weibo",
    re.IGNORECASE)


@dataclass
class ImageCheck:
    path: Path
    usable: bool = True
    reasons: list[str] = field(default_factory=list)   # 不能用的原因
    notes: list[str] = field(default_factory=list)     # 提醒


_qr = None
_ocr = None
_ocr_failed = False


def _qr_detector():
    global _qr
    if _qr is None:
        try:
            import cv2
            _qr = cv2.QRCodeDetector()
        except Exception:
            _qr = False
    return _qr


def _ocr_engine():
    global _ocr, _ocr_failed
    if _ocr is None and not _ocr_failed:
        try:
            import logging
            from rapidocr_onnxruntime import RapidOCR
            logging.getLogger("RapidOCR").setLevel(logging.ERROR)
            _ocr = RapidOCR()
        except Exception:
            _ocr_failed = True
    return _ocr


def find_qr(img: Image.Image) -> bool:
    det = _qr_detector()
    if not det:
        return False
    arr = np.array(img.convert("RGB"))[:, :, ::-1]
    try:
        ok, pts = det.detect(arr)
        if ok and pts is not None:
            return True
        ok, _, pts, _ = det.detectAndDecodeMulti(arr)
        return bool(ok)
    except Exception:
        return False


def ocr_text(img: Image.Image) -> tuple[list[str], float]:
    """回傳 (辨識到的文字, 文字框面積比例)。沒裝 OCR 回傳 ([], 0)。"""
    eng = _ocr_engine()
    if not eng:
        return [], 0.0
    im = img.convert("RGB")
    im.thumbnail((1280, 1280))
    res, _ = eng(np.array(im))
    if not res:
        return [], 0.0
    area = 0.0
    texts = []
    for box, text, score in res:
        if float(score) < 0.6:
            continue
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        area += (max(xs) - min(xs)) * (max(ys) - min(ys))
        texts.append(text)
    return texts, area / (im.width * im.height)


def check_image(path: Path) -> ImageCheck:
    ck = ImageCheck(path)
    try:
        img = Image.open(path)
        img.load()
    except Exception as e:  # noqa: BLE001
        ck.usable = False
        ck.reasons.append(f"打不開圖片：{e}")
        return ck
    if min(img.size) < 500:  # 蝦皮嚴抓模糊的 AI 影片：太小的照片直接不用
        ck.usable = False
        ck.reasons.append(f"解析度太低（{img.width}×{img.height}），做出來會糊，容易被蝦皮判違規")
    elif min(img.size) < 800:
        ck.notes.append(f"解析度偏低（{img.width}×{img.height}），建議換 800px 以上的清楚實拍照")
    if find_qr(img):
        ck.usable = False
        ck.reasons.append("圖片裡有 QR Code")
    texts, ratio = ocr_text(img)
    joined = " ".join(texts)
    m = IMG_TEXT_BLOCK.search(joined)
    if m:
        ck.usable = False
        ck.reasons.append(f"圖片上有網址／平台名稱／浮水印字樣（「{m.group(0)}」）")
    for w in vs.check_banned(joined, "圖片文字"):
        if w.category in ("療效", "外部導流"):
            ck.usable = False
            ck.reasons.append(f"圖片上有「{w.word}」（{w.category}）")
    if ratio > 0.18:
        ck.notes.append("圖片上文字很多，畫面會太花俏，建議換乾淨的實拍照")
    if _ocr_failed:
        ck.notes.append("沒裝文字辨識（rapidocr），無法自動檢查浮水印／網址，請自己看")
    return ck


# ---------------------------------------------------------------------------
# 成品檢查
# ---------------------------------------------------------------------------
def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def frame_at(path: Path, t: float) -> Image.Image:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                          "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, check=True).stdout
    from io import BytesIO
    return Image.open(BytesIO(raw)).convert("RGB")


def check_output(path: Path, on_screen_text: list[str], w: int = 1080, h: int = 1920) -> list[str]:
    """回傳問題列表（空的＝通過）。"""
    problems = []
    info = probe(path)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    dur = float(info["format"]["duration"])
    if not v or (int(v["width"]), int(v["height"])) != (w, h):
        problems.append(f"解析度不是 {w}×{h}（直式 9:16）")
    if not a:
        problems.append("沒有聲音")
    if not 8 <= dur <= 60:
        problems.append(f"長度 {dur:.1f} 秒，建議 15～30 秒")
    for t in (0.8, dur / 2, max(0.5, dur - 1.0)):
        fr = frame_at(path, t)
        arr = np.asarray(fr).astype(np.float32)
        for name, strip in (("上", arr[:12]), ("下", arr[-12:]), ("左", arr[:, :12]), ("右", arr[:, -12:])):
            if strip.mean() < 6 and strip.std() < 3:
                problems.append(f"第 {t:.1f} 秒畫面{name}緣是黑邊，不是滿版")
        if find_qr(fr):
            problems.append(f"第 {t:.1f} 秒畫面偵測到 QR Code")
    for text in on_screen_text:
        for wn in vs.check_banned(text, "畫面文字"):
            if wn.category in ("外部導流", "療效"):
                problems.append(f"畫面文字有「{wn.word}」（{wn.category}）")
    return sorted(set(problems), key=problems.index)
