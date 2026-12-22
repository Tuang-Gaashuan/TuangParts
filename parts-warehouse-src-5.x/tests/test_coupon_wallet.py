"""官网可见券面的核对。临时仓库，禁用联网，不使用真实登录信息。"""
from datetime import timedelta
import io
import json
import time
from pathlib import Path
from unittest.mock import patch

from _helper import TempData
from test_api import Api
from test_market import coupon
from warehouse import deals
from server import create_app

WALLET = "https://member.szlcsc.com/member/couponList.html"
CENTER = "https://www.szlcsc.com/huodong.html"
PREVIEW = "/api/market/wallet"
APPLY = "/api/market/wallet/apply"


def voucher(i, **extra):
    return coupon(i, "甲牌", 10, 11, couponName="10元甲牌品牌商品券", **extra)


def feed(root, rows):
    deals._write(root, deals.SNAP, dict(time=deals.now().isoformat(), coupons=rows))


def capture(*rows, source=WALLET, age=0):
    return dict(format="tuangparts-coupons-v1", source=source,
                capturedAt=int(time.time()*1000)-age, rows=list(rows))


def card(state="held", **extra):
    return {"name":"10元甲牌品牌商品券", "amount":1000, "threshold":1100, "status":state, **extra}


def preview(a, data):
    return a.must(a.post(PREVIEW, files={"coupons-v1.json":json.dumps(data).encode()}))


def selection(p, **overrides):
    return dict({"snapshot":p["snapshot"],"digest":p["digest"],
                 "keys":[x["key"] for x in p["rows"] if x["selected"]]}, **overrides)


def test_wallet_preview_does_not_write_and_applies_once_per_selection():
    with TempData() as d, patch.object(deals,"fetch",side_effect=AssertionError("不应联网")):
        a=Api(d)
        first,other=voucher(1),coupon(2,"乙牌")
        feed(d,[first,other])
        deals.save_pref(d,dict(key=other["key"],mark="held",watch=True))
        before=deals.prefs(d)
        p=preview(a,capture(card(),card()))
        assert len(p["rows"])==1 and p["rows"][0]["selected"] and deals.prefs(d)==before
        a.bad(a.post(APPLY,selection(p,keys=[other["key"]])))
        assert deals.prefs(d)==before
        a.must(a.post(APPLY,selection(p)))
        after=deals.prefs(d)
        assert after["marks"]=={first["key"]:"held",other["key"]:"held"} and after["watched"]==before["watched"]
        a.bad(a.post(APPLY,selection(p)))
        status=deals.context(deals.snapshot(d),after,[])
        x=next(r for r in status if r["key"]==first["key"])
        assert x["markSource"]=="website" and x["markAt"]
        p=preview(a,capture(card("used")))
        assert p["rows"][0]["selected"]
        a.must(a.post(APPLY,selection(p)))
        assert deals.prefs(d)["marks"][first["key"]]=="used"
        p=preview(a,capture(card()))
        assert not p["rows"][0]["selected"]
        deals.save_pref(d,dict(key=first["key"],mark="public"))
        a.bad(a.post(APPLY,selection(p,keys=[first["key"]])))
        assert first["key"] not in deals.prefs(d)["marks"]
        x=next(r for r in deals.context(deals.snapshot(d),deals.prefs(d),[]) if r["key"]==first["key"])
        assert not x.get("markSource")


def test_wallet_skips_uncertain_activity_and_requires_check_for_conditions():
    with TempData() as d:
        a=Api(d)
        first=voucher(1)
        for choices,rows in [([first,voucher(2)],[card()]),([first],[card(),card("used")]),
                             ([first],[card(threshold=1200)]),([first],[card(name="10元乙牌品牌商品券")]),
                             ([voucher(1,catalogIds="-1")],[card()])]:
            feed(d,choices)
            p=preview(a,capture(*rows))
            assert not p["rows"] and p["unmatched"]
            assert not deals.prefs(d)["marks"]
        restricted=voucher(3,customerType="student_auth")
        feed(d,[restricted])
        p=preview(a,capture(card()))
        assert not p["rows"][0]["selected"] and p["rows"][0]["condition"]
        a.bad(a.post(APPLY,selection(p,keys=[restricted["key"]])))
        a.must(a.post(APPLY,selection(p,keys=[restricted["key"]],qualified=[restricted["key"]])))
        assert deals.prefs(d)["marks"][restricted["key"]]=="held"


def test_wallet_bad_input_old_file_and_origin_are_rejected():
    with TempData() as d:
        a=Api(d)
        feed(d,[voucher(1)])
        good=capture(card())
        for bad in (capture(card(),age=601000),capture(card(),age=-10000),capture(),
                    capture(card(status="public")),capture(card(amount=True)),capture(card(name=" ")),
                    capture(card(),source=WALLET+"?other=1"),dict(good,extra=1),capture(card(customer="private"))):
            a.bad(a.post(PREVIEW,files={"coupons-v1.json":json.dumps(bad).encode()}))
        assert not deals.prefs(d)["marks"]
        client=create_app(d,Path(d)).test_client()
        with patch("warehouse.cart_snapshot._downloads",return_value=Path(d)):
            folder=Path(d)/"TuangParts"
            folder.mkdir()
            (folder/"coupons-v1.json").write_text(json.dumps(good),"utf8")
            assert not client.post(PREVIEW,json={}).get_json()["ok"]
            p=a.must(a.post(PREVIEW,{}))
            assert p["rows"][0]["selected"]
            a.bad(a.post(PREVIEW,dict(after=good["capturedAt"])))
            assert client.post(PREVIEW,data={"file":(io.BytesIO(json.dumps(good).encode()),"v.json")}).get_json()["ok"]
        feed(d,[voucher(2)])
        a.bad(a.post(APPLY,selection(p)))
        assert not deals.prefs(d)["marks"]


def test_wallet_paste_does_not_turn_a_claim_counter_or_a_coupon_offer_into_a_held_coupon():
    with TempData() as d:
        a=Api(d)
        feed(d,[voucher(1)])
        for pasted in ("10元甲牌品牌商品券 满11可用 已领 112人 立即抢券","10元甲牌品牌商品券 满11可用",
                       "10元甲牌品牌商品券 满11可用 已过期", "10元甲牌品牌商品券 满11可用 已领完"):
            a.bad(a.post(PREVIEW,dict(text=pasted)))
        p=a.must(a.post(PREVIEW,dict(text="用户中心\n￥10\n满11可用\n10元甲牌品牌商品券\n立即使用\n个人数据不会保存")))
        assert "个人数据" not in str(p) and p["snapshot"]["source"]=="paste"
        a.must(a.post(APPLY,selection(p)))
        assert list(deals.prefs(d)["marks"].values())==["held"]
        assert "个人数据" not in deals._file(d,deals.PREFS).read_text("utf8")
        old=deals.now()-timedelta(days=2)
        deals._write(d,deals.SNAP,dict(time=old.isoformat(),coupons=[voucher(1)]))
        a.bad(a.post(PREVIEW,files={"coupons-v1.json":json.dumps(capture(card())).encode()}),"刷新")


def test_wallet_keeps_adjacent_statuses_and_restricted_titles_separate():
    with TempData() as d:
        a = Api(d)
        feed(d, [voucher(1)])
        title = "10元甲牌品牌商品券"
        for text in ("已领取：113 人", "已领人数 8", "已领取 2,130 人", "已领 2 人 去使用",
                     "已用 去使用", "已用完", "未领取 去使用", "不可用 未使用",
                     "去使用 ￥10 满11可用 10元乙牌品牌商品券", "已使用 满22减10"):
            a.bad(a.post(PREVIEW, dict(text=title+" 满11可用 "+text)))
        for text in ("￥9 满11可用 "+title+" 已领", "满11可用 <商城新人>"+title+" 去使用",
                     "满11可用 学生认证 ｜ "+title+" 立即使用"):
            a.bad(a.post(PREVIEW, dict(text=text)))
        assert not deals.prefs(d)["marks"]
        for title, condition in (("<商城新人>10元甲牌品牌商品券", "商城新人"),
                                 ("<品牌新人>10元甲牌品牌指定类目商品券", "新人首购"),
                                 ("<甲牌>10元PLUS专属券", "PLUS")):
            feed(d, [coupon(1, "甲牌", 10, 11, couponName=title)])
            p = a.must(a.post(PREVIEW, dict(text="￥10 满11元可用 "+title+" 去使用")))
            assert p["rows"][0]["condition"] == condition and not p["rows"][0]["selected"]
