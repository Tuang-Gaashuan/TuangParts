# -*- mode: python ; coding: utf-8 -*-
# 可选单文件版。启动时展开 OCR 和 WebView 资源，好友服务使用 --friends-window。
from pathlib import Path
ROOT = Path(SPECPATH).resolve()
ONEFILE = True
exec(compile((ROOT / "installer" / "freeze.py").read_bytes(), "freeze.py", "exec"))
