"""结算只读核对，含分币舍入、跨批与折后失券。"""
import io
import _helper
from test_market import part,claim,coupon,calc
from warehouse import checkout as sheet, estimate as e, studio
from openpyxl import Workbook


def invalid(fn,*args,**kw):
    try:
        fn(*args,**kw)
    except ValueError:
        return
    raise AssertionError("应拒绝无效数据")


def order(**kwargs):
    p=part(tiers=[dict(ladder=1,priceAfterDiscount="1.06")])
    return calc(p,20,[claim(coupon(amount=20,minimum=21))],**kwargs)


def test_one_cent_coupon_cliff_and_shipping():
    x=order()
    assert x["priceSource"]=="history" and x["payCents"]==120
    assert x["applied"][0]["marginCents"]==20
    assert x["applied"][0]["headroomPct"]==0.94
    a,b,c,d=x["scenarios"]
    assert a["lost"][0]["gapCents"]==1
    assert b["dropPercent"]==3 and b["lost"][0]["gapCents"]==44
    assert b["payCents"]==2056 and b["payChangeCents"]==1936
    assert c["lost"][0]["gapCents"]==86 and d["payCents"]==1908
    z=x["protection"][0]
    assert z["extraQty"]==1 and z["payCents"]==115
    assert z["normalChangeCents"]==106 and z["reduceCents"]==1899 and z["shippingAtRisk"]
    assert not x["topups"] and x["applied"][0]["simulatedGapCents"]==86


def test_actual_replaces_without_double_discount():
    inp=[dict(code="C11001",qty=20,amountCents=2056)]
    x=order(observed=inp)
    assert x["enteredCount"]==1 and x["priceSource"]=="entered" and not x["scenarios"]
    assert x["payCents"]==2056 and x["payChangeCents"]==1936 and x["lost"][0]["gapCents"]==44
    assert x["lines"][0]["historicalCents"]==2120 and x["lines"][0]["amountCents"]==2056
    assert x["topups"][0]["extrapolated"] and x["topups"][0]["payCents"]==159
    inp[0]["amountCents"]=2100
    assert order(observed=inp)["payCents"]==100
    inp[0]["excluded"]=True
    z=order(observed=inp)
    assert z["payCents"]==2100 and z["lost"][0]["reason"]=="无可计券商品" and not z["topups"]


def test_partial_input_only_other_rows_simulated():
    a,b=part(),part(i=2)
    parts={p["code"]:p for p in (a,b)}
    cart=[dict(code=k,qty=10) for k in parts]
    coupons=[claim(coupon(amount=10,minimum=18))]
    x=e.estimate(cart,parts,coupons,observed=[dict(code=a["code"],qty=10,amountCents=850)],drop=7)
    assert x["priceSource"]=="mixed" and x["payCents"]==850
    assert [s["dropPercent"] for s in x["scenarios"]]==[1,3,5,7,10]
    assert x["scenarios"][2]["payCents"]==800 and x["scenarios"][3]["payCents"]==1780
    assert x["scenarios"][3]["lost"][0]["gapCents"]==20
    assert x["applied"][0]["enteredRows"]==1


def test_expired_unknown_unheld_and_lesser_coupon_fallback():
    big=claim(coupon(amount=20,minimum=21))
    small=claim(coupon(i=2,amount=15,minimum=19,brandIds="1"))
    p=part(tiers=[dict(ladder=1,priceAfterDiscount="1.06")])
    assert calc(p,20,[big,small],stale=True)["discountCents"]==0
    assert not calc(p,20,[big],stale=True)["protection"]
    r=calc(p,20,[big,small])["scenarios"][1]
    assert r["payCents"]==556 and r["gained"][0]["faceCents"]==1500 and r["lost"][0]["gapCents"]==44
    inactive={**small,"eligible":False}
    for ineligible in [inactive,{**small,"mark":"public"}]:
        assert calc(p,20,[big,ineligible])["scenarios"][1]["payCents"]==2056
    v=calc(p,20,[big,small],observed=[dict(code="C11001",qty=20,amountCents=2056)])
    assert v["gained"][0]["key"]==small["key"] and v["discountCents"]==1500
    assert v["payCents"]==556 and v["payChangeCents"]==436
    assert not calc(part(tiers=[]),1,[big])["scenarios"]


def test_tier_crossing_and_multiplier_under_drop():
    p=part(minBuy=5,quantityMultiple=5,tiers=[dict(ladder=1,priceAfterDiscount="1.06"),dict(ladder=25,priceAfterDiscount="0.84")])
    cs=[claim(coupon(amount=20,minimum=21))]
    opt=calc(p,20,cs)["protection"][0]
    assert opt["actual"]==30 and opt["payCents"]==394
    assert not calc(dict(p,stock=29),20,cs)["protection"]
    risk=calc(part(),10)["scenarios"][1]
    assert risk["shippingAtRisk"] and not risk["reachesShippingAmount"]
    assert not calc(part(),10)["scenarios"][0]["shippingAtRisk"]


def test_quantity_identity_and_strict_cents():
    row=dict(code="C11001",qty=20,amountCents=2056)
    for fields in [dict(code="C9999"),dict(qty=19),dict(qty=True),dict(amountCents=True),
                   dict(amountCents=20.56),dict(amountCents=-1),dict(amountCents=0),
                   dict(excluded=1),dict(amount=123),dict(amountCents=10**12)]:
        invalid(order,observed=[{**row,**fields}])
    invalid(order,observed=[row,row])
    for v in [0,91,True,1.5,"3",None]:
        invalid(order,drop=v)


def test_cart_text_xlsx_and_no_formulas():
    expected=[dict(code="C11001",qty=20,amountCents=2056)]
    assert sheet.parse_text("C 编码\t实购量\t折后券前小计（元）\r\nc11001\t20\t￥20.56")==expected
    assert sheet.parse_file("商品编码,购买数量,折后小计\nC11001,20,20.56".encode("gb18030"),"测试.csv")==expected
    b=Workbook()
    b.active.append(["C11001",20,20.56])
    f=io.BytesIO()
    b.save(f)
    assert sheet.parse_file(f.getvalue(),"核对.xlsx")==expected
    b.active.cell(1,3,"=20.56")
    f=io.BytesIO()
    b.save(f)
    invalid(sheet.parse_file,f.getvalue(),"核对.xlsx")
    for v in ["C11001,20,20.56\nC11001,20,20.56","C11001,20,","C11001,20,1.123",
              "编码,数量,单价\nC11001,20,1","C11001,20,20.56,备注","C11001,20,-1",
              "C11001,20,0","C11001,20,NaN","C11001,20,=1+1","C11001,20.5,20",""]:
        invalid(sheet.parse_text,v)


def test_project_binding_and_no_cross_batch_shipping():
    b=[dict(id=str(i),name="批次"+str(i),goodsCents=1500,payCents=500,discountCents=1000,items=[{}]) for i in range(2)]
    r=dict(binding={"projectVersion":3},previewId="abc",baseline=dict(totals=dict(payCents=1000,goodsCents=3000),
           duplicateCouponIds=[],withinBindingLimit=True),margins=[dict(batchId="0",marginCents=8),dict(batchId="1",marginCents=25)],scenarios=[])
    q=studio.project_risk(r,r["binding"],"abc",b)
    assert not q["reachesShippingAmount"] and len(q["batches"][0]["margins"])==1
    assert q["batches"][1]["margins"][0]["marginCents"]==25
    invalid(studio.project_risk,r,{"projectVersion":4},"abc",b)
    invalid(studio.project_risk,r,r["binding"],"old",b)
    r["baseline"]["duplicateCouponIds"]=["10"]
    invalid(studio.project_risk,r,r["binding"],"abc",b)
