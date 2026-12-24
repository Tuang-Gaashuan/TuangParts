"""两步复制到当前空账号仓库。只从本机登录结果定位旧仓，不接收客户端给出的路径。"""
import io
import secrets
import time
import zipfile
from pathlib import Path

from flask import g

from api import body, ctx, ok, social
from community.hub import Hub
from warehouse import bom_lists, brands, ledger, packfile, tables, transaction, workspace


def _authenticate(base, payload):
    hub = Hub(base / ".friends")
    login = hub.run("login", {"handle": payload.get("handle"), "password": payload.get("password")})
    try:
        user = login["user"]
        return social.profile_id(login["instance"], "", user["id"]), user["handle"]
    finally:
        hub.run("logout", {}, login["token"])


def _boms(root):
    # list_lists 会把历史 JSON 转成 Excel，预览时不能改动原仓库。
    if (root / bom_lists.LEGACY_NAME).exists():
        raise ValueError("仓库含旧版 BOM，请先在原账号中打开项目，完成格式转换后重试")
    return [p for p in (root / bom_lists.DIR_NAME).glob("*")
            if p.suffix.lower() == ".xlsx" and not p.name.startswith("~$")]


def has_activity(root):
    """已有业务记录的仓库用数据包核对合并，不按新仓库处理。"""
    from warehouse.workflow_ports import TuangPartsHost
    state = workspace.read(root)
    if TuangPartsHost(root).load_orders()["orders"]:
        return True
    history = Path(ledger.path(root))
    return (history.is_file() and history.stat().st_size > 0) or any(
        state.get(key) for key in ("holds", "outbox", "shares", "remaining", "projectBatches",
                                   "projectCredits", "cart", "arrivals", "receipts", "sheets", "staples"))


def _snapshot(root):
    tabs = tables.all_tables(str(root), with_uncat=True)
    boms = _boms(root)
    files = [Path(tables.path(root, sub)) for sub in tabs] + boms
    if not files:
        raise ValueError("原仓库没有可复制的库存或 BOM")
    if any(f.resolve() != f for f in files):
        raise ValueError("发现目录外的文件或链接，请核对原仓库")
    if sum(f.stat().st_size for f in files) > packfile.MAX_BYTES:
        raise ValueError("文件总量超过 200 MB，请使用数据包分批导入")
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(files):
            z.write(f, f.relative_to(root).as_posix())
    state = workspace.read(root)
    summary = dict(kinds=sum(len(rows) for sub, rows in tabs.items() if sub != tables.UNCAT),
                   uncat=len(tabs.get(tables.UNCAT, [])), bom_lists=len(boms),
                   holds=len(state.get("holds", {})), shares=len(state.get("shares", {})))
    return data.getvalue(), summary


def copy_to_empty(kind):
    session = g.get("social")
    if not session or session["user"].get("primary"):
        raise ValueError("请先打开独立的目标账号仓库")
    social.check_active(session)
    local = kind == "local-account"
    if local and (not session["url"] or session.get("offline")):
        raise ValueError("请先登录共享站个人账号，再复制旧本机仓库")
    base = Path(g.base_root).resolve()
    dest = Path(ctx().data_dir).resolve()
    if dest != base / ".accounts" / session["profile"]:
        raise ValueError("目标仓库目录不一致，请重新登录")
    payload = body()
    preview = payload.get("preview") is True
    ticket = session.pop("_copy_preview", None)
    if not preview and (not ticket or ticket["kind"] != kind or
                        ticket["expires"] <= time.monotonic() or ticket["digest"] != payload.get("digest")):
        raise ValueError("请重新预览并核对来源和目标仓库")

    # server.guard 已在目标仓库加锁。确认时必须重新检查，不能沿用预览时的空仓判断。
    if tables.all_tables(str(dest), with_uncat=True) or _boms(dest) or has_activity(dest):
        raise ValueError("快捷复制仅用于空账号仓库，已有数据请用数据包预览合并")

    root, handle = base, ""
    if local:
        pid, handle = _authenticate(base, payload) if preview else (ticket["pid"], ticket["handle"])
        root = base / ".accounts" / pid
        if not root.is_dir() or root.resolve() != root or root == dest:
            raise ValueError("无法定位独立的旧本机仓库，请核对账号和数据目录")

    with transaction.writer(str(root)):
        data, summary = _snapshot(root)
        social.check_active(session)
        if not preview and summary != ticket["summary"]:
            raise ValueError("原仓库内容已变动，请重新预览")
        # 提交前由 import_package 再校验整个源数据包和目标表快照，复用其事务和账本撤回。
        result = packfile.import_package(str(dest), data, preview, "" if preview else ticket["package"])
        if preview:
            if (result["skipped"] or result["bom_lists_skipped"] or result["changes"]
                    or result["items"] != summary["kinds"] + summary["uncat"]
                    or result["bom_lists"] != summary["bom_lists"]):
                raise ValueError("原仓库有重复或无法识别的文件，请核对后再复制")
            # 一次性确认仅对当前会话生效，不在浏览器或会话中保存本机密码或旧登录凭据。
            ticket = dict(kind=kind, pid=root.name, handle=handle, summary=summary,
                          expires=time.monotonic()+300, package=result["digest"], digest=secrets.token_hex(32))
            session["_copy_preview"] = ticket
            result["digest"] = ticket["digest"]
        else:
            brands.invalidate(str(dest))
    return ok(**result, source=dict(summary, handle=handle),
              target=dict(handle=session["user"]["handle"], server=session["url"],
                          kinds=0, uncat=0, bom_lists=0), guest_held=bool(not local and summary["holds"]))
