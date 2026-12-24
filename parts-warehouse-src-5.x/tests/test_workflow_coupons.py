"""智能配单按持券状态、分类和整组券号核对实际可计入的抵扣。"""
from pathlib import Path
from unittest.mock import patch

from _helper import TempData
from test_bom_workflow import _coupon
from warehouse import bom_workflow as wf, deals


def line(code, brand="FOJAN(富捷)", category="贴片电阻", qty=10, stock=10):
    return dict(code=code, model=code, brand=brand, package="0603", category=category,
                requested=qty, actual=qty, minimum=1, multiple=1, unitCny=1.0, amountCents=100*qty,
                stock=stock, inCatalog=True, tiers=[{"ladder": 1, "priceAfterDiscount": "1.00"}])


def audited(lines):
    return dict(orderable=lines, alerts=[], external=[], baselineCents=sum(x["amountCents"] for x in lines),
                offlineCount=len(lines), liveCount=0, uncataloguedCount=0, liveWarning="")


def test_workflow_marks_stale_and_explicit_trial():
    coupon = _coupon(1001, "FOJAN(富捷)", 10, 990, 500)
    coupon.pop("mark")
    coupon.pop("eligible")
    snapshot = dict(time="2026-12-23T12:00:00+08:00", coupons=[coupon], stale=False)
    preferences = dict(marks={}, watched=[])
    with TempData() as root, patch.object(deals, "snapshot", return_value=snapshot), \
            patch.object(deals, "prefs", return_value=preferences), \
            patch.object(wf, "audit", return_value=audited([line("C1234")])), \
            patch.object(wf, "find_substitutes", return_value=[]):
        def calculate(mark, public=False, stale=False):
            preferences["marks"][coupon["key"]] = mark
            snapshot["stale"] = stale
            data, _ = wf._build_workflow_result(
                Path(root), "test", [], base=Path(root), fetch_live=False, include_public=public,
                include_student=False, include_newcomer=False)
            return data["plans"]["balanced"]

        assert calculate("held")["discountCents"] == 500
        assert calculate("public")["discountCents"] == 0
        trial = calculate("public", public=True)
        assert trial["discountCents"] == 500
        assert "未确认持有" in wf._summary_text(trial, [], [])
        assert "9.90" in wf._summary_text(trial, [], [])
        for mark in ("used", "ignore"):
            assert calculate(mark, public=True)["couponCount"] == 0
        assert calculate("held", public=True, stale=True)["couponCount"] == 0


def test_workflow_coupon_scope_and_conditions():
    coupon = _coupon(1002, "FOJAN(富捷)", 10, 1200, 800, condition="学生认证 · 新人首购")
    coupon["categories"] = ["贴片电阻"]
    lines = [line("C1000"), line("C1001", category="贴片电容")]
    def run(**opts):
        return wf.build_plans(audited(lines), [], [coupon], **opts)["conservative"]
    assert run(include_student=True, include_newcomer=True)["couponCount"] == 0
    coupon["threshold"] = 990
    assert run(include_student=True)["couponCount"] == 0
    assert run(include_newcomer=True)["couponCount"] == 0
    plan = run(include_student=True, include_newcomer=True)
    assert plan["payCents"] == 1200
    assert plan["batches"][0]["coupons"][0]["marginCents"] == 10
    assert len(plan["batches"][0]["lines"]) == 2
    coupon["condition"] = "学生认证 · PLUS"
    assert run(include_student=True, include_newcomer=True)["couponCount"] == 0


def test_duplicate_coupon_alias_and_batch_limit_revert_extra_units():
    rows = [line("C1010", "FOJAN", qty=8, stock=40), line("C1011", qty=10)]
    coupon = _coupon(5000, "FOJAN(富捷)", 10, 1000, 700)
    plan = wf.build_plans(audited(rows), [], [coupon])["conservative"]
    assert plan["couponCount"] == 1 and plan["discountCents"] == 700
    assert plan["payCents"] == 1100 and not plan["qtyUpdates"]
    assert sum(r["actual"] for b in plan["batches"] for r in b["lines"]) == 18
    limit = wf.MAX_COUPONS_PER_BATCH * wf.MAX_BATCHES
    rows = [line(f"C{1000+i}", brand=f"Brand{i}") for i in range(limit + 1)]
    coupons = [_coupon(i+1, row["brand"], i+10, 1000, 100) for i, row in enumerate(rows)]
    plan = wf.build_plans(audited(rows), [], coupons)["conservative"]
    assert plan["couponCount"] == limit and plan["batchCount"] == wf.MAX_BATCHES
    assert all(not b["overCouponLimit"] for b in plan["batches"])
    assert plan["lineCount"] == len(rows)
    assert plan["payCents"] == len(rows)*1000 - limit*100


def test_shipping_focuses_on_one_batch_without_inventing_an_order_or_extra_units():
    def group(n, cents, coupon=True):
        return dict(coupon={"id": str(n)} if coupon else None, netSaveCents=10-n,
                    goodsCents=cents, payCents=cents, discountCents=0, lines=[line("C"+str(1000+n))])
    groups = [group(i, 160) for i in range(6)] + [group(6, 190, False)]
    batches = wf._pack_batches(groups)
    assert [b["payCents"] for b in batches] == [990, 160]
    assert [b["reachesShipping"] for b in batches] == [True, False]
    assert sum(len(b["lines"]) for b in batches) == 7
    # 总计超过参考额但单批均不足时，不能凭两批总额宣称达标。
    batches = wf._pack_batches([group(i, 190) for i in range(6)])
    assert sum(b["payCents"] for b in batches) > 990 and not any(b["reachesShipping"] for b in batches)


def test_live_below_actual_minimum_and_unknown_multiple_not_in_batch_or_savings():
    parts = {
        "C4510": dict(code="C4510", model="A", quantityMultiple=10, stock=8, amountCents=350,
                      status="quoted", tiers=[{"start": 10, "unitPrice": 0.35}]),
        "C4511": dict(code="C4511", model="B", stock=100, amountCents=70, status="quoted"),
    }
    with patch.object(wf.PartsStudioProvider, "details", return_value={}), \
            patch.object(wf, "fetch_live_quotes", return_value=(parts, "")):
        report = wf.audit(Path("."), [{"code": c, "qty": 2} for c in parts], [], fetch_live=True)
    assert [a["kind"] for a in report["external"]] == ["short_stock", "unverified"]
    plan = wf.build_plans(report, [], [])["balanced"]
    assert not plan["batches"] and plan["netSaveCents"] == 0


def test_same_package_plan_checks_each_candidate_and_merges_minimum_once():
    row = line("C5110", "Original", stock=1000)
    safe = line("C5111", "Good", qty=5, stock=1000)
    risk = line("C5112", "Other", qty=1, stock=1000)
    sub = dict(fromCode=row["code"], fromModel=row["model"], fromBrand=row["brand"], fromCents=1000,
               risk="safe", candidates=[dict(risk="safe", reason="同封装", line=safe),
                                        dict(risk="check_footprint", reason="不同焊盘", line=risk)])
    plans = wf.build_plans(audited([row]), [sub], [])
    assert plans["balanced"]["substitutions"][0]["toCode"] == "C5111"
    assert plans["aggressive"]["substitutions"][0]["toCode"] == "C5112"
    merged, = wf._merge_line_list([dict(safe, minimum=100, multiple=100, actual=100, requested=q) for q in (4, 6)])
    assert merged["requested"] == 10 and merged["actual"] == 100


def test_bom_file_prefers_original_board_and_skips_nonassembly_rows():
    from io import BytesIO
    from openpyxl import Workbook
    from unittest import TestCase
    book = Workbook()
    book.active.append(["MPN", "LCSC", "Qty"])
    book.active.append(["BULK", "C8888", 5000])
    sheet = book.create_sheet("原板位号")
    sheet.append(["原板"])
    sheet.append(["Ref", "MPN", "LCSC", "Assembly"])
    for pos, flag in (("U1", "Fit"), ("U2", "PTH"), ("PAD1", "PCB only"), ("C1", "DNP")):
        sheet.append([pos, "ORIG", "C7777", flag])
    buf = BytesIO()
    book.save(buf)
    book.close()
    rows, info = wf._read_bom_file(buf.getvalue(), "板子.xlsx", 3)
    assert info["dropped"] == 2 and info["bomSheet"] == "原板位号"
    assert len(rows) == 1 and (rows[0]["code"], rows[0]["qty"], rows[0]["spec"]) == ("C7777", 6, "U1 U2")
    rows, info = wf._read_bom_file(b"MPN,LCSC,Qty,Refs\nA,C3456,10,R1", "sample.csv", 2)
    assert info["partialRefs"] == 1 and rows[0]["qty"] == 20
    assert wf.parse_bom_bytes("C码\t数量\nC12345\t7".encode("gb18030"), "test.tsv", 3)[0]["qty"] == 21
    for qty in ("-1", "1.5", "NaN", "0"):
        with TestCase().assertRaisesRegex(ValueError, "数量"):
            wf.parse_bom_bytes(f"LCSC,Qty\nC1234,{qty}".encode(), "q.csv")
