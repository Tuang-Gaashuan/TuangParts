# -*- mode: python ; coding: utf-8 -*-
# Windows 便携目录版。两份启动器共用同一份运行环境。
from pathlib import Path
ROOT = Path(SPECPATH).resolve()
ONEFILE = False
exec(compile((ROOT / "installer" / "freeze.py").read_bytes(), "freeze.py", "exec"))
