# -*- coding: utf-8 -*-
"""只读浏览：分类、元件表、搜索、低库存、首页、品牌库。"""
import os
from collections import Counter
from datetime import datetime

from flask import Blueprint

from api import arg, ctx, fail, ok
from warehouse import brands, config, ledger, tables
from warehouse.tables import UNCAT
from warehouse.util import identity, parse_qty

bp = Blueprint("browse", __name__)

# 补货提醒：一级分类 → 阈值（qty < 阈值时提醒）；None = 不提醒；未列出的用默认阈值
LOW_STOCK_RULES = {"tool": None, "mcu": 2}


def _cat_name(sub: str) -> str:
    owner = config.primary_owner(sub)
    return config.CATEGORIES[owner][0] if owner else ""


def _items(sub: str, rows: list) -> list:
    dup = Counter(identity(r) for r in rows)
    return [{**tables.item_from_row(sub, r), "sub": sub, "key": list(identity(r)), "dup": dup[identity(r)] > 1}
            for r in rows]


def _low(data_dir: str, threshold: int) -> list:
    out = []
    for sub, rows in tables.all_tables(data_dir).items():
        owner = config.primary_owner(sub)
        if owner in LOW_STOCK_RULES and LOW_STOCK_RULES[owner] is None:
            continue
        th = LOW_STOCK_RULES.get(owner) or threshold
        for it in _items(sub, rows):
            q = parse_qty(it["qty"])
            if q < th:
                out.append({**it, "qty": q, "threshold": th, "cat": _cat_name(sub)})
    return sorted(out, key=lambda x: x["qty"])


@bp.get("/api/categories")
def categories():
    c = ctx()
    tabs = tables.all_tables(c.data_dir, with_uncat=True)
    cards = []
    for key, (name, subs) in config.CATEGORIES.items():
        ss = [{"name": s, "count": len(tabs.get(s, []))} for s in subs]
        cards.append({"key": key, "name": name, "count": sum(x["count"] for x in ss), "subs": ss})
    return ok(cards=cards, uncat=len(tabs.get(UNCAT, [])),
              total=sum(len(r) for s, r in tabs.items() if s != UNCAT))


@bp.get("/api/table")
def table():
    sub = arg("sub")
    if not tables.exists_sub(sub):
        return fail(f"子分类不存在：{sub}")
    c = ctx()
    rows = tables.load(c.data_dir, sub)
    fields = [{"key": k, "label": lbl} for k, lbl in zip(tables.keys(sub), tables.headers(sub))]
    return ok(sub=sub, cat=_cat_name(sub), fields=fields, items=_items(sub, rows),
              total_qty=sum(parse_qty(r[tables.QTY]) for r in rows))


@bp.get("/api/search")
def search():
    q = arg("q").lower()
    if not q:
        return ok(total=0, items=[])
    out = []
    for sub, rows in tables.all_tables(ctx().data_dir, with_uncat=True).items():
        out += [{**it, "cat": _cat_name(sub)} for it, r in zip(_items(sub, rows), rows) if q in " ".join(r).lower()]
    return ok(total=len(out), items=out[:200])


@bp.get("/api/lowstock")
def lowstock():
    return ok(items=_low(ctx().data_dir, parse_qty(arg("threshold", "10")) or 10))


@bp.get("/api/dashboard")
def dashboard():
    c = ctx()
    tabs = tables.all_tables(c.data_dir, with_uncat=True)
    formal = {s: r for s, r in tabs.items() if s != UNCAT}
    stats = {"kinds": sum(len(r) for r in formal.values()), "subs": len(formal),
             "qty": sum(parse_qty(x[tables.QTY]) for r in formal.values() for x in r),
             "uncat": len(tabs.get(UNCAT, []))}
    low = _low(c.data_dir, 10)
    return ok(stats=stats, recent=ledger.query(c.data_dir, limit=8), low=low[:8], low_count=len(low))


# ── 品牌库 ──
@bp.get("/api/brands")
def brands_all():
    data = brands.aggregate(ctx().data_dir) or {}
    return ok(brands=data.get("brands", []), stats=data.get("stats", {}))


@bp.get("/api/brands/detail")
def brand_detail():
    name = arg("brand")
    data = brands.detail(ctx().data_dir, name)
    return ok(brand=name, items=data.get("items", []), aliases=data.get("aliases", []))


@bp.post("/api/brands/catalog")
def brand_catalog():
    return ok(path=str(brands.build_catalog(ctx().data_dir)))


@bp.post("/api/brands/export")
def brand_export():
    # 桌面模式没有浏览器下载：写到 data/exports，前端再用 /api/open 打开
    c = ctx()
    out = os.path.join(c.data_dir, "exports", f"品牌汇总-{datetime.now():%Y%m%d-%H%M%S}.xlsx")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "wb") as f:
        f.write(brands.export_xlsx(c.data_dir))
    return ok(path=out)
