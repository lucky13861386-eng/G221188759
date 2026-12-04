"""python3 -m unittest discover -s tools/shopee-video-maker/tests"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import datetime as dt  # noqa: E402
import json  # noqa: E402

from maker import checks, guard, music, pipeline, products, render, report, selection, settings, variety  # noqa: E402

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

    def test_brand_column_only(self):
        # 有品牌欄時只比品牌欄：商品名有 focus 不算
        t = write_csv(self.tmp, "商品名稱,品牌\nfocus 對焦貓抓板,好物屋\n貓抓板,DR.WU\n")
        items = products.load_items(t)
        self.assertTrue(items[0].ok)
        self.assertFalse(items[1].ok)

    def test_common_word_needs_whole_word(self):
        g = guard.Guard(None)
        self.assertIsNone(g.brand_hit("Lumination 夜燈"))
        self.assertEqual(g.brand_hit("LUMI 夜燈"), "LUMI")

    def test_no_commission_blocked(self):
        t = write_csv(self.tmp, "商品名稱\niPhone 15 手機殼\n遊戲點數卡 500 點\n")
        self.assertTrue(all(not i.ok for i in products.load_items(t)))

    def test_paste(self):
        rows = products.parse_pasted("寵物自動飲水機 2.5L $399 https://s.shopee.tw/x\n\n貓抓板 129元 https://s.shopee.tw/y")
        self.assertEqual(rows[1], ["寵物自動飲水機 2.5L", "399", "https://s.shopee.tw/x"])
        self.assertEqual(rows[2][1], "129")

    def test_sales_units(self):
        t = write_csv(self.tmp, "商品名稱,售價,銷量,評分,分潤率\n貓砂,129,2.3萬,4.9,3%\n")
        it = products.load_items(t)[0]
        self.assertEqual(it.sales, 23000)
        self.assertAlmostEqual(it.est_profit, 3.9, places=1)


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.g = guard.Guard(None, brands=[])

    def test_text_rules(self):
        for bad in ["留言就送你一包", "蝦皮官方推薦", "加賴私訊我", "醫生推薦的好物", "可以治療皮膚病"]:
            self.assertFalse(self.g.check_text(bad).ok, bad)
        self.assertTrue(self.g.check_text("毛孩吃飯不再低頭").ok)

    def test_cooldown_and_daily_cap(self):
        today = dt.date(2026, 12, 4)
        hist = [{"帳號": 1, "日期": "2026-12-01", "商品名": "貓砂", "分潤連結（掛小橘袋用，不要貼進說明）": "https://s.shopee.tw/a"}]
        v = self.g.check_item("貓砂 6L", link="https://s.shopee.tw/a", account=1, today=today, history=hist)
        self.assertFalse(v.ok)
        self.assertTrue(self.g.check_item("貓砂 6L", link="https://s.shopee.tw/a", account=2, today=today, history=hist).ok)
        self.assertTrue(self.g.check_item("貓砂 6L", link="https://s.shopee.tw/a", account=1,
                                          today=dt.date(2026, 12, 9), history=hist).ok)
        full = [{"帳號": 1, "日期": "2026-12-04", "商品名": f"x{i}"} for i in range(50)]
        self.assertFalse(self.g.check_item("新商品", account=1, today=today, history=full).ok)
        self.assertFalse(self.g.check_item("新商品", products_in_video=7, history=[]).ok)

    def test_duplicate_blocked(self):
        lines = ["毛孩挑嘴怎麼辦", "後來我改用這個", "適口性好", "包裝好保存", "成分清楚", "左下角小橘袋"]
        hist = [{"帳號": 1, "日期": "2026-12-03", "商品名": "A", "口白": lines, "pid": "r9"}]
        v = self.g.check_script(lines, "說明", [], 1, "r2", dt.date(2026, 12, 4), hist)
        self.assertFalse(v.ok)

    def test_variety_avoids_duplicates(self):
        import video_script as vs
        hist = []
        for n in ["豆腐貓砂 6L", "礦砂貓砂 10L", "混合貓砂 7L", "松木貓砂 5kg"]:
            s, sim = variety.pick_least_similar(vs.Product(n), 1, hist)
            self.assertLess(sim, 0.85)
            hist.append("".join(x.voice for x in s.shots))

    def test_rules_file_valid(self):
        r = guard.load_rules()
        self.assertEqual(r["limits"]["max_products_per_video"], 6)
        self.assertTrue(r["never_do"])


class SelectionReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_traffic_vs_profit(self):
        t = write_csv(self.tmp, "商品名稱,售價,銷量,評分,分潤率\n便宜熱銷,199,50000,4.9,1%\n高價冷門,2999,50,4.5,10%\n")
        items = products.load_items(t)
        self.assertEqual(selection.rank(items, "traffic")[0].product.name, "便宜熱銷")
        self.assertEqual(selection.rank(items, "profit")[0].product.name, "高價冷門")
        self.assertEqual(len(selection.rank(items, "profit", min_profit=50)), 1)

    def test_pick_requires_photo(self):
        t = write_csv(self.tmp, "商品名稱\nA\nB\n")
        items = products.load_items(t)
        got = selection.pick_today(items, 5, "traffic", 0, (99, 699), lambda it: 1 if it.product.name == "B" else 0)
        self.assertEqual([i.product.name for i in got], ["B"])

    def test_weekly_report(self):
        lib = self.tmp / "lib" / "帳號1" / "2026-12-02" / "r2"
        lib.mkdir(parents=True)
        (lib / "資訊.json").write_text(json.dumps({"商品名": "豆腐貓砂 6L 原味", "帳號": 1, "日期": "2026-12-02",
                                                 "發佈狀態": "已發佈", "發佈日期": "2026-12-02"}, ensure_ascii=False), encoding="utf-8")
        orders = self.tmp / "o.csv"
        orders.write_text("訂單編號,訂單狀態,下單時間,商品名稱,數量,購買金額,淨佣金,推廣管道\n"
                          "A1,已完成,2026/12/03 10:00,【現貨】豆腐貓砂 6L 原味,2,258,7.7,短影音\n"
                          "A2,已取消,2026/12/03 11:00,豆腐貓砂 6L 原味,1,129,3.9,短影音\n"
                          "A3,已完成,2026/11/03 11:00,舊的,1,129,3.9,短影音\n", encoding="utf-8")
        r = report.build(dt.date(2026, 11, 30), [orders], self.tmp / "lib")
        self.assertAlmostEqual(r.commission, 7.7)
        self.assertEqual(r.published, 1)
        self.assertEqual(len(r.videos_with_sales), 1)
        self.assertEqual(r.products_sold[0]["qty"], 2)

    def test_settings_clamp(self):
        s = settings.normalize({"accounts": [{"id": 1, "daily": 999}], "mode": "x"})
        self.assertEqual(s["accounts"][0]["daily"], 50)
        self.assertEqual(s["mode"], "traffic")

    def test_cleanup_only_published(self):
        root = self.tmp / "lib"
        for pid, st in (("a", "已發佈"), ("b", "待發佈")):
            d = root / "帳號1" / "2026-11-20" / pid
            d.mkdir(parents=True)
            (d / "影片.mp4").write_bytes(b"x")
            (d / "資訊.json").write_text(json.dumps({"日期": "2026-11-20", "發佈狀態": st, "發佈日期": "2026-11-20"}), encoding="utf-8")
        n = pipeline.cleanup_published(root, 7, dt.date(2026, 12, 4))
        self.assertEqual(n, 1)
        self.assertFalse((root / "帳號1/2026-11-20/a/影片.mp4").exists())
        self.assertTrue((root / "帳號1/2026-11-20/b/影片.mp4").exists())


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


class VideoTipsTest(unittest.TestCase):
    """依站內短影音建議（docs/影片重點_站內短影音.md）加的檢查。"""

    def test_low_res_photo_unusable(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "small.jpg"
            Image.new("RGB", (400, 400), (200, 180, 160)).save(p)
            self.assertFalse(checks.check_image(p).usable)

    def test_background_not_blurred_photo(self):
        img = Image.new("RGB", (900, 900), (220, 120, 60))
        bg = render.background(img)
        self.assertEqual(bg.size, (render.W, render.H))

    def test_new_rules(self):
        rules = json.loads((HERE / "compliance_rules.json").read_text(encoding="utf-8"))
        import re
        outside = next(r for r in rules["text_rules"] if r["id"] == "outside")["pattern"]
        sensitive = next(r for r in rules["product_rules"] if r["id"] == "sensitive")["pattern"]
        self.assertTrue(re.search(outside, "留言+1 偷偷給你優惠連結"))
        self.assertTrue(re.search(sensitive, "開運招財水晶手環"))


if __name__ == "__main__":
    unittest.main()
