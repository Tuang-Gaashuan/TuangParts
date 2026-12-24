"""BOMWorkflow 从本机目录扩展到商城报价，所有用例都用临时仓库。"""
from pathlib import Path
from unittest.mock import patch
import io
import json
import time

from _helper import ROOT, TempData
from server import create_app
from warehouse import bom_workflow as wf, studio, workspace
from warehouse.workflow_ports import PartsStudioProvider
from test_bom_workflow import _part


def quote(code, **extra):
    return dict(dict(code=code, model="DRV1", brand="Brand", package="SOIC-8", currency="CNY",
                     status="quoted", stock=24, requestedQuantity=4, actualQuantity=10,
                     minimumQuantity=10, quantityMultiple=5, amountCents=500,
                     tiers=[dict(start=10, end=15, unitPrice=0.5),
                            dict(start=20, end=None, unitPrice=0.42)]), **extra)


def test_bomworkflow_quote_batches_reuse_cart_file_and_preserve_pending_items():
    network = []
    def call(base, name, **kw):
        if name == "get_part_details":
            return {"parts": [{"code": c, "error": "未收录"} for c in kw["codes"]]}
        if name == "get_live_component_quotes":
            network.append(kw["items"])
            return dict(currency="CNY", rows=[quote("C1234")])
        return {"parts": []}

    with TempData() as d, patch.object(studio, "home", return_value=Path(d)), \
            patch.object(studio, "identity", return_value="studio-A"), patch.object(studio, "call", side_effect=call):
        app = create_app(Path(d), Path(ROOT)/"web").test_client()
        cart = [dict(code="c1234", qty=4, name="DRV1"), dict(code="", qty=1, name="A771")]
        workspace.save(d, {"cart": cart})
        run = "/api/market/workflow"
        def read():
            result = app.post(run, json={"version": 0}).get_json()
            assert result["ok"], result
            return result["workflow"]
        first = read()
        assert first["uncataloguedCount"] == 1 and not network
        req = dict(quoteSource=first["quoteSource"], items=first["quoteRequests"])
        assert req["items"] == [{"code": "C1234", "qty": 4}]
        for bad in (dict(req, quoteSource="other"), dict(req, items=[]), dict(req, items=req["items"] * 11),
                    dict(req, items=[dict(code="NOT_A_CODE", qty=1)]), dict(req, items=[dict(code="C1234", qty=0)])):
            assert not app.post(run+"/quotes", json=bad).get_json()["ok"]
        assert not network
        reply = app.post(run+"/quotes", json=req).get_json()
        assert reply["ok"] and reply["queried"] == reply["returned"] == 1, reply
        assert network == [[{"code": "C1234", "quantity": 4}]]
        wf._LIVE_CACHE.clear()
        after = read()
        assert after["matchedCount"] == after["cachedCount"] == after["liveCount"] == 1
        assert after["lookupCount"] == 2 and after["catalogCount"] == 0
        assert after["quoteRequests"] == [] and after["refreshRequests"] == req["items"]
        assert after["quotedAt"] and [r["kind"] for r in after["external"]] == ["no_code"]
        plan = after["plans"]["conservative"]
        assert plan["lineCount"] == 1 and plan["catalogLineCount"] == 0
        assert plan["payCents"] == 500 and not plan["batches"][0]["catalogLines"]
        assert not app.post(run+"/export", json=dict(version=0, digest=first["digest"])).get_json()["ok"]
        assert app.post(run+"/export", json=dict(version=0, digest=after["digest"])).get_json()["ok"]
        bom = b"MPN,LCSC,Qty\nDRV1,C1234,10\n"
        file = app.post(run+"/file", data=dict(file=(io.BytesIO(bom), "a.csv"), sets="2")).get_json()
        assert file["workflow"]["plans"]["conservative"]["payCents"] == 840, file
        assert len(network) == 1 and workspace.read(d) == {"cart": cart}
        with patch.object(studio, "identity", return_value="studio-B"):
            assert read()["uncataloguedCount"] == 1
            assert not app.post(run+"/quotes", json=req).get_json()["ok"]
        assert len(network) == 1


def test_invalid_quantity_never_becomes_one_or_prices_a_partial_duplicate():
    cart = [dict(code="C1000", qty=2), dict(code="C1000", qty=0), dict(code="C1001", qty="")]
    with patch.object(PartsStudioProvider, "details", return_value={}):
        try:
            result = wf.audit(Path("."), cart, [])
        except ValueError as exc:
            assert "数量" in str(exc)
        else:
            assert all(r["kind"] == "invalid_qty" for r in result["external"]), result
            assert not result["orderable"] and not result["quoteRequests"]


def test_quote_rows_keep_minimum_multiple_and_distinguish_failed_from_missing():
    parts = {
        "C1001": quote("C1001"),
        "C1002": quote("C1002", minimumQuantity=None),
        "C1003": quote("C1003", stock=9),
        "C1004": quote("C1004", status="unverified", model="P", warnings=["工业品需另核实"]),
        "C1005": quote("C1005", status="not_found", model=None),
        "C1006": quote("C1006", status="error", model=None, tiers=[]),
        "C1007": quote("C1007", currency="USD"),
        "C1008": quote("C1008", actualQuantity=5),
    }
    with TempData() as d, patch.object(PartsStudioProvider, "details", return_value={}), \
            patch.object(wf, "fetch_live_quotes", return_value=(parts, "")):
        a = wf.audit(d, [{"code": c, "qty": 4} for c in parts], [], fetch_live=True, cache_dir=d)
    assert [x["code"] for x in a["orderable"]] == ["C1001"], a["orderable"]
    good, = a["orderable"]
    assert (good["minimum"], good["actual"], good["amountCents"]) == (10, 10, 500)
    bad = {r["code"]: r for r in a["external"]}
    assert bad["C1003"]["kind"] == "short_stock"
    assert "工业品" in bad["C1004"]["note"] and "本次" in bad["C1005"]["label"]
    assert bad["C1006"]["kind"] != "not_found"


def test_cache_never_reuses_wrong_amount_or_stale_inventory_flag():
    parts = {"C1001": quote("C1001", status="short_stock", stock=12, actualQuantity=20,
                            requestedQuantity=18, amountCents=840),
             "C1002": quote("C1002", tiers=[], requestedQuantity=18, actualQuantity=20, amountCents=840),
             "C1003": quote("C1003", tiers=[dict(start=20, unitPrice=1.2)])}
    with TempData() as d, patch.object(PartsStudioProvider, "details", return_value={}), \
            patch.object(wf, "fetch_live_quotes", return_value=(parts, "")):
        a = wf.audit(d, [{"code": c, "qty": 4} for c in parts], [], fetch_live=True, cache_dir=d)
    assert [(x["code"], x["amountCents"]) for x in a["orderable"]] == [("C1001", 500)]
    assert {r["code"] for r in a["external"]} == {"C1002", "C1003"}


def test_provider_does_not_continue_on_stop_or_accept_crossed_rows():
    def call(base, name, **kw):
        return {"rows": [quote("C1000"), quote("C1000"), quote("C9999"), quote("C1001")],
                "currency": "CNY", "stopReason": "稍后再试"}
    with patch.object(studio, "call", side_effect=call) as rpc:
        got, note = PartsStudioProvider(".").live_quotes(
            [{"code": f"C{1000+i}", "quantity": 4} for i in range(25)])
    assert rpc.call_count == 1 and "稍后再试" in note
    assert list(got) == ["C1001"]


def test_cache_expiration_and_warehouse_isolation():
    with TempData() as d, patch.object(PartsStudioProvider, "details", return_value={}), \
            patch.object(PartsStudioProvider, "live_quotes", return_value=({"C1234": quote("C1234")}, "")) as rpc:
        def read(place, live=False):
            return wf.audit(d, [dict(code="C1234", qty=4)], [], identity="same",
                            cache_dir=Path(d)/place, fetch_live=live)
        assert read("a", True)["liveCount"] == 1
        assert read("a")["liveCount"] == 1
        assert read("b")["liveCount"] == 0
        with patch.object(time, "time", return_value=time.time()+86405):
            assert read("a")["liveCount"] == 0
        assert rpc.call_count == 1
