"""只读购物车快照和重新配单。所有数据来自临时目录或测试夹具。"""
import io
import json
from pathlib import Path
import time
from unittest.mock import patch

from _helper import TempData
from test_checkout import invalid
from test_market import claim, coupon, part
from warehouse import cart_snapshot as cart, estimate


def sample():
    row = dict(code="C55159907", qty=5, amountCents=2361)
    return dict(format="tuangparts-cart-v1", source=cart.CART_URL,
                capturedAt=time.time_ns() // 1_000_000, rows=[row], selectedCount=1, subtotalCents=2361)


def encode(value):
    return json.dumps(value).encode()


def test_cart_file_freshness_shape_and_total():
    snap = sample()
    t = snap["capturedAt"]
    assert cart.parse(encode(snap), now_ms=t + 600000) == snap
    for now in [t - 5001, t + 600001]:
        invalid(cart.parse, encode(snap), now_ms=now)
    for changes in [dict(format="v2"), dict(source=cart.CART_URL + ".old"),
                    dict(capturedAt=True), dict(selectedCount=True), dict(subtotalCents=2361.0),
                    dict(rows=[]), dict(rows=snap["rows"] * 2, selectedCount=2, subtotalCents=4722),
                    dict(selectedCount=2), dict(subtotalCents=2360), dict(notes="extra")]:
        invalid(cart.parse, encode({**snap, **changes}))
    for changes in [dict(code="C123四"), dict(qty=True), dict(qty=5.0), dict(qty=0),
                    dict(qty=10_000_001), dict(amountCents=0), dict(amountCents=2361.0),
                    dict(excluded=True), dict(name="extra")]:
        invalid(cart.parse, encode(dict(snap, rows=[{**snap["rows"][0], **changes}])))
    for raw in [b'\xfe', b"{" + b" " * cart.MAX_BYTES, b"[]", b"[" * 1200,
                encode(snap).replace(b'"qty": 5', b'"qty": 4, "qty": 5')]:
        invalid(cart.parse, raw)


def test_cart_only_desktop_reads_fixed_file_http_needs_upload():
    from server import create_app
    from bridge import Bridge
    with TempData() as root, patch.object(cart, "_downloads", return_value=Path(root)):
        invalid(cart.latest)
        snap = sample()
        folder = Path(root) / "TuangParts"
        folder.mkdir()
        (folder / "cart-v1.json").write_bytes(encode(snap))
        assert cart.latest() == snap
        app = create_app(root, Path(root))
        url = "/api/market/cart"
        client = app.test_client()
        with patch.object(cart, "latest", side_effect=AssertionError("HTTP 不允许读本机文件")) as reader:
            for args in ({}, {"path": "cart-v1.json"}):
                assert not client.post(url, json=args).get_json()["ok"]
            assert not reader.called
            f = {"file": (io.BytesIO(encode(snap)), "cart-v1.json")}
            uploaded = client.post(url, data=f).get_json()
            assert uploaded["ok"] and uploaded["rows"] == snap["rows"]
        via_bridge = Bridge(app, lambda: root).request("POST", url, {"path": "ignore.json"})
        assert via_bridge == uploaded


def revise(parts, prices, coupons):
    batch = [dict(code=p["code"], qty=qty) for p, (qty, _) in zip(parts, prices)]
    observed = [dict(row, amountCents=cents) for row, (_, cents) in zip(batch, prices)]
    return estimate.estimate(batch, {p["code"]: p for p in parts}, coupons, observed=observed)


def test_combination_is_cheaper_than_any_single_or_stock_limited():
    # 现价 4 元和 3 元，补 7 元刚好达标。单行补量至少 8 元。
    cs = [claim(coupon(amount=20, minimum=21))]
    p, q = part(i=1), part(i=2)
    prices = [(2, 800), (2, 600)]
    result = revise([p, q], prices, cs)
    plan = result["replan"]
    assert plan["addCents"] == 700 and plan["payCents"] == 100 and plan["reduceCents"] == 1300
    assert [x["actual"] for x in plan["changes"]] == [3, 3]
    assert plan["payCents"] < min(x["payCents"] for x in result["topups"])
    limited = revise([dict(p, stock=3), dict(q, stock=3)], prices, cs)
    assert not limited["topups"] and limited["replan"] == plan
    assert not revise([dict(p, stock=2), dict(q, stock=3)], prices, cs)["replan"]


def test_replan_reprices_after_each_brand_and_keeps_coupon_limit():
    parts = [part(i, "品牌" + str(i), stock=12) for i in range(1, 7)]
    cs = [claim(coupon(i, p["brand"], amount=i+2, minimum=12)) for i, p in enumerate(parts, 1)]
    r = revise(parts, [(10, 1000)] * 6, cs)
    plan = r["replan"]
    assert len(plan["changes"]) == len(plan["coupons"]) == 5
    assert plan["subtotalCents"] == 7000
    assert plan["discountCents"] == 3000 and plan["payCents"] == 4000 and plan["reduceCents"] == 2000
    assert all(x["code"] != parts[0]["code"] and x["actual"] == 12 for x in plan["changes"])
    assert all(x["actual"] == 10 for x in r["lines"])


def test_replan_exact_rounding_multiple_and_stale_guard():
    p = part(minBuy=5, quantityMultiple=5, tiers=[dict(ladder=1, priceAfterDiscount="4.97")])
    cs = [claim(coupon(amount=20, minimum=24))]
    # 跨门槛所需的整包增量比券更贵，应继续用原单。
    assert not revise([p], [(5, 2361)], cs)["replan"]
    p = dict(p, minBuy=1, quantityMultiple=1)
    plan = revise([p], [(5, 2361)], cs)["replan"]
    assert plan["changes"][0]["actual"] == 6 and plan["subtotalCents"] == 2833
    assert plan["payCents"] == 833
    assert not revise([p], [(5, 2361)], [dict(cs[0], mark="public")])["replan"]
    rows = [dict(code=p["code"], qty=5)]
    obs = [dict(rows[0], amountCents=2361)]
    for stale, values in ((True, obs), (False, []), (False, [dict(obs[0], excluded=True)])):
        r = estimate.estimate(rows, {p["code"]: p}, cs, stale, observed=values)
        assert not r["replan"]


def test_replan_uses_changed_tier_and_stops_when_net_not_lower():
    p = part(minBuy=5, quantityMultiple=5, stock=30, tiers=[
        dict(ladder=1, priceAfterDiscount="1.06"), dict(ladder=25, priceAfterDiscount="0.84")])
    cs = [claim(coupon(amount=20, minimum=21))]
    r = revise([p], [(20, 2056)], cs)
    plan = r["replan"]
    assert plan["changes"][0]["actual"] == 30
    assert plan["subtotalCents"] == 2444 and plan["payCents"] == 444
    assert not revise([dict(p, stock=29)], [(20, 2056)], cs)["replan"]
    lower = claim(coupon(i=2, amount=18, minimum=20, brandIds="1"))
    assert not revise([p], [(20, 2056)], cs + [lower])["replan"]
