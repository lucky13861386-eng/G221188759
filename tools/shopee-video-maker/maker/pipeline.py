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

from . import checks, music, render, tts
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
               date: str | None = None) -> Result:
    p = item.product
    res = Result(item.pid, p.name, notes=list(item.notes))
    if not item.ok:
        res.status, res.reasons = "skipped", list(item.excluded)
        return res

    # 1. 腳本（沿用 tools/shopee-video-script）
    variant = account - 1
    script = vs.generate([p], variant)[0]
    hard = [w for w in script.warnings if w.category in ("療效", "外部導流", "灌互動")]
    if hard:
        res.status = "skipped"
        res.reasons += [f"文案有「{w.word}」（{w.where}／{w.category}）" for w in hard]
        return res
    res.notes += [f"文案提醒：「{w.word}」{w.reason}" for w in script.warnings if w not in hard]
    res.notes += [x for x in script.problems if x not in res.notes]

    # 2. 素材檢查
    imgs = find_images(item, image_dirs)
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
    title = vs.short_name(re.sub(r"現貨|免運|台灣出貨|快速出貨|當天出貨|24H|限時|特價|熱銷|爆款", "", p.name), 26)

    date = date or dt.date.today().isoformat()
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
        "畫面文字": on_screen, "檢查問題": probs, "提醒": res.notes,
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
               progress=None) -> list[Result]:
    date = dt.date.today().isoformat()
    results: list[Result] = []
    for i, it in enumerate(items):
        if progress:
            progress(i, len(items), it)
        done = count_today(out_root, account, date)
        if done >= DAILY_CAP and not (out_root / f"帳號{account}" / date / it.pid / "影片.mp4").exists():
            results.append(Result(it.pid, it.product.name, "skipped", [f"帳號{account} 今天已滿 {DAILY_CAP} 支"]))
            continue
        try:
            results.append(make_video(it, image_dirs, out_root, account, voice, use_voice, use_music, date))
        except Exception as e:  # noqa: BLE001  一件失敗不影響其他件
            results.append(Result(it.pid, it.product.name, "failed", [f"產生失敗：{e}"]))
    if progress:
        progress(len(items), len(items), None)
    return results
