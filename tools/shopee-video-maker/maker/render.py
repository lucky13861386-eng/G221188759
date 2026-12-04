"""把圖片＋字幕＋聲音合成直式 1080×1920 mp4。

版面（由上到下，彼此不重疊，所以品名和字幕永遠不會擋到商品）：
  0–110      留白（蝦皮上方狀態列）
  110–350    品名（最多 2 行）
  360–1340   商品區：商品照完整放進來，不裁切主體，只有很輕微的放大
  1360–1560  字幕（最多 2 行，半透明底）
  1560–1920  留給蝦皮 App 的說明文字、小橘袋按鈕
背景＝同一張商品照放大模糊，整個畫面填滿（滿版、沒有黑邊）。
不加浮水印、QR Code、網址、貼圖特效。
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import TOOL_DIR

W, H, FPS = 1080, 1920, 30
TITLE_BOX = (60, 110, 1020, 350)
PRODUCT_BOX = (44, 372, 1036, 1332)
CARD_RADIUS = 36
SUB_BOX = (50, 1360, 1030, 1560)
FADE_FRAMES = 4
ZOOM = 0.035
MAX_UPSCALE = 1.25  # 商品照最多放大 1.25 倍，避免畫面模糊被判 AI 低品質

FONT_DIR = TOOL_DIR.parent.parent / "fonts"
FONT_BOLD = FONT_DIR / "NotoSansTC-Bold.otf"
FONT_BLACK = FONT_DIR / "NotoSansTC-Black.otf"

_EMOJI = re.compile("[☀-➿️‍\U0001F000-\U0001FFFF]")
_NO_LINE_START = set("，。、！？；：）」』】,.!?;:)%～…")


@dataclass
class ShotSpec:
    image: Path
    duration: float
    subs: list[tuple[float, float, str]] = field(default_factory=list)  # (開始, 結束, 字)


def clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", _EMOJI.sub("", s)).strip()


def font(size: int, black: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_BLACK if black else FONT_BOLD), size)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9$.,%+\-]+|\s|.", text)


def wrap(text: str, fnt: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines, cur = [], ""
    for tok in _tokens(text):
        if not cur and tok == " ":
            continue
        if fnt.getlength(cur + tok) <= width or not cur:
            cur += tok
        elif tok[0] in _NO_LINE_START:
            cur += tok  # 標點不放行首
        else:
            lines.append(cur.rstrip())
            cur = tok.lstrip()
    if cur.strip():
        lines.append(cur.rstrip())
    return lines


def wrap2(text: str, fnt: ImageFont.FreeTypeFont, width: int, nice_only: bool = False) -> list[str] | None:
    """分成最多 2 行，兩行盡量一樣長，優先在空白或逗號斷行（不會把一個字孤單丟到第二行）。"""
    text = text.strip()
    if fnt.getlength(text) <= width:
        return [text]
    toks = _tokens(text)
    best, best_cost = None, None
    for i in range(1, len(toks)):
        a, b = "".join(toks[:i]).rstrip(), "".join(toks[i:]).strip()
        if not a or not b or b[0] in _NO_LINE_START:
            continue
        wa, wb = fnt.getlength(a), fnt.getlength(b)
        if max(wa, wb) > width:
            continue
        nice = toks[i - 1] == " " or toks[i] == " " or toks[i - 1] in "，,、；"
        if nice_only and not nice:
            continue
        cost = max(wa, wb) + (0 if nice else width * 0.4)
        if best_cost is None or cost < best_cost:
            best, best_cost = [a, b], cost
    return best


def fit_text(text: str, box_w: int, max_lines: int, sizes: range, black=False):
    """找出放得下的最大字級。回傳 (字型, 行)。"""
    passes = (True, False) if max_lines == 2 else (False,)
    for nice_only in passes:  # 先找能在空白／逗號斷行的字級，找不到才允許任意斷
        for s in sizes:
            f = font(s, black)
            lines = wrap2(text, f, box_w, nice_only) if max_lines == 2 else wrap(text, f, box_w)
            if lines and len(lines) <= max_lines:
                return f, lines
    f = font(sizes[-1], black)
    lines = wrap(text, f, box_w)[:max_lines]
    lines[-1] = lines[-1][:-1] + "…"
    return f, lines


def _soft_shadow(layer: Image.Image, radius: int = 10, alpha: int = 150) -> Image.Image:
    a = layer.getchannel("A").filter(ImageFilter.GaussianBlur(radius))
    a = a.point(lambda v: min(255, int(v * alpha / 255 * 1.6)))
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sh.putalpha(a)
    return sh


def title_layer(text: str) -> Image.Image:
    """品名：粗黑體白字＋柔和陰影（不用粗描邊，看起來比較乾淨），下面一條細短線。"""
    x0, y0, x1, y1 = TITLE_BOX
    layer = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    text = clean_text(text)
    if not text:
        return layer
    f, lines = fit_text(text, x1 - x0, 2, range(74, 47, -4), black=True)
    d = ImageDraw.Draw(layer)
    lh = int(f.size * 1.3)
    total = lh * len(lines) + 26
    y = (layer.height - total) // 2
    for ln in lines:
        d.text((layer.width // 2, y + lh // 2), ln, font=f, fill=(255, 255, 255, 255), anchor="mm")
        y += lh
    d.rounded_rectangle((layer.width // 2 - 36, y + 14, layer.width // 2 + 36, y + 20), radius=3,
                        fill=(255, 255, 255, 200))
    out = _soft_shadow(layer, 8, 170)
    out.alpha_composite(layer)
    return out


def sub_layer(text: str) -> Image.Image | None:
    """字幕：白字在半透明深色圓角底上，置中。"""
    text = clean_text(text)
    if not text:
        return None
    x0, y0, x1, y1 = SUB_BOX
    f, lines = fit_text(text, x1 - x0 - 72, 2, range(56, 39, -2))
    lh = int(f.size * 1.34)
    bw = int(max(f.getlength(ln) for ln in lines)) + 72
    bh = lh * len(lines) + 36
    layer = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    bx = (layer.width - bw) // 2
    by = (layer.height - bh) // 2
    d.rounded_rectangle((bx, by, bx + bw, by + bh), radius=28, fill=(12, 12, 14, 168))
    y = by + 18
    for ln in lines:
        d.text((layer.width // 2, y + lh // 2), ln, font=f, fill=(255, 255, 255, 255), anchor="mm")
        y += lh
    return layer


def split_subtitles(text: str, start: float, end: float) -> list[tuple[float, float, str]]:
    """口白太長就切成幾段字幕（每段最多 2 行），時間照字數分配。"""
    text = clean_text(text)
    if not text:
        return []
    f = font(50)
    box_w = SUB_BOX[2] - SUB_BOX[0] - 60
    clauses = [c for c in re.split(r"(?<=[，。！？!?；,])", text) if c.strip()]
    chunks, cur = [], ""
    for c in clauses:
        if cur and len(wrap(cur + c, f, box_w)) > 2:
            chunks.append(cur)
            cur = c
        else:
            cur += c
    if cur:
        chunks.append(cur)
    total = sum(len(c) for c in chunks) or 1
    out, t = [], start
    for c in chunks:
        d = (end - start) * len(c) / total
        shown = c.strip().rstrip("，,。、；;")
        out.append((t, t + d, shown))
        t += d
    return out


def load_image(path: Path) -> Image.Image:
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    return img


_VIGNETTE: Image.Image | None = None


def _vignette() -> Image.Image:
    """上下各一段漸層變暗，讓品名和字幕在任何照片上都清楚。"""
    global _VIGNETTE
    if _VIGNETTE is None:
        import numpy as _np
        y = _np.linspace(0, 1, H, dtype=_np.float32)
        top = _np.clip((0.30 - y) / 0.30, 0, 1) ** 1.5 * 0.55
        bot = _np.clip((y - 0.66) / 0.34, 0, 1) ** 1.5 * 0.60
        a = ((top + bot) * 255).astype(_np.uint8)
        alpha = Image.fromarray(_np.repeat(a[:, None], W, axis=1), "L")
        v = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        v.putalpha(alpha)
        _VIGNETTE = v
    return _VIGNETTE


def background(img: Image.Image) -> Image.Image:
    """乾淨的漸層底色（取商品照的主色調）。

    不再用「照片放大＋模糊」當背景：2025 年起蝦皮嚴抓 AI 影片，畫面有模糊、變形容易被判違規扣分
    （見 docs/影片重點_站內短影音.md）。漸層底色清楚、不糊、也不會變形。
    """
    small = img.convert("RGB").resize((24, 24), Image.BILINEAR)
    px = sorted(small.getdata(), key=lambda c: sum(c))
    mid = px[len(px) // 4: len(px) * 3 // 4] or px
    r, g, b = (sum(c[i] for c in mid) // len(mid) for i in range(3))
    top = tuple(int(v * 0.42 + 18 * 0.58) for v in (r, g, b))
    bot = tuple(int(v * 0.12 + 14 * 0.88) for v in (r, g, b))
    import numpy as _np
    y = _np.linspace(0, 1, H, dtype=_np.float32)[:, None, None]
    grad = (_np.array(top, _np.float32) * (1 - y) + _np.array(bot, _np.float32) * y)
    bg = Image.fromarray(_np.repeat(grad, W, axis=1).astype(_np.uint8), "RGB").convert("RGBA")
    bg.alpha_composite(_vignette())
    return bg.convert("RGB")


def card_shadow(img: Image.Image) -> tuple[Image.Image, tuple[int, int]]:
    """商品卡片下方的柔和陰影（一個分鏡算一次）。"""
    fg, (x, y) = product_frame(img, 1 + ZOOM / 2)
    pad = 60
    m = Image.new("L", (fg.width + pad * 2, fg.height + pad * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle((pad, pad + 18, pad + fg.width, pad + fg.height + 18),
                                        radius=CARD_RADIUS, fill=120)
    m = m.filter(ImageFilter.GaussianBlur(26))
    sh = Image.new("RGBA", m.size, (0, 0, 0, 0))
    sh.putalpha(m)
    return sh, (x - pad, y - pad)


_MASKS: dict[tuple[int, int], Image.Image] = {}


def card_mask(size: tuple[int, int]) -> Image.Image:
    if size not in _MASKS:
        if len(_MASKS) > 64:
            _MASKS.clear()
        m = Image.new("L", size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=CARD_RADIUS, fill=255)
        _MASKS[size] = m
    return _MASKS[size]


def product_frame(img: Image.Image, scale: float) -> tuple[Image.Image, tuple[int, int]]:
    """商品照完整放進商品區（contain），再乘 scale；超出商品區的部分裁掉，不會壓到字。"""
    x0, y0, x1, y1 = PRODUCT_BOX
    bw, bh = x1 - x0, y1 - y0
    s = min(bw / img.width, bh / img.height, MAX_UPSCALE) * scale  # 小照片不硬放大（放大會糊）
    w, h = max(1, int(img.width * s)), max(1, int(img.height * s))
    im = img.resize((w, h), Image.BILINEAR)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    left, top = cx - w // 2, cy - h // 2
    cl, ct = max(0, x0 - left), max(0, y0 - top)
    cr, cb = w - max(0, left + w - x1), h - max(0, top + h - y1)
    return im.crop((cl, ct, cr, cb)), (left + cl, top + ct)


def render_video(shots: list[ShotSpec], title: str, audio_wav: Path | None, out: Path,
                 cover_out: Path | None = None) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-"]
    if audio_wav:
        cmd += ["-i", str(audio_wav)]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-movflags", "+faststart"]
    if audio_wav:
        cmd += ["-c:a", "aac", "-b:a", "160k", "-shortest"]
    cmd.append(str(out))
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    tl = title_layer(title)
    sub_cache: dict[str, Image.Image | None] = {}
    prev_last: Image.Image | None = None
    t_global = 0.0
    cover_done = False
    try:
        for i, sh in enumerate(shots):
            img = load_image(sh.image)
            bg = background(img)
            shadow, sh_pos = card_shadow(img)
            bg.paste(shadow, sh_pos, shadow)
            n = max(1, round(sh.duration * FPS))
            for k in range(n):
                p = k / max(1, n - 1)
                scale = 1 + ZOOM * (p if i % 2 == 0 else 1 - p)
                fr = bg.copy()
                fg, pos = product_frame(img, scale)
                fr.paste(fg, pos, card_mask(fg.size))
                fr.paste(tl, TITLE_BOX[:2], tl)
                t = k / FPS
                cur = next((s for s in sh.subs if s[0] <= t < s[1]), sh.subs[-1] if sh.subs and t >= sh.subs[-1][0] else None)
                if cur:
                    if cur[2] not in sub_cache:
                        sub_cache[cur[2]] = sub_layer(cur[2])
                    sl = sub_cache[cur[2]]
                    if sl is not None:
                        fr.paste(sl, SUB_BOX[:2], sl)
                if prev_last is not None and k < FADE_FRAMES:
                    fr = Image.blend(prev_last, fr, (k + 1) / (FADE_FRAMES + 1))
                if cover_out and not cover_done and i == 0 and k >= min(n - 1, int(FPS * 1.0)):
                    fr.save(cover_out, quality=92)
                    cover_done = True
                proc.stdin.write(fr.tobytes())
            prev_last = fr
            t_global += n / FPS
    finally:
        proc.stdin.close()
        rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg 輸出失敗（{rc}）")
    if cover_out and not cover_done and prev_last is not None:
        prev_last.save(cover_out, quality=92)
