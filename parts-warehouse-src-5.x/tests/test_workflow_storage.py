"""用临时仓库验证升级存单、收货失败恢复和账本联动。"""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from _helper import TempData
from warehouse import bom_workflow as workflow, ledger, restore, tables, transaction, undo, workspace
from warehouse.inventory import OpError
from warehouse.workflow_ports import TuangPartsHost

raises = TestCase().assertRaisesRegex
sub = "贴片电阻"


def _new(root, *codes):
    return workflow.save_receipt_order(root, {
        "name": "分批采购",
        "items": [dict(code=c, model=c, actual=100) for c in codes or ["C2906982"]],
    })["order"]


def _payload(order, *quantities, request="delivery-1"):
    return dict(order_id=order["id"], request_id=request, items=[
        dict(id=item["id"], sub=sub, qty=qty, location="A-03")
        for item, qty in zip(order["items"], quantities)
    ])


def _counts(root):
    return [i["received"] for o in workflow.list_receipt_orders(root) for i in o["items"]]


def _stock(root):
    return sum(int(row[tables.QTY]) for row in tables.load(root, sub))


def _legacy(root):
    order = dict(id="wo-old", name="旧配单", items=[
        dict(id="line-a", code="C2906982", model="10k", requested=20, planned=100, received=0),
    ])
    workspace.save(root, dict(cart_version=3, workflow_orders=[order],
                              workflow_received_requests={"old-request": True}))
    return order


def test_legacy_read_is_side_effect_free_and_removed_orders_never_reappear():
    with TempData() as root:
        host = TuangPartsHost(root)
        order = _legacy(root)
        path = Path(root) / transaction.STATE
        original = path.read_bytes()
        assert workflow.list_receipt_orders(root) == [order] and not host.orders_path().exists()
        with raises(ValueError, "已登记"):
            workflow.receive_order(root, _payload(order, 3, request="old-request"))
        assert not host.orders_path().exists()
        workflow.receive_order(root, _payload(order, 7))
        assert _counts(root) == [7] and _stock(root) == 7
        assert host.load_orders()["received_requests"] == {"old-request": True, "delivery-1": True}
        workflow.delete_receipt_order(root, order["id"])
        assert workflow.list_receipt_orders(root) == [] and path.read_bytes() == original
        assert len(TuangPartsHost(root).load_orders()["received_requests"]) == 2


def test_order_write_failure_rolls_back_inventory_and_same_request_can_retry():
    with TempData() as root:
        host = TuangPartsHost(root)
        order = _new(root)
        payload = _payload(order, 83)
        original = host.orders_path().read_bytes()
        real_replace = transaction.replace
        def fail(path, raw):
            if Path(path) == host.orders_path() and raw != original:
                raise PermissionError("模拟单据被占用")
            real_replace(path, raw)
        with patch.object(transaction, "replace", fail), raises(OpError, "模拟单据被占用"):
            workflow.receive_order(root, payload)
        assert host.orders_path().read_bytes() == original and _stock(root) == 0
        assert not ledger.query(root) and not (Path(root) / transaction.JOURNAL).exists()
        workflow.receive_order(root, payload)
        with raises(ValueError, "已登记"):
            workflow.receive_order(root, payload)
        assert _stock(root) == 83 and _counts(root) == [83] and len(ledger.query(root)) == 1


def test_failed_ledger_append_rolls_back_migration_and_order_file():
    with TempData() as root:
        order = _legacy(root)
        host = TuangPartsHost(root)
        for initial in (False, True):
            if initial:
                host.save_orders(host.load_orders())
            with patch.object(ledger, "append", side_effect=OSError("模拟账本写入失败")), raises(OpError, "账本"):
                workflow.receive_order(root, _payload(order, 77))
            assert host.orders_path().exists() == initial
            assert _stock(root) == 0 and _counts(root) == [0]
            assert not (Path(root) / transaction.JOURNAL).exists()
            assert host.load_orders()["received_requests"] == {"old-request": True}


def test_damaged_or_unsupported_order_data_is_preserved():
    with TempData() as root:
        _legacy(root)
        path = TuangPartsHost(root).orders_path()
        path.parent.mkdir(exist_ok=True)
        for bad in (b"{", b"[]", b'{"schema":"workflow.v2","orders":[],"received_requests":{}}',
                    b'{"schema":"workflow.v1","orders":[{}],"received_requests":{}}',
                    b'{"schema":"workflow.v1","orders":[]}'):
            path.write_bytes(bad)
            with raises(ValueError, "待收货单"):
                _new(root)
            assert path.read_bytes() == bad


def test_linked_undo_and_redo_preserve_later_deliveries_and_prevent_replay():
    with TempData() as root:
        order = _new(root, "C2906982", "C33546005")
        first = _payload(order, 3, 4)
        record = workflow.receive_order(root, first)["record"]
        workflow.receive_order(root, _payload(order, 8, request="later"))
        with raises(OpError, "整笔"):
            undo.undo(root, record["id"], [0])
        assert _counts(root) == [11, 4] and _stock(root) == 15
        reversal = undo.undo(root, record["id"])["record"]
        assert _counts(root) == [8, 0] and _stock(root) == 8
        with raises(ValueError, "已登记"):
            workflow.receive_order(root, first)
        undo.restore(root, reversal["id"])
        assert _counts(root) == [11, 4] and _stock(root) == 15


def test_restore_order_snapshots_new_and_legacy_without_other_market_files():
    with TempData() as root:
        order = _legacy(root)
        before = restore.create(root)
        workflow.receive_order(root, _payload(order, 35))
        host = TuangPartsHost(root)
        (host.cache_dir() / "watch.json").write_text("{}", encoding="utf-8")
        saved = restore.create(root)
        with ZipFile(saved["path"]) as z:
            assert [n for n in z.namelist() if n.startswith(".market/")] == [transaction.WORKFLOW_ORDERS]
        workflow.delete_receipt_order(root, order["id"])
        for point, expected in ((saved, 35), (before, 0)):
            preview = restore.apply(root, point["name"])
            assert preview["after"]["workflowOrders"] == 1
            restore.apply(root, point["name"], preview["digest"])
            assert _counts(root) == [expected] and _stock(root) == expected
        assert not host.orders_path().exists()
        assert host.load_orders()["received_requests"] == {"old-request": True}
        assert (host.cache_dir() / "watch.json").read_bytes() == b"{}"
        with raises(ValueError, "路径"):
            restore._summary(Path(root), {".market/watch.json": b"{}"})


def test_recovery_after_interruption_and_refusal_of_unrelated_market_files():
    with TempData() as root:
        _new(root)
        path = TuangPartsHost(root).orders_path()
        journal = Path(root) / transaction.JOURNAL
        with ZipFile(journal, "w") as z:
            z.writestr("file/" + transaction.WORKFLOW_ORDERS, path.read_bytes())
        path.write_bytes(b"")
        with transaction.local(root):
            assert not journal.exists() and _counts(root) == [0]
        with ZipFile(journal, "w") as z:
            z.writestr("file/.market/watch.json", b"{}")
        with raises(ValueError, "未知路径"):
            transaction.recover(root)
        assert not (path.parent / "watch.json").exists()


def test_capacity_and_duplicate_lines_never_drop_or_double_receive_items():
    with TempData() as root, patch.object(workflow, "MAX_RECEIPT_ORDERS", 1):
        order = _new(root, "C2906982", "C2906982")
        assert len(order["items"]) == 2
        with raises(ValueError, "已保留"):
            _new(root)
        payload = _payload(order, 7)
        payload["items"] *= 2
        with raises(ValueError, "重复提交"):
            workflow.receive_order(root, payload)
        assert _stock(root) == 0 and _counts(root) == [0, 0]
        assert workflow.list_receipt_orders(root) == [order]


def test_two_clients_use_observed_quantity_and_only_query_their_own_receipt():
    from test_api import Api
    with TempData() as root:
        first, second = Api(root), Api(root)
        order = _new(root)
        route = "/api/purchase/orders"
        payload = _payload(order, 83)
        payload["items"][0]["received"] = 0
        first.must(first.post(route + "/receive", payload))
        assert "recorded" not in first.must(first.get(route))
        assert first.must(first.get(route + "?request_id=delivery-1"))["recorded"]
        payload["request_id"] = "different"
        second.bad(second.post(route + "/receive", payload), "已收数量有变化")
        assert not second.must(second.get(route + "?request_id=different"))["recorded"]
        assert _stock(root) == 83 and _counts(root) == [83]
        payload["items"][0].update(received=83, qty=17)
        second.must(second.post(route + "/receive", payload))
        assert _stock(root) == 100 and _counts(root) == [100]


def test_clear_scopes_preserve_orders_or_restore_from_preclear_snapshot():
    from api.warehouse_copy import has_activity
    from test_api import Api
    with TempData() as root:
        api = Api(root)
        order = _new(root)
        assert has_activity(root)
        workflow.receive_order(root, _payload(order, 27))
        api.must(api.post("/api/data/clear", dict(scope="inventory")))
        assert _stock(root) == 0 and _counts(root) == [27]
        api.must(api.post("/api/data/clear", dict(scope="all")))
        assert not has_activity(root) and not _counts(root)
        point = restore.points(root)[0]
        assert point["kind"] == "清理前"
        preview = restore.apply(root, point["name"])
        assert preview["before"]["workflowOrders"] == 0 and preview["after"]["workflowOrders"] == 1
        restore.apply(root, point["name"], preview["digest"])
        assert _counts(root) == [27] and _stock(root) == 0
