"""防取消資格守門：所有規則集中在 compliance_rules.json，三個關卡都要過。

  關卡 1 check_item   ：產生影片前，看商品本身（品類、禁推、無分潤、品牌、同商品冷卻、每日上限、每支商品數）
  關卡 2 check_script ：合成前，看口白／字幕／說明文字（療效、外部導流、假冒官方、抽獎、假評論、重複內容）
  關卡 3 check_share  ：分享到蝦皮前，再檢查一次成品＋確認會開 AI 標記

block＝擋下並說明原因；warn＝提醒但可以做。
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import TOOL_DIR
import video_script as vs

RULES_PATH = TOOL_DIR / "compliance_rules.json"
BRANDS_PATH = TOOL_DIR / "blocked_brands.txt"
HARD_SCRIPT_CATEGORIES = ("療效", "外部導流", "灌互動")


@dataclass
class Verdict:
    blocks: list[str] = field(default_factory=list)
    warns: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blocks

    def merge(self, other: "Verdict") -> "Verdict":
        self.blocks += [b for b in other.blocks if b not in self.blocks]
        self.warns += [w for w in other.warns if w not in self.warns]
        return self

    def to_json(self) -> dict:
        return {"ok": self.ok, "blocks": self.blocks, "warns": self.warns}


def load_rules(path: Path | None = None) -> dict:
    rules = json.loads((path or RULES_PATH).read_text(encoding="utf-8"))
    for group in ("product_rules", "text_rules"):
        for r in rules.get(group, []):
            r["_rx"] = re.compile(r["pattern"], re.IGNORECASE)
    return rules


def load_brands(path: Path | None = None) -> list[str]:
    p = path or BRANDS_PATH
    if not p.exists():
        return []
    return [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def _days_ago(date: str, today: dt.date) -> int | None:
    try:
        return (today - dt.date.fromisoformat(date)).days
    except (TypeError, ValueError):
        return None


class Guard:
    def __init__(self, library: Path | None = None, rules: dict | None = None, brands: list[str] | None = None):
        self.library = library
        self.rules = rules or load_rules()
        self.brands = load_brands() if brands is None else brands
        self.limits = self.rules.get("limits", {})

    # ------------------------------------------------------------------ 歷史
    def history(self) -> list[dict]:
        """影片庫裡所有影片的資訊（給冷卻、重複、每日上限用）。"""
        if not self.library or not self.library.exists():
            return []
        out = []
        for p in self.library.glob("帳號*/*/*/資訊.json"):
            try:
                info = json.loads(p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            info["_folder"] = p.parent
            out.append(info)
        return out

    # ------------------------------------------------------------------ 關卡 1
    def check_product_text(self, name: str, category: str = "", brand: str = "") -> Verdict:
        v = Verdict()
        hay = f"{category} {name}"
        for r in self.rules.get("product_rules", []):
            m = r["_rx"].search(hay)
            if m:
                msg = f"{r['reason']}（{m.group(0)}；{r['source']}）"
                (v.blocks if r["level"] == "block" else v.warns).append(msg)
        b = self.brand_hit(name, brand)
        if b:
            v.blocks.append(f"禁用品牌（{b}）")
        return v

    def brand_hit(self, name: str, brand: str = "") -> str | None:
        """有品牌／店名欄就只比那一欄；沒有才比商品名。
        OUTLET、focus、LUMI 這類常見英文字在商品名裡要「整個單字」對到才算，避免誤擋。"""
        common = {c.lower() for c in self.rules.get("brand_common_words", [])}
        for b in self.brands:
            bl = b.lower()
            if brand:
                if bl in brand.lower():
                    return b
                continue
            if bl in common:
                if re.search(rf"(?<![a-z]){re.escape(bl)}(?![a-z])", name.lower()):
                    return b
            elif bl in name.lower():
                return b
        return None

    def check_item(self, name: str, category: str = "", link: str = "", account: int = 1,
                   products_in_video: int = 1, profit: float | None = None, has_profit_col: bool = False,
                   today: dt.date | None = None, history: list[dict] | None = None) -> Verdict:
        today = today or dt.date.today()
        v = self.check_product_text(name, category)
        lim = self.limits
        if products_in_video > lim.get("max_products_per_video", 6):
            v.blocks.append(f"一支影片最多掛 {lim.get('max_products_per_video', 6)} 件商品（B5）")
        mp = lim.get("min_profit", 0) or 0
        if mp > 0:
            if not has_profit_col:
                v.warns.append(f"表格沒有「每件獲利」欄，無法篩 NT${mp:g}")
            elif profit is not None and profit < mp:
                v.blocks.append(f"每件獲利 NT${profit:g}，未達 NT${mp:g}")
        hist = self.history() if history is None else history
        key = (link or "").strip() or name.strip()
        cd = lim.get("same_product_cooldown_days", 7)
        today_count = 0
        for h in hist:
            if int(h.get("帳號", 0)) != account:
                continue
            ago = _days_ago(h.get("日期", ""), today)
            if ago == 0:
                today_count += 1
            hkey = (h.get("分潤連結（掛小橘袋用，不要貼進說明）") or "").strip() or (h.get("商品名") or "").strip()
            if hkey == key and ago is not None and 0 < ago < cd:
                v.blocks.append(f"同一件商品 {ago} 天前做過，{cd} 天內不重做（避免重複內容，B2 第 7.1 條）")
        cap = lim.get("daily_per_account", 50)
        if today_count >= cap:
            v.blocks.append(f"帳號{account} 今天已滿 {cap} 支")
        elif today_count >= lim.get("daily_soft_warn", 10 ** 9):
            v.warns.append(f"帳號{account} 今天已做 {today_count} 支；同一天大量發片可能被當成洗版（B2 第 7.1 條），建議分散時段發佈")
        return v

    # ------------------------------------------------------------------ 關卡 2
    def check_text(self, text: str, where: str = "文案") -> Verdict:
        v = Verdict()
        for w in vs.check_banned(text, where):
            msg = f"{where}有「{w.word}」：{w.category}，{w.reason}"
            (v.blocks if w.category in HARD_SCRIPT_CATEGORIES else v.warns).append(msg)
        for r in self.rules.get("text_rules", []):
            m = r["_rx"].search(text or "")
            if m:
                msg = f"{where}有「{m.group(0)}」：{r['reason']}（{r['source']}）"
                (v.blocks if r["level"] == "block" else v.warns).append(msg)
        return v

    def check_script(self, voice_lines: list[str], description: str, on_screen: list[str],
                     account: int = 1, product_key: str = "", today: dt.date | None = None,
                     history: list[dict] | None = None) -> Verdict:
        today = today or dt.date.today()
        v = Verdict()
        v.merge(self.check_text("\n".join(voice_lines), "口白"))
        v.merge(self.check_text("\n".join(on_screen), "畫面文字"))
        v.merge(self.check_text(description, "說明文字"))
        # 重複內容：跟最近做過的影片比口白，太像就擋（同帳號、跨帳號都比）
        lim = self.limits
        mine = "".join(voice_lines)
        thr = lim.get("duplicate_similarity", 0.85)
        look = lim.get("duplicate_lookback_days", 14)
        hist = self.history() if history is None else history
        for h in hist:
            ago = _days_ago(h.get("日期", ""), today)
            if ago is None or ago > look:
                continue
            other = "".join(h.get("口白", []))
            if not other:
                continue
            if product_key and int(h.get("帳號", 0)) == account and h.get("pid") == product_key and ago == 0:
                continue  # 同一支重做（覆蓋）不算重複
            r = difflib.SequenceMatcher(None, mine, other).ratio()
            if r >= thr:
                v.blocks.append(f"口白和 帳號{h.get('帳號')}「{str(h.get('商品名', ''))[:16]}」({h.get('日期')}) "
                                f"相似度 {r:.0%}，太像會被當重複內容（B2 第 7.1 條）")
                break
        return v

    # ------------------------------------------------------------------ 關卡 3
    def check_share(self, folder: Path, ai_ack: bool) -> Verdict:
        from . import checks  # 延後匯入：OpenCV／OCR 比較重
        v = Verdict()
        req = self.rules.get("share_requirements", {})
        info_p = folder / "資訊.json"
        video = folder / "影片.mp4"
        if not video.exists() or not info_p.exists():
            v.blocks.append("找不到影片檔，請重新產生")
            return v
        info = json.loads(info_p.read_text(encoding="utf-8"))
        if req.get("ai_label_ack", True) and not ai_ack:
            v.blocks.append("請先勾選「我會在蝦皮打開 AI 生成影片標記」（發佈後不能改，B3）")
        v.merge(self.check_product_text(info.get("商品名", "")))
        desc = (folder / "說明文字.txt").read_text(encoding="utf-8") if (folder / "說明文字.txt").exists() else ""
        v.merge(self.check_text(desc, "說明文字"))
        if req.get("recheck_video", True):
            lim = self.limits
            for p in checks.check_output(video, info.get("畫面文字", [])):
                v.blocks.append(p)
            dur = float(info.get("長度秒") or 0)
            if dur and not lim.get("min_seconds", 8) <= dur <= lim.get("max_seconds", 60):
                v.blocks.append(f"長度 {dur:g} 秒不在 {lim.get('min_seconds')}～{lim.get('max_seconds')} 秒內")
        return v
