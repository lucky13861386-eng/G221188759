"""程式自己合成的背景音樂：輕柔和弦＋分解和弦＋低音。

完全由這支程式即時產生，不用任何別人的錄音或曲子，所以沒有版權問題
（蝦皮要求音樂要有錄音＋詞曲授權；自己合成的就是自己的）。
每支影片用不同 seed，調性、速度、和弦進行會不同。
"""
from __future__ import annotations

import random

import numpy as np

SR = 44100

# 大調常用進行（級數，0=主音）
PROGRESSIONS = [
    [(0, 4, 7), (7, 11, 14), (9, 12, 16), (5, 9, 12)],   # I V vi IV
    [(0, 4, 7), (9, 12, 16), (5, 9, 12), (7, 11, 14)],   # I vi IV V
    [(5, 9, 12), (7, 11, 14), (0, 4, 7), (9, 12, 16)],   # IV V I vi
    [(0, 4, 7), (5, 9, 12), (9, 12, 16), (7, 11, 14)],   # I IV vi V
]
KEYS = [0, 2, 5, 7, -3, -5]  # 相對 C


def _freq(semi: float, octave: int) -> float:
    return 261.6256 * 2 ** (semi / 12 + (octave - 4))


def _env(n: int, attack: float, release: float) -> np.ndarray:
    a, r = max(1, int(attack * SR)), max(1, int(release * SR))
    e = np.ones(n, dtype=np.float32)
    e[:min(a, n)] = np.linspace(0, 1, min(a, n))
    if r < n:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def make_music(duration: float, seed: int = 0) -> np.ndarray:
    """回傳 44.1kHz float32 單聲道，峰值約 0.5。"""
    rng = random.Random(seed)
    key = rng.choice(KEYS)
    prog = rng.choice(PROGRESSIONS)
    bpm = rng.choice([88, 96, 104, 112])
    beat = 60 / bpm
    bar = beat * 4
    n = int(duration * SR)
    out = np.zeros(n + SR * 4, dtype=np.float32)
    t_bar = np.arange(int(bar * SR)) / SR

    bars = int(np.ceil(duration / bar))
    for b in range(bars):
        chord = prog[b % len(prog)]
        s = int(b * bar * SR)
        # 柔和鋪底（pad）
        pad = sum(np.sin(2 * np.pi * _freq(key + c, 4) * t_bar) * 0.10 +
                  np.sin(2 * np.pi * _freq(key + c, 4) * 2.003 * t_bar) * 0.02 for c in chord)
        out[s:s + len(t_bar)] += pad * _env(len(t_bar), 0.25, 0.35)
        # 低音：第 1、3 拍
        for k in (0, 2):
            bs = s + int(k * beat * SR)
            tb = np.arange(int(beat * 1.8 * SR)) / SR
            bass = np.sin(2 * np.pi * _freq(key + chord[0], 2) * tb) * 0.22 * np.exp(-tb * 2.2)
            out[bs:bs + len(tb)] += bass
        # 分解和弦（八分音符）
        pattern = [0, 1, 2, 1, 0, 2, 1, 2]
        for k, idx in enumerate(pattern):
            ps = s + int(k * beat / 2 * SR)
            tp = np.arange(int(beat * 1.2 * SR)) / SR
            f = _freq(key + chord[idx], 5)
            pl = (np.sin(2 * np.pi * f * tp) + 0.3 * np.sin(4 * np.pi * f * tp)) * 0.07 * np.exp(-tp * 5)
            out[ps:ps + len(tp)] += pl
    out = out[:n]
    # 簡單低通，讓聲音更柔
    k = np.ones(6, dtype=np.float32) / 6
    out = np.convolve(out, k, mode="same")
    out *= _env(n, 0.6, 1.2)
    peak = float(np.max(np.abs(out))) or 1.0
    return (out / peak * 0.5).astype(np.float32)
