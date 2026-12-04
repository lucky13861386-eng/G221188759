"""一件商品 → 一支成品影片（腳本 → 檢查素材 → AI 配音 → 配樂 → 合成 → 成品檢查）。"""
from __future__ import annotations

import datetime as dt
import json
import re
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import checks, guard as guard_mod, music, render, tts, variety
from .products import Item
import video_script as vs

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
DAILY_CAP = 50          # 每帳號每天上限（使用者設定）
MIN_SHOT = 2.2          # 每個畫面最短秒數
GAP = 0.30              # 每句口白後停頓
MUSIC_VOL, MUSIC_DUCK = 0.20, 0.08
AI_LABEL_NOTE = ("⚠️ 這支影片用了 AI 配音／AI 腳本，發佈前一定要在蝦皮 App 打開【AI 生成影片標記】"
                 "（發佈後就不能改）。")


@dataclass
class Result:
    pid: str
    name: str
    status: str = "ok"                      # ok / skipped / failed
    reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    folder: Path | None = None
    duration: float = 0.0

    def to_json(self, base: Path | None = None) -> dict:
        rel = lambda p: str(p.relative_to(base)) if base and p else (str(p) if p else None)  # noqa: E731
        return {"pid": self.pid, "name": self.name, "status": self.status, "reasons": self.reasons,
                "notes": self.notes, "folder": rel(self.folder), "duration": round(self.duration, 1)}


MAX_IMG_BYTES = 15 * 1024 * 1024


def fetch_image_urls(item: Item, cache_root: Path) -> list[Path]:
    """表格「圖片」欄若是網址（使用者自己貼的，例如分潤後台匯出的商品主圖），下載一次存起來。不爬網站。"""
    import hashlib
    import urllib.request
    out = []
    for ref in item.images:
        if not re.match(r"https?://", ref, re.IGNORECASE):
            continue
        d = cache_root / item.pid
        name = hashlib.md5(ref.encode()).hexdigest()[:12]
        hit = next(iter(d.glob(name + ".*")), None) if d.exists() else None
        if hit:
            out.append(hit)
            continue
        try:
            req = urllib.request.Request(ref, headers={"User-Agent": "Mozilla/5.0 (video-maker)"})
            with urllib.request.urlopen(req, timeout=20) as r:
                ctype = r.headers.get("Content-Type", "")
                if not ctype.startswith("image/"):
                    continue
                data = r.read(MAX_IMG_BYTES + 1)
            if len(data) > MAX_IMG_BYTES:
                continue
            ext = {"image/png": ".png", "image/webp": ".webp"}.get(ctype.split(";")[0], ".jpg")
            d.mkdir(parents=True, exist_ok=True)
            f = d / (name + ext)
            f.write_bytes(data)
            out.append(f)
        except Exception:  # noqa: BLE001  抓不到就算了，報告會說沒有照片
            continue
    return out


def find_images(item: Item, image_dirs: list[Path]) -> list[Path]:
    """依序找：表格「圖片」欄的檔名 → 資料夾 <編號>/、<表格列號>/、<商品名>/ → 檔名開頭是編號的圖。"""
    found: list[Path] = []
    keys = {item.pid, f"r{item.product.row}", str(item.product.row),
            re.sub(r"[\\/:*?\"<>|\s]+", "", vs.short_name(item.product.name, 40))}
    for d in image_dirs:
        if not d.exists():
            continue
        for ref in item.images:
            p = (d / ref) if not Path(ref).is_absolute() else Path(ref)
            if p.is_file() and p.suffix.lower() in IMG_EXT:
                found.append(p)
        for k in keys:
            sub = d / k
            if sub.is_dir():
                found += sorted(p for p in sub.iterdir() if p.suffix.lower() in IMG_EXT)
        for p in sorted(d.iterdir()):
            if p.is_file() and p.suffix.lower() in IMG_EXT and re.split(r"[_\-. ]", p.stem)[0] in keys:
                found.append(p)
    uniq = []
    for p in found:
        if p.resolve() not in [u.resolve() for u in uniq]:
            uniq.append(p)
    return uniq


def _to44k(x: np.ndarray, sr: int) -> np.ndarray:
    if sr == music.SR or len(x) == 0:
        return x
    n = int(len(x) * music.SR / sr)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def _write_wav(path: Path, x: np.ndarray, sr: int) -> None:
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def make_video(item: Item, image_dirs: list[Path], out_root: Path, account: int = 1,
               voice: str | None = None, use_voice: bool = True, use_music: bool = True,
               date: str | None = None, guard: guard_mod.Guard | None = None) -> Result:
    p = item.product
    res = Result(item.pid, p.name, notes=list(item.notes))
    if not item.ok:
        res.status, res.reasons = "skipped", list(item.excluded)
        return res
    date = date or dt.date.today().isoformat()
    g = guard or guard_mod.Guard(out_root)
    # 同一支今天重做（覆蓋）不算在冷卻與每日數量裡
    history = [h for h in g.history() if not (h.get("pid") == item.pid and h.get("日期") == date
                                              and int(h.get("帳號", 0)) == account)]

    # 關卡 1：商品（品類、禁推、無分潤、品牌、7 天冷卻、每日上限、每支商品數）
    v1 = g.check_item(p.name, p.category, p.link, account, 1, item.profit, False,
                      dt.date.fromisoformat(date), history)
    res.notes += [w for w in v1.warns if w not in res.notes]
    if not v1.ok:
        res.status, res.reasons = "skipped", v1.blocks
        return res

    # 1. 腳本（沿用 tools/shopee-video-script 的模板，再挑跟最近影片「最不像」的版本，避免重複內容）
    look = g.limits.get("duplicate_lookback_days", 14)
    today_d = dt.date.fromisoformat(date)
    recent = ["".join(h.get("口白", [])) for h in history
              if (guard_mod._days_ago(h.get("日期", ""), today_d) or 0) <= look]
    script, _sim = variety.pick_least_similar(p, account, recent)
    res.notes += [x for x in script.problems if x not in res.notes]
    title = vs.short_name(re.sub(r"現貨|免運|台灣出貨|快速出貨|當天出貨|24H|限時|特價|熱銷|爆款", "", p.name), 26)

    # 關卡 2：口白、畫面字、說明文字（療效、導流、假冒官方、抽獎、假評論、重複內容）
    lines_all = [s.voice for s in script.shots]
    v2 = g.check_script(lines_all, script.description, [title] + lines_all, account, item.pid,
                        dt.date.fromisoformat(date), history)
    res.notes += [w for w in v2.warns if w not in res.notes]
    if not v2.ok:
        res.status, res.reasons = "skipped", v2.blocks
        return res

    # 2. 素材檢查
    imgs = find_images(item, image_dirs) + fetch_image_urls(item, out_root.parent / "data" / "img_cache")
    usable = []
    for ip in imgs:
        ck = checks.check_image(ip)
        if ck.usable:
            usable.append(ip)
        else:
            res.notes.append(f"略過圖片 {ip.name}：{'；'.join(ck.reasons)}")
        res.notes += [f"{ip.name}：{n}" for n in ck.notes if f"{ip.name}：{n}" not in res.notes]
    if not usable:
        res.status = "skipped"
        res.reasons.append("沒有可用的商品照片（請上傳乾淨的實拍照，不能有浮水印、QR Code、網址）"
                           if not imgs else "照片都沒通過檢查")
        return res

    # 3. 配音（每個分鏡一句，畫面長度跟著口白走）
    lines = [s.voice for s in script.shots]
    voiced = use_voice and tts.available()
    if use_voice and not voiced:
        res.notes.append("沒有安裝 AI 配音模型，這支只有字幕＋音樂（跑 setup_maker.sh 安裝）")
    clips: list[np.ndarray] = []
    if voiced:
        v = tts.get_voice(voice or tts.DEFAULT_VOICES[(account - 1) % len(tts.DEFAULT_VOICES)])
        for ln in lines:
            if tts.has_latin(ln):
                res.notes.append(f"口白有英文，AI 配音會略過英文字：{ln}")
            clips.append(_to44k(v.say(ln), tts.SR))
    durations = []
    for i, ln in enumerate(lines):
        if voiced:
            durations.append(max(MIN_SHOT, len(clips[i]) / music.SR + GAP))
        else:
            durations.append(max(MIN_SHOT, len(render.clean_text(ln)) * 0.22 + 0.6))
    total = sum(durations)

    # 4. 聲音軌：口白＋自製配樂（講話時音樂自動變小聲）
    n = int(total * music.SR) + music.SR
    voice_track = np.zeros(n, dtype=np.float32)
    t = 0.0
    for i, d in enumerate(durations):
        if voiced:
            s = int((t + 0.08) * music.SR)
            c = clips[i][: max(0, n - s)]
            voice_track[s:s + len(c)] += c * 0.95
        t += d
    mix = voice_track.copy()
    if use_music:
        seed = int(vs.hashlib.md5(f"{p.name}|{account}".encode()).hexdigest()[:8], 16)
        m = music.make_music(n / music.SR + 0.1, seed)[:n]
        m = np.pad(m, (0, n - len(m)))
        env = np.convolve(np.abs(voice_track), np.ones(4410) / 4410, mode="same")
        gain = np.where(env > 0.01, MUSIC_DUCK, MUSIC_VOL).astype(np.float32)
        gain = np.convolve(gain, np.ones(8820) / 8820, mode="same")
        mix += m * gain
    peak = float(np.max(np.abs(mix))) or 1.0
    mix *= 0.95 / peak  # 音量拉到接近滿格，手機外放才聽得清楚

    # 5. 分鏡畫面：照片輪流用；字幕跟口白同步
    shots: list[render.ShotSpec] = []
    t = 0.0
    for i, (sh, d) in enumerate(zip(script.shots, durations)):
        sub_end = (len(clips[i]) / music.SR + 0.08) if voiced else d
        subs = render.split_subtitles(sh.voice, 0.0, min(d, sub_end + 0.15))
        shots.append(render.ShotSpec(usable[i % len(usable)], d, subs))
        t += d

    folder = out_root / f"帳號{account}" / date / item.pid
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / "影片.mp4"
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "audio.wav"
        _write_wav(wav, mix[: int(total * music.SR)], music.SR)
        render.render_video(shots, title, wav, video, cover_out=folder / "封面.jpg")

    # 6. 成品檢查
    on_screen = [title] + [s[2] for sh in shots for s in sh.subs]
    probs = checks.check_output(video, on_screen)
    res.duration = total
    res.folder = folder
    desc = script.description
    (folder / "說明文字.txt").write_text(desc.strip() + "\n", encoding="utf-8")
    info = {
        "pid": item.pid, "商品名": p.name, "帳號": account, "日期": date, "長度秒": round(total, 1),
        "分潤連結（掛小橘袋用，不要貼進說明）": p.link, "AI配音": voiced, "需開AI標記": True,  # 腳本也是程式產生，一律提醒
        "畫面文字": on_screen, "口白": lines, "分類": p.category, "品牌": item.brand,
        "檢查問題": probs, "提醒": res.notes, "發佈狀態": "待發佈",
    }
    (folder / "資訊.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    if probs:
        res.status = "failed"
        res.reasons += probs
    res.notes.insert(0, AI_LABEL_NOTE)
    return res


def count_today(out_root: Path, account: int, date: str) -> int:
    d = out_root / f"帳號{account}" / date
    return sum(1 for x in d.iterdir() if (x / "影片.mp4").exists()) if d.exists() else 0


def make_batch(items: list[Item], image_dirs: list[Path], out_root: Path, account: int = 1,
               voice: str | None = None, use_voice: bool = True, use_music: bool = True,
               progress=None, daily_limit: int | None = None) -> list[Result]:
    date = dt.date.today().isoformat()
    g = guard_mod.Guard(out_root)
    if daily_limit:
        cap = g.limits.get("daily_per_account", DAILY_CAP)
        g.limits["daily_per_account"] = max(1, min(int(daily_limit), cap))
    results: list[Result] = []
    for i, it in enumerate(items):
        if progress:
            progress(i, len(items), it)
        try:
            results.append(make_video(it, image_dirs, out_root, account, voice, use_voice, use_music, date, g))
        except Exception as e:  # noqa: BLE001  一件失敗不影響其他件
            results.append(Result(it.pid, it.product.name, "failed", [f"產生失敗：{e}"]))
    if progress:
        progress(len(items), len(items), None)
    return results


def cleanup_published(out_root: Path, days: int, today: dt.date | None = None) -> int:
    """已發佈超過 days 天的影片，刪掉 影片.mp4（資訊.json、說明文字、封面留著給週報用）。回傳刪了幾支。"""
    if days <= 0 or not out_root.exists():
        return 0
    today = today or dt.date.today()
    n = 0
    for info_p in out_root.glob("帳號*/*/*/資訊.json"):
        try:
            info = json.loads(info_p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if info.get("發佈狀態") != "已發佈":
            continue
        ago = guard_mod._days_ago(info.get("發佈日期") or info.get("日期", ""), today)
        mp4 = info_p.parent / "影片.mp4"
        if ago is not None and ago >= days and mp4.exists():
            mp4.unlink()
            info["影片已清除"] = today.isoformat()
            info_p.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
            n += 1
    return n
