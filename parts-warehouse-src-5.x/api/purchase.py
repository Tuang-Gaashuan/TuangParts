# -*- coding: utf-8 -*-
"""淘宝采购：搜索、读已买订单（订单入库走 /api/intake/parse source=orders），导出采购清单。"""
import json
import os
from datetime import datetime

from flask import Blueprint, jsonify, request

from api import body, ctx, fail, ok
from warehouse import order_import, taobao

bp = Blueprint("purchase", __name__)


def _kw():
    return str(body().get("keyword") or "").strip()


@bp.get("/api/taobao/status")
def status():
    return jsonify(taobao.status())


@bp.post("/api/taobao/open")
def open_search():
    return jsonify(taobao.open_search(_kw())) if _kw() else fail("缺少搜索关键词")


@bp.post("/api/taobao/search")
def search():
    return jsonify(taobao.search(_kw())) if _kw() else fail("缺少搜索关键词")


@bp.post("/api/taobao/orders")
def orders():
    if request.files:
        file = next(iter(request.files.values()))
        items = order_import.read_file(file.read(), file.filename or "")
        note = ""
    elif "text" in body():
        items = order_import.read_text(str(body().get("text") or ""))
        note = ""
    else:
        result = taobao.read_orders()
        if not result.get("ok") or not result.get("items"):
            return fail(result.get("error") or result.get("note") or "没有读到订单，请改用粘贴或表格导入。")
        items = result["items"]
        note = result.get("note", "")
    return ok(items=order_import.annotate(ctx().data_dir, items), count=len(items), note=note)


@bp.post("/api/purchase/export")
def export():
    """缺料清单写成 data/采购清单/采购清单-<时间>.txt（带淘宝搜索链接）+ 同名 .json。"""
    items = body().get("items") or []
    if not items:
        return fail("清单为空")
    now = datetime.now()
    out_dir = os.path.join(ctx().data_dir, "采购清单")
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.join(out_dir, f"采购清单-{now:%Y%m%d-%H%M%S}")
    lines = [f"TuangParts 采购清单 · {now:%Y-%m-%d %H:%M}", f"共 {len(items)} 项", ""]
    for i, it in enumerate(items, 1):
        name, pkg, spec, qty = (str(it.get(k) or "").strip() for k in ("name", "package", "spec", "qty"))
        lines.append(" ".join(x for x in (f"{i}.", name, it.get("brand"), pkg, spec,it.get("code"), f"× {qty}") if x))
        lines.append(f"   淘宝: {taobao.search_url(' '.join(x for x in (name, pkg, spec) if x))}")
    with open(stem + ".txt", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(stem + ".json", "w", encoding="utf-8") as f:
        json.dump({"items": items, "created": now.isoformat(timespec="seconds")}, f, ensure_ascii=False, indent=2)
    return ok(path=stem + ".txt", count=len(items))
