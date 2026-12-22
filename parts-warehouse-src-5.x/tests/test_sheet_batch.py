"""从本地文件走桌面桥，检查互斥工作表、用券回退和两列数量表。"""
import hashlib
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from _helper import TempData, ROOT
from test_api import Api
from test_market import coupon
from warehouse import deals, workspace

URL = "/api/market/sheets"
HEAD = "批次,型号,采购编码,品牌,需求,实购,无券量,单价,无券单价,券号,起订,倍数,库存"
ROW = "01 电源,REG,C87654,甲牌,2,10,2,1.10,1.45,12345,1,1,100"


def _book():
    stream = BytesIO()
    wb = Workbook()
    wb.active.title = "说明"
    wb.active.append(["这两张表不能合并"])
    for title, r in [("第一套", ROW), ("第二套", ROW.replace("C87654", "C87655"))]:
        sheet = wb.create_sheet(title)
        sheet.append(HEAD.split(","))
        sheet.append(r.split(","))
        sheet.append("淘宝外购,MCU,,乙牌,2,2,2,3.25,3.25,,1,1,".split(","))
        sheet.append("库存取用,RES,,丙牌,4,4,4,,,,,,4".split(","))
        sheet.append("待询,OLED,,丁牌,1,0,0,,,,,,".split(","))
    wb.save(stream)
    wb.close()
    return {"plan.xlsx": stream.getvalue()}


def _setup(root):
    c = coupon(12345, amount=9, minimum=10)
    deals._write(root, deals.SNAP, dict(time=deals.now().isoformat(), coupons=[c]))
    return Api(root), c


def test_sheet_api_fallback_export_and_source_binding():
    with TempData() as root, patch.object(deals, "fetch", side_effect=AssertionError("不得外发原表")):
        api, card = _setup(root)
        source = _book()
        before = workspace.read(root)
        one, two = api.must(api.post(URL, files=source))["sheets"]
        assert [one["name"], two["name"]] == ["第一套", "第二套"]
        assert one["digest"] != two["digest"]
        assert one["quote"]["payCents"] == 1100 and one["simulation"]["payCents"] == 200
        assert one["externalCents"] == 650 and one["stockQty"] == 4 and one["pendingCount"] == 1
        assert one["simulation"]["netSavingCents"] == 90 and not deals.prefs(root)["marks"]
        fields = dict(sheetName="第一套", excludedIds='["12345"]')
        changed, = api.must(api.post(URL, fields, files=source))["sheets"]
        assert changed["changedQty"] == 8 and changed["payChangeCents"] == 90
        assert changed["quote"]["payCents"] == 290 and changed["simulation"] is None
        args = dict(fields, batchName="01 电源", digest=changed["digest"])
        for change in ({"digest": one["digest"]}, {"excludedIds": "[]"}, {"sheetName": "第二套"},
                       {"batchName": "淘宝外购"}):
            api.bad(api.post(URL+"/export", dict(args, **change), files=source))
        assert not list(Path(root).rglob("*.xlsx"))
        result = api.must(api.post(URL+"/export", args, files=source))
        out = Path(result["path"])
        assert out.is_relative_to(Path(root)/"采购清单") and result["count"] == 1
        assert result["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
        wb = load_workbook(out, read_only=True, data_only=False, keep_links=False)
        assert list(wb.active.values) == [("C87654", 2)]
        wb.close()
        assert workspace.read(root) == before and not deals.prefs(root)["marks"]
        deals.save_pref(root, dict(key=card["key"], mark="held"))
        args.update(digest=one["digest"], excludedIds="[]")
        api.bad(api.post(URL+"/export", args, files=source), "已变")
        assert len(list(Path(root).rglob("*.xlsx"))) == 1


def test_sheet_api_form_validation():
    with TempData() as root:
        api, _ = _setup(root)
        source = _book()
        api.bad(api.post(URL))
        api.bad(api.post(URL, files={**source, "also.csv": b"x"}))
        for bad in ('["99999"]', '["12345","12345"]', '[12345]', '["00012345"]', '{}', 'true', '[]x'):
            api.bad(api.post(URL, dict(sheetName="第一套", excludedIds=bad), files=source))
        api.bad(api.post(URL, dict(excludedIds='["12345"]'), files=source))
        api.bad(api.post(URL, dict(sheetName="不存在"), files=source))
        api.bad(api.post(URL, dict(price=1), files=source))
        api.bad(api.post(URL+"/export", files=source))
        assert not list(Path(root).rglob("*.xlsx"))


def test_sheet_api_rejects_unconfirmed_counts_and_bad_fallbacks():
    with TempData() as root:
        api, _ = _setup(root)
        for rows, ids in [
            ([ROW, ROW], "[]"),
            ([ROW.replace(",100", ",18"), ROW.replace("01 电源","02 接口").replace(",100", ",18")], "[]"),
            ([ROW.replace("1.45", "")], '["12345"]'),
            ([ROW.replace(",100", ",")], "[]"),
            ([ROW.replace("C87654", "待核")], "[]")
        ]:
            file = {"校对.csv": "\n".join([HEAD, *rows]).encode()}
            fields = dict(sheetName="校对", excludedIds=ids)
            plan, = api.must(api.post(URL, fields, files=file))["sheets"]
            api.bad(api.post(URL+"/export", dict(fields, batchName="01 电源", digest=plan["digest"]), files=file))
        assert not list(Path(root).rglob("*.xlsx"))


def test_sheet_demo_matches_the_handbook():
    with TempData() as root:
        api = Api(root)
        sample = Path(ROOT)/"示例"/"分批采购核对.csv"
        p, = api.must(api.post(URL, files={sample.name: sample.read_bytes()}))["sheets"]
        assert (p["rowCount"], p["requested"], p["stockQty"], p["pendingCount"]) == (6, 24, 6, 1)
        assert p["externalCents"] == 240 and p["quote"]["subtotalCents"] == 960
        assert p["quote"]["baseCents"] == 895 and p["quote"]["netSavingCents"] == -65
