"""独立复核采购方案。导出时重读同一份输入，只保存选中批次的编码和数量。"""
import hashlib
import json
from pathlib import Path
import re

from warehouse import checkout, deals, priced_batch, purchase_sheet, sheet_review, transaction


def _selection(form, export):
    allowed = {"sheetName", "excludedIds"}
    if export:
        allowed.update({"batchName", "digest"})
    if set(form) - allowed:
        raise ValueError("只接受原表、方案和券号选择")
    name = form.get("sheetName", "")
    raw = form.get("excludedIds", "[]")
    if not isinstance(raw, str) or len(raw) > 16000:
        raise ValueError("请重新选择本表的券号")
    try:
        ids = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("请重新选择本表的券号") from None
    if (not isinstance(ids, list) or len(ids) > 500 or
            any(not isinstance(i, str) or not i or deals.coupon_id(i) != i for i in ids) or
            len(set(ids)) != len(ids)):
        raise ValueError("请选择不重复的活动编号")
    if (ids or export) and not name:
        raise ValueError("请先选择一份采购方案")
    return name, ids


def _review(sheet, root, snap, coupons, file_hash, ids):
    available = {deals.coupon_id(r.get("couponId")) for r in sheet["rows"] if r["kind"] == "mall"}
    if set(ids) - available:
        raise ValueError("该券号不属于所选方案，请重新读取")
    plan = sheet_review.review(sheet, coupons, stale=snap["stale"], excluded_ids=ids)
    # 同文件名、不同方案或仓库也不能混用复核结果。报价变化时不能沿用旧预览。
    bound = [str(root), file_hash, snap["fetchedAt"], snap["stale"], plan]
    data = json.dumps(bound, sort_keys=True, allow_nan=False, ensure_ascii=False)
    plan["digest"] = hashlib.sha256(data.encode()).hexdigest()
    return plan


def _export(root, plan, batch):
    if plan.get("blockedIds"):
        raise ValueError("还有未能回退的券，请先核对无券价格和数量")
    rows = [r for r in plan["rows"] if r["kind"] == "mall" and r["batch"] == batch]
    if not rows:
        raise ValueError("请选择本表的商城批次")
    current = next((b for b in plan["quote"]["batches"] if b["name"] == batch), None)
    if not current or not current["complete"]:
        raise ValueError("本批存在编码、价格或库存数量异常，请先核对明细")
    pairs = []
    for r in rows:
        code, qty = r["code"], r["actual"]
        if (not checkout.CODE.fullmatch(code or "") or type(qty) is not int or qty < max(1, r["requested"]) or
                not r["amountCents"] or not r.get("minimum") or not r.get("multiple") or
                qty < r["minimum"] or qty % r["multiple"] or
                r["stock"] is None or qty > r["stock"] or r.get("issues")):
            raise ValueError(f"请先核实第 {r['line']} 行的编码、起订、库存和实购金额")
        pairs.append((code, qty))
    content = priced_batch.quantity_workbook(pairs, "本批拟购量")
    # 文件名前缀仅用于辨认方案和批次，不接受客户端给出的路径。
    label = re.sub(r"[^\w-]", "", plan["name"])[:20] + "-" + re.sub(r"[^\w-]", "", batch)[:24]
    return priced_batch.save_workbook(root, "拟购量-" + label, content, len(pairs))


def run(root, raw, filename, form, *, export=False):
    root = Path(root).resolve()
    name, ids = _selection(form, export)
    sheets = purchase_sheet.parse(raw, filename)
    if name:
        sheets = [s for s in sheets if s["name"] == name]
        if len(sheets) != 1:
            raise ValueError("找不到唯一的采购方案，请重新选择文件")
    file_hash = hashlib.sha256(raw).hexdigest()

    def compute():
        snap = deals.snapshot(root)
        coupons = deals.context(snap, deals.prefs(root), [])
        plans = [_review(s, root, snap, coupons, file_hash, ids) for s in sheets]
        return dict(sheets=plans, stale=snap["stale"], fetchedAt=snap["fetchedAt"])

    if not export:
        return compute()
    with transaction.local(root):
        plan, = compute()["sheets"]
        if form.get("digest") != plan["digest"]:
            raise ValueError("原文件、仓库或用券情况已变，请重新复核")
        return _export(root, plan, form.get("batchName"))
