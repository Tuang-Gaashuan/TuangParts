# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置：onedir + 窗口模式，把 web/ 一起打进去。
#
# 关键点：
# - windowed：桌面应用不要黑框；代价是没有 stdout，所以 app.py 自己把日志写进 logs/app.log，
#   并且不用 `flask run`（它启动横幅写日志会在无控制台时抛 OSError 22）。
# - collect_all('webview')：pywebview 的 EdgeChromium 后端要带上 clr/webview2 相关资源。
# - warehouse 是普通包，PyInstaller 会自动收集，但显式 hiddenimports 能防漏。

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
    [],
    exclude_binaries=True,
    name="TuangParts",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "installer" / "app.ico"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="TuangParts",
)
