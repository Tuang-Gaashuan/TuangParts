"""淘宝已买订单的离线读取、去重和实收校验。只保留物料相关列。"""
import hashlib
import json
import re

from warehouse import parse, taobao, transaction, workspace
from warehouse.util import cell, units


COLUMNS = {
    "orderId": ("订单号", "订单编号", "主订单编号", "主订单号", "淘宝订单号", "订单id", "orderid"),
    "title": ("商品标题", "宝贝标题", "宝贝名称", "商品名称", "商品信息", "商品", "标题", "title"),
    "buy_qty": ("购买数量", "商品数量", "购买件数", "宝贝数量", "数量", "件数", "qty", "quantity"),
    "pack": ("每件数量", "每包数量", "包装数量", "pack"),
    "sku": ("商品属性", "宝贝属性", "商品规格", "规格", "sku", "sku信息"),
    "status": ("订单状态", "交易状态", "状态", "status"),
    "refund": ("退款状态", "售后状态"),
    "shop": ("店铺", "店铺名", "店铺名称", "卖家昵称", "shop"),
    "date": ("下单时间", "订单创建时间", "创建时间", "付款时间", "日期", "date"),
}
MAX_LINES = 500


def _table(rows):
    for index, header in enumerate(rows[:20]):
        cells = [cell(x).replace(" ", "").lower() for x in header]
        mapping = {field: next((cells.index(x) for x in aliases if x in cells), -1)
                   for field, aliases in COLUMNS.items()}
        if all(mapping[key] >= 0 for key in ("orderId", "title", "buy_qty")):
            break
    else:
        raise ValueError("请提供含「订单号、商品名称、购买数量」三列的明细表，或粘贴带订单号和单价 × 件数的已买记录。")
    items = []
    for number, row in enumerate(rows[index + 1:], index + 2):
        if not any(cell(x) for x in row):
            continue
        # 长数字经 Excel 转为数字后尾号可能丢失，不能用它判断是否已入库。
        raw_id = row[mapping["orderId"]] if mapping["orderId"] < len(row) else ""
        order_id = cell(raw_id).strip("'")
        if not re.fullmatch(r"[0-9]{6,32}", order_id) or (not isinstance(raw_id, str) and len(order_id) > 15):
            raise ValueError(f"第 {number} 行需要完整订单号，请从原记录复制并将订单号列保存为文本。")
        item = {field: cell(row[col]) for field, col in mapping.items() if 0 <= col < len(row)}
        if not item.get("title"):
            raise ValueError(f"第 {number} 行缺少商品名称。")
        refund = item.pop("refund", "")
        if taobao.order_state(refund) == "refund":
            item["status"] = refund
        name = display_title(item)
        qty = item.get("buy_qty", "")
        buy = units(qty, f"第 {number} 行购买数量") if qty else None
        pack = units(item["pack"], f"第 {number} 行每件数量") if item.get("pack") else taobao.pack_size(name)
        total = buy * pack if buy else 0
        item.update(orderId=order_id, buy_qty=buy, pack=pack, qty=str(total) if total else "",
                    needsQtyReview=not total or total > 9999, date=item.get("date", "")[:10])
        items.append(item)
    return items


def read_file(data, filename):
    if filename.lower().endswith((".xlsx", ".xls")):
        return _table(parse._read_excel_rows(data, filename))
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("gb18030")
        except UnicodeDecodeError as exc:
            raise ValueError("无法读取文本，请另存为 UTF-8 的 CSV 或 TXT。") from exc
    return read_text(text)


def read_text(text):
    if not text.strip():
        raise ValueError("请先粘贴淘宝已买记录或表格。")
    if taobao.ORDER_SPLIT_RE.search(text):
        items = taobao.parse_orders(text)
        if not items:
            raise ValueError("没有识别到商品，请一并复制订单号、商品名称、单价和购买件数，或改用表格。")
        return items
    return _table(parse._read_excel_rows(text.strip().encode("utf-8"), "orders.tsv"))


def display_title(order):
    return " ".join(filter(None, (cell(order.get("title")), cell(order.get("sku")))))


def receipt_id(order, legacy=False):
    """保留旧版收货编号的查询能力。新编号不受文件排序、名称修正、包装调整的影响。"""
    if not order.get("orderId"):
        return ""
    if legacy:
        material = [str(order.get(k) or "") for k in ("orderId", "lineNo", "title", "sku")]
    else:
        material = [cell(order["orderId"]), "", re.sub(r"\s+", "", display_title(order)), ""]
    return "taobao-" + hashlib.sha256(json.dumps(material, ensure_ascii=False).encode()).hexdigest()


def annotate(root, orders):
    if not isinstance(orders, list) or not orders:
        raise ValueError("没有可读取的淘宝订单行。")
    if len(orders) > MAX_LINES:
        raise ValueError(f"每次最多识别 {MAX_LINES} 行商品，请分批导入。")
    with transaction.writer(root):
        receipts = workspace.read(root).get("receipts", {})
    seen = set()
    for order in orders:
        if not isinstance(order, dict) or not cell(order.get("title")):
            raise ValueError("订单明细缺少商品名称，请检查原始记录。")
        key = receipt_id(order)
        status = cell(order.get("status"))
        state = taobao.order_state(status)
        if state == "active" and order.get("state") in ("closed", "refund", "unpaid"):
            state = order["state"]
        reason = ""
        if not key:
            reason = "缺少订单号"
        elif key in receipts or receipt_id(order, legacy=True) in receipts:
            reason = "已入库"
        elif state != "active":
            reason = {"closed": "交易关闭", "refund": "退款或退货", "unpaid": "未付款"}[state]
        elif key in seen:
            reason = "本批重复"
        else:
            seen.add(key)
        order.update(receipt_id=key, blocked=reason, state=state, received=status in taobao.RECEIVED,
                     duplicate=reason in ("已入库", "本批重复"))
    return orders


def validate(items):
    for item in items:
        order = item.get("order") or {}
        if not order.get("orderId") or receipt_id(order) != item.get("receipt_id"):
            raise ValueError("订单缺少明细编号或来源已变更，请重新读取")
        if item.get("blocked") or order.get("state") != "active" or taobao.order_state(order.get("status")) != "active":
            raise ValueError("订单状态不允许入库，请重新读取并核对。")
        if not cell(item.get("name")):
            raise ValueError("请补齐所选商品的名称。")
        units(item.get("qty"), "订单实收数量")
