"""APP 設定（存在 data/settings.json，APP 內可改）。"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from . import TOOL_DIR

DATA_DIR = TOOL_DIR / "data"
PATH = DATA_DIR / "settings.json"
_LOCK = threading.Lock()

DEFAULTS = {
    "mode": "traffic",            # traffic＝衝流量（預設）；profit＝衝分潤
    "min_profit": 0,              # 衝分潤模式的每件獲利門檻（NT$）
    "accounts": [                 # 每個帳號＝一位真人本人（蝦皮規定）
        {"id": 1, "name": "帳號 1", "daily": 10, "enabled": True},
    ],
    "auto_daily": False,          # 每天自動挑商品並產生影片
    "auto_time": "08:00",
    "voice": True,
    "music": True,
    "cleanup_published_days": 7,  # 已發佈的影片檔幾天後刪掉（資訊與週報資料保留）；0＝不刪
    "price_sweet_spot": [99, 699],  # 衝流量：衝動購買價格帶
}
MAX_DAILY = 50


def load(path: Path = PATH) -> dict:
    s = json.loads(json.dumps(DEFAULTS))
    if path.exists():
        try:
            s.update(json.loads(path.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
    return normalize(s)


def normalize(s: dict) -> dict:
    s["mode"] = "profit" if s.get("mode") == "profit" else "traffic"
    try:
        s["min_profit"] = max(0.0, float(s.get("min_profit") or 0))
    except (TypeError, ValueError):
        s["min_profit"] = 0.0
    accs = []
    for i, a in enumerate(s.get("accounts") or DEFAULTS["accounts"]):
        try:
            daily = int(a.get("daily", 10))
        except (TypeError, ValueError):
            daily = 10
        accs.append({"id": int(a.get("id", i + 1)), "name": str(a.get("name") or f"帳號 {i + 1}")[:20],
                     "daily": max(1, min(MAX_DAILY, daily)), "enabled": bool(a.get("enabled", True))})
    ids = set()
    s["accounts"] = [a for a in accs if not (a["id"] in ids or ids.add(a["id"]))][:5] or DEFAULTS["accounts"]
    s["auto_daily"] = bool(s.get("auto_daily"))
    t = str(s.get("auto_time") or "08:00")
    s["auto_time"] = t if len(t) == 5 and t[2] == ":" and t[:2].isdigit() and t[3:].isdigit() else "08:00"
    s["voice"], s["music"] = bool(s.get("voice", True)), bool(s.get("music", True))
    try:
        s["cleanup_published_days"] = max(0, int(s.get("cleanup_published_days", 7)))
    except (TypeError, ValueError):
        s["cleanup_published_days"] = 7
    return s


def save(s: dict, path: Path = PATH) -> dict:
    s = normalize(s)
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    return s


def account(s: dict, acc_id: int) -> dict | None:
    return next((a for a in s["accounts"] if a["id"] == acc_id), None)
