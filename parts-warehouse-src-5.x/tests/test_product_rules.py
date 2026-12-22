"""以隔离商品和采购记录复核分类、候选和核价的一致性。"""
from unittest.mock import patch

from _helper import TempData, item
from test_market import calc, claim, coupon, part
from warehouse import category_match, estimate, inventory, parse, planning, studio, tables
from warehouse import withdraw_match as match


def test_device_numbers_are_not_capacitor_values():
    for model in ("1N60", "1N34", "2N305", "１Ｎ６０", "1n60", "1N4148", "2N7002"):
        assert not match.infer_value_cat(model)
        assert match.norm_value("capacitor", model + " C12345") is None
        assert not category_match.match({"name": model})["automatic"]
    rows = parse.parse_excel("商品型号,数量\n1N60,5\n2N305,8".encode(), "明细.csv", None)["items"]
    assert [r["sub"] for r in rows] == [tables.UNCAT, tables.UNCAT]
    assert match.offer_fit(item("1N60", 1), item("1.60nF", 5))["rank"] != 0
    assert match.offer_fit(item("1N60", 1), item("1N60", 5))["rank"] == 0
    for value, pf in (("4n7", 4700), ("2n2", 2200), ("1N60F", 1600), ("1.6nF", 1600)):
        assert match.norm_value("capacitor", value) == ("cap", pf)
        assert category_match.match({"name": value})["sub"] == "贴片电容(MLCC)"


def test_secondary_ratings_do_not_substitute_for_the_requested_type():
    need = item("100mΩ", 2)
    for other in (item("4.7uH", 5, spec="100mΩ"),
                  item("L-01", 5, spec="4.7uH 100mΩ"),
                  item("L-02", 5, spec="100mΩ", sub="贴片电感")):
        assert match.offer_fit(need, other)["rank"] == 2
    assert match.offer_fit(need, item("0.1Ω", 5, sub="贴片电阻"))["rank"] == 0
    code = "C11001"
    need = dict(need, code=code)
    wrong = part(model="L-01", name="4.7uH 100mΩ", value="100mΩ", category="贴片电感")
    assert studio.check_part(need, wrong)["rank"] == 2
    assert not estimate.estimate([need], {code: wrong}, [])["complete"]
    assert studio.check_part(need, dict(wrong, category=""))["rank"] == 2
    with TempData() as root:
        inventory.intake(root, [item("4.7uH", 5, spec="100mΩ " + code, sub="贴片电感")])
        plan = planning.plan(root, {"items": [{"item": need}]})
        assert not plan["lines"] and plan["shortage"] == 2


def test_purchase_multiple_and_quantity_match_in_search_review_and_quote():
    p = part(quantityMultiple=None, splitRatio=10)
    code = p["code"]
    need = item(p["model"], 3, code=code)
    with patch.object(studio, "_details", return_value={code: p}):
        result = studio.search(".", code, need)[0]
        assert result["fit"]["rank"] == 0
        assert result["quantityMultiple"] == result["fit"]["planned"] == 10
        review = studio.review(".", dict(items=[need, dict(need, qty=8)]), pricing=([], False))
        assert not review["blocked"]
        assert all(r["quantityMultiple"] == 10 and r["planned"] == 20 for r in review["lines"])
        assert review["quote"]["lines"][0]["actual"] == 20
    assert p["quantityMultiple"] is None and "fit" not in p


def test_unknown_or_invalid_purchasing_constraints_block_all_paths():
    for fields in (dict(quantityMultiple=None), dict(minBuy=None), dict(quantityMultiple=-2),
                   dict(quantityMultiple="1.5"), dict(dataSource=dict(kind="brand")),
                   dict(dataSource=dict(minimumQuantityKnown=False)), dict(minBuy=10_000_001)):
        p = part(**fields)
        code = p["code"]
        need = item(p["model"], 3, code=code)
        with patch.object(studio, "_details", return_value={code: p}):
            fit = studio.search(".", code, need)[0]["fit"]
            assert fit["rank"] == 2 and fit["planned"] is None
            assert studio.review(".", dict(items=[need]))["blocked"]
            q = estimate.from_studio(".", [need], [])
            assert not q["complete"] and not q["lines"] and not q["replan"]


def test_studio_respects_explicit_short_codes_and_footprint_prefixes():
    p = part(code="C123", package="R0603", value="10kΩ")
    need = item("10k", 1, code="C123")
    assert studio.check_part(need, p)["rank"] == 0
    assert studio.check_part(dict(need, package="C0603"), p)["rank"] == 2
    assert studio.check_part(dict(need, package="0805"), p)["rank"] == 2


def test_shared_brand_abbreviation_never_stacks_or_recommends_a_topup():
    p = part(brand="ABC")
    a, b = [claim(coupon(i=i, brand=brand, amount=8, minimum=10))
            for i, brand in enumerate(("ABC(甲牌)", "ABC(乙牌)"), 1)]
    for variants in ([a, b], [b, a], [a, dict(b, mark="public")], [a, dict(b, eligible=False)]):
        q = calc(p, 10, variants)
        assert q["complete"] and q["payCents"] == 1000 and not q["applied"]
        assert not q["opportunities"] and not q["protection"]
        assert q["lines"][0]["brandWarning"] in q["lines"][0]["review"]
        assert all(not scenario["applied"] for scenario in q["scenarios"])
        cart = calc(p, 10, variants, observed=[dict(code=p["code"], qty=10, amountCents=950)])
        assert cart["payCents"] == 950 and not cart["topups"] and not cart["replan"]
    # 缩写只指向一个品牌编号时依然可以匹配。数据来源编号不能当品牌编号用。
    assert calc(p, 10, [a])["payCents"] == 200
    only_source = dict(p, dataSource=dict(p["dataSource"], id="1"))
    assert not calc(only_source, 10, [a, b])["applied"]


def test_full_brand_or_explicit_brand_id_keeps_only_the_matching_coupon():
    a = claim(coupon(i=1, brand="ABC(甲牌)", amount=4, minimum=10))
    b = claim(coupon(i=2, brand="ABC(乙牌)", amount=8, minimum=10))
    alias = claim(coupon(i=3, brand="ABC", amount=9, minimum=10))
    assert not calc(part(brand="ABC"), 10, [a, b, alias])["applied"]
    for p, variants in ((part(brand="abc（甲牌）"), [a, b, alias]),
                        (part(brand="ABC", brandId=1), [a, b]),
                        (part(brand="ABC", brandId="001"), [b, a])):
        q = calc(p, 10, variants)
        assert [c["key"] for c in q["applied"]] == [a["key"]]
        assert q["payCents"] == 600 and not q["lines"][0]["brandWarning"]
    conflict = calc(part(brand="ABC(甲牌)", brandId=2), 10, [a, b])
    assert conflict["lines"][0]["brandWarning"] and not conflict["applied"]
    # 同一品牌的两张券仍然只取更优抵扣。
    better = claim(coupon(i=4, brand="ABC(甲牌)", brandIds="1", amount=7, minimum=10))
    q = calc(part(brand="ABC(甲牌)"), 10, [a, better])
    assert len(q["applied"]) == 1 and q["payCents"] == 300


def test_unrelated_brand_can_still_replan_when_another_line_is_ambiguous():
    a = part(i=1, brand="ABC")
    b = part(i=2, brand="清晰品牌")
    coupons = [claim(coupon(i=i, brand=brand, amount=8, minimum=10))
               for i, brand in enumerate(("ABC(甲牌)", "ABC(乙牌)", b["brand"]), 1)]
    cart = [dict(code=p["code"], qty=9) for p in (a, b)]
    q = estimate.estimate(cart, {p["code"]: p for p in (a, b)}, coupons,
                          observed=[dict(x, amountCents=900) for x in cart])
    assert q["subtotalCents"] == 1800 and q["replan"]["payCents"] == 1100
    assert [r["code"] for r in q["replan"]["changes"]] == [b["code"]]
    assert {r["code"] for r in q["topups"]} == {b["code"]}
