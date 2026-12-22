# -*- coding: utf-8 -*-
"""元件操作：每个请求 = 一个 Op = 一条账本。元件一律按 key（名称, 品牌, 封装, 规格[, 库位]）定位。"""
from flask import Blueprint

from api import body, ctx, ok
from warehouse.inventory import Op, OpError
from warehouse.util import parse_qty, units

bp = Blueprint("items", __name__)


def _keys(b: dict) -> list:
    keys = b.get("keys") or ([b["key"]] if b.get("key") else [])
    if not keys:
        raise OpError("没有选中元件")
    return keys


def _done(op: Op):
    return ok(record=op.commit())


@bp.post("/api/items/add")
def add():
    b = body()
    op = Op(ctx().data_dir, "入库", b.get("reason") or "手动新增", "manual")
    op.add(b.get("sub", ""), b.get("item") or {})
    return _done(op)


@bp.post("/api/items/update")
def update():
    b = body()
    op = Op(ctx().data_dir, "调整", b.get("reason") or "修改字段", "manual")
    op.update(b.get("sub", ""), b.get("key") or [], b.get("fields") or {}, merge=bool(b.get("merge")),
              move_staple=b.get("moveStaple") is not False)
    return _done(op)


@bp.post("/api/items/delete")
def delete():
    b = body()
    op = Op(ctx().data_dir, "删除", b.get("reason") or "", "manual")
    for k in _keys(b):
        op.remove(b.get("sub", ""), k)
    return _done(op)


@bp.post("/api/items/move")
def move():
    b = body()
    op = Op(ctx().data_dir, "移动", b.get("reason") or f"移到「{b.get('dst', '')}」", "manual")
    for k in _keys(b):
        op.move(b.get("src", ""), k, b.get("dst", ""), b.get("fields") or None,
                move_staple=b.get("moveStaple") is not False)
    return _done(op)


@bp.post("/api/stock")
def stock():
    """{direction: in|out, lines: [{sub, key, qty}], reason, source}；单条出入库和 BOM 批量出库共用。"""
    b = body()
    if b.get("direction") not in ("in", "out"):
        raise OpError("请选择入库或出库")
    out = b.get("direction") == "out"
    lines = b.get("lines") or []
    if not lines:
        raise OpError("没有要出入库的数量")
    op = Op(ctx().data_dir, "出库" if out else "入库", b.get("reason") or "", b.get("source") or "manual")
    for ln in lines:
        q = units(ln.get("qty"))
        op.adjust(ln.get("sub", ""), ln.get("key") or [], -q if out else q)
    return _done(op)


@bp.post("/api/table/merge-duplicates")
def merge_duplicates():
    sub = body().get("sub", "")
    op = Op(ctx().data_dir, "调整", f"合并「{sub}」重复行", "manual")
    n = op.merge_duplicates(sub)
    return ok(merged=n, record=op.commit())


@bp.post("/api/table/delete")
def table_delete():
    sub = body().get("sub", "")
    op = Op(ctx().data_dir, "删除", f"清空「{sub}」", "manual")
    op.clear(sub)
    return _done(op)
