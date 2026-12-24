"""仓库只读视图。返回值不含备注、原始表路径、用户配置或登录凭据。"""
from collections import Counter
from warehouse import replenishment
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
    aux = workspace.read(root)
    tabs = tables.all_tables(root, with_uncat=True)
    formal = {s: rows for s, rows in tabs.items() if s != tables.UNCAT}
    total = sum(parse_qty(r[tables.QTY]) for rows in formal.values() for r in rows)
    held = sum(workspace.reserved(aux).values())
    return dict(kinds=sum(map(len, formal.values())), quantity=total, reserved=held,
                available=max(0, total-held), unclassified=len(tabs.get(tables.UNCAT, [])),
                low=sum(it["unlistedQty"] > 0 for it in replenishment.stock(root, data=aux)), projects=len(bom_lists._all_xlsx(root)),
                cartLines=len(workspace.cart_rows(aux)), scope="原仓库，未分类未计入可用库存")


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
    for index,m in zip(p["rootIndices"],p["results"]):
        line = dict(**item_fields(m["item"]), required=m["need"], allocated=m["allocated"],
                    friendQty=m["friendQty"], missing=m["missing"], review=m["review"],
                    rootIndex=index, reviewReason=m.get("reviewReason",""),
                    creditWarning=m.get("creditWarning",""))
        if m["missing"]:
            # 与核料页面共享已扣预留和本批分配的候选，禁止透传库存身份中的库位。
            line["alternatives"]=[dict(**item_fields(r),available=r["available"],basis=clean(r["basis"]),
                                       reason=clean(r["pkg_note"])) for r in m["alternatives"][:3]]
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


def _project_needs(root, aux):
    """各来源单列。补库建议不与 BOM 或采购清单相加，不把项目间重复需求当成额外用量。"""
    out, errors = [], []
    listed = Counter()
    for item in workspace.cart_rows(aux):
        if not isinstance(item, dict):
            continue
        try:
            qty = units(item.get("qty"))
        except ValueError:
            qty = 0
        counted = replenishment.linked(item,qty)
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
                    n = listed[row+(None,)] + listed[row+(replenishment.material(entry["item"]),)]
                    out.append(dict(m, source="bom", qty=m["missing"], label=clean(b["name"]),
                                    project=b["projectId"], projectId=b["projectId"], held=b["held"],
                                    remaining=plan["remaining"], batchId=plan["batchId"],
                                    listedQty=n, unlistedQty=max(0,m["missing"]-n)))
        except (OpError, ValueError, TypeError, KeyError, ArithmeticError, IndexError, RuntimeError):
            errors.append(clean(b["name"]) + ("（Excel 存在差异）" if (saved or {}).get("excelConflicts") else ""))
    return out, errors


def restock_review(root, items, aux):
    if not items:
        return []
    needs, errors = _project_needs(root, aux)
    replenishment.review(items, needs, errors)
    return errors


def demands(root, *, low_scope="default"):
    aux = workspace.read(root)
    out, errors = _project_needs(root, aux)
    items = replenishment.stock(root, data=aux, scope=low_scope)
    replenishment.review(items, out, errors)
    for it in items:
        out.append(dict(**item_fields(it), source="low", qty=it["gap"], lowKey=it["lowKey"],
                        label="常备料" if it["pinned"] else "芯片" if it["family"] == "chip" else "补货建议", onHand=it["qty"],
                        **{k: it[k] for k in ("pinned", "held", "available", "threshold", "listedQty",
                           "unlistedQty", "targetQty", "review", "projectCount", "otherCartQty", "family",
                           "issueCount", "usedQty", "lastIssued", "frequent", "depleted")}))
    return dict(items=out, errors=errors, counts=dict(Counter(x["source"] for x in out)), lowScope=low_scope,
                note="默认提醒电子元件和常备料。芯片下限 2 件，其他 10 件，常备按库位自定。近 90 天有效出库至少 2 笔的电子料标为常用。"
                     "补货扣除项目预留。已列仅计明确关联量，未到货仍算缺料。领空和重叠需求请单独核对，项目分批试算，不直接相加。")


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
