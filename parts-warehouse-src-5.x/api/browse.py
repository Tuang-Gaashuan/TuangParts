# -*- coding: utf-8 -*-
"""只读浏览：分类、元件表、搜索、低库存、首页、品牌库。"""
import os
from collections import Counter
from datetime import datetime

from flask import Blueprint, g

from api import arg, body, ctx, fail, ok
from warehouse import brands, config, ledger, tables, workspace, shared_view, replenishment
from warehouse.tables import UNCAT
from warehouse.util import identity, parse_qty, units
from warehouse.withdraw_match import item_code
from warehouse.workspace import staple_slot as _slot

bp = Blueprint("browse", __name__)

def _cat_name(sub: str) -> str:
    if sub == shared_view.OTHER:
        return shared_view.OTHER
    owner = config.primary_owner(sub)
    return config.CATEGORIES[owner][0] if owner else ""


def _items(sub: str, rows: list) -> list:
    dup = Counter(identity(r) for r in rows)
    return [{**tables.item_from_row(sub, r), "sub": sub, "key": list(identity(r)), "dup": dup[identity(r)] > 1}
            for r in rows]


def _scope():
    """写操作、原表和旧接口默认只读本机，合并视图必须显式请求。"""
    scope = arg("scope", "mine")
    rows = shared_view.merged(g.get("social")) if scope in ("both","friends") else []
    return scope != "friends", rows


def _matches(query, row):
    from warehouse.lookup import contains
    fields = [row.get(k, "") for k in ("name","brand","package","spec","location","note","display","handle")]
    return contains(query, fields+[row["sub"], _cat_name(row["sub"]), *row.get("bins", [])], row["name"], row["spec"])


def _order(item):
    # 同类同型号相邻，本机库位靠前。保留每个来源的库存和权限。
    return (item["sub"], item["name"].casefold(), item.get("package",""), item.get("brand",""),
            bool(item.get("friend")), item.get("handle",""))


@bp.post("/api/restock")
def restock():
    """常备料按分类、物料和库位跟踪，即使库存行被领空仍保留。"""
    root = ctx().data_dir
    b=body()
    sub,key=b.get("sub"),b.get("key")
    if not sub or sub==UNCAT or not tables.exists_sub(sub) or not isinstance(key,list):
        return fail("请先选择已分类的物料")
    data=workspace.read(root)
    entries=data.setdefault("staples",{})
    slot=_slot(sub,key)
    group=_slot(sub,key[:4])
    paused_on_remove = False
    if "paused" in b:
        muted = data.setdefault("pausedStock", {})
        if type(b["paused"]) is not bool or slot in entries:
            return fail("请刷新后选择普通库存行")
        if b["paused"]:
            if not any(list(identity(row)) == key for row in tables.load(root,sub)):
                if not any(r["lowKey"] == group and r["key"] == key and r["depleted"]
                           for r in replenishment.stock(root, data=data)):
                    return fail("库存已变化，请刷新后再暂停")
            muted[group] = dict(sub=sub, key=key[:4])
        else:
            if group not in muted:
                return fail("请刷新后选择已暂停的规格")
            muted.pop(group, None)
    elif b.get("remove"):
        removed = entries.pop(slot,None)
        # 领空后取消常备，避免下一次刷新马上以「常用料」重新出现。
        if removed and not any(identity(row)[:4] == tuple(key[:4]) for row in tables.load(root,sub)):
            if any(r["lowKey"] == group and r["depleted"] for r in replenishment.stock(root, data=data)):
                data.setdefault("pausedStock", {})[group] = dict(sub=sub, key=key[:4])
                paused_on_remove = True
    else:
        if slot not in entries and not any(list(identity(row))==key for row in tables.load(root,sub)):
            return fail("库存行已变化，请刷新")
        data.get("pausedStock", {}).pop(group, None)
        entries[slot]={"sub":sub,"key":key,"threshold":units(b.get("threshold"),"数量下限")}
    workspace.save(root,data)
    return ok(pausedOnRemove=paused_on_remove)


@bp.get("/api/categories")
def categories():
    c = ctx()
    tabs = tables.all_tables(c.data_dir, with_uncat=True)
    own, shared = _scope()
    counts = Counter(it["sub"] for it in shared)
    mine = sum(len(r) for s, r in tabs.items() if s != UNCAT)
    cards = []
    for key, (name, subs) in config.CATEGORIES.items():
        ss = [{"name": s, "count": (len(tabs.get(s, [])) if own else 0)+counts[s],
               "mine": len(tabs.get(s, [])), "shared":counts[s]} for s in subs]
        cards.append({"key": key, "name": name, "count": sum(x["count"] for x in ss), "subs": ss})
    if counts[shared_view.OTHER]:
        n=counts[shared_view.OTHER]
        cards.append(dict(key=shared_view.OTHER_GROUP,name=shared_view.OTHER,count=n,
                          subs=[dict(name=shared_view.OTHER,count=n,mine=0,shared=n)]))
    return ok(cards=cards, uncat=len(tabs.get(UNCAT, [])) if own else 0, mine=mine,
              shared=len(shared), total=(mine if own else 0)+len(shared))


@bp.get("/api/table")
def table():
    sub = arg("sub")
    if not tables.exists_sub(sub):
        return fail(f"子分类不存在：{sub}")
    c = ctx()
    rows = tables.load(c.data_dir, sub)
    fields = [{"key": k, "label": lbl} for k, lbl in zip(tables.keys(sub), tables.headers(sub))]
    from warehouse.withdraw_match import norm_value
    aux = workspace.read(c.data_dir)
    holds = workspace.reserved(aux)
    items = _items(sub, rows)
    for it in items:
        it["held"] = holds.get((sub,tuple(it["key"])),0)
        it["floor"] = aux.get("staples",{}).get(_slot(sub,it["key"]),{}).get("threshold")
        it["threshold"] = replenishment.default_limit(sub)
        it["sort_value"] = (norm_value(config.primary_owner(sub),it["name"]) or ("",None))[1]
    return ok(sub=sub, cat=_cat_name(sub), fields=fields, items=items,
              total_qty=sum(parse_qty(r[tables.QTY]) for r in rows))


@bp.get("/api/search")
def search():
    from warehouse.lookup import terms,contains
    q = terms(arg("q"))
    if not q:
        return ok(total=0, items=[])
    out = []
    own, shared = _scope()
    root = ctx().data_dir
    for sub, rows in (tables.all_tables(root, with_uncat=True) if own else {}).items():
        out += [{**it, "cat": _cat_name(sub)} for it, r in zip(_items(sub, rows), rows) if contains(q,r+[_cat_name(sub),sub],r[0],r[6])]
    mine = len(out)
    if shared:
        out.extend(dict(row) for row in shared if _matches(q, row))
        out.sort(key=_order)
    holds = workspace.reserved(workspace.read(root))
    start = min(len(out),max(0,parse_qty(arg("offset","0"))))
    size=min(200,max(1,parse_qty(arg("limit","200"))))
    matches=out[start:start+size]
    for i in matches:
        if not i.get("friend"):
            i["held"] = holds.get((i["sub"],tuple(i["key"])),0)
    return ok(total=len(out), mine=mine, shared=len(out)-mine, items=matches)


@bp.get("/api/lowstock")
def lowstock():
    root = ctx().data_dir
    aux = workspace.read(root)
    paused = arg("paused") == "1"
    rows = replenishment.stock(root, units(arg("threshold", "10"), "默认阈值"),
                               chip_threshold=units(arg("chipThreshold", "2"), "芯片阈值"),
                               scope=arg("scope", "default"),
                               pinned=arg("pinned") == "1", paused=paused, data=aux)
    errors = []
    if arg("detail") == "1" and not paused:
        from warehouse.assistant_data import restock_review
        errors = restock_review(root, rows, aux)
    return ok(items=rows, errors=errors, pending=sum(bool(r["unlistedQty"]) for r in rows),
              cartVersion=aux.get("cart_version", 0))


@bp.get("/api/shelf")
def shelf():
    """按物理表归属筛选，不重复计算跨分类的同名子表。"""
    from warehouse.lookup import terms,contains
    root=ctx().data_dir
    query=terms(arg("q"))
    kind=arg("kind","all")
    group=arg("group")
    subfilter=arg("sub")
    own,shared=_scope() if kind=="all" else (True,[])
    tab=tables.all_tables(root,with_uncat=True)
    aux=workspace.read(root)
    reserved=workspace.reserved(aux)
    size=min(100,max(1,parse_qty(arg("size","24"))))
    offset=max(0,parse_qty(arg("offset","0")))
    entries=[]
    if kind in ("low","pinned"):
        entries=replenishment.stock(root, pinned=kind=="pinned", scope=arg("lowScope","default"), data=aux)
        if kind == "low":
            entries = [it for it in entries if it["unlistedQty"]]
        entries = [it for it in entries if (not group or group == config.primary_owner(it["sub"]))
                   and (not subfilter or subfilter == it["sub"])]
    elif own:
        for sub,rows in tab.items():
            if (kind=="uncat")!=(sub==UNCAT):
                continue
            if group and group!=config.primary_owner(sub) or subfilter and sub!=subfilter:
                continue
            for it in _items(sub,rows):
                it["qty"]=parse_qty(it["qty"])
                it["pinned"]=_slot(sub,it["key"]) in aux.get("staples",{})
                entries.append(it)
    entries.extend(dict(it) for it in shared if (not group or group==it["group"])
                   and (not subfilter or subfilter==it["sub"]))
    matches=[]
    for it in entries:
        sub=it["sub"]
        if not it.get("friend"):
            it["group"]=config.primary_owner(sub) or "unclassified"
            if "held" not in it:
                it["held"]=reserved.get((sub,tuple(it["key"])),0)
        if kind=="held" and not it["held"]:
            continue
        if query and not _matches(query,it):
            continue
        matches.append(it)
    sort=arg("sort")
    if kind in ("low","pinned") and sort == "qty":
        sort = "available"
    if sort in ("qty","name","location","package","brand","held","spec","available"):
        matches.sort(key=lambda it:it["display"] if sort=="location" and it.get("friend") else
                     it.get(sort) or (0 if sort in ("qty","held","available") else ""), reverse=arg("desc")=="1")
    elif shared:
        matches.sort(key=_order)
    page=matches[offset:offset+size]
    for it in page:
        if "code" not in it:
            it["code"] = item_code(it)
    others=[it for it in matches if it.get("friend")]
    return ok(total=len(matches),quantity=sum(it["qty"] for it in matches if not it.get("friend")),
              shared=len(others),sharedQuantity=sum(it["qty"] for it in others),items=page)


@bp.get("/api/dashboard")
def dashboard():
    c = ctx()
    tabs = tables.all_tables(c.data_dir, with_uncat=True)
    formal = {s: r for s, r in tabs.items() if s != UNCAT}
    stats = {"kinds": sum(len(r) for r in formal.values()), "subs": len(formal),
             "qty": sum(parse_qty(x[tables.QTY]) for r in formal.values() for x in r),
             "uncat": len(tabs.get(UNCAT, []))}
    low = [it for it in replenishment.stock(c.data_dir) if it["unlistedQty"]]
    held=workspace.reserved(workspace.read(c.data_dir))
    stats["held"]=sum(held.values())
    stats["pinned"]=len(workspace.read(c.data_dir).get("staples",{}))
    dist={}
    for sub,rows in formal.items():
        key=config.primary_owner(sub)
        col=dist.setdefault(key,dict(key=key,name=_cat_name(sub),count=0,qty=0))
        col["count"]+=len(rows)
        col["qty"]+=sum(parse_qty(r[tables.QTY]) for r in rows)
    return ok(stats=stats, distribution=sorted(dist.values(),key=lambda d:-d["qty"]),
              recent=ledger.query(c.data_dir, limit=8), low=low[:8], low_count=len(low))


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

@bp.post("/api/categories/suggest")
def category_suggest():
    from warehouse import category_match
    root=ctx().data_dir
    b=body()
    item={k:str(b.get(k) or "")[:400] for k in ("name","brand","package","spec","category","code")}
    rec=category_match.match(item,category_match.history(root))
    return ok(**rec)


@bp.get("/api/categories/picker")
def category_choices():
    from warehouse import category_match
    root=ctx().data_dir
    data=tables.all_tables(root)
    choices=[dict(sub=sub,group=_cat_name(sub),aliases=category_match.ALIASES.get(sub,[]),count=len(data.get(sub,[])))
             for sub in tables.physical_subs()]
    return ok(options=choices)


@bp.get("/api/categories/pending")
def category_pending():
    from warehouse import category_match
    return ok(items=category_match.pending(ctx().data_dir))


@bp.post("/api/categories/apply")
def category_apply():
    from warehouse import category_match
    root=ctx().data_dir
    b=body()
    result=category_match.apply(root,None if b.get("auto") is True else b.get("items",[]))
    brands.invalidate(root)
    return ok(**result)
