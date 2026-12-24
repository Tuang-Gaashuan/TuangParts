"""用户手选的历史券包清单。只提取可核实的普通品牌券，不从旧表推断现在仍持有。"""
import csv
from datetime import date
import io
import re
import time

from warehouse import cart_snapshot, deals

MAX_BYTES = 2 * 1024 * 1024
LIMIT = 5000
REQUIRED = {"活动编号", "券名", "类别", "门槛元", "面额元", "持有张数"}
INVALID = "请使用包含活动编号、券名、类别、门槛元、面额元和持有张数的券包 CSV"
FORMAT = "tuangparts-voucher-list-v1"


def _decode(raw):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("请使用 2 MB 以内的券包 CSV")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeError:
            continue
    raise ValueError("请将券包表另存为 UTF-8 CSV 后重试")


def _cents(raw):
    if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", raw):
        raise ValueError
    return deals.cents(raw)


def parse(raw):
    """旧表内可能附有个人备注、项目和来源。返回的预览不携带这些列。"""
    reader = csv.reader(io.StringIO(_decode(raw), newline=""), strict=True)
    cards = []
    count = 0
    try:
        header = [v.strip() for v in next(reader)]
        if not REQUIRED <= set(header) or len(set(header)) != len(header):
            raise ValueError(INVALID)
        for fields in reader:
            if not any(v.strip() for v in fields):
                continue
            count += 1
            if count > LIMIT:
                raise ValueError("券包表最多支持 5000 行")
            if len(fields) != len(header):
                raise ValueError(f"券包表第 {reader.line_num} 行列数与表头不一致")
            row = dict(zip(header, (v.strip() for v in fields)))
            if row["类别"] != "品牌商品" or not re.fullmatch(r"[1-9][0-9]{0,5}", row["持有张数"]):
                continue
            if not re.fullmatch("[0-9]{1,24}", row["活动编号"]):
                continue
            try:
                amount = _cents(row["面额元"])
                threshold = _cents(row["门槛元"])
                expiry = row.get("公开资料截止日", "")
                if expiry:
                    date.fromisoformat(expiry)
            except ValueError:
                continue
            if not amount or not 1 <= len(row["券名"]) <= 120 or len(row.get("品牌或渠道","")) > 130:
                continue
            cards.append(dict(id=row["活动编号"], name=row["券名"], brand=row.get("品牌或渠道",""),
                              amount=amount, threshold=threshold, expiry=expiry,
                              newcomer=row.get("新人限制", "否") != "否"))
    except (csv.Error, StopIteration):
        raise ValueError(INVALID) from None
    if not cards:
        raise ValueError("未找到含活动编号、有效金额和持有张数的品牌商品券")
    return dict(format=FORMAT, source="archive", capturedAt=time.time_ns()//1_000_000,
                total=count, rows=cards)


def _valid(card):
    if not isinstance(card,dict) or set(card) != {"id","name","brand","amount","threshold","expiry","newcomer"}:
        return False
    return (all(isinstance(card[k],str) and len(card[k]) <= n and
                not re.search(r"[\x00-\x1f\ud800-\udfff]",card[k])
                for k,n in (("id",24),("name",120),("brand",130),("expiry",10))) and
            bool(re.fullmatch("[0-9]{1,24}",card["id"])) and bool(card["name"].strip()) and
            type(card["amount"]) is int and 0 < card["amount"] <= 10**9 and
            type(card["threshold"]) is int and 0 <= card["threshold"] <= 10**9 and
            type(card["newcomer"]) is bool)


def compare(data, snap, prefs):
    """每次确认都重新关联有效活动，不能按旧券名猜券号，也不恢复已用或忽略的券。"""
    if (set(data) != {"format","source","capturedAt","total","rows"} or data["format"] != FORMAT
            or data["source"] != "archive" or not isinstance(data["rows"],list)
            or type(data["total"]) is not int or not 1 <= len(data["rows"]) <= data["total"] <= LIMIT
            or not all(_valid(card) for card in data["rows"])):
        raise ValueError(INVALID)
    if type(data["capturedAt"]) is not int or not -5000 <= time.time_ns()//1_000_000-data["capturedAt"] <= cart_snapshot.MAX_AGE:
        raise ValueError("券包预览已过期，请重新选择 CSV")
    by_id = {}
    for c in snap["coupons"]:
        by_id.setdefault(c["id"], []).append(c)
    seen, conflicts = {}, set()
    for card in data["rows"]:
        if seen.setdefault(card["id"],card) != card:
            conflicts.add(card["id"])
    rows, unmatched = [], []
    for ident, card in seen.items():
        options = by_id.get(ident, [])
        c = options[0] if len(options) == 1 else None
        reason = ""
        if ident in conflicts:
            reason = "同一活动有冲突记录"
        elif not c:
            reason = "未找到唯一有效活动"
        elif (c["name"] != card["name"] or c["threshold"] != card["threshold"]
              or c["amount"] != card["amount"] or card["brand"] and not deals.same_brand(c["brand"],card["brand"])
              or card["expiry"] and c["end"][:10] != card["expiry"]):
            reason = "券面或有效期与当前活动不符"
        elif c["blocked"]:
            reason = c["blocked"]
        elif card["newcomer"] and "新人" not in c["condition"]:
            reason = "新人条件与当前活动不符"
        elif prefs["marks"].get(c["key"]) in ("used","ignore"):
            reason = "已使用或已忽略，保持原状"
        if reason:
            unmatched.append(dict(name="活动 "+ident,reason=reason))
            continue
        rows.append(dict(key=c["key"], id=ident, name=c["name"], brand=c["brand"], amount=c["amount"],
                         threshold=c["threshold"], current=prefs["marks"].get(c["key"],"public"),
                         status="held", condition=c["condition"], end=c["end"], selected=False))
    return rows, unmatched
