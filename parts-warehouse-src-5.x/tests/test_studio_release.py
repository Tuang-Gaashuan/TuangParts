"""工作台的商品详情可能给阶梯原价。用 BOM 离线试算核实券前金额。"""
from pathlib import Path
from unittest.mock import patch
from _helper import TempData
from test_api import Api
from warehouse import studio, estimate


def sample():
    p = dict(code="C17702047", model="HT7536S", name="3.6V", package="SOT-23", brand="示例",
             stock=3230, minBuy=10, quantityMultiple=10, category="线性稳压器",
             dataSource=dict(kind="brand", minimumQuantityKnown=True, fetchedAt="2026-12-19T00:00:00Z"),
             tiers=[dict(ladder=10, priceAfterDiscount=0.3295),dict(ladder=100, priceAfterDiscount=0.2736)])
    row = dict(code=p["code"], requested=17, quantity=20, unit=0.28996, amountCents=580, issues=[],
               model=p["model"], package=p["package"], brandId="1", priceBasis="estimate")
    return p, row


def test_reference_price_from_native_bom_is_applied_once():
    p, row = sample()
    items = [dict(code=p["code"], qty=n) for n in (10, 7)]
    def quote(base, tool, **payload):
        assert tool == "analyze_bom_quotes"
        assert payload["files"][0]["items"] == [{"code":p["code"], "quantity":17}]
        assert payload["options"]["couponIds"] == [] and payload["options"]["maxExtraCents"] == 0
        return dict(report=dict(currency="CNY", batches=[dict(mode="estimate", rows=[row])]))
    with TempData() as root, patch.object(studio, "_details", return_value={p["code"]:p}), \
            patch.object(studio, "call", side_effect=quote):
        (Path(root)/"发布清单.json").write_text('{"version":"2.7.0-beta.1","releaseDate":"2026-12-22"}', "utf8")
        q = estimate.from_studio(root, items, [])
        assert q["complete"] and q["subtotalCents"] == 580 and q["lines"][0]["actual"] == 20
        assert studio.review(root, dict(items=items), pricing=([], False))["quote"]["payCents"] == 580
        assert p["tiers"][0]["priceAfterDiscount"] == 0.3295
        row["quantity"] = 30
        q = estimate.from_studio(root, items, [])
        assert not q["complete"] and q["issues"] and not q["applied"]


def test_studio_status_uses_release_manifest_and_separates_quote_time():
    with TempData() as root, patch.object(studio, "home", return_value=Path(root)), \
            patch.object(studio, "call", side_effect=lambda _, tool: {
                "get_capabilities":{}, "get_data_status":dict(catalog=dict(parts=2, catalogRevision="B"),
                brandCoverage=dict(latestQuoteAt="2026-12-19T04:00:00Z")), "list_projects":dict(projects=[])}[tool]):
        a = Api(root)
        file = Path(root)/"发布清单.json"
        file.write_text('{"version":"2.7.0-beta.1","releaseDate":"2026-12-22","revision":"A"}', "utf-8-sig")
        r = a.must(a.get("/api/studio/status"))
        assert r["release"]["date"] == "2026-12-22" and r["catalogMismatch"]
        assert r["lastQuote"] == "2026-12-19T04:00:00Z"
        file.write_bytes(b"bad")
        assert not a.must(a.get("/api/studio/status"))["release"]["version"]
