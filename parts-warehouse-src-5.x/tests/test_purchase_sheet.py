"""复核计划用量、跨档报价与多方案隔离，所有工作簿均为合成样本。"""
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook

import _helper
from warehouse import purchase_sheet as sheet


def _book(*sheets):
    wb = Workbook()
    wb.active.title = "摘要"
    wb.active.append(["成本对比", "不参与采购"])
    for name, rows in sheets:
        page = wb.create_sheet(name)
        page.append(["选料方案"])
        for row in rows:
            page.append(row)
    stream = BytesIO()
    wb.save(stream)
    wb.close()
    return stream.getvalue()


def _invalid(data, expected, filename="明细.csv"):
    try:
        sheet.parse(data.encode() if isinstance(data, str) else data, filename)
    except ValueError as exc:
        assert expected in str(exc), str(exc)
    else:
        raise AssertionError(f"应提示 {expected}")


def test_csv_prices_are_not_extrapolated_and_channels_are_independent():
    data = ("去向,位号,每板,需求,购或取,无券量,多余,采购或取用型号,采购编码,品牌,封装,起订步长,"
            "报价库存或可用数,含折扣单价元,券前行额元,活动号,处理,核对要点,原板型号,追溯编号,价格依据,商品页\n"
            "01 配套,J1,1,3,10,5,7,PART-A,c11111,甲,0603,5,20,1.0005,10.01,12345,核样,核尺寸,PART-B,C99999,快照,\n"
            "立创单订,U1,1,3,3,3,0,PART-B,C12345,乙,QFN,1,9,1.25,3.75,,单询,,PART-B,,,\n"
            "淘宝外购,U2,1,3,3,3,0,PART-C,,乙,QFN,1,,2.50,7.50,,,,PART-C,C88888,,\n"
            "库存取用,R1,1,3,3,3,0,PART-D,,甲,0603,,25,,0,,,,PART-D,,,\n"
            "缺口待询,J2,1,3,0,0,,PART-E,,,FPC,,0,,,,,,PART-E,,,")
    for charset in ("utf-8-sig", "gb18030"):
        bundle, = sheet.parse(data.encode(charset), "采购.csv")
        assert bundle["name"] == "采购"
        mall, special, external, stock, pending = bundle["rows"]
        assert [r["kind"] for r in bundle["rows"]] == ["mall", "external", "external", "stock", "pending"]
        assert (mall["line"], mall["batch"], mall["code"], mall["model"], mall["original"]) == (2, "01 配套", "C11111", "PART-A", "PART-B")
        assert (mall["brand"], mall["refs"], mall["couponId"]) == ("甲", "J1", "12345")
        assert (mall["minimum"], mall["multiple"], mall["stock"]) == (5, 5, 20)
        assert (mall["requested"], mall["actual"], mall["baseQty"], mall["baseUnit"]) == (3, 10, 5, None)
        assert mall["unit"] == "1.0005" and mall["amountCents"] == 1001 and "核尺寸" in mall["note"]
        assert special["baseUnit"] == special["unit"] == "1.25"
        assert not external["code"] and external["stock"] is None
        assert stock["amountCents"] is pending["unit"] is pending["amountCents"] is None
        assert pending["actual"] == 0 and pending["requested"] == 3


def test_detailed_csv_matches_workbook_including_split_boards_and_separate_quote():
    csv = ("方案,分批或渠道,装配板序,位号,物料用途,采购厂号,采购编码,品牌,封装,净需,拟购或取库,余量,"
           "折后单价元,券前行额元,券号,无券量,无券单价元,无券行额元,起订,倍数,可售或仓库可用,状态,"
           "装配或采购注意,报价口径,采购或询价入口,设计厂号,原编号,原编号补查,设计值\n"
           "方案甲,01 测试,第 1 板,D1,指示,LED-A,C10001,甲,0603,1,10,9,0.21,2.10,90001,5,0.25,1.25,"
           "5,5,100,待核,核色温,快照,,LED0,C70001,,白光\n"
           "方案甲,02 对照,第 2 板,D1,指示,LED-B,C10002,乙,0603,1,5,4,0.25,1.25,,5,0.25,1.25,"
           "5,5,50,待核,核亮度,快照,,LED0,C70001,,白光\n"
           "方案甲,立创单询,全部板,U9,电源,POWER,C10003,丙,SOP,2,2,0,1.345,2.69,,2,1.345,2.69,"
           "1,1,,单询,整盘 1000 颗不采购,快照,,POWER,C10003,,")
    fields = ["渠道或批次", "采购或取用厂号", "采购编码", "净需", "购取", "询价单价", "券号", "位号", "适用板序",
              "采购品牌", "原设计厂号", "无券单价", "用券量", "无券量", "起订", "倍数", "可售或可用", "处理", "封装", "核对重点"]
    workbook = _book(("方案甲", [
        fields,
        ["01 测试", "LED-A", "C10001", 1, "=M3", 0.21, 90001, "D1", "第 1 板", "甲", "LED0", 0.25, 10, 5,
         5, 5, 100, "待核", "0603", "核色温"],
        ["02 对照", "LED-B", "C10002", 1, "=M4", 0.25, None, "D1", "第 2 板", "乙", "LED0", 0.25, 5, 5,
         5, 5, 50, "待核", "0603", "核亮度"],
        ["立创单询", "POWER", "C10003", 2, "=M5", 1.345, None, "U9", "全部板", "丙", "POWER", 1.345, 2, 2,
         1, 1, None, "单询", "SOP", "整盘 1000 颗不采购"],
    ]))
    csvrows = sheet.parse(csv.encode("utf-8-sig"), "逐项采购核对.csv")[0]["rows"]
    bookrows = sheet.parse(workbook, "采购.xlsx")[0]["rows"]
    assert [dict(r, line=r["line"]+1) for r in csvrows] == bookrows
    first, second, separate = csvrows
    assert first["refs"] == second["refs"] and first["model"] != second["model"]
    assert first["unit"] == "0.21" and first["baseUnit"] == "0.25" and first["baseQty"] == 5
    assert separate["kind"] == "external" and separate["actual"] == 2 and separate["amountCents"] == 269


def test_web_preview_csv_ignores_subtotals_and_keeps_missing_prices_unknown():
    data = ("方案,渠道,适用板序,位号,型号,品牌,采购码,需求,购取量,单价元,券前行额元,启用券号,抵扣元,批次或整组净额元,备注,网址\n"
            "甲,01 测试,全部板,R1,PART-A,乙,C11111,3,10,0.25,2.50,90001,,,含备件,\n"
            "甲,测试小计,,,,,,,,,,90001,1.00,1.50,,\n"
            "甲,物料合计,,,,,,,,,2.50,,1.00,1.50,,\n"
            "甲,全部合计,,,,,,,,,,,,1.50,,\n")
    for sep, ext in ((",", ".csv"), ("\t", ".tsv")):
        row, = sheet.parse(data.replace(",", sep).encode(), "当前试算" + ext)[0]["rows"]
        assert row["code"] == "C11111" and row["couponId"] == "90001" and row["amountCents"] == 250
        assert row["stock"] is row["minimum"] is row["multiple"] is row["baseQty"] is row["baseUnit"] is None


def test_mixed_plans_and_mismatched_base_prices_cannot_be_silently_combined():
    header = "方案,批次,型号,需求,实购,单价,无券量,无券单价元,无券行额元\n"
    data = header + "甲,01,ABC,3,10,0.50,5,0.85,2.50\n"
    row, = sheet.parse(data.encode(), "采购.csv")[0]["rows"]
    assert row["amountCents"] == 500 and row["baseUnit"] == "0.85"
    assert any("无券行额" in message for message in row["issues"])
    _invalid(data + "乙,01,DEF,3,10,0.50,5,0.85,4.25", "多个采购方案")
    _invalid("批次,型号,需求,实购,采购数量\n01,ABC,2,2,3", "重复")
    unknown, = sheet.parse((header + "甲,01,ABC,3,10,0.50,5,,2.50").encode(), "采购.csv")[0]["rows"]
    assert unknown["baseUnit"] is None


def test_xlsx_multi_plan_recalculation_ignores_formulas_and_total_rows():
    fields = ["渠道或批次", "采购或取用厂号", "采购编码", "净需", "购取", "询价单价", "实价覆盖", "券前行额",
              "券号", "位号", "适用板序", "采购品牌", "原设计厂号", "无券单价", "回退实价", "用券量", "无券量",
              "用券前金额", "按需金额", "起订", "倍数", "可售或可用"]
    one = ["01 配套", "ABC123", "C12345", 2, "=Q3", 7.1, 2.25, "=R3", 12345, "J1 J2", "第 1 板", "甲",
           "ABC124", 5.1, 4.5, 5, 2, "=ROUND(P3*G3,2)", "=ROUND(Q3*O3,2)", 1, 1, 80]
    two = ["02 原件", "ABC124", "C12346", 2, "=Q4", 1, None, "=R4", None, "J1 J2", "第 2 板", "乙",
           "ABC124", 1, None, 2, 2, 3, "=R4", 1, 1, 80]
    total = ["合计 · 未含邮费", None, None, "=SUM(D3:D4)"]
    book = _book(("方案甲", [fields, one, two, total, ["说明文字"]]), ("方案乙", [fields, two]))
    a, b = sheet.parse(book, "采购.xlsx")
    assert (a["name"], b["name"]) == ("方案甲", "方案乙") and len(b["rows"]) == 1
    first, second = a["rows"]
    assert first["line"] == 3 and "第 1 板" in first["note"]
    assert first["actual"] == 5 and first["unit"] == "2.25" and first["amountCents"] == 1125
    assert first["baseUnit"] == "4.5" and first["baseQty"] == 2 and first["couponId"] == "12345"
    assert second["amountCents"] == 200 and any("不一致" in s for s in second["issues"])


def test_formula_cache_cannot_change_raw_quantities_or_prices():
    fields = ["批次", "型号", "需求", "实购", "单价", "小计", "无券量", "无券单价", "采购编码"]
    data = _book(("明细", [fields, ["立创1", "ABC123", 2, 5, 2, "=D3*E3", 2, 3, "C11111"]]))
    out = BytesIO()
    with ZipFile(BytesIO(data)) as src, ZipFile(out, "w") as dst:
        for name in src.namelist():
            xml = src.read(name)
            if name.endswith("sheet2.xml"):
                for blank in (b"<v></v>", b"<v />", b"<v/>"):
                    xml = xml.replace(b"</f>" + blank, b"</f><v>9876</v>")
                assert b"<v>9876</v>" in xml
            dst.writestr(name, xml)
    row, = sheet.parse(out.getvalue(), "采购.xlsx")[0]["rows"]
    assert row["amountCents"] == 1000 and any("不一致" in s for s in row["issues"])
    bad = _book(("明细", [fields, ["01", "ABC", 2, "=D4", 2, 8]]))
    _invalid(bad, "公式", "核对.xlsx")


def test_simple_csv_allows_manual_base_price_but_rejects_invalid_counts():
    head = "批次,型号,需求,实购,单价,小计,无券量,无券单价,原厂型号,采购编码\n"
    row, = sheet.parse((head+"01,LED,2,10,2.35,23.50,5,3.10,LED0,C13579").encode(), "明细.csv")[0]["rows"]
    assert row["baseUnit"] == "3.1" and row["amountCents"] == 2350 and row["original"] == "LED0"
    for qty in ("1.25", "-1", "无限", "1e30", "1 2", "=2+3", ""):
        _invalid(head + "01,LED,2," + qty + ",1,2,,", "第 2 行")
    _invalid(head + "01,LED,2,3,1,3\n02,,2,2,2,4", "第 3 行")
    _invalid(head + "01,LED,2,3,1,3\n02,CAP,1,1,-10,-10", "第 3 行")
    _invalid("型号,数量\nLED,2", "表头")
    _invalid("abc", "格式", "采购.pdf")
    _invalid("abc", "工作簿", "采购.xlsx")


def test_size_and_dimension_limits():
    with patch.object(sheet, "MAX_BYTES", 4):
        _invalid("12345", "大小")
    with patch.object(sheet, "MAX_EXPANDED", 32):
        _invalid(_book(("明细", [["批次", "型号", "需求", "实购"]])), "展开", "采购.xlsx")
    with patch.object(sheet, "MAX_ROWS", 2):
        _invalid("批次,型号,需求,实购\n01,A,1,1\n01,B,1,1", "行数")
    with patch.object(sheet, "MAX_COLS", 3):
        _invalid("批次,型号,需求,实购\n01,A,1,1", "列数")
