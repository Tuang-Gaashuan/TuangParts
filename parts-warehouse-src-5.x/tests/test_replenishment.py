"""补货从可用量算，采购清单不改变实物，项目和手工行只提示核对。"""
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from _helper import TempData, key, item
from test_api import Api, R, table
from test_workflows import add, project, run
from warehouse import assistant_data, inventory, ledger, workspace


def rows(a, suffix=""):
    return a.must(a.get("/api/lowstock?detail=1" + suffix))["items"]


def take(a, *lines, source="manual"):
    return a.must(a.post("/api/stock", dict(direction="out", source=source,
                  lines=[dict(sub=R, key=key(name)+([loc] if loc else []), qty=n)
                         for name, loc, n in lines])))["record"]


def test_electronics_scope_custom_pins_and_unfiltered_paused():
    with TempData() as root:
        a = Api(root)
        chips = ["单片机(MCU / MPU / SOC)", "DC-DC电源芯片", "运算放大器", "逻辑门",
                 "CAN收发器", "EEPROM", "无线收发芯片", "触摸芯片", "电容传感IC"]
        others = ["螺丝", "开发板", "传感器模块", "镊子", "其他模块", "万用表", "开关配件 / 盖帽"]
        inventory.intake(root, [item(s, 1, sub=s) for s in chips+others] +
                         [item("LDO", 2, sub="线性稳压器(LDO)"), item("10k", 3, sub=R)])
        assert {r["name"] for r in rows(a)} == set(chips + ["10k"])
        assert all(r["threshold"] == 2 for r in rows(a, "&scope=chips"))
        assert {r["name"] for r in rows(a, "&scope=chips&chipThreshold=3")} == set(chips+["LDO"])
        assert table(a, "逻辑门")["逻辑门"]["threshold"] == 2
        assert len(rows(a, "&scope=all")) == len(chips+others)+1
        a.bad(a.get("/api/lowstock?scope=oops"))
        a.bad(a.get("/api/lowstock?chipThreshold=0"))
        a.must(a.post("/api/restock", dict(sub="螺丝", key=key("螺丝"), threshold=5)))
        [screw] = rows(a, "&scope=chips&pinned=1")
        assert screw["threshold"] == 5 and screw["pinned"]
        assert rows(a, "&threshold=1&chipThreshold=1") == [screw]
        assert a.must(a.get("/api/dashboard"))["low_count"] == len(chips)+2
        assert assistant_data.summary(root)["low"] == len(chips)+2
        assert a.must(a.get("/api/shelf?kind=low&group=fastener"))["total"] == 1
        assert a.must(a.get("/api/shelf?kind=low&sub=镊子"))["total"] == 0
        a.must(a.post("/api/restock", dict(sub="开发板", key=key("开发板"), paused=True)))
        assert [r["name"] for r in rows(a, "&paused=1")] == ["开发板"]


def test_usage_groups_one_issue_counts_once_and_excludes_friends_and_undo():
    with TempData() as root:
        a = Api(root)
        add(a, 7, "A")
        add(a, 6, "B")
        add(a, 1, name="1k")
        with patch.object(ledger, "now", return_value=(date.today()-timedelta(days=90)).isoformat()):
            take(a, ("10k", "A", 1))
        take(a, ("10k", "A", 1), source="friends")
        take(a, ("10k", "A", 2), ("10k", "B", 2), source="bom")
        assert not rows(a, "&scope=frequent")
        rec = take(a, ("10k", "A", 1), ("10k", "B", 1))
        [top] = rows(a, "&scope=frequent")
        assert (top["issueCount"], top["usedQty"], top["available"]) == (2, 6, 5)
        assert top["lastIssued"] == date.today().isoformat() and top["frequent"]
        assert rows(a)[0] == top
        assert a.must(a.get("/api/shelf?kind=low&q=B"))["total"] == 1
        a.must(a.post("/api/ledger/undo", dict(id=rec["id"], idx=[0])))
        assert rows(a, "&scope=frequent")[0]["usedQty"] == 5
        a.must(a.post("/api/ledger/undo", dict(id=rec["id"], idx=[1])))
        assert not rows(a, "&scope=frequent")
        a.must(a.post("/api/restock", dict(sub=R, key=key("10k")+["A"], threshold=6)))
        [pin] = rows(a, "&pinned=1")
        assert (pin["issueCount"], pin["usedQty"]) == (1, 2)


def test_depleted_requires_multiple_real_issues_and_review_no_false_manual_delete():
    with TempData() as root:
        a = Api(root)
        add(a, 6, "A")
        add(a, 1, name="1k")
        add(a, 3, name="2k")
        take(a, ("10k", "A", 2), ("1k", "", 1), ("2k", "", 1))
        take(a, ("2k", "", 1))
        a.must(a.post("/api/items/delete", dict(sub=R, key=key("2k"))))
        rec = take(a, ("10k", "A", 4))
        [row] = rows(a)
        assert row["depleted"] and row["review"] and row["bins"] == []
        assert not table(a, R) and row["gap"] == 10
        a.bad(a.post("/api/restock", dict(sub=R, key=key("2k"), paused=True)))
        a.must(a.post("/api/restock", dict(sub=R, key=row["key"], paused=True)))
        assert not rows(a) and rows(a, "&paused=1")[0]["depleted"]
        a.must(a.post("/api/restock", dict(sub=R, key=row["key"], paused=False)))
        undo = a.must(a.post("/api/ledger/undo", dict(id=rec["id"])))["record"]
        assert rows(a)[0]["available"] == 4 and not rows(a, "&scope=frequent")
        a.must(a.post("/api/ledger/restore", dict(id=undo["id"])))
        assert rows(a)[0]["depleted"]
        workspace.save(root, dict(cart=[dict(name="10k", package="0603", qty=10,
                       sources=[dict(kind="low", lowKey=row["lowKey"], qty=10)])]))
        assert rows(a)[0]["unlistedQty"] == 0 and a.must(a.get("/api/dashboard"))["low_count"] == 0
        add(a, 12, "B")
        assert not rows(a)


def test_low_mcp_scope_with_usage_summary_only():
    from test_mcp import ask, fake_env, link
    with TemporaryDirectory() as d, fake_env(Path(d)):
        app = Path(d)/"device"
        root = str(app/"data")
        inventory.intake(root, [item("10k", 4, location="BIN-SECRET", note="secret note", sub=R),
                                item("M2", 1, sub="螺丝")])
        for _ in range(2):
            op = inventory.Op(root, "出库", reason="hidden reason")
            op.adjust(R, key("10k")+["BIN-SECRET"], -1)
            op.commit()
        link.grant(app, True, locations=False)
        res = ask(app, "purchase_needs", source="low", lowScope="frequent")["structuredContent"]
        assert res["total"] == 1 and res["items"][0]["issueCount"] == 2
        assert not any(s in str(res) for s in ["BIN-SECRET", "secret note", "hidden reason"])
        assert ask(app, "purchase_needs", source="low", lowScope="all")["structuredContent"]["total"] == 2
        assert ask(app, "purchase_needs", source="low", lowScope="chips")["structuredContent"]["total"] == 0


def test_cancel_depleted_staple_will_not_reappear_or_lose_restore_after_clearing_history():
    with TempData() as root:
        a = Api(root)
        add(a, 2, "A")
        k = key("10k")+["A"]
        a.must(a.post("/api/restock", dict(sub=R, key=k, threshold=12)))
        take(a, ("10k","A",1))
        take(a, ("10k","A",1))
        [pin] = rows(a)
        assert pin["pinned"] and pin["threshold"] == 12
        a.must(a.post("/api/restock", dict(sub=R, key=k, remove=True)))
        assert not rows(a) and not rows(a, "&pinned=1")
        ledger.clear(root)
        [muted] = rows(a, "&paused=1")
        assert muted["absent"] and muted["key"] == k[:4] and not muted["usedQty"]
        a.must(a.post("/api/restock", dict(sub=R, key=muted["key"], paused=False)))
        add(a, 3, "B")
        assert rows(a)[0]["available"] == 3


def test_low_after_reservation_and_explicit_order_only():
    with TempData() as root:
        a = Api(root)
        add(a, 12, "A")
        run(a, project(a, 5), "reserve")
        [row] = rows(a)
        assert (row["qty"], row["held"], row["available"], row["gap"]) == (12, 5, 7, 3)
        assert row["unlistedQty"] == 3 and not row["review"]
        data = workspace.read(root)
        ref = dict(kind="low", lowKey=row["lowKey"], qty=2)
        data["cart"] = [dict(name="10k", package="0603", qty=2, sources=[ref])]
        workspace.save(root, data)
        [row] = rows(a)
        assert row["unlistedQty"] == 1 and row["listedQty"] == 2 and not row["review"]
        ref["qty"] = data["cart"][0]["qty"] = 3
        workspace.save(root, data)
        assert rows(a)[0]["gap"] == 3 and rows(a)[0]["unlistedQty"] == 0
        assert a.must(a.get("/api/dashboard"))["low_count"] == 0
        assert not a.must(a.get("/api/shelf?kind=low"))["items"]
        [low] = [r for r in assistant_data.demands(root)["items"] if r["source"] == "low"]
        assert low["qty"] == 3 and not low["unlistedQty"] and low["available"] == 7


def test_default_bins_pool_without_combining_spec_or_pinned():
    with TempData() as root:
        a = Api(root)
        add(a, 4, "A")
        add(a, 6, "B")
        assert not rows(a)
        add(a, 3, "C", spec="1%")
        assert [x["gap"] for x in rows(a)] == [7]
        a.must(a.post("/api/restock", dict(sub=R, key=key("10k")+["A"], threshold=6)))
        assert [(x["location"], x["gap"]) for x in rows(a)] == [("A", 2), ("C", 7)]


def test_restock_pause_and_review_instead_of_adding_twice():
    with TempData() as root:
        a = Api(root)
        add(a, 3)
        project(a, 5)
        [row] = rows(a)
        assert row["gap"] == 7 and row["review"] and row["projectCount"] == 1
        data = workspace.read(root)
        data["cart"] = [dict(name="10k", package="0603", qty=4), dict(name="10k", package="0805", qty=15)]
        workspace.save(root, data)
        [row] = rows(a)
        assert row["otherCartQty"] == 4 and not row["listedQty"] and row["unlistedQty"] == 7
        a.must(a.post("/api/restock", dict(sub=R, key=key("10k"), paused=True)))
        assert not rows(a) and rows(a, "&paused=1")[0]["paused"]
        assert not assistant_data.demands(root)["counts"].get("low")
        a.must(a.post("/api/restock", dict(sub=R, key=key("10k"), paused=False)))
        assert len(rows(a)) == 1 and not rows(a, "&paused=1")


def test_same_material_two_legacy_bin_sources_survive_regrouping():
    with TempData() as root:
        a = Api(root)
        add(a, 1, "A")
        add(a, 2, "B")
        sources = [dict(kind="low", lowKey=workspace.staple_slot(R, key("10k")+[loc]), qty=2)
                   for loc in ("A", "B")]
        workspace.save(root, dict(cart=[dict(name="10k", package="0603", qty=4, sources=sources)]))
        [row] = rows(a)
        assert row["gap"] == 7 and row["listedQty"] == 4 and row["targetQty"] == 3
        assert row["unlistedQty"] == 3 and not row["review"]
        assert row["lowKey"] == workspace.staple_slot(R, key("10k"))
