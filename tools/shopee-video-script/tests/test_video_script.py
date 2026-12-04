"""執行：在 tools/shopee-video-script 資料夾裡跑  python3 -m unittest -v"""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import video_script as vs  # noqa: E402

SAMPLE = HERE / "sample"


def write_csv(rows, encoding="utf-8"):
    f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding=encoding, newline="")
    csv.writer(f).writerows(rows)
    f.close()
    return Path(f.name)


class ColumnMappingTest(unittest.TestCase):
    def test_chinese_headers(self):
        m = vs.map_columns(["商品名稱", "售價", "分潤連結"])
        self.assertEqual(m, {"name": 0, "price": 1, "link": 2})

    def test_english_and_mixed_headers(self):
        m = vs.map_columns(["Product Name", "Price (NT$)", "Affiliate Link"])
        self.assertEqual((m["name"], m["price"], m["link"]), (0, 1, 2))

    def test_link_column_not_taken_as_name(self):
        # 「商品連結」含「商品」兩字，不能被當成商品名
        m = vs.map_columns(["商品連結", "品名", "價錢"])
        self.assertEqual((m["link"], m["name"], m["price"]), (0, 1, 2))

    def test_guess_by_content_when_headers_unknown(self):
        path = write_csv([["A", "B", "C"],
                          ["貓砂 6L", "129", "https://s.shopee.tw/1"],
                          ["逗貓棒", "59", "https://s.shopee.tw/2"]])
        products, used = vs.load_products(path)
        self.assertEqual(products[0].name, "貓砂 6L")
        self.assertEqual(products[0].price, "129")
        self.assertEqual(products[0].link, "https://s.shopee.tw/1")

    def test_no_header_row(self):
        path = write_csv([["貓砂 6L", "129", "https://s.shopee.tw/1"],
                          ["逗貓棒", "59", "https://s.shopee.tw/2"]])
        products, _ = vs.load_products(path)
        self.assertEqual([p.name for p in products], ["貓砂 6L", "逗貓棒"])

    def test_big5_csv(self):
        path = write_csv([["品名", "價格"], ["寵物碗", "199"]], encoding="cp950")
        products, _ = vs.load_products(path)
        self.assertEqual(products[0].name, "寵物碗")

    def test_manual_override(self):
        path = write_csv([["品名", "我的網址"], ["寵物碗", "https://s.shopee.tw/x"]])
        products, _ = vs.load_products(path, {"link": "我的網址"})
        self.assertEqual(products[0].link, "https://s.shopee.tw/x")

    def test_xlsx_with_title_row(self):
        products, used = vs.load_products(SAMPLE / "products.xlsx")
        self.assertEqual(len(products), 5)
        self.assertEqual(used["name"], "品名")
        self.assertEqual(used["link"], "推廣連結")
        self.assertTrue(products[0].link.startswith("https://s.shopee.tw/"))


class ScriptTest(unittest.TestCase):
    def setUp(self):
        self.products, _ = vs.load_products(SAMPLE / "products.csv")
        self.scripts = vs.generate(self.products)

    def test_one_script_per_product(self):
        self.assertEqual(len(self.scripts), len(self.products))

    def test_structure(self):
        for s in self.scripts:
            self.assertGreaterEqual(len(s.shots), 4)
            self.assertIn("小橘袋", s.shots[-1].voice + s.shots[-1].caption)
            self.assertIn(vs.DISCLOSURE, s.description)
            self.assertIn("#", s.description)
            self.assertTrue(s.cover)

    def test_no_link_in_video_or_description(self):
        # 蝦皮影音禁止放網址：連結只能出現在對照欄，不能進腳本或說明文字
        for s in self.scripts:
            self.assertNotIn("http", s.all_text())

    def test_user_pain_and_features_used(self):
        s = self.scripts[1]  # 逗貓棒
        self.assertEqual(s.shots[0].voice, "主子白天睡死、半夜跑酷？")
        self.assertIn("✅ 羽毛會晃動", s.description)

    def test_template_matches_category(self):
        s = self.scripts[0]  # 貓砂
        self.assertIn("#貓砂", s.description)

    def test_price_formatting(self):
        self.assertEqual(vs.format_price("NT$1299"), "💰 約 $1,299（價格以蝦皮頁面為準）")
        self.assertEqual(vs.format_price("$249"), "💰 約 $249（價格以蝦皮頁面為準）")
        self.assertEqual(vs.format_price(""), "")

    def test_clean_products_have_no_warnings(self):
        for s in self.scripts[:6]:
            self.assertEqual(s.warnings, [], s.product.name)
            self.assertEqual(s.problems, [], s.product.name)

    def test_variant_changes_script(self):
        a = vs.generate(self.products, 0)
        b = vs.generate(self.products, 1)
        diff = sum(1 for x, y in zip(a, b) if x.shots[0].voice != y.shots[0].voice or x.description != y.description)
        self.assertGreater(diff, 0)

    def test_same_variant_is_stable(self):
        a = vs.generate(self.products, 2)
        b = vs.generate(self.products, 2)
        self.assertEqual([x.description for x in a], [y.description for y in b])


class BannedWordTest(unittest.TestCase):
    def words(self, text):
        return [w.word for w in vs.check_banned(text, "x")]

    def test_medical(self):
        self.assertIn("治療", self.words("可以治療皮膚病"))
        self.assertIn("除蚤", self.words("天然除蚤項圈"))
        self.assertIn("殺菌", self.words("99.9%殺菌"))

    def test_absolute(self):
        self.assertIn("全台最", self.words("全台最便宜"))
        self.assertIn("100%", self.words("100%純肉"))
        self.assertIn("保證", self.words("保證有效"))
        self.assertIn("第一", self.words("銷售第一"))

    def test_external_redirect(self):
        self.assertTrue(self.words("加LINE問"))
        self.assertTrue(self.words("詳情看我IG"))
        self.assertTrue(self.words("連結 https://abc.com"))
        self.assertTrue(self.words("掃碼領券"))

    def test_engagement_bait(self):
        self.assertTrue(self.words("按讚留言送一包"))

    def test_safe_words_not_flagged(self):
        self.assertEqual(self.words("最近發現一個好用的小東西"), [])
        self.assertEqual(self.words("好鏟好清，結團不易散"), [])
        self.assertEqual(self.words("BIG 尺寸 LINEN 材質"), [])

    def test_templates_are_clean(self):
        # 內建模板本身不能含禁用詞
        for t in vs.TEMPLATES + [vs.DEFAULT_TEMPLATE]:
            for text in t["hooks"] + t["features"]:
                self.assertEqual(self.words(text), [], text)
        for text in vs.CTAS + vs.INTROS + [vs.DISCLOSURE]:
            self.assertEqual(self.words(text), [], text)

    def test_flagged_samples(self):
        products, _ = vs.load_products(SAMPLE / "products.csv")
        scripts = {s.product.name: s for s in vs.generate(products)}
        jerky = scripts["貓咪凍乾零食 雞肉 50g"]
        self.assertIn("全網最", [w.word for w in jerky.warnings])
        self.assertIn("100%", [w.word for w in jerky.warnings])
        collar = scripts["寵物除蚤項圈 天然精油"]
        self.assertIn("除蚤", [w.word for w in collar.warnings])
        self.assertTrue(any("不是蝦皮網域" in p for p in collar.problems))

    def test_prohibited_product(self):
        s = vs.generate([vs.Product(name="拋棄式電子煙 草莓口味")])[0]
        self.assertTrue(any("禁止的商品" in p for p in s.problems))


class CliTest(unittest.TestCase):
    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            rc = vs.main([str(SAMPLE / "products.csv"), "-o", d])
            self.assertEqual(rc, 0)
            md = (Path(d) / "scripts.md").read_text(encoding="utf-8")
            self.assertIn("拍攝前必看", md)
            self.assertIn("| 0-3秒 |", md)
            with open(Path(d) / "report.csv", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 8)
            self.assertEqual(sum(r["狀態"] == "要修改" for r in rows), 2)

    def test_missing_file(self):
        self.assertEqual(vs.main(["沒有這個檔案.csv"]), 1)


if __name__ == "__main__":
    unittest.main()
