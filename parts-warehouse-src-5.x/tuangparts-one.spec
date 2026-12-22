# -*- mode: python ; coding: utf-8 -*-
# 单文件版：双击即用，不落地 _internal 目录（每次运行解包到 %TEMP%\_MEIxxxx）。
# 体积换便利：约 25–30 MB，冷启动多 1–2 秒。

import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve()

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ROOT / "web"), "web")],
    hiddenimports=[
        "warehouse.config", "warehouse.util", "warehouse.tables", "warehouse.ledger", "warehouse.inventory",
        "warehouse.undo", "warehouse.migrate", "warehouse.llm", "warehouse.parse", "warehouse.rules",
        "warehouse.ai_fill", "warehouse.order_ai", "warehouse.withdraw_match", "warehouse.bom_lists", "warehouse.brands",
        "warehouse.packfile", "warehouse.settings", "warehouse.app_version", "warehouse.updater", "warehouse.taobao",
        "api.browse", "api.items", "api.intake", "api.outbound", "api.ledger",
        "api.purchase", "api.system",
        "werkzeug.serving", "openpyxl", "xlrd", "httpx",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "PIL", "torch", "cv2"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="TuangParts",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    icon=str(ROOT / "installer" / "app.ico"),
)
