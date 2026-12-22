"""虚构采购计划。逐批复核已领券、公开券试算、回退档位及表内约束。"""
from copy import deepcopy
from decimal import Decimal

import _helper
from test_checkout import invalid
from test_market import coupon, claim
from warehouse import deals, purchase_sheet, sheet_review


def row(line=1, **values):
    item = dict(line=line, batch="01", kind="mall", model=f"测试-{line}", original="", brand="甲牌",
                code=f"C123{line}", refs="", requested=6, actual=10, baseQty=6, unit="1",
                baseUnit="1.25", minimum=1, multiple=1, stock=200, couponId="1", note="", issues=[])
    item.update(values)
    if "amountCents" not in item:
        item["amountCents"] = deals.cents(Decimal(item["unit"]) * item["actual"]) if item["unit"] else None
    return item


def check(rows, cards=(), **kwargs):
    sheet = dict(name="测试", rows=rows)
    original = deepcopy((sheet, cards))
    result = sheet_review.review(sheet, cards, **kwargs)
    assert (sheet, cards) == original
    return result


def test_public_cards_are_only_hypothetical_and_scoped_to_marked_rows():
    rows = [row(couponId="001"), row(2, couponId="", actual=20, baseQty=20)]
    result = check(rows, [claim(coupon(), "public"), claim(coupon(2, amount=9, brandIds="1"))])
    quote, sim = result["quote"], result["simulation"]
    assert result["availableIds"] == ["1"] and not result["excludedIds"]
    assert quote["payCents"] == 3000 and quote["netSavingCents"] == -250
    assert sim["subtotalCents"] == 3000 and sim["payCents"] == 2500
    assert sim["baseCents"] == 2750 and sim["netSavingCents"] == 250
    assert sim["extraCents"] == 250 and sim["extraQty"] == 4
    card, = sim["batches"][0]["applied"]
    assert card["subtotalCents"] == 1000 and card["id"] == "1"
    assert result["couponDetails"] == [dict(id="1", brand="甲牌", extraQty=4,
                                           netSavingCents=250, status="simulated")]
    held = check(rows, [claim(coupon())])
    assert held["simulation"] is None and held["quote"] == sim
    assert held["couponDetails"][0]["status"] == "held"
    # 没有注明券号的商品同样参与无券档位核算，不能挪来凑门槛。
    separate = check([row(actual=9), row(2, couponId="")], [claim(coupon())])
    assert separate["quote"]["baseCents"] == 1500 and not separate["quote"]["discountCents"]
    assert "还差 ¥1.00" in separate["quote"]["batches"][0]["warnings"][0]
    assert separate["couponDetails"][0]["status"] == "unavailable"
    assert separate["couponDetails"][0]["netSavingCents"] is None


def test_small_savings_are_optional_and_held_and_simulated_differences_stay_separate():
    rows = [row(baseUnit="1"), row(2, brand="乙牌", couponId="2", baseUnit="1", actual=11)]
    cards = [claim(coupon()), claim(coupon(2, brand="乙牌", amount=5.7), "public")]
    s = check(rows, cards)
    assert s["heldCouponDetails"][1]["status"] == "unavailable"
    assert s["heldCouponDetails"][1]["netSavingCents"] is None
    assert s["quote"]["lighter"] == dict(ids=["1"], fewer=4, deltaCents=100, checkShipping=False)
    tip = s["simulation"]["lighter"]
    assert tip == dict(ids=["1", "2"], fewer=9, deltaCents=170, checkShipping=False)
    changed = check(rows, cards, excluded_ids=tip["ids"])
    assert changed["payChangeCents"] == 170 and changed["heldPayChangeCents"] == -400
    assert changed["changedQty"] == 9 and not changed["quote"]["lighter"] and not changed["simulation"]
    assert not check([row(baseUnit=None)], cards)["quote"]["lighter"]
    assert not check([row(baseUnit="1", issues=["核对价格"])], cards)["quote"]["lighter"]
    assert not check([row(baseUnit="1")], cards, stale=True)["quote"]["lighter"]
    assert not check([row(baseUnit="1")], [claim(coupon(amount=5.01))])["quote"]["lighter"]
    # 释放同品牌券位会启用另一张券，不能把两张券的账面净省直接相加。
    same = [row(baseUnit="1"), row(2, couponId="2", baseQty=10)]
    result = check(same, [claim(coupon()), claim(coupon(2, brandIds="1", amount=4))])
    assert result["quote"]["lighter"]["deltaCents"] == -300


def test_rollback_changes_only_the_selected_coupon_and_reprices_the_base_quantity():
    rows = [row(), row(2, brand="乙牌", couponId="2"), row(3, brand="丙牌", couponId="")]
    cards = [claim(coupon(), "public"), claim(coupon(2, brand="乙牌"))]
    result = check(rows, cards, excluded_ids=[1, "001"])
    assert result["changedQty"] == 4 and result["payChangeCents"] == 250
    assert result["excludedIds"] == ["1"] and result["simulation"] is None
    assert result["couponDetails"][0]["status"] == "excluded"
    assert result["couponDetails"][0]["netSavingCents"] == 250
    assert result["rows"][0] == dict(rows[0], actual=6, unit="1.25", amountCents=750, excluded=True)
    assert result["rows"][1:] == rows[1:]
    assert result["quote"]["subtotalCents"] == 2750 and result["quote"]["payCents"] == 2250
    both = check(rows, cards, excluded_ids=["1", "2"])
    assert both["changedQty"] == 8 and both["payChangeCents"] == 500
    assert both["quote"]["extraQty"] == 4 and both["quote"]["netSavingCents"] == -250
    for bad in ("1", True, [""], ["0"], ["10.5"]):
        invalid(check, rows, cards, excluded_ids=bad)


def test_missing_lower_tier_blocks_the_entire_card_without_borrowing_a_price():
    cards = [claim(coupon()), claim(coupon(2, brand="乙牌"), "public")]
    for values in (dict(baseUnit=None), dict(baseQty=None), dict(baseQty=5), dict(baseQty=7, multiple=2)):
        rows = [row(), row(2, **values), row(3, brand="乙牌", couponId="2")]
        result = check(rows, cards, excluded_ids=["1", "2"])
        assert result["blockedIds"] == ["1"] and result["excludedIds"] == ["2"]
        assert result["changedQty"] == 4 and result["rows"][:2] == rows[:2]
        assert result["quote"]["discountCents"] == 500
        assert result["quote"]["baseCents"] is None and result["quote"]["netSavingCents"] is None
        assert result["couponDetails"][0]["netSavingCents"] is None
        assert any("未取消" in i["error"] for i in result["issues"])
    # 数量没变时只用原价，尤其不能把起订余量统计成凑券增购。
    same = check([row(baseQty=10, baseUnit=None)], cards, excluded_ids=["1"])
    assert same["changedQty"] == same["quote"]["extraQty"] == 0
    assert same["quote"]["baseCents"] == 1000 and same["payChangeCents"] == 500


def test_batches_are_independent_and_identical_campaigns_cannot_stack():
    card = claim(coupon())
    partial = [row(actual=6), row(2, actual=6, batch="02")]
    assert not check(partial, [card])["quote"]["discountCents"]
    combined = check([row(actual=6), row(2, actual=6)], [card])["quote"]
    assert combined["discountCents"] == 500 and combined["batches"][0]["applied"][0]["subtotalCents"] == 1200
    both = check([row(), row(2, batch="02", couponId="001")], [card, card])["quote"]
    assert both["discountCents"] == 500 and "不重复" in both["batches"][1]["warnings"][0]
    conflict = check([row()], [card, dict(card, amount=400)])
    assert not conflict["quote"]["discountCents"] and conflict["simulation"] is None
    many = check([row(i, batch=str(i)) for i in range(10)], [card])["quote"]
    assert many["discountCents"] == 500 and not many["withinBindingLimit"] and not many["reachesShippingAmount"]
    small = check([row(), row(2, batch="02", actual=6)], [card])["quote"]
    assert small["payCents"] == 1100 and not small["reachesShippingAmount"]


def test_same_brand_limit_five_per_order_and_no_assumed_account_eligibility():
    rows = [row(i, couponId=str(i), brand=f"品牌{i}") for i in range(1, 7)]
    cards = [claim(coupon(i, brand=f"品牌{i}", amount=i)) for i in range(1, 7)]
    rows.append(row(7, couponId="7", brand="品牌1"))
    cards.append(claim(coupon(7, brand="品牌1", amount=9, brandIds="1")))
    batch, = check(rows, cards)["quote"]["batches"]
    assert [x["id"] for x in batch["applied"]] == ["7", "6", "5", "4", "3"]
    assert len(batch["warnings"]) == 2
    for card in (claim(coupon(), "used"), claim(coupon(), "ignore"), claim(coupon(brand="乙牌")),
                 claim(coupon(customerType="student_auth"), "public"), claim(coupon(brandFirstOrder=True), "public"),
                 claim(coupon(catalogIds="8", catalogNames="限类目")), claim(coupon(limitProductCodes="C1234"))):
        result = check([row()], [card])
        assert result["simulation"] is None and result["quote"]["discountCents"] == 0
    assert check([row()], [claim(coupon(customerType="student_auth"))])["quote"]["discountCents"] == 500
    for mark in ("public", "held"):
        result = check([row()], [claim(coupon(), mark)], stale=True)
        assert result["simulation"] is None and result["quote"]["discountCents"] == 0
        assert "过期" in result["quote"]["batches"][0]["warnings"][0]
    ambiguous = [claim(coupon(brand="ABC(品牌甲)")), claim(coupon(2, brand="ABC(品牌乙)"))]
    assert not check([row(brand="ABC")], ambiguous)["quote"]["discountCents"]
    assert check([row(brand="ABC（品牌甲）")], ambiguous)["quote"]["discountCents"] == 500


def test_each_price_drop_uses_unrounded_units_at_both_purchase_quantities():
    # 1.0005 × 10 为 10.005 元，先舍入再打九五折会高估一分。
    quote = check([row(unit="1.0005")], [claim(coupon(minimum="9.51"))])["quote"]
    assert quote["subtotalCents"] == 1001
    scenarios = quote["scenarios"]
    assert [s["dropPercent"] for s in scenarios] == [1, 3, 5, 10]
    assert not scenarios[1]["lost"]
    five = scenarios[2]
    assert five["lost"] == [dict(id="1", brand="甲牌", gapCents=1)]
    assert five["payCents"] == 950 and five["baseCents"] == 713 and five["netSavingCents"] == -237
    assert five["rollbackIds"] == ["1"] and five["rollbackQty"] == 4 and five["rollbackSavingCents"] == 237
    direct = check([row(unit=None, baseQty=10, amountCents=1000)], [claim(coupon())])["quote"]
    assert direct["payCents"] == 500 and direct["scenarios"] == []


def test_price_drop_rolls_back_only_costly_lost_cards_with_known_tiers():
    cards = [claim(coupon()), claim(coupon(2, brand="乙牌")), claim(coupon(3, brand="丙牌"))]
    rows = [row(), row(2, brand="乙牌", couponId="2", baseUnit="2.00"),
            row(3, brand="丙牌", couponId="3", baseUnit=None)]
    s = check(rows, cards)["quote"]["scenarios"][-1]
    assert len(s["lost"]) == 3 and s["netSavingCents"] is None
    assert s["rollbackIds"] == ["1"] and s["rollbackSavingCents"] == 225 and s["rollbackQty"] == 4
    assert check(rows, cards, excluded_ids=["1"])["quote"]["scenarios"][-1]["payCents"] == s["payCents"]-225


def test_stock_minimum_and_order_multiple_problems_are_explicit():
    for bad in (dict(minimum=None), dict(minimum=1000), dict(multiple=3), dict(stock=None),
                dict(stock=9), dict(requested=11), dict(code=""), dict(unit=None, amountCents=None)):
        result = check([row(**bad)], [claim(coupon())])
        assert result["issues"] and not result["quote"]["complete"]
        assert not result["quote"]["discountCents"] and not result["quote"]["reachesShippingAmount"]
        assert not result["quote"]["scenarios"]
    reel = check([row(minimum=1000, actual=1000, stock=2000, baseQty=1000)])
    assert any("起购 1000" in x["error"] for x in reel["issues"])


def test_duplicate_codes_cannot_create_threshold_or_reuse_stock_across_orders():
    cards = [claim(coupon())]
    duplicate = check([row(actual=6), row(2, actual=6, code="C1231")], cards)
    assert not duplicate["quote"]["discountCents"] and not duplicate["quote"]["complete"]
    assert not duplicate["quote"]["batches"][0]["complete"]
    assert all("同批" in i["error"] for i in duplicate["issues"])
    split = [row(stock=20), row(2, code="C1231", batch="02", couponId="", stock=19)]
    result = check(split, cards)
    assert not result["quote"]["discountCents"] and not result["quote"]["complete"]
    assert all("合计 20 件" in i["error"] for i in result["issues"])
    # 取消增购后应重新核验库存，原表库存不足时不虚构相对原表的完整差价。
    restored = check(split, cards, excluded_ids=["1"])
    assert restored["quote"]["complete"] and restored["payChangeCents"] is None
    assert all(b["complete"] for b in restored["quote"]["batches"])
    assert restored["quote"]["extraQty"] == 4 and restored["changedQty"] == 4
    assert check([split[0], dict(split[1], stock=20)], cards)["quote"]["discountCents"] == 500


def test_low_stock_notice_is_per_code_and_rechecked_after_rollback():
    cards = [claim(coupon())]
    limited = [row(stock=15)]
    result = check(limited, cards)
    assert result["quote"]["complete"] and result["quote"]["discountCents"] == 500
    warning, = result["issues"]
    assert "余 5 件不足本批用量 10 件" in warning["error"]
    assert not check(limited, cards, excluded_ids=["1"])["issues"]
    assert not check([row(stock=20)], cards)["issues"]
    split = [row(stock=21, minimum=5), row(2, code="C1231", batch="02", minimum=5, stock=25)]
    result = check(split, cards)
    warning, = result["issues"]
    assert "余 1 件不足起购量 5 件" in warning["error"]
    assert all(b["complete"] for b in result["quote"]["batches"])


def test_stock_external_pending_and_mall_are_never_combined():
    raw = ("批次,型号,原型号,编码,品牌,净需,实购,无券量,起订步长,可售库存,单价,券号\n"
           "本仓,样品,原号,,甲牌,3,3,3,,2,,\n"
           "单询,独立订货,,,乙牌,2,1000,2,1000,1000,0.005,1\n"
           "淘宝,外购,,,乙牌,2,2,2,1,,1.25,\n"
           "缺口待询,待询,,,乙牌,3,0,0,,,,\n")
    cards = [claim(coupon())]
    sheet, = purchase_sheet.parse(raw.encode(), "采购明细.csv")
    result = check(sheet["rows"], cards)
    assert result["requested"] == 10 and result["stockQty"] == 3 and result["pendingCount"] == 1
    assert result["externalCents"] == 750 and result["quote"]["payCents"] == 0
    assert not result["quote"]["batches"] and not result["quote"]["complete"] and not result["availableIds"]
    problems = " ".join(i["error"] for i in result["issues"])
    assert all(x in problems for x in ("1000", "本仓可用", "替代型号", "待询价", "非商城"))
    mall = check([row(actual=6)] + sheet["rows"], cards)
    assert mall["quote"]["subtotalCents"] == 600 and not mall["quote"]["discountCents"]
