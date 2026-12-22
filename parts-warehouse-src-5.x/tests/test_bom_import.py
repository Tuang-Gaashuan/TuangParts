"""按真实导入入口验证匿名化的位号表、单板清单和替代库存。"""
from io import BytesIO

from openpyxl import Workbook

from _helper import TempData, item
from test_api import Api
from test_workflows import run
from warehouse import inventory, planning


def _upload(api, body, name="sample.csv"):
    data = body.encode("utf-8-sig") if isinstance(body, str) else body
    return api.post("/api/intake/parse", {"mode": "rules", "purpose": "bom"}, files={name: data})


def test_assembly_groups_placements_excludes_pads_and_keeps_physical_through_holes():
    text = """Ref,Value,LCSC,Model,Package,MPN,Assembly
C1,100n/50,C88888,Alias,C88888,ABC0603X7R104,Fit
C2,100n/50,C88888,Alias,LAND_C2,ABC0603X7R104,Fit
C3,100n/50,C88888,Other,0805,ABC0805X7R104,Fit
C4,4u7/25,,Local,LAND_C4,UNKNOWN123,Fit
R1,0,C55555,Unused,0603,R0603S,DNP - optional
TP1,BOOT,,,PAD_TP1,,PCB only
J1,SIGNAL,,Header,,NC7HEADER,PTH
R9,22,,,0603,,选装
"""
    with TempData() as root:
        api = Api(root)
        result = api.must(_upload(api, text))
        assert result["dropped_nc"] == 3 and result["countedRefs"] == 5
        a, b, no_code, pth = result["items"]
        assert (a["name"], a["package"], a["qty"], a["refs"]) == ("ABC0603X7R104", "0603", "2", "C1 C2")
        assert a["packageInferred"] and not b.get("packageInferred")
        assert "100nF" in a["spec"] and "50V" in a["spec"] and a["code"] == "C88888"
        assert b["qty"] == "1" and b["package"] == "0805"
        assert no_code["name"] == "UNKNOWN123" and not no_code["code"] and not no_code["package"]
        assert "4.7uF" in no_code["spec"] and "LAND_C4" in no_code["note"]
        assert pth["name"] == "NC7HEADER" and pth["qty"] == "1"
        normal = api.must(api.post("/api/intake/parse", files={"sample.csv": text.encode()}))
        assert all(not row["qty"] for row in normal["items"])


def test_board_sheet_beats_whole_order_and_uses_only_single_board_counts():
    book = Workbook()
    book.active.append(["品牌", "型号", "封装", "订购数量", "商品编号", "描述"])
    book.active.append(["厂商", "BULK1", "0603", 1000, "C22222", "整包采购"])
    sheet = book.create_sheet("样机装配")
    sheet.append(["物料清单"])
    sheet.append(["位号", "设计厂号", "原立创号", "装配", "标称"])
    sheet.append(["U1", "REG12345", "C12345", "Fit", "REG12345"])
    sheet.append(["U2", "REG12345", "C12345", "Fit", "REG12345"])
    sheet.append(["U3", "REG12345", "C12345", "DNP", "REG12345"])
    buf = BytesIO()
    book.save(buf)
    with TempData() as root:
        api = Api(root)
        result = api.must(_upload(api, buf.getvalue(), "plans.xlsx"))
        assert result["bomSheet"] == "样机装配" and result["dropped_nc"] == 1
        row, = result["items"]
        assert (row["name"], row["code"], row["qty"], row["refs"]) == ("REG12345", "C12345", "2", "U1 U2")
        assert api.must(api.post("/api/boms/plan", dict(items=[dict(item=row)], copies=3)))["shortage"] == 6


def test_grouped_refs_quantities_and_exclusions_must_agree():
    with TempData() as root:
        api = Api(root)
        header = "MPN,LCSC,Qty,Refs,DNP\n"
        result = api.must(_upload(api, header+"REG456,C10001,2,U01-U02,No\nREG456,C10001,,U03,0\nREG456,C10001,1,U04,Yes"))
        row, = result["items"]
        assert row["qty"] == "3" and row["refs"] == "U01 U02 U03" and result["dropped_nc"] == 1
        api.bad(_upload(api, header+"REG456,C10001,2,U1 U2,\nREG456,C10001,1,U2,"), "重复")
        api.bad(_upload(api, header+"REG456,C10001,3,U1 U2,"), "位号")
        api.bad(_upload(api, header+"REG456,C10001,1.5,U1,"), "数量")
        api.bad(_upload(api, header+"REG456,C10001,0,U1,"), "数量")


def test_quote_sheet_does_not_replace_original_model_or_include_cart_topups():
    header = "原厂型号,原编号（只作追溯）,板上位号,选用料号,采购编码,品牌,封装,分摊需求,实购或取用,用券增购\n"
    with TempData() as root:
        api = Api(root)
        result = api.must(_upload(api, header+"REG110,C22222,U1 U2,REG111,C33333,乙,SOT-23,4,100,96"))
        row, = result["items"]
        assert result["fromQuote"] and (row["name"], row["code"], row["qty"]) == ("REG110", "C22222", "2")
        assert not row["brand"] and not row["package"] and "REG111" not in row["spec"]


_SPLIT = "方案,装配板序,位号,采购厂号,采购编码,品牌,封装,净需,拟购或取库,设计厂号,原编号,原编号补查,设计值\n"
_FIRST = "对照,第 1 板,Q1 Q2,MOS-A,C44444,甲,DFN8,2,10,MOS-REF,C11111,,60V\n"
_SECOND = "对照,第 2、3 板,Q2 Q1,MOS-B,C55555,乙,SON8,4,25,MOS-REF,C11111,,60V\n"


def test_split_quote_reconstructs_one_board_only_and_never_promotes_lookup_codes():
    with TempData() as root:
        api = Api(root)
        extra = "对照,全部板,C3,CAP-B,C66666,丙,1206,3,50,CAP-REF,,C77777,1u/50\n"
        result = api.must(_upload(api, _SPLIT + _FIRST + _SECOND + extra))
        assert result["fromQuote"] and result["mergedBoardRows"] == 1 and result["countedRefs"] == 3
        mos, cap = result["items"]
        assert (mos["name"], mos["code"], mos["qty"], mos["refs"]) == ("MOS-REF", "C11111", "2", "Q1 Q2")
        assert not mos["brand"] and not mos["package"] and "60V" in mos["spec"]
        assert cap["name"] == "CAP-REF" and not cap["code"] and "50V" in cap["spec"]
        demand = dict(items=[dict(item=r) for r in result["items"]], copies=3)
        assert api.must(api.post("/api/boms/plan", demand))["shortage"] == 9


def test_split_quote_rejects_ambiguous_boards_and_conflicting_designs():
    with TempData() as root:
        api = Api(root)
        for old, new in [("2、3", "1、2"), ("2、3", "2、2"), ("第 2、3 板", "全部板"),
                         ("第 2、3 板", ""), ("Q2 Q1", "Q1 Q3"), ("Q2 Q1", "Q1 Q2 Q2"),
                         ("MOS-REF", "MOS-OTHER"), ("C11111", "C99999"), ("60V", "40V")]:
            api.bad(_upload(api, _SPLIT + _FIRST + _SECOND.replace(old, new)), "重复")
        api.bad(_upload(api, _SPLIT + _FIRST + _SECOND + _SECOND.replace("2、3", "3、4")), "重复")
        api.bad(_upload(api, _SPLIT + _FIRST + _SECOND.replace("对照", "另一方案").replace("Q2 Q1", "Q3")), "方案")
        api.bad(_upload(api, (_SPLIT + _FIRST + _SECOND).replace("C11111", "")), "重复")
        api.bad(_upload(api, (_SPLIT + _FIRST + _SECOND).replace("对照", "")), "重复")
        api.bad(_upload(api, "位号,采购厂号,装配板序\nU1,CHIP,第1板"), "原板型号")


def test_passive_attributes_survive_value_formatting_and_model_fallback():
    with TempData() as root:
        api = Api(root)
        data = ("Ref,MPN,Model,Value,Package,Assembly\n"
                "C1,,CC12345,10uF@50V,0603,Fit\n"
                "R1,,RR12345,4k7±1%,0603,Fit\n"
                "R2,,RR00000,10k (DNP),0603,\n"
                "J1,NC-789,,Contact,TH,Fit")
        a,b,c = api.must(_upload(api, data))["items"]
        assert a["name"] == "CC12345" and "50V" in a["spec"]
        assert b["name"] == "RR12345" and b["spec"] == "4.7kΩ±1%"
        assert c["name"] == "NC-789"


def test_hidden_passive_model_manual_only_keeps_inventory_and_missing_balance():
    with TempData() as root:
        api = Api(root)
        inventory.intake(root, [
            item("10kΩ", 7, "甲", "0603x4", "ARRAY1234 10kΩ ±5%", sub="排阻"),
            item("10kΩ", 80, "甲", "0603x4", "ARRAY12345 10kΩ ±5%", sub="排阻"),
            item("10kΩ", 30, "甲", "0603x4", "ARRAY1234 10kΩ ±5% C99999", sub="排阻")])
        demand = item("ARRAY1234", 2, package="", code="C11111", spec="C11111")
        entry = dict(item=demand, selected={})
        req = dict(name="示例", items=[entry], copies=4)
        first = planning.plan(root, req)
        assert first["shortage"] == 8 and not first["lines"]
        candidate, = first["results"][0]["alternatives"]
        assert candidate["available"] == 7 and "型号" in candidate["basis"] and "封装" in candidate["pkg_note"]
        assert not planning.plan(root, {"items": [dict(item=dict(demand, package="0402x4"))]})["results"][0]["alternatives"]
        assert not planning.plan(root, {"items": [dict(item=dict(demand, spec="22kΩ"))]})["results"][0]["alternatives"]
        entry["selected"] = dict(supplements=[dict(subcat=candidate["subcat"], key=candidate["key"], approved=True)])
        req["id"] = api.must(api.post("/api/boms/save", req))["id"]
        approved = planning.plan(root, req)
        assert approved["shortage"] == 1 and approved["kits"] == 3
        run(api, req, "reserve")
        assert not planning.plan(root, {"items": [dict(item=demand)]})["results"][0]["alternatives"]
        run(api, req, "partial")
        remaining, = api.must(api.get("/api/boms"))["remaining"].values()
        assert remaining["outstanding"] == 1
