"""讓每支影片的口白都不一樣，避免被蝦皮當成「重複內容」（B2 第 7.1 條）。

做法：同一件商品先產生很多個版本（不同開場、轉場句、重點順序、結尾），
再跟影片庫最近的影片比相似度，挑「最不像」的那個版本。
"""
from __future__ import annotations

import difflib
import random
import re

import video_script as vs

INTROS = [
    "後來我改用這個", "直到我找到這個", "這個真的幫了大忙", "最近家裡多了這個", "朋友推薦我試這個",
    "換成這個之後輕鬆很多", "我現在都用這個", "認真比較後選了這個", "用了一陣子想分享這個", "這次入手的是這個",
]
FEATURE_LEADS = ["", "重點是，", "而且", "最喜歡的是，", "另外，", "用起來", "還有一點，", "實際用下來，", "很加分的是，"]
CTAS = [
    "想看價格，點左下角小橘袋", "有需要的話，左下角小橘袋就有", "不用找，左下角小橘袋直接看",
    "商品放在左下角小橘袋", "想入手的話，看左下角小橘袋", "詳細規格在左下角小橘袋",
    "有興趣可以點左下角小橘袋看看", "同款就在左下角小橘袋", "左下角小橘袋可以看細節",
]
EXTRA_HOOKS = [
    "這個小東西，解決了我一個大麻煩", "最近用到很順手的東西，分享一下", "早知道就早點買了",
    "你家是不是也有這個困擾？", "生活裡的小麻煩，換個東西就好了", "被問很多次的東西，今天來說說",
]


def _lead(text: str, lead: str) -> str:
    if not lead:
        return text
    if lead.endswith("，"):
        return lead + text
    return lead + text if not re.match(r"[A-Za-z0-9]", text) else f"{lead} {text}"


def build_variant(p: vs.Product, seed: int) -> tuple[vs.VideoScript, str]:
    """回傳 (腳本, 標題用不到的版本描述)。腳本的口白和說明文字開頭會一起換。"""
    base = vs.generate([p], seed % 3)[0]
    rng = random.Random(f"{p.name}|{seed}")
    t = vs.pick_template(p)
    hooks = ([p.pain] if p.pain else []) + t["hooks"] + EXTRA_HOOKS
    hook = hooks[0] if p.pain and seed % 4 == 0 else rng.choice(hooks)
    feats = [s.voice for s in base.shots[2:-1]]
    rng.shuffle(feats)
    leads = rng.sample(FEATURE_LEADS, k=len(feats))
    shots = [
        vs.Shot(base.shots[0].time, base.shots[0].visual, hook, hook),
        vs.Shot(base.shots[1].time, base.shots[1].visual,
                f"{rng.choice(INTROS)}，{vs.short_name(p.name, 16)}", base.shots[1].caption),
    ]
    for sh, f, ld in zip(base.shots[2:-1], feats, leads):
        line = _lead(f, ld)
        shots.append(vs.Shot(sh.time, sh.visual, line, line))
    last = base.shots[-1]
    shots.append(vs.Shot(last.time, last.visual, rng.choice(CTAS), last.caption))
    old_hook = base.description.split("\n", 1)[0]
    desc = base.description.replace(old_hook, hook, 1)
    script = vs.VideoScript(p, vs._first_clause(hook, 16), shots, desc, base.warnings, base.problems)
    return script, f"seed{seed}"


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def pick_least_similar(p: vs.Product, account: int, recent_lines: list[str], tries: int = 16) -> tuple[vs.VideoScript, float]:
    """試 tries 個版本，挑跟最近影片最大相似度最低的。回傳 (腳本, 最大相似度)。"""
    best, best_sim = None, 2.0
    for k in range(tries):
        seed = (account - 1) * 1000 + k
        script, _ = build_variant(p, seed)
        mine = "".join(s.voice for s in script.shots)
        sim = max((similarity(mine, o) for o in recent_lines if o), default=0.0)
        if sim < best_sim:
            best, best_sim = script, sim
        if sim < 0.5:
            break
    return best, max(0.0, best_sim)
