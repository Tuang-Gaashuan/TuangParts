# -*- coding: utf-8 -*-
"""BOM 排雷、安全平替、多批用券寻优、导出与 PartsStudio 多批暂存测试（全 mock，不碰真实仓库与工作台）。"""
import base64
import os
import tempfile
from pathlib import Path
from unittest import mock

import openpyxl

from _helper import ROOT, TempData
from bridge import Bridge
from server import create_app
from warehouse import bom_workflow, deals, studio


def _part(code, brand, model, pkg, cat, name, unit, *, value="", tolerance="", voltage="",
          min_buy=10, mult=10, stock=1000, brand_id="10"):
    return {
        "code": code, "brand": brand, "brandId": brand_id, "model": model, "package": pkg,
        "category": cat, "name": name, "value": value, "tolerance": tolerance, "voltage": voltage,
        "minBuy": min_buy, "quantityMultiple": mult, "stock": stock, "unit": unit,
        "tiers": [{"ladder": min_buy, "priceAfterDiscount": str(unit)}],
        "dataSource": {"kind": "brand", "minimumQuantityKnown": True},
    }


def _coupon(cid, brand, brand_id, threshold, amount, *, condition="", name=""):
    return {
        "id": str(cid), "key": f"{cid}-{brand_id}", "brand": brand, "brandId": str(brand_id),
        "name": name or f"{amount // 100}元{brand}券", "threshold": threshold, "amount": amount,
        "condition": condition, "blocked": "", "categories": [], "end": "2026-12-31T23:59:59+08:00",
        "eligible": True, "mark": "public",
    }


def test_audit_flags_alerts_without_exploding_total():
    catalog = {
        "C10001": _part("C10001", "FOJAN(富捷)", "FRC0603F1002TS", "0603", "贴片电阻", "10kΩ ±1%", 0.01,
                        value="10kΩ", tolerance="±1%", min_buy=100, mult=100, stock=50000),
    }
    live_rows = [
        {"code": "C77239", "model": "CSD18563Q5A", "brand": "TI(德州仪器)", "package": "SON-8",
         "category": "场效应管(MOSFET)", "name": "60V 100A", "stock": 25000,
         "quantityMultiple": 2500, "amountCents": 999275, "tiers": [{"start": 2500, "unitPrice": 3.9971}],
         "status": "quoted"},
        {"code": "C96333", "model": "TPS3839K33DBZR", "brand": "TI(德州仪器)", "package": "SOT-23",
         "category": "监控和复位芯片", "name": "复位监控", "stock": 1, "quantityMultiple": 1,
         "plannedQuantity": 2, "amountCents": 1122, "tiers": [{"start": 1, "unitPrice": 5.61}],
         "status": "short_stock"},
        {"code": "C701784", "model": "DRV8323SRTAR", "brand": "TI(德州仪器)", "package": "WQFN-40",
         "category": "电机驱动", "name": "BLDC驱动", "stock": 8, "quantityMultiple": 1,
         "plannedQuantity": 4, "amountCents": 12868, "tiers": [{"start": 1, "unitPrice": 32.17}],
         "status": "quoted"},
        {"code": "C7836", "model": "SN74LVC1G17DBVR", "brand": "TI(德州仪器)", "package": "SOT-23-5",
         "category": "缓冲器/驱动器/收发器", "name": "施密特缓冲", "stock": 2000, "quantityMultiple": 1,
         "amountCents": None, "tiers": [{"start": 100, "unitPrice": 0.53}], "status": "unverified"},
        {"code": "C18723014", "model": "", "status": "not_found", "tiers": []},
    ]
    cart = [
        {"code": "C10001", "name": "FRC0603F1002TS", "qty": 10},
        {"code": "C10001", "name": "FRC0603F1002TS", "qty": 20},  # duplicate merges to 30
        {"code": "C77239", "name": "CSD18563Q5A", "qty": 24},
        {"code": "C96333", "name": "TPS3839K33DBZR", "qty": 2},
        {"code": "C701784", "name": "DRV8323SRTAR", "qty": 4},
        {"code": "C7836", "name": "SN74LVC1G17DBVR", "qty": 2},
        {"code": "C18723014", "name": "UNKNOWN-J1", "qty": 2},
        {"code": "", "name": "A771MS107M1JLAS018", "qty": 8},
    ]

    def fake_call(base, tool, **kw):
        if tool == "get_part_details":
            return {"parts": [catalog[c] for c in kw["codes"] if c in catalog]}
        if tool == "get_live_component_quotes":
            return {"rows": live_rows, "stopReason": None}
        raise AssertionError(f"unexpected tool {tool}")

    bom_workflow._LIVE_CACHE.clear()
    with mock.patch.object(studio, "call", side_effect=fake_call):
        with mock.patch.object(bom_workflow.estimate, "bom_prices", side_effect=lambda b, r, p: p):
            res = bom_workflow.audit(Path("."), cart, [_coupon(67025, "FOJAN(富捷)", 10, 2000, 1500)],
                                     fetch_live=True, identity="test-audit")

    kinds = {a["code"]: a["kind"] for a in res["alerts"]}
    assert kinds["C77239"] == "reel_moq"
    assert kinds["C96333"] == "short_stock"
    assert kinds["C701784"] == "low_stock"
    assert kinds["C7836"] == "unverified"
    assert kinds["C18723014"] == "not_found"
    assert kinds[""] == "no_code"
    # Baseline MUST NOT include ¥9992.75 reel MOQ item
    assert res["baselineCents"] == 100 + 1122 + 12868
    c10 = next(x for x in res["orderable"] if x["code"] == "C10001")
    assert c10["requested"] == 30 and c10["actual"] == 100


def test_audit_live_rounds_planned_to_multiple():
    live_rows = [{
        "code": "C2682775", "model": "X32258MOB4SI", "brand": "YXC(扬兴晶振)", "package": "SMD3225-4P",
        "category": "无源晶振", "name": "8MHz", "stock": 5000, "quantityMultiple": 5,
        "amountCents": 600, "tiers": [{"start": 5, "unitPrice": 1.1993}], "status": "quoted",
    }]
    cart = [{"code": "C2682775", "name": "X32258MOB4SI", "qty": 2}]

    def fake_call(base, tool, **kw):
        if tool == "get_part_details":
            return {"parts": []}
        if tool == "get_live_component_quotes":
            return {"rows": live_rows, "stopReason": None}
        raise AssertionError(tool)

    bom_workflow._LIVE_CACHE.clear()
    with mock.patch.object(studio, "call", side_effect=fake_call):
        res = bom_workflow.audit(Path("."), cart, [_coupon(67228, "YXC(扬兴晶振)", 200, 600, 600, condition="学生认证")],
                                 fetch_live=True, identity="test-mult")
    assert res["orderable"][0]["actual"] == 5
    plans = bom_workflow.build_plans(res, [], [_coupon(67228, "YXC(扬兴晶振)", 200, 600, 600, condition="学生认证")],
                                     include_student=True)
    assert plans["conservative"]["batches"][0]["lines"][0]["actual"] == 5


def test_find_substitutes_guardrails_and_safe_matches():
    local_parts = {
        "C2906983": _part("C2906983", "FOJAN(富捷)", "FRC0603F10R0TS", "0603", "贴片电阻", "厚膜电阻 10Ω ±1% 100mW",
                          0.01, value="10Ω", tolerance="±1%", min_buy=100, mult=100, brand_id="10"),
        "C2924561": _part("C2924561", "Milliohm(毫欧)", "HoJLR2512-2W-100mR-1%-75ppm", "2512", "电流采样电阻/分流器",
                          "100mΩ ±1% 2W 合金电阻", 0.5875, value="100mΩ", tolerance="±1%", min_buy=5, mult=5, brand_id="11"),
        "C53151897": _part("C53151897", "HC(虹成电子)", "HC-GH1.25-2PWT", "SMD,P=1.25mm,卧贴", "线对板针座",
                           "1x2P 间距:1.25mm 卧贴 系列:GH", 0.2582, min_buy=10, mult=10, brand_id="12"),
        "C7495260": _part("C7495260", "HXY MOSFET(华轩阳电子)", "SMBJ30CA", "SMB(DO-214AA)", "静电和浪涌保护(TVS/ESD)",
                          "双向TVS 30V截止", 0.2139, min_buy=20, mult=20, brand_id="13"),
        "C2836397": _part("C2836397", "MSKSEMI(美森科)", "SS36-MS", "SMA(DO-214AC)", "肖特基二极管",
                          "60V 3A", 0.18, min_buy=20, mult=20, brand_id="14"),
        "C5199111": _part("C5199111", "HXY MOSFET(华轩阳电子)", "SS36", "SMB", "肖特基二极管",
                          "60V 3A", 0.26, min_buy=10, mult=10, brand_id="13"),
        "C3646925": _part("C3646925", "XINGLIGHT(成兴光)", "XL-2012UGC-DS", "0805", "发光二极管/LED",
                          "0805单闪翠绿贴片式发光二极管", 0.21, min_buy=20, mult=20, brand_id="15"),
        "C965815": _part("C965815", "XINGLIGHT(成兴光)", "XL-2012UGC", "0805", "发光二极管/LED",
                         "0805翠绿贴片式发光二极管", 0.0424, min_buy=100, mult=100, brand_id="15"),
        "C18057303": _part("C18057303", "UMW(友台半导体)", "SN74LVC1G17DRYR(UMW)", "DFN6-(1x1.5)", "逻辑门",
                           "单路同相施密特触发缓冲器", 0.33, min_buy=10, mult=10, brand_id="16"),
        "C19829662": _part("C19829662", "TECH PUBLIC(台舟)", "SN74LVC1G17DBVR", "SOT-23-5", "缓冲器/驱动器/收发器",
                           "单施密特触发器缓冲器", 0.2829, min_buy=10, mult=10, brand_id="17"),
        "C2842153": _part("C2842153", "SXN(顺翔诺)", "SMMS0530-220M", "SMD,5.5x5.2mm", "功率电感",
                          "22uH ±20% 4A", 0.9972, value="22uH", min_buy=5, mult=5, brand_id="18"),
    }
    coupons = [
        _coupon(67025, "FOJAN(富捷)", 10, 2000, 1500),
        _coupon(67079, "Milliohm(毫欧)", 11, 1600, 1500),
        _coupon(67035, "HC(虹成电子)", 12, 2100, 2000),
        _coupon(67043, "HXY MOSFET(华轩阳电子)", 13, 2100, 2000),
        _coupon(67201, "XINGLIGHT(成兴光)", 15, 1600, 1500),
        _coupon(67188, "TECH PUBLIC(台舟)", 17, 1600, 1500),
        _coupon(67183, "SXN(顺翔诺)", 18, 1600, 1500),
    ]
    orderable = [
        # LOCKED: 0.1% precision RT0603, power MOSFET, STM32 MCU
        {"code": "C95204", "model": "RT0603BRD0710KL", "brand": "YAGEO", "package": "0603", "category": "贴片电阻",
         "name": "薄膜电阻 10kΩ ±0.1%", "value": "10kΩ", "tolerance": "±0.1%", "requested": 4, "actual": 4, "amountCents": 307, "inCatalog": False},
        {"code": "C478469", "model": "CSD19537Q3", "brand": "TI", "package": "VSON-8", "category": "场效应管(MOSFET)",
         "name": "N沟道 100V 50A", "requested": 2, "actual": 2, "amountCents": 1456, "inCatalog": False},
        {"code": "C521608", "model": "STM32G474RET6", "brand": "ST", "package": "LQFP-64", "category": "单片机(MCU/MPU/SOC)",
         "name": "170MHz MCU", "requested": 2, "actual": 2, "amountCents": 15880, "inCatalog": False},
        # SAFE matches
        {"code": "C109318", "model": "RC0603FR-0710RL", "brand": "YAGEO", "package": "0603", "category": "贴片电阻",
         "name": "厚膜电阻 10Ω ±1%", "value": "10Ω", "tolerance": "±1%", "requested": 24, "actual": 24, "amountCents": 254, "inCatalog": False},
        {"code": "C844904", "model": "WSL2512R1000FEA", "brand": "VISHAY", "package": "2512", "category": "电流采样电阻/分流器",
         "name": "100mΩ ±1% 1W", "value": "100mΩ", "tolerance": "±1%", "requested": 12, "actual": 12, "amountCents": 2352, "inCatalog": False},
        {"code": "C189893", "model": "SM02B-GHS-TB(LF)(SN)", "brand": "JST", "package": "SMD,P=1.25mm,卧贴", "category": "线对板针座",
         "name": "1x2P 间距:1.25mm 卧贴 系列:GH", "requested": 2, "actual": 2, "amountCents": 1025, "inCatalog": False},
        {"code": "C35490", "model": "SS36B", "brand": "MDD", "package": "SMB(DO-214AA)", "category": "肖特基二极管",
         "name": "60V 3A", "requested": 2, "actual": 2, "amountCents": 321, "inCatalog": False},
        {"code": "C2297", "model": "KT-0805G", "brand": "KENTO", "package": "0805", "category": "发光二极管/LED",
         "name": "0805 翠绿 高亮", "requested": 2, "actual": 2, "amountCents": 501, "inCatalog": False},
        # CHECK_FOOTPRINT match
        {"code": "C5148443", "model": "XAL5050-223MEC", "brand": "Coilcraft", "package": "SMD,5.4x5.2mm", "category": "功率电感",
         "name": "22uH ±20% 3.6A", "value": "22uH", "requested": 2, "actual": 2, "amountCents": 6172, "inCatalog": False},
    ]
    alerts = [{"kind": "unverified", "code": "C7836", "model": "SN74LVC1G17DBVR", "qty": 2, "refs": "U302",
               "package": "SOT-23-5", "category": "缓冲器/驱动器/收发器"}]

    def fake_call(base, tool, **kw):
        if tool == "get_part_details":
            return {"parts": [local_parts[c] for c in kw["codes"] if c in local_parts]}
        if tool == "search_components":
            q = (kw.get("query") or "").upper()
            f = kw.get("filters") or {}
            hits = []
            for p in local_parts.values():
                if f.get("packages") and not any(pk in p["package"] for pk in f["packages"]):
                    continue
                if f.get("values") and p.get("value") not in f["values"]:
                    continue
                if f.get("category") and f["category"] not in p["category"]:
                    continue
                if q and q not in f"{p['model']} {p['name']} {p['package']}".upper():
                    continue
                hits.append({"code": p["code"]})
            return {"parts": hits}
        raise AssertionError(tool)

    with mock.patch.object(studio, "call", side_effect=fake_call):
        subs = bom_workflow.find_substitutes(Path("."), orderable, alerts, coupons)

    by_from = {s["fromCode"]: s for s in subs}
    # Guardrails MUST block locked items
    assert "C95204" not in by_from
    assert "C478469" not in by_from
    assert "C521608" not in by_from
    # Safe matches
    assert by_from["C109318"]["toCode"] == "C2906983" and by_from["C109318"]["risk"] == "safe"
    assert by_from["C844904"]["toCode"] == "C2924561" and by_from["C844904"]["risk"] == "safe"
    assert by_from["C189893"]["toCode"] == "C53151897" and by_from["C189893"]["risk"] == "safe"
    # SMB MUST match SMB (C5199111), NEVER SMA (C2836397)
    assert by_from["C35490"]["toCode"] == "C5199111"
    # Steady LED MUST match C965815, NEVER flashing -DS (C3646925)
    assert by_from["C2297"]["toCode"] == "C965815"
    # Single-gate logic MUST match SOT-23-5 (C19829662), NEVER DFN6 (C18057303)
    assert by_from["C7836"]["toCode"] == "C19829662" and by_from["C7836"]["resolvesAlert"] is True
    # Inductor MUST be tagged check_footprint
    assert by_from["C5148443"]["toCode"] == "C2842153" and by_from["C5148443"]["risk"] == "check_footprint"
    # 缺少已核实封装时不由型号后缀推断。额定电流不足的电感不能进入扩展方案。
    local_parts["C2842153"]["name"] = "22uH ±20% 2A"
    with mock.patch.object(studio, "call", side_effect=fake_call):
        assert not bom_workflow.find_substitutes(Path("."), [orderable[-1]], [dict(alerts[0], package="")], coupons)


def test_build_plans_net_saving_gate_and_batch_packing():
    def line(code, brand, cents, mult=10, unit=0.31, stock=1000, in_cat=True):
        return {
            "code": code, "model": code, "brand": brand, "package": "0603", "category": "测试",
            "requested": mult, "actual": mult, "minimum": mult, "multiple": mult,
            "unitCny": unit, "amountCents": cents, "stock": stock, "inCatalog": in_cat,
            "source": "offline" if in_cat else "live",
            "tiers": [{"ladder": mult, "priceAfterDiscount": str(unit)}],
        }

    # XUNPU trap: base 308 cents (10 pcs), 60 pcs -> 1860 - 1500 = 360 > 308 (MUST be rejected!)
    # 7 distinct coupon brands -> MUST split into 2 batches (5 + 2)
    orderable = [
        line("C1", "XUNPU(讯普)", 310, mult=10, unit=0.31),
        line("C2", "B1", 2500, mult=10, unit=2.5),
        line("C3", "B2", 2500, mult=10, unit=2.5),
        line("C4", "B3", 2500, mult=10, unit=2.5),
        line("C5", "B4", 2500, mult=10, unit=2.5),
        line("C6", "B5", 2500, mult=10, unit=2.5),
        line("C7", "B6", 2000, mult=10, unit=2.0),
        line("C8", "B7", 2000, mult=10, unit=2.0),
        line("C9", "TI", 3000, mult=1, unit=30.0, in_cat=False),
    ]
    coupons = [
        _coupon(1, "XUNPU(讯普)", 100, 1600, 1500),
        _coupon(2, "B1", 101, 2000, 1500),
        _coupon(3, "B2", 102, 2000, 1500),
        _coupon(4, "B3", 103, 2000, 1500),
        _coupon(5, "B4", 104, 2000, 1500),
        _coupon(6, "B5", 105, 2000, 1500),
        _coupon(7, "B6", 106, 1600, 1500),
        _coupon(8, "B7", 107, 1600, 1500),
    ]
    audited = {"orderable": orderable, "alerts": [], "external": [], "baselineCents": sum(x["amountCents"] for x in orderable)}
    plans = bom_workflow.build_plans(audited, [], coupons, drop_buffer_pct=4)
    p = plans["conservative"]
    assert p["couponCount"] == 7
    assert p["batchCount"] == 2
    assert len(p["batches"][0]["coupons"]) == 5
    assert len(p["batches"][1]["coupons"]) == 2
    assert all(b["reachesShipping"] for b in p["batches"])
    assert any(sk["brand"] == "XUNPU(讯普)" for sk in p["skippedCoupons"])


def test_export_plan_writes_valid_workbooks():
    plan = {
        "key": "balanced", "label": "稳健平替版", "baselineCents": 5000, "goodsCents": 4000,
        "discountCents": 1500, "payCents": 2500, "netSaveCents": 2500, "couponCount": 1, "batchCount": 1,
        "substitutions": [{"fromCode": "C111", "fromModel": "A", "toCode": "C222", "toModel": "B",
                           "toBrand": "FOJAN", "risk": "safe", "reason": "同规格"}],
        "batches": [{
            "index": 1, "name": "第 1 批", "goodsCents": 4000, "discountCents": 1500, "payCents": 2500,
            "reachesShipping": True,
            "coupons": [{"id": "67025", "brand": "FOJAN", "condition": "", "thresholdCents": 2000,
                         "faceCents": 1500, "marginCents": 2000}],
            "lines": [{"code": "C222", "actual": 100}],
        }],
    }
    alerts = [{"kind": "reel_moq", "label": "整盘起购拦截", "code": "C77239", "model": "CSD18563Q5A", "qty": 24, "note": "2500起"}]
    with tempfile.TemporaryDirectory() as td:
        res = bom_workflow.export_plan(plan, alerts, alerts, Path(td) / "out")
        assert res["count"] == 3
        wb = openpyxl.load_workbook(Path(td) / "out" / "第1批-立创上传.xlsx", read_only=True)
        try:
            assert list(wb.active.values) == [("C222", 100)]
        finally:
            wb.close()
        assert (Path(td) / "out" / "排雷及补采清单.xlsx").is_file()
        txt = (Path(td) / "out" / "领券与替换摘要.txt").read_text(encoding="utf-8")
        assert "67025" in txt and "C222" in txt and "C77239" in txt


def test_stage_batches_rpc_order():
    calls = []
    bind = {"projectId": "p1", "projectVersion": 1, "requirementsRevision": 0,
            "couponSnapshotId": "s1", "quoteVersion": "q1", "valuationDay": "2026-12-23"}
    parts = {
        "C1001": _part("C1001", "FOJAN(富捷)", "R1", "0603", "贴片电阻", "10k", 0.01, min_buy=100, mult=100),
        "C2002": _part("C2002", "Chinocera(华瓷)", "C1", "0603", "贴片电容(MLCC)", "1uF", 0.05, min_buy=100, mult=100),
    }

    def fake_call(base, tool, **kw):
        calls.append(tool)
        if tool == "get_part_details":
            return {"parts": [parts[c] for c in kw["codes"] if c in parts]}
        if tool == "create_project":
            return {"project": {"id": "p1", "name": kw["name"], "version": 1}}
        if tool == "open_task":
            return {"taskId": "task-1"}
        if tool == "get_project":
            return {"status": "ok", "result": {"binding": bind, "project": {"batches": [{"id": "b0"}]}}}
        if tool == "preview_edit":
            chs = kw["input"]["changes"]
            if any(c["kind"] == "create_batch" for c in chs):
                return {"status": "ok", "result": {"previewId": "prev-1"}}
            return {"status": "ok", "result": {"previewId": "prev-2"}}
        if tool == "get_shopping_list":
            if kw["input"]["previewId"] == "prev-1":
                return {"status": "ok", "result": {"batches": [{"id": "b0"}, {"id": "b1"}], "items": []}}
            return {"status": "ok", "result": {
                "batches": [
                    {"id": "b0", "name": "第 1 批", "goodsCents": 100, "discountCents": 0, "payCents": 100,
                     "items": [{"code": "C1001", "amountCents": 100}]},
                    {"id": "b1", "name": "第 2 批", "goodsCents": 500, "discountCents": 0, "payCents": 500,
                     "items": [{"code": "C2002", "amountCents": 500}]},
                ],
                "items": [{"code": "C1001"}, {"code": "C2002"}],
            }}
        if tool == "analyze_purchase_risk":
            return {"status": "ok", "result": {
                "binding": bind, "previewId": "prev-2", "complete": True,
                "baseline": {"complete": True, "duplicateCouponIds": [], "orders": 2,
                             "withinBindingLimit": True, "totals": {"goodsCents": 600, "discountCents": 0, "payCents": 600}},
                "margins": [], "scenarios": [],
            }}
        if tool == "stage_proposal":
            return {"status": "ok", "result": {"status": "staged"}}
        if tool == "close_task":
            return {"status": "ok"}
        raise AssertionError(tool)

    with mock.patch.object(studio, "call", side_effect=fake_call):
        res = studio.stage_batches(Path("."), {
            "name": "两批测试",
            "request_id": "req-123456789012",
            "batches": [
                {"name": "第 1 批", "items": [{"code": "C1001", "qty": 100}]},
                {"name": "第 2 批", "items": [{"code": "C2002", "qty": 100}]},
            ],
        })
    assert res["staged"] is True and res["batchCount"] == 2 and res["amount"] == 600
    assert calls == [
        "get_part_details", "create_project", "open_task", "get_project",
        "preview_edit", "get_shopping_list", "preview_edit", "get_shopping_list",
        "analyze_purchase_risk", "stage_proposal", "close_task",
    ]


def test_api_workflow_roundtrip_and_digest_guard():
    with TempData() as d:
        app_dir = tempfile.mkdtemp(prefix="tp-app-", dir=d)
        b = Bridge(create_app(app_dir, os.path.join(ROOT, "web")), lambda: d)
        saved = b.request("POST", "/api/cart", {
            "version": 0,
            "items": [{"code": "C2906982", "name": "FRC0603F1002TS", "qty": 20, "brand": "FOJAN(富捷)", "package": "0603"}],
        })
        assert saved["ok"] is True
        part = _part("C2906982", "FOJAN(富捷)", "FRC0603F1002TS", "0603", "贴片电阻", "10kΩ ±1%", 0.01,
                     value="10kΩ", tolerance="±1%", min_buy=100, mult=100, stock=50000)

        def fake_call(base, tool, **kw):
            if tool == "get_part_details":
                return {"parts": [part]}
            if tool == "analyze_bom_quotes":
                return {"report": {"currency": "CNY", "batches": [{"mode": "estimate", "rows": []}]}}
            return {"parts": []}

        raw_coupon = {k: v for k, v in _coupon(67025, "FOJAN(富捷)", 10, 2000, 1500).items() if k not in ("mark", "eligible")}
        raw_coupon["start"] = "2026-12-01T00:00:00+08:00"
        snap = {"stale": False, "time": "2026-12-23T12:00:00+08:00", "fetchedAt": "2026-12-23T12:00:00+08:00",
                "error": None, "coupons": [raw_coupon]}
        with mock.patch.object(studio, "call", side_effect=fake_call):
            with mock.patch.object(studio, "home", return_value=Path(d)):
                with mock.patch.object(studio, "identity", return_value="mock-studio"):
                    with mock.patch.object(deals, "snapshot", return_value=snap):
                        res = b.request("POST", "/api/market/workflow", {
                            "version": saved["version"], "plan": "balanced",
                        })
                        assert res["ok"] is True, res
                        wf = res["workflow"]
                        assert wf["offlineCount"] == 1
                        # Wrong digest MUST be rejected
                        bad = b.request("POST", "/api/market/workflow/export", {
                            "version": saved["version"], "digest": "deadbeef", "plan": "balanced",
                        })
                        assert bad["ok"] is False
                        # Valid digest exports cleanly
                        exp = b.request("POST", "/api/market/workflow/export", {
                            "version": saved["version"], "digest": wf["digest"], "plan": "balanced",
                        })
                        assert exp["ok"] is True and exp["count"] >= 2, exp
                        assert Path(exp["dir"]).is_dir()


def test_exact_threshold_coupon_not_rejected_by_buffer():
    orderable = [{
        "code": "C2682775", "model": "X32258MOB4SI", "brand": "YXC(扬兴晶振)", "package": "SMD3225-4P",
        "category": "无源晶振", "requested": 2, "actual": 5, "minimum": 5, "multiple": 5,
        "unitCny": 1.2, "amountCents": 600, "stock": 1000, "inCatalog": False, "source": "live",
        "tiers": [{"ladder": 5, "priceAfterDiscount": "1.2"}],
    }]
    coupons = [_coupon(67228, "YXC(扬兴晶振)", 200, 600, 600, condition="学生认证")]
    audited = {"orderable": orderable, "alerts": [], "external": [], "baselineCents": 600}
    plans = bom_workflow.build_plans(audited, [], coupons, include_student=True, drop_buffer_pct=4)
    p = plans["conservative"]
    assert p["couponCount"] == 1
    assert p["payCents"] == 0
    assert p["netSaveCents"] == 600
    assert p["batches"][0]["lines"][0]["extraQty"] == 0


def test_parse_bom_bytes_csv_and_xlsx():
    import io
    csv_bytes = (
        "MPN,LCSC,Qty,Refs,Assembly\n"
        "FRC0603F1002TS,C2906982,5,R1 R2,Fit\n"
        "FRC0603F1200TS,C2906988,1,R23,DNP - skip me\n"
    ).encode("utf-8-sig")
    rows = bom_workflow.parse_bom_bytes(csv_bytes, "sample.csv", sets=2)
    assert len(rows) == 1
    assert rows[0]["code"] == "C2906982" and rows[0]["qty"] == 10

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["型号", "立创编码", "数量", "封装", "位号"])
    ws.append(["10kΩ", "C2906982", 3, "0603", "R1"])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    xrows = bom_workflow.parse_bom_bytes(buf.getvalue(), "cn.xlsx", sets=4)
    assert len(xrows) == 1 and xrows[0]["qty"] == 12 and xrows[0]["package"] == "0603"


def test_api_workflow_file_upload_and_export():
    with TempData() as d:
        app_dir = tempfile.mkdtemp(prefix="tp-app-", dir=d)
        b = Bridge(create_app(app_dir, os.path.join(ROOT, "web")), lambda: d)
        csv_bytes = "MPN,LCSC,Qty,Refs,Assembly\nFRC0603F1002TS,C2906982,10,R1,Fit\n".encode("utf-8")
        part = _part("C2906982", "FOJAN(富捷)", "FRC0603F1002TS", "0603", "贴片电阻", "10kΩ ±1%", 0.01,
                     value="10kΩ", tolerance="±1%", min_buy=100, mult=100, stock=50000)

        def fake_call(base, tool, **kw):
            if tool == "get_part_details":
                return {"parts": [part]}
            if tool == "analyze_bom_quotes":
                return {"report": {"currency": "CNY", "batches": [{"mode": "estimate", "rows": []}]}}
            return {"parts": []}

        raw_coupon = {k: v for k, v in _coupon(67025, "FOJAN(富捷)", 10, 2000, 1500).items() if k not in ("mark", "eligible")}
        raw_coupon["start"] = "2026-12-01T00:00:00+08:00"
        snap = {"stale": False, "time": "2026-12-23T12:00:00+08:00", "fetchedAt": "2026-12-23T12:00:00+08:00",
                "error": None, "coupons": [raw_coupon]}
        form = {"fields": {"sets": "2", "plan": "balanced"},
                "files": [{"field": "file", "name": "test.csv", "b64": base64.b64encode(csv_bytes).decode()}]}
        with mock.patch.object(studio, "call", side_effect=fake_call):
            with mock.patch.object(studio, "home", return_value=Path(d)):
                with mock.patch.object(studio, "identity", return_value="mock-studio"):
                    with mock.patch.object(deals, "snapshot", return_value=snap):
                        res = b.request("POST", "/api/market/workflow/file", form=form)
                        assert res["ok"] is True, res
                        wf = res["workflow"]
                        assert wf["sourceMode"] == "file" and wf["sets"] == 2 and wf["offlineCount"] == 1
                        form_exp = {"fields": {"sets": "2", "plan": "balanced", "digest": wf["digest"]},
                                    "files": [{"field": "file", "name": "test.csv", "b64": base64.b64encode(csv_bytes).decode()}]}
                        exp = b.request("POST", "/api/market/workflow/file/export", form=form_exp)
                        assert exp["ok"] is True and exp["count"] >= 2, exp
                        assert Path(exp["dir"]).is_dir()


def test_receipt_order_save_receive_actual_qty_and_delete():
    with TempData() as d:
        app_dir = tempfile.mkdtemp(prefix="tp-app-", dir=d)
        b = Bridge(create_app(app_dir, os.path.join(ROOT, "web")), lambda: d)
        saved = b.request("POST", "/api/purchase/orders/save", {
            "name": "QDrive 测试单",
            "planLabel": "稳健平替版",
            "batches": [{
                "name": "第 1 批",
                "lines": [
                    {"code": "C2906982", "model": "FRC0603F1002TS", "brand": "FOJAN(富捷)", "package": "0603", "requested": 20, "actual": 100},
                    {"code": "C33546005", "model": "HGC0603R7105K250NTHJ", "brand": "Chinocera(华瓷)", "package": "0603", "requested": 10, "actual": 50},
                ],
            }],
        })
        assert saved["ok"] is True, saved
        order = saved["order"]
        listed = b.request("GET", "/api/purchase/orders")
        assert listed["ok"] is True and len(listed["orders"]) == 1
        it1, it2 = order["items"]
        # 故意填入与计划不同的实际购买/到货数量：it1 多买(120 > 100)，it2 少买(35 < 50)
        rec = b.request("POST", "/api/purchase/orders/receive", {
            "order_id": order["id"],
            "request_id": "wf-recv-0001",
            "items": [
                {"id": it1["id"], "qty": 120, "sub": "贴片电阻", "location": "A1"},
                {"id": it2["id"], "qty": 35, "sub": "贴片电容(MLCC)", "location": "B2"},
            ],
        })
        assert rec["ok"] is True and rec["count"] == 2 and rec["totalQty"] == 155, rec
        # 重复提交同 request_id 必须拒绝
        dup = b.request("POST", "/api/purchase/orders/receive", {
            "order_id": order["id"],
            "request_id": "wf-recv-0001",
            "items": [{"id": it1["id"], "qty": 10, "sub": "贴片电阻", "location": "A1"}],
        })
        assert dup["ok"] is False
        # 核对库存表确实是实填量（120 和 35）
        t_res = b.request("GET", "/api/table?sub=贴片电阻")
        t_cap = b.request("GET", "/api/table?sub=贴片电容(MLCC)")
        assert any(r["name"] == "FRC0603F1002TS" and r["qty"] == "120" for r in t_res["items"]), t_res
        assert any(r["name"] == "HGC0603R7105K250NTHJ" and r["qty"] == "35" for r in t_cap["items"]), t_cap
        # 移除待收单
        dl = b.request("POST", "/api/purchase/orders/delete", {"order_id": order["id"]})
        assert dl["ok"] is True and dl["deleted"] is True
        assert b.request("GET", "/api/purchase/orders")["orders"] == []


def test_live_quote_cache_persists_across_qty_and_memory_clear():
    live_calls = []
    live_rows = [{
        "code": "C521608", "model": "STM32G474RET6", "brand": "ST(意法半导体)", "package": "LQFP-64",
        "category": "单片机(MCU/MPU/SOC)", "name": "MCU", "stock": 500, "quantityMultiple": 1,
        "amountCents": 15880,
        "tiers": [{"start": 1, "unitPrice": 79.4}, {"start": 10, "unitPrice": 68.0}],
        "status": "quoted",
    }]

    def fake_call(base, tool, **kw):
        if tool == "get_part_details":
            return {"parts": []}
        if tool == "get_live_component_quotes":
            live_calls.append(kw["items"])
            return {"rows": live_rows, "stopReason": None}
        raise AssertionError(tool)

    with tempfile.TemporaryDirectory() as td:
        bom_workflow._LIVE_CACHE.clear()
        with mock.patch.object(studio, "call", side_effect=fake_call):
            r1 = bom_workflow.audit(Path("."), [{"code": "C521608", "name": "STM32G474RET6", "qty": 2}],
                                    [], fetch_live=True, identity="id-cache", cache_dir=td)
            assert len(live_calls) == 1
            assert r1["orderable"][0]["amountCents"] == 15880
            assert (Path(td) / "live_quotes_cache.json").is_file()

            # Simulate process restart (clear memory cache) and change qty to 10 (different price tier!)
            bom_workflow._LIVE_CACHE.clear()
            r2 = bom_workflow.audit(Path("."), [{"code": "C521608", "name": "STM32G474RET6", "qty": 10}],
                                    [], fetch_live=True, identity="id-cache", cache_dir=td)
            assert len(live_calls) == 1, "Should hit persistent disk cache without extra live RPC!"
            assert r2["orderable"][0]["actual"] == 10
            assert r2["orderable"][0]["amountCents"] == 68000


def test_joint_optimizer_moves_item_to_unlock_new_coupon_and_ignores_wholesale():
    # FOJAN has a wholesale 1000-150 coupon (MUST NOT distort small-order ranking!) + already-saturated 20-15
    # Milliohm has 16-15 coupon. Joint optimizer MUST move WSL2512 out of saturated FOJAN into Milliohm.
    fojan_r = _part("C2906982", "FOJAN(富捷)", "FRC0603F1002TS", "0603", "贴片电阻", "10kΩ ±1%", 0.25,
                    value="10kΩ", tolerance="±1%", min_buy=100, mult=100, brand_id="10")
    fojan_shunt = _part("C53191340", "FOJAN(富捷)", "FRM252WFR100TM", "2512", "电流采样电阻/分流器",
                        "100mΩ ±1% 2W 合金电阻", 1.80, value="100mΩ", tolerance="±1%", min_buy=5, mult=5, brand_id="10")
    milliohm_shunt = _part("C2924561", "Milliohm(毫欧)", "HoJLR2512-2W-100mR-1%-75ppm", "2512", "电流采样电阻/分流器",
                           "100mΩ ±1% 2W 合金电阻", 0.59, value="100mΩ", tolerance="±1%", min_buy=5, mult=5, brand_id="11")
    coupons = [
        _coupon(67026, "FOJAN(富捷)", 10, 100000, 15000),  # 1000-150 wholesale trap
        _coupon(67025, "FOJAN(富捷)", 10, 2000, 1500),     # 20-15 practical
        _coupon(67079, "Milliohm(毫欧)", 11, 1600, 1500),  # 16-15 practical
    ]
    assert bom_workflow._practical_coupon_face(coupons) == 1500

    local_parts = {"C2906982": fojan_r, "C53191340": fojan_shunt, "C2924561": milliohm_shunt}
    orderable = [
        {
            "code": "C2906982", "model": "FRC0603F1002TS", "brand": "FOJAN(富捷)", "package": "0603",
            "category": "贴片电阻", "value": "10kΩ", "tolerance": "±1%", "requested": 100, "actual": 100,
            "minimum": 100, "multiple": 100, "unitCny": 0.25, "amountCents": 2500, "stock": 10000,
            "tiers": [{"ladder": 100, "priceAfterDiscount": "0.25"}], "inCatalog": True, "source": "offline",
        },
        {
            "code": "C844904", "model": "WSL2512R1000FEA", "brand": "VISHAY", "package": "2512",
            "category": "电流采样电阻/分流器", "name": "100mΩ ±1% 1W", "value": "100mΩ", "tolerance": "±1%",
            "requested": 12, "actual": 12, "minimum": 1, "multiple": 1, "unitCny": 1.96, "amountCents": 2352,
            "stock": 5000, "tiers": [{"ladder": 1, "priceAfterDiscount": "1.96"}], "inCatalog": False, "source": "live",
        },
    ]

    def fake_call(base, tool, **kw):
        if tool == "get_part_details":
            return {"parts": [local_parts[c] for c in kw["codes"] if c in local_parts]}
        if tool == "search_components":
            return {"parts": [{"code": "C53191340"}, {"code": "C2924561"}]}
        raise AssertionError(tool)

    with mock.patch.object(studio, "call", side_effect=fake_call):
        subs = bom_workflow.find_substitutes(Path("."), orderable, [], coupons)
    shunt_sub = next(s for s in subs if s["fromCode"] == "C844904")
    assert len(shunt_sub["candidates"]) == 2
    audited = {"orderable": orderable, "alerts": [], "external": [], "baselineCents": 4852}
    plans = bom_workflow.build_plans(audited, subs, coupons)
    bal = plans["balanced"]
    chosen = next(s for s in bal["substitutions"] if s["fromCode"] == "C844904")
    assert chosen["toCode"] == "C2924561" and chosen["toBrand"] == "Milliohm(毫欧)"
    assert bal["couponCount"] == 2
    assert bal["discountCents"] == 3000


def test_cliff_margin_topup_rejected_when_unsafe():
    # Single line: 10 pcs at ¥0.2003 = ¥2.00; 80 pcs = ¥16.024 -> 1602 cents (margin = 2 cents < 32 cents cliff floor!)
    # Adding 1 more step (90 pcs = ¥18.03) -> pay = 1803 - 1500 = 303 > base 200 (not profitable).
    # MUST reject the fragile 2-cent cliff coupon into skippedCoupons!
    orderable = [{
        "code": "C42374812", "model": "SS36B", "brand": "JSMSEMI(杰盛微)", "package": "SMB",
        "category": "肖特基二极管", "requested": 2, "actual": 10, "minimum": 10, "multiple": 10,
        "unitCny": 0.2003, "amountCents": 200, "stock": 10000, "inCatalog": True, "source": "offline",
        "tiers": [{"ladder": 10, "priceAfterDiscount": "0.2003"}],
    }]
    coupons = [_coupon(67051, "JSMSEMI(杰盛微)", 50, 1600, 1500)]
    audited = {"orderable": orderable, "alerts": [], "external": [], "baselineCents": 200}
    plans = bom_workflow.build_plans(audited, [], coupons, drop_buffer_pct=0)
    p = plans["conservative"]
    assert p["couponCount"] == 0
    assert any("余量过小" in sk["reason"] for sk in p["skippedCoupons"]), p["skippedCoupons"]
    plans_buf = bom_workflow.build_plans(audited, [], coupons, drop_buffer_pct=4)
    assert plans_buf["conservative"]["couponCount"] == 0


def test_custom_catalog_provider_decoupling():
    class CustomProvider:
        def __init__(self):
            self.part = _part("C2906983", "FOJAN(富捷)", "FRC0603F10R0TS", "0603", "贴片电阻",
                              "厚膜电阻 10Ω ±1% 100mW", 0.01, value="10Ω", tolerance="±1%",
                              min_buy=100, mult=100, brand_id="10")

        def identity(self):
            return "custom-provider-v1"

        def capabilities(self):
            return {"provider": "custom", "connected": True, "liveQuote": False, "multiBatchStage": False}

        def details(self, codes):
            return {c: self.part for c in codes if c == "C2906983"}

        def bom_prices(self, rows, parts):
            return parts

        def search(self, query, filters, limit=20):
            if filters.get("values") == ["10Ω"] and filters.get("packages") == ["0603"]:
                return [self.part]
            return []

        def live_quotes(self, items):
            return ({
                "C109318": {
                    "code": "C109318", "model": "RC0603FR-0710RL", "brand": "YAGEO(国巨)",
                    "package": "0603", "category": "贴片电阻", "name": "厚膜电阻 10Ω ±1%",
                    "value": "10Ω", "tolerance": "±1%", "stock": 5000, "quantityMultiple": 100,
                    "amountCents": 254, "tiers": [{"start": 100, "unitPrice": 0.0254}], "status": "quoted",
                }
            }, "")

        def stage_batches(self, payload):
            raise NotImplementedError

    # Ensure studio.call is NEVER touched when a custom CatalogProvider is injected!
    prov = CustomProvider()
    coupons = [_coupon(67025, "FOJAN(富捷)", 10, 2000, 1500)]
    with tempfile.TemporaryDirectory() as td:
        with mock.patch.object(studio, "call", side_effect=AssertionError("must not call studio")):
            audited = bom_workflow.audit(prov, [{"code": "C109318", "name": "RC0603FR-0710RL", "qty": 20}],
                                         coupons, fetch_live=True, identity=prov.identity(), cache_dir=td)
            subs = bom_workflow.find_substitutes(prov, audited["orderable"], audited["alerts"], coupons)
            assert subs and subs[0]["toCode"] == "C2906983"
            plans = bom_workflow.build_plans(audited, subs, coupons)
            assert plans["balanced"]["lineCount"] == 1


def test_receipt_orders_isolated_from_workspace_json():
    from warehouse import workspace
    with TempData() as d:
        app_dir = tempfile.mkdtemp(prefix="tp-app-", dir=d)
        b = Bridge(create_app(app_dir, os.path.join(ROOT, "web")), lambda: d)
        saved = b.request("POST", "/api/purchase/orders/save", {
            "name": "隔离存储测试",
            "batches": [{"name": "第 1 批", "lines": [{"code": "C2906982", "model": "FRC0603F1002TS", "actual": 100}]}],
        })
        assert saved["ok"] is True and saved["schema"] == "workflow.v1"
        orders_file = Path(d) / ".market" / "workflow_orders.json"
        assert orders_file.is_file()
        assert "workflow_orders" not in workspace.read(d)
        oid = saved["order"]["id"]
        iid = saved["order"]["items"][0]["id"]
        rec = b.request("POST", "/api/purchase/orders/receive", {
            "order_id": oid, "request_id": "iso-recv-1",
            "items": [{"id": iid, "qty": 80, "sub": "贴片电阻", "location": "A1"}],
        })
        assert rec["ok"] is True and rec["totalQty"] == 80
        assert "workflow_received_requests" not in workspace.read(d)
        assert b.request("POST", "/api/purchase/orders/delete", {"order_id": oid})["ok"] is True


def test_workflow_capabilities_endpoint_and_schema_version():
    with TempData() as d:
        app_dir = tempfile.mkdtemp(prefix="tp-app-", dir=d)
        b = Bridge(create_app(app_dir, os.path.join(ROOT, "web")), lambda: d)
        with mock.patch.object(studio, "home", return_value=Path(d)), \
                mock.patch.object(studio, "call", return_value={"liveQuote": True, "proposals": True}), \
                mock.patch.object(studio, "identity", return_value="mock-studio"):
            cap = b.request("GET", "/api/workflow/capabilities")
        assert cap["ok"] is True and cap["schema"] == "workflow.v1"
        assert cap["connected"] and cap["liveQuote"] and cap["multiBatchStage"]
        saved = b.request("POST", "/api/cart", {
            "version": 0,
            "items": [{"code": "C2906982", "name": "FRC0603F1002TS", "qty": 20, "brand": "FOJAN(富捷)", "package": "0603"}],
        })
        part = _part("C2906982", "FOJAN(富捷)", "FRC0603F1002TS", "0603", "贴片电阻", "10kΩ ±1%", 0.01,
                     value="10kΩ", tolerance="±1%", min_buy=100, mult=100, stock=50000)
        snap = {"stale": False, "time": "2026-12-23T12:00:00+08:00", "fetchedAt": "2026-12-23T12:00:00+08:00",
                "error": None, "coupons": []}
        with mock.patch.object(studio, "call", return_value={"parts": [part]}):
            with mock.patch.object(studio, "home", return_value=Path(d)):
                with mock.patch.object(studio, "identity", return_value="mock-studio"):
                    with mock.patch.object(deals, "snapshot", return_value=snap):
                        res = b.request("POST", "/api/market/workflow", {"version": saved["version"], "plan": "balanced"})
                        assert res["ok"] is True and res["workflow"]["schema"] == "workflow.v1"


def test_discrete_ok_suffixes_and_rating_monotonicity():
    from warehouse import workflow_specs as specs
    va, ia = bom_workflow._voltage_num, bom_workflow._current_amps

    tvs_orig = {"model": "SMBJ33CA-E3/52", "category": "静电和浪涌保护(TVS/ESD)", "name": "双向TVS 33V截止 峰值浪涌电流：11.3A"}
    assert specs.discrete_ok(tvs_orig, {"model": "SMBJ33CA", "category": tvs_orig["category"], "name": "双向TVS 33V截止 峰值浪涌电流：11.3A"}, "SMBJ33CA", va, ia)
    assert not specs.discrete_ok(tvs_orig, {"model": "SMBJ33CA", "category": tvs_orig["category"], "name": "双向TVS 30V截止 峰值浪涌电流：12.4A"}, "SMBJ33CA", va, ia)
    assert not specs.discrete_ok(tvs_orig, {"model": "SMBJ33CA", "category": tvs_orig["category"], "name": "单向TVS 33V截止 峰值浪涌电流：11.3A"}, "SMBJ33CA", va, ia)
    assert not specs.discrete_ok(tvs_orig, {"model": "SMBJ33CA", "category": tvs_orig["category"], "name": "双向TVS 33V截止 峰值浪涌电流：9A"}, "SMBJ33CA", va, ia)

    can_orig = {"model": "PESD2CAN,215", "category": "静电和浪涌保护(TVS/ESD)", "name": "双向ESD 24V截止 峰值脉冲电流：5A@8/20us"}
    assert specs.discrete_ok(can_orig, {"model": "PESD2CAN", "category": can_orig["category"], "name": "2路 双向ESD 24V截止 峰值脉冲电流：6A"}, "PESD2CAN", va, ia)
    assert not specs.discrete_ok(can_orig, {"model": "PESD2CANFD24L-U", "category": can_orig["category"], "name": "双向ESD 24V截止 峰值脉冲电流：6A"}, "PESD2CAN", va, ia)

    esd_orig = {"model": "USBLC6-2SC6", "category": "静电和浪涌保护(TVS/ESD)", "name": "单向ESD 5.25V截止 峰值脉冲电流：5A"}
    assert specs.discrete_ok(esd_orig, {"model": "USBLC6-2SC6", "category": esd_orig["category"], "name": "单向ESD 5V截止 峰值脉冲电流：6A"}, "USBLC6-2SC6", va, ia)
    assert not specs.discrete_ok(esd_orig, {"model": "USBLC6-2SC6", "category": esd_orig["category"], "name": "单向ESD 5V截止 峰值脉冲电流：4A"}, "USBLC6-2SC6", va, ia)

    mos_orig = {"model": "BSS138LT1G", "category": "场效应管(MOSFET)", "name": "1个N沟道 耐压:50V 电流:200mA"}
    assert specs.discrete_ok(mos_orig, {"model": "BSS138BK-HXY", "category": mos_orig["category"], "name": "1个N沟道 耐压:50V 电流:0.22A"}, "BSS138", va, ia)
    assert specs.discrete_ok(mos_orig, {"model": "HBSS138AKAR", "category": mos_orig["category"], "name": "N沟道 耐压:60V 电流:0.3A"}, "BSS138", va, ia)
    assert not specs.discrete_ok(mos_orig, {"model": "BSS138PW", "category": mos_orig["category"], "name": "N沟道 耐压:50V 电流:0.3A"}, "BSS138", va, ia)

    n7_orig = {"model": "2N7002", "category": "场效应管(MOSFET)", "name": "1个N沟道 耐压:60V 电流:115mA"}
    assert specs.discrete_ok(n7_orig, {"model": "2N7002E-T1-E3-HXY", "category": n7_orig["category"], "name": "1个N沟道 耐压:60V 电流:0.3A"}, "2N7002", va, ia)
    assert not specs.discrete_ok(n7_orig, {"model": "2N7002KW", "category": n7_orig["category"], "name": "N沟道 耐压:60V 电流:0.3A"}, "2N7002", va, ia)


def test_mlcc_dielectric_decoding_and_single_gate_vendor_suffix():
    assert bom_workflow._dielectric("HGC0603R7103K500NTHJ 10nF ±10% 50V") == "X7R"
    assert bom_workflow._dielectric("HGC1206R5226K350NSPJ 22uF ±10% 35V") == "X5R"
    assert bom_workflow._dielectric("FCC0603B475K160CT 4.7uF ±10% 16V") == "X7R"
    assert bom_workflow._dielectric("FCC1206X226K250HT 22uF ±10% 25V") == "X5R"
    assert bom_workflow._dielectric("0603B225K160NT 2.2uF ±10% 16V") == "X7R"
    assert bom_workflow._dielectric("CL21A106KAYNNNE 10uF ±10% 25V") == "X5R"
    assert bom_workflow._dielectric("HGC0603CG101J500NTHJ 100pF 50V") == "C0G"

    parts = [
        _part("C56055695", "HXY MOSFET(华轩阳电子)", "SN74LVC1G17DBVR-HXY", "SOT-23-5L", "缓冲器/驱动器/收发器", "单施密特", 0.25),
        _part("C18057303", "UMW(友台半导体)", "SN74LVC1G17DRYR(UMW)", "DFN6-(1x1.5)", "逻辑门", "单施密特", 0.25),
        _part("C49333233", "Chinocera(华瓷)", "HGC0603R7475K160NTHJ", "0603", "贴片电容(MLCC)", "4.7uF ±10% 16V", 0.05, value="4.7uF", tolerance="±10%", voltage="16V"),
        _part("C22367829", "Chinocera(华瓷)", "HGC0603R5475K350NTHJ", "0603", "贴片电容(MLCC)", "4.7uF ±10% 35V", 0.05, value="4.7uF", tolerance="±10%", voltage="35V"),
    ]
    with mock.patch.object(bom_workflow, "_search_local", return_value=parts[:2]):
        sg_cands = bom_workflow._pick_candidates(Path("."), {
            "code": "C7836", "model": "SN74LVC1G17DBVR", "package": "SOT-23-5",
            "category": "缓冲器/驱动器/收发器", "qty": 2,
        }, [], exact_single_gate=True)
    assert [c["line"]["code"] for c in sg_cands] == ["C56055695"]

    with mock.patch.object(bom_workflow, "_search_local", return_value=parts[2:]):
        x5r_cands = bom_workflow._pick_candidates(Path("."), {
            "code": "C9991", "model": "CL10A475KO8NNNC", "package": "0603", "category": "贴片电容(MLCC)",
            "name": "4.7uF ±10% 16V", "value": "4.7uF", "tolerance": "±10%", "voltage": "16V", "qty": 10,
        }, [])
        x7r_cands = bom_workflow._pick_candidates(Path("."), {
            "code": "C9992", "model": "CGA0603X7R475K160JT", "package": "0603", "category": "贴片电容(MLCC)",
            "name": "4.7uF ±10% 16V", "value": "4.7uF", "tolerance": "±10%", "voltage": "16V", "qty": 10,
        }, [])
    # X5R can upgrade to X7R; X7R must NEVER downgrade to X5R.
    assert {c["line"]["code"] for c in x5r_cands} == {"C49333233", "C22367829"}
    assert [c["line"]["code"] for c in x7r_cands] == ["C49333233"]


def test_partsstudio_280_bom_v1_catalog_without_tiers():
    priced_part = {
        "code": "C17702047", "model": "HT7536S", "brand": "HXY MOSFET(华轩阳电子)", "brandId": "13437",
        "package": "SOT-23", "category": "线性稳压器(LDO)", "name": "3.6V 100mA 30V",
        "minBuy": 10, "quantityMultiple": 10, "stock": 3230, "unit": 0.28996,
        "moqSource": "bom", "priceState": "有报价", "currency": "CNY",
        "dataSource": {"kind": "brand", "minimumQuantityKnown": True, "fetchedAt": "2026-12-22T19:40:08.000Z"},
    }
    inquiry_part = {
        "code": "C9999999", "model": "INQ-PART", "brand": "TestBrand", "brandId": "99",
        "package": "0603", "category": "测试", "name": "需询价",
        "minBuy": 10, "quantityMultiple": 10, "stock": 100, "unit": None,
        "moqSource": "bom", "priceState": "需询价", "currency": "CNY",
        "dataSource": {"kind": "brand", "minimumQuantityKnown": True, "fetchedAt": "2026-12-22T19:40:08.000Z"},
    }

    def fake_call(base, tool, **kw):
        if tool == "get_part_details":
            by = {"C17702047": priced_part, "C9999999": inquiry_part}
            return {"parts": [by[c] for c in kw["codes"] if c in by]}
        if tool == "analyze_bom_quotes":
            rows = []
            for item in kw["files"][0]["items"]:
                if item["code"] == "C17702047":
                    rows.append({
                        "code": "C17702047", "requested": item["quantity"], "quantity": 20, "issues": [],
                        "priceBasis": "estimate", "stock": 3230, "availableStock": 3230,
                        "unit": 0.28996, "amountCents": 580, "brandId": "13437",
                        "brand": "HXY MOSFET(华轩阳电子)", "model": "HT7536S", "package": "SOT-23",
                    })
                else:
                    rows.append({
                        "code": "C9999999", "requested": item["quantity"], "quantity": 10,
                        "issues": ["需询价"], "priceBasis": "inquiry", "stock": 100,
                        "unit": None, "amountCents": None, "model": "INQ-PART", "package": "0603",
                    })
            return {"report": {"currency": "CNY", "batches": [{"mode": "estimate", "rows": rows}]}}
        raise AssertionError(tool)

    with mock.patch.object(studio, "call", side_effect=fake_call):
        details = studio._details(Path("."), ["C17702047", "C9999999"])
        assert details["C17702047"]["tiers"] == [{"ladder": 10, "priceAfterDiscount": "0.28996"}]
        assert details["C9999999"]["tiers"] == []
        assert bom_workflow._cand_to_line(details["C17702047"], 17, [])["amountCents"] == 580
        assert bom_workflow._cand_to_line(details["C9999999"], 5, []) is None
        aud = bom_workflow.audit(Path("."), [
            {"code": "C17702047", "name": "HT7536S", "qty": 17},
            {"code": "C9999999", "name": "INQ-PART", "qty": 5},
        ], [], fetch_live=False, identity="test-280")
    assert len(aud["orderable"]) == 1
    assert aud["orderable"][0]["actual"] == 20
    assert aud["orderable"][0]["amountCents"] == 580
    assert any(a["code"] == "C9999999" and a["kind"] == "unverified" for a in aud["alerts"])


def test_partsstudio_280_live_quote_pricing_basis_minimum():
    from warehouse import workflow_quotes as wq

    drv = {
        "code": "C701784", "model": "DRV8323SRTAR", "brand": "TI(德州仪器)", "package": "WQFN-40",
        "currency": "CNY", "status": "quoted", "pricingBasis": "minimum", "tiers": None,
        "requestedQuantity": 4, "actualQuantity": 4, "minimumQuantity": 1, "quantityMultiple": 1,
        "stock": 10, "unitPrice": 32.17, "estimatedUnitPrice": 32.17,
        "amountCents": 12868, "estimatedAmountCents": 12868,
        "discountConditions": {"plus": False, "student": False, "promotion": False},
    }
    res_drv = wq.verified_line(drv, 4)
    assert "kind" not in res_drv and res_drv["actual"] == 4 and res_drv["amountCents"] == 12868
    # Changed quantity (e.g., sets=3 -> qty=6) recomputes cleanly from the synthesized minimum tier.
    res_drv_6 = wq.verified_line(drv, 6)
    assert "kind" not in res_drv_6 and res_drv_6["actual"] == 6 and res_drv_6["amountCents"] == 19302

    mlcc = {
        "code": "C22470035", "model": "CGA0805X7R473K101KT", "brand": "HRE(芯声)", "package": "0805",
        "currency": "CNY", "status": "quoted", "pricingBasis": "minimum",
        "requestedQuantity": 4, "actualQuantity": 50, "minimumQuantity": 50, "quantityMultiple": 50,
        "stock": 16650, "unitPrice": 0.0766, "estimatedUnitPrice": 0.0766,
        "amountCents": 383, "estimatedAmountCents": 383,
        "discountConditions": {"plus": False, "student": False, "promotion": False},
    }
    res_mlcc = wq.verified_line(mlcc, 4)
    assert "kind" not in res_mlcc and res_mlcc["actual"] == 50 and res_mlcc["amountCents"] == 383

    # Conditional discount (student=True) must fall back to non-discounted unitPrice + amountCents.
    cond = dict(drv, estimatedUnitPrice=20.0, estimatedAmountCents=8000,
                discountConditions={"plus": False, "student": True, "promotion": False})
    res_cond = wq.verified_line(cond, 4)
    assert "kind" not in res_cond and res_cond["amountCents"] == 12868

    # Invalid flat quotes must still be rejected as unverified.
    for bad in (dict(drv, amountCents=9999, estimatedAmountCents=9999),
                dict(drv, unitPrice=None, estimatedUnitPrice=None),
                dict(drv, unitPrice=False, estimatedUnitPrice=False)):
        assert wq.verified_line(bad, 4)["kind"] == "unverified", bad


def test_discount_risk_10_and_topup_anti_hoarding_cap():
    thin_line = {
        "code": "C1", "model": "R1", "brand": "FOJAN(富捷)", "brandId": "10",
        "package": "0603", "category": "贴片电阻", "requested": 100, "actual": 100,
        "minimum": 100, "multiple": 100, "unitCny": 0.21, "amountCents": 2100, "stock": 10000,
        "inCatalog": True, "source": "offline", "tiers": [{"ladder": 100, "priceAfterDiscount": "0.21"}],
    }
    cp = _coupon(67025, "FOJAN(富捷)", 10, 2000, 1500)
    res_thin = bom_workflow._optimize_brand("FOJAN(富捷)", [thin_line], [cp],
                                            include_student=False, include_newcomer=False, drop_buffer_pct=4)
    assert res_thin["coupon"]["discountRisk10"] is True  # 2100 * 0.9 = 1890 < 2000

    safe_line = dict(thin_line, amountCents=2500, unitCny=0.25,
                     tiers=[{"ladder": 100, "priceAfterDiscount": "0.25"}])
    res_safe = bom_workflow._optimize_brand("FOJAN(富捷)", [safe_line], [cp],
                                            include_student=False, include_newcomer=False, drop_buffer_pct=4)
    assert res_safe["coupon"]["discountRisk10"] is False  # 2500 * 0.9 = 2250 >= 2000

    cheap = dict(thin_line, actual=100, multiple=100, unitCny=0.005, amountCents=50, stock=50000,
                 tiers=[{"ladder": 100, "priceAfterDiscount": "0.005"}])
    qtys, _ = bom_workflow._topup_to_target([cheap], 5000)
    assert qtys[0] - cheap["actual"] <= bom_workflow.MAX_TOPUP_EXTRA_QTY


def test_live_quote_zero_eda_stock_intercepts_partner_order_trap():
    from warehouse import workflow_quotes as wq

    trap = {
        "code": "C20345924", "model": "TLV3012BIDBVR", "brand": "TI(德州仪器)", "package": "SOT-23-6",
        "currency": "CNY", "status": "quoted", "pricingBasis": "minimum",
        "requestedQuantity": 2, "actualQuantity": 2, "minimumQuantity": 1, "quantityMultiple": 1,
        "edaStockNumber": 0, "edaSplitRatio": 1, "stock": 1000,
        "unitPrice": 13.13625, "estimatedUnitPrice": 13.13625,
        "amountCents": 2627, "estimatedAmountCents": 2627,
        "discountConditions": {"plus": False, "student": False, "promotion": False},
    }
    res_trap = wq.verified_line(trap, 2)
    assert res_trap["kind"] == "short_stock"
    assert res_trap["stock"] == 0 and res_trap["shortage"] == 2 and res_trap["cost"] == 2627
    assert "订货" in res_trap["note"]

    # Positive split-unit edaStockNumber (e.g., 11 packs vs 10 pcs) stays quoted normally.
    spot = dict(trap, code="C701784", model="DRV8323SRTAR", edaStockNumber=11, stock=10,
                requestedQuantity=4, actualQuantity=4, unitPrice=32.17, estimatedUnitPrice=32.17,
                amountCents=12868, estimatedAmountCents=12868)
    res_spot = wq.verified_line(spot, 4)
    assert "kind" not in res_spot and res_spot["actual"] == 4 and res_spot["amountCents"] == 12868

    # Legacy quote row without edaStockNumber key stays quoted normally.
    legacy = {k: v for k, v in spot.items() if k != "edaStockNumber"}
    res_legacy = wq.verified_line(legacy, 4)
    assert "kind" not in res_legacy and res_legacy["amountCents"] == 12868
