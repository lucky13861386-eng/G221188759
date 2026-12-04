"""自動選品排序。

衝流量（預設）：近期銷量高 → 評分 4.8 以上 → 價格在衝動購買帶 → 有照片可用（畫面好表現）。
衝分潤：每件預估獲利（售價 × 分潤率，或表格的每件獲利）高的排前面，可設最低門檻。
兩種模式都先擋掉守門規則不過的商品，以及 7 天內做過的商品。
"""
from __future__ import annotations

import math

from .products import Item


def traffic_score(it: Item, sweet=(99, 699), has_photo: bool = False) -> float:
    s = 0.0
    if it.sales:
        s += math.log10(it.sales + 1) * 2.0          # 1 萬銷量 ≈ 8 分
    if it.rating:
        s += 2.0 if it.rating >= 4.8 else (1.0 if it.rating >= 4.5 else -1.0)
    price = it.price_num
    if price is not None:
        lo, hi = sweet
        if lo <= price <= hi:
            s += 2.0
        elif price < lo:
            s += 1.0
        else:
            s -= min(2.0, (price - hi) / hi)
    if has_photo:
        s += 1.5
    return s


def profit_score(it: Item, has_photo: bool = False) -> float:
    ep = it.est_profit
    s = math.log10(ep + 1) * 4.0 if ep else 0.0
    if it.sales:
        s += math.log10(it.sales + 1) * 0.5
    if has_photo:
        s += 1.0
    return s


def rank(items: list[Item], mode: str = "traffic", min_profit: float = 0, sweet=(99, 699),
         photo_count=lambda it: 0) -> list[Item]:
    out = []
    for it in items:
        if not it.ok:
            continue
        has = photo_count(it) > 0 or bool(it.images)
        if mode == "profit":
            ep = it.est_profit
            if min_profit and (ep is None or ep < min_profit):
                continue
            it.score = profit_score(it, has)
        else:
            it.score = traffic_score(it, sweet, has)
        out.append(it)
    out.sort(key=lambda i: (-i.score, i.product.row))
    return out


def pick_today(items: list[Item], n: int, mode: str, min_profit: float, sweet, photo_count,
               blocked_pids: set[str] | None = None) -> list[Item]:
    """挑今天要做的 n 件：只挑有照片（或有圖片網址）的，跳過已被守門擋下的。"""
    ranked = rank(items, mode, min_profit, sweet, photo_count)
    picked = []
    for it in ranked:
        if blocked_pids and it.pid in blocked_pids:
            continue
        if photo_count(it) == 0 and not it.images:
            continue
        picked.append(it)
        if len(picked) >= n:
            break
    return picked
