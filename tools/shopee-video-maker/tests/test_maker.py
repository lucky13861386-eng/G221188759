"""python3 -m unittest discover -s tools/shopee-video-maker/tests"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from maker import checks, music, pipeline, products, render  # noqa: E402

FONT = HERE.parent.parent / "fonts" / "NotoSansTC-Bold.otf"


def write_csv(d: Path, text: str) -> Path:
    p = d / "p.csv"
    p.write_text(text, encoding="utf-8")
    return p


def product_photo(path: Path, size=(900, 900)) -> Path:
    im = Image.new("RGB", size, (240, 240, 236))
    ImageDraw.Draw(im).rounded_rectangle((250, 150, 650, 800), 40, fill=(220, 140, 60))
    im.save(path)
    return path


class ScreenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_screening(self):
        t = write_csv(self.tmp, "商品名稱,售價,每件獲利,分潤連結\n"
                                "豆腐貓砂 6L,129,12,https://s.shopee.tw/a\n"
                                "寵物除蚤項圈,120,40,https://s.shopee.tw/b\n"
                                "medicube 洗毛精,399,80,https://s.shopee.tw/c\n"
                                "兒童口罩 50入,99,60,https://s.shopee.tw/d\n")
        items = products.load_items(t, ["medicube"])
        by = {i.product.name: i for i in items}
        self.assertTrue(by["豆腐貓砂 6L"].ok)  # 預設不篩獲利（先衝流量）
        self.assertIn("除蚤", by["寵物除蚤項圈"].excluded[0])
        self.assertIn("medicube", by["medicube 洗毛精"].excluded[0])
        self.assertIn("口罩", by["兒童口罩 50入"].excluded[0])
        self.assertEqual(by["豆腐貓砂 6L"].profit, 12)

    def test_profit_threshold_optional(self):
        t = write_csv(self.tmp, "商品名稱,每件獲利,分潤連結\n貓抓板,30,https://s.shopee.tw/a\n")
        self.assertTrue(products.load_items(t)[0].ok)
        self.assertFalse(products.load_items(t, min_profit=50)[0].ok)

    def test_profit_col_not_link(self):
        t = write_csv(self.tmp, "商品名稱,分潤連結,分潤比例,佣金\n貓抓板,https://s.shopee.tw/a,10%,55\n")
        self.assertEqual(products.load_items(t)[0].profit, 55)

    def test_blocklist_file(self):
        names = products.load_brand_blocklist(HERE / "blocked_brands.txt")
        self.assertIn("DR.WU", names)
        self.assertEqual(len(names), 25)


class LayoutTest(unittest.TestCase):
    def test_boxes_do_not_overlap(self):
        self.assertLessEqual(render.TITLE_BOX[3], render.PRODUCT_BOX[1])
        self.assertLessEqual(render.PRODUCT_BOX[3], render.SUB_BOX[1])
        self.assertLessEqual(render.SUB_BOX[3], 1600)  # 底部留給蝦皮 App 的按鈕與說明

    def test_product_never_leaves_box(self):
        for size in [(900, 900), (1080, 1920), (1600, 600), (300, 2000)]:
            img = Image.new("RGB", size)
            fg, (x, y) = render.product_frame(img, 1 + render.ZOOM)
            x0, y0, x1, y1 = render.PRODUCT_BOX
            self.assertGreaterEqual(x, x0)
            self.assertGreaterEqual(y, y0)
            self.assertLessEqual(x + fg.width, x1)
            self.assertLessEqual(y + fg.height, y1)

    def test_wrap_prefers_comma(self):
        f, lines = render.fit_text("後來我改用這個，寵物不鏽鋼斜口碗 防打翻 狗碗貓碗", 920, 2, range(60, 41, -2))
        self.assertEqual(lines[0], "後來我改用這個，")

    def test_no_orphan_char(self):
        f, lines = render.fit_text("寵物除毛梳 一鍵退毛 貓狗通用", 960, 2, range(76, 47, -4), True)
        self.assertTrue(all(len(x) > 2 for x in lines))

    def test_subtitles_cover_time(self):
        subs = render.split_subtitles("毛孩挑嘴，買了一堆都不吃？試過很多牌子，最後留下這個，真的很省心", 0, 6)
        self.assertAlmostEqual(subs[-1][1], 6)
        self.assertNotIn("🙋", "".join(s[2] for s in render.split_subtitles("請舉手🙋", 0, 1)))


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_url_text_rejected(self):
        p = product_photo(self.tmp / "a.jpg")
        im = Image.open(p)
        ImageDraw.Draw(im).text((40, 800), "www.abc-shop.com", font=ImageFont.truetype(str(FONT), 60), fill=(0, 0, 0))
        im.save(p)
        if not checks._ocr_engine():
            self.skipTest("沒裝 rapidocr")
        self.assertFalse(checks.check_image(p).usable)

    def test_qr_rejected(self):
        try:
            import qrcode
        except ImportError:
            self.skipTest("沒裝 qrcode（測試用）")
        if not checks._qr_detector():
            self.skipTest("沒裝 opencv")
        p = product_photo(self.tmp / "q.jpg")
        im = Image.open(p)
        im.paste(qrcode.make("hello").resize((300, 300)), (560, 560))
        im.save(p)
        self.assertFalse(checks.check_image(p).usable)

    def test_clean_photo_ok(self):
        self.assertTrue(checks.check_image(product_photo(self.tmp / "c.jpg")).usable)

    def test_music_length(self):
        self.assertEqual(len(music.make_music(3.0, 1)), 3 * music.SR)


class EndToEndTest(unittest.TestCase):
    def test_make_video_without_voice(self):
        tmp = Path(tempfile.mkdtemp())
        imgs = tmp / "images"
        imgs.mkdir()
        product_photo(imgs / "r2.jpg")
        t = write_csv(tmp, "商品名稱,售價,分潤連結\n貓咪逗貓棒 羽毛款,59,https://s.shopee.tw/a\n")
        item = products.load_items(t)[0]
        res = pipeline.make_video(item, [imgs], tmp / "lib", account=2, use_voice=False)
        self.assertEqual(res.status, "ok", res.reasons)
        for f in ("影片.mp4", "封面.jpg", "說明文字.txt", "資訊.json"):
            self.assertTrue((res.folder / f).exists(), f)
        desc = (res.folder / "說明文字.txt").read_text(encoding="utf-8")
        self.assertNotIn("http", desc)  # 說明文字不能有網址
        self.assertIn("帳號2", str(res.folder))

    def test_no_photo_skipped(self):
        tmp = Path(tempfile.mkdtemp())
        t = write_csv(tmp, "商品名稱\n貓抓板\n")
        res = pipeline.make_video(products.load_items(t)[0], [tmp], tmp / "lib", use_voice=False)
        self.assertEqual(res.status, "skipped")


if __name__ == "__main__":
    unittest.main()
