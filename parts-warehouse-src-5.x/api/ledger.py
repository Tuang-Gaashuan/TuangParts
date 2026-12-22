# -*- coding: utf-8 -*-
"""账本（唯一历史）与撤回；「最近操作」浮层也用 GET /api/ledger?undoable=1。"""
from flask import Blueprint

from api import arg, body, ctx, fail, ok
from warehouse import ledger, undo
from warehouse.util import parse_qty

bp = Blueprint("ledger", __name__)


@bp.get("/api/ledger")
def query():
    c = ctx()
    recs = ledger.query(c.data_dir, start=arg("start"), end=arg("end"), action=arg("action"),
                        undoable=arg("undoable") in ("1", "true"), limit=parse_qty(arg("limit", "500")) or 500)
    return ok(records=recs)


@bp.post("/api/ledger/undo")
def do_undo():
    b = body()
    if not b.get("id"):
        return fail("缺少记录 id")
    return ok(**undo.undo(ctx().data_dir, b["id"], b.get("idx")))


@bp.post("/api/ledger/clear")
def clear():
    bk = ledger.clear(ctx().data_dir)
    return ok(backup=bk, message="账本已清空" + (f"，备份在 {bk}" if bk else ""))

@bp.post("/api/ledger/restore")
def restore():
    return ok(record=undo.restore(ctx().data_dir, body().get("id")))
