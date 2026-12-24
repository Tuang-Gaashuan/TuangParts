"""BOMWorkflow 商城核价。仅显式请求会联网，按原 C 编码和目录来源缓存。"""
from collections import OrderedDict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import time

from warehouse import checkout, transaction
from warehouse.util import units

TTL = 24 * 3600
LIMIT = 2000
BATCH = 10
_LOCK = threading.RLock()
# 仅在临时目录不可写时，CLI 才需依赖进程内的副本。仓库之间不共享报价。
_MEMORY = OrderedDict()
_STATUSES = {"quoted", "short_stock", "unverified", "not_found"}


def source_key(root, identity):
    return hashlib.sha256(json.dumps([str(Path(root).resolve()), identity]).encode()).hexdigest()


def _path(cache_dir):
    if cache_dir is None:
        return Path(tempfile.gettempdir()) / "tuangparts_live_quotes_cache.json"
    return Path(cache_dir) / "live_quotes_cache.json"


def _load(path):
    try:
        if path.is_symlink() or path.stat().st_size > 32 * 1024 * 1024:
            return {}
        raw = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(raw, dict):
        return {}
    now = time.time()
    return {k: v for k, v in raw.items() if isinstance(v, dict) and isinstance(v.get("row"), dict)
            and type(v.get("ts")) in (int, float) and 0 <= now - v["ts"] <= TTL}


def _usable(code, row):
    return (isinstance(row, dict) and row.get("code") == code and not row.get("error")
            and row.get("currency", "CNY") == "CNY" and isinstance(row.get("status"), str)
            and row["status"] in _STATUSES and (row["status"] == "not_found"
            or isinstance(row.get("model"), str) and bool(row["model"].strip())))


def read(identity, cache_dir, codes=None):
    """未查询、失效及传输失败与商城明确未命中分开处理。"""
    with _LOCK:
        path = _path(cache_dir)
        entries = _load(path)
        if cache_dir is None:
            entries.update({k: v for k, v in _MEMORY.items() if 0 <= time.time() - v["ts"] <= TTL})
    prefix = identity + "|"
    result = {}
    for key, entry in entries.items():
        if not key.startswith(prefix):
            continue
        code = key[len(prefix):]
        if ((codes is None or code in codes) and checkout.CODE.fullmatch(code)
                and _usable(code, entry["row"])):
            result[code] = dict(entry["row"], _quoteTime=entry["ts"])
    return result


def _write(identity, cache_dir, rows, ts):
    path = _path(cache_dir)
    updates = {}
    for code, row in rows.items():
        clean = dict(row)
        # 搜索 URL 会包含同批的其他编码。仅保留与这一行相关的报价和时间。
        clean.pop("_quoteTime", None)
        for field in ("search", "detail"):
            clean.pop(field, None)
        updates[identity + "|" + code] = {"ts": ts, "row": clean}
    with _LOCK:
        # 网络等待期间不持锁。完成后重读其他批次刚写入的记录。
        entries = _load(path)
        for key, entry in updates.items():
            if key not in entries or entries[key]["ts"] <= ts:
                entries[key] = entry
        if len(entries) > LIMIT:
            entries = dict(sorted(entries.items(), key=lambda item: -item[1]["ts"])[:LIMIT])
        try:
            if path.is_symlink() or path.parent.is_symlink():
                raise OSError
            data = json.dumps(entries, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
            transaction.replace(path, data)
            if cache_dir is None:
                for key in updates:
                    _MEMORY.pop(key, None)
        except (OSError, ValueError, TypeError, RecursionError):
            if cache_dir is None:
                _MEMORY.update(updates)
                while len(_MEMORY) > LIMIT:
                    _MEMORY.popitem(last=False)
            return False
    return True


def fetch(provider, items, *, identity, cache_dir, force=False):
    requested = {}
    for row in items:
        code = str(row.get("code") or "").strip().upper()
        if checkout.CODE.fullmatch(code):
            requested[code] = units(row.get("qty"))
    result = {} if force else read(identity, cache_dir, requested)
    missing = [{"code": c, "quantity": q} for c, q in requested.items() if c not in result]
    notes = []
    for i in range(0, len(missing), BATCH):
        batch = missing[i:i + BATCH]
        ts = time.time()
        rows, warning = provider.live_quotes(batch)
        valid = {}
        for item in batch:
            code = item["code"]
            row = rows.get(code)
            if (_usable(code, row)
                    and _integer(row.get("requestedQuantity", item["quantity"])) == item["quantity"]):
                valid[code] = row
        if valid:
            if not _write(identity, cache_dir, valid, ts):
                notes.append("报价缓存写入失败，请检查仓库目录权限后重试")
            result.update({k: dict(v, _quoteTime=ts) for k, v in valid.items()})
        if warning:
            notes.append(warning)
        elif len(valid) != len(batch):
            notes.append(f"本批有 {len(batch) - len(valid)} 项未收到有效回复，可稍后重试")
        if notes:
            break
    return result, "；".join(notes)


def batch(root, provider, payload):
    """对单批进行显式查询。客户端可在两次请求之间停止，已完成的批次可复用。"""
    identity = provider.identity()
    if not isinstance(payload, dict) or payload.get("quoteSource") != source_key(root, identity):
        raise ValueError("仓库或工作台已切换，请重新分析后核价")
    rows = payload.get("items")
    if not isinstance(rows, list) or not 1 <= len(rows) <= BATCH:
        raise ValueError(f"每批请提交 1 至 {BATCH} 个不同的 C 编码")
    requested = {}
    for row in rows:
        code = str(row.get("code") or "").strip().upper() if isinstance(row, dict) else ""
        if not checkout.CODE.fullmatch(code) or code in requested:
            raise ValueError("请核对立创编码，单批内不能重复")
        qty = units(row.get("qty"))
        if qty > 10_000_000:
            raise ValueError("核价数量超过单项上限")
        requested[code] = qty
    directory = Path(root) / ".market"
    prior = {} if payload.get("force") is True else read(identity, directory, requested)
    pending = [{"code": code, "qty": qty} for code, qty in requested.items() if code not in prior]
    result, warning = fetch(provider, pending, cache_dir=directory, identity=identity, force=True)
    return dict(queried=len(pending), returned=len(prior) + len(result), warning=warning,
                stop=bool(warning), cached=len(prior))


def iso_time(row):
    value = row.get("_quoteTime")
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds") if value else ""


def _integer(value):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 12:
        return int(value)
    return None


def _warning(row):
    notes = row.get("warnings")
    if isinstance(notes, list):
        return "，".join(n.strip() for n in notes if isinstance(n, str) and n.strip())[:180]
    return ""


def _tiers(row, discounted, minimum=None):
    raw = row.get("tiers")
    if isinstance(raw, list) and raw:
        tiers = []
        for t in raw:
            if not isinstance(t, dict):
                raise ValueError
            start = _integer(t.get("start", t.get("ladder")))
            end = _integer(t.get("end"))
            unit = t.get("estimatedUnitPrice") if discounted else t.get("unitPrice", t.get("priceAfterDiscount"))
            if not start or (t.get("end") is not None and (not end or end < start)):
                raise ValueError
            d = Decimal(str(unit))
            if not d.is_finite() or not 0 < d <= 10_000_000:
                raise ValueError
            tiers.append(dict(ladder=start, end=end, priceAfterDiscount=str(d)))
        tiers.sort(key=lambda t: t["ladder"])
        for prev, cur in zip(tiers, tiers[1:]):
            if (prev["ladder"] == cur["ladder"]
                    or prev["end"] is not None and prev["end"] >= cur["ladder"]):
                raise ValueError
        return tiers
    # PartsStudio 2.8.0 实时核价返回扁平起购单价（pricingBasis="minimum"），不再附带 tiers 数组。
    if row.get("pricingBasis") == "minimum" and type(minimum) is int and minimum > 0:
        unit = row.get("estimatedUnitPrice") if discounted else row.get("unitPrice")
        if unit is None or isinstance(unit, bool):
            raise ValueError
        d = Decimal(str(unit))
        if not d.is_finite() or not 0 < d <= 10_000_000:
            raise ValueError
        return [dict(ladder=minimum, end=None, priceAfterDiscount=str(d))]
    raise ValueError


def _subtotal(tiers, actual):
    active = next((t for t in reversed(tiers) if t["ladder"] <= actual), None)
    if active is None or active["end"] is not None and actual > active["end"]:
        raise ValueError
    unit = Decimal(active["priceAfterDiscount"])
    return unit, int((unit * actual * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def verified_line(row, qty):
    """按这次需求重算实购和阶梯。只认同币种、同数量对应的行额，不回推跨档单价。"""
    if not isinstance(row, dict) or type(qty) is not int or not 0 < qty <= 10_000_000:
        return dict(kind="quote_error", note="请核对报价和需求数量")
    status = row.get("status")
    if status == "not_found":
        return dict(kind="not_found", note=_warning(row) or "本次未精确命中，请保留原编码另行核对")
    if (status not in ("quoted", "short_stock", "unverified") or row.get("error")
            or row.get("currency", "CNY") != "CNY" or not isinstance(row.get("model"), str)
            or not row["model"].strip()):
        return dict(kind="quote_error", note="未收到可核对的人民币商品资料，可重试")
    mult = _integer(row.get("quantityMultiple", row.get("splitRatio")))
    # v1 的 minimumQuantity 可以明确为空。仅兼容早期只返回采购倍数的适配器。
    minimum = _integer(row.get("minimumQuantity", row.get("minBuy", row.get("minPurchaseQuantity", mult))))
    stock = _integer(row.get("stock"))
    if not minimum or not mult or row.get("minimumQuantityKnown") is False:
        return dict(kind="unverified", note=_warning(row) or "起购量或采购倍数未核实")
    actual = ((max(qty, minimum) + mult - 1) // mult) * mult
    if max(mult, minimum) >= 500 and qty < max(50, max(mult, minimum) // 5):
        return dict(kind="reel_moq", note=f"需求 {qty} 件，至少要买 {actual} 件，建议核对剪带或散料")
    if stock is None or status == "unverified" or actual > 10_000_000:
        return dict(kind="unverified", note=_warning(row) or "库存、实购数量或对应阶梯价未核实")
    original = _integer(row.get("requestedQuantity"))
    reported = _integer(row.get("actualQuantity", row.get("plannedQuantity", row.get("quantity"))))
    if ("requestedQuantity" in row and not original) or ("actualQuantity" in row and not reported) or (original is not None
            and reported != ((max(original, minimum) + mult - 1) // mult) * mult):
        return dict(kind="unverified", note="商城返回的实购量与起购规则不一致，请复核")
    if original is None and reported is not None and reported != actual:
        return dict(kind="unverified", note="报价实购量与需求不一致，请重新核价")
    # 按商城无附加资格的折后券前金额过券门槛。PLUS、学生等专属价格不能默认套用。
    conditions = row.get("discountConditions") or {}
    no_special = isinstance(conditions, dict) and not any(conditions.get(k) for k in ("plus", "student", "promotion"))
    flat_minimum = row.get("pricingBasis") == "minimum" and not row.get("tiers")
    if flat_minimum:
        discounted = (no_special and bool(_integer(row.get("estimatedAmountCents")))
                      and row.get("estimatedUnitPrice") is not None
                      and not isinstance(row.get("estimatedUnitPrice"), bool))
    else:
        discounted = (no_special and bool(_integer(row.get("estimatedAmountCents")))
                      and isinstance(row.get("tiers"), list)
                      and all(isinstance(t, dict) and t.get("estimatedUnitPrice") is not None for t in row["tiers"]))
    amount = _integer(row.get("estimatedAmountCents" if discounted else "amountCents"))
    try:
        tiers = _tiers(row, discounted, minimum=minimum)
        unit, cents = _subtotal(tiers, actual)
        # 改变套数后也要先核验旧档的实购小计，不能让错误报价跨档生效。
        if not amount or cents <= 0 or (reported and _subtotal(tiers, reported)[1] != amount):
            raise ValueError
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        return dict(kind="unverified", note="当前实购数量没有可核实的阶梯价或小计，请重新核价")
    # PartsStudio 2.8.0 的 edaStockNumber 为国内现货分包数，stock 为商城总可售（含合作/订货库存）。
    # edaStockNumber == 0 时导入立创 BOM 会自动转订货商品并导致同批优惠券全部失效。
    eda_stock = _integer(row.get("edaStockNumber")) if "edaStockNumber" in row else None
    if eda_stock == 0 and stock >= actual:
        return dict(kind="short_stock", stock=0, shortage=actual, cost=cents,
                    note=f"立创国内现货为 0（商城仅 {stock} 件订货/合作库存，导 BOM 会转订货并致优惠券失效），请换现货料号或外部补采")
    if stock < actual or (status == "short_stock" and original in (None, qty)):
        return dict(kind="short_stock", stock=stock, shortage=max(0, actual - stock), cost=cents,
                    note=f"按起购量需 {actual} 件，可售 {stock} 件，请核对交期或另行补采")
    return dict(actual=actual, minimum=minimum, multiple=mult, unitCny=float(unit),
                amountCents=cents, tiers=tiers, stock=stock, quotedAt=iso_time(row))
