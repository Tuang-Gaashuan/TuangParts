"""核对用户提供的立创券面。只保留与活动唯一对应且经确认的状态，不保存账号或网页。"""
from datetime import datetime
import hashlib
import json
import re
import time
import unicodedata

from warehouse import cart_snapshot, deals, wallet_archive

WALLET = "https://member.szlcsc.com/member/couponList.html"
MAX_BYTES = 256 * 1024
LIMIT = 1200
FORMAT = "tuangparts-coupons-v1"
INVALID = "券面文件格式不符，请在立创商城「我的优惠券」重新点击扩展"
NUMBER = r"(\d{1,7}(?:\.\d{1,2})?)"
MINIMUM = re.compile(r"满(?:订单金额)?[¥￥]?" + NUMBER + r"(?![\d.])元?(?:可用|可使用|使用|减)?")
STATE = re.compile(r"已使用|已用(?!完)|未使用|立即使用|去使用|去下单|已领取(?![\d人])|已领(?![取完\d人])")
SKIP = re.compile(r"已过期|已失效|未生效|已领完|已抢完|已领(?:取)?(?:人数|[:：]?\d)|立即领取|立即抢券|去领取|不可使用|不可用|已作废|未领取|尚未使用过")


def _normalized(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold()


def validate(data, *, paste=False):
    if (not isinstance(data, dict) or set(data) != {"format", "source", "capturedAt", "rows"}
            or data["format"] != FORMAT or type(data["capturedAt"]) is not int
            or data["source"] not in (WALLET, deals.CENTER) and not (paste and data["source"] == "paste")
            or not isinstance(data["rows"], list) or not 1 <= len(data["rows"]) <= LIMIT):
        raise ValueError(INVALID)
    if not -5000 <= time.time_ns() // 1_000_000 - data["capturedAt"] <= cart_snapshot.MAX_AGE:
        raise ValueError("券面已超过 10 分钟或时钟异常，请重新读取")
    for item in data["rows"]:
        if (not isinstance(item, dict) or set(item) != {"name", "threshold", "amount", "status"}
                or not isinstance(item["name"], str) or not 1 <= len(item["name"].strip()) <= 120
                or len(item["name"]) > 120 or re.search(r"[\x00-\x1f\ud800-\udfff]", item["name"])
                or item["status"] not in ("held", "used")
                or type(item["amount"]) is not int or not 1 <= item["amount"] <= 10**9
                or type(item["threshold"]) is not int or not 0 <= item["threshold"] <= 10**9):
            raise ValueError(INVALID)
    return data


def parse(raw):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError(INVALID)
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=cart_snapshot._unique)
    except (RecursionError, ValueError):
        raise ValueError(INVALID) from None
    return validate(data)


def latest(after):
    if type(after) is not int or after < 0:
        raise ValueError(INVALID)
    try:
        path = cart_snapshot._downloads().resolve() / "TuangParts" / "coupons-v1.json"
        if not path.is_file():
            raise ValueError("没有找到新券面，请先在官网点击扩展，或手动选择 coupons-v1.json")
        if path.resolve() != path:
            raise ValueError("下载位置已重定向，请手动选择券面文件")
        with path.open("rb") as handle:
            result = parse(handle.read(MAX_BYTES + 1))
    except (OSError, RuntimeError):
        raise ValueError("暂时无法读取券面，请等待下载完成再试") from None
    if result["capturedAt"] <= after:
        raise ValueError("还没有更新的券面，请在官网点击扩展")
    return result


def _snapshot(root):
    snap = deals.snapshot(root)
    if snap["stale"] or not snap["coupons"]:
        raise ValueError("请先刷新公开活动，再核对「我的优惠券」")
    return snap


def pasted(root, text):
    # 粘贴时只核对一张券，防止相邻券混用状态。只返回命中的公开名称。
    if not isinstance(text, str) or not 1 <= len(text) <= 60000:
        raise ValueError("请粘贴券面文字，单次最多 6 万字")
    snap = _snapshot(root)
    content = _normalized(text)
    minima = list(MINIMUM.finditer(content))
    if not minima:
        raise ValueError("未识别到满减门槛，请复制完整券面")
    if len(minima) != 1:
        raise ValueError("粘贴时请只复制一张券，批量同步可使用扩展")
    match = minima[0]
    section = content[max(0, match.start()-160):match.end()+240]
    threshold = deals.cents(match[1])
    possible = [c for c in snap["coupons"] if c["name"] and c["threshold"] == threshold
                and _normalized(c["name"]) in section]
    states = {"used" if s in ("已用", "已使用") else "held" for s in STATE.findall(section)}
    if (len(states) != 1 or SKIP.search(content) or
            len({(c["name"],c["amount"]) for c in possible}) != 1):
        raise ValueError("没找到可核对的持券，请复制含券名、金额、满减门槛和「去使用」或「已使用」的单张券面")
    c = possible[0]
    if re.search(r"<(?:商城新人|品牌新人)>|(?:学生认证|plus(?:会员)?|品牌新人|新人专享|商城新人)\|", section) and not c["condition"]:
        raise ValueError("券面资格与公开活动不符，请核对后重新粘贴")
    face = re.search(r"¥" + NUMBER + r"元?$", content[:match.start()])
    if not face:
        face = re.search(NUMBER + "元", _normalized(c["name"]))
    if not face or deals.cents(face[1]) != c["amount"]:
        raise ValueError("券面金额与公开活动不符，请核对后重新粘贴")
    row = dict(name=c["name"], threshold=c["threshold"], amount=c["amount"], status=states.pop())
    return validate(dict(format=FORMAT, source="paste", capturedAt=time.time_ns()//1_000_000, rows=[row]), paste=True)


def _identity(c):
    return _normalized(c["name"]), c["amount"], c["threshold"]


def missing_held(root, rows):
    """本机已领但本次未见只提示复核。缺席不能证明已经使用、过期或更换账号。"""
    seen = {r["key"] for r in rows}
    marks = deals.prefs(root)["marks"]
    snap = deals.snapshot(root)
    if snap["stale"]:
        return []
    return [{k: c[k] for k in ("name", "brand", "amount", "threshold")}
            for c in snap["coupons"] if c["key"] not in seen and marks.get(c["key"]) == "held"]


def preview(root, data):
    archived = isinstance(data, dict) and data.get("source") == "archive"
    if not archived:
        validate(data, paste=True)
    snap = _snapshot(root)
    prefs = deals.prefs(root)
    if archived:
        rows, unmatched = wallet_archive.compare(data, snap, prefs)
    else:
        rows, unmatched = _compare_visible(data, snap, prefs)
    # 仅用于发现预览过期，确认时仍逐项复算、核对提交的范围和资格。
    content = json.dumps([data, rows, unmatched, str(root)], sort_keys=True, separators=(",", ":"))
    return dict(rows=rows, unmatched=unmatched, snapshot=data, digest=hashlib.sha256(content.encode()).hexdigest())


def _compare_visible(data, snap, prefs):
    activities = {}
    for c in snap["coupons"]:
        activities.setdefault(_identity(c), []).append(c)
    states = {}
    for card in data["rows"]:
        states.setdefault(_identity(card), set()).add(card["status"])
    rows, unmatched = [], []
    for identity, statuses in states.items():
        options = activities.get(identity, [])
        if len(statuses) != 1 or len(options) != 1 or options[0]["blocked"]:
            reason = ("状态冲突" if len(statuses) != 1 else "无对应的有效品牌券" if not options
                      else "有多个同名活动" if len(options) > 1 else options[0]["blocked"])
            unmatched.append(dict(name=identity[0], reason=reason))
            continue
        c, status = options[0], next(iter(statuses))
        key = c["key"]
        current = prefs["marks"].get(key, "public")
        condition = c["condition"] if status == "held" else ""
        rows.append(dict(key=key, name=c["name"], brand=c["brand"], amount=c["amount"], threshold=c["threshold"],
                         current=current, status=status, condition=condition, end=c["end"],
                         selected=not condition and (current == "public" or (current == "held" and status == "used"))))
    return rows, unmatched


def apply(root, request):
    keys, qualified = request.get("keys"), request.get("qualified", [])
    snapshot = request.get("snapshot")
    limit = wallet_archive.LIMIT if isinstance(snapshot,dict) and snapshot.get("source") == "archive" else LIMIT
    for group in (keys, qualified):
        if (not isinstance(group, list) or len(group) > limit or not all(isinstance(k, str) for k in group)
                or len(group) != len(set(group))):
            raise ValueError("请核对选择的优惠券")
    if not keys or not set(qualified) <= set(keys):
        raise ValueError("请先选择需要同步的优惠券")
    with deals._LOCK:
        plan = preview(root, request.get("snapshot"))
        if plan["digest"] != request.get("digest"):
            raise ValueError("活动或持券状态已变化，请重新核对")
        changes = {x["key"]: x for x in plan["rows"] if x["current"] != x["status"]}
        prefs = deals.prefs(root)
        captured = datetime.fromtimestamp(plan["snapshot"]["capturedAt"] / 1000, deals.CHINA).isoformat()
        by_key = {c["key"]: c for c in _snapshot(root)["coupons"]}
        held_meta = prefs.setdefault("heldMeta", {})
        for key in keys:
            row = changes.get(key)
            if not row:
                raise ValueError("含有未匹配或无变化的优惠券，请重新核对")
            if row["condition"] and key not in qualified:
                raise ValueError("请先确认满足这张券的使用条件")
            prefs["marks"][key] = row["status"]
            prefs.setdefault("markInfo", {})[key] = dict(
                source={"paste":"paste", "archive":"archive"}.get(plan["snapshot"]["source"], "website"), at=captured)
            if row["status"] == "held" and key in by_key:
                held_meta[key] = deals._held_meta_entry(by_key[key])
            elif row["status"] == "used":
                held_meta.pop(key, None)
        prefs["heldMeta"] = deals._prune_held_meta(prefs)
        deals._write(root, deals.PREFS, prefs)
        return len(keys)
