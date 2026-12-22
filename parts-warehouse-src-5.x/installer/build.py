# -*- coding: utf-8 -*-
"""把 dist/TuangParts 打成安装包 TuangParts-<版本>-Setup.exe（Inno Setup 6）。

需要本机装 Inno Setup 6（只是构建机要，用户不用）：找 ISCC.exe 的顺序是
环境变量 ISCC → %LOCALAPPDATA%/Programs/Inno Setup 6 → Program Files (x86)。

产物：
  installer/out/TuangParts-<版本>-Setup.exe
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # tuangparts/
sys.path.insert(0, str(ROOT))
from warehouse.app_version import VERSION  # noqa: E402

HERE = ROOT / "installer"
DIST = ROOT / "dist" / "TuangParts"
STAGE = HERE / "payload"
OUT = HERE / "out"
ISCC_CANDIDATES = [
    os.environ.get("ISCC", ""),
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
]

CLEAN_SETTINGS = {
    "data_dir": "",
    "theme": "dark",
    "background": "",
    "bg_brightness": 100,
    "bg_opacity": 100,
    "card_opacity": 100,
    "bg_fill": "cover",
    "font_size": 100,
    "dark_strength": 72,
    "font_family": "system",
    "accent": "",
    "ai": {"provider": "online", "base_url": "https://api.deepseek.com", "api_key": "", "model": "deepseek-chat"},
}

README = """TuangParts {v}（仪器台界面）
=====================================

这是什么
  一个本地电子元器件库存工具：分类库存、BOM 匹配、出入账本、品牌库、低库存提醒、
  数据包备份/恢复。数据全部存在本机 data 目录里的 Excel（可以直接用 WPS/Excel 打开）。

怎么启动
  桌面或开始菜单里的 TuangParts 快捷方式。桌面版不占用任何网络端口。

数据在哪
  <安装目录>\\data
    · 每个子分类一个 .xlsx
    · settings.json（主题/AI 配置；不含你的 API Key 时应重新填写）
    · BOM清单\\、未分类\\、ledger.jsonl（出入账本）、backups\\（清空/迁移前的自动备份）等
  设置 → 数据路径 里可以改成别的位置（例如放到网盘同步目录）。

升级与卸载
  · 直接运行新版安装包即可升级（会提示关闭正在运行的 TuangParts）：
    程序文件会更新，data 目录原样保留。
  · 卸载：Windows 设置 → 应用 → TuangParts。卸载完会问是否删除 data，默认保留。

关于 AI
  · AI 解析需要自己在「设置 → AI」填接口地址和 Key（DeepSeek/智谱/OpenAI 兼容，
    也支持本地 Ollama）。不配 AI 也能用「规则解析」入库。
  · 5.0 起不再有图片/摄像头识别和线上同步。

撤回
  · 每次改库存都在「出入账本」记一条，可在「最近操作」或账本里整笔/部分撤回。
  · 5.0 之前的旧记录只显示、不能撤回。
"""


def run(cmd: list[str]) -> None:
    print(">", " ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True)


def build_stage() -> None:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    shutil.copytree(DIST, STAGE, ignore=shutil.ignore_patterns("logs", "__pycache__", "*.pyc"))
    data = STAGE / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "settings.json").write_text(json.dumps(CLEAN_SETTINGS, ensure_ascii=False, indent=2), encoding="utf-8")
    (data / "README.md").write_text("# data 目录\n\n库存 Excel、BOM 清单、账本与设置都在这里。\n", encoding="utf-8")
    (STAGE / "使用说明.txt").write_text(README.format(v=VERSION), encoding="utf-8")


def find_iscc() -> Path | None:
    return next((Path(p) for p in ISCC_CANDIDATES if p and Path(p).is_file()), None)


def main() -> int:
    iscc = find_iscc()
    if not iscc:
        print("找不到 Inno Setup 6 的 ISCC.exe（可用环境变量 ISCC 指定）")
        return 2
    if not (DIST / "TuangParts.exe").exists():
        print(f"缺少 {DIST}，先跑 PyInstaller tuangparts.spec")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    build_stage()
    run([str(iscc), "/Q", f"/DVERSION={VERSION}", str(HERE / "TuangParts.iss")])
    final = OUT / f"TuangParts-{VERSION}-Setup.exe"
    print(f"安装包 : {final}  ({final.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
