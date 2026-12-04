"""APP 內週報：分潤、短影音數、有售出的短影音、售出商品。

資料來源：使用者從「蝦皮分潤後台」匯出的訂單／轉換報表（CSV 或 Excel），在手機上傳到 APP。
不爬蝦皮。欄位名稱用關鍵字比對，蝦皮改欄名也大多對得到。
每週一～週日算一週；週日 17:00 之後打開，預設看「這一週」，之前看「上一週」。
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import TOOL_DIR  # noqa: F401
import video_script as vs

ALIASES = {
    "order": ["訂單編號", "訂單號碼", "訂單id", "orderid", "order"],
    "time": ["下單時間", "訂單時間", "結帳時間", "購買時間", "成立時間", "完成時間", "日期", "時間", "date", "time"],
    "product": ["商品名稱", "商品名", "品名", "itemname", "productname", "商品"],
    "qty": ["數量", "件數", "qty", "quantity"],
    "amount": ["購買金額", "訂單金額", "商品金額", "銷售金額", "成交金額", "金額", "amount", "price"],
    "commission": ["淨佣金", "預估佣金", "推廣者佣金", "佣金", "分潤金額", "分潤", "commission"],
    "channel": ["推廣管道", "渠道", "管道", "內容類型", "推廣類型", "來源", "channel", "subid", "sub_id"],
    "status": ["訂單狀態", "狀態", "status"],
}
_BAD_STATUS = re.compile(r"取消|無效|退貨|退款|未完成付款|cancel|invalid", re.IGNORECASE)
_VIDEO_CHANNEL = re.compile(r"短影音|影音|video", re.IGNORECASE)


@dataclass
class Order:
    order: str
    when: dt.date | None
    product: str
    qty: float
    amount: float
    commission: float
    channel: str
    status: str


@dataclass
class WeekReport:
    start: dt.date
    end: dt.date
    commission: float = 0.0
    video_commission: float | None = None
    orders: int = 0
    produced: int = 0
    published: int = 0
    videos_with_sales: list[dict] = field(default_factory=list)
    products_sold: list[dict] = field(default_factory=list)
    has_report: bool = False
    notes: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {"start": self.start.isoformat(), "end": self.end.isoformat(),
                "commission": round(self.commission, 2),
                "video_commission": None if self.video_commission is None else round(self.video_commission, 2),
                "orders": self.orders, "produced": self.produced, "published": self.published,
                "videos_with_sales": self.videos_with_sales, "products_sold": self.products_sold,
                "has_report": self.has_report, "notes": self.notes, "final": is_final(self.start)}


def _num(v) -> float:
    m = re.search(r"-?\d+(\.\d+)?", str(v or "").replace(",", ""))
    return float(m.group(0)) if m else 0.0


def _date(v) -> dt.date | None:
    s = str(v or "").strip()
    m = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    try:  # Excel 日期序號
        f = float(s)
        if 30000 < f < 80000:
            return dt.date(1899, 12, 30) + dt.timedelta(days=int(f))
    except ValueError:
        pass
    return None


def read_orders(path: Path) -> tuple[list[Order], dict[str, str]]:
    rows = vs.read_rows(path)
    if not rows:
        return [], {}
    # 找表頭：前 10 列中對到最多欄位的那列
    best, best_n = 0, -1
    for i, r in enumerate(rows[:10]):
        n = len(_map(r))
        if n > best_n:
            best, best_n = i, n
    header = rows[best]
    cols = _map(header)
    out = []
    g = lambda r, k: r[cols[k]] if k in cols and cols[k] < len(r) else ""  # noqa: E731
    for r in rows[best + 1:]:
        if not any(r):
            continue
        out.append(Order(order=g(r, "order"), when=_date(g(r, "time")), product=g(r, "product"),
                         qty=_num(g(r, "qty")) or 1, amount=_num(g(r, "amount")),
                         commission=_num(g(r, "commission")), channel=g(r, "channel"), status=g(r, "status")))
    return out, {k: header[c] for k, c in cols.items()}


def _map(header: list[str]) -> dict[str, int]:
    normed = [vs._norm(h) for h in header]
    cols: dict[str, int] = {}
    for key, aliases in ALIASES.items():
        for a in aliases:
            na = vs._norm(a)
            hit = next((i for i, h in enumerate(normed) if h and na in h and i not in cols.values()), None)
            if hit is not None:
                cols[key] = hit
                break
    return cols


def default_week(now: dt.datetime | None = None) -> dt.date:
    """預設看「這一週」（週一）。週日 17:00 之後這週就算結算完成。"""
    now = now or dt.datetime.now()
    return now.date() - dt.timedelta(days=now.weekday())


def is_final(monday: dt.date, now: dt.datetime | None = None) -> bool:
    now = now or dt.datetime.now()
    close = dt.datetime.combine(monday + dt.timedelta(days=6), dt.time(17, 0))
    return now >= close


def _same_product(a: str, b: str) -> bool:
    na, nb = vs.short_name(a, 40), vs.short_name(b, 40)
    if not na or not nb:
        return False
    if na[:12] in nb or nb[:12] in na:
        return True
    return difflib.SequenceMatcher(None, na, nb).ratio() >= 0.6


def build(week_monday: dt.date, report_files: list[Path], library: Path) -> WeekReport:
    start, end = week_monday, week_monday + dt.timedelta(days=6)
    rep = WeekReport(start, end)
    infos = []
    for p in library.glob("帳號*/*/*/資訊.json"):
        try:
            infos.append(json.loads(p.read_text(encoding="utf-8")) | {"_folder": p.parent})
        except Exception:  # noqa: BLE001
            continue
    in_week = lambda d: d is not None and start <= d <= end  # noqa: E731
    for info in infos:
        if in_week(_date(info.get("日期"))):
            rep.produced += 1
        if info.get("發佈狀態") == "已發佈" and in_week(_date(info.get("發佈日期") or info.get("日期"))):
            rep.published += 1

    orders: list[Order] = []
    seen_orders: set[tuple] = set()
    for f in report_files:
        try:
            os_, cols = read_orders(f)
        except SystemExit:
            rep.notes.append(f"{f.name} 讀不到")
            continue
        if "commission" not in cols:
            rep.notes.append(f"{f.name} 找不到佣金欄")
        for o in os_:
            key = (o.order, o.product, o.amount)
            if o.order and key in seen_orders:
                continue  # 同一份報表上傳兩次不重複算
            seen_orders.add(key)
            orders.append(o)
    rep.has_report = bool(report_files)
    week_orders = [o for o in orders if in_week(o.when) and not _BAD_STATUS.search(o.status or "")]
    no_date = sum(1 for o in orders if o.when is None)
    if no_date:
        rep.notes.append(f"有 {no_date} 筆訂單沒有日期，沒算進週報")
    rep.orders = len({o.order or id(o) for o in week_orders})
    rep.commission = sum(o.commission for o in week_orders)
    if any(o.channel for o in week_orders):
        rep.video_commission = sum(o.commission for o in week_orders if _VIDEO_CHANNEL.search(o.channel or ""))

    # 售出商品
    agg: dict[str, dict] = {}
    for o in week_orders:
        k = vs.short_name(o.product, 40) or "（沒有商品名）"
        a = agg.setdefault(k, {"name": k, "qty": 0, "amount": 0.0, "commission": 0.0, "orders": 0})
        a["qty"] += o.qty
        a["amount"] += o.amount
        a["commission"] += o.commission
        a["orders"] += 1
    rep.products_sold = sorted(({**v, "amount": round(v["amount"]), "commission": round(v["commission"], 2)}
                                for v in agg.values()), key=lambda x: (-x["commission"], -x["qty"]))

    # 有售出的短影音：影片商品名對得到這週的訂單
    vids = []
    for info in infos:
        if info.get("發佈狀態") != "已發佈":
            continue
        name = info.get("商品名", "")
        hits = [o for o in week_orders if _same_product(name, o.product)]
        if hits:
            vids.append({"name": vs.short_name(name, 30), "account": info.get("帳號"), "date": info.get("日期"),
                         "qty": sum(o.qty for o in hits), "commission": round(sum(o.commission for o in hits), 2),
                         "folder": str(Path(info["_folder"]).relative_to(library).as_posix())})
    rep.videos_with_sales = sorted(vids, key=lambda x: -x["commission"])
    if not report_files:
        rep.notes.append("還沒上傳分潤報表：分潤和售出資料要到蝦皮分潤後台匯出報表後上傳")
    return rep
