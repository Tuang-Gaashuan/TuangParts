# -*- coding: utf-8 -*-
"""设置、AI 测试、数据管理（统计/导出/导入/清空）、应用内更新、打开文件。"""
import os
import shutil
import sys
import threading
import time
from pathlib import Path

from flask import Blueprint, request

from api import app_dir, body, ctx, fail, ok
from warehouse import app_version, bom_lists, brands, config, ledger, llm, packfile, tables, updater
from warehouse import settings as settings_mod
from warehouse.inventory import Op
from warehouse.tables import UNCAT
from warehouse.util import backup_zip

bp = Blueprint("system", __name__)

# 「全部清空」也不动的东西：设置、背景图、导出包、备份、界面状态
KEEP = {"settings.json", "backgrounds", "exports", "backups", "ui_state.json", "README.md"}


def _settings_view(c):
    return {**settings_mod.public_view(c.settings), "resolved_data_dir": c.data_dir}


@bp.get("/api/health")
def health():
    return ok(version=app_version.VERSION)


@bp.get("/api/settings")
def get_settings():
    return ok(settings=_settings_view(ctx()))


@bp.post("/api/settings")
def post_settings():
    settings_mod.save_settings(str(app_dir()), body())
    return ok(settings=_settings_view(ctx()))


@bp.post("/api/settings/background")
def upload_background():
    f = request.files.get("file")
    if not f:
        return fail("没有收到图片")
    rel = f"backgrounds/{int(time.time())}-{config.safe_filename(os.path.basename(f.filename or 'bg.png'))}"
    target = Path(ctx().data_dir) / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    f.save(str(target))
    settings_mod.save_settings(str(app_dir()), {"background": rel})
    return ok(background=rel)


@bp.post("/api/settings/ai/test")
def ai_test():
    c = ctx()
    if not c.ai:
        return fail(llm.NOT_CONFIGURED)
    return ok(reply=llm.ping(c.ai))


@bp.get("/api/settings/ai/ollama-models")
def ollama_models():
    return ok(**llm.ollama_models(ctx().settings.get("ai", {}).get("base_url") or llm.OLLAMA_URL))


# ── 数据管理 ──
@bp.get("/api/data/stat")
def data_stat():
    c = ctx()
    tabs = tables.all_tables(c.data_dir, with_uncat=True)
    return ok(subs=len([s for s in tabs if s != UNCAT]), kinds=sum(len(r) for s, r in tabs.items() if s != UNCAT),
              uncat=len(tabs.get(UNCAT, [])), bom_lists=len(bom_lists.list_lists(c.data_dir)),
              ledger=len(ledger.query(c.data_dir, limit=10 ** 9)), data_dir=c.data_dir)


@bp.post("/api/data/export")
def data_export():
    return ok(**packfile.export_package(ctx().data_dir, str(body().get("out_dir") or "")))


@bp.post("/api/data/import")
def data_import():
    f = request.files.get("file")
    if not f:
        return fail("没有收到数据包")
    c = ctx()
    res = packfile.import_package(c.data_dir, f.read())
    brands.invalidate(c.data_dir)
    return ok(**res)


@bp.post("/api/data/clear")
def data_clear():
    """records=账本；unclassified=未分类（记账本，可撤回）；inventory=库存表+未分类+账本；all=再加 BOM 清单等。
    除 unclassified 外都先整体打包到 data/backups。"""
    c = ctx()
    d = Path(c.data_dir)
    scope = body().get("scope", "")
    if scope == "records":
        bk = ledger.clear(c.data_dir)
        return ok(backup=bk, message="账本已清空")
    if scope == "unclassified":
        op = Op(c.data_dir, "删除", "清空未分类", "manual")
        op.clear(UNCAT)
        return ok(record=op.commit(), message="未分类已清空（可在账本里撤回）")
    if scope not in ("inventory", "all"):
        return fail(f"未知的清理范围：{scope!r}")
    keep = KEEP | ({bom_lists.DIR_NAME, "采购清单", "品牌库.xlsx"} if scope == "inventory" else set())
    victims = [p for p in d.iterdir() if p.name not in keep]
    bk = backup_zip(c.data_dir, scope, [str(p) for p in victims])
    for p in victims:
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    brands.invalidate(c.data_dir)
    what = "库存已清空（BOM 清单和设置保留）" if scope == "inventory" else "数据已全部清空（设置保留）"
    return ok(backup=bk, message=what + (f"，备份在 {bk}" if bk else ""))


# ── 更新 ──
@bp.get("/api/update")
def update_info():
    return ok(version=app_version.VERSION, **updater.info(app_dir()))


@bp.get("/api/update/latest")
def update_latest():
    return ok(**app_version.check_latest_release())


@bp.post("/api/update/apply")
def update_apply():
    """用本地文件原地更新：便携版换 exe，安装版静默跑新安装包；随后程序退出。"""
    src = Path(str(body().get("path") or "").strip().strip('"'))
    if not src.is_file():
        return fail(f"文件不存在：{src}")
    info = updater.info(app_dir())
    if info["mode"] == "source":
        return fail("源码模式不支持自更新")
    if info["mode"] == "installed":
        if "setup" not in src.name.lower():
            return fail("安装版请选择新的安装包（文件名含 Setup 的 .exe）")
        res = updater.schedule_setup(Path(info["exe"]), src, Path(info["dir"]), os.getpid())
    else:
        res = updater.schedule_replace(Path(info["exe"]), src, os.getpid())
    if not res.get("ok"):
        return fail(res.get("error") or res.get("message") or "更新失败")
    threading.Thread(target=lambda: (time.sleep(0.8), os._exit(0)), daemon=True).start()
    return ok(mode=res.get("mode"), message="程序即将退出完成替换，随后请重新打开 TuangParts")


@bp.post("/api/open")
def open_path():
    """用系统默认程序打开数据目录里的文件/文件夹（导出的品牌汇总、采购清单等）。"""
    root = Path(ctx().data_dir).resolve()
    target = Path(str(body().get("path") or root)).resolve()
    if not target.is_relative_to(root) or not target.exists():
        return fail("只能打开数据目录里已存在的文件")
    if sys.platform != "win32":
        return fail("仅 Windows 支持")
    os.startfile(str(target))  # noqa: S606
    return ok()
