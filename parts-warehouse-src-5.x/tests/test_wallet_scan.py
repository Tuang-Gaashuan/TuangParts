"""模拟多页的券面加载顺序、异常和确认。所有仓库和数据均为临时样例。"""
import json
import os
import threading
from pathlib import Path
from unittest.mock import patch

from _helper import TempData
from test_api import Api
from test_coupon_wallet import APPLY, CENTER, NATIVE, capture, card, feed, selection, voucher
from test_market import coupon
from warehouse import coupon_wallet, deals, mall_window, wallet_scan


def page(number, *rows, nav="more", **extra):
    data = dict(state="ready", page=number, next=nav, stamp=number, skipped=0)
    if rows:
        data["snapshot"] = capture(*rows)
    return {**data, **extra}


def observe(scan, data, now):
    scan.next_stamp = None
    assert scan.observe(data, now) is None
    return scan.observe(data, now+1)


def test_personal_wallet_loads_more_than_five_hundred_then_confirms_only_chosen_changes():
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root):
        a = Api(root)
        vouchers = [coupon(i, "样例", 10, 11, couponName=f"10元样例{i}品牌商品券",
                           customerType="student_auth" if i % 10 == 0 else "all") for i in range(1, 625)]
        feed(root, vouchers)
        scan = wallet_scan.WalletScan()
        for n in range(1, 53):
            rows = [card(name=c["name"]) for c in vouchers[(n-1)*12:n*12]]
            data = page(n, *rows, nav="more" if n<52 else "end", totalPages=52)
            result = observe(scan, data, n*3)
            if n < 52:
                assert result is None and scan.next_stamp == n
        assert result["scan"]["pages"] == result["scan"]["totalPages"] == 52
        assert not result["scan"]["partial"] and len(result["snapshot"]["rows"]) == 624
        with patch.object(mall_window, "_run", return_value=result):
            plan = a.must(a.post(NATIVE, dict(action="wallet-connect")))
        assert len(plan["rows"]) == 624 and not deals.prefs(root)["marks"]
        request = selection(plan)
        assert len(request["keys"]) == 562
        assert a.must(a.post(APPLY, request))["count"] == 562
        assert set(deals.prefs(root)["marks"]) == {c["key"] for c in vouchers if not c["condition"]}
        a.bad(a.post(APPLY, request))


def test_wallet_waits_for_loading_and_does_not_count_transient_empty_or_duplicate_pages():
    scan = wallet_scan.WalletScan()
    empty = {"state":"empty"}
    assert scan.observe(empty, 0) is None
    assert scan.observe({"state":"waiting"}, 1) is None
    assert scan.observe(empty, 2) is None
    first = page(1, card())
    assert observe(scan, first, 3) is None and scan.pages == 1
    assert observe(scan, page(2, card()), 5) is None and scan.pages == 1
    last = page(2, card(), card("used"), nav="end")
    done = observe(scan, last, 7)
    assert done["snapshot"]["rows"] == [card(), card("used")]
    assert done["scan"]["pages"] == 2 and not done["scan"]["partial"]


def test_wallet_repeated_missed_or_inconsistent_pages_only_yield_partial_previews():
    for second in [page(1, card()), page(3, card("used")), dict(state="empty"),
                   page(2, card("used"), totalPages=5), page(2, card("used"), nav="end")]:
        scan = wallet_scan.WalletScan()
        assert not observe(scan, page(1, card(), totalPages=4), 0)
        result = observe(scan, second, 2) or scan.observe(second, 7)
        assert result["scan"]["partial"] and result["scan"]["reason"]
        assert result["snapshot"]["rows"][0] == card()
    for nav in ("more", "uncertain"):
        with patch.object(wallet_scan, "PAGE_LIMIT", 1):
            result = observe(wallet_scan.WalletScan(), page(1, card(), nav=nav), 0)
            assert result["scan"]["partial"] and result["scan"]["pages"] == 1


def test_wallet_non_brand_breakdown_is_counted_and_never_marked_as_brand_savings():
    scan = wallet_scan.WalletScan()
    assert not observe(scan, page(1, other=dict(shipping=7, product=5)), 0)
    assert not observe(scan, page(2, other=dict(industrial=10, product=2)), 2)
    done = observe(scan, page(3, card(), skipped=1, nav="end"), 4)
    assert done["snapshot"]["rows"] == [card()]
    assert done["scan"]["other"] == dict(shipping=7, product=7, industrial=10)
    assert done["scan"]["skipped"] == 1
    other = observe(wallet_scan.WalletScan(), page(1, other=dict(product=1), nav="end"), 0)
    assert other["empty"] and "snapshot" not in other


def test_wallet_refuses_unknown_sources_fields_and_invalid_counts():
    for data in [page(1, card(), other={"account":1}), page(1, card(), stamp=True),
                 page(1, card(), other={"shipping":-1}), page(1, card(), skipped=0.5),
                 page(1, card(), snapshot=capture(card(), source=CENTER)), page(1), None]:
        try:
            wallet_scan.WalletScan().observe(data, 0)
        except ValueError:
            continue
        raise AssertionError(data)
    for raw in ["null", "[]", json.dumps("x"*300000), json.dumps("[]")]:
        try:
            wallet_scan.decode(raw)
        except ValueError:
            continue
        raise AssertionError("不应读取异常响应")
    assert mall_window._page(CENTER + "?ignore=1") == CENTER
    assert not mall_window._page("https://member.szlcsc.com.example.org/member/couponList.html")


def test_missing_held_is_an_advisory_only_after_a_complete_scan():
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root):
        c = voucher(1)
        feed(root, [c])
        deals.save_pref(root, dict(key=c["key"], mark="held"))
        a = Api(root)
        for partial, skipped in [(True, 0), (False, 1), (False, 0)]:
            result = dict(empty=True, scan=dict(pages=1, partial=partial, skipped=skipped, reason=""))
            with patch.object(mall_window, "_run", return_value=result):
                p = a.must(a.post(NATIVE, dict(action="wallet-connect")))
            assert bool(p["scan"].get("missing")) == (not partial and not skipped)
            assert deals.prefs(root)["marks"] == {c["key"]:"held"}


def test_wallet_silent_stop_only_in_current_warehouse_no_late_preview():
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root):
        a = Api(root)
        folder = mall_window._folder(root)
        folder.mkdir(parents=True)
        (folder/"remember").touch()
        mall_window.set_automatic(root, True)
        started, stopped = threading.Event(), threading.Event()
        results = []

        def hold(*args, **kwargs):
            started.set()
            assert stopped.wait(5)
            return capture(card())

        with patch.object(mall_window, "_run", side_effect=hold):
            thread = threading.Thread(target=lambda: results.append(a.post(NATIVE, dict(action="wallet-auto"))))
            thread.start()
            try:
                assert started.wait(5)
                assert a.must(a.post(NATIVE, dict(action="wallet-progress")))["running"]
                assert not mall_window.progress(Path(root)/"other")["running"]
                assert not mall_window.stop(Path(root)/"other")
                a.bad(a.post(NATIVE, dict(action="wallet-connect")))
                assert a.must(a.post(NATIVE, dict(action="wallet-stop")))["stopped"]
            finally:
                stopped.set()
                thread.join(5)
            assert a.must(results[0])["cancelled"]
            assert not mall_window.progress(root)["running"] and not mall_window.stop(root)
            assert not deals.prefs(root)["marks"]
