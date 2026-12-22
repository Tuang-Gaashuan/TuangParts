"""已核清单与未覆盖行必须逐行可追溯，导出不包含假设领券或增购。"""
from contextlib import contextmanager
from datetime import timedelta
import hashlib
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook
from _helper import TempData
from test_api import Api
from test_market import part, coupon
from warehouse import deals, priced_batch, studio, workspace, transaction

BATCH = "/api/market/batch"
EXPORT = BATCH + "/export"


@contextmanager
def example(rows, parts=None, coupons=None):
    with (TempData() as root, patch.object(studio, "home", return_value=Path(root)),
          patch.object(studio, "_details", return_value=parts or {"C11001":part()}),
          patch.object(deals, "fetch", side_effect=AssertionError("不应联网"))):
        workspace.save(root, dict(cart=rows, cart_version=4))
        deals._write(root, deals.SNAP, dict(time=deals.now().isoformat(), coupons=coupons or []))
        yield root, Api(root)


def plan(api):
    return api.must(api.post(BATCH, dict(version=4)))["plan"]


def export_args(p):
    return dict(version=4, digest=p["digest"])


def test_cart_placeholder_and_drafts():
    blank = dict(name="", code="", brand=" ", qty=1)
    drafts = [dict(blank, qty=2), dict(blank, sources=[{"qty":1}]), dict(blank, name="待核"),
              dict(blank, spec="100V"), dict(blank, confirmedModel="EX-1"), dict(blank, qty=0)]
    with example([blank, dict(blank,qty="1"), *drafts]) as (root, api):
        assert workspace.cart_rows(workspace.read(root)) == drafts
        result = plan(api)
        assert result["rowCount"] == len(drafts) == len(result["excluded"])
        assert not result["quote"] and not result["simulation"]
        api.bad(api.post(EXPORT, export_args(result)), "没有可导出")
        assert not list(Path(root).rglob("*.xlsx"))
    with example([blank]) as (_, api):
        api.bad(api.post(BATCH, dict(version=4)), "请先")


def test_partial_price_merge_round_and_export_without_extra():
    rows = [dict(name="EX-1", code="c11001", qty=2), dict(qty=1),
            dict(code="C11001", qty=4), dict(name="待确认",qty=3), dict(code="C99999",qty=1)]
    p = part(minBuy=5, quantityMultiple=5)
    c = coupon(amount=9,minimum=15)
    with example(rows, {p["code"]:p}, [c]) as (root, api):
        original = workspace.read(root)
        result = plan(api)
        assert result["rowCount"] == 4 and result["selectedRows"] == 2
        assert [x["line"] for x in result["excluded"]] == [3, 4]
        assert result["quote"]["complete"] and not result["quote"]["topups"]
        line, = result["quote"]["lines"]
        assert (line["requested"],line["actual"],line["extra"]) == (6,10,4)
        assert result["quote"]["payCents"] == 1000
        assert result["simulation"]["topups"][0]["actual"] == 15
        file = api.must(api.post(EXPORT, export_args(result)))
        target = Path(file["path"])
        assert target.is_relative_to(root) and file["count"] == 1
        assert hashlib.sha256(target.read_bytes()).hexdigest() == file["sha256"]
        book=load_workbook(target, read_only=True)
        try:
            assert len(book.sheetnames) == 1 and list(book.active.values) == [("C11001",10)]
            assert book.active["B1"].data_type == "n"
        finally:
            book.close()
        assert workspace.read(root) == original and deals.prefs(root)["marks"] == {}


def test_only_valid_public_coupon_simulated_never_used_or_ineligible():
    cs = [coupon(1),coupon(2,brandIds="1",amount=7,customerType="student_auth"),
          coupon(3,brandIds="1",amount=8),coupon(4,brandIds="1",amount=9)]
    with example([dict(code="C11001",qty=10)],coupons=cs) as (root,api):
        for index,mark in ((2,"used"),(3,"ignore")):
            deals.save_pref(root,dict(key=cs[index]["key"],mark=mark))
        initial = plan(api)
        assert initial["quote"]["payCents"] == 1000
        assert initial["simulation"]["payCents"] == 500
        deals.save_pref(root,dict(key=cs[0]["key"],mark="held"))
        held = plan(api)
        assert held["quote"]["payCents"] == 500 and held["simulation"] is None
        api.bad(api.post(EXPORT, export_args(initial)), "重新核价")
        deals._write(root, deals.SNAP, dict(time=(deals.now()-timedelta(days=2)).isoformat(),coupons=cs))
        expired = plan(api)
        assert expired["quote"]["payCents"] == 1000 and expired["simulation"] is None
        api.bad(api.post(EXPORT, export_args(held)), "重新核价")
        assert not list(Path(root).rglob("*.xlsx"))


def test_no_partial_count_for_conflicting_group_or_invalid_price():
    parts = [part(),part(2,minBuy=None),part(3,stock=1),part(4,tiers=[]),part(5,quantityMultiple=0)]
    rows = [dict(code=p["code"],qty=2) for p in parts]
    for bad in [dict(qty=0),dict(qty=2.5),dict(qty=1,package="1206"),dict(qty=1,name="EX-2"),
                dict(qty=1,confirmedModel="EX-2")]:
        with example([*rows,dict(bad,code="C11001")],{p["code"]:p for p in parts}) as (root,api):
            result = plan(api)
            assert len(result["excluded"]) == len(rows)+1 and result["selectedRows"] == 0
            assert result["excluded"][0]["error"] == result["excluded"][-1]["error"]
            assert result["quote"] is None
    with example([dict(code="C11001",name="旧型号",confirmedModel="EX-1",qty=10)]) as (root, api):
        assert plan(api)["selectedRows"] == 1


def test_export_bound_to_source_and_rejects_stale_or_injected_data():
    rows = [dict(code="C11001",qty=3)]
    p = part()
    with example(rows,{p["code"]:p}) as (root,api):
        result = plan(api)
        for form in (dict(version=True),dict(version=3),dict(version=4,items=rows)):
            api.bad(api.post(BATCH,form))
        for form in (dict(export_args(result),path="custom.xlsx"),dict(version=4),dict(version=4,digest="x")):
            api.bad(api.post(EXPORT,form))
        with patch.object(studio,"home",return_value=Path(root)/"new"):
            api.bad(api.post(EXPORT,export_args(result)),"重新核价")
        p["tiers"][0]["priceAfterDiscount"] = .95
        api.bad(api.post(EXPORT,export_args(result)),"重新核价")
        p["tiers"][0]["priceAfterDiscount"] = 1
        workspace.save(root,dict(cart=[dict(rows[0],qty=4)],cart_version=4))
        api.bad(api.post(EXPORT,export_args(result)),"重新核价")
        workspace.save(root,dict(cart=rows,cart_version=5))
        api.bad(api.post(EXPORT,export_args(result)),"重新核价")
        assert not list(Path(root).rglob("*.xlsx"))
    with example(rows) as (other, api):
        api.bad(api.post(EXPORT,export_args(result)),"重新核价")
        assert not list(Path(other).rglob("*.xlsx"))


def test_export_rechecks_changes_while_quoting_and_releases_warehouse():
    with example([dict(code="C11001",qty=7)]) as (root,api):
        result = plan(api)
        def during_query(base,codes):
            with transaction.local(root):
                workspace.save(root,dict(cart=[dict(code="C11001",qty=4)],cart_version=5))
            return {"C11001":part()}
        with patch.object(studio,"_details",side_effect=during_query):
            api.bad(api.post(EXPORT,export_args(result)), "重新核价")
        assert not list(Path(root).rglob("*.xlsx"))


def test_export_refuses_non_base_quantity():
    row = dict(code="C11001",minimum=5,multiple=5,requested=6,actual=15,amountCents=100)
    for lines in ([row], [dict(row, actual=10, amountCents=0)], [dict(row,actual=10)]*2):
        try:
            priced_batch._workbook(lines)
        except ValueError:
            continue
        raise AssertionError("不应导出额外增购、缺价或重复料号")
