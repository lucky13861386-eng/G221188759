#!/usr/bin/env python3
"""蝦爆 APP（影片產生）：手機打開網頁 → 上傳商品表 → 勾選商品 → 一鍵產生 → 影片庫。

在電腦執行：
    python3 app.py
畫面會印出一個網址（含密碼 t=…），手機和電腦連同一個 Wi-Fi，用手機瀏覽器打開即可。
不會登入或操作任何蝦皮／FB 帳號；影片存在電腦的 library/ 資料夾（APP 的影片庫）。
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import secrets
import socket
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from maker import pipeline, products, tts, uploaders  # noqa: E402

LIBRARY = HERE / "library"
WORK = HERE / "uploads"
PHOTOS = WORK / "photos"
MAX_UPLOAD = 60 * 1024 * 1024

STATE = {"table": None, "items": [], "job": None}
LOCK = threading.Lock()
TOKEN = ""


def safe_name(name: str) -> str:
    name = Path(urllib.parse.unquote(name)).name
    return re.sub(r"[\\/:*?\"<>|]+", "_", name)[:120] or "file"


def load_table(path: Path) -> None:
    blocked = products.load_brand_blocklist(HERE / "blocked_brands.txt")
    STATE["table"] = path
    STATE["items"] = products.load_items(path, blocked, STATE.get("min_profit", products.MIN_PROFIT))


def photo_count(pid: str) -> int:
    d = PHOTOS / pid
    return sum(1 for p in d.iterdir() if p.suffix.lower() in pipeline.IMG_EXT) if d.exists() else 0


def image_dirs() -> list[Path]:
    dirs = [PHOTOS]
    if STATE["table"]:
        dirs.append(Path(STATE["table"]).parent / "images")
    return dirs


def library_entries() -> list[dict]:
    out = []
    for info_path in sorted(LIBRARY.glob("帳號*/*/*/資訊.json"), reverse=True):
        try:
            info = json.loads(info_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        folder = info_path.parent
        rel = folder.relative_to(LIBRARY).as_posix()
        desc = (folder / "說明文字.txt").read_text(encoding="utf-8") if (folder / "說明文字.txt").exists() else ""
        out.append({"folder": rel, "name": info.get("商品名"), "account": info.get("帳號"), "date": info.get("日期"),
                    "seconds": info.get("長度秒"), "link": info.get("分潤連結（掛小橘袋用，不要貼進說明）"),
                    "status": info.get("發佈狀態", "待發佈"), "problems": info.get("檢查問題", []),
                    "notes": info.get("提醒", []), "desc": desc,
                    "video": f"/lib/{rel}/影片.mp4", "cover": f"/lib/{rel}/封面.jpg"})
    return out


def run_job(pids: list[str], account: int, use_voice: bool, use_music: bool) -> None:
    job = STATE["job"]
    items = [i for i in STATE["items"] if i.pid in set(pids)]

    def prog(i, n, it):
        job.update(done=i, total=n, current=it.product.name if it else "")

    try:
        results = pipeline.make_batch(items, image_dirs(), LIBRARY, account, None, use_voice, use_music, prog)
        up = uploaders.UPLOADERS[uploaders.DEFAULT_UPLOADER]
        for r in results:
            if r.status == "ok" and r.folder:
                up.upload(r.folder)
        job["results"] = [r.to_json(LIBRARY) for r in results]
    except Exception as e:  # noqa: BLE001
        job["error"] = str(e)
    finally:
        job["running"] = False


class Handler(BaseHTTPRequestHandler):
    server_version = "ShopeeVideoMaker"

    def log_message(self, fmt, *args):  # 安靜一點
        pass

    # ---- 工具 ----
    def _q(self) -> dict:
        return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}

    def _auth(self) -> bool:
        if self.headers.get("X-Token") == TOKEN or self._q().get("t") == TOKEN:
            return True
        self._json({"error": "密碼錯誤，請用電腦上印出的完整網址打開"}, 403)
        return False

    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError("檔案太大")
        return self.rfile.read(n)

    # ---- GET ----
    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            data = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if not self._auth():
            return
        if path == "/api/state":
            items = []
            for it in STATE["items"]:
                j = it.to_json()
                j["photos"] = photo_count(it.pid)
                items.append(j)
            job = STATE["job"]
            self._json({"table": Path(STATE["table"]).name if STATE["table"] else None, "items": items,
                        "job": job, "voice": tts.available(), "cap": pipeline.DAILY_CAP,
                        "uploader": uploaders.UPLOADERS[uploaders.DEFAULT_UPLOADER].label,
                        "steps": uploaders.ManualUploader.STEPS, "ai_note": pipeline.AI_LABEL_NOTE})
        elif path == "/api/library":
            self._json(library_entries())
        elif path.startswith("/lib/"):
            self._file(LIBRARY, urllib.parse.unquote(path[5:]))
        else:
            self._json({"error": "not found"}, 404)

    def _file(self, root: Path, rel: str):
        p = (root / rel).resolve()
        if root.resolve() not in p.parents or not p.is_file():
            self._json({"error": "not found"}, 404)
            return
        size = p.stat().st_size
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        if m and (m.group(1) or m.group(2)):  # iPhone 播影片需要 Range
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = size - int(m.group(2))
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if self._q().get("dl"):
            fn = urllib.parse.quote(f"{p.parent.name}_{p.name}")
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{fn}")
        self.end_headers()
        with p.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 16, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    # ---- POST ----
    def do_POST(self):
        if not self._auth():
            return
        path = urllib.parse.urlparse(self.path).path
        q = self._q()
        try:
            if path == "/api/table":
                name = safe_name(q.get("name", "products.xlsx"))
                if Path(name).suffix.lower() not in (".xlsx", ".xlsm", ".csv", ".tsv", ".txt"):
                    return self._json({"error": "請上傳 .xlsx 或 .csv"}, 400)
                WORK.mkdir(parents=True, exist_ok=True)
                dest = WORK / name
                dest.write_bytes(self._body())
                load_table(dest)
                return self._json({"ok": True, "count": len(STATE["items"])})
            if path == "/api/photo":
                pid = re.sub(r"[^\w-]", "", q.get("pid", ""))
                if not pid or pid not in {i.pid for i in STATE["items"]}:
                    return self._json({"error": "沒有這個商品"}, 400)
                name = safe_name(q.get("name", "photo.jpg"))
                if Path(name).suffix.lower() not in pipeline.IMG_EXT | {".heic"}:
                    return self._json({"error": "請上傳 jpg／png 照片"}, 400)
                if Path(name).suffix.lower() == ".heic":
                    return self._json({"error": "iPhone HEIC 格式請先改成「最相容」（設定→相機→格式）"}, 400)
                d = PHOTOS / pid
                d.mkdir(parents=True, exist_ok=True)
                (d / name).write_bytes(self._body())
                return self._json({"ok": True, "photos": photo_count(pid)})
            if path == "/api/photo/clear":
                pid = re.sub(r"[^\w-]", "", q.get("pid", ""))
                d = PHOTOS / pid
                if pid and d.exists():
                    for p in d.iterdir():
                        if p.is_file():
                            p.unlink()
                return self._json({"ok": True})
            if path == "/api/run":
                body = json.loads(self._body() or b"{}")
                with LOCK:
                    if STATE["job"] and STATE["job"].get("running"):
                        return self._json({"error": "上一批還在做，等它做完"}, 409)
                    pids = [str(x) for x in body.get("pids", [])]
                    if not pids:
                        return self._json({"error": "請先勾選商品"}, 400)
                    account = max(1, int(body.get("account", 1)))
                    STATE["job"] = {"running": True, "done": 0, "total": len(pids), "current": "",
                                    "account": account, "results": None, "error": None}
                threading.Thread(target=run_job, daemon=True,
                                 args=(pids, account, bool(body.get("voice", True)), bool(body.get("music", True)))).start()
                return self._json({"ok": True})
            if path == "/api/published":
                body = json.loads(self._body() or b"{}")
                info_path = (LIBRARY / body.get("folder", "") / "資訊.json").resolve()
                if LIBRARY.resolve() not in info_path.parents or not info_path.exists():
                    return self._json({"error": "找不到影片"}, 404)
                info = json.loads(info_path.read_text(encoding="utf-8"))
                info["發佈狀態"] = "已發佈" if body.get("published", True) else "待發佈"
                info_path.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
                return self._json({"ok": True})
            return self._json({"error": "not found"}, 404)
        except Exception as e:  # noqa: BLE001
            return self._json({"error": str(e)}, 400)


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return "127.0.0.1"


PAGE = (HERE / "maker" / "app.html").read_text(encoding="utf-8") if (HERE / "maker" / "app.html").exists() else ""


def main(argv=None) -> int:
    global TOKEN
    ap = argparse.ArgumentParser(description="蝦爆 APP（影片產生）網頁版")
    ap.add_argument("table", nargs="?", type=Path, help="（選用）先載入的商品表")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0＝同 Wi-Fi 的手機可連；127.0.0.1＝只有這台電腦")
    ap.add_argument("--min-profit", type=float, default=products.MIN_PROFIT)
    a = ap.parse_args(argv)
    STATE["min_profit"] = a.min_profit
    TOKEN = secrets.token_urlsafe(8)
    if a.table:
        load_table(a.table)
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    host = lan_ip() if a.host == "0.0.0.0" else a.host
    print("蝦爆 APP 已啟動。用手機（同一個 Wi-Fi）打開：")
    print(f"  http://{host}:{a.port}/?t={TOKEN}")
    print("（網址裡的 t=… 是密碼，不要給別人；關掉這個視窗 APP 就停止）")
    if not tts.available():
        print("提醒：還沒安裝 AI 配音模型，先跑 bash setup_maker.sh")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
