"""產生 APP 圖示（深色底＋橘色閃電，跟 APP 內 logo 一致）。執行：python3 art/make_icons.py"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "res"
S = 432  # adaptive icon 108dp @ xxxhdpi
BOLT = [(13, 2), (4, 14), (11, 14), (10, 22), (19, 10), (12, 10)]  # 24x24 座標，跟 app.html logo 相同


def grad(size, top, bottom):
    im = Image.new("RGBA", (size, size))
    d = ImageDraw.Draw(im)
    for y in range(size):
        t = y / (size - 1)
        d.line([(0, y), (size, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,))
    return im


def bolt_layer(size, scale, color_top, color_bottom, shadow=True):
    big = size * 4
    mask = Image.new("L", (big, big), 0)
    k = big * scale / 24
    off = (big - 24 * k) / 2
    pts = [(off + x * k + k * 0.3, off + y * k) for x, y in BOLT]
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)
    fill = grad(size, color_top, color_bottom)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        sh.putalpha(mask.point(lambda v: int(v * 0.45)))
        sh = sh.transform(sh.size, Image.AFFINE, (1, 0, 0, 0, 1, -size * 0.015)).filter(ImageFilter.GaussianBlur(size * 0.02))
        out = Image.alpha_composite(out, sh)
    fill.putalpha(mask)
    return Image.alpha_composite(out, fill)


def main():
    bg = grad(S, (40, 40, 46), (16, 16, 20))
    fg = bolt_layer(S, 0.56, (255, 138, 76), (232, 84, 30))
    mono = bolt_layer(S, 0.56, (255, 255, 255), (255, 255, 255), shadow=False)
    d = RES / "drawable-xxxhdpi"
    d.mkdir(parents=True, exist_ok=True)
    bg.save(d / "ic_bg.png")
    fg.save(d / "ic_fg.png")
    mono.save(d / "ic_fg_mono.png")
    # 舊式方形圖示（備用）＋預覽
    full = Image.alpha_composite(bg, fg)
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.23), fill=255)
    legacy = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    legacy.paste(full, (0, 0), m)
    md = RES / "mipmap-xxxhdpi"
    md.mkdir(parents=True, exist_ok=True)
    legacy.resize((192, 192), Image.LANCZOS).save(md / "ic_launcher.png")
    legacy.resize((512, 512), Image.LANCZOS).save(ROOT / "art" / "icon_512.png")


if __name__ == "__main__":
    main()
