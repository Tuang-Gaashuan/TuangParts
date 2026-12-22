# -*- coding: utf-8 -*-
"""出库/BOM：需求和库存匹配（候选带 key），已保存的 BOM 清单。真正扣库存走 /api/stock。"""
from flask import Blueprint

from api import arg, body, ctx, fail, ok
from warehouse import bom_lists, withdraw_match
from warehouse.util import parse_qty

bp = Blueprint("outbound", __name__)


def _match(items: list, data_dir: str) -> dict:
    results = withdraw_match.match_items(items, data_dir)
    return {"results": results, "matched": sum(1 for r in results if r.get("candidates")), "total": len(results)}


@bp.post("/api/outbound/match")
def match():
    return ok(**_match(body().get("items") or [], ctx().data_dir))


@bp.get("/api/boms")
def boms():
    return ok(items=bom_lists.list_lists(ctx().data_dir))


@bp.get("/api/boms/get")
def bom_get():
    item = bom_lists.get_list(ctx().data_dir, arg("id"))
    if not item:
        return fail("清单不存在")
    item.pop("_path", None)
    return ok(item=item)


@bp.post("/api/boms/save")
def bom_save():
    saved = bom_lists.save_list(ctx().data_dir, body())
    return ok(id=saved.get("id", "") if isinstance(saved, dict) else "")


@bp.post("/api/boms/delete")
def bom_delete():
    if not bom_lists.delete_list(ctx().data_dir, body().get("id", "")):
        return fail("删除失败：清单不存在或文件被占用")
    return ok()


@bp.post("/api/boms/prepare")
def bom_prepare():
    """按套数放大需求量再匹配；之前保存时选的库存行带回 saved_selected，前端按 key 预选。"""
    b = body()
    c = ctx()
    item = bom_lists.get_list(c.data_dir, b.get("id", ""))
    if not item:
        return fail("清单不存在")
    copies = max(1, parse_qty(b.get("copies", 1)))
    needs, saved = [], []
    for entry in item.get("items", []):
        req = dict(entry.get("item") or {})
        req["qty"] = str(parse_qty(req.get("qty")) * copies)
        needs.append(req)
        saved.append(entry.get("selected") or {})
    res = _match(needs, c.data_dir)
    for r, s in zip(res["results"], saved):
        if s:
            r["saved_selected"] = s
    return ok(name=item.get("name", ""), **res)
