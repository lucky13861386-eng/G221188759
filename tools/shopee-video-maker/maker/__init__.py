"""蝦皮短影音全自動產生器：商品表 → 成品 mp4＋說明文字。

不登入、不爬、不上傳蝦皮；上傳端見 uploaders.py（預留介面）。
"""
from pathlib import Path
import sys

TOOL_DIR = Path(__file__).resolve().parent.parent
SCRIPT_TOOL = TOOL_DIR.parent / "shopee-video-script"
if str(SCRIPT_TOOL) not in sys.path:
    sys.path.insert(0, str(SCRIPT_TOOL))
