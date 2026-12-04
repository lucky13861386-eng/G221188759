#!/usr/bin/env python3
"""蝦皮短影音全自動產生器（指令版）。

    python3 make_videos.py 商品.xlsx --images 照片資料夾 --account 1
    python3 make_videos.py 商品.xlsx --images 照片 --only r2,r5   # 只做勾選的商品

產出存在 library/帳號N/日期/編號/（影片.mp4、封面.jpg、說明文字.txt、資訊.json）。
手機操作請用 app.py（勾選商品 → 一鍵產生）。
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from maker import pipeline, products, uploaders  # noqa: E402

LIBRARY = HERE / "library"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="商品表 → 蝦皮短影音 mp4＋說明文字")
    ap.add_argument("table", type=Path, help="商品表 .xlsx 或 .csv")
    ap.add_argument("--images", type=Path, action="append", default=[],
                    help="商品照片資料夾（可給多個）。檔名或子資料夾用編號／表格列號（例 r2）／商品名")
    ap.add_argument("--account", type=int, default=1, help="帳號編號 1、2…（每個帳號開場、聲音、配樂不同）")
    ap.add_argument("--only", help="只做這些編號，逗號分隔（例 r2,r5）")
    ap.add_argument("--min-profit", type=float, default=products.MIN_PROFIT,
                    help="每件獲利門檻（預設 0＝先衝流量不篩；衝分潤時設 50）")
    ap.add_argument("--voice", help="AI 聲音代號（預設依帳號自動選）")
    ap.add_argument("--no-voice", action="store_true", help="不要 AI 配音（只有字幕＋音樂）")
    ap.add_argument("--no-music", action="store_true", help="不要背景音樂（之後在蝦皮 App 內選）")
    ap.add_argument("-o", "--out", type=Path, default=LIBRARY, help="影片庫位置")
    a = ap.parse_args(argv)

    blocked = products.load_brand_blocklist(HERE / "blocked_brands.txt")
    items = products.load_items(a.table, blocked, a.min_profit)
    if a.only:
        want = {x.strip() for x in a.only.split(",") if x.strip()}
        items = [i for i in items if i.pid in want]
    if not items:
        print("沒有要做的商品", file=sys.stderr)
        return 1
    image_dirs = a.images or [a.table.parent / "images"]

    def prog(i, n, it):
        if it:
            print(f"[{i + 1}/{n}] {it.product.name[:30]}", flush=True)

    results = pipeline.make_batch(items, image_dirs, a.out, a.account, a.voice,
                                  not a.no_voice, not a.no_music, progress=prog)
    up = uploaders.UPLOADERS[uploaders.DEFAULT_UPLOADER]
    for r in results:
        if r.status == "ok" and r.folder:
            up.upload(r.folder)

    a.out.mkdir(parents=True, exist_ok=True)
    rep = a.out / f"報告_帳號{a.account}.csv"
    with rep.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["編號", "商品名", "結果", "原因", "提醒", "資料夾", "秒數"])
        for r in results:
            w.writerow([r.pid, r.name, {"ok": "完成", "skipped": "略過", "failed": "失敗"}[r.status],
                        "；".join(r.reasons), "；".join(r.notes), r.folder or "", f"{r.duration:.1f}"])
    ok = sum(r.status == "ok" for r in results)
    print(f"\n完成 {ok} 支，略過 {sum(r.status == 'skipped' for r in results)}，"
          f"失敗 {sum(r.status == 'failed' for r in results)}。報告：{rep}")
    for r in results:
        if r.status != "ok":
            print(f"  - {r.pid} {r.name[:24]}：{'；'.join(r.reasons)}")
    if ok:
        print("\n" + pipeline.AI_LABEL_NOTE)
    return 0 if ok or not results else 2


if __name__ == "__main__":
    raise SystemExit(main())
