"""券包 CSV 中有历史证据也需要手工确认仍持有。测试只使用虚构券名与编号。"""
from unittest.mock import patch
from _helper import TempData
from test_api import Api
from test_coupon_wallet import feed, selection, voucher, PREVIEW, APPLY
from warehouse import deals, wallet_archive

HEADER = "活动编号,券名,类别,门槛元,面额元,持有张数,品牌或渠道,新人限制,公开资料截止日,备注"
SAMPLE = "23,10元甲牌品牌商品券,品牌商品,11.00,10.00,1,甲牌,否,,私有备注"


def upload(api,*rows,header=HEADER,encoding="utf-8-sig"):
    content = "\r\n".join((header,*rows)).encode(encoding)
    return api.post(PREVIEW,files={"券包.CSV":content})


def test_preview_filters_irrelevant_columns_deduplicates_and_never_assumes_held():
    with TempData() as d, patch.object(deals,"fetch",side_effect=AssertionError("不应联网")):
        a=Api(d)
        c=voucher(23)
        feed(d,[c,voucher(24)])
        p=a.must(upload(a,SAMPLE,SAMPLE,SAMPLE.replace("品牌商品,","品牌工业品,"),
                        SAMPLE.replace(",1,甲牌",",0,甲牌"),SAMPLE.replace("23,","未知,")))
        assert len(p["rows"])==1 and p["snapshot"]["total"]==5
        assert p["rows"][0]["key"]==c["key"] and not p["rows"][0]["selected"]
        assert "私有备注" not in str(p)
        assert not deals.prefs(d)["marks"]
        a.bad(a.post(APPLY,selection(p)))
        a.must(a.post(APPLY,selection(p,keys=[c["key"]])))
        assert deals.prefs(d)["markInfo"][c["key"]]["source"]=="archive"
        assert deals.prefs(d)["marks"]=={c["key"]:"held"}
        a.bad(a.post(APPLY,selection(p,keys=[c["key"]])))
        for state in ("used","ignore"):
            deals.save_pref(d,dict(mark=state,key=c["key"]))
            p=a.must(upload(a,SAMPLE,encoding="gb18030"))
            assert p["unmatched"] and not p["rows"]
            a.bad(a.post(APPLY,selection(p,keys=[c["key"]])))
            assert deals.prefs(d)["marks"][c["key"]]==state


def test_preview_matches_active_id_price_brand_and_expiration_and_checks_conditions():
    with TempData() as d:
        a=Api(d)
        c=voucher(23)
        feed(d,[c])
        for source in [SAMPLE.replace("23,","22,"),SAMPLE.replace("11.00","15"),
                       SAMPLE.replace(",甲牌,",",乙牌,"),SAMPLE.replace("否,,","否,2020-01-01,"),
                       SAMPLE.replace("否,,","是,,")]:
            p=a.must(upload(a,source))
            assert p["unmatched"] and not p["rows"]
        p=a.must(upload(a,SAMPLE,SAMPLE.replace("11.00","12")))
        assert not p["rows"] and p["unmatched"]
        restricted=voucher(23,customerType="student_auth")
        feed(d,[restricted])
        p=a.must(upload(a,SAMPLE))
        key=restricted["key"]
        assert p["rows"][0]["condition"] and not p["rows"][0]["selected"]
        a.bad(a.post(APPLY,selection(p,keys=[key])))
        a.must(a.post(APPLY,selection(p,keys=[key],qualified=[key])))


def test_archive_rejects_invalid_input_expired_or_changed_snapshot():
    with TempData() as d:
        a=Api(d)
        c=voucher(23)
        feed(d,[c])
        a.bad(upload(a,SAMPLE,header=HEADER+",券名"))
        a.bad(upload(a,SAMPLE,header="活动编号,备注"))
        a.bad(upload(a,SAMPLE+",坏列"))
        a.bad(upload(a,SAMPLE.replace("11.00","=SUM(11)")))
        a.bad(upload(a,SAMPLE.replace("11.00","NaN")))
        a.bad(a.post(PREVIEW,files={"a.csv":b"x"*(wallet_archive.MAX_BYTES+1)}))
        p=a.must(upload(a,SAMPLE))
        req=selection(p,keys=[c["key"]])
        feed(d,[voucher(24)])
        a.bad(a.post(APPLY,req))
        feed(d,[c])
        req["snapshot"]["capturedAt"]-=610000
        a.bad(a.post(APPLY,req),"过期")
        assert not deals.prefs(d)["marks"]
