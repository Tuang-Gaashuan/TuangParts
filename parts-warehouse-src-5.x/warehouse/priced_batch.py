"""从一份采购清单独立核对可计价的料号。保留全部待核项，不改原需求或个人持券。"""
import hashlib
import io
import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from warehouse import checkout, deals, estimate, studio, transaction, workspace, withdraw_match
from warehouse.util import units


def _cart(root, version):
    data = workspace.read(root)
    if type(version) is not int or data.get("cart_version", 0) != version:
        raise ValueError("采购清单已变化，请重新核价")
    cart = workspace.cart_rows(data)
    if not cart:
        raise ValueError("请先将需要的器件加入采购清单")
    if not all(isinstance(row, dict) for row in cart):
        raise ValueError("采购清单行格式不正确，请重新读取")
    return cart


def _code(row):
    return str(row.get("code") or "").strip().upper()


def _check_groups(base, cart):
    # 先按原行收集错误。同码如果只算合法的几行，会低估数量甚至选错价格档。
    codes = list(dict.fromkeys(_code(r) for r in cart if checkout.CODE.fullmatch(_code(r))))
    if len(codes) > checkout.LIMIT:
        raise ValueError("单批最多核对 100 种编码，请按实际订单分批")
    problems = {}
    parts = studio._details(base, codes) if codes else {}
    for row in cart:
        code = _code(row)
        if not checkout.CODE.fullmatch(code):
            problems[code] = "缺少已确认的立创编码" if not code else "立创编码格式不正确"
            continue
        try:
            units(row.get("qty"))
        except ValueError as exc:
            problems[code] = str(exc)
            continue
        part = parts.get(code)
        if not part:
            problems[code] = "未在已挂载商品库匹配"
            continue
        model = row.get("confirmedModel")
        if model:
            if withdraw_match._norm_name(model) != withdraw_match._norm_name(part.get("model")):
                problems[code] = "已选型号与当前编码不符，请重新匹配"
        elif row.get("name"):
            fit = studio.check_part(row, part)
            if "型号不同" in fit["note"]:
                problems[code] = "型号不同，请先确认选用此料号"
    pending = [r for r in cart if _code(r) not in problems]
    if pending:
        parts = estimate.bom_prices(base, pending, parts)
        check = estimate.estimate(pending, parts, [], stale=True)
        for issue in check["issues"]:
            problems[issue["code"]] = issue["error"]
    selected, excluded = [], []
    for index, row in enumerate(cart, 1):
        code = _code(row)
        if code in problems:
            excluded.append(dict(line=index, name=row.get("name") or "", code=code,
                                 qty=row.get("qty"), error=problems[code]))
        else:
            selected.append(row)
    return selected, excluded, parts


def _price(root, base, version, cart):
    items, excluded, parts = _check_groups(base, cart)
    quote = simulation = None
    if items:
        snap = deals.snapshot(root)
        coupons = deals.context(snap, deals.prefs(root), [])
        quote = estimate.estimate(items, parts, coupons, snap["stale"])
        if not quote["complete"]:
            raise ValueError("已核清单未通过完整性校验，请重新核价")
        # 只假设领到当前相关、无需额外资格的公开券。在独立副本中试算。
        relevant = {x["key"] for x in quote["opportunities"] if x["mark"] == "public"}
        if relevant and not snap["stale"]:
            trial = [dict(c, mark="held") if c["key"] in relevant and c["eligible"]
                     and not c["condition"] and c["mark"] == "public" else c for c in coupons]
            simulation = estimate.estimate(items, parts, trial)
    return dict(version=version, rowCount=len(cart), selectedRows=len(items), excluded=excluded,
                quote=quote, simulation=simulation)


def _workbook(lines):
    """TuangParts 基础需求表。只写清单原料的最低实购量，不接受工作台凑券方案。"""
    expected = []
    for row in lines:
        code, qty = row["code"], row["actual"]
        if (not checkout.CODE.fullmatch(code) or type(qty) is not int or
                qty != ((max(row["minimum"], row["requested"]) + row["multiple"] - 1)
                        // row["multiple"]) * row["multiple"] or row["amountCents"] <= 0):
            raise ValueError("基础实购量或行价需要重新核对")
        expected.append((code, qty))
    return quantity_workbook(expected, "基础实购量")


def quantity_workbook(expected, title):
    """写入后重新打开，确保每行仍是相同的编码和数量，没有表头和其他字段。"""
    import openpyxl
    if not expected or len(dict(expected)) != len(expected):
        raise ValueError("清单为空或存在重复编码")
    if len(expected) > checkout.LIMIT or any(
            not checkout.CODE.fullmatch(code) or type(qty) is not int or not 1 <= qty <= 10000000
            for code, qty in expected):
        raise ValueError("请核对本批编码和实购量，单批最多 100 行")
    stream = io.BytesIO()
    book = openpyxl.Workbook()
    book.active.title = title
    for pair in expected:
        book.active.append(pair)
    book.save(stream)
    book.close()
    check = openpyxl.load_workbook(stream, read_only=True, keep_links=False)
    try:
        if len(check.sheetnames) != 1 or list(check.active.values) != expected:
            raise ValueError("导出内容与已核明细不一致，请重新核价")
    finally:
        check.close()
    return stream.getvalue()


def save_workbook(root, label, content, count):
    root = Path(root).resolve()
    path = root / "采购清单" / f"{label}-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.xlsx"
    if not path.resolve().is_relative_to(root):
        raise ValueError("请核对采购清单目录")
    transaction.replace(path, content)
    digest = hashlib.sha256(content).hexdigest()
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("导出文件校验失败，请重试")
    return dict(path=str(path), count=count, sha256=digest)


def run(root, current_base, request, *, export=False):
    """耗时的本地报价放在锁外。导出重新取价并核对原仓库、明细、版本和来源。"""
    root = Path(root).resolve()
    if not isinstance(request, dict) or set(request) - ({"version", "digest"} if export else {"version"}):
        raise ValueError("只接受当前清单版本和预览标识")
    version = request.get("version")
    with transaction.local(root):
        cart = _cart(root, version)
    base = current_base()
    source = studio.identity(base)
    plan = _price(root, base, version, cart)
    bound = json.dumps([str(root), source, cart, plan], sort_keys=True, ensure_ascii=False, allow_nan=False)
    plan["digest"] = hashlib.sha256(bound.encode()).hexdigest()
    if export:
        if request.get("digest") != plan["digest"]:
            raise ValueError("清单、仓库、报价或券已变化，请重新核价")
        if not plan["quote"]:
            raise ValueError("没有可导出的已核项")
        content = _workbook(plan["quote"]["lines"])
    with transaction.local(root):
        if _cart(root, version) != cart or studio.identity(current_base()) != source:
            raise ValueError("清单或报价来源已变化，请重新核价")
        if not export:
            return dict(plan=plan)
        return save_workbook(root, "已核基础量", content, len(plan["quote"]["lines"]))
