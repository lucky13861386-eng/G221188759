#!/usr/bin/env python3
"""蝦皮短影音腳本產生器（蝦皮影音／聯盟行銷分潤）

讀商品清單（CSV 或 XLSX），每件商品產生一份繁體中文短影音腳本：
封面字 → 分鏡（畫面／口白／字幕）→ 影片說明文字 → hashtag，
並檢查禁用詞、外部導流字眼與蝦皮影音不允許的商品。

只產生文字檔，不會登入或操作任何蝦皮、FB 或其他帳號。

用法：
    python3 video_script.py 商品.xlsx
    python3 video_script.py 商品.csv -o 輸出資料夾 --variant 2
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# 欄位對應：表頭只要「包含」下列任一個關鍵字就算對到（不分大小寫、忽略空白）
# 順序有意義：越前面越優先
# ---------------------------------------------------------------------------
COLUMN_ALIASES: dict[str, list[str]] = {
    "link": ["分潤連結", "推廣連結", "聯盟連結", "affiliate", "短網址", "短連結",
             "商品連結", "連結", "網址", "link", "url"],
    "name": ["商品名稱", "商品名", "品名", "產品名稱", "名稱", "標題",
             "product", "title", "name", "商品"],
    "price": ["售價", "特價", "價格", "價錢", "金額", "price"],
    "pain": ["痛點", "開場", "hook", "pain"],
    "features": ["重點", "特色", "賣點", "優點", "feature", "highlight"],
    "category": ["分類", "類別", "類型", "category"],
    "hashtags": ["hashtag", "標籤", "tag"],
}

# 說明文字裡的分潤揭露。蝦皮影音不能放網址，商品是用「小橘袋（加入商品）」掛上去
DISCLOSURE = "🔖 影片商品已掛在左下角小橘袋，這是蝦皮聯盟分潤，透過小橘袋購買價格不會變貴，我會獲得少量分潤，謝謝支持🙏"

# ---------------------------------------------------------------------------
# 禁用詞：(正規表示式, 類別, 說明)
# 依據台灣《食品安全衛生管理法》《化粧品衛生安全管理法》《動物用藥品管理法》
# 與公平交易法對誇大不實廣告的原則整理。只是提醒，最後請自己判斷。
# ---------------------------------------------------------------------------
BANNED_RULES: list[tuple[str, str, str]] = [
    # 醫療／療效（一般商品、食品、寵物用品都不能宣稱）
    (r"治療|治癒|根治|痊癒|療效|藥效|醫療級|處方|藥用", "療效", "一般商品不能宣稱醫療效果"),
    (r"消炎|止痛|止癢|抗發炎|殺菌|滅菌|抗菌|抑菌|除菌|消毒", "療效", "殺菌／消炎類宣稱要有核可或檢驗依據"),
    (r"抗癌|防癌|抗病毒|殺死病毒|預防疾病|降血[糖壓脂]|排毒|改善(體質|過敏|皮膚病)", "療效", "疾病相關宣稱屬醫療效能"),
    (r"驅蟲|除蚤|去跳蚤|驅蚤|除蟎", "療效", "寵物驅蟲屬動物用藥範圍，一般商品不能這樣寫"),
    # 絕對用語
    (r"最(好|棒|強|便宜|低價|有效|安全|推薦|划算)|史上最|全網最|全台最|業界最",
     "絕對用語", "「最」字比較級需要客觀證據"),
    (r"第一(名|品牌)?|唯一|No\.?\s*1|NO1|冠軍", "絕對用語", "排名宣稱需要可查證的出處"),
    (r"100\s*%|百分之百|保證|絕對|永久|完全無(害|毒|副作用)|零風險|無副作用|零負評",
     "絕對用語", "保證／絕對類用語容易被認定誇大"),
    # 誇大效果
    (r"立即見效|立刻見效|一次見效|馬上見效|神奇|奇蹟|秒殺異味|根除", "誇大", "效果描述過度誇大"),
    (r"神器", "誇大（提醒）", "口語常見，但被檢舉時可能被認為誇大，可改成「好物」"),
    # 價格誘導（蝦皮價格會變動）
    (r"最低價|全網最低|破盤價|跳樓價|免費送", "價格", "價格會變動，避免寫死最低價／免費"),
    # 蝦皮影音社群守則：不能導流到其他平台、不能放不明連結
    (r"https?://|www\.|\.com\b|\.tw\b|QR\s*code|掃碼|QRcode", "外部導流", "蝦皮影音禁止放連結或 QR code"),
    (r"(?<![A-Za-z])(LINE|IG|FB|Threads|TikTok|YouTube|YT)(?![A-Za-z])|抖音|小紅書|臉書|加賴|私訊我|聊聊外|蝦皮外",
     "外部導流", "蝦皮影音禁止提到或導流到其他平台"),
    (r"按讚.*(送|抽)|留言.*(送|抽)|分享.*(送|抽)", "灌互動", "用獎勵換按讚留言屬操弄互動"),
]

# 蝦皮影音不能出現的商品類型（掃商品名）
PROHIBITED_PRODUCTS = re.compile(
    r"香菸|菸草|電子煙|煙彈|霧化器|酒精飲料|啤酒|威士忌|紅酒|清酒|高粱|"
    r"刀械|槍|彈弓|甩棍|電擊棒|防狼噴霧|"
    r"情趣|成人用品|跳蛋|"
    r"賭|彩券|"
    r"仿冒|高仿|A貨|副廠.*(LV|Gucci|Nike)", re.IGNORECASE)
_COMPILED_RULES = [(re.compile(p, re.IGNORECASE), cat, why) for p, cat, why in BANNED_RULES]

# ---------------------------------------------------------------------------
# 商品類型模板：關鍵字 → 痛點開場、預設重點、hashtag
# 使用者的表格有寫「痛點」「重點」時，以表格為準
# ---------------------------------------------------------------------------
TEMPLATES: list[dict] = [
    {
        "keys": ["貓砂"],
        "hooks": ["每天鏟貓砂鏟到懷疑人生？",
                  "家裡一開門就聞到貓砂味的請舉手🙋",
                  "貓砂一直被帶出砂盆、滿地都是？"],
        "features": ["好鏟好清，結團不易散", "減少異味，家裡清爽很多", "粉塵少，貓咪用得習慣"],
        "tags": ["#貓砂", "#貓奴日常", "#養貓"],
    },
    {
        "keys": ["逗貓", "貓抓板", "貓玩具", "貓跳台"],
        "hooks": ["主子半夜跑酷、白天睡死？",
                  "家裡沙發被抓到不成樣子了嗎？",
                  "貓咪整天無聊、只會盯著你？"],
        "features": ["讓貓咪自己玩得很起勁", "消耗精力，晚上比較好睡", "材質耐抓，不容易壞"],
        "tags": ["#貓玩具", "#貓奴日常", "#養貓"],
    },
    {
        "keys": ["飼料", "罐頭", "零食", "肉泥", "凍乾", "主食", "肉乾"],
        "hooks": ["毛孩挑嘴，買了一堆都不吃？",
                  "每次開零食，毛孩就衝過來的那種？",
                  "想給毛孩吃好一點，又怕踩雷？"],
        "features": ["適口性好，挑嘴毛孩也願意吃", "包裝好保存，方便分次餵", "成分清楚，看得懂再買"],
        "tags": ["#寵物零食", "#毛孩", "#寵物用品"],
    },
    {
        "keys": ["飲水機", "飲水器", "水盆"],
        "hooks": ["出門上班，擔心毛孩沒水喝？",
                  "毛孩不愛喝水，水碗放一整天都沒少？",
                  "每天換水、刷水碗刷到煩？"],
        "features": ["循環流動的水，毛孩比較願意喝", "容量夠大，出門一整天也安心", "好拆好洗，清潔不麻煩"],
        "tags": ["#寵物飲水機", "#毛孩", "#寵物用品"],
    },
    {
        "keys": ["碗", "餵食器", "食盆"],
        "hooks": ["毛孩吃飯吃得滿地都是？",
                  "毛孩吃飯一直低頭，看了都替牠累？",
                  "每天洗碗洗到手軟的毛孩家長看過來"],
        "features": ["高度剛好，吃飯不用一直低頭", "好清洗，不容易藏髒污", "底部止滑，不會被推著跑"],
        "tags": ["#寵物碗", "#毛孩", "#寵物用品"],
    },
    {
        "keys": ["梳", "指甲", "剪毛", "洗毛", "沐浴", "洗澡", "除毛", "吹水"],
        "hooks": ["換毛季家裡毛到像下雪？",
                  "幫毛孩整理儀容，每次都像打仗？",
                  "衣服沙發黏滿毛，滾筒用到懷疑人生？"],
        "features": ["一梳就帶走大量浮毛", "手感好握，毛孩比較不抗拒", "好清理，整理完不用收拾半天"],
        "tags": ["#寵物美容", "#換毛季", "#寵物用品"],
    },
    {
        "keys": ["尿布", "尿墊", "尿片", "便袋", "撿便", "除臭", "清潔"],
        "hooks": ["毛孩亂尿，家裡味道散不掉？",
                  "出門遛狗，撿便袋又忘了帶？",
                  "每天清理毛孩大小便的你辛苦了"],
        "features": ["吸收快，表面保持乾爽", "大包裝好囤貨，平均下來很划算", "方便收納，出門好攜帶"],
        "tags": ["#寵物清潔", "#毛孩", "#寵物用品"],
    },
    {
        "keys": ["牽繩", "胸背", "項圈", "外出", "推車", "提籠", "背包", "外出籠"],
        "hooks": ["遛狗被拖著跑，手都快斷了？",
                  "帶毛孩出門，每次都手忙腳亂？",
                  "毛孩一出門就暴衝的請舉手🙋"],
        "features": ["穿脫方便，出門不用折騰", "受力平均，毛孩比較舒服", "材質耐用，天天遛也不怕"],
        "tags": ["#遛狗", "#毛孩出門", "#寵物用品"],
    },
    {
        "keys": ["窩", "床", "墊", "睡袋", "毯", "屋"],
        "hooks": ["毛孩放著自己的床不睡，偏要擠你的？",
                  "天氣一冷，毛孩就縮成一團？",
                  "想給毛孩一個舒服的小角落嗎？"],
        "features": ["軟硬適中，毛孩躺了就不想走", "可拆洗，髒了好整理", "尺寸多，選得到適合的"],
        "tags": ["#寵物窩", "#毛孩", "#寵物用品"],
    },
    {
        "keys": ["狗", "犬", "汪"],
        "hooks": ["家裡的狗寶貝值得更好的！",
                  "養狗的朋友，這個真的可以參考看看",
                  "狗狗用的東西，挑對了真的省很多麻煩"],
        "features": ["設計貼心，用起來順手", "價格親民，CP值高", "實際用過，毛孩接受度高"],
        "tags": ["#養狗", "#狗狗", "#寵物用品"],
    },
    {
        "keys": ["貓", "喵"],
        "hooks": ["貓奴們，這個可以參考看看！",
                  "主子用的東西，挑對了真的差很多",
                  "養貓的朋友，這個小東西很實用"],
        "features": ["設計貼心，用起來順手", "價格親民，CP值高", "實際用過，主子接受度高"],
        "tags": ["#養貓", "#貓奴日常", "#寵物用品"],
    },
]
DEFAULT_TEMPLATE = {
    "keys": [],
    "hooks": ["最近發現一個好用的小東西",
              "這個價格買到這樣，真的很可以",
              "生活中的小麻煩，其實一個小東西就能解決"],
    "features": ["設計貼心，用起來順手", "價格親民，CP值高", "實際用起來很順手"],
    "tags": ["#生活好物"],
}
BASE_TAGS = ["#蝦皮影音", "#蝦皮好物"]


@dataclass
class Product:
    name: str
    price: str = ""
    link: str = ""
    pain: str = ""
    features: list[str] = field(default_factory=list)
    category: str = ""
    hashtags: list[str] = field(default_factory=list)
    row: int = 0  # 原始表格第幾列（含表頭，方便回頭找）


@dataclass
class Warning_:
    word: str
    category: str
    reason: str
    where: str  # 例如「商品名」「重點」「貼文」


@dataclass
class Shot:
    time: str     # 例如 "0-3秒"
    visual: str   # 畫面怎麼拍
    voice: str    # 口白
    caption: str  # 畫面字幕（短）


@dataclass
class VideoScript:
    product: Product
    cover: str             # 封面大字
    shots: list[Shot]
    description: str       # 影片說明文字（含揭露與 hashtag）
    warnings: list[Warning_]
    problems: list[str]    # 缺連結、違禁商品等資料問題

    def all_text(self) -> str:
        parts = [self.cover, self.description]
        for sh in self.shots:
            parts += [sh.visual, sh.voice, sh.caption]
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# 讀檔
# ---------------------------------------------------------------------------
def _norm(s: object) -> str:
    return re.sub(r"\s+", "", str(s or "")).lower()


def read_rows(path: Path) -> list[list[str]]:
    """讀 CSV 或 XLSX，回傳二維字串表（第一列是表頭）。"""
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        try:
            import openpyxl  # noqa: WPS433
        except ImportError:
            sys.exit("讀 xlsx 需要 openpyxl：請先執行  pip install openpyxl")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        rows = [["" if v is None else str(v).strip() for v in r] for r in ws.iter_rows(values_only=True)]
        wb.close()
    elif suffix in (".csv", ".tsv", ".txt"):
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp950", "big5"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            sys.exit(f"看不懂 {path.name} 的文字編碼，請另存成 UTF-8 CSV")
        dialect = csv.excel_tab if suffix == ".tsv" or ("\t" in text.splitlines()[0] if text else False) else csv.excel
        rows = [[c.strip() for c in r] for r in csv.reader(text.splitlines(), dialect)]
    else:
        sys.exit(f"不支援的檔案格式：{suffix}（請用 .csv 或 .xlsx）")
    # 去掉整列空白
    return [r for r in rows if any(c for c in r)]


def find_header(rows: list[list[str]], scan: int = 10) -> int:
    """表頭不一定在第一列（上面可能有標題列），找前幾列中對到最多欄位的那一列。"""
    best, best_score = 0, -1
    for i, r in enumerate(rows[:scan]):
        score = len(map_columns(r))
        if score > best_score:
            best, best_score = i, score
    return best


def map_columns(header: list[str]) -> dict[str, int]:
    """把表頭對應到標準欄位，回傳 {欄位: 欄號}。"""
    mapping: dict[str, int] = {}
    used: set[int] = set()
    normed = [_norm(h) for h in header]
    for key, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            a = _norm(alias)
            hit = next((i for i, h in enumerate(normed) if h and a in h and i not in used), None)
            if hit is not None:
                mapping[key] = hit
                used.add(hit)
                break
    return mapping


def _looks_like_url(v: str) -> bool:
    return bool(re.match(r"https?://", v.strip(), re.IGNORECASE))


def guess_missing_columns(rows: list[list[str]], mapping: dict[str, int]) -> dict[str, int]:
    """表頭對不到時，用內容猜：連結欄＝大多是 http 開頭；價格欄＝大多是數字。"""
    body = rows[:50]
    width = max((len(r) for r in body), default=0)
    used = set(mapping.values())

    def ratio(col: int, test) -> float:
        vals = [r[col] for r in body if col < len(r) and r[col]]
        return sum(1 for v in vals if test(v)) / len(vals) if vals else 0.0

    if "link" not in mapping:
        cands = [(ratio(c, _looks_like_url), c) for c in range(width) if c not in used]
        if cands and max(cands)[0] >= 0.6:
            mapping["link"] = max(cands)[1]
            used.add(mapping["link"])
    if "price" not in mapping:
        is_price = lambda v: bool(re.fullmatch(r"[NT$＄\s]*[\d,]+(\.\d+)?(\s*[~\-－～]\s*[\d,]+)?\s*元?", v))
        cands = [(ratio(c, is_price), c) for c in range(width) if c not in used]
        if cands and max(cands)[0] >= 0.6:
            mapping["price"] = max(cands)[1]
            used.add(mapping["price"])
    if "name" not in mapping:
        # 平均字數最長的文字欄
        def avg_len(c):
            vals = [r[c] for r in body if c < len(r) and r[c] and not _looks_like_url(r[c])]
            return sum(len(v) for v in vals) / len(vals) if vals else 0
        cands = [(avg_len(c), c) for c in range(width) if c not in used]
        if cands and max(cands)[0] > 0:
            mapping["name"] = max(cands)[1]
    return mapping


def _split_list(v: str) -> list[str]:
    return [p.strip(" ・•-*✅") for p in re.split(r"[\n；;|/、，,]+", v) if p.strip(" ・•-*✅")]


def load_products(path: Path, overrides: dict[str, str] | None = None) -> tuple[list[Product], dict[str, str]]:
    """讀商品清單。overrides 可手動指定欄位，例如 {"link": "我的短網址"}。
    回傳 (商品列表, 實際使用的欄位對應 {欄位: 表頭文字})。"""
    rows = read_rows(path)
    if not rows:
        sys.exit(f"{path.name} 是空的")
    h = find_header(rows)
    header, body = rows[h], rows[h + 1:]
    mapping = map_columns(header)
    # 表頭完全對不到，且第一列看起來像資料（有網址或純數字）→ 沒有表頭
    if not mapping and any(_looks_like_url(c) or re.fullmatch(r"[\d,.$]+", c) for c in rows[0]):
        header, body = [f"第{i + 1}欄" for i in range(len(rows[0]))], rows
        h = -1
    for key, col_name in (overrides or {}).items():
        if col_name in header:
            mapping[key] = header.index(col_name)
        else:
            sys.exit(f"找不到欄位「{col_name}」。表頭有：{'、'.join(header)}")
    mapping = guess_missing_columns(body, mapping)
    if "name" not in mapping:
        sys.exit(f"找不到商品名稱欄。表頭有：{'、'.join(header)}\n可用 --name-col 指定")

    def get(r, key):
        c = mapping.get(key)
        return r[c].strip() if c is not None and c < len(r) else ""

    products = []
    for i, r in enumerate(body):
        name = get(r, "name")
        if not name:
            continue
        products.append(Product(
            name=name,
            price=get(r, "price"),
            link=get(r, "link"),
            pain=get(r, "pain"),
            features=_split_list(get(r, "features")),
            category=get(r, "category"),
            hashtags=[t if t.startswith("#") else f"#{t}" for t in re.split(r"[\s,，、]+", get(r, "hashtags")) if t.strip("#")],
            row=h + 2 + i,
        ))
    used = {k: header[c] if c < len(header) else f"第{c + 1}欄" for k, c in mapping.items()}
    return products, used




# ---------------------------------------------------------------------------
# 產生腳本
# ---------------------------------------------------------------------------
CTAS = [
    "想看價格，點左下角小橘袋",
    "有需要的話，左下角小橘袋就有",
    "不用找，左下角小橘袋直接看",
]
INTROS = [
    "後來我改用這個",
    "直到我找到這個",
    "這個真的幫了大忙",
]

# 拍攝守則：會印在 scripts.md 最上面
SHOOTING_RULES = [
    "全部自己拍實品，不要用抖音、小紅書、YouTube 等其他平台的影片或截圖",
    "畫面不能有其他平台的浮水印、Logo、帳號或介面",
    "影片和說明文字都不放網址、QR code、LINE／IG 等聯絡方式",
    "小橘袋只掛「影片裡真的有出現、有示範」的商品（同款不同色可以）",
    "不要買自己小橘袋裡的商品，也不要用「按讚送」「留言抽」換互動",
    "同一個帳號不要在同一天大量發片；多帳號請用 --variant 產生不同版本，不要發一模一樣的影片",
    "音樂用蝦皮 App 內建的音樂，不要用來路不明的流行歌",
]

SHOT_SECONDS = 3


def _first_clause(text: str, limit: int = 18) -> str:
    """字幕／封面用：整句夠短就整句，太長才取第一個逗號前。"""
    whole = text.strip().rstrip("？?！!。")
    if len(whole) <= limit:
        return whole
    c = re.split(r"[，,。！!？?]", text)[0].strip()
    return c if len(c) <= limit else c[:limit] + "…"


def pick_template(p: Product) -> dict:
    hay = f"{p.category} {p.name}"
    for t in TEMPLATES:
        if any(k in hay for k in t["keys"]):
            return t
    return DEFAULT_TEMPLATE


def _stable_index(seed: str, n: int, variant: int = 0) -> int:
    """同一個商品＋同一個版本號，每次都選同一句；不同商品、不同版本會分散到不同句子。"""
    return (int(hashlib.md5(seed.encode("utf-8")).hexdigest(), 16) + variant) % n


def format_price(price: str) -> str:
    p = price.strip()
    if not p:
        return ""
    p = re.sub(r"^(NT\$|NT|\$|＄)\s*", "", p, flags=re.IGNORECASE).replace("元", "").strip()
    try:
        num = float(p.replace(",", ""))
        p = f"{num:,.0f}" if num == int(num) else f"{num:,.2f}"
    except ValueError:
        pass
    return f"💰 約 ${p}（價格以蝦皮頁面為準）"


def short_name(name: str, limit: int = 30) -> str:
    """蝦皮商品名常塞滿關鍵字，腳本裡只留前面一段。"""
    n = re.sub(r"[【\[［].*?[】\]］]", "", name).strip() or name
    n = re.sub(r"\s+", " ", n)
    return n if len(n) <= limit else n[:limit].rstrip() + "…"


def build_script(p: Product, variant: int = 0) -> tuple[str, list[Shot], str]:
    """回傳 (封面字, 分鏡, 說明文字)。"""
    t = pick_template(p)
    hook = p.pain or t["hooks"][_stable_index(p.name, len(t["hooks"]), variant)]
    feats = list(p.features[:3] or t["features"])
    if variant and len(feats) > 1:  # 不同版本換一下重點順序
        k = variant % len(feats)
        feats = feats[k:] + feats[:k]
    intro = INTROS[_stable_index(p.name + "intro", len(INTROS), variant)]
    cta = CTAS[_stable_index(p.name + "cta", len(CTAS), variant)]

    shots: list[Shot] = []
    sec = 0

    def add(visual, voice, caption, length=SHOT_SECONDS):
        nonlocal sec
        shots.append(Shot(f"{sec}-{sec + length}秒", visual, voice, caption))
        sec += length

    add("痛點情境：拍出這個麻煩的真實樣子（家裡、毛孩、手部特寫）", hook, _first_clause(hook))
    add("拿出實品，鏡頭從包裝帶到商品全貌", f"{intro}，{short_name(p.name, 16)}", "改用這個👇")
    for f in feats:
        add(f"實際示範：{f}（商品要清楚入鏡）", f, _first_clause(f))
    add("商品全貌＋手指向左下角小橘袋", cta, "👇 左下角小橘袋")

    cover = _first_clause(hook, 16)

    tags: list[str] = []
    for tag in BASE_TAGS + t["tags"] + p.hashtags:
        if tag not in tags:
            tags.append(tag)
    desc_lines = [hook, "", short_name(p.name, 40)]
    price = format_price(p.price)
    if price:
        desc_lines.append(price)
    desc_lines.append("")
    desc_lines += [f"✅ {f}" for f in feats]
    desc_lines += ["", DISCLOSURE, "", " ".join(tags[:6])]
    return cover, shots, "\n".join(desc_lines)


def check_banned(text: str, where: str) -> list[Warning_]:
    found = []
    for rx, cat, why in _COMPILED_RULES:
        for m in rx.finditer(text or ""):
            found.append(Warning_(m.group(0), cat, why, where))
    return found


SHOPEE_LINK = re.compile(r"https?://([a-z0-9-]+\.)*(shopee\.tw|shope\.ee|shp\.ee)(/|$)", re.IGNORECASE)


def check_link(link: str) -> list[str]:
    """連結只是給你掛小橘袋時對照用，不會出現在影片或說明文字裡。"""
    if not link:
        return []
    if not _looks_like_url(link):
        return [f"連結格式怪怪的：{link}"]
    if not SHOPEE_LINK.match(link):
        return [f"不是蝦皮網域，請確認是蝦皮商品：{link}"]
    return []


def generate(products: list[Product], variant: int = 0) -> list[VideoScript]:
    scripts = []
    for p in products:
        cover, shots, desc = build_script(p, variant)
        vs = VideoScript(p, cover, shots, desc, [], [])
        # 使用者自己填的欄位
        vs.warnings += check_banned(p.pain, "痛點") + [w for f in p.features for w in check_banned(f, "重點")]
        # 整份腳本（含模板文字）再掃一次，商品名另外標示
        seen = {w.word for w in vs.warnings}
        name_hits = check_banned(short_name(p.name, 40), "商品名")
        for w in name_hits:
            if w.word not in seen:
                vs.warnings.append(w)
                seen.add(w.word)
        for w in check_banned(vs.all_text(), "腳本"):
            if w.word not in seen:
                vs.warnings.append(w)
                seen.add(w.word)
        m = PROHIBITED_PRODUCTS.search(p.name)
        if m:
            vs.problems.append(f"疑似蝦皮影音禁止的商品類型（{m.group(0)}），不要拍")
        vs.problems += check_link(p.link)
        if DISCLOSURE not in desc:
            vs.problems.append("缺分潤揭露")
        scripts.append(vs)
    return scripts


# ---------------------------------------------------------------------------
# 輸出
# ---------------------------------------------------------------------------
def _md_cell(s: str) -> str:
    return s.replace("|", "｜").replace("\n", " ")


def write_outputs(scripts: list[VideoScript], out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md = out_dir / "scripts.md"
    rep = out_dir / "report.csv"

    lines = ["# 蝦皮短影音腳本", "", "## 拍攝前必看（蝦皮影音社群守則）", ""]
    lines += [f"- {r}" for r in SHOOTING_RULES]
    for i, vs in enumerate(scripts, 1):
        p = vs.product
        flag = "　⚠️ 有提醒，見下方" if vs.warnings or vs.problems else ""
        lines += ["", "---", "", f"## {i}. {short_name(p.name, 40)}{flag}", "",
                  f"- 表格第 {p.row} 列",
                  f"- 封面大字：**{vs.cover}**",
                  f"- 長度：約 {len(vs.shots) * SHOT_SECONDS} 秒"]
        if p.link:
            lines.append(f"- 掛小橘袋對照用連結（不要放進影片或說明）：{p.link}")
        lines += ["", "| 時間 | 畫面 | 口白 | 字幕 |", "|---|---|---|---|"]
        lines += [f"| {s.time} | {_md_cell(s.visual)} | {_md_cell(s.voice)} | {_md_cell(s.caption)} |"
                  for s in vs.shots]
        lines += ["", "**影片說明文字（直接複製）**", "", "```", vs.description, "```"]
        if vs.warnings or vs.problems:
            lines += ["", "**⚠️ 要修改**", ""]
            lines += [f"- 「{w.word}」在{w.where}：{w.category}，{w.reason}" for w in vs.warnings]
            lines += [f"- {x}" for x in vs.problems]
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with rep.open("w", encoding="utf-8-sig", newline="") as f:  # utf-8-sig 讓 Excel 正常顯示中文
        w = csv.writer(f)
        w.writerow(["編號", "表格列", "商品名", "狀態", "禁用詞", "資料問題", "封面大字", "口白全文", "說明文字", "商品連結"])
        for i, vs in enumerate(scripts, 1):
            status = "要修改" if vs.warnings or vs.problems else "OK"
            words = "；".join(f"{x.word}（{x.where}／{x.category}：{x.reason}）" for x in vs.warnings)
            voice = " ".join(s.voice for s in vs.shots)
            w.writerow([i, vs.product.row, vs.product.name, status, words, "；".join(vs.problems),
                        vs.cover, voice, vs.description, vs.product.link])
    return {"scripts": md, "report": rep}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="蝦皮短影音腳本產生器：商品表 → 每件一份分鏡腳本＋說明文字＋禁用詞檢查")
    ap.add_argument("input", type=Path, help="商品清單 .csv 或 .xlsx")
    ap.add_argument("-o", "--out", type=Path, default=Path("output"), help="輸出資料夾（預設 output/）")
    ap.add_argument("--variant", type=int, default=0,
                    help="版本號（0、1、2…）。多帳號拍同一批商品時，每個帳號用不同版本號，開場和順序會不同")
    ap.add_argument("--name-col", help="手動指定商品名稱欄的表頭文字")
    ap.add_argument("--price-col", help="手動指定價格欄的表頭文字")
    ap.add_argument("--link-col", help="手動指定商品連結欄的表頭文字")
    args = ap.parse_args(argv)

    if not args.input.exists():
        print(f"找不到檔案：{args.input}", file=sys.stderr)
        return 1
    overrides = {k: v for k, v in (("name", args.name_col), ("price", args.price_col),
                                   ("link", args.link_col)) if v}
    products, used = load_products(args.input, overrides)
    if not products:
        print("表格裡沒有商品資料", file=sys.stderr)
        return 1
    print("欄位對應：" + "、".join(f"{k}←「{v}」" for k, v in used.items()))
    scripts = generate(products, args.variant)
    paths = write_outputs(scripts, args.out)
    flagged = sum(1 for s in scripts if s.warnings or s.problems)
    print(f"完成：{len(scripts)} 份腳本，{flagged} 份需要修改")
    print(f"  腳本：{paths['scripts']}")
    print(f"  檢查報告：{paths['report']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
