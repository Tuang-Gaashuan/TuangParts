"""淘宝已买订单，使用隔离库存和虚拟购买记录。"""
from io import BytesIO
from unittest.mock import patch

from openpyxl import Workbook
from _helper import TempData
from test_api import Api, R, table
from warehouse import order_ai, order_import, taobao, workspace

PATH = "/api/taobao/orders"
HEADER = "订单编号\t商品标题\t购买数量\t规格\t订单状态\t每件数量\t退款状态\t收货地址\n"
LINE = "9000000000000000001\t贴片电阻\t2\t0603 10k\t交易成功\t100\t\t不应保留的地址\n"


def preview(api, rows):
    return api.must(api.post("/api/intake/parse", dict(source="orders", orders=rows)))["items"]


def test_offline_orders_review_receipt_and_undo():
    with TempData() as root, patch.object(taobao, "read_orders", side_effect=AssertionError("不应打开淘宝")):
        a = Api(root)
        second = LINE.replace("10k", "47k")
        rows = a.must(a.post(PATH, dict(text=HEADER + LINE + LINE + second)))["items"]
        assert "不应保留的地址" not in str(rows)
        assert [o["blocked"] for o in rows] == ["", "本批重复", ""]
        first, duplicate, other = preview(a, rows)
        assert first["qty"] == "200" and first["stock"] and first["raw"] == "贴片电阻 0603 10k"
        assert not duplicate["stock"] and other["stock"]
        assert not workspace.read(root).get("receipts")
        assert not table(a, R)
        payload = dict(source="orders", items=[dict(first, name="10k", qty="192", sub=R)])
        record = a.must(a.post("/api/intake/commit", payload))["record"]
        assert table(a, R)["10k"]["qty"] == "192"
        # 表格顺序、文件编码和实收修正均不能影响原订单身份。
        data = (HEADER + second + LINE).replace("\t", ",").encode("gb18030")
        loaded = a.must(a.post(PATH, files={"orders.csv": data}))["items"]
        assert [o["blocked"] for o in loaded] == ["", "已入库"]
        a.bad(a.post("/api/intake/commit", payload), "已经收货")
        a.must(a.post("/api/ledger/undo", {"id": record["id"]}))
        assert not a.must(a.post(PATH, dict(text=HEADER + LINE)))["items"][0]["blocked"]


def test_copy_page_refund_and_large_pack():
    page = "订单编号：9000000000000000001\n甲店\n订单详情\n交易成功\n贴片电阻 0603 10k（100个）\n¥ 0.96 × 100\n实付款 ¥ 96"
    with TempData() as root:
        a = Api(root)
        rows = a.must(a.post(PATH, dict(text=page)))["items"]
        item = preview(a, rows)[0]
        assert item["qty"] == "10000" and item["needsQtyReview"] and not item["stock"]
        rows = a.must(a.post(PATH, dict(text=page + "退款成功")))["items"]
        assert rows[0]["state"] == "refund"
        blocked = preview(a, rows)[0]
        assert not blocked["stock"]
        a.bad(a.post("/api/intake/commit", dict(source="orders", items=[blocked])), "不允许入库")
        assert not workspace.read(root).get("receipts")


def test_taobao_table_status_and_validation():
    with TempData() as root:
        a = Api(root)
        lines = [LINE.replace("交易成功", status).replace("0001", f"000{i}")
                 for i, status in enumerate(("待付款", "交易关闭", "待收货", "", "已签收"))]
        lines.append(LINE.replace("0001", "0005").replace("100\t\t", "100\t退款成功\t"))
        rows = a.must(a.post(PATH, dict(text=HEADER + "".join(lines))))["items"]
        assert [o["state"] for o in rows] == ["unpaid", "closed", "active", "active", "active", "refund"]
        items = preview(a, rows)
        assert [o["stock"] for o in items] == [False, False, False, False, True, False]
        for bad_qty in ("0", "1.5", "", "-5"):
            a.bad(a.post("/api/intake/commit", dict(source="orders", items=[dict(items[4], qty=bad_qty)])), "实收数量")
        missing = a.must(a.post(PATH, dict(text=HEADER + LINE.replace("\t2\t", "\t\t"))))["items"]
        row = preview(a, missing)[0]
        assert row["needsQtyReview"] and row["qty"] == "" and not row["stock"]
        a.bad(a.post(PATH, dict(text="没有订单")), "订单号")
        a.bad(a.post(PATH, dict(text=HEADER + "100000000")), "商品名称")


def test_taobao_excel_numeric_order_id_guard():
    with TempData() as root:
        a = Api(root)
        book = Workbook()
        book.active.append(HEADER.strip().split("\t"))
        book.active.append(LINE.strip().split("\t"))
        for numeric in (False, True):
            if numeric:
                book.active["A2"] = 9000000000000000001
            buf = BytesIO()
            book.save(buf)
            response = a.post(PATH, files={"明细.xlsx": buf.getvalue()})
            if numeric:
                a.bad(response, "文本")
            else:
                assert a.must(response)["items"][0]["orderId"] == "9000000000000000001"
        book.close()


def test_client_orders_and_legacy_receipt_ids():
    with TempData() as root:
        a = Api(root)
        order = dict(title="贴片电阻 0603 10k", lineNo=1, qty="5", orderId="100000011", status="交易成功")
        legacy = order_import.receipt_id(order, legacy=True)
        workspace.save(root, {"receipts": {legacy: "10k"}})
        with patch.object(taobao, "read_orders", return_value={"ok": True, "items": [order]}):
            assert a.must(a.post(PATH))["items"][0]["blocked"] == "已入库"
        with patch.object(taobao, "read_orders", return_value={"ok": False, "error": "客户端未登录"}):
            a.bad(a.post(PATH), "客户端未登录")


def test_order_ai_minimal_fields():
    order = dict(title="贴片电阻", shop="示例店铺", price="12.82", orderId="9000000000000000001", qty="5")
    with patch.object(order_ai.llm, "Client") as client:
        client.return_value.chat.return_value = '[{"i":0,"stock":true,"qty":1000}]'
        result = order_ai.classify([order], {"enabled": True})
        prompt = client.return_value.chat.call_args.args[0]
        assert order["title"] in prompt
        assert not any(order[key] in prompt for key in ("shop", "price", "orderId"))
        assert result["results"][0]["qty"] == "5"
