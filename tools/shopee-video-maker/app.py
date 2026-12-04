#!/usr/bin/env python3
"""蝦爆 APP 第一版：手機打開網頁就能用。

  選品  ：上傳分潤後台匯出的商品表（或貼上商品）→ 自動排序（衝流量／衝分潤）→ 勾選或「自動挑今天的」
  產生  ：一鍵批次產生短影音（AI 配音＋字幕＋配樂），三道防取消資格檢查
  影片庫：待發佈／已發佈／退回；一鍵分享到蝦皮 App（系統分享影片檔＋自動複製說明文字）
  週報  ：上傳分潤報表 → 分潤、短影音數、有售出的短影音、售出商品
  設定  ：模式、每帳號每天幾支、每天自動產生、品牌黑名單

在電腦執行：  python3 app.py
畫面會印出網址（含密碼 t=…），手機連同一個 Wi-Fi 打開。
不會登入、爬取或操作蝦皮、FB 任何帳號。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import mimetypes
import os
import re
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
for _s in (sys.stdout, sys.stderr):  # Windows 命令視窗印中文
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from maker import guard as guard_mod  # noqa: E402
from maker import pipeline, products, report, selection, settings, tts, uploaders  # noqa: E402

LIBRARY = HERE / "library"
DATA = settings.DATA_DIR
WORK = HERE / "uploads"
PHOTOS = WORK / "photos"
REPORTS = DATA / "reports"
STATE_FILE = DATA / "state.json"
MAX_UPLOAD = 60 * 1024 * 1024
STATUSES = ("待發佈", "已發佈", "退回")

STATE: dict = {"table": None, "items": [], "job": None}
LOCK = threading.Lock()
TOKEN = ""
APP_PORT = 8766      # 給手機「蝦爆」APP 用（http，APP 內建分享，不需要 https）
BEACON_PORT = 8767   # 電腦每 2 秒在 Wi-Fi 裡廣播「我在這」，APP 自動找到電腦，不用輸網址
PAIR_WINDOW = 15 * 60  # 電腦開機（引擎啟動）後 15 分鐘內，新手機可以自動配對
STARTED = time.time()


# ---------------------------------------------------------------------------
# 狀態與資料
# ---------------------------------------------------------------------------
def read_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def write_state(**kw) -> None:
    st = read_state()
    st.update(kw)
    DATA.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def safe_name(name: str) -> str:
    name = Path(urllib.parse.unquote(name)).name
    return re.sub(r"[\\/:*?\"<>|]+", "_", name)[:120] or "file"


def current_guard() -> guard_mod.Guard:
    return guard_mod.Guard(LIBRARY)


def load_table(path: Path) -> None:
    s = settings.load()
    min_profit = s["min_profit"] if s["mode"] == "profit" else 0
    STATE["table"] = path
    STATE["items"] = products.load_items(path, min_profit=min_profit, guard=current_guard())
    write_state(table=str(path))


def photo_count(pid: str) -> int:
    d = PHOTOS / pid
    return sum(1 for p in d.iterdir() if p.suffix.lower() in pipeline.IMG_EXT) if d.exists() else 0


def image_dirs() -> list[Path]:
    dirs = [PHOTOS]
    if STATE["table"]:
        dirs.append(Path(STATE["table"]).parent / "images")
    return dirs


def ranked_items() -> list[dict]:
    s = settings.load()
    pc = lambda it: photo_count(it.pid)  # noqa: E731
    ranked = selection.rank(STATE["items"], s["mode"], s["min_profit"], tuple(s["price_sweet_spot"]), pc)
    order = {it.pid: i for i, it in enumerate(ranked)}
    out = []
    for it in STATE["items"]:
        j = it.to_json()
        j["photos"] = photo_count(it.pid)
        j["rank"] = order.get(it.pid)
        out.append(j)
    out.sort(key=lambda j: (j["rank"] is None, j["rank"] if j["rank"] is not None else j["row"]))
    return out


def library_entries() -> list[dict]:
    out = []
    for info_path in sorted(LIBRARY.glob("帳號*/*/*/資訊.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            info = json.loads(info_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        folder = info_path.parent
        rel = folder.relative_to(LIBRARY).as_posix()
        desc = (folder / "說明文字.txt").read_text(encoding="utf-8") if (folder / "說明文字.txt").exists() else ""
        has_video = (folder / "影片.mp4").exists()
        out.append({"folder": rel, "name": info.get("商品名"), "account": info.get("帳號"), "date": info.get("日期"),
                    "seconds": info.get("長度秒"), "link": info.get("分潤連結（掛小橘袋用，不要貼進說明）"),
                    "status": info.get("發佈狀態", "待發佈"), "published_on": info.get("發佈日期"),
                    "problems": info.get("檢查問題", []), "notes": info.get("提醒", []), "desc": desc,
                    "has_video": has_video, "shared": info.get("分享時間"),
                    "video": f"/lib/{rel}/影片.mp4", "cover": f"/lib/{rel}/封面.jpg",
                    "v": int(info_path.stat().st_mtime)})
    return out


def lib_folder(rel: str) -> Path | None:
    p = (LIBRARY / rel).resolve()
    if LIBRARY.resolve() not in p.parents or not (p / "資訊.json").exists():
        return None
    return p


def update_info(folder: Path, **kw) -> dict:
    p = folder / "資訊.json"
    info = json.loads(p.read_text(encoding="utf-8"))
    info.update(kw)
    p.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return info


def today_count(account: int) -> int:
    d = LIBRARY / f"帳號{account}" / dt.date.today().isoformat()
    return sum(1 for x in d.iterdir() if (x / "影片.mp4").exists()) if d.exists() else 0


# ---------------------------------------------------------------------------
# 產生影片（背景執行）
# ---------------------------------------------------------------------------
def start_job(pids: list[str], account: int, source: str = "手動") -> str | None:
    """回傳錯誤訊息；None＝開始了。"""
    with LOCK:
        if STATE["job"] and STATE["job"].get("running"):
            return "上一批還在做，等它做完"
        if not pids:
            return "沒有要做的商品"
        STATE["job"] = {"running": True, "done": 0, "total": len(pids), "current": "", "account": account,
                        "source": source, "results": None, "error": None,
                        "started": dt.datetime.now().strftime("%H:%M")}
    threading.Thread(target=run_job, daemon=True, args=(pids, account)).start()
    return None


def run_job(pids: list[str], account: int) -> None:
    job = STATE["job"]
    s = settings.load()
    acc = settings.account(s, account) or {"daily": 10}
    items = [i for i in STATE["items"] if i.pid in set(pids)]

    def prog(i, n, it):
        job.update(done=i, total=n, current=it.product.name if it else "")

    try:
        results = pipeline.make_batch(items, image_dirs(), LIBRARY, account, None, s["voice"], s["music"],
                                      prog, daily_limit=acc["daily"])
        up = uploaders.UPLOADERS[uploaders.DEFAULT_UPLOADER]
        for r in results:
            if r.status == "ok" and r.folder:
                up.upload(r.folder)
        job["results"] = [r.to_json(LIBRARY) for r in results]
    except Exception as e:  # noqa: BLE001
        job["error"] = str(e)
    finally:
        job["running"] = False
        job["finished"] = dt.datetime.now().strftime("%H:%M")


def auto_pick(account: int, n: int | None = None) -> list[str]:
    s = settings.load()
    acc = settings.account(s, account)
    if not acc:
        return []
    room = max(0, acc["daily"] - today_count(account)) if n is None else n
    if room <= 0:
        return []
    g = current_guard()
    hist = g.history()
    blocked = set()
    for it in STATE["items"]:
        v = g.check_item(it.product.name, it.product.category, it.product.link, account, history=hist)
        if not v.ok:
            blocked.add(it.pid)
    picked = selection.pick_today(STATE["items"], room, s["mode"], s["min_profit"], tuple(s["price_sweet_spot"]),
                                  lambda it: photo_count(it.pid), blocked)
    return [it.pid for it in picked]


def scheduler() -> None:
    """每天自動：清掉已發佈太久的影片檔；到了設定時間，幫每個帳號自動挑商品並產生。"""
    while True:
        try:
            s = settings.load()
            today = dt.date.today().isoformat()
            st = read_state()
            if st.get("cleanup_on") != today:
                pipeline.cleanup_published(LIBRARY, s["cleanup_published_days"])
                write_state(cleanup_on=today)
            now = dt.datetime.now().strftime("%H:%M")
            if s["auto_daily"] and now >= s["auto_time"] and STATE["items"]:
                done = st.get("auto_done", {})
                for acc in s["accounts"]:
                    key = f"{today}#{acc['id']}"
                    if not acc["enabled"] or done.get(key):
                        continue
                    if STATE["job"] and STATE["job"].get("running"):
                        break
                    pids = auto_pick(acc["id"])
                    done[key] = len(pids) or "none"
                    write_state(auto_done={k: v for k, v in done.items() if k.startswith(today)})
                    if pids:
                        start_job(pids, acc["id"], source="每日自動")
                        break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(30)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "XiaBao"

    def log_message(self, fmt, *args):
        pass

    def _q(self) -> dict:
        return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}

    def _auth(self) -> bool:
        if secrets.compare_digest(self.headers.get("X-Token") or self._q().get("t") or "", TOKEN):
            return True
        self._json({"error": "密碼錯誤，請用電腦上印出的完整網址打開"}, 403)
        return False

    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError("檔案太大（上限 60MB）")
        return self.rfile.read(n)

    def _jbody(self) -> dict:
        return json.loads(self._body() or b"{}")

    # ---------------- GET ----------------
    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            data = (HERE / "maker" / "app.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/manifest.webmanifest":
            data = json.dumps({"name": "蝦爆 APP", "short_name": "蝦爆", "display": "standalone",
                               "start_url": "/", "background_color": "#F5F4F1", "theme_color": "#16161A",
                               "icons": [{"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                                         {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"}]},
                              ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path in ("/icon-512.png", "/icon-192.png", "/apple-touch-icon.png"):  # 加到主畫面的蝦爆圖示
            art = HERE.parent / "xiabao-android" / "art"
            name = "icon_512.png" if path == "/icon-512.png" else "icon_192.png"
            if (art / name).is_file():
                self._file(art, name)
            else:
                self._json({"error": "not found"}, 404)
            return
        if path == "/api/hello":  # APP 自動尋找電腦用，不含任何資料
            q = self._q()
            self._json({"app": "xiabao", "name": socket.gethostname(), "port": APP_PORT,
                        "authed": bool(q.get("t")) and secrets.compare_digest(q.get("t", ""), TOKEN)})
            return
        if path == "/api/pair":
            proxied = any(self.headers.get(h) for h in ("X-Forwarded-For", "Forwarded", "Tailscale-Funnel-Request", "CF-Connecting-IP"))
            ok, msg = (False, "從外面網路不能配對，請在家裡 Wi-Fi 配對一次") if proxied else pair_allowed(self.client_address[0])
            if not ok:
                self._json({"error": msg}, 403)
                return
            write_state(paired=True)
            self._json({"token": TOKEN, "name": socket.gethostname()})
            return
        if path == "/apk":
            apk = HERE.parent / "xiabao-android" / "dist" / "xiabao.apk"
            if apk.is_file():
                self._file(apk.parent, apk.name)
            else:
                self._json({"error": "電腦上還沒有 APK"}, 404)
            return
        if not self._auth():
            return
        q = self._q()
        if path == "/api/state":
            s = settings.load()
            self._json({"table": Path(STATE["table"]).name if STATE["table"] else None, "items": ranked_items(),
                        "job": STATE["job"], "voice": tts.available(), "settings": s,
                        "today": {a["id"]: today_count(a["id"]) for a in s["accounts"]},
                        "uploader": uploaders.UPLOADERS[uploaders.DEFAULT_UPLOADER].label,
                        "steps": uploaders.ManualUploader.STEPS, "ai_note": pipeline.AI_LABEL_NOTE})
        elif path == "/api/library":
            self._json(library_entries())
        elif path == "/api/report":
            week = q.get("week")
            try:
                monday = dt.date.fromisoformat(week) if week else report.default_week()
            except ValueError:
                monday = report.default_week()
            monday -= dt.timedelta(days=monday.weekday())
            files = sorted(REPORTS.glob("*")) if REPORTS.exists() else []
            rep = report.build(monday, [f for f in files if f.is_file()], LIBRARY).to_json()
            rep["files"] = [f.name for f in files if f.is_file()]
            self._json(rep)
        elif path == "/api/rules":
            g = current_guard()
            self._json({"version": g.rules.get("version"), "limits": g.limits, "never_do": g.rules.get("never_do", []),
                        "brands": g.brands})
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

    # ---------------- POST ----------------
    def do_POST(self):
        if not self._auth():
            return
        path = urllib.parse.urlparse(self.path).path
        q = self._q()
        try:
            return self._post(path, q)
        except Exception as e:  # noqa: BLE001
            return self._json({"error": str(e)}, 400)

    def _post(self, path: str, q: dict):
        if path == "/api/table":
            name = safe_name(q.get("name", "products.xlsx"))
            if Path(name).suffix.lower() not in (".xlsx", ".xlsm", ".csv", ".tsv", ".txt"):
                return self._json({"error": "請上傳 .xlsx 或 .csv"}, 400)
            WORK.mkdir(parents=True, exist_ok=True)
            dest = WORK / name
            dest.write_bytes(self._body())
            load_table(dest)
            return self._json({"ok": True, "count": len(STATE["items"])})
        if path == "/api/paste":
            text = self._jbody().get("text", "")
            rows = products.parse_pasted(text)
            if len(rows) < 2:
                return self._json({"error": "沒有讀到商品。一行一件，例如：寵物飲水機 $399 https://s.shopee.tw/xxx"}, 400)
            import csv
            WORK.mkdir(parents=True, exist_ok=True)
            dest = WORK / f"貼上的商品_{dt.datetime.now():%m%d_%H%M}.csv"
            with dest.open("w", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerows(rows)
            load_table(dest)
            return self._json({"ok": True, "count": len(STATE["items"])})
        if path == "/api/photo":
            pid = re.sub(r"[^\w-]", "", q.get("pid", ""))
            if not pid or pid not in {i.pid for i in STATE["items"]}:
                return self._json({"error": "沒有這個商品"}, 400)
            name = safe_name(q.get("name", "photo.jpg"))
            ext = Path(name).suffix.lower()
            if ext == ".heic":
                return self._json({"error": "iPhone 的 HEIC 照片請先改成「最相容」（設定 → 相機 → 格式）"}, 400)
            if ext not in pipeline.IMG_EXT:
                return self._json({"error": "請上傳 jpg／png 照片"}, 400)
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
            body = self._jbody()
            account = max(1, int(body.get("account", 1)))
            if not settings.account(settings.load(), account):
                return self._json({"error": "沒有這個帳號"}, 400)
            err = start_job([str(x) for x in body.get("pids", [])], account)
            return self._json({"error": err}, 409) if err else self._json({"ok": True})
        if path == "/api/autopick":
            body = self._jbody()
            account = max(1, int(body.get("account", 1)))
            pids = auto_pick(account)
            if body.get("run") and pids:
                err = start_job(pids, account, source="自動挑選")
                if err:
                    return self._json({"error": err}, 409)
            return self._json({"ok": True, "pids": pids})
        if path == "/api/status":
            body = self._jbody()
            folder = lib_folder(body.get("folder", ""))
            st = body.get("status")
            if not folder or st not in STATUSES:
                return self._json({"error": "找不到影片或狀態不對"}, 400)
            extra = {"發佈日期": dt.date.today().isoformat()} if st == "已發佈" else {}
            update_info(folder, 發佈狀態=st, **extra)
            return self._json({"ok": True})
        if path == "/api/preshare":
            body = self._jbody()
            folder = lib_folder(body.get("folder", ""))
            if not folder:
                return self._json({"error": "找不到影片"}, 404)
            v = current_guard().check_share(folder, bool(body.get("ai_ack")))
            if v.ok:
                update_info(folder, AI標記已確認=True, 分享檢查=dt.datetime.now().isoformat(timespec="seconds"))
            return self._json(v.to_json())
        if path == "/api/shared":
            folder = lib_folder(self._jbody().get("folder", ""))
            if folder:
                update_info(folder, 分享時間=dt.datetime.now().isoformat(timespec="seconds"))
            return self._json({"ok": True})
        if path == "/api/settings":
            s = settings.save({**settings.load(), **self._jbody()})
            if STATE["table"]:
                load_table(Path(STATE["table"]))
            return self._json(s)
        if path == "/api/brands":
            brands = [b.strip() for b in self._jbody().get("brands", []) if str(b).strip()]
            head = "# 禁用品牌（APP 內可編輯）。一行一個；有品牌／店名欄只比那欄，沒有才比商品名。\n"
            guard_mod.BRANDS_PATH.write_text(head + "\n".join(dict.fromkeys(brands)) + "\n", encoding="utf-8")
            if STATE["table"]:
                load_table(Path(STATE["table"]))
            return self._json({"ok": True, "brands": guard_mod.load_brands()})
        if path == "/api/report/upload":
            name = safe_name(q.get("name", "report.csv"))
            if Path(name).suffix.lower() not in (".xlsx", ".xlsm", ".csv", ".tsv", ".txt"):
                return self._json({"error": "請上傳分潤後台匯出的 .csv 或 .xlsx"}, 400)
            REPORTS.mkdir(parents=True, exist_ok=True)
            (REPORTS / name).write_bytes(self._body())
            return self._json({"ok": True})
        if path == "/api/report/delete":
            name = safe_name(self._jbody().get("name", ""))
            p = REPORTS / name
            if p.is_file():
                p.unlink()
            return self._json({"ok": True})
        return self._json({"error": "not found"}, 404)


def pair_allowed(ip: str) -> tuple[bool, str]:
    """新手機配對規則：只限同一個 Wi-Fi（私人網段），而且是第一支手機，或電腦剛開機 15 分鐘內。"""
    import ipaddress
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False, "位址不對"
    if not (addr.is_private or addr.is_loopback):
        return False, "只能在同一個 Wi-Fi 裡配對"
    if not read_state().get("paired") or time.time() - STARTED < PAIR_WINDOW:
        return True, ""
    return False, "為了安全，已經配對過的電腦只在開機後 15 分鐘內接受新手機。請把電腦重新開機，再打開 APP。"


def local_ips() -> list[str]:
    ips = {lan_ip()}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return [i for i in ips if not i.startswith("127.")]


def beacon() -> None:
    """每 2 秒在區網廣播一次，讓手機 APP 自動找到電腦（只說「我是蝦爆、在哪個 port」，不含密碼）。"""
    msg = json.dumps({"app": "xiabao", "name": socket.gethostname(), "port": APP_PORT}).encode()
    while True:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            targets = {"255.255.255.255"} | {ip.rsplit(".", 1)[0] + ".255" for ip in local_ips()}
            for t in targets:
                try:
                    s.sendto(msg, (t, BEACON_PORT))
                except OSError:
                    pass
            s.close()
        except OSError:
            pass
        time.sleep(2)


def port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return "127.0.0.1"


def make_cert(ip: str) -> tuple[Path, Path]:
    """自簽憑證（只給自己的手機用）。手機要 https 才能用「一鍵分享」把影片檔交給蝦皮 App。"""
    d = HERE / ".cert"
    d.mkdir(exist_ok=True)
    cert, key, stamp = d / "cert.pem", d / "key.pem", d / "ip.txt"
    if cert.exists() and key.exists() and stamp.exists() and stamp.read_text().strip() == ip:
        return cert, key
    try:
        import datetime as dt
        import ipaddress
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "shopee-video-maker")])
        now = dt.datetime.now(dt.timezone.utc)
        sans = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
        if ip != "127.0.0.1":
            sans.append(x509.IPAddress(ipaddress.ip_address(ip)))
        c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
             .not_valid_after(now + dt.timedelta(days=825))
             .add_extension(x509.SubjectAlternativeName(sans), critical=False).sign(k, hashes.SHA256()))
        key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                        serialization.NoEncryption()))
        cert.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    except ImportError:
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key),
                        "-out", str(cert), "-days", "825", "-subj", "/CN=shopee-video-maker",
                        "-addext", f"subjectAltName=DNS:localhost,IP:127.0.0.1,IP:{ip}"],
                       check=True, capture_output=True)
    stamp.write_text(ip)
    return cert, key


def show_qr(url: str) -> None:
    """做一張「手機掃這個」的圖並在電腦上打開，手機相機掃了就能開 APP。"""
    try:
        import qrcode
        from PIL import Image, ImageDraw, ImageFont
        q = qrcode.QRCode(border=2, box_size=12)
        q.add_data(url)
        q.make(fit=True)
        img = q.make_image(fill_color="black", back_color="white").convert("RGB")
        W = max(img.width, 640)
        canvas = Image.new("RGB", (W, img.height + 170), "white")
        canvas.paste(img, ((W - img.width) // 2, 100))
        d = ImageDraw.Draw(canvas)
        font = ImageFont.truetype(str(HERE.parent.parent / "fonts" / "NotoSansTC-Bold.otf"), 34)
        small = ImageFont.truetype(str(HERE.parent.parent / "fonts" / "NotoSansTC-Regular.otf"), 22)
        d.text((W // 2, 50), "用手機相機掃這個，打開蝦爆 APP", font=font, fill="black", anchor="mm")
        d.text((W // 2, img.height + 125), "手機要跟這台電腦連同一個 Wi-Fi", font=small, fill="#555", anchor="mm")
        DATA.mkdir(parents=True, exist_ok=True)
        out = DATA / "手機掃這個.png"
        canvas.save(out)
        if os.name == "nt":
            os.startfile(out)  # noqa: S606
        print(f"QR Code 圖：{out}")
    except Exception as e:  # noqa: BLE001
        print(f"（QR Code 圖做不出來：{e}，請直接在手機輸入上面的網址）")


def main(argv=None) -> int:
    global TOKEN
    ap = argparse.ArgumentParser(description="蝦爆 APP 第一版（手機網頁）")
    ap.add_argument("table", nargs="?", type=Path, help="（選用）先載入的商品表")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0＝同 Wi-Fi 的手機可連；127.0.0.1＝只有這台電腦")
    ap.add_argument("--http", action="store_true", help="不用 https（手機就不能用「一鍵分享」，只能下載影片）")
    ap.add_argument("--open-qr", action="store_true", help="在電腦上打開一張 QR Code 圖，手機掃了就連上")
    ap.add_argument("--no-app", action="store_true", help="不開手機 APP 連接埠與自動尋找廣播")
    ap.add_argument("--token", help="自訂密碼（預設每次啟動隨機產生；固定的話手機可以加到主畫面）")
    a = ap.parse_args(argv)
    TOKEN = a.token or read_state().get("token") or secrets.token_urlsafe(8)
    write_state(token=TOKEN)
    if a.table:
        load_table(a.table)
    elif read_state().get("table") and Path(read_state()["table"]).exists():
        load_table(Path(read_state()["table"]))
    if port_busy(a.port):
        print("蝦爆已經在這台電腦背景執行中，不用再開。手機直接打開「蝦爆」APP 即可。")
        if a.open_qr:  # 還是給手機網址／QR Code（用 Chrome「加到主畫面」的備案）
            url = f"{'http' if a.http else 'https'}://{lan_ip()}:{a.port}/?t={TOKEN}"
            print(f"手機網頁版：{url}")
            show_qr(url)
        return 0
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    host = lan_ip() if a.host == "0.0.0.0" else a.host
    scheme = "http"
    if not a.http:
        try:
            cert, key = make_cert(host)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert, key)
            srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
            scheme = "https"
        except Exception as e:  # noqa: BLE001
            print(f"提醒：https 開不起來（{e}），改用 http；手機將不能用「一鍵分享」，只能下載影片")
    threading.Thread(target=scheduler, daemon=True).start()
    if a.host == "0.0.0.0" and not a.no_app:
        try:  # 手機 APP 專用（http，同一個 Wi-Fi 才連得到；仍要密碼）
            app_srv = ThreadingHTTPServer(("0.0.0.0", APP_PORT), Handler)
            threading.Thread(target=app_srv.serve_forever, daemon=True).start()
            threading.Thread(target=beacon, daemon=True).start()
            print(f"手機「蝦爆」APP：打開就會自動找到這台電腦（{host}:{APP_PORT}）")
        except OSError as e:
            print(f"提醒：手機 APP 連接埠 {APP_PORT} 開不起來（{e}）")
    print("蝦爆 APP 已啟動。用手機（同一個 Wi-Fi）打開：")
    print(f"  {scheme}://{host}:{a.port}/?t={TOKEN}")
    print("（網址裡的 t=… 是密碼，不要給別人；關掉這個視窗 APP 就停止）")
    if scheme == "https":
        print("第一次打開手機會說「連線不是私人連線」：這是自己電腦的憑證，按「進階」→「繼續前往」即可。")
    if not tts.available():
        print("提醒：還沒安裝 AI 配音模型，請先執行安裝（Windows：雙擊「Windows安裝.bat」）")
    if a.open_qr:
        show_qr(f"{scheme}://{host}:{a.port}/?t={TOKEN}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
