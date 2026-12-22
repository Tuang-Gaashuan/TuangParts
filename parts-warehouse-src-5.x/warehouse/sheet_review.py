"""只读复核一套采购明细。按原表分批、逐行取整，不抓取行情、不改库存或清单。"""
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
import re

from warehouse import deals, estimate


def _money(unit, qty, drop=0):
    # 单价为元，先乘购买量和折后系数，再一次性四舍五入到分。
    value = Decimal(unit) * qty * (100 - drop)
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def _quantity_problem(row, qty):
    minimum, step, stock = row["minimum"], row["multiple"], row["stock"]
    if not qty or qty < row["requested"]:
        return f"数量 {qty or 0}，净需 {row['requested']}"
    if minimum is None or step is None:
        return "起购量或采购倍数未知"
    if qty < minimum or qty % step:
        return f"数量 {qty} 不符合起购 {minimum}、倍数 {step}"
    if stock is None:
        return "库存未知"
    if qty > stock:
        return f"数量 {qty} 超过可售库存 {stock}"
    return ""


def _fallback(row):
    """数量相同时可沿用行额。改量须有独立适用的单价，不能倒推阶梯价。"""
    qty = row["baseQty"]
    if qty is None:
        return None, "缺少无券量"
    problem = _quantity_problem(row, qty)
    if problem:
        return None, "无券量待核，" + problem
    if qty == row["actual"] and row["amountCents"]:
        return row, ""
    if not row["baseUnit"]:
        return None, f"缺少无券量 {qty} 件对应的单价"
    amount = _money(row["baseUnit"], qty)
    if not 0 < amount <= 1_000_000_000:
        return None, "无券行额超出可复核范围"
    return dict(row, actual=qty, unit=row["baseUnit"], amountCents=amount), ""


def _switches(rows, excluded_ids):
    if excluded_ids is None:
        excluded_ids = []
    if not isinstance(excluded_ids, (list, tuple, set, frozenset)):
        raise ValueError("取消用券请传入券号列表")
    selected = {deals.coupon_id(k) for k in excluded_ids}
    if "" in selected:
        raise ValueError("取消用券时发现无效的券号")
    available, blocked = {}, set()
    for row in rows:
        ident = deals.coupon_id(row["couponId"])
        if row["kind"] != "mall" or not ident:
            continue
        available[ident] = True
        if ident in selected and _fallback(row)[1]:
            blocked.add(ident)
    # 一个券号的所有明细一起回退，缺一行的基价就保持这张券的原表状态。
    return dict(availableIds=list(available),
                excludedIds=[k for k in available if k in selected and k not in blocked],
                blockedIds=[k for k in available if k in blocked])


def _inventory(rows):
    """同批同码需合并后重核价格档，分批同码仍共享同一份可售库存。"""
    counts, quantity, stocks = Counter(), Counter(), {}
    for row in rows:
        code = row["code"]
        if row["kind"] != "mall" or not code:
            continue
        counts[row["batch"], code] += 1
        quantity[code] += row["actual"]
        if row["stock"] is not None:
            stocks[code] = min(stocks.get(code, row["stock"]), row["stock"])
    return counts, quantity, stocks


def _coupon_problem(card, stale):
    if stale:
        return "活动快照已过期，请刷新后复核"
    if not card:
        return "未找到唯一有效活动"
    if card.get("blocked"):
        return card["blocked"]
    if card.get("categories"):
        return "缺少适用类目依据"
    if card["mark"] in ("used", "ignore"):
        return "已使用或已忽略"
    if card["condition"] and card["mark"] != "held":
        return "未确认账号条件"
    if not card["eligible"] or card["mark"] not in ("held", "public"):
        return "适用资格待确认"
    return ""


def _prepare(rows, cards, stale, switches):
    groups, issues = {}, []
    brands = {(estimate._brand_id(c.get("brandId")), deals.brand_name(c["brand"])) for c in cards.values()}
    mapped = {}
    excluded = set(switches["excludedIds"])
    blocked = set(switches["blockedIds"])

    def issue(row, message):
        issues.append(dict(line=row["line"], code=row["code"], model=row["model"], error=message))

    for row in rows:
        if row["kind"] == "mall" and deals.coupon_id(row["couponId"]) in excluded:
            base, _ = _fallback(row)
            row.update(actual=base["actual"], unit=base["unit"], amountCents=base["amountCents"], excluded=True)
    counts, quantity, stocks = _inventory(rows)
    low_stock = set()
    for row in rows:
        for message in row["issues"]:
            issue(row, message)
        if row["original"] and row["original"].casefold() != row["model"].casefold():
            issue(row, f"原设计 {row['original']}，请核对替代型号、封装和参数")
        qty, need, kind = row["actual"], row["requested"], row["kind"]
        if kind != "mall" and row["couponId"]:
            issue(row, "非商城批次，不计商城优惠")
        if kind == "pending":
            issue(row, f"待询价，净需 {need} 件，未计入金额")
            continue
        if kind == "stock":
            if row["stock"] is None or qty > row["stock"] or qty < need:
                available = row["stock"] if row["stock"] is not None else "未知"
                issue(row, f"本仓可用 {available}，拟取 {qty}，净需 {need}，请核对")
            continue
        if kind == "external":
            if qty != need:
                issue(row, f"单询或外采拟购 {qty} 件，净需 {need} 件，请核对数量")
            if not row["amountCents"]:
                issue(row, "单询或外采缺价，未计入金额")
            if ((row["minimum"] and (row["minimum"] > need or qty < row["minimum"]))
                    or (row["multiple"] and qty % row["multiple"])):
                issue(row, f"单询或外采起购 {row['minimum'] or '未知'}，倍数 {row['multiple'] or '未知'}，请核对")
            if row["stock"] is not None and qty > row["stock"]:
                issue(row, f"单询或外采拟购 {qty} 件，库存仅 {row['stock']} 件")
            continue

        group = groups.setdefault(row["batch"], dict(rows=[], bases=[], warnings=[], candidates={},
                                                      complete=True))
        group["rows"].append(row)
        ident = deals.coupon_id(row["couponId"])
        if ident:
            row["couponId"] = ident
        base, problem = _fallback(row)
        group["bases"].append(base)
        if problem:
            reason = f"券 {ident} 未取消，" if ident in blocked else ""
            issue(row, reason + problem + "，无法核算回退金额")
        if (row["minimum"] or 0) >= 1000 and row["minimum"] > need:
            issue(row, f"净需 {need} 件，商城起购 {row['minimum']} 件，请核对是否整盘")
        if not row["brand"]:
            issue(row, "缺少品牌，无法核对用券范围")
        invalid = []
        code = row["code"]
        if not re.fullmatch(r"C[0-9]{3,12}", code):
            invalid.append("商城商品编码缺失或无效")
        elif counts[row["batch"], code] > 1:
            invalid.append("同批商品编码重复，请合并后复核数量和阶梯价")
        elif code in stocks and quantity[code] > stocks[code] and quantity[code] > qty:
            invalid.append(f"各批合计 {quantity[code]} 件超过可售库存 {stocks[code]}")
        problem = _quantity_problem(row, qty)
        if problem:
            invalid.append(problem)
        if not row["amountCents"]:
            invalid.append("缺少有效行额，未计入金额")
        if invalid:
            issue(row, "，".join(invalid) + "，本行不计券")
            group["complete"] = False
            continue
        # 快照足够本次购买，但不够重买本批。仅提示一次，不阻止核价或导出。
        left = stocks[code] - quantity[code]
        if left < qty and code not in low_stock:
            low_stock.add(code)
            limit = f"起购量 {row['minimum']} 件" if left < row["minimum"] else f"本批用量 {qty} 件"
            issue(row, f"可售 {stocks[code]} 件，合计拟购 {quantity[code]} 件，余 {left} 件不足{limit}")
        if not row["couponId"] or ident in excluded:
            continue
        card = cards.get(ident)
        problem = _coupon_problem(card, stale)
        if problem:
            group["warnings"].append(f"券 {ident} · {problem}" if ident else "券号无效")
            continue
        brand = row["brand"]
        if brand not in mapped:
            mapped[brand] = estimate._coupon_brand(row, brands)[0]
        if (not mapped[brand] or mapped[brand] != estimate._brand_id(card["brandId"])
                or not deals.same_brand(brand, card["brand"])):
            issue(row, f"品牌未能唯一匹配券 {ident} 的 {card['brand']}，本行不计券")
            continue
        group["candidates"].setdefault(ident, []).append(row)
    return groups, issues


def _batch(name, group, cards, public, used):
    rows = group["rows"]
    warnings = list(group["warnings"])
    if not group["complete"]:
        warnings.append("存在数量、库存、编码或价格待核的行，仅汇总表内已知金额")
    candidates = []
    for ident, relevant in group["candidates"].items():
        card = cards[ident]
        subtotal = sum(x["amountCents"] for x in relevant)
        gap = card["threshold"] - subtotal
        if gap > 0:
            warnings.append(f"券 {ident} · {card['brand']} 本批还差 ¥{gap / 100:.2f}")
        elif not public and card["mark"] != "held":
            warnings.append(f"券 {ident} · {card['brand']} 未确认已领")
        else:
            candidates.append(dict(id=ident, brand=card["brand"], thresholdCents=card["threshold"],
                                   subtotalCents=subtotal, savingCents=min(card["amount"], subtotal)))
    applied, brands = [], set()
    for item in sorted(candidates, key=lambda c: (-c["savingCents"], cards[c["id"]]["mark"] != "held")):
        ident = item["id"]
        brand_id = estimate._brand_id(cards[ident]["brandId"])
        if ident in used:
            warnings.append(f"券 {ident} 已在其他批次抵扣，不重复使用")
        elif brand_id in brands:
            warnings.append(f"券 {ident} 与本批其他券同品牌，只取一张")
        elif len(applied) >= 5:
            warnings.append(f"券 {ident} 未采用，每批最多使用 5 张券")
        else:
            used.add(ident)
            brands.add(brand_id)
            applied.append(item)
    gross = sum(r["amountCents"] or 0 for r in rows)
    saving = sum(c["savingCents"] for c in applied)
    return dict(name=name, rowCount=len(rows), actual=sum(r["actual"] for r in rows), complete=group["complete"],
                subtotalCents=gross, discountCents=saving, payCents=gross-saving,
                applied=applied, warnings=list(dict.fromkeys(warnings)))


def _scenario(groups, batches, cards, drop, base_rows):
    gross = saving = 0
    lost = []
    for batch in batches:
        group = groups[batch["name"]]
        gross += sum(_money(r["unit"], r["actual"], drop) for r in group["rows"])
        for item in batch["applied"]:
            ident = item["id"]
            relevant = group["candidates"][ident]
            subtotal = sum(_money(r["unit"], r["actual"], drop) for r in relevant)
            gap = item["thresholdCents"] - subtotal
            if gap > 0:
                lost.append(dict(id=ident, brand=item["brand"], gapCents=gap))
            else:
                saving += min(subtotal, cards[ident]["amount"])
    base = (sum(_money(r["unit"], r["actual"], drop) for r in base_rows)
            if all(r and r["unit"] for r in base_rows) else None)
    # 失券不等于必须退回所有增购。保留其余已核券，仅比较该券全部行的两档报价。
    # 少买有时反而跨回更贵的价格档，此时不建议回退。
    by_id = {c["id"]: [] for c in lost}
    if by_id:
        for group in groups.values():
            for row, fallback in zip(group["rows"], group["bases"]):
                if row["couponId"] in by_id:
                    by_id[row["couponId"]].append((row, fallback))
    revert, fewer, saved = [], 0, 0
    for ident, pairs in by_id.items():
        if not pairs or any(not b or not b["unit"] or b["actual"] > r["actual"] for r, b in pairs):
            continue
        delta = sum(_money(r["unit"], r["actual"], drop) -
                    _money(b["unit"], b["actual"], drop) for r, b in pairs)
        if delta > 0:
            revert.append(ident)
            saved += delta
            fewer += sum(r["actual"] - b["actual"] for r, b in pairs)
    return dict(dropPercent=drop, payCents=gross-saving, lost=lost, baseCents=base,
                rollbackIds=revert, rollbackQty=fewer, rollbackSavingCents=saved,
                netSavingCents=base-(gross-saving) if base is not None else None)


def _quote(groups, cards, public=False):
    used = set()
    batches = [_batch(name, group, cards, public, used) for name, group in groups.items()]
    if public and not any(cards[k]["mark"] == "public" for k in used):
        return None
    rows = [r for g in groups.values() for r in g["rows"]]
    bases = [r for g in groups.values() for r in g["bases"]]
    gross = sum(b["subtotalCents"] for b in batches)
    saving = sum(b["discountCents"] for b in batches)
    base = sum(r["amountCents"] for r in bases) if rows and all(bases) else None
    complete = bool(rows) and all(g["complete"] for g in groups.values())
    within = 0 < len(batches) <= 9
    comparable = complete and base is not None
    scenarios = []
    if complete and all(r["unit"] for r in rows):
        scenarios = [_scenario(groups, batches, cards, drop, bases) for drop in (1, 3, 5, 10)]
    return dict(subtotalCents=gross, discountCents=saving, payCents=gross-saving,
                baseCents=base, netSavingCents=base-(gross-saving) if comparable else None,
                extraCents=gross-base if comparable else None,
                extraQty=sum(max(0, r["actual"]-r["baseQty"]) for r in rows if r["baseQty"] is not None),
                complete=complete, withinBindingLimit=within,
                reachesShippingAmount=complete and within and any(b["payCents"] >= 990 for b in batches),
                batches=batches, scenarios=scenarios)


def _coupon_details(rows, cards, switches, price, original):
    """取消后仍展示此前可抵扣的差额，未入选的券不把面额当成收益。"""
    grouped = defaultdict(list)
    for row in rows:
        if row["kind"] == "mall":
            grouped[deals.coupon_id(row["couponId"])].append(row)
    excluded = set(switches["excludedIds"])
    active = {c["id"]: c for b in price["batches"] for c in b["applied"]}
    prior = {c["id"]: c for b in original["batches"] for c in b["applied"]}
    result = []
    for ident in switches["availableIds"]:
        relevant = grouped[ident]
        applied = prior.get(ident) if ident in excluded else active.get(ident)
        status = "unavailable"
        extra = net = None
        if all(r["baseQty"] is not None for r in relevant):
            extra = sum(max(0, r["actual"]-r["baseQty"]) for r in relevant)
        if applied:
            status = "held" if cards[ident]["mark"] == "held" else "simulated"
            bases = [_fallback(r)[0] for r in relevant]
            if all(bases) and all(r["amountCents"] for r in relevant):
                cost = sum(r["amountCents"] - b["amountCents"] for r, b in zip(relevant, bases))
                net = applied["savingCents"] - cost
        result.append(dict(id=ident, brand=cards.get(ident, {}).get("brand") or relevant[0]["brand"],
                           extraQty=extra, netSavingCents=net, status="excluded" if ident in excluded else status))
    return result


def _lighter(rows, cards, stale, switches, price, details, public):
    """仅提示单券净省不超过一元的增购。整组重算，避免忽略腾出券位或失去包邮条件。"""
    if not price["complete"] or switches["blockedIds"]:
        return None
    ids = [c["id"] for c in details if c["status"] in ("held", "simulated")
           and c["extraQty"] and c["netSavingCents"] is not None and c["netSavingCents"] <= 100]
    if not ids or any(r["issues"] or r["baseQty"] > r["actual"] for r in rows
                      if r["kind"] == "mall" and deals.coupon_id(r["couponId"]) in ids):
        return None
    selection = _switches(rows, switches["excludedIds"] + ids)
    revised = [dict(r) for r in rows]
    groups, _ = _prepare(revised, cards, stale, selection)
    after = _quote(groups, cards, public) or _quote(groups, cards)
    if not after["complete"] or selection["blockedIds"]:
        return None
    return dict(ids=ids, fewer=sum(r["actual"]-a["actual"] for r, a in zip(rows, revised)),
                deltaCents=after["payCents"]-price["payCents"],
                checkShipping=price["reachesShippingAmount"] and not after["reachesShippingAmount"])


def review(sheet, coupons, stale=False, excluded_ids=None):
    """默认保留表内拟购量。用户取消指定券时，整张券按独立无券量及单价回退。"""
    cards = {deals.coupon_id(c["id"]): c for c in deals.unique_coupons(coupons)}
    rows = [dict(r) for r in sheet["rows"]]
    switches = _switches(rows, excluded_ids)
    groups, issues = _prepare(rows, cards, stale, switches)
    quote = _quote(groups, cards)
    simulation = _quote(groups, cards, public=True)
    changed = sum(a["actual"]-b["actual"] for a, b in zip(sheet["rows"], rows))
    delta = held_delta = 0
    original_held = quote
    original_price = simulation or quote
    if switches["excludedIds"]:
        original = [dict(r) for r in sheet["rows"]]
        before, _ = _prepare(original, cards, stale, _switches(original, None))
        original_held = _quote(before, cards)
        original_price = _quote(before, cards, public=True) or original_held
        delta = ((simulation or quote)["payCents"] - original_price["payCents"]
                 if quote["complete"] and original_price["complete"] else None)
        held_delta = (quote["payCents"] - original_held["payCents"]
                      if quote["complete"] and original_held["complete"] else None)
    details = _coupon_details(sheet["rows"], cards, switches, simulation or quote, original_price)
    held_details = _coupon_details(sheet["rows"], cards, switches, quote, original_held)
    quote["lighter"] = _lighter(rows, cards, stale, switches, quote, held_details, False)
    if simulation:
        simulation["lighter"] = _lighter(rows, cards, stale, switches, simulation, details, True)
    return dict(name=sheet["name"], rowCount=len(rows), requested=sum(r["requested"] for r in rows),
                stockQty=sum(r["actual"] for r in rows if r["kind"] == "stock"),
                externalCents=sum(r["amountCents"] or 0 for r in rows if r["kind"] == "external"),
                pendingCount=sum(r["kind"] == "pending" for r in rows),
                issues=issues, quote=quote, simulation=simulation, rows=rows,
                changedQty=changed, payChangeCents=delta, couponDetails=details,
                heldPayChangeCents=held_delta, heldCouponDetails=held_details, **switches)
