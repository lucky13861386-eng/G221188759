"""蝦皮短影音全自動產生器：商品表 → 成品 mp4＋說明文字。

不登入、不爬、不上傳蝦皮；上傳端見 uploaders.py（預留介面）。
"""
from pathlib import Path
import sys

TOOL_DIR = Path(__file__).resolve().parent.parent
SCRIPT_TOOL = TOOL_DIR.parent / "shopee-video-script"
if str(SCRIPT_TOOL) not in sys.path:
    sys.path.insert(0, str(SCRIPT_TOOL))


def _ensure_ffmpeg_on_path() -> None:
    """Windows 裝好的 ffmpeg 不一定在 PATH 上：讀安裝程式記下的位置。"""
    import os
    import shutil
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return
    cands = []
    f = TOOL_DIR / "data" / "ffmpeg_dir.txt"
    if f.exists():
        cands.append(f.read_text(encoding="utf-8").strip())
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cands.append(str(Path(local) / "Microsoft" / "WinGet" / "Links"))
    for d in cands:
        if d and Path(d).exists():
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            if shutil.which("ffmpeg"):
                return
    try:
        import static_ffmpeg
        static_ffmpeg.add_paths()
    except Exception:  # noqa: BLE001
        pass


_ensure_ffmpeg_on_path()
