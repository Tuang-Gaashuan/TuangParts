from _helper import TempData
from datetime import timedelta
from unittest.mock import patch
from warehouse import deals as d,estimate as e

def coupon(i=1,brand="甲牌",amount=5,minimum=10,**changes):
    t=d.now()
    row=dict(couponType="product",orderType="mall_order",brandNames=brand,brandIds=str(i),
             couponId=str(i),couponName=f"测试优惠{i}",couponValidType="time_scope",
             couponValidBeginTime=(t-timedelta(days=1)).isoformat(),
             couponValidEndTime=(t+timedelta(days=3)).isoformat(),
             couponAmount=amount,minOrderMoney=minimum,isEnable=True,customerType="all",
             catalogIds="-2",catalogNames="元器件所有目录")
    row.update(changes)
    return d._coupon(row)

def claim(c,mark="held",needs=()):
    return d.context(dict(time=d.now().isoformat(),coupons=[c]),dict(marks={c["key"]:mark},watched=[]),needs)[0]

def part(i=1,brand="甲牌",**kw):
    x=dict(code=f"C1100{i}",model=f"EX-{i}",brand=brand,category="贴片电阻",package="0603",
           minBuy=1,quantityMultiple=1,stock=100000,
           tiers=[dict(ladder=1,priceAfterDiscount=1)],
           dataSource=dict(kind="brand",minimumQuantityKnown=True,fetchedAt="2026-01-10"))
    return {**x,**kw}

def calc(p,n,cs=None,**kw):
    return e.estimate([dict(code=p["code"],qty=n)],{p["code"]:p},cs or [],**kw)

def test_conditions_and_categories():
    assert coupon(brandNames="甲,乙",brandIds="1,2") is None
    assert coupon(couponType="freight") is None
    assert coupon(isInvalid=True) is None
    assert coupon(catalogIds="-1",catalogNames="MRO所有目录")["blocked"]
    assert coupon(productCode="C100")["blocked"]
    assert coupon(customerType="unknown")["blocked"]
    for args in (dict(customerType="student_auth"),dict(brandFirstOrder=True),dict(customerType="plus")):
        c=coupon(**args)
        assert c["condition"] and not claim(c,"public")["eligible"]
        assert claim(c)["eligible"]
    c=coupon(catalogNames="贴片电容(MLCC)",catalogIds="10")
    assert calc(part(),12,[claim(c)])["discountCents"]==0
    assert calc(part(category="贴片电容(MLCC)"),12,[claim(c)])["discountCents"]==500
    assert not claim(coupon(limitProductCodes="C211"))["eligible"]

def test_held_vs_new_used_or_old():
    p=part()
    c=coupon()
    for mark in ("public","used","ignore"):
        assert calc(p,11,[claim(c,mark)])["payCents"]==1100
    assert calc(p,11,[claim(c)],stale=True)["payCents"]==1100
    assert calc(p,11,[claim(c)])["payCents"]==600
    assert not calc(p,2,[claim(c)])["topups"]
    assert e.amount(part(tiers=[dict(ladder=1,priceAfterDiscount="0.045")]),1)[1]==5

def test_amount_combines_codes_and_rounds_up():
    p=part(quantityMultiple=10,minBuy=10,tiers=[dict(ladder=1,priceAfterDiscount="0.8"),dict(ladder=20,priceAfterDiscount="0.7")])
    r=e.estimate([dict(code=p["code"].lower(),qty=11),dict(code=p["code"],qty=5)],{p["code"]:p},[claim(coupon())])
    assert r["complete"] and len(r["lines"])==1
    assert r["lines"][0]["requested"]==16 and r["lines"][0]["actual"]==20
    assert r["subtotalCents"]==1400 and r["payCents"]==900
    for kw in (dict(stock=9,minBuy=10),dict(minBuy=None),dict(tiers=[]),
               dict(quantityMultiple=0),dict(dataSource=dict(kind="brand")),dict(dataSource=dict(minimumQuantityKnown=False))):
        r=calc(part(**kw),1)
        assert not r["complete"] and r["issues"] and not r["lines"]
    assert not calc(p,1.5)["complete"]

def test_one_coupon_per_brand_and_order_limit():
    parts=[part(i,"测试"+str(i)) for i in range(1,7)]
    cs=[claim(coupon(i,p['brand'],amount=i)) for i,p in enumerate(parts,1)]
    cs+=[claim(coupon(30,parts[0]["brand"],amount=9,brandIds="1"))]
    r=e.estimate([dict(code=p['code'],qty=10) for p in parts],{p["code"]:p for p in parts},cs)
    assert len(r["applied"])==5
    assert r["discountCents"]==(9+6+5+4+3)*100
    assert len({c["brand"] for c in r["applied"]})==5

def test_topup_requires_lower_net_and_warns_threshold():
    p=part()
    c=claim(coupon(amount=6,minimum=12))
    r=calc(p,10,[c])
    assert r["payCents"]==1000 and r["reachesShippingAmount"]
    assert r["topups"][0]["extraQty"]==2 and r["topups"][0]["reduceCents"]==400
    assert r["topups"][0]["shippingAtRisk"]
    assert not calc(p,10,[c],stale=True)["topups"]
    assert not calc(part(stock=11),10,[c])["topups"]
    assert not calc(p,6,[c])["topups"]
    assert not calc(p,10,[claim(coupon(amount=1,minimum=13))])["topups"]
    assert not calc(part(quantityMultiple=10),10,[c])["topups"]

def test_brand_mapping_and_program_scope():
    assert d.same_brand("ABC(甲牌)","甲牌") and d.same_brand("abc","ABC（甲牌）")
    assert not d.same_brand("ABC(甲牌)","ABC(乙牌)")
    needs=[dict(name="样品",brand="ABC(甲牌)",qty=4,label="测试",source="bom") for _ in range(200)]
    r=claim(coupon(brand="甲牌"),"public",needs)
    assert r["relevant"] and len(r["matches"])==12
    assert not claim(coupon(brand="ABC(乙牌)"),"public",needs)["relevant"]
    assert not claim(coupon(brand="AB"),"public",needs)["relevant"]

def test_feed_refresh_notifications_and_expiration():
    with TempData() as root:
        c=coupon(amount=9,minimum=10)
        t=d.now()
        with patch.object(d,"fetch",return_value=[c]) as mock:
            assert d.snapshot(root,"auto",t)["stale"] and not mock.called
            d.save_pref(root,dict(mode="digest"))
            snap=d.snapshot(root,"auto",t)
            assert not snap["stale"]
            d.snapshot(root,"auto",t+timedelta(hours=5))
            assert mock.call_count==1
            d.snapshot(root,"auto",t+timedelta(hours=6))
            assert mock.call_count==2
        rows=d.context(snap,d.prefs(root),[])
        d.save_pref(root,dict(mute=1))
        assert d.notification(root,rows,snap) is None
        d.save_pref(root,dict(mute=0))
        assert d.notification(root,rows,snap)["count"]==1
        assert d.notification(root,rows,snap) is None
        # 快照读取已模拟推进 6 小时，确认时钟不能早于这份快照。
        with patch.object(d,"now",return_value=t+timedelta(hours=6)):
            d.save_pref(root,dict(mark="held",key=c["key"]))
        near=d.snapshot(root,at=t+timedelta(hours=26))
        rows=d.context(near,d.prefs(root),[])
        assert rows[0]["expiring"] and d.notification(root,rows,near)["tab"]=="held"
        assert not d.notification(root,rows,near)
        with patch.object(d,"fetch",side_effect=OSError("offline")):
            old=d.snapshot(root,"auto",t+timedelta(hours=31))
            assert old["error"] and old["stale"] and len(old["coupons"])==1
            assert not d.notification(root,rows,old)
        assert not d.snapshot(root,at=t+timedelta(days=4))["coupons"]

def test_brand_conditions_change_drops_claim():
    with TempData() as root:
        c=coupon()
        with patch.object(d,"fetch",return_value=[c]):
            d.snapshot(root,"force")
        d.save_pref(root,dict(mark="held",key=c["key"]))
        newer=coupon(minimum=15,couponValidBeginTime=c["start"],couponValidEndTime=c["end"])
        with patch.object(d,"fetch",return_value=[newer]):
            snap=d.snapshot(root,"force")
        assert d.context(snap,d.prefs(root),[])[0]["mark"]=="public"


def test_public_coupon_increment_compares_against_selected_not_face_value():
    active=claim(coupon(amount=5))
    small=claim(coupon(2,amount=3,brandIds="1"))
    public=claim(coupon(3,amount=12,brandIds="1"),"public")
    short=claim(coupon(4,minimum=11,brandIds="1"))
    rows=[active,small,public,short]
    q=calc(part(),10,rows)
    by_key={x["key"]:x for x in q["opportunities"]}
    assert q["discountCents"]==500 and by_key[active["key"]]["status"]=="applied"
    assert by_key[small["key"]]["status"]=="sameBrand"
    assert by_key[short["key"]]["gapCents"]==100 and by_key[short["key"]]["status"]=="short"
    better=by_key[public["key"]]
    assert better["status"]=="available" and better["extraSavingCents"]==500
    assert better["replacesKey"]==active["key"]
    assert calc(part(),10,[public],stale=True)["opportunities"][0]["extraSavingCents"]==0
    q=e.estimate([dict(code="C11001",qty=10),dict(code="",qty=1)],{"C11001":part()},[public])
    assert not q["complete"] and q["opportunities"][0]["extraSavingCents"]==0


def test_public_coupon_competes_for_fifth_place():
    parts=[part(i,"牌号"+str(i)) for i in range(1,7)]
    rows=[claim(coupon(i,p["brand"],amount=i),"held" if i<=5 else "public") for i,p in enumerate(parts,1)]
    q=e.estimate([dict(code=p["code"],qty=10) for p in parts],{p["code"]:p for p in parts},rows)
    option=next(x for x in q["opportunities"] if x["mark"]=="public")
    assert q["discountCents"]==1500 and option["extraSavingCents"]==500
    assert option["replacesKey"]==rows[0]["key"]
    rows[-1]["amount"]=100
    q=e.estimate([dict(code=p["code"],qty=10) for p in parts],{p["code"]:p for p in parts},rows)
    option=next(x for x in q["opportunities"] if x["mark"]=="public")
    assert option["status"]=="orderLimit" and option["extraSavingCents"]==0


def test_restricted_coupon_confirmation_and_stale_mark():
    with TempData() as root:
        c=coupon(customerType="student_auth")
        action=dict(key=c["key"],mark="held")
        t=d.now()
        for age,confirmed in ((0,False),(24,True),(-1,True)):
            d._write(root,d.SNAP,dict(time=(t-timedelta(hours=age)).isoformat(),coupons=[c]))
            try:
                d.save_pref(root,{**action,"qualified":confirmed})
            except ValueError:
                pass
            else:
                raise AssertionError("未核实资格或快照失效时不应标记已领")
        d._write(root,d.SNAP,dict(time=t.isoformat(),coupons=[c]))
        assert d.save_pref(root,{**action,"qualified":True})["marks"][c["key"]]=="held"
        assert coupon(customerType="unknown",couponName="PLUS")["blocked"]
        assert coupon(usageRuleJson="自定义使用条件")["blocked"]


def test_coupon_matches_do_not_repeat_linked_quantities():
    base=dict(brand="甲牌",name="10k",label="样例",qty=8)
    needs=[dict(base,source="cart"),dict(base,source="bom",unlistedQty=0),
           dict(base,source="low",unlistedQty=3,review=True)]
    matches=claim(coupon(),"public",needs)["matches"]
    assert [(m["source"],m["qty"]) for m in matches]==[("cart",8),("low",3)]
    assert matches[1]["review"]
