"""讀商品表（或手機貼上的商品）＋用守門規則篩選。

資料只來自使用者自己給的檔案或貼上的文字（例如蝦皮分潤後台匯出的報表），不爬蝦皮網站。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import TOOL_DIR  # noqa: F401  (確保 video_script 可匯入)
from . import guard as guard_mod
import video_script as vs

# 每件獲利門檻：2026-12-04 使用者決定「先衝流量」，預設不篩（0）；之後要衝分潤再設 50
MIN_PROFIT = 0

EXTRA_ALIASES = {
    "profit": ["每件獲利", "預估獲利", "獲利", "預估佣金", "佣金金額", "佣金", "分潤金額", "commission", "profit"],
    "rate": ["分潤率", "佣金率", "分潤比例", "佣金比例", "commissionrate", "rate"],
    "sales": ["銷量", "已售出", "已售", "月銷", "銷售量", "sold", "sales"],
    "rating": ["評分", "星等", "評價", "rating"],
    "brand": ["品牌", "店名", "賣場", "商店", "賣家", "shop", "brand"],
    "images": ["圖片", "照片", "主圖", "image", "photo", "img"],
    "pid": ["編號", "序號", "id"],
}
_SKIP = {
    "profit": re.compile(r"連結|網址|link|url|比例|率|%", re.IGNORECASE),
    "rate": re.compile(r"連結|網址|link|url|金額", re.IGNORECASE),
    "sales": re.compile(r"連結|網址|link|url|金額|價", re.IGNORECASE),
    "rating": re.compile(r"連結|網址|link|url|數", re.IGNORECASE),
    "brand": re.compile(r"連結|網址|link|url", re.IGNORECASE),
    "images": re.compile(r"$^"),
    "pid": re.compile(r"商品id|itemid|連結", re.IGNORECASE),
}


@dataclass
class Item:
    pid: str                 # 例如 r3（表格第 3 列）或使用者的編號
    product: vs.Product
    profit: float | None = None
    rate: float | None = None      # 分潤率（%）
    sales: float | None = None
    rating: float | None = None
    brand: str = ""
    images: list[str] = field(default_factory=list)   # 檔名或網址（表格內）
    excluded: list[str] = field(default_factory=list)  # 不做的原因
    notes: list[str] = field(default_factory=list)     # 提醒
    score: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.excluded

    @property
    def price_num(self) -> float | None:
        return _num(self.product.price)

    @property
    def est_profit(self) -> float | None:
        """每件預估獲利：有填就用；沒填就用 售價 × 分潤率。"""
        if self.profit is not None:
            return self.profit
        if self.price_num is not None and self.rate is not None:
            return round(self.price_num * self.rate / 100, 1)
        return None

    def to_json(self) -> dict:
        p = self.product
        return {"pid": self.pid, "name": p.name, "short": vs.short_name(p.name, 30), "price": p.price,
                "profit": self.est_profit, "rate": self.rate, "sales": self.sales, "rating": self.rating,
                "brand": self.brand, "link": p.link, "row": p.row, "excluded": self.excluded,
                "notes": self.notes, "ok": self.ok, "score": round(self.score, 2), "image_urls": len(self.images)}


def _num(v: str | None) -> float | None:
    if not v:
        return None
    s = str(v).replace(",", "")
    m = re.search(r"\d+(\.\d+)?", s)
    if not m:
        return None
    n = float(m.group(0))
    if re.search(r"萬|w\b", s, re.IGNORECASE):
        n *= 10000
    elif re.search(r"千|k\b", s, re.IGNORECASE):
        n *= 1000
    return n


def load_brand_blocklist(path: Path | None) -> list[str]:
    return guard_mod.load_brands(path) if path else []


def _extra_columns(header: list[str], used: dict[str, str]) -> dict[str, int]:
    used_headers = {used[k] for k in ("name", "link") if k in used}
    normed = [vs._norm(x) for x in header]
    cols: dict[str, int] = {}
    for key, aliases in EXTRA_ALIASES.items():
        for a in aliases:
            hit = next((i for i, x in enumerate(normed)
                        if x and vs._norm(a) in x and header[i] not in used_headers
                        and i not in cols.values() and not _SKIP[key].search(header[i])), None)
            if hit is not None:
                cols[key] = hit
                break
    return cols


def load_items(table: Path, blocked_brands: list[str] | None = None,
               min_profit: float = MIN_PROFIT, guard: guard_mod.Guard | None = None) -> list[Item]:
    products, used = vs.load_products(table)
    rows = vs.read_rows(table)
    h = vs.find_header(rows)
    header = rows[h]
    cols = _extra_columns(header, used)
    # 價格欄可能是 video_script 用「內容是數字」猜的，會誤抓到其他數字欄
    numeric_cols = {header[cols[k]] for k in ("profit", "rate", "sales", "rating", "pid") if k in cols}
    price_wrong = used.get("price") in numeric_cols
    items: list[Item] = []
    seen: set[str] = set()
    g = guard or guard_mod.Guard(library=None, brands=blocked_brands if blocked_brands is not None else None)
    for p in products:
        r = rows[p.row - 1] if 0 < p.row <= len(rows) else []
        get = lambda k: r[cols[k]].strip() if k in cols and cols[k] < len(r) else ""  # noqa: E731
        pid = re.sub(r"[^\w-]", "", get("pid")) or f"r{p.row}"
        if pid in seen:
            pid = f"{pid}-r{p.row}"
        seen.add(pid)
        if price_wrong:
            p.price = ""
        rate = _num(get("rate"))
        if rate is not None and rate < 1 and "%" not in get("rate"):
            rate *= 100  # 0.03 → 3%
        it = Item(pid=pid, product=p, profit=_num(get("profit")), rate=rate, sales=_num(get("sales")),
                  rating=_num(get("rating")), brand=get("brand"),
                  images=[x.strip() for x in re.split(r"[\n;；,，|]+", get("images")) if x.strip()])
        screen(it, g, min_profit, has_profit_col=("profit" in cols or "rate" in cols))
        items.append(it)
    return items


def parse_pasted(text: str) -> list[list[str]]:
    """手機貼上的商品（一行一件）：「商品名 價格 連結」順序不拘，用空白或 tab 分隔。回傳表格列（含表頭）。"""
    rows = [["商品名稱", "售價", "分潤連結"]]
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        link = (re.search(r"https?://\S+", ln) or [None])[0] if re.search(r"https?://\S+", ln) else ""
        rest = re.sub(r"https?://\S+", " ", ln)
        price = ""
        m = re.search(r"(?:NT\$|\$|＄)\s*([\d,]+)|(?<![\w.])([\d,]{2,})\s*元", rest)
        if m:
            price = (m.group(1) or m.group(2)).replace(",", "")
            rest = rest.replace(m.group(0), " ")
        name = re.sub(r"\s+", " ", rest).strip(" ,，|\t")
        if name:
            rows.append([name, price, link])
    return rows


def screen(it: Item, g: guard_mod.Guard, min_profit: float, has_profit_col: bool) -> None:
    v = g.check_product_text(it.product.name, it.product.category, it.brand)
    it.excluded += v.blocks
    it.notes += v.warns
    if min_profit > 0:
        ep = it.est_profit
        if not has_profit_col:
            it.notes.append(f"表格沒有「每件獲利／分潤率」欄，無法篩 NT${min_profit:g}")
        elif ep is None:
            it.notes.append("沒填每件獲利")
        elif ep < min_profit:
            it.excluded.append(f"每件獲利約 NT${ep:g}，未達 NT${min_profit:g}")
    for problem in vs.check_link(it.product.link):
        it.notes.append(problem)
    if not it.product.link:
        it.notes.append("沒有分潤連結，掛小橘袋時要自己找商品")
