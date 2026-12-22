"""仓库只读视图。返回值不含备注、原始表路径、用户配置或登录凭据。"""
from collections import Counter
from warehouse.inventory import OpError
from warehouse import bom_lists, lookup, planning, studio, tables, workspace, withdraw_match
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
    return [dict(id=b["id"], name=clean(b["name"]), copies=b.get("copies", 1), rows=len(b["items"]))
            for b in bom_lists._all_xlsx(root)]


def plan_result(root, b, copies=None, locations=True):
    p = planning.plan(root, {**b, "copies": copies if copies is not None else b.get("copies", 1)})
    lines = []
    used=Counter()
    for pick in p["lines"]:
        used[(pick["sub"],tuple(pick["key"]))]+=pick["qty"]
    for m in p["results"]:
        line = dict(**item_fields(m["item"]), required=m["need"], allocated=m["allocated"],
                    missing=m["missing"], review=m["review"])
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
    return dict(id=b.get("id", ""), name=clean(b.get("name")), kits=p["kits"], copies=p["copies"],
                missingRows=p["missing_rows"], shortage=p["shortage"], lines=lines)


def check_bom(root, ident, copies=None, locations=True):
    b = next((x for x in bom_lists._all_xlsx(root) if x["id"] == ident), None)
    if not b:
        raise ValueError("未找到所选项目，请重新列出本机 BOM")
    return plan_result(root, b, copies, locations)


def demands(root):
    """各来源单列。补库建议不与 BOM 或采购清单相加，不把项目间重复需求当成额外用量。"""
    from api.browse import _low
    aux = workspace.read(root)
    out, errors = [], []
    for item in aux.get("cart", []):
        if not isinstance(item, dict):
            continue
        try:
            qty = units(item.get("qty"))
        except ValueError:
            qty = 0
        out.append(dict(**item_fields(item), source="cart", qty=qty, label="采购清单"))
    for b in bom_lists._all_xlsx(root):
        if not b.get("items"):
            continue
        try:
            plan = plan_result(root, b, locations=False)
            for m in plan["lines"]:
                if m["missing"]:
                    out.append(dict(**item_fields(m), source="bom", qty=m["missing"], label=clean(b["name"]),
                                    project=b["id"], review=m["review"], alternatives=m.get("alternatives",[])))
        except (OpError, ValueError, TypeError, KeyError, ArithmeticError, IndexError, RuntimeError):
            errors.append(clean(b["name"]))
    for item in _low(root, 10):
        out.append(dict(**item_fields(item), source="low", qty=max(0,item["threshold"]-item["qty"]),
                        label="常备料" if item["pinned"] else "补货建议", pinned=item["pinned"],
                        threshold=item["threshold"], onHand=item["qty"]))
    return dict(items=out, errors=errors, counts=dict(Counter(x["source"] for x in out)),
                note="每个项目独立试算。采购清单、BOM 缺口和补货建议可能重复，请勿直接相加。")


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
