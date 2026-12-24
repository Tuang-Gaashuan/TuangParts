"""分批核价、缺项与阶梯补量的边界。全部料号、价格和券均为测试数据。"""
from unittest.mock import patch

import _helper
from test_checkout import invalid
from test_market import calc, claim, coupon, part
from warehouse import deals, estimate, studio


def test_missing_catalog_entries_are_not_products_or_stageable():
    good = part()
    rows = [dict(code=c, qty=1) for c in (good["code"], "C88888", "C99999", "C88888")]
    # 工作台可能返回错误占位行、直接缺行或返回清单之外的无关商品。
    payload = dict(items=rows)
    answer = dict(parts=[good, dict(code="C88888", error="编码不存在"), part(i=4)])
    with patch.object(studio, "call", return_value=answer) as call:
        assert not studio.search(".", "C88888")
        result = studio.review(".", payload)
        assert result["blocked"] and result["covered"] == 1 and result["distinct"] == 3
        assert result["missingCodes"] == ["C88888", "C99999"]
        assert result["lines"][0]["planned"] == 1
        assert all(x["rank"] == 2 and x["planned"] is None for x in result["lines"][1:])
        invalid(studio.transfer, ".", dict(payload, digest=result["digest"]), True)
        assert all(x.args[1] == "get_part_details" for x in call.call_args_list)
    q = estimate.estimate(rows, {p["code"]: p for p in answer["parts"]}, [])
    assert len(q["lines"]) == 1 and len(q["issues"]) == 2 and not q["complete"]
    assert all("匹配" in i["error"] for i in q["issues"])
    assert not q["topups"] and not q["reachesShippingAmount"]


def tier_part(next_price="0.90", first_price="1.50", **kw):
    return part(quantityMultiple=2, tiers=[
        dict(ladder=1, priceAfterDiscount=first_price),
        dict(ladder=10, priceAfterDiscount=next_price)
    ], **kw)


def test_cheaper_ladder_reselects_coupons_and_keeps_original_quantity():
    p = tier_part()
    q = calc(p, 7)
    assert q["payCents"] == 1200 and q["lines"][0]["actual"] == 8
    offer, = q["topups"]
    assert offer["kind"] == "tier" and offer["actual"] == 10 and offer["extraQty"] == 2
    assert offer["priceRisk"] is None
    assert offer["reduceCents"] == 300 and offer["addCents"] == -300 and offer["shippingAtRisk"]
    assert not calc(p, 7, [claim(coupon(amount=4))])["topups"]  # 多买丢券，实付反升。
    cheaper, = calc(p, 7, [claim(coupon(amount=1))])["topups"]
    assert cheaper["reduceCents"] == 200 and cheaper["lost"][0]["gapCents"] == 100
    assert not calc(p, 7, observed=[dict(code=p["code"], qty=8, amountCents=1180)])["topups"]
    assert not calc(tier_part(stock=9), 7)["topups"]
    assert not calc(tier_part(next_price=None), 7)["topups"]
    assert not calc(p, 7, stale=True)["topups"]
    for stock in (None, True, "?", 8.5):
        partial = calc(tier_part(stock=stock), 7)
        assert not partial["complete"] and not partial["lines"] and not partial["topups"]


def test_small_pack_can_cross_twice_requested_but_not_unknown_ladders():
    c = claim(coupon(amount=9, minimum=10))
    p = part(quantityMultiple=2, tiers=[dict(ladder=1, priceAfterDiscount="1.05")])
    option, = calc(p, 2, [c])["topups"]
    assert option["actual"] == 10 and option["extraQty"] == 8 and option["kind"] == "coupon"
    assert option["reduceCents"] == 60 and option["simulatedGapCents"] == 2
    assert option["priceRisk"] == dict(dropPercent=5, gapCents=2, payChangeCents=798)
    assert not calc(p, 2, [dict(c, mark="public")])["topups"]
    assert not calc(p, 2, [claim(coupon(amount=8, minimum=10))])["topups"]
    assert not calc(p, 2, [claim(coupon(amount=14, minimum=15))])["topups"]
    p["tiers"].append(dict(ladder=6, priceAfterDiscount=None))
    assert not calc(p, 2, [c])["topups"]


def test_first_lost_coupon_prices_both_quantities_at_the_same_discount():
    p = part(quantityMultiple=2, tiers=[dict(ladder=1, priceAfterDiscount="1.05")])
    big = claim(coupon(amount=9, minimum=10))
    small = claim(coupon(2, amount=8, minimum="9.80", brandIds="1"))
    # 改量后 10.50 元，降 5% 为 9.98 元。失去大券后改用小券，仍比原量的 2.00 元省 2 分。
    offer, = calc(p, 2, [big, small], drop=7)["topups"]
    assert offer["priceRisk"] == dict(dropPercent=5, gapCents=2, payChangeCents=-2)
    assert offer["simulatedGapCents"] == 23
    # 1% 就失券时应取最早一档，不随另选的模拟档变化。
    fragile = claim(coupon(amount=9, minimum="10.50"))
    offer, = calc(p, 2, [fragile], drop=10)["topups"]
    assert offer["priceRisk"] == dict(dropPercent=1, gapCents=10, payChangeCents=832)
    assert calc(p, 2, [claim(coupon(amount=9, minimum=9))])["topups"][0]["priceRisk"] is None
    assert calc(p, 2, [big], observed=[dict(code=p["code"], qty=2, amountCents=210)])[
        "topups"][0]["priceRisk"] is None
    other = part(i=2, brand="乙牌")
    items = [dict(code=x["code"], qty=2) for x in [p, other]]
    q = estimate.estimate(items, {x["code"]: x for x in [p, other]}, [big],
                          observed=[dict(items[1], amountCents=270)])
    assert q["priceSource"] == "mixed" and q["topups"][0]["priceRisk"] is None


def native_price(part, extra):
    def quote(base, command, **params):
        assert command == "analyze_bom_quotes"
        assert params["options"] == dict(couponIds=[], maxExtraCents=0)
        req, = params["files"][0]["items"]
        qty = req["quantity"]
        assert qty in (8, 10)
        row = dict(code=part["code"], model=part["model"], package=part["package"], brandId="1",
                   priceBasis="estimate", requested=qty, quantity=qty, amountCents=800, unit=1, issues=[])
        if qty == 10:
            if isinstance(extra, Exception):
                raise extra
            row.update(extra)
        return dict(report=dict(currency="CNY", batches=[dict(mode="estimate", rows=[row])]))
    with patch.object(studio, "release_info", return_value=dict(date="2026-12-22")), \
            patch.object(studio, "_details", return_value={part["code"]: part}), \
            patch.object(studio, "call", side_effect=quote) as calls:
        q = estimate.from_studio(".", [dict(code=part["code"], qty=8)],
                                 [claim(coupon(amount=5, minimum=10))], drop=10)
        assert calls.call_count == 2
        return q


def test_next_ladder_requires_an_independent_verified_bom_quote():
    p = tier_part(first_price="1.4", next_price="1.3")
    valid = dict(unit=0.9, amountCents=900)
    q = native_price(p, valid)
    assert q["subtotalCents"] == 800 and q["payCents"] == 800
    option, = q["topups"]
    assert option["actual"] == 12 and option["reduceCents"] == 220
    assert option["marginCents"] == 80 and option["simulatedGapCents"] == 28
    assert option["priceRisk"] == dict(dropPercent=10, gapCents=28, payChangeCents=252)
    assert p["tiers"][1]["priceAfterDiscount"] == "1.3"
    # 下一档报价缺失、库存不够或商品不一致，均不丢弃已经核实的原始行。
    for extra in (ValueError("暂不可用"), dict(valid, brandId="7"), dict(valid, quantity=12),
                  dict(valid, stock=None), dict(valid, availableStock=10), dict(valid, unit=0.8),
                  dict(valid, model="另一型号"), dict(valid, issues=["待核实"])):
        result = native_price(p, extra)
        assert result["complete"] and result["subtotalCents"] == 800 and not result["topups"]


def test_batch_limits_reconcile_margins_and_bound_shipping():
    batches = [dict(id=str(i), name=f"订单 {i}", goodsCents=1000, discountCents=500,
                    payCents=500, couponsUsed=1, items=[{}]) for i in range(10)]
    margins = [dict(batchId=x["id"], couponId=i) for i, x in enumerate(batches, 1)]
    report = dict(binding={}, previewId=None, margins=margins, scenarios=[],
                  baseline=dict(totals=dict(payCents=5000, goodsCents=10000, discountCents=5000),
                                duplicateCouponIds=[], withinBindingLimit=True))
    risk = studio.project_risk(report, {}, None, batches)
    assert not risk["withinBindingLimit"] and not risk["reachesShippingAmount"]
    duplicate = [*margins[:-1], dict(margins[-1], couponId="1")]
    invalid(studio.project_risk, dict(report, margins=duplicate), {}, None, batches)
    invalid(studio.project_risk, dict(report, margins=margins[:-1]), {}, None, batches)
    wrong = [dict(batches[0], goodsCents=999), dict(batches[1], goodsCents=1001), *batches[2:]]
    invalid(studio.project_risk, report, {}, None, wrong)
    six = [*margins, *(dict(batchId="0", couponId=i) for i in range(11, 16))]
    invalid(studio.project_risk, dict(report, margins=six), {}, None,
            [dict(batches[0], couponsUsed=6), *batches[1:]])


def test_duplicate_campaigns_cannot_create_an_extra_discount():
    one = claim(coupon(1, "甲牌"))
    two = claim(coupon(2, "乙牌"))
    third = claim(coupon(3, "丙牌"))
    goods = [part(i, name) for i, name in enumerate(("甲牌", "乙牌", "丙牌"), 1)]
    items = [dict(code=p["code"], qty=10) for p in goods]

    def quote(*cards):
        return estimate.estimate(items, {p["code"]: p for p in goods}, list(cards))

    same = quote(one, one, two, third)
    assert len(same["opportunities"]) == len(same["applied"]) == 3
    assert {x["couponId"] for x in same["applied"]} == {"1", "2", "3"}
    assert same["discountCents"] == 1500
    for conflict in (dict(two, id="001"), dict(one, mark="used"), dict(one, threshold=100)):
        q = quote(one, conflict, third)
        assert [x["couponId"] for x in q["applied"]] == ["3"]
        assert q["discountCents"] == 500 and q["payCents"] == 2500
    assert not quote(dict(one, id=""), dict(two, id=0))["applied"]
    group = dict(code=200, result=dict(CouponModelVOListMap={"a": [one, one], "b": [third]}))
    with patch.object(deals, "_coupon", side_effect=lambda row: row):
        assert deals.parse(group) == [one, third]
        group["result"]["CouponModelVOListMap"]["b"].append(dict(two, id=1))
        assert deals.parse(group) == [third]


def test_partial_rows_and_inconsistent_multibatch_totals_are_rejected():
    row = dict(code="C12345", amountCents=1200)
    batch = dict(id="a", name="订单", goodsCents=1200, discountCents=500, payCents=700,
                 couponsUsed=1, items=[row])
    margin = dict(batchId="a", couponId=4, discountCents=500)
    baseline = dict(totals=dict(goodsCents=1200, payCents=700, discountCents=500),
                    coupons=[dict(margin, couponId="4")], duplicateCouponIds=[], withinBindingLimit=True)
    report = dict(binding={}, previewId=None, baseline=baseline, margins=[margin], scenarios=[])
    assert studio.project_risk(report, {}, None, [batch])["quotedCents"] == 700
    for change in (dict(goodsCents=None), dict(complete=False), dict(unknown=True),
                   dict(items=[]), dict(items=[dict(row, amountCents=1201)]),
                   dict(items=[dict(row, amountCents=None)]), dict(items=[dict(code=row["code"])])):
        invalid(studio.project_risk, report, {}, None, [dict(batch, **change)])
    for change in (dict(margins=[dict(margin, couponId=None)]),
                   dict(margins=[dict(margin, discountCents=400)]),
                   dict(baseline=dict(baseline, coupons=[dict(margin, couponId=5)])),
                   dict(baseline=dict(baseline, coupons=[margin, margin])),
                   dict(baseline=dict(baseline, orders=2)), dict(complete=False)):
        invalid(studio.project_risk, dict(report, **change), {}, None, [batch])


def test_unverified_workbench_risk_does_not_publish_a_false_total():
    project = dict(id="project", name="示例", version=1)
    calls = []
    def workbench(_, command, **kw):
        calls.append(command)
        if command == "list_projects":
            return dict(projects=[project])
        if command == "open_task":
            return dict(taskId="task")
        if command == "get_project":
            return dict(status="ok", result=dict(binding=dict(projectVersion=1)))
        if command == "get_shopping_list":
            return dict(status="ok", result=dict(items=[dict(code="C12345")], batches=[
                dict(id="a", payCents=100), dict(id="b", payCents=100)]))
        if command == "analyze_purchase_risk":
            raise ValueError("同一券号在多批重复使用")
        assert command == "close_task"
    with patch.object(studio, "call", side_effect=workbench):
        result = studio.transfer(".", dict(id=project["id"]))
    assert result["amount"] is None and result["risk"] is None
    assert result["items"] and "暂不显示合计" in result["warning"]
    assert calls[-1] == "close_task"
