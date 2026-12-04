"""免費離線 AI 配音：Kokoro v1.1 中文模型（Apache-2.0，開源，在自己電腦跑，不用 API 金鑰）。

模型檔約 380MB，第一次用 setup_maker.sh 下載到 tools/shopee-video-maker/models/。
限制：口音偏中國大陸普通話；英文字母會被略過（下面會先把常見英文換成中文）。
"""
from __future__ import annotations

import os
import re
import warnings
from pathlib import Path

import numpy as np

from . import TOOL_DIR

MODEL_DIR = Path(os.environ.get("MAKER_MODEL_DIR", TOOL_DIR / "models"))
MODEL = MODEL_DIR / "kokoro-v1.1-zh.onnx"
VOICES = MODEL_DIR / "voices-v1.1-zh.bin"
SR = 24000

# 帳號 1、2… 預設用不同聲音，避免兩個帳號聽起來一樣
DEFAULT_VOICES = ["zf_001", "zf_002", "zf_003", "zf_004"]

_REPLACE = [
    (r"CP值", "性價比"), (r"(?i)\bDIY\b", "自己動手做"), (r"(?i)\bUSB\b", "充電"),
    (r"(?i)\bLED\b", "燈"), (r"(?i)\bS\s*[-~～到]\s*XL\b", "多種尺寸"),
    (r"(\d+(?:\.\d+)?)\s*(?:ml|mL|ML)\b", r"\1毫升"), (r"(\d+(?:\.\d+)?)\s*[Ll]\b", r"\1公升"),
    (r"(\d+(?:\.\d+)?)\s*(?:kg|KG|Kg)\b", r"\1公斤"), (r"(\d+(?:\.\d+)?)\s*(?:g|G)\b", r"\1克"),
    (r"(\d+(?:\.\d+)?)\s*(?:cm|CM)\b", r"\1公分"), (r"(\d+)\s*%", r"百分之\1"),
    (r"(\d+)\s*入", r"\1入"),
]
_EMOJI = re.compile("[☀-➿️‍\U0001F000-\U0001FFFF]")


def normalize(text: str) -> str:
    t = _EMOJI.sub("", text)
    for a, b in _REPLACE:
        t = re.sub(a, b, t)
    t = re.sub(r"[【】\[\]［］()（）「」『』]", " ", t)
    t = re.sub(r"[~～]", "，", t)
    return re.sub(r"\s+", " ", t).strip()


def has_latin(text: str) -> bool:
    return bool(re.search(r"[A-Za-z]{2,}", normalize(text)))


def available() -> bool:
    try:
        import kokoro_onnx  # noqa: F401
        from misaki import zh  # noqa: F401
    except Exception:
        return False
    return MODEL.exists() and VOICES.exists()


class Voice:
    def __init__(self, voice: str = "zf_001", speed: float = 1.1):
        warnings.filterwarnings("ignore")
        import logging
        logging.getLogger("jieba").setLevel(logging.ERROR)
        from kokoro_onnx import Kokoro
        from misaki import zh
        self._g2p = zh.ZHG2P(version="1.1")
        self._k = Kokoro(str(MODEL), str(VOICES))
        if voice not in self._k.get_voices():
            raise ValueError(f"沒有這個聲音：{voice}（可用：{', '.join(sorted(self._k.get_voices()))}）")
        self.voice, self.speed = voice, speed

    def say(self, text: str) -> np.ndarray:
        """回傳 24kHz float32 單聲道。"""
        t = normalize(text)
        if not t:
            return np.zeros(int(SR * 0.3), dtype=np.float32)
        ph, _ = self._g2p(t)
        samples, sr = self._k.create(ph, voice=self.voice, speed=self.speed, is_phonemes=True)
        assert sr == SR
        return np.asarray(samples, dtype=np.float32)


_cache: dict[tuple[str, float], Voice] = {}


def get_voice(voice: str, speed: float = 1.1) -> Voice:
    key = (voice, speed)
    if key not in _cache:
        _cache[key] = Voice(voice, speed)
    return _cache[key]
