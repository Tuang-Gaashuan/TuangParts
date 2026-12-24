# -*- coding: utf-8 -*-
from _helper import TempData

from io import BytesIO

from openpyxl import Workbook

from warehouse import llm, order_ai, parse, tables, withdraw_match
from warehouse.inventory import intake

CASES = [
    ("100个 10K 0603 电阻 1% 国巨", "10kΩ", "0603", "国巨(Yageo)", "贴片电阻", "100"),
    ("50个 4.7K 0402 贴片电阻 风华", "4.7kΩ", "0402", "风华(FH)", "贴片电阻", "50"),
    ("25个 1M 0402 电阻", "1MΩ", "0402", "", "贴片电阻", "25"),
    ("10个 0Ω 0603 电阻", "0Ω", "0603", "", "贴片电阻", "10"),
    ("6个 4R7 1206 电阻", "4.7Ω", "1206", "", "贴片电阻", "6"),
    ("200 100nF 0603 X7R 50V 电容 村田", "100nF", "0603", "村田(Murata)", "贴片电容(MLCC)", "200"),
    ("10个 STM32F103C8T6 LQFP-48 ST", "STM32F103C8T6", "LQFP-48", "意法半导体(ST)", "单片机(MCU / MPU / SOC)", "10"),
    ("5个 AMS1117-3.3 SOT-223 稳压", "AMS1117-3.3", "SOT-223", "", "线性稳压器(LDO)", "5"),
    ("4个 CH340G SOP-16 沁恒", "CH340G", "SOP-16", "沁恒(WCH)", "USB转换芯片", "4"),
    ("2个 ESP32-WROOM-32E 乐鑫", "ESP32-WROOM-32E", "", "乐鑫(Espressif)", "单片机(MCU / MPU / SOC)", "2"),
    ("12个 2N7002 SOT-23 MOS 长电", "2N7002", "SOT-23", "长电(JCET)", "场效应管(MOSFET)", "12"),
    ("3个 AO3401 SOT-23 P沟道 MOS AOS", "AO3401", "SOT-23", "AOS", "场效应管(MOSFET)", "3"),
    ("9个 TP4056 ESOP-8 充电IC", "TP4056", "ESOP-8", "", "电池管理", "9"),
    ("8个 XC6206 SOT23-3", "XC6206", "SOT-23-3", "", "线性稳压器(LDO)", "8"),
    ("2个 TPS5430 TSSOP-8", "TPS5430", "TSSOP-8", "", "DC-DC电源芯片", "2"),
    ("40个 XH2.54 4P 端子", "XH2.54", "", "", "针型端子", "40"),
    ("7个 12MHz 晶振 HC-49S", "12MHz", "HC-49S", "", "无源晶振", "7"),
    ("1个 NE555 DIP-8 TI", "NE555", "DIP-8", "德州仪器(TI)", "555定时器 / 计时器", "1"),
    ("3个 LM358 SOP-8 运放", "LM358", "SOP-8", "", "运算放大器", "3"),
    ("2个 某种奇怪的东西", "某种奇怪的东西", "", "", tables.UNCAT, "2"),   # 认不出也不能丢
]

NEEDS = [
    ({"name": "10kΩ", "package": "0603"}, "10kΩ"),
    ({"name": "0.1uF", "package": "0603"}, "100nF"),
    ({"name": "100n", "package": "0603"}, "100nF"),
    ({"name": "4k7", "package": "0402"}, "4.7kΩ"),
    ({"name": "1M", "package": "0402"}, "1MΩ"),
    ({"name": "stm32f103c8t6", "package": "LQFP48"}, "STM32F103C8T6"),
    ({"name": "AMS1117-3.3", "package": "SOT223"}, "AMS1117-3.3"),
    ({"name": "NE555", "package": "DIP8"}, "NE555"),
]


def test_rules_then_intake_then_match():
    r = parse.parse_text_rules("\n".join(c[0] for c in CASES) + "\nC1 NC 0603")
    items = r["items"]
    assert len(items) == len(CASES) and r["dropped_nc"] == 1, [i["name"] for i in items]
    for it, (line, name, pkg, brand, sub, qty) in zip(items, CASES):
        got = (it["name"], it["package"], it["brand"], it["sub"], it["qty"])
        assert got == (name, pkg, brand, sub, qty), (line, got)
    with TempData() as d:
        rec = intake(d, items, "测试")
        assert rec["action"] == "入库" and len(rec["details"]) == len(CASES)
        u = tables.load(d, tables.UNCAT)
        assert u[0][0] == "某种奇怪的东西" and u[0][9] == "某种奇怪的东西"
        res = withdraw_match.match_items([dict(n, qty="1") for n, _ in NEEDS], d)
        for (need, name), x in zip(NEEDS, res):
            c = x["candidates"]
            assert c and (c[0]["name"], c[0]["match_type"]) == (name, "exact"), (need, c[:2])
            assert c[0]["key"][0] == name and "row" not in c[0]
        none = withdraw_match.match_items([{"name": "10µF", "package": "0805", "qty": "1"}], d)[0]
        assert not none["candidates"]


def test_excel_structured_and_errors():
    wb = Workbook(); ws = wb.active
    ws.append(["采购对账单"]); ws.append([])
    ws.append(["商品型号", "品牌", "封装", "订购数量", "商品名称"])
    ws.append(["RC0603FR-0710KL", "国巨", "0603", "1,000", "贴片电阻 10kΩ ±1%"])
    ws.append(["", "", "", "", ""])
    ws.append([None, None, None, None, "合计"])
    buf = BytesIO(); wb.save(buf)
    r = parse.parse_excel(buf.getvalue(), "a.xls", None)    # 扩展名写错也能读（按内容识别 zip）
    assert r["mode"] == "rules" and len(r["items"]) == 2, r
    it = r["items"][0]
    assert (it["name"], it["qty"], it["sub"]) == ("10kΩ", "1000", "贴片电阻") and "RC0603FR" in it["spec"]
    wb = Workbook(); wb.active.append(["甲", "乙"]); wb.active.append(["x", "y"]); buf = BytesIO(); wb.save(buf)
    try:
        parse.parse_excel(buf.getvalue(), "b.xlsx", None)
        raise AssertionError("应当提示配置 AI")
    except RuntimeError as e:
        assert "AI" in str(e)
    try:
        parse.parse_excel(b"not excel", "c.xlsx", None)
        raise AssertionError("坏文件应报错")
    except ValueError as e:
        assert "另存为" in str(e)


def test_llm_helpers():
    assert llm.chat_url("https://api.deepseek.com/") == "https://api.deepseek.com/v1/chat/completions"
    assert llm.chat_url("https://open.bigmodel.cn/api/paas/v4") == "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    assert llm.extract_json('```json\n[{"a":1}]\n```') == [{"a": 1}]
    assert llm.extract_json('好的：[{"a":1},{"a":2},{"a"') == [{"a": 1}, {"a": 2}]
    assert llm.ai_config({"ai": {"provider": "online", "api_key": ""}}) is None
    assert llm.ai_config({"ai": {"provider": "ollama"}})["base_url"] == llm.OLLAMA_URL
    try:
        llm.Client(None)
        raise AssertionError
    except RuntimeError as e:
        assert "未配置" in str(e)


def test_order_shop_goes_to_note():
    items = [{"title": "10个 NE555 DIP-8 TI", "shop": "某某电子", "qty": 3, "date": "2026-10-07", "orderId": "123"},
             {"title": "纯棉袜子 男士", "shop": "袜子店", "qty": 1}]
    res = order_ai.classify(items, None)
    out = order_ai.to_intake(items, res["results"])
    assert out[0]["brand"] == "德州仪器(TI)" and "某某电子" not in out[0]["brand"] and "某某电子" in out[0]["note"] and out[0]["qty"] == "3" and out[0]["stock"]
    assert not out[1]["stock"]


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)


def test_rules_trailing_qty():
    items = parse.parse_text_rules("100k 0603 50个\n2N7002 SOT-23 x20\n10uF 0805 25V\n100 0603")["items"]
    got = [(i["name"], i["package"], i["qty"]) for i in items]
    assert got[0] == ("100kΩ", "0603", "50") and got[1][1:] == ("SOT-23", "20"), got
    assert got[2][2] == "10" and items[2]["spec"].startswith("25V"), (got, items[2])  # 25V 不是数量
    assert got[3][2] == "100", got  # 行首裸数字仍按数量（旧规则）
