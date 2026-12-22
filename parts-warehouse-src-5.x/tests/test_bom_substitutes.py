"""在临时仓库验证替代提示、用户确认与实际出库使用同一份库存。"""
from _helper import TempData, item
from test_api import Api, R
from test_workflows import add, run
from warehouse import assistant_data, inventory, planning, tables, parse


def _approval(c):
    return dict(subcat=c["subcat"], key=c["key"], approved=True)


def test_substitute_requires_explicit_approval_preserves_original_and_deducts_once():
    with TempData() as root:
        api = Api(root)
        add(api, 2, "原", brand="甲", spec="±1% 1/8W C12345")
        add(api, 9, "替", name="10000Ω", brand="乙", spec="±0.5% 250mW C22222")
        other = dict(name="已预留", items=[dict(item=item("10k", 3, "乙"))])
        other["id"] = api.must(api.post("/api/boms/save", other))["id"]
        run(api, other, "reserve")
        req = item("10k", 7, "甲", spec="±1% 1/8W", code="C12345")
        line = dict(item=req, selected={})
        b = dict(name="样机", items=[line, dict(item=item("10k", 2, "乙"), selected={})])
        first = api.must(api.post("/api/boms/plan", b))
        row = first["results"][0]
        assert first["shortage"] == 5 and row["supplierCode"] == "C12345"
        assert len(row["alternatives"]) == 1
        candidate = row["alternatives"][0]
        assert candidate["available"] == 4 and candidate["held"] == 3
        assert candidate["code"] == "C22222" and "功率" in candidate["basis"]
        assert "品牌" in candidate["pkg_note"] and "立创编码" in candidate["pkg_note"]
        assert assistant_data.plan_result(root, b, locations=False)["lines"][0]["alternatives"][0]["available"] == 4
        choice = _approval(candidate)
        line["selected"] = dict(supplements=[dict(choice, approved=False)])
        assert planning.plan(root, b)["shortage"] == 5
        line["selected"] = dict(supplements=[choice])
        approved = api.must(api.post("/api/boms/plan", b))
        result = approved["results"][0]
        assert result["missing"] == 1 and result["supplierCode"] == "C12345"
        assert {p["location"]:p["qty"] for p in result["picks"]} == {"原":2, "替":4}
        assert result["substituted"] == 4 and not result["alternatives"]
        api.bad(api.post("/api/boms/action", dict(b, action="partial", digest=first["digest"])), "重新核料")
        b["id"] = api.must(api.post("/api/boms/save", b))["id"]
        saved = api.must(api.get("/api/boms/get?id="+b["id"]))["item"]
        assert saved["items"] == b["items"] and not saved["excelConflicts"]
        run(api, b, "reserve")
        assert planning.plan(root, b)["shortage"] == 1
        assert planning.plan(root, dict(items=[dict(item=req)]))["results"][0]["alternatives"] == []
        run(api, b, "partial")
        assert [(r[4],r[3]) for r in tables.load(root, R)] == [("替", "3")]


def test_model_in_bom_or_description_is_not_an_automatic_substitution():
    with TempData() as root:
        inventory.intake(root, [item("100nF", 8, "乙", "C0603", "GRM188R71H104KA93D X7R 63V C23456", sub="贴片电容(MLCC)")])
        csv = "型号,数量,封装,规格参数\nCC0603KRX7R9BB104,2,0603,贴片电容 0.1µF 50V X7R"
        imported = parse.parse_excel(csv.encode(), "bom.csv", None)["items"][0]
        for need in (imported, item("CC0603KRX7R9BB104", 2, spec="0.1µF 50V X7R", sub="贴片电容(MLCC)"),
                     item("CC0603KRX7R9BB104", 2, spec="0.1µF 50V X7R")):
            x = planning.plan(root, dict(items=[dict(item=need)]))["results"][0]
            assert x["missing"] == 2 and len(x["alternatives"]) == 1, x
            assert "型号" in x["alternatives"][0]["pkg_note"]
        # 仅单位或前缀写法不同，未指定型号、品牌、编码时仍可按规格正常分配。
        assert planning.plan(root, dict(items=[dict(item=item("0.1uF", 2))]))["shortage"] == 0


def test_approved_key_stops_working_after_move_and_power_units_are_not_models():
    with TempData() as root:
        api = Api(root)
        add(api, 5, "A1", brand="甲", spec="1/8W ±1%")
        need = item("10k", 2, "甲", spec="125mW ±1%")
        line = dict(item=need)
        b = dict(items=[line])
        assert not planning.plan(root, b)["shortage"]
        need["brand"] = "乙"
        stock = planning.plan(root, b)["results"][0]["alternatives"][0]
        line["selected"] = dict(supplements=[_approval(stock)])
        approved = planning.plan(root, b)
        assert not approved["shortage"]
        api.must(api.post("/api/items/update", dict(sub=R, key=stock["key"], fields=dict(location="A2"))))
        changed = planning.plan(root,b)["results"][0]
        assert changed["missing"] == 2 and changed["review"] and not changed["confirmed"]
        assert changed["alternatives"][0]["location"] == "A2"
        api.bad(api.post("/api/boms/action", dict(b, action="issue", digest=approved["digest"])), "重新核料")


def test_substitute_requires_same_kind_package_and_verified_ratings():
    with TempData() as root:
        need = item("100nF", 8, "甲", spec="X7R 50V ±10%")
        cap = "贴片电容(MLCC)"
        stock = [item("0.1µF", 4, "乙", package, spec, sub=sub) for sub,package,spec in [
            (cap, "0402", "X7R 50V ±10%"), (cap, "0603", "X5R 50V ±10%"),
            (cap, "0603", "X7R 25V ±10%"), (cap, "0603", "X7R 50V ±20%"),
            (cap, "0603", "X7R 50V"), ("钽电容", "0603", "X7R 50V ±10%"),
            (cap, "", "X7R 50V ±10%"), (cap, "C0603", "X7R 63V ±5%")]]
        inventory.intake(root, stock)
        line = dict(item=need)
        row = planning.plan(root, dict(items=[line]))["results"][0]
        assert [c["spec"] for c in row["alternatives"]] == ["X7R 63V ±5%"]
        line["selected"] = dict(supplements=[_approval(c) for c in row["candidates"]])
        result = planning.plan(root, dict(items=[line]))
        assert result["shortage"] == 4 and result["results"][0]["review"]
        assert not planning.plan(root, dict(items=[dict(item=dict(need, package=""))]))["results"][0]["alternatives"]


def test_inductor_current_and_dcr_are_checked_and_similar_model_is_insufficient():
    with TempData() as root:
        sub = "贴片电感"
        need = item("4.7uH", 5, "甲", spec="800mA 150mΩ")
        inventory.intake(root, [item("4700nH", 3, "乙", spec=spec, sub=sub)
                                for spec in ["1A 0.1Ω", "1A 200mΩ", "500mA 100mΩ", "1A"]]
                          + [item("HT7533S", 9, package="SOT-23", sub="线性稳压器(LDO)")])
        l, ic = planning.plan(root, dict(items=[dict(item=need),
            dict(item=item("HT7536S", 1, package="SOT23"))]))["results"]
        assert [c["spec"] for c in l["alternatives"]] == ["1A 0.1Ω"]
        assert not ic["alternatives"] and not ic["picks"]
