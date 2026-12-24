"""单批采购只读估算。只有按实际条件标明已领的券可计入，按分核算，不添加任何行。"""
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
import re
from warehouse import checkout, deals, studio, threshold
from warehouse.util import units


def amount(part, quantity):
    tiers = [x for x in (part.get("tiers") or []) if 0 < int(x["ladder"]) <= quantity]
    if not tiers:
        raise ValueError("没有当前数量的精确阶梯价")
    tier = max(tiers, key=lambda t:int(t["ladder"]))
    unit = Decimal(str(tier.get("priceAfterDiscount")))
    if not unit.is_finite() or unit <= 0:
        raise ValueError("没有可核实的单价")
    value = int((unit*quantity*100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if value <= 0:
        raise ValueError("行价低于一分，待商城核对")
    return float(unit), value


def line(part, qty):
    if part.get("bomProblem"):
        raise ValueError(part["bomProblem"])
    source = part.get("dataSource") or {}
    minimum, multiple, n = studio.purchase_quantities(part, qty)
    if not re.fullmatch(r"[0-9]+", str(part.get("stock"))) or int(part["stock"]) < n:
        raise ValueError("商城历史库存不足或未知")
    unit, gross = amount(part, n)
    if part.get("bomCents"):
        gross = part["bomCents"]
    return dict(code=part["code"], model=part.get("model",""), brand=part["brand"],
                category=part.get("category",""), package=part.get("package",""),
                requested=qty, actual=n, minimum=minimum, multiple=multiple, extra=n-qty,
                unitCny=unit, amountCents=gross, bomEstimate=bool(part.get("bomCents")), quotedAt=source.get("fetchedAt") or "")



def _brand_id(value):
    raw = str(value or "").strip()
    return str(int(raw)) if re.fullmatch(r"[0-9]{1,30}", raw) and int(raw) else ""


def _coupon_brand(part, brands):
    """每行只归入一个品牌。先核商品品牌编号，再核全名，歧义简称不计券。"""
    name = deals.brand_name(part.get("brand"))
    ident = _brand_id(part.get("brandId"))
    if ident:
        if any(k == ident and (not name or deals.same_brand(name, label)) for k, label in brands):
            return ident, ""
        if any(k == ident or deals.same_brand(name, label) for k, label in brands):
            return "", "商品与券的品牌编号或名称不符，请核对，本行不计券"
        return "", ""
    # 单独的 ABC 也可能是 ABC(甲) 或 ABC(乙) 的简称，只有完整的双语写法可消歧。
    exact = {k for k, label in brands if "(" in name and label == name}
    matched = exact or {k for k, label in brands if deals.same_brand(name, label)}
    if len(matched) == 1 and "" not in matched:
        return next(iter(matched)), ""
    if matched:
        return "", "品牌名称无法唯一对应，请核对，本行不计券"
    return "", ""


def _applies(c, row):
    return not row.get("excluded") and bool(row["couponBrandId"]) and row["couponBrandId"] == c["brandId"] and (
        not c["categories"] or bool(row["category"] and row["category"] in c["categories"]))


def _best(rows, coupons, stale=False):
    candidates=[]
    for c in coupons:
        if not c["eligible"]:
            continue
        relevant=[x for x in rows if _applies(c,x)]
        if not relevant:
            continue
        subtotal=sum(x["amountCents"] for x in relevant)
        margin=subtotal-c["threshold"]
        candidates.append(dict(key=c["key"],couponId=deals.coupon_id(c["id"]),brand=c["brand"],brandId=c["brandId"],
            name=c["name"],mark=c["mark"],end=c["end"],subtotalCents=subtotal,
            marginCents=margin,gapCents=max(0,-margin),thresholdCents=c["threshold"],
            faceCents=c["amount"],savingCents=min(c["amount"],subtotal) if margin>=0 else 0,
            headroomPct=(margin*10000//subtotal)/100 if margin>=0 and subtotal else 0,
            enteredRows=sum(bool(x.get("entered")) for x in relevant),rowCount=len(relevant)))
    used=[]
    if not stale:
        for x in sorted(candidates,key=lambda d:(-d["savingCents"],d["end"],d["key"])):
            if x["mark"]!="held" or not x["savingCents"]:
                continue
            if any(x["brandId"] == y["brandId"] or x["couponId"] == y["couponId"] for y in used):
                continue
            used.append(x)
            if len(used)==5:
                break
    subtotal=sum(x["amountCents"] for x in rows)
    saving=min(subtotal,sum(c["savingCents"] for c in used))
    return dict(subtotalCents=subtotal,discountCents=saving,payCents=subtotal-saving,
        applied=used,opportunities=sorted(candidates,key=lambda x:(x["mark"]!="held",x["gapCents"])))


def _rounded(unit, qty):
    return int((unit*qty*100).quantize(Decimal("1"),rounding=ROUND_HALF_UP))


def _projection(row, drop):
    """商城手填行直接使用券前总额。仅对历史行情模拟额外变化。"""
    if row.get("entered"):
        return row
    factor=Decimal(100-drop)/100
    value=_rounded(Decimal(str(row["unitCny"]))*factor,row["actual"])
    return dict(row,amountCents=value)


def _change(before, after, complete):
    current={x["key"]:x for x in after["opportunities"]}
    selected={x["key"] for x in after["applied"]}
    prior={x["key"] for x in before["applied"]}
    lost=[]
    for x in before["applied"]:
        if x["key"] in selected:
            continue
        y=current.get(x["key"])
        subtotal=y["subtotalCents"] if y else 0
        lost.append(dict(key=x["key"],brand=x["brand"],name=x["name"],faceCents=x["faceCents"],
            thresholdCents=x["thresholdCents"],subtotalCents=subtotal,
            gapCents=max(0,x["thresholdCents"]-subtotal),
            reason="无可计券商品" if not y else "未满门槛" if y["gapCents"] else "改用其他券"))
    return dict(payChangeCents=after["payCents"]-before["payCents"],lost=lost,
        gained=[x for x in after["applied"] if x["key"] not in prior],
        reachesShippingAmount=complete and after["payCents"]>=990,
        shippingAtRisk=complete and after["payCents"]<990<=before["payCents"])


def _adjust(rows, changes):
    increments = {code: (qty, delta) for code, qty, delta in changes}
    revised = []
    for row in rows:
        change = increments.get(row["code"])
        if not change:
            revised.append(row)
            continue
        qty, delta = change
        revised.append(dict(row, actual=qty, amountCents=row["amountCents"] + delta))
    return revised


def _next_tier(part, actual, *, include_topup=False):
    """优先整行更便宜的档位；核价时也可选临近的凑券档，不能沿用当前单价。"""
    try:
        _, before = amount(part, actual)
        limit = min(actual * 2, actual + 10_000, int(part["stock"]), 10_000_000)
        choices = []
        for tier in part["tiers"]:
            ladder = int(tier["ladder"])
            if not actual < ladder <= limit or tier.get("priceAfterDiscount") is None:
                continue
            _, _, qty = studio.purchase_quantities(part, ladder)
            if qty <= limit:
                _, cents = amount(part, qty)
                if cents < before or include_topup:
                    choices.append((cents, qty))
        return min(choices)[1] if choices else None
    except (ValueError, TypeError, InvalidOperation, OverflowError, KeyError):
        return None


def _tier_options(rows, parts, held, current):
    """阶梯降价会改变券门槛，按整批重新选券；已填行不套用历史价。"""
    options = []
    for row in rows:
        if row.get("entered"):
            continue
        code = row["code"]
        part = parts[code]
        qty = _next_tier(part, row["actual"])
        if not qty:
            continue
        delta = amount(part, qty)[1] - row["amountCents"]
        after = _best(_adjust(rows, [(code, qty, delta)]), held)
        saving = current["payCents"] - after["payCents"]
        if delta >= 0 or saving <= 0:
            continue
        change = _change(current, after, True)
        options.append(dict(kind="tier", key="tier-" + code, coupon="", code=code,
            extraQty=qty-row["actual"], actual=qty, addCents=delta, reduceCents=saving,
            payCents=after["payCents"], marginCents=None, extrapolated=False, priceRisk=None,
            normalChangeCents=-saving, lost=change["lost"], shippingAtRisk=change["shippingAtRisk"],
            reachesShippingAmount=change["reachesShippingAmount"]))
    return options


def _combined_plan(rows, held, current, candidates):
    """每次按新实付重新选券。不同品牌才能组合，不能直接相加独立方案的节省额。"""
    active = rows
    price = current
    selected = set()
    while len(selected) < 5:
        pick = None
        best = None
        for key, changes in candidates.items():
            if key in selected:
                continue
            trial = _adjust(active, changes)
            quote = _best(trial, held)
            applied = {v["key"] for v in quote["applied"]}
            if not (selected | {key}) <= applied or quote["payCents"] >= price["payCents"]:
                continue
            rank = (quote["payCents"], len(changes), sum(qty for _, qty, _ in changes), key)
            if best is None or rank < best:
                best, pick = rank, (key, trial, quote)
        if not pick:
            break
        key, active, price = pick
        selected.add(key)
    if not selected:
        return None
    changed = [dict(code=after["code"], before=before["actual"], actual=after["actual"],
                    amountCents=after["amountCents"], extraQty=after["actual"] - before["actual"])
               for before, after in zip(rows, active) if before is not after]
    return dict(changes=changed, coupons=[x for x in price["applied"] if x["key"] in selected],
                subtotalCents=price["subtotalCents"], discountCents=price["discountCents"],
                payCents=price["payCents"], reduceCents=current["payCents"] - price["payCents"],
                addCents=price["subtotalCents"] - current["subtotalCents"],
                reachesShippingAmount=price["payCents"] >= 990)


def _topup_risk(rows, parts, held, option, scenarios):
    """加与不加使用同一降幅。若目标券失效，按整批重新选券，包括可能接替的小额券。"""
    code, qty = option["code"], option["actual"]
    unit, _ = amount(parts[code], qty)
    revised = [dict(r, actual=qty, unitCny=unit) if r["code"] == code else r for r in rows]
    coupon = next(c for c in held if c["key"] == option["key"])
    relevant = [r for r in revised if _applies(coupon, r)]
    for baseline in scenarios:
        pct = baseline["dropPercent"]
        if pct not in (1, 3, 5, 10):
            continue
        gap = coupon["threshold"] - sum(_projection(r, pct)["amountCents"] for r in relevant)
        if gap > 0:
            updated = [_projection(r, pct) for r in revised]
            if any(r["amountCents"] <= 0 for r in updated):
                return None
            after = _best(updated, held)
            return dict(dropPercent=pct, gapCents=gap, payChangeCents=after["payCents"]-baseline["payCents"])
    return None


def _topups(rows, parts, coupons, current, *, drop=0, normal=None, regular=None, combine=False,
            simulate=0, scenarios=()):
    """提供可独立选用的补量建议。只有整批已核价时才额外尝试多行重新配单。"""
    held = [c for c in coupons if c["mark"] == "held" and c["eligible"]]
    options = [] if drop else _tier_options(rows, parts, held, current)
    candidates = {}
    original = {row["code"]: row for row in rows}
    for c in held:
        relevant = [row for row in rows if _applies(c, row)]
        gap = c["threshold"] - sum(row["amountCents"] for row in relevant)
        if not 0 < gap < c["amount"]:
            continue
        singles, group = threshold.options(relevant, parts, gap, c["amount"], drop, combine=combine)
        ranked = []
        for changes in singles + ([group] if group else []):
            after = _best(_adjust(rows, changes), held)
            saving = current["payCents"] - after["payCents"]
            applied = next((v for v in after["applied"] if v["key"] == c["key"]), None)
            if saving <= 0 or not applied:
                continue
            extra = sum(qty - original[code]["actual"] for code, qty, _ in changes)
            ranked.append((-saving, len(changes), extra, changes))
            if len(changes) != 1:
                continue
            code, qty, delta = changes[0]
            row = original[code]
            normal_change = -saving
            if drop:
                base = next(r for r in normal if r["code"] == code)
                plain_delta = delta if row["entered"] else amount(parts[code], qty)[1] - base["amountCents"]
                baseline = _best(_adjust(normal, [(code, qty, plain_delta)]), held)
                normal_change = baseline["payCents"] - regular["payCents"]
            simulated_gap = None
            if simulate and any(not x.get("entered") for x in relevant):
                updated = _adjust(relevant, changes)
                for i, x in enumerate(updated):
                    if x["code"] == code and not x.get("entered"):
                        updated[i] = dict(x, unitCny=amount(parts[code], qty)[0])
                simulated_gap = max(0, c["threshold"] - sum(
                    _projection(x, simulate)["amountCents"] for x in updated))
            options.append(dict(kind="coupon", code=code, extraQty=extra, actual=qty, addCents=delta,
                reduceCents=saving, payCents=after["payCents"], coupon=c["name"], key=c["key"],
                simulatedGapCents=simulated_gap, priceRisk=None, lost=_change(current, after, True)["lost"],
                marginCents=applied["marginCents"], extrapolated=bool(row.get("entered")),
                normalChangeCents=normal_change, reachesShippingAmount=after["payCents"] >= 990,
                shippingAtRisk=after["payCents"] < 990 <= current["payCents"]))
        if combine and ranked:
            candidates[c["key"]] = min(ranked)[-1]
    # 优先保留运费门槛和指定降幅下仍可用的券，再按净节省及增购件数比较。
    ordered = sorted(options, key=lambda x: (x["shippingAtRisk"], bool(x.get("simulatedGapCents")),
                                             -x["reduceCents"], x["extraQty"]))
    visible = ordered[:8]
    if scenarios and not any(r.get("entered") for r in rows):
        for option in visible:
            if option["kind"] == "coupon":
                option["priceRisk"] = _topup_risk(rows, parts, held, option, scenarios)
    plan = _combined_plan(rows, held, current, candidates) if candidates else None
    return visible, plan


def _brand_combos(rows, parts, coupons, current, *, drop=0):
    """单品牌多行联合凑单（只针对有效已领券，独立复算净省金额，不改变 replan/topups 语义）。"""
    held = [c for c in coupons if c["mark"] == "held" and c["eligible"]]
    original = {row["code"]: row for row in rows}
    combos = []
    for c in held:
        relevant = [row for row in rows if _applies(c, row)]
        if len(relevant) <= 1:
            continue
        gap = c["threshold"] - sum(row["amountCents"] for row in relevant)
        if not 0 < gap < c["amount"]:
            continue
        singles, group = threshold.options(relevant, parts, gap, c["amount"], drop, combine=True)
        if not group or (len(group) <= 1 and singles):
            continue
        after = _best(_adjust(rows, group), held)
        saving = current["payCents"] - after["payCents"]
        applied = next((v for v in after["applied"] if v["key"] == c["key"]), None)
        if saving <= 0 or not applied:
            continue
        combos.append(dict(
            key=c["key"],
            coupon=c["name"],
            brand=c["brand"],
            changes=[
                dict(
                    code=code,
                    before=original[code]["actual"],
                    actual=qty,
                    extraQty=qty - original[code]["actual"],
                    addCents=delta,
                )
                for code, qty, delta in group
            ],
            extraQty=sum(qty - original[code]["actual"] for code, qty, _ in group),
            addCents=sum(delta for _, _, delta in group),
            reduceCents=saving,
            payCents=after["payCents"],
            marginCents=applied["marginCents"],
            reachesShippingAmount=after["payCents"] >= 990,
            shippingAtRisk=after["payCents"] < 990 <= current["payCents"],
        ))
    combos.sort(key=lambda x: (x["shippingAtRisk"], -x["reduceCents"], x["extraQty"]))
    return combos[:6]


def _summary(price):
    return {k:price[k] for k in ("subtotalCents","discountCents","payCents","applied")}


def _explain_coupons(price, stale, complete):
    """比较单张公开券相对当前组合的增量，不把多个互斥机会相加。"""
    applied = price["applied"]  # _best 已按抵扣金额降序，最多五张、每个品牌一张。
    brands = {x["brandId"]: x for x in applied}
    for option in price["opportunities"]:
        same = brands.get(option["brandId"])
        displaced = same or (applied[-1] if len(applied) == 5 else None)
        delta = option["savingCents"] - (displaced["savingCents"] if displaced else 0)
        if stale:
            status = "stale"
        elif same and same["key"] == option["key"]:
            status = "applied"
        elif option["gapCents"]:
            status = "short"
        elif not complete:
            status = "partial"
        elif option["mark"] == "public" and delta > 0:
            status = "available"
        else:
            status = "sameBrand" if same else "orderLimit"
        option.update(status=status, extraSavingCents=delta if status == "available" else 0,
                      replacesKey=displaced["key"] if displaced and status == "available" else None)


def _risk(rows, parts, coupons, stale, complete, observed, drop):
    if type(drop) is not int or not 1<=drop<=90:
        raise ValueError("模拟降幅须为 1 到 90 之间的整数百分比")
    by_code=checkout.checked(rows,observed)
    # 保留完整活动中的品牌证据，不能因只标记了其中一张已领，就替同缩写商品推断品牌。
    coupons = [dict(c, brandId=_brand_id(c.get("brandId"))) for c in coupons]
    brands = {(c["brandId"], deals.brand_name(c["brand"])) for c in coupons}
    for row in rows:
        row["couponBrandId"], row["brandWarning"] = _coupon_brand(parts[row["code"]], brands)
        if row["brandWarning"]:
            row["review"].append(row["brandWarning"])
    scope=[c for c in deals.unique_coupons(coupons)
           if c["eligible"] and not c.get("blocked") and c["mark"] in ("held", "public")
           and any(_applies(c,x) for x in rows)]
    historic=_best(rows,scope,stale)
    revised=[]
    for row in rows:
        v=by_code.get(row["code"])
        revised.append(dict(row,historicalCents=row["amountCents"],entered=bool(v),
            excluded=bool(v and v.get("excluded")),amountCents=v["amountCents"] if v else row["amountCents"]))
    current=_best(revised,scope,stale)
    _explain_coupons(current,stale,complete)
    current.update(_change(historic,current,complete))
    scenarios=[]
    protection=[]
    if complete and len(by_code)<len(rows):
        for pct in sorted({1,3,5,10,drop}):
            simulated=[_projection(row,pct) for row in revised]
            price=_best(simulated,scope,stale)
            change=_change(current,price,complete)
            scenarios.append(dict(dropPercent=pct,**_summary(price),**change))
            if pct==drop:
                other={x["key"]:x for x in price["opportunities"]}
                for c in current["opportunities"]:
                    y=other.get(c["key"],{})
                    c["simulatedCents"]=y.get("subtotalCents",0)
                    c["simulatedGapCents"]=max(0,c["thresholdCents"]-c["simulatedCents"])
                if not stale:
                    protection, _ = _topups(simulated,parts,scope,price,drop=pct,normal=revised,regular=current)
    topups, plan, brand_combos = [], None, []
    if complete and not stale:
        topups, plan = _topups(revised, parts, scope, current, combine=len(by_code)==len(rows),
                               simulate=drop, scenarios=scenarios)
        brand_combos = _brand_combos(revised, parts, scope, current)
    current.update(lines=revised,complete=complete,shippingThresholdCents=990,shippingCents=None,
        staleCoupons=stale,livePrices=False,enteredCount=len(by_code),historical=_summary(historic),
        priceSource="entered" if by_code and len(by_code)==len(rows) else "mixed" if by_code else "history",
        dropPercent=drop,scenarios=scenarios,protection=protection,
        topups=topups, replan=plan, brandCombos=brand_combos,
        note="单批券前商品小计，不含运费。未填行用历史价，模拟只影响未填行。每品牌一张，最多五张，只计有效已领券。"
             "券后 9.90 元仅为金额条件。加量方案独立比较，改量后须重新核价。")
    return current


def estimate(items, parts, coupons, stale=False, *, observed=None, drop=5):
    sums, source, problems, rows = {}, {}, [], []
    for i,x in enumerate(items,1):
        code = str(x.get("code") or "").strip().upper()
        try:
            if not re.fullmatch(r"C\d{3,12}",code):
                raise ValueError("缺少已确认的立创编码")
            qty = units(x.get("qty"))
            sums[code] = sums.get(code,0) + qty
            source.setdefault(code,[]).append(x)
        except ValueError as e:
            problems.append(dict(line=i, code=code[:18], error=str(e)))
    for code,qty in sums.items():
        p = parts.get(code)
        if not p or p.get("error"):
            problems.append(dict(code=code, error="未在已挂载商品库匹配"))
            continue
        try:
            entry=line(p,qty)
            checks = [studio.check_part(dict(x,qty=qty),p) for x in source[code] if x.get("name") or x.get("package") or x.get("spec")]
            conflict = next((fit for fit in checks if fit["rank"]==2),None)
            if conflict:
                raise ValueError(conflict["note"])
            entry["review"] = list(dict.fromkeys(f["note"] for f in checks if f["rank"]==1))
            rows.append(entry)
        except (ValueError, TypeError, InvalidOperation, OverflowError, KeyError) as e:
            problems.append(dict(code=code, error=str(e) if isinstance(e,ValueError) else "报价数据不完整"))
    result = _risk(rows,parts,coupons,stale,bool(rows) and not problems,[] if observed is None else observed,drop)
    result["issues"]=problems
    return result


def from_studio(base,items,coupons,stale=False,**pricing):
    if len(items)>100:
        raise ValueError("单次估算最多 100 行，请按实际订单分批")
    codes=list(dict.fromkeys(x.get("code","").strip().upper() for x in items if re.fullmatch(
        r"C\d{3,12}",str(x.get("code","")).strip().upper())))
    parts=studio._details(base,codes) if codes else {}
    return estimate(items,bom_prices(base, items, parts),coupons,stale,**pricing)

def bom_prices(base, items, parts):
    # 12 月 22 日构建的详情接口对品牌库仍返回原价。BOM 接口提供逐行折后小计。
    if not parts or studio.release_info(base)["date"] < "2026-12-22":
        return parts
    quantities = {}
    for item in items:
        code = str(item.get("code") or "").strip().upper()
        if code not in parts or (parts[code].get("dataSource") or {}).get("kind") != "brand":
            continue
        try:
            quantities[code] = quantities.get(code, 0) + units(item.get("qty"))
        except ValueError:
            continue  # estimate 仍会逐行报告非法数量。
    requested = []
    for code, qty in quantities.items():
        try:
            studio.purchase_quantities(parts[code], qty)
        except ValueError:
            continue
        requested.append(dict(code=code, quantity=qty))
    if not requested:
        return parts
    quoted = _bom_rows(base, requested)
    result = dict(parts)
    extra = []
    for request in requested:
        code, qty = request["code"], request["quantity"]
        p, row = parts[code], quoted.get(code, {})
        _, _, actual = studio.purchase_quantities(p, qty)
        try:
            unit = _bom_unit(p, row, qty, actual)
            # 当前档只用 BOM 返回的折后价。原始多档阶梯用于筛查值得复核的下一档。
            raw_tiers = p.get("tiers") or []
            if raw_tiers:
                levels = [int(t["ladder"]) for t in raw_tiers]
                active = max(n for n in levels if 0 < n <= actual)
                tiers = [dict(ladder=n, priceAfterDiscount=str(unit) if n == active else None) for n in levels]
            elif p.get("moqSource") == "bom" and type(row.get("minimum")) is int and row["minimum"] > 0:
                tiers = [dict(ladder=row["minimum"], priceAfterDiscount=str(unit))]
            else:
                raise ValueError
            result[code] = dict(p, tiers=tiers, bomCents=row["amountCents"], stock=_available_stock(p, row),
                                brandId=row.get("brandId") or p.get("brandId"))
            if len(raw_tiers) > 1:
                candidate = _next_tier(dict(p, stock=result[code]["stock"]), actual, include_topup=True)
                if candidate:
                    extra.append(dict(code=code, quantity=candidate))
        except (InvalidOperation, ValueError, TypeError, KeyError, OverflowError):
            result[code] = dict(p, bomProblem="BOM 报价、参数或实购量待核对，本行未计入")
    if extra:
        # 只额外请求一次本地离线报价，返回缺失或条件改变时保留原单，放弃不确定建议。
        try:
            alternatives = _bom_rows(base, extra)
        except (ValueError, OSError, TypeError, AttributeError, KeyError):
            return result
        for request in extra:
            code, qty = request["code"], request["quantity"]
            p, row = result[code], alternatives.get(code, {})
            try:
                unit = _bom_unit(p, row, qty, qty)
                p["stock"] = _available_stock(p, row)
                active = max(t["ladder"] for t in p["tiers"] if t["ladder"] <= qty)
                for t in p["tiers"]:
                    if t["ladder"] == active:
                        t["priceAfterDiscount"] = str(unit)
            except (InvalidOperation, ValueError, TypeError, KeyError, OverflowError):
                continue
    return result


def _bom_rows(base, requested):
    response = studio.call(base, "analyze_bom_quotes", files=[dict(name="TuangParts", items=requested)],
                           options=dict(couponIds=[], maxExtraCents=0), detail="full",
                           includeHtml=False, includeWorkbooks=False)
    report = response.get("report") or {}
    batches = report.get("batches") or []
    if report.get("currency") != "CNY" or len(batches) != 1 or batches[0].get("mode") != "estimate":
        raise ValueError("工作台未返回单批人民币 BOM 估价，请核对工作台版本")
    quoted = {}
    codes = {x["code"] for x in requested}
    for row in batches[0].get("rows", []):
        code = row.get("code")
        if code in quoted or code not in codes:
            raise ValueError("工作台返回了重复或不在清单中的编码，请重新核价")
        quoted[code] = row
    return quoted


def _bom_unit(part, row, qty, actual):
    cents = row.get("amountCents")
    if (type(row.get("requested")) is not int or row["requested"] != qty
            or type(row.get("quantity")) is not int or row["quantity"] != actual or row.get("issues")
            or row.get("priceBasis") != "estimate" or row.get("model") != part.get("model")
            or row.get("package") != part.get("package") or type(cents) is not int or cents <= 0
            or (part.get("brandId") and _brand_id(row.get("brandId")) != _brand_id(part["brandId"]))
            or (row.get("brand") and not deals.same_brand(row["brand"], part.get("brand")))):
        raise ValueError
    for field in ("stock", "availableStock"):
        if field in row and (type(row[field]) is not int or row[field] < actual):
            raise ValueError
    unit = Decimal(str(row["unit"]))
    if not unit.is_finite() or unit <= 0 or _rounded(unit, actual) != cents:
        raise ValueError
    return unit


def _available_stock(part, row):
    stock = part.get("stock")
    if not re.fullmatch("[0-9]+", str(stock)):
        return None
    return min(int(stock), row.get("stock", int(stock)), row.get("availableStock", int(stock)))
