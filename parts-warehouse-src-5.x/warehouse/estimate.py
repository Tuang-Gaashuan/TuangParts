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
    source = part.get("dataSource") or {}
    minimum, multiple, n = studio.purchase_quantities(part, qty)
    if part.get("stock") is None or int(part["stock"]) < n:
        raise ValueError("商城历史库存不足或未知")
    unit, gross = amount(part, n)
    return dict(code=part["code"], model=part.get("model",""), brand=part["brand"],
                category=part.get("category",""), package=part.get("package",""),
                requested=qty, actual=n, minimum=minimum, multiple=multiple, extra=n-qty,
                unitCny=unit, amountCents=gross, quotedAt=source.get("fetchedAt") or "")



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
        candidates.append(dict(key=c["key"],brand=c["brand"],brandId=c["brandId"],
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
            if any(x["brandId"] == y["brandId"] for y in used):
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


def _topups(rows, parts, coupons, current, *, drop=0, normal=None, regular=None, combine=False):
    """提供可独立选用的补量建议。只有整批已核价时才额外尝试多行重新配单。"""
    held = [c for c in coupons if c["mark"] == "held" and c["eligible"]]
    options, candidates = [], {}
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
            options.append(dict(code=code, extraQty=extra, actual=qty, addCents=delta,
                reduceCents=saving, payCents=after["payCents"], coupon=c["name"], key=c["key"],
                marginCents=applied["marginCents"], extrapolated=bool(row.get("entered")),
                normalChangeCents=normal_change, reachesShippingAmount=after["payCents"] >= 990,
                shippingAtRisk=after["payCents"] < 990 <= current["payCents"]))
        if combine and ranked:
            candidates[c["key"]] = min(ranked)[-1]
    ordered = sorted(options, key=lambda x: (x["shippingAtRisk"], -x["reduceCents"], x["extraQty"]))
    plan = _combined_plan(rows, held, current, candidates) if candidates else None
    return ordered[:8], plan


def _summary(price):
    return {k:price[k] for k in ("subtotalCents","discountCents","payCents","applied")}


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
    scope=[c for c in coupons if c["eligible"] and any(_applies(c,x) for x in rows)]
    historic=_best(rows,scope,stale)
    revised=[]
    for row in rows:
        v=by_code.get(row["code"])
        revised.append(dict(row,historicalCents=row["amountCents"],entered=bool(v),
            excluded=bool(v and v.get("excluded")),amountCents=v["amountCents"] if v else row["amountCents"]))
    current=_best(revised,scope,stale)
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
    topups, plan = [], None
    if complete and not stale:
        topups, plan = _topups(revised, parts, scope, current, combine=len(by_code)==len(rows))
    current.update(lines=revised,complete=complete,shippingThresholdCents=990,shippingCents=None,
        staleCoupons=stale,livePrices=False,enteredCount=len(by_code),historical=_summary(historic),
        priceSource="entered" if by_code and len(by_code)==len(rows) else "mixed" if by_code else "history",
        dropPercent=drop,scenarios=scenarios,protection=protection,
        topups=topups, replan=plan,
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
        if not p:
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
    return estimate(items,parts,coupons,stale,**pricing)
