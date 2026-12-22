"""5.2.4 评审复现。使用临时仓库和固定 OCR 检测框，不调用相机或联网下载模型。"""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import load_workbook

from _helper import TempData, item, key
from test_api import Api, R, table
from test_workflows import add, project, run
from warehouse import bom_lists, ledger, ocr, workspace


def _detected(*blocks):
    return SimpleNamespace(
        txts=[text for text, _, _ in blocks],
        boxes=[[(x, y), (x+15, y), (x+15, y+18), (x, y+18)] for _, x, y in blocks])


def test_ocr_rebuild_rows_and_keep_single_label():
    with TempData() as d:
        a = Api(d)
        sheet = _detected(("0402", 125, 47), ("50个", 180, 45), ("10kΩ", 5, 15),
                          ("12个", 180, 78), ("0603", 125, 16), ("100个", 180, 13),
                          ("100nF", 5, 44), ("STM32F103C8T6", 5, 75))
        bag = _detected(("10kΩ", 1, 10), ("0603", 1, 40), ("数量：25 PCS", 1, 70))
        with patch.object(ocr, "get_ocr") as engine:
            engine.return_value.side_effect = [sheet, bag]
            results = a.must(a.post("/api/intake/ocr", files={"A.png": b"a", "B.png": b"b"}))["results"]
            assert engine.return_value.call_count == 2
        assert [r["layout"] for r in results] == ["rows", "single"]
        assert results[0]["text"] == "10kΩ 0603 100个\n100nF 0402 50个\nSTM32F103C8T6 12个"
        assert results[1]["text"] == "10kΩ 0603 数量：25 PCS"
        text = "\n".join(r["text"] for r in results)
        items = a.must(a.post("/api/intake/parse", dict(source="ocr", text=text)))["items"]
        assert [(r["name"], r["package"], r["qty"]) for r in items] == [
            ("10kΩ", "0603", "100"), ("100nF", "0402", "50"),
            ("STM32F103C8T6", "", "12"), ("10kΩ", "0603", "25")]
        assert [r["raw"] for r in items] == text.splitlines()


def test_ocr_missing_count_and_conflicting_counts_need_review():
    with TempData() as d:
        a = Api(d)
        with patch.object(ocr, "get_ocr") as engine:
            engine.return_value.return_value = _detected(("10kΩ 0603 50个", 1, 0), ("100nF 0402", 1, 30))
            assert ocr.recognize_layout(b"data")["layout"] == "rows"
        text = "10kΩ 0603 40个 20个\nSTM32F103C8T6\n100nF 0402 2件x100个\n10kΩ 0个"
        items = a.must(a.post("/api/intake/parse", dict(source="ocr", text=text)))["items"]
        assert len(items) == 4 and all(r["needsQtyReview"] and not r["qty"] for r in items)
        a.bad(a.post("/api/intake/commit", dict(source="ocr", items=items)), "数量")
        assert not ledger.query(d)
        items[0]["qty"] = "32"
        a.must(a.post("/api/intake/commit", dict(source="ocr", items=items[:1])))


def _edit(path, **values):
    wb = load_workbook(path)
    for address, value in values.items():
        wb.active[address] = value
    wb.save(path)
    wb.close()


def _get(a, pid):
    return a.must(a.get("/api/boms/get?id=" + pid))["item"]


def test_bom_conflict_blocks_stale_planning_and_saving():
    with TempData() as d:
        a = Api(d)
        b = project(a, qty=2)
        pid = b["id"]
        path = bom_lists.get_list(d, pid)["_path"]
        base = _get(a, pid)
        _edit(path, E7=9, S7="保留用户备注")
        changed = _get(a, pid)
        assert base["revision"] != changed["revision"]
        assert a.must(a.get("/api/boms"))["items"][0]["excelConflictCount"] == 1
        assert changed["excelConflicts"] == [dict(index=0, row=7, field="qty", label="单板用量",
                                                 saved="2", visible="9")]
        a.bad(a.post("/api/boms/plan", b), "Excel")
        a.bad(a.post("/api/boms/prepare", dict(id=pid)), "Excel")
        a.bad(a.post("/api/boms/save", b), "Excel")
        payload = dict(id=pid, revision=changed["revision"], resolveExcel="sheet", items=[])
        saved = a.must(a.post("/api/boms/save", payload))
        after = _get(a, pid)
        assert after["revision"] == saved["revision"] and not after["excelConflicts"]
        assert after["items"][0]["item"]["qty"] == "9"
        assert a.must(a.post("/api/boms/plan", after))["shortage"] == 9
        wb = load_workbook(path)
        assert wb.active["S7"].value == "保留用户备注"
        wb.close()


def test_excel_conflict_revision_and_reserved_project():
    with TempData() as d:
        a = Api(d)
        add(a, 20)
        b = project(a, qty=2)
        run(a, b, "reserve")
        pid = b["id"]
        path = bom_lists.get_list(d, pid)["_path"]
        _edit(path, E7=9)
        choice = dict(id=pid, revision=_get(a, pid)["revision"], resolveExcel="sheet")
        a.bad(a.post("/api/boms/save", choice), "释放")
        a.must(a.post("/api/boms/action", dict(id=pid, action="release")))
        _edit(path, E7=1.5)
        a.bad(a.post("/api/boms/save", choice), "变化")
        choice["revision"] = _get(a, pid)["revision"]
        before = Path(path).read_bytes()
        a.bad(a.post("/api/boms/save", choice), "整数")
        assert before == Path(path).read_bytes()
        a.must(a.post("/api/boms/save", dict(choice, resolveExcel="saved")))
        after = _get(a, pid)
        assert not after["excelConflicts"] and after["items"][0]["item"]["qty"] == "2"


def test_excel_legacy_format_invalidates_only_changed_binding():
    with TempData() as d:
        a = Api(d)
        selected = dict(subcat=R, key=key("10k"), snapshot=item("10k", 2))
        row = dict(item=item("10k", 2, code="C123456", refs="R1,R2"), selected=selected)
        pid = a.must(a.post("/api/boms/save", dict(name="旧表", items=[row, row])))["id"]
        path = bom_lists.get_list(d, pid)["_path"]
        wb = load_workbook(path)
        wb.active.delete_cols(15)
        wb.active["D7"] = "0805"
        wb.active["E8"] = 4
        wb.active["T8"] = "备注"
        wb.save(path)
        wb.close()
        current = _get(a, pid)
        assert [x["field"] for x in current["excelConflicts"]] == ["package", "qty"]
        a.must(a.post("/api/boms/save", dict(id=pid, revision=current["revision"], resolveExcel="sheet")))
        first, second = _get(a, pid)["items"]
        assert first["item"]["package"] == "0805" and not first["selected"] and not first["item"].get("code")
        assert second["item"]["qty"] == "4" and second["selected"] == selected
        assert second["item"]["code"] == "C123456" and first["item"]["refs"] == "R1,R2"


def _pin(a, location, threshold):
    a.must(a.post("/api/restock", dict(sub=R, key=key("10k") + [location], threshold=threshold)))


def _pinned(a):
    rows = a.must(a.get("/api/lowstock?pinned=1"))["items"]
    assert all(x["lowKey"] == workspace.staple_slot(x["sub"], x["key"]) for x in rows)
    return sorted((r["location"], r["qty"], r["threshold"]) for r in rows)


def test_staple_location_undo_redo_and_fixed_bin():
    with TempData() as d:
        a = Api(d)
        add(a, 12, "A")
        _pin(a, "A", 10)
        move = dict(sub=R, key=key("10k") + ["A"], fields=dict(location="B"))
        record = a.must(a.post("/api/items/update", move))["record"]
        assert _pinned(a) == [("B", 12, 10)] and not a.must(a.get("/api/lowstock"))["items"]
        undo = a.must(a.post("/api/ledger/undo", dict(id=record["id"])))["record"]
        assert _pinned(a) == [("A", 12, 10)]
        a.must(a.post("/api/ledger/restore", dict(id=undo["id"])))
        assert _pinned(a) == [("B", 12, 10)]
        a.must(a.post("/api/ledger/undo", dict(id=record["id"])))
        a.must(a.post("/api/items/update", dict(move, moveStaple=False)))
        assert _pinned(a) == [("A", 0, 10)] and table(a, R)["10k"]["location"] == "B"


def test_staple_protect_later_edits_and_different_target():
    with TempData() as d:
        a = Api(d)
        add(a, 12, "A")
        _pin(a, "A", 10)
        move = dict(sub=R, key=key("10k") + ["A"], fields=dict(location="B"))
        record = a.must(a.post("/api/items/update", move))["record"]
        _pin(a, "B", 8)
        a.bad(a.post("/api/ledger/undo", dict(id=record["id"])), "常备下限")
        assert _pinned(a) == [("B", 12, 8)]
        add(a, 3, "A")
        _pin(a, "A", 5)
        a.bad(a.post("/api/items/update", dict(move, merge=True)), "常备下限")
        assert _pinned(a) == [("A", 3, 5), ("B", 12, 8)]
        a.must(a.post("/api/items/update", dict(move, merge=True, moveStaple=False)))
        assert _pinned(a) == [("A", 0, 5), ("B", 15, 8)]


def test_staple_rollback_on_ledger_failure():
    with TempData() as d:
        a = Api(d)
        add(a, 12, "A")
        _pin(a, "A", 10)
        with patch.object(ledger, "append", side_effect=OSError("模拟写入失败")):
            a.bad(a.post("/api/items/update", dict(sub=R, key=key("10k") + ["A"],
                                                  fields=dict(location="B"))), "取消")
        assert _pinned(a) == [("A", 12, 10)]
