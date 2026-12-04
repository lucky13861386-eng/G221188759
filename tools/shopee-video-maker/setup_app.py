#!/usr/bin/env python3
"""蝦爆 APP 安裝（Windows／Mac／Linux 共用）。Windows 請直接雙擊 repo 最外層的「Windows安裝.bat」。

做的事：
  1. 安裝需要的 Python 套件（全部免費開源）
  2. 找到 ffmpeg（影片合成工具），找不到就自動下載
  3. 下載 AI 配音模型（約 380MB，只有第一次）
  4. Windows：在桌面建立「蝦爆 APP」捷徑，並設定「開機自動在背景執行」（手機 APP 才找得到電腦）
  5. 自我檢查
重跑沒關係，已經裝好的會略過。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
MODELS = HERE / "models"
DATA = HERE / "data"
IS_WIN = os.name == "nt"
MODEL_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1"
MODEL_FILES = ["kokoro-v1.1-zh.onnx", "voices-v1.1-zh.bin"]

BASE_PKGS = ["openpyxl", "pillow", "numpy", "opencv-python-headless<5", "rapidocr-onnxruntime",
             "cryptography", "qrcode"]
TTS_DEPS = ["onnxruntime", "soundfile", "pypinyin", "pypinyin-dict", "cn2an", "addict", "regex",
            "espeakng-loader", "phonemizer-fork"]


for _s in (sys.stdout, sys.stderr):  # Windows 命令視窗印中文
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


def say(msg: str) -> None:
    print(msg, flush=True)


def pip(*args: str) -> bool:
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--quiet", *args]
    r = subprocess.run(cmd)
    if r.returncode != 0 and not IS_WIN:
        r = subprocess.run(cmd + ["--break-system-packages"])
    return r.returncode == 0


def install_packages() -> bool:
    say("\n== 1/5 安裝 Python 套件（第一次約 3～10 分鐘）")
    ok = pip(*BASE_PKGS)
    try:
        import jieba  # noqa: F401
    except ImportError:
        if not pip("jieba"):
            # 有些環境 jieba 編不起來；它是純 Python，直接放進 site-packages
            with tempfile.TemporaryDirectory() as td:
                subprocess.run([sys.executable, "-m", "pip", "download", "--quiet", "--no-deps", "jieba", "-d", td])
                tgz = next(Path(td).glob("jieba-*.tar.gz"), None)
                if tgz:
                    with tarfile.open(tgz) as t:
                        t.extractall(td)
                    src = next(Path(td).glob("jieba-*/jieba"))
                    import site
                    shutil.copytree(src, Path(site.getsitepackages()[-1]) / "jieba", dirs_exist_ok=True)
    ok &= pip("--no-deps", "kokoro-onnx")
    ok &= pip("--no-deps", "--ignore-requires-python", "misaki==0.9.4")
    ok &= pip(*TTS_DEPS)
    say("   套件 OK" if ok else "   !! 有套件沒裝好，請把上面的錯誤訊息截圖給 Claude")
    return ok


def _winget_ffmpeg_dirs() -> list[Path]:
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    out = [local / "Microsoft" / "WinGet" / "Links"]
    pk = local / "Microsoft" / "WinGet" / "Packages"
    if pk.exists():
        out += [p.parent for p in pk.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe")]
    return out


def find_ffmpeg() -> Path | None:
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return Path(shutil.which("ffmpeg")).parent
    if IS_WIN:
        for d in _winget_ffmpeg_dirs():
            if (d / "ffmpeg.exe").exists() and (d / "ffprobe.exe").exists():
                return d
    return None


def setup_ffmpeg() -> bool:
    say("\n== 2/5 影片合成工具 ffmpeg")
    d = find_ffmpeg()
    if d is None and IS_WIN and shutil.which("winget"):
        say("   用 winget 安裝 ffmpeg…")
        subprocess.run(["winget", "install", "-e", "--id", "Gyan.FFmpeg", "--scope", "user",
                        "--accept-source-agreements", "--accept-package-agreements"])
        d = find_ffmpeg()
    if d is None:
        say("   改用 static-ffmpeg 自動下載…")
        if pip("static-ffmpeg"):
            try:
                import static_ffmpeg
                static_ffmpeg.add_paths()
                d = find_ffmpeg()
            except Exception as e:  # noqa: BLE001
                say(f"   static-ffmpeg 失敗：{e}")
    if d is None:
        say("   !! 找不到 ffmpeg。Windows：到 https://www.gyan.dev/ffmpeg/builds/ 下載 release full，解壓縮後把 bin 資料夾路徑告訴 Claude")
        return False
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "ffmpeg_dir.txt").write_text(str(d), encoding="utf-8")
    say(f"   ffmpeg OK：{d}")
    return True


def download_models() -> bool:
    say("\n== 3/5 下載 AI 配音模型（約 380MB，只有第一次）")
    MODELS.mkdir(parents=True, exist_ok=True)
    ok = True
    for name in MODEL_FILES:
        dest = MODELS / name
        if dest.exists() and dest.stat().st_size > 1_000_000:
            say(f"   {name} 已經有了")
            continue
        tmp = dest.with_suffix(dest.suffix + ".part")
        try:
            with urllib.request.urlopen(f"{MODEL_BASE}/{name}", timeout=60) as r, tmp.open("wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                got, last = 0, -1
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    pct = int(got * 100 / total) if total else 0
                    if pct // 10 != last:
                        last = pct // 10
                        say(f"   {name}：{pct}%")
            tmp.replace(dest)
        except Exception as e:  # noqa: BLE001
            ok = False
            say(f"   !! 下載 {name} 失敗：{e}（網路不穩的話，重新雙擊安裝檔即可續裝）")
            tmp.unlink(missing_ok=True)
    return ok


def make_shortcut() -> None:
    say("\n== 4/5 建立桌面捷徑")
    if not IS_WIN:
        say("   不是 Windows，略過")
        return
    target = REPO / "啟動蝦爆APP.bat"
    ps = (
        "$d=[Environment]::GetFolderPath('Desktop');"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d '蝦爆 APP.lnk'));"
        f"$s.TargetPath='{target}';$s.WorkingDirectory='{REPO}';"
        "$s.IconLocation='%SystemRoot%\\System32\\imageres.dll,18';$s.Save()"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps])
    say("   桌面多了「蝦爆 APP」圖示" if r.returncode == 0 else f"   !! 捷徑沒建好，之後直接雙擊 {target.name} 也可以")


def make_autostart(start_now: bool = True) -> None:
    """Windows 開機自動在背景執行蝦爆引擎（沒有視窗）。手機「蝦爆」APP 會自動找到這台電腦。"""
    if not IS_WIN:
        return
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    if not startup.is_dir():
        say("   !! 找不到「啟動」資料夾，略過開機自動執行")
        return
    py = Path(sys.executable)
    if py.name.lower() == "pythonw.exe":
        py = py.with_name("python.exe")
    app = HERE / "app.py"
    vbs = startup / "XiaBao.vbs"
    vbs.write_text(
        'Set sh = CreateObject("WScript.Shell")\r\n'
        f'sh.CurrentDirectory = "{REPO}"\r\n'
        'sh.Environment("PROCESS")("PYTHONUTF8") = "1"\r\n'
        f'sh.Run """{py}"" ""{app}""", 0, False\r\n',
        encoding="utf-16",
    )
    say("   已設定：電腦開機後蝦爆會自動在背景執行（不會跳視窗）")
    if start_now:
        subprocess.Popen(["wscript", str(vbs)])
        say("   蝦爆已在背景啟動，手機打開「蝦爆」APP 就會自動連上")


def self_check() -> bool:
    say("\n== 5/5 自我檢查")
    code = (
        "import sys; sys.path.insert(0, r'%s');"
        "import maker; from maker import tts, checks;"
        "import shutil;"
        "print('   AI 配音：', 'OK' if tts.available() else '沒裝好（影片會只有字幕＋音樂）');"
        "print('   QR Code 檢查：', 'OK' if checks._qr_detector() else '沒裝好');"
        "print('   浮水印／網址檢查：', 'OK' if checks._ocr_engine() else '沒裝好');"
        "print('   ffmpeg：', 'OK' if shutil.which('ffmpeg') else '找不到')"
    ) % HERE
    r = subprocess.run([sys.executable, "-W", "ignore", "-c", code])
    return r.returncode == 0


def main() -> int:
    if "--autostart" in sys.argv:  # 只設定開機自動執行（給「更新蝦爆.bat」用）
        make_autostart()
        return 0
    say(f"蝦爆 APP 安裝　Python {sys.version.split()[0]}　{sys.executable}")
    if sys.version_info < (3, 10):
        say("!! 需要 Python 3.10 以上")
        return 1
    ok = install_packages()
    ok &= setup_ffmpeg()
    ok &= download_models()
    make_shortcut()
    make_autostart()
    self_check()
    say("\n安裝完成！" if ok else "\n安裝有部分沒完成，請看上面 !! 的訊息（可以截圖給 Claude）。")
    if IS_WIN:
        say("下一步：手機安裝「蝦爆」APP（xiabao.apk），打開就會自動連上這台電腦。")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
