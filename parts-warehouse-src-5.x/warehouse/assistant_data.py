"""仓库只读视图。返回值不含备注、原始表路径、用户配置或登录凭据。"""
from collections import Counter
import json
import unicodedata
from warehouse.inventory import OpError
from warehouse import bom_lists, lookup, planning, project_progress, studio, tables, workspace, withdraw_match
from warehouse.util import identity, parse_qty, units


def clean(v, size=150):
    return str(v if v is not None else "").strip()[:size]


def item_fields(item):
    row = {k: clean(item.get(k), 250 if k == "spec" else 130)
           for k in ("name", "brand", "package", "spec")}
    row["code"] = withdraw_match.item_code(item)
    return row


def summary(root):
    from api.browse import _low
    aux = workspace.read(root)
    tabs = tables.all_tables(root, with_uncat=True)
    formal = {s: rows for s, rows in tabs.items() if s != tables.UNCAT}
    total = sum(parse_qty(r[tables.QTY]) for rows in formal.values() for r in rows)
    held = sum(workspace.reserved(aux).values())
    return dict(kinds=sum(map(len, formal.values())), quantity=total, reserved=held,
                available=max(0, total-held), unclassified=len(tabs.get(tables.UNCAT, [])),
                low=len(_low(root, 10)), projects=len(bom_lists._all_xlsx(root)),
                cartLines=len(aux.get("cart", [])), scope="原仓库，未分类未计入可用库存")


def search(root, q, limit=20, offset=0, locations=True):
    from api.browse import _cat_name
    terms = lookup.terms(clean(q))
    if not terms:
        raise ValueError("请输入型号、规格、库位或 C 编码")
    holds = workspace.reserved(workspace.read(root))
    out = []
    for sub, rows in tables.all_tables(root, with_uncat=True).items():
        for r in rows:
            raw = tables.item_from_row(sub, r)
            it = item_fields(raw)
            if locations:
                it["location"] = clean(raw.get("location"))
            if not lookup.contains(terms, [*it.values(), sub, _cat_name(sub)], it["name"], it["spec"]):
                continue
            qty = parse_qty(raw["qty"])
            held = holds.get((sub, tuple(identity(r))), 0)
            out.append(dict(**it, sub=sub, quantity=qty, reserved=held,
                            available=max(0, qty-held) if sub != tables.UNCAT else None))
    return dict(total=len(out), available=sum(i["available"] or 0 for i in out),
                items=out[offset:offset+limit], offset=offset)


def projects(root):
    return [dict(id=project_progress.lookup_id(b), name=clean(b["name"]), copies=b["copies"],
                 rows=len(b["items"]), held=b["held"], projectId=b["projectId"], batchId=b["batchId"],
                 remaining=b["remaining"], excelConflictCount=len((saved or {}).get("excelConflicts",[])))
            for b,saved in project_progress.current(root,workspace.read(root))]


def plan_result(root, b, copies=None, locations=True, *, saved=None, data=None):
    if copies is not None:
        b = dict(b, copies=copies, simulation=True)
    p = planning.plan(root,b,saved=saved,data=data)
    lines = []
    used=Counter()
    for pick in p["lines"]:
        used[(pick["sub"],tuple(pick["key"]))]+=pick["qty"]
    for index,m in zip(p["rootIndices"],p["results"]):
        line = dict(**item_fields(m["item"]), required=m["need"], allocated=m["allocated"],
                    friendQty=m["friendQty"], missing=m["missing"], review=m["review"],
                    rootIndex=index, reviewReason=m.get("reviewReason",""),
                    creditWarning=m.get("creditWarning",""))
        if m["missing"]:
            # 不复用本行或其他行已分配的库存。替代建议只显示同型号或标称值、同封装的候选。
            pkg=withdraw_match.normalized_package(m["item"].get("package"))
            alternatives=[]
            for r in m.get("candidates",[]):
                if (not pkg or r["match_type"]!="similar" or "型号不同" in r["pkg_note"]
                    or withdraw_match.normalized_package(r["package"])!=pkg):
                    continue
                remaining=int(r["qty"])-used.get((r["subcat"],tuple(r["key"])),0)
                if remaining>0:
                    alternatives.append(dict(**item_fields(r),available=remaining,reason=clean(r["pkg_note"])))
            line["alternatives"]=alternatives[:3]
        if locations:
            line["picks"] = [{k: x[k] for k in ("name", "sub", "qty", "location")} for x in m["picks"]]
        lines.append(line)
    return dict(id=project_progress.lookup_id(p) if p["remaining"] else p["projectId"],
                projectId=p["projectId"], batchId=p["batchId"], remaining=p["remaining"],
                held=bool(b.get("held")), simulation=bool(b.get("simulation")),
                name=clean(b.get("name")), kits=p["kits"], copies=p["copies"],
                missingRows=p["missing_rows"], shortage=p["shortage"], lines=lines)


def check_bom(root, ident, copies=None, locations=True, remaining=None):
    data = workspace.read(root)
    b, saved = project_progress.choose(root,data,ident,copies,remaining)
    return plan_result(root,b,locations=locations,saved=saved,data=data)


def _material(item):
    """与桌面采购来源一致，防止同一批次改行、换料后抵扣旧用途。"""
    fields = [item.get(k) for k in ("name","brand","package","spec")] + [withdraw_match.item_code(item)]
    return tuple(unicodedata.normalize("NFKC",str(v or "")).strip() for v in fields)


def _listed(item, qty):
    """只认购物车显式来源。混合来源中任何一条无效或越量，整行都不推测用途。"""
    sources = item.get("sources")
    counted = Counter()
    if not isinstance(sources,list):
        return counted
    for source in sources:
        if not isinstance(source,dict):
            return Counter()
        n = source.get("qty")
        if type(n) is not int or not 0 < n <= qty:
            return Counter()
        qty -= n
        material = None
        if "material" in source:
            try:
                fields = json.loads(source["material"])
            except (ValueError, TypeError, RecursionError):
                return Counter()
            if not isinstance(fields,list) or len(fields)!=5 or not all(isinstance(v,str) for v in fields):
                return Counter()
            material = tuple(fields)
        if source.get("kind")=="bom":
            batch, index = source.get("batchId"), source.get("rootIndex")
            if not isinstance(batch,str) or not batch.strip() or type(index) is not int or index < 0:
                return Counter()
            counted[("bom",batch,index,material)] += n
        elif source.get("kind")=="low":
            key = source.get("lowKey")
            if not isinstance(key,str) or not key.strip():
                return Counter()
            counted[("low",key,material)] += n
        else:
            return Counter()
    return counted


def demands(root):
    """各来源单列。补库建议不与 BOM 或采购清单相加，不把项目间重复需求当成额外用量。"""
    from api.browse import _low
    aux = workspace.read(root)
    out, errors = [], []
    listed = Counter()
    for item in aux.get("cart", []):
        if not isinstance(item, dict):
            continue
        try:
            qty = units(item.get("qty"))
        except ValueError:
            qty = 0
        counted = _listed(item,qty)
        listed.update(counted)
        out.append(dict(**item_fields(item), source="cart", qty=qty, label="采购清单",
                        linkedQty=sum(counted.values())))
    for b,saved in project_progress.current(root,aux):
        if not b.get("items"):
            continue
        try:
            plan = plan_result(root,b,locations=False,saved=saved,data=aux)
            for m, entry in zip(plan["lines"],b["items"]):
                if m["missing"]:
                    row = ("bom",plan["batchId"],m["rootIndex"])
                    n = listed[row+(None,)] + listed[row+(_material(entry["item"]),)]
                    out.append(dict(m, source="bom", qty=m["missing"], label=clean(b["name"]),
                                    project=b["projectId"], projectId=b["projectId"], held=b["held"],
                                    remaining=plan["remaining"], batchId=plan["batchId"],
                                    listedQty=n, unlistedQty=max(0,m["missing"]-n)))
        except (OpError, ValueError, TypeError, KeyError, ArithmeticError, IndexError, RuntimeError):
            errors.append(clean(b["name"]) + ("（Excel 存在差异）" if (saved or {}).get("excelConflicts") else ""))
    for item in _low(root, 10):
        n = listed[("low",item["lowKey"],None)] + listed[("low",item["lowKey"],_material(item))]
        qty = max(0,item["threshold"]-item["qty"])
        out.append(dict(**item_fields(item), source="low", qty=qty, lowKey=item["lowKey"],
                        listedQty=n, unlistedQty=max(0,qty-n),
                        label="常备料" if item["pinned"] else "补货建议", pinned=item["pinned"],
                        threshold=item["threshold"], onHand=item["qty"]))
    return dict(items=out, errors=errors, counts=dict(Counter(x["source"] for x in out)),
                note="每批独立试算，可用库存可能重复。已列仅计明确关联的采购量，未到货仍算缺料。采购、BOM 与补货请勿直接相加。")


def candidates(base, need, limit=8):
    q = clean(need.get("code") or need.get("name"))
    parts = studio.search(base, q, need)
    rows = []
    for p in parts:
        fields = {k: p.get(k) for k in ("code", "model", "name", "brand", "package", "category",
                                        "value", "minBuy", "quantityMultiple", "stock", "fit")}
        fields["quoteDate"] = (p.get("dataSource") or {}).get("fetchedAt")
        fields["unitHintCny"] = p.get("unit")
        rows.append(fields)
    return dict(parts=rows[:limit], note="商城历史报价与库存，非本机库存。品牌、规格、替代关系和结算均需核实。")
