"""官网可见券面的核对。临时仓库，禁用联网，不使用真实登录信息。"""
from datetime import timedelta
import io
import json
import os
import time
from pathlib import Path
from unittest.mock import patch

from _helper import TempData
from test_api import Api
from test_market import coupon
from warehouse import deals, mall_window
from server import create_app

WALLET = "https://member.szlcsc.com/member/couponList.html"
CENTER = "https://www.szlcsc.com/huodong.html"
PREVIEW = "/api/market/wallet"
APPLY = "/api/market/wallet/apply"
NATIVE = "/api/market/desktop"


def test_wallet_autocheck_needs_consent_and_stays_local_to_warehouse():
    with TempData() as d, patch.dict(os.environ, LOCALAPPDATA=str(d)):
        a = Api(d)
        call = lambda action, **kw: a.post(NATIVE, dict(action="wallet-"+action, **kw))
        assert a.must(call("state")) == dict(ok=True, remembered=False, automatic=False)
        feed(d, [voucher(1)])
        scan = dict(pages=2, partial=True, skipped=1, reason="下一页未加载")

        def window(folder, remember, clear, *, background=False):
            assert remember and folder == mall_window._folder(d)
            if clear:
                (folder/"remember").unlink()
                return
            folder.mkdir(parents=True, exist_ok=True)
            (folder/"remember").touch()
            return dict(snapshot=capture(card()), scan=scan)

        with patch.object(mall_window, "_run", side_effect=window) as run:
            a.bad(call("automatic", automatic=True))
            a.bad(call("connect", remember=False, automatic=True))
            a.bad(call("connect", remember=True, automatic="false"))
            a.bad(call("auto"))
            assert not run.called
            p = a.must(call("connect", remember=True, automatic=True))
            assert p["scan"] == scan and p["rows"][0]["selected"]
            assert a.must(call("state")) == dict(ok=True, remembered=True, automatic=True)
            assert not mall_window.automatic(Path(d)/"other")
            assert a.must(call("auto"))["scan"] == scan and run.call_args.kwargs["background"]
            assert not deals.prefs(d)["marks"]
            assert not a.must(call("automatic", automatic=False))["automatic"]
            a.bad(call("auto"))
            a.must(call("automatic", automatic=True))
            with patch.object(mall_window, "_run", side_effect=ValueError("清除失败")):
                a.bad(call("forget"), "清除失败")
            assert a.must(call("state"))["remembered"]
            a.must(call("forget"))
            assert a.must(call("state")) == dict(ok=True, remembered=False, automatic=False)
            assert not (mall_window._folder(d)/"automatic").exists()
            client = create_app(d, Path(d)).test_client()
            for action in ("wallet-auto", "wallet-connect", "wallet-automatic", "wallet-forget"):
                assert not client.post(NATIVE, json=dict(action=action)).get_json()["ok"]


def test_wallet_window_empty_cancel_login_and_uncertain_read_leave_marks_alone():
    with TempData() as d, patch.dict(os.environ, LOCALAPPDATA=str(d)):
        a = Api(d)
        c = voucher(1)
        feed(d, [c])
        deals.save_pref(d, dict(key=c["key"], mark="ignore"))
        before = deals.prefs(d)
        scan = dict(pages=1, partial=False, skipped=0, reason="")
        for value, flag in ((None, "cancelled"), (dict(empty=True, scan=scan), "empty"),
                            (dict(loginRequired=True), "loginRequired"), (capture(card()), "rows")):
            with patch.object(mall_window, "_run", return_value=value):
                result = a.must(a.post(NATIVE, dict(action="wallet-connect")))
                assert result[flag] and (flag != "rows" or not result["rows"][0]["selected"])
            assert deals.prefs(d) == before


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


def test_held_coupon_survives_public_removal():
    with TempData() as d, patch.object(deals, "fetch", side_effect=AssertionError("不应联网")):
        a = Api(d)
        first, other = voucher(1), coupon(2, "乙牌")
        feed(d, [first, other])
        p = preview(a, capture(card()))
        a.must(a.post(APPLY, selection(p)))
        assert first["key"] in deals.prefs(d)["heldMeta"]
        # 模拟公开领券中心抢光下架，public.json 中已不含 first
        feed(d, [other])
        snap = deals.snapshot(d)
        assert any(c["key"] == first["key"] for c in snap["coupons"])
        assert first["key"] not in {c["key"] for c in deals._read(d, deals.SNAP)["coupons"]}
        ctx = deals.context(snap, deals.prefs(d), [])
        held = next(c for c in ctx if c["key"] == first["key"])
        assert held["mark"] == "held" and held["eligible"]
        # 核销为已使用后清理 heldMeta
        p_used = preview(a, capture(card("used")))
        assert p_used["rows"][0]["key"] == first["key"] and p_used["rows"][0]["selected"]
        a.must(a.post(APPLY, selection(p_used)))
        after = deals.prefs(d)
        assert after["marks"][first["key"]] == "used"
        assert first["key"] not in after["heldMeta"]
        assert first["key"] not in {c["key"] for c in deals.snapshot(d)["coupons"]}
        # 已过期超过 7 天的 heldMeta 在写入时被清理
        stale_meta = dict(after["heldMeta"], expired={"key": "expired", "end": (deals.now()-timedelta(days=8)).isoformat()})
        after["heldMeta"] = stale_meta
        deals._write(d, deals.PREFS, after)
        p_other = preview(a, capture({"name": other["name"], "amount": other["amount"], "threshold": other["threshold"], "status": "held"}))
        a.must(a.post(APPLY, selection(p_other)))
        assert "expired" not in deals.prefs(d)["heldMeta"]
