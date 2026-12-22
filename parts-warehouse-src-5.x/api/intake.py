# -*- coding: utf-8 -*-
"""入库页：解析（文本/Excel/淘宝订单 × 规则/AI）→ 预览 → 一次提交一条账本；以及单条 AI 补全。"""
from flask import Blueprint, request

from api import body, ctx, fail, ok
from warehouse import ai_fill, brands, inventory, llm, order_ai, parse

bp = Blueprint("intake", __name__)


@bp.post("/api/intake/parse")
def do_parse():
    """multipart（file）= Excel；JSON {source: text, text, mode: rules|ai} 或 {source: orders, orders: [...]}。
    统一返回 {items: [{name, brand, package, qty, spec, location, note, raw, sub}], dropped_nc, usage?}。"""
    c = ctx()
    if request.files:
        f = next(iter(request.files.values()))
        return ok(**parse.parse_excel(f.read(), f.filename or "", c.ai))
    b = body()
    if b.get("source") == "orders":
        orders = b.get("orders") or []
        res = order_ai.classify(orders, c.ai)
        kept = [o for o in orders if str(o.get("title") or "").strip()][:order_ai.MAX_ITEMS]
        return ok(items=order_ai.to_intake(kept, res.get("results") or []), dropped_nc=0,
                  mode=res.get("source", ""), note=res.get("note", ""))
    text = str(b.get("text") or "")
    if not text.strip():
        return fail("内容为空")
    if b.get("mode") == "ai":
        if not c.ai:
            return fail(llm.NOT_CONFIGURED)
        return ok(mode="ai", **parse.parse_text_ai(text, c.ai))
    return ok(mode="rules", **parse.parse_text_rules(text))


@bp.post("/api/intake/commit")
def commit():
    b = body()
    c = ctx()
    rec = inventory.intake(c.data_dir, b.get("items") or [], b.get("reason") or "", b.get("source") or "text")
    brands.invalidate(c.data_dir)
    return ok(record=rec)


@bp.post("/api/ai/fill")
def fill():
    b = body()
    c = ctx()
    if not c.ai:
        return fail(llm.NOT_CONFIGURED)
    item = ai_fill.fill(c.ai, b.get("sub") or "", str(b.get("text") or ""))
    if not item:
        return fail("AI 没有返回可用字段")
    return ok(item=item)
