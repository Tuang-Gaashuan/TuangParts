# -*- coding: utf-8 -*-
from _helper import TempData, item, key

import os

from warehouse import ledger, tables
from warehouse.inventory import Op, OpError

R, C = "贴片电阻", "贴片电容(MLCC)"


def qtys(d, sub):
    return {r[0]: r[3] for r in tables.load(d, sub)}


def raises(fn, text=""):
    try:
        fn()
    except OpError as e:
        assert text in str(e), e
        return
    raise AssertionError("应当报错")


def test_add_merge():
    with TempData() as d:
        op = Op(d, "入库")
        op.add(R, item("10k", 100, note="a"))
        op.add(R, item("10k", "50个", note="b", location="A1"))
        op.add(R, item("1k", 5))
        rec = op.commit()
        assert qtys(d, R) == {"10k": "150", "1k": "5"}
        row = tables.load(d, R)[0]
        assert row[4] == "A1" and row[8] == "a / b" and row[5] == R
        assert rec["action"] == "入库" and rec["total_delta"] == 155 and len(rec["details"]) == 2
        assert Op(d, "空").commit() is None and len(ledger.query(d)) == 1
        raises(lambda: Op(d, "x").add(R, item("z", 0)), "大于 0")
        raises(lambda: Op(d, "x").add("不存在的表", item("z", 1)), "不存在")


def test_adjust():
    with TempData() as d:
        op = Op(d, "入库"); op.add(R, item("10k", 10)); op.commit()
        raises(lambda: Op(d, "出库").adjust(R, key("10k"), -11), "不够")
        raises(lambda: Op(d, "出库").adjust(R, key("没有"), -1), "找不到")
        op = Op(d, "出库"); op.adjust(R, key("10k"), -4); op.commit()
        assert qtys(d, R) == {"10k": "6"}
        op = Op(d, "出库"); op.adjust(R, key("10k"), -6); rec = op.commit()
        assert rec["details"][0]["kind"] == "remove"
        assert not os.path.exists(tables.path(d, R))     # 空表删文件


def test_update_collision():
    with TempData() as d:
        op = Op(d, "入库"); op.add(R, item("10k", 10)); op.add(R, item("1k", 3)); op.commit()
        raises(lambda: Op(d, "调整").update(R, key("1k"), {"name": "10k"}), "已存在")
        op = Op(d, "调整"); op.update(R, key("1k"), {"name": "10k"}, merge=True); op.commit()
        assert qtys(d, R) == {"10k": "13"}
        op = Op(d, "调整"); op.update(R, key("10k"), {"location": "B2", "subcat": "乱写"}); op.commit()
        r = tables.load(d, R)[0]
        assert r[4] == "B2" and r[5] == R
        raises(lambda: Op(d, "调整").update(R, key("10k"), {"qty": "0"}), "删除")


def test_move_and_uncat():
    with TempData() as d:
        op = Op(d, "入库"); op.add(tables.UNCAT, item("??", "", source="原文")); op.add(tables.UNCAT, item("NE555", 2, package="DIP8"))
        op.commit()
        assert len(tables.load(d, tables.UNCAT)[0]) == 10
        raises(lambda: Op(d, "移动").move(tables.UNCAT, key("??"), C), "大于 0")
        op = Op(d, "入库"); op.add(C, item("NE555", 1, package="DIP8")); op.commit()
        op = Op(d, "移动"); op.move(tables.UNCAT, key("NE555", package="DIP8"), C); rec = op.commit()
        assert qtys(d, C) == {"NE555": "3"} and [r[0] for r in tables.load(d, tables.UNCAT)] == ["??"]
        assert {x["table"] for x in rec["details"]} == {C, tables.UNCAT}


def test_rollback_on_second_table_failure():
    with TempData() as d:
        op = Op(d, "入库"); op.add(R, item("10k", 10)); op.commit()
        before = len(ledger.query(d))
        real = tables.save
        calls = []

        def flaky(dd, sub, rows):
            calls.append(sub)
            if len(calls) == 2:
                raise PermissionError("locked")
            real(dd, sub, rows)
        tables.save = flaky
        try:
            op = Op(d, "入库"); op.add(R, item("10k", 5)); op.add(C, item("100nF", 1))
            raises(op.commit, "Excel")
        finally:
            tables.save = real
        assert qtys(d, R) == {"10k": "10"} and not tables.load(d, C)
        assert len(ledger.query(d)) == before


def test_merge_duplicates_and_cell_normalize():
    with TempData() as d:
        tables.save(d, R, [["10k", "", "0603", 5.0, "", R, "", "", ""], ["10k", "", "0603", "7", "", R, "", "", ""]])
        assert tables.load(d, R)[0][3] == "5"
        op = Op(d, "调整"); assert op.merge_duplicates(R) == 1; op.commit()
        assert qtys(d, R) == {"10k": "12"}


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)
