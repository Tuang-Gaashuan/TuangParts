# -*- coding: utf-8 -*-
from _helper import TempData, item, key

from warehouse import ledger, tables
from warehouse.inventory import Op, OpError
from warehouse.undo import undo

R, C, U = "贴片电阻", "贴片电容(MLCC)", tables.UNCAT


def qtys(d, sub):
    return {r[0]: r[3] for r in tables.load(d, sub)}


def run(d, action, fn):
    op = Op(d, action); fn(op); return op.commit()


def rejected(fn, text=""):
    try:
        fn()
    except OpError as e:
        assert text in str(e), e
        return
    raise AssertionError("应当被拒")


def test_undo_add_keeps_later_ops():
    with TempData() as d:
        a = run(d, "入库", lambda o: (o.add(R, item("10k", 100)), o.add(C, item("100nF", 10))))
        run(d, "出库", lambda o: o.adjust(R, key("10k"), -30))
        r = undo(d, a["id"])
        assert r["status"] == "已撤回" and "少减 30 件" in r["message"]
        assert qtys(d, R) == {} and qtys(d, C) == {}      # 100-30-100 <0 → 删行并提示
        # 重来：之后再入库，撤回只减本笔
        a = run(d, "入库", lambda o: o.add(R, item("1k", 10)))
        run(d, "入库", lambda o: o.add(R, item("1k", 5)))
        undo(d, a["id"])
        assert qtys(d, R) == {"1k": "5"}
        rejected(lambda: undo(d, a["id"]), "不能撤回")


def test_undo_short_message():
    with TempData() as d:
        a = run(d, "入库", lambda o: o.add(R, item("10k", 10)))
        run(d, "出库", lambda o: o.adjust(R, key("10k"), -4))
        r = undo(d, a["id"])
        assert "少减 4 件" in r["message"] and qtys(d, R) == {}


def test_undo_add_gone():
    with TempData() as d:
        a = run(d, "入库", lambda o: o.add(R, item("10k", 10)))
        run(d, "删除", lambda o: o.remove(R, key("10k")))
        assert "已不在库存" in undo(d, a["id"])["message"]


def test_undo_outbound_after_row_gone():
    with TempData() as d:
        run(d, "入库", lambda o: o.add(R, item("10k", 10, location="A1")))
        out = run(d, "出库", lambda o: o.adjust(R, key("10k"), -4))
        run(d, "出库", lambda o: o.adjust(R, key("10k"), -6))
        undo(d, out["id"])
        assert qtys(d, R) == {"10k": "4"} and tables.load(d, R)[0][4] == "A1"


def test_undo_remove_reinserts_or_adds():
    with TempData() as d:
        run(d, "入库", lambda o: o.add(R, item("10k", 10, note="n")))
        rm = run(d, "删除", lambda o: o.remove(R, key("10k")))
        undo(d, rm["id"])
        assert tables.load(d, R)[0][3] == "10" and tables.load(d, R)[0][8] == "n"
        rm = run(d, "删除", lambda o: o.remove(R, key("10k")))
        run(d, "入库", lambda o: o.add(R, item("10k", 2)))
        undo(d, rm["id"])
        assert qtys(d, R) == {"10k": "12"}


def test_undo_field_update():
    with TempData() as d:
        run(d, "入库", lambda o: o.add(R, item("10k", 10, location="A1")))
        up = run(d, "调整", lambda o: o.update(R, key("10k"), {"location": "B2", "qty": "15"}))
        run(d, "出库", lambda o: o.adjust(R, key("10k"), -1))
        undo(d, up["id"])
        r = tables.load(d, R)[0]
        assert r[4] == "A1" and r[3] == "9"
        up = run(d, "调整", lambda o: o.update(R, key("10k"), {"location": "C3"}))
        run(d, "调整", lambda o: o.update(R, key("10k"), {"location": "D4"}))
        assert "又改过" in undo(d, up["id"])["message"] and tables.load(d, R)[0][4] == "D4"


def test_undo_rename_and_move():
    with TempData() as d:
        run(d, "入库", lambda o: o.add(U, item("NE555", 2, package="DIP8")))
        mv = run(d, "移动", lambda o: o.move(U, key("NE555", package="DIP8"), C, {"name": "NE555P"}))
        assert qtys(d, C) == {"NE555P": "2"}
        undo(d, mv["id"])
        assert qtys(d, C) == {} and qtys(d, U) == {"NE555": "2"}


def test_partial_and_status():
    with TempData() as d:
        a = run(d, "入库", lambda o: (o.add(R, item("10k", 10)), o.add(R, item("1k", 3))))
        i1k = next(i for i, x in enumerate(a["details"]) if x["name"] == "1k")
        r = undo(d, a["id"], [i1k])
        assert r["status"] == "部分撤回" and qtys(d, R) == {"10k": "10"}
        assert ledger.get(d, a["id"])["status"] == "部分撤回"
        rejected(lambda: undo(d, a["id"], [i1k]), "已经撤回")
        undo(d, a["id"])
        g = ledger.get(d, a["id"])
        assert g["status"] == "已撤回" and not g["undoable"] and qtys(d, R) == {}
        recs = ledger.query(d)
        u = recs[0]
        assert u["action"] == "撤回" and not u["undoable"]
        rejected(lambda: undo(d, u["id"]), "不能撤回")
        assert [x["id"] for x in ledger.query(d, undoable=True)] == []


def test_old_records_not_undoable():
    import json, os
    with TempData() as d:
        with open(os.path.join(d, ledger.NAME), "w", encoding="utf-8") as f:
            f.write(json.dumps({"record_id": "ledger-abc", "time": "2026-01-01T00:00:00", "action": "入库",
                                "details": [{"subcat": R, "name": "x", "delta": 1}]}, ensure_ascii=False) + "\n")
        g = ledger.get(d, "ledger-abc")
        assert g and not g["undoable"] and g["details"][0]["table"] == R
        rejected(lambda: undo(d, "ledger-abc"), "不能撤回")


def test_merge_duplicates_undo_keeps_total():
    with TempData() as d:
        tables.save(d, R, [["10k", "", "0603", "5", "", R, "", "", ""], ["10k", "", "0603", "7", "", R, "", "", ""]])
        m = run(d, "调整", lambda o: o.merge_duplicates(R))
        undo(d, m["id"])
        assert sum(int(r[3]) for r in tables.load(d, R)) == 12


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)
