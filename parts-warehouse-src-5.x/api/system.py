# -*- coding: utf-8 -*-
"""设置、AI 测试、数据管理（统计/导出/导入/清空）、应用内更新、打开文件。"""
import os
import shutil
import sys
import threading
import time
from pathlib import Path

from flask import Blueprint, request, g

from api import app_dir, body, ctx, fail, ok
from warehouse import app_version, bom_lists, brands, config, ledger, llm, packfile, tables, updater, restore
from warehouse import settings as settings_mod
from warehouse.inventory import Op
from warehouse.tables import UNCAT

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
    if g.get("social") and "data_dir" in body():
        return fail("请先退出账号，再变更仓库根目录")
    if "data_dir" in body():
        val = str(body().get("data_dir") or "").strip()
        dest = Path(val).resolve() if val else app_dir()/"data"
        if any(name.lower() in (".accounts", ".friends") for name in dest.parts):
            return fail("请选择仓库根目录，账号子目录由登录自动切换")
        if dest.exists() and not dest.is_dir():
            return fail("请选择文件夹")
        dest.mkdir(parents=True, exist_ok=True)
    settings_mod.save_settings(str(app_dir()), body())
    if "data_dir" in body():
        g.profile_root = os.path.abspath(os.environ.get("TUANGPARTS_DATA_DIR") or settings_mod.resolve_data_dir(str(app_dir())))
    return ok(settings=_settings_view(ctx()))


@bp.post("/api/settings/background")
def upload_background():
    f = request.files.get("file")
    if not f:
        return fail("没有收到图片")
    rel = f"backgrounds/{int(time.time())}-{config.safe_filename(os.path.basename(f.filename or 'bg.png'))}"
    target = Path(g.base_root) / rel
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
              ledger=len(ledger.query(c.data_dir, limit=10 ** 9)), data_dir=c.data_dir, points=restore.points(c.data_dir))


@bp.post("/api/data/point")
def save_point():
    return ok(**restore.create(ctx().data_dir))


@bp.post("/api/data/restore")
def restore_point():
    payload=body()
    return ok(**restore.apply(ctx().data_dir,payload.get("name"),payload.get("digest","")))


@bp.post("/api/data/export")
def data_export():
    return ok(**packfile.export_package(ctx().data_dir, str(body().get("out_dir") or "")))


@bp.post("/api/data/import")
def data_import():
    f = request.files.get("file")
    if not f:
        return fail("没有收到数据包")
    c = ctx()
    res = packfile.import_package(c.data_dir, f.read(), request.form.get("preview") == "1", request.form.get("digest",""))
    brands.invalidate(c.data_dir)
    return ok(**res)


@bp.post("/api/data/guest")
def import_guest():
    """从登录前的游客区复制业务表。必须明确预览和确认，源文件不动。"""
    import io
    import zipfile
    from warehouse import transaction,workspace
    if not g.get("social"):
        return fail("请先打开目标账号仓库")
    dest=ctx().data_dir
    root=Path(g.base_root)
    if Path(dest).resolve()==root.resolve():
        return fail("已在使用本机原仓库，无需再复制")
    state=workspace.read(dest)
    if (tables.all_tables(dest,with_uncat=True) or bom_lists.list_lists(dest)
            or state.get("holds") or state.get("outbox") or state.get("shares")):
        return fail("快捷复制仅用于空账号仓库，已有数据请用数据包预览合并")
    b=body()
    if not b.get("preview") and not b.get("digest"):
        return fail("请先核对游客仓库预览")
    data=io.BytesIO()
    with transaction.writer(str(root)):
        files=[Path(tables.path(root,sub)) for sub in tables.all_tables(str(root),with_uncat=True)]
        files.extend(Path(row["_path"]) for row in bom_lists._all_xlsx(str(root)))
        if not files:
            return fail("当前游客仓库没有可复制的库存或 BOM")
        if sum(f.stat().st_size for f in files)>packfile.MAX_BYTES:
            return fail("文件总量超过 200 MB，请使用数据包分批导入")
        with zipfile.ZipFile(data,"w",zipfile.ZIP_DEFLATED) as z:
            for f in sorted(files):
                if not f.resolve().is_relative_to(root.resolve()):
                    return fail("检测到外部文件，请核对游客目录")
                z.write(f,f.relative_to(root).as_posix())
        held=bool(workspace.read(root).get("holds"))
    result=packfile.import_package(dest,data.getvalue(),bool(b.get("preview")),b.get("digest",""))
    brands.invalidate(dest)
    return ok(**result,guest_held=held)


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
    from warehouse import workspace
    extra = workspace.read(c.data_dir)
    if extra.get("holds") or extra.get("outbox") or extra.get("shares"):
        return fail("存在预留或共享箱物料，请先释放预留并取回共享物料")
    victims = [Path(tables.path(d, sub)) for sub in tables.physical_subs() + [UNCAT]]
    victims += [d / ledger.NAME]
    if scope == "all":
        victims += [d / "workspace.json"]
        victims += [Path(x["_path"]) for x in bom_lists._all_xlsx(c.data_dir)]
        victims += [d / bom_lists.LEGACY_NAME, d / "品牌库.xlsx"]
        victims += [x for x in (d / "采购清单").glob("采购清单-*") if x.suffix in (".txt", ".json")]
    victims = [p for p in set(victims) if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(d.resolve())]
    bk = restore.create(c.data_dir,"清理前")["path"] if victims else ""
    from warehouse.transaction import protect
    with protect(d,victims):
        for p in victims:
            p.unlink()
        if scope=="all":
            proof={k:extra[k] for k in ("cloud_receipts","share_revision") if k in extra}
            if proof:
                workspace.save(c.data_dir,proof)
    brands.invalidate(c.data_dir)
    what = "库存已清空（BOM 清单和设置保留）" if scope == "inventory" else "数据已全部清空（设置保留）"
    return ok(backup=bk, message=what + (f"，备份在 {bk}" if bk else ""))


# ── 更新 ──
@bp.get("/api/update")
def update_info():
    return ok(version=app_version.VERSION, folder_build=bool(getattr(sys,"frozen",False) and (app_dir() / "_internal").is_dir()), **updater.info(app_dir()))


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
    if getattr(sys,"frozen",False) and (app_dir() / "_internal").is_dir():
        return fail("目录版请整体更新程序文件，保留数据与配置，不能只替换 exe")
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
    if not target.is_relative_to(root) or not target.exists() or ".accounts" in target.relative_to(root).parts or ".friends" in target.relative_to(root).parts:
        return fail("只能打开数据目录里已存在的文件")
    if sys.platform != "win32":
        return fail("仅 Windows 支持")
    os.startfile(str(target))  # noqa: S606
    return ok()
