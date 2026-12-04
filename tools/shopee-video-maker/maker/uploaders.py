"""上傳端（預留介面）。

蝦皮目前沒有公開給推廣者上傳短影音的 API，條款也禁止用程式自動登入／操作（聯盟條款 5.4）。
所以現在只有 ManualUploader：把影片整理成「上傳包」，存在 APP 的影片庫，使用者在手機蝦皮 App 發佈。
等「規劃蝦爆選品上架 APP 架構」查證出合規的官方管道，再新增一個 Uploader 子類別、登記到 UPLOADERS。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class UploadResult:
    pid: str
    ok: bool
    message: str


class Uploader:
    """所有上傳管道都實作 upload()。folder 裡有 影片.mp4、封面.jpg、說明文字.txt、資訊.json。"""
    name = "base"
    label = "未設定"

    def upload(self, folder: Path) -> UploadResult:  # pragma: no cover - 介面
        raise NotImplementedError


class ManualUploader(Uploader):
    """不連線蝦皮。只把影片標成「待發佈」，APP 影片庫會列出發佈步驟。"""
    name = "manual"
    label = "存到影片庫，手機蝦皮 App 發佈"

    STEPS = [
        "手機打開影片庫，按「下載影片」存到相簿",
        "蝦皮 App →「我的」→ 蝦皮影音 → 上傳，選這支影片",
        "按「複製說明文字」，貼到影片說明",
        "加入商品（小橘袋）：搜尋或貼上分潤連結的商品，只掛影片裡這一件",
        "打開【AI 生成影片標記】（發佈後不能改）",
        "發佈",
    ]

    def upload(self, folder: Path) -> UploadResult:
        info_path = folder / "資訊.json"
        info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else {}
        info["發佈狀態"] = info.get("發佈狀態") or "待發佈"
        info["發佈步驟"] = self.STEPS
        info_path.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        return UploadResult(info.get("pid", folder.name), True, "已存入影片庫，待你在蝦皮 App 發佈")


UPLOADERS: dict[str, Uploader] = {ManualUploader.name: ManualUploader()}
DEFAULT_UPLOADER = ManualUploader.name
