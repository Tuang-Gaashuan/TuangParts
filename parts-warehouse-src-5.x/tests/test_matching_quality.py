"""合成订单、库存与好友候选。实际仓库和工作台均不参与。"""
from _helper import TempData, item
from warehouse import category_match as cm, inventory, lookup, parse, planning, tables
from warehouse import withdraw_match as wm


def supplier_rows(*rows):
    head = "商品型号,商品名称,商品分类,封装格式,立创商城编号,购买数量"
    return parse.parse_excel("\n".join((head, *rows)).encode(), "商城明细.csv", None)["items"]


def test_supplier_preserves_engineering_values():
    rows = supplier_rows(
        "RX-123,贴片电阻 4k7 ±1%,贴片电阻,0603,C10001,2",
        "RX-124,贴片电阻 4R7,贴片电阻,0603,C10002,2",
        "CX-125,贴片电容 10 μF 25V,贴片电容(MLCC),0603,ｃ１０００３,3",
        "RX-126,采样电阻 20 mΩ ±1%,电流采样电阻 / 分流器,0805,C10004,1",
        "LX-127,贴片电感 4.7μH 100mΩ,贴片电感,0805,C10005,1",
    )
    assert [r["name"] for r in rows] == ["4.7kΩ", "4.7Ω", "10uF", "20mΩ", "4.7uH"], rows
    for i, row in enumerate(rows, 1):
        assert row["code"] == "C1000" + str(i) and row["code"] in row["spec"]
        assert f"X-{122+i}" in row["spec"]
        assert row["sub"] != tables.UNCAT


def test_category_conflicts_and_accessories():
    rows = supplier_rows(
        "ZX-111,100nF ±10% X7R 50V,贴片电阻,0603,C10006,3",
        "ZX-222,贴片电阻 10K 1%,贴片电容(MLCC),0603,C10007,5",
        "ZX-333,机械键盘轴座,,,C10008,1",
        "ZX-444,轻触开关帽,,,C10009,1",
        "ZX-555,Type-C充电线,,,C10010,1",
        "ZX-666,排针排母,,,C10011,1",
        "ZX-777,FEMALE PIN HEADER,,,C10012,1",
    )
    for row in rows[:2]:
        assert row["sub"] == tables.UNCAT and not row.get("suggestedSub"), row
        assert {c["sub"] for c in row["suggestions"]} == {"贴片电阻", "贴片电容(MLCC)"}
    assert [r["sub"] for r in rows[2:]] == ["开关配件 / 盖帽", "开关配件 / 盖帽", tables.UNCAT, tables.UNCAT, "排母"]
    assert cm.match({"name": "4k7", "package": "0603"})["sub"] == "贴片电阻"
    assert cm.match({"name": "10 µF", "package": "0603"})["sub"] == "贴片电容(MLCC)"
    assert not cm.match({"name": "红轴"})["automatic"]


def test_code_evidence_skips_footprints_and_mixed_codes():
    for text in ("C0603", "C1206", "C1 C2 C123", "ABC-C12345-K", "C12345 C67890"):
        assert not cm.supplier({"spec": text}) and not wm.code_of(text), text
    for text in ("C0603 c12345", "Ｃ１２３４５", "C12345 C12345"):
        assert cm.supplier({"spec": text}) == wm.code_of(text) == "C12345", text
    assert cm.supplier({"code": "C123", "spec": "C0603"}) == "C123"
    assert not cm.model_key({"name": "C0603"}) and not cm.model_key({"name": "10 μF"})
    query = lookup.terms("C12345")
    assert lookup.contains(query, ["示例", "C12345"], "示例", "C12345")
    assert not lookup.contains(query, ["示例", "C123456"], "示例", "C123456")


def test_units_and_footprints_keep_boundaries():
    assert wm.norm_value("capacitor", "4n7") == ("cap", 4700)
    assert wm.norm_value("capacitor", "１ μＦ") == ("cap", 1000000)
    assert wm.infer_value_cat("10kΩ ±1%") == "resistor"
    for name in ("1N4148", "2N7002", "STM32F103C8T6"):
        assert wm.norm_value("capacitor", name) is None
    assert not wm.pkg_match("SOP-8", "TSSOP8") and not wm.pkg_match("SOT23", "SOT23-5")
    assert wm.pkg_match("C0603", "0603") and wm.pkg_match("SOT-23-5", "SOT23-5")
    assert not wm.pkg_match("R0603", "C0603")
    assert wm.offer_fit(item("10k", 1, package="直插"), item("10k", 1, package="贴片"))["rank"] == 2


def test_spec_conflicts_in_concatenated_chinese_and_equivalent_units():
    need = item("100nF", 2, spec="耐压50V介质X7R")
    for spec, rank in [("额定16V材质X7R",2), ("X5R 50V",2), ("X7R 63V",0), ("X7R",1)]:
        fit = wm.offer_fit(need, item("0.1µF", 2, spec=spec))
        assert fit["rank"] == rank, (spec, fit)
    assert wm.offer_fit(item("100nF", 2, spec="50VAC"), item("100nF", 2, spec="50VDC"))["rank"] == 2
    need = item("4k7", 2, "Yageo", spec="额定功率1/4W精度±1%")
    offer = item("4700Ω", 2, "国巨(YAGEO)", spec="功率250mW精度±0.5%")
    assert wm.offer_fit(need,offer)["rank"] == 0
    assert wm.offer_fit(need,dict(offer,spec="功率125mW精度±1%"))["rank"] == 2
    assert wm.offer_fit(need,dict(offer,brand="其他"))["rank"] == 1


def test_code_cannot_override_model_or_value():
    model = item("HT7536S",1,package="SOT23-3",code="C55555")
    wrong = item("HT7533S",2,package="SOT23-3",spec="C55555",sub="线性稳压器(LDO)")
    unknown = item("HT7536S",2,package="SOT23-3",spec="C55555 C33333")
    correct = item("HT-7536S",2,package="SOT-23-3",spec="C55555")
    pool = [wrong, unknown, correct]
    assert [wm.offer_fit(model,x)["rank"] for x in pool] == [2,1,0]
    assert list(lookup.candidates(pool, [model])) == [pool]
    assert wm.offer_fit(item("10k",1,code="C55555"),item("10uH",1,spec="C55555"))["rank"] == 2
    with TempData() as root:
        inventory.intake(root,[wrong,item("10k",1,package="0805",sub="贴片电阻"),
                               item("10k",1,sub="NTC热敏电阻")])
        rows = [{"item": model}, {"item": item("10k",1)}]
        result = planning.plan(root, {"items":rows})
        assert not result["lines"] and result["shortage"] == 2
        m, r = result["results"]
        assert m["candidates"][0]["match_type"] == "blocked"
        assert "型号" in m["candidates"][0]["pkg_note"]
        assert all(x["match_type"] != "exact" for x in r["candidates"])
        assert next(x for x in r["candidates"] if x["package"]=="0805")["match_type"]=="blocked"
