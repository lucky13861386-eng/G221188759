"""讀商品表＋選品篩選（每件獲利、敏感類別、禁用品牌、蝦皮影音禁售品）。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import TOOL_DIR  # noqa: F401  (確保 video_script 可匯入)
import video_script as vs

# 每件獲利門檻：2026-12-04 使用者決定「先衝流量」，預設不篩（0）；之後要衝分潤再設 50
MIN_PROFIT = 0

# 使用者交代要避開的類別（2026-12-04）：美妝、口罩、減肥、醫療、藥品、除蟲、環境用藥
SENSITIVE = re.compile(
    r"美妝|化妝|彩妝|保養品|面膜|口紅|唇膏|粉底|眼影|睫毛|卸妝|乳液|精華液|防曬|香水|"
    r"口罩|"
    r"減肥|瘦身|減重|燃脂|纖體|代餐|塑身|"
    r"醫療|醫用|藥|保健食品|益生菌|葉黃素|膠原蛋白|"
    r"除蟲|殺蟲|驅蟲|除蚤|驅蚤|防蚊|驅蚊|蚊香|蟑螂|螞蟻藥|滅鼠|老鼠藥|環境用藥|消毒"
)

EXTRA_ALIASES = {
    "profit": ["每件獲利", "預估獲利", "獲利", "佣金金額", "佣金", "分潤金額", "commission", "profit"],
    "images": ["圖片", "照片", "image", "photo", "img"],
    "pid": ["編號", "序號", "id"],
}
_SKIP_FOR_EXTRA = re.compile(r"連結|網址|link|url|比例|率|%", re.IGNORECASE)


@dataclass
class Item:
    pid: str                 # 例如 r3（表格第 3 列）或使用者的編號
    product: vs.Product
    profit: float | None = None
    images: list[str] = field(default_factory=list)   # 檔名或網址（表格內）
    excluded: list[str] = field(default_factory=list)  # 不做的原因
    notes: list[str] = field(default_factory=list)     # 提醒

    @property
    def ok(self) -> bool:
        return not self.excluded

    def to_json(self) -> dict:
        p = self.product
        return {"pid": self.pid, "name": p.name, "short": vs.short_name(p.name, 30), "price": p.price,
                "profit": self.profit, "link": p.link, "row": p.row, "excluded": self.excluded,
                "notes": self.notes, "ok": self.ok}


def _num(v: str) -> float | None:
    m = re.search(r"\d[\d,]*(\.\d+)?", v or "")
    return float(m.group(0).replace(",", "")) if m else None


def load_brand_blocklist(path: Path | None) -> list[str]:
    if not path or not path.exists():
        return []
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def load_items(table: Path, blocked_brands: list[str] | None = None,
               min_profit: float = MIN_PROFIT) -> list[Item]:
    products, used = vs.load_products(table)
    rows = vs.read_rows(table)
    h = vs.find_header(rows)
    header = rows[h]
    # 價格欄可能是 video_script 用「內容是數字」猜的，會誤抓到獲利欄，所以只排除名稱／連結欄
    used_headers = {used[k] for k in ("name", "link") if k in used}
    normed = [vs._norm(x) for x in header]
    cols: dict[str, int] = {}
    for key, aliases in EXTRA_ALIASES.items():
        for a in aliases:
            hit = next((i for i, x in enumerate(normed)
                        if x and vs._norm(a) in x and header[i] not in used_headers
                        and i not in cols.values() and not _SKIP_FOR_EXTRA.search(header[i])), None)
            if hit is not None:
                cols[key] = hit
                break

    price_is_profit = "profit" in cols and used.get("price") == header[cols["profit"]]
    items: list[Item] = []
    seen: set[str] = set()
    for p in products:
        r = rows[p.row - 1] if 0 < p.row <= len(rows) else []
        get = lambda k: r[cols[k]].strip() if k in cols and cols[k] < len(r) else ""  # noqa: E731
        pid = re.sub(r"[^\w-]", "", get("pid")) or f"r{p.row}"
        if pid in seen:
            pid = f"{pid}-r{p.row}"
        seen.add(pid)
        if price_is_profit:
            p.price = ""  # 沒有售價欄；別把獲利當售價寫進說明
        it = Item(pid=pid, product=p, profit=_num(get("profit")),
                  images=[x.strip() for x in re.split(r"[\n;；,，|]+", get("images")) if x.strip()])
        screen(it, blocked_brands or [], min_profit, has_profit_col="profit" in cols)
        items.append(it)
    return items


def screen(it: Item, blocked_brands: list[str], min_profit: float, has_profit_col: bool) -> None:
    name = f"{it.product.category} {it.product.name}"
    m = SENSITIVE.search(name)
    if m:
        it.excluded.append(f"敏感類別（{m.group(0)}），依規定不做")
    m = vs.PROHIBITED_PRODUCTS.search(it.product.name)
    if m:
        it.excluded.append(f"蝦皮影音禁止的商品（{m.group(0)}）")
    low = name.lower()
    for b in blocked_brands:
        if b.lower() in low:
            it.excluded.append(f"禁用品牌（{b}）")
            break
    if min_profit > 0:
        if not has_profit_col:
            it.notes.append(f"表格沒有「每件獲利」欄，無法篩 NT${min_profit:g}")
        elif it.profit is None:
            it.notes.append("沒填每件獲利")
        elif it.profit < min_profit:
            it.excluded.append(f"每件獲利 NT${it.profit:g}，未達 NT${min_profit:g}")
    for problem in vs.check_link(it.product.link):
        it.notes.append(problem)
    if not it.product.link:
        it.notes.append("沒有分潤連結，掛小橘袋時要自己找商品")
