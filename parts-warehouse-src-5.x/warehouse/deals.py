"""立创商城公开活动。请求固定且不携带账号、项目、料号或设备标识。"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import http.client
import json
from pathlib import Path
import re
import threading
import unicodedata

from warehouse.transaction import replace

CHINA = timezone(timedelta(hours=8))
CENTER = "https://www.szlcsc.com/huodong.html"
MAX_AGE = 86400
REFRESH_AFTER = 6 * 3600
PREFS = "watch.json"
SNAP = "public.json"
_LOCK = threading.RLock()


def now():
    return datetime.now(CHINA)


def stamp(value, end=False):
    s = str(value or "").strip()
    if len(s) == 10:
        s += " 23:59:59" if end else " 00:00:00"
    dt = datetime.fromisoformat(s)
    return dt.astimezone(CHINA) if dt.tzinfo else dt.replace(tzinfo=CHINA)


def cents(value):
    d = Decimal(str(value))
    if not d.is_finite() or d < 0 or d > 10000000:
        raise ValueError("金额无效")
    return int((100*d).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _list(value):
    return [x.strip() for x in str(value or "").split(",") if x.strip()]


def coupon_id(value):
    """商城券号可由不同接口以数字或字符串返回。"""
    raw = str(value or "").strip()
    return raw.lstrip("0") if re.fullmatch(r"[0-9]{1,24}", raw) else ""


def unique_coupons(rows):
    """合并重复展示的活动。同号出现矛盾券面或持有状态时，暂不采用该券。"""
    unique = {}
    for row in rows:
        code = coupon_id(row.get("id"))
        if not code:
            continue
        if code not in unique:
            unique[code] = row
        elif unique[code] != row:
            unique[code] = None
    return [row for row in unique.values() if row is not None]


def _coupon(r):
    if r["couponType"] != "product" or "mall_order" not in _list(r.get("orderType")):
        return
    brands = _list(r.get("brandNames"))
    if len(brands) != 1 or len(_list(r.get("brandIds"))) != 1 or r.get("customerType") == "panel_new":
        return
    if r.get("isInvalid") or r.get("isEnable") is False or r.get("isShow") is False:
        return
    start, end = stamp(r["couponValidBeginTime"]), stamp(r["couponValidEndTime"], True)
    name = str(r.get("couponName") or "")[:100]
    amount, threshold = cents(r["couponAmount"]), cents(r["minOrderMoney"])
    ident = coupon_id(r["couponId"])
    if not amount or not ident or end < start:
        return
    cats = _list(r.get("catalogNames"))
    all_parts = cats == ["元器件所有目录"] and str(r.get("catalogIds")) == "-2"
    mro = str(r.get("catalogIds")) == "-1" or "MRO所有目录" in cats or "工业品券" in name
    extra = (r.get("productCode") or r.get("limitProductCodes") or r.get("isConsignOnly")
             or r.get("limitBrandIds") or r.get("limitRegTime") or r.get("supplyCode")
             or r.get("usageRuleJson") or r.get("isForbidZeroPay") or r.get("couponDiscount")
             or r.get("isOrderActualMoney") or r.get("plusCouponLimit")
             or r.get("couponValidType") != "time_scope" or r.get("useChannel") not in (None, "", "all")
             or float(r.get("minGoodsMoney") or 0) > 0 or r.get("lessThanOrderMoney")
             or (r.get("catalogIds") and not cats)
             or ((r.get("limitCatalogIds") or r.get("limitCatalogNames"))
                 and not (all_parts and r.get("limitCatalogNames") == "MRO所有目录"
                          and str(r.get("limitCatalogIds")) == "-1")))
    blocked = "限工业品" if mro else "另有商品条件" if extra else ""
    condition = []
    kind = r.get("customerType")
    if kind == "student_auth" or "学生认证" in name:
        condition.append("学生认证")
    if kind == "plus" or "PLUS" in name.upper():
        condition.append("PLUS")
    if kind not in (None, "", "all", "student_auth", "plus"):
        blocked = "账号条件待核实"
    if "商城新人" in name:
        condition.append("商城新人")
    elif r.get("brandFirstOrder") or "品牌新人" in name or r.get("couponLabelName") == "新人专享":
        condition.append("新人首购")
    if r.get("bomFirstOrder"):
        condition.append("BOM 首单")
    limited = [] if all_parts else cats
    coupon = dict(id=ident, brand=brands[0][:130], brandId=str(r["brandIds"])[:30], name=name,
                  start=start.isoformat(), end=end.isoformat(), threshold=threshold, amount=amount,
                  blocked=blocked, condition=" · ".join(condition), categories=limited)
    coupon["key"] = ident + "-" + hashlib.sha256(json.dumps(coupon, sort_keys=True).encode()).hexdigest()[:16]
    return coupon


def parse(data):
    groups = (data.get("result") or {}).get("CouponModelVOListMap")
    if str(data.get("code")) != "200" or not isinstance(groups, dict) or not groups:
        raise ValueError("领券中心数据结构有变，保留上次记录")
    rows = []
    errors = 0
    for group in groups.values():
        if not isinstance(group, list):
            raise ValueError("领券中心暂不可用")
        for row in group:
            try:
                if not isinstance(row, dict):
                    raise ValueError()
                item = _coupon(row)
                if item:
                    rows.append(item)
            except (KeyError, TypeError, ValueError, InvalidOperation):
                errors += 1
    result = unique_coupons(rows)
    if not result or errors > max(5, len(result)//10):
        raise ValueError("公开活动数据不足，保留上次记录")
    return result


def fetch():
    con = http.client.HTTPSConnection("activity.szlcsc.com", timeout=10)
    try:
        con.request("GET", "/phone/activity/coupon?target=activity", headers={"Accept":"application/json"})
        response = con.getresponse()
        if response.status != 200:
            raise ValueError("领券中心暂不可用")
        data = response.read(8*1024**2+1)
        if len(data) > 8*1024**2:
            raise ValueError("活动数据过大")
        return parse(json.loads(data))
    finally:
        con.close()


def _file(root, name):
    return Path(root)/".market"/name


def _read(root, name):
    p = _file(root, name)
    if not p.is_file():
        return {}
    d = json.loads(p.read_bytes())
    if not isinstance(d, dict):
        raise ValueError("优惠设置需要检查")
    return d


def _write(root, name, d):
    replace(_file(root, name), json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode())


_HELD_META_FIELDS = ("id", "key", "brand", "brandId", "name", "start", "end",
                      "threshold", "amount", "blocked", "condition", "categories")


def _held_meta_entry(coupon):
    return {field: coupon[field] for field in _HELD_META_FIELDS}


def _prune_held_meta(settings, current=None):
    held = settings.get("heldMeta")
    if not isinstance(held, dict):
        return {}
    cutoff = (current or now()) - timedelta(days=7)
    cleaned = {}
    for k, entry in held.items():
        if not isinstance(entry, dict):
            continue
        try:
            if stamp(entry.get("end")) < cutoff:
                continue
        except (ValueError, TypeError):
            continue
        cleaned[k] = entry
    return cleaned


def prefs(root):
    settings = {"mode":"off", "desktop":True, "muteUntil":"", "marks":{}, "watched":[], "seen":{}, "heldMeta":{}}
    settings.update(_read(root, PREFS))
    if not isinstance(settings.get("heldMeta"), dict):
        settings["heldMeta"] = {}
    return settings


def save_pref(root, b):
    with _LOCK:
        settings = prefs(root)
        if "mode" in b:
            if b["mode"] not in ("off", "matched", "digest"):
                raise ValueError("请选择一种提醒方式")
            settings["mode"] = b["mode"]
        if "mute" in b:
            if b["mute"] not in (0, 1, 7):
                raise ValueError("请选择静音时长")
            settings["muteUntil"] = (now()+timedelta(days=b["mute"])).isoformat() if b["mute"] else ""
        if "desktop" in b:
            settings["desktop"] = b["desktop"] is True
        if "mark" in b or "watch" in b:
            key = str(b.get("key") or "")
            feed = _read(root, SNAP)
            coupon = next((x for x in feed.get("coupons", []) if x["key"] == key), None)
            if not coupon:
                raise ValueError("活动已经变化，请先刷新")
            if "watch" in b:
                brands = set(settings["watched"])
                (brands.add if b["watch"] is True else brands.discard)(coupon["brand"])
                settings["watched"] = sorted(brands)
            if "mark" in b:
                if b["mark"] not in ("held", "used", "ignore", "public"):
                    raise ValueError("券状态无效")
                if b["mark"] == "held":
                    current = now()
                    if not feed.get("time") or not -60 <= (current-stamp(feed["time"])).total_seconds() < MAX_AGE:
                        raise ValueError("请刷新公开活动后再确认持券")
                    if coupon["blocked"] or not stamp(coupon["start"]) <= current <= stamp(coupon["end"]):
                        raise ValueError("这张券不适用或不在有效期内")
                    if coupon["condition"] and b.get("qualified") is not True:
                        raise ValueError("请确认满足这张券的账号条件")
                if b["mark"] == "public":
                    settings["marks"].pop(key, None)
                else:
                    settings["marks"][key] = b["mark"]
                held_meta = settings.setdefault("heldMeta", {})
                if b["mark"] == "held":
                    held_meta[key] = _held_meta_entry(coupon)
                else:
                    held_meta.pop(key, None)
                settings["heldMeta"] = _prune_held_meta(settings)
                settings.get("markInfo", {}).pop(key, None)
        _write(root, PREFS, settings)
        return settings


_FETCH_LOCK = threading.Lock()


def snapshot(root, request="cache", at=None):
    current = at or now()
    error = ""
    with _FETCH_LOCK:
        previous = _read(root, SNAP)
        fetched = stamp(previous["time"]) if previous.get("time") else None
        age = (current-fetched).total_seconds() if fetched else float("inf")
        if request == "force" or (request == "auto" and prefs(root)["mode"] != "off" and (age >= REFRESH_AFTER or age < -60)):
            try:
                fresh = fetch()
                candidate = {"time":current.isoformat(timespec="seconds"), "coupons":fresh}
                _write(root, SNAP, candidate)
                previous, age = candidate, 0
            except (ValueError, OSError, http.client.HTTPException, TypeError, AttributeError):
                error = "未连上领券中心，保留上次记录。"
    valid = [r for r in previous.get("coupons", []) if stamp(r["start"]) <= current <= stamp(r["end"])]
    settings = prefs(root)
    marks = settings.get("marks", {})
    held_meta = settings.get("heldMeta")
    if isinstance(held_meta, dict) and held_meta:
        seen_keys = {r.get("key") for r in valid}
        seen_ids = {coupon_id(r.get("id")) for r in valid if coupon_id(r.get("id"))}
        for key, entry in held_meta.items():
            if (marks.get(key) != "held" or not isinstance(entry, dict)
                    or key in seen_keys or entry.get("key") != key):
                continue
            cid = coupon_id(entry.get("id"))
            if cid and cid in seen_ids:
                continue
            try:
                if stamp(entry["start"]) <= current <= stamp(entry["end"]):
                    valid.append(entry)
                    seen_keys.add(key)
                    if cid:
                        seen_ids.add(cid)
            except (KeyError, ValueError, TypeError):
                continue
    return dict(coupons=valid, fetchedAt=previous.get("time",""), stale=age < -60 or age >= MAX_AGE,
                error=error, time=current.isoformat(timespec="seconds"))


def brand_name(brand):
    return unicodedata.normalize("NFKC", str(brand or "")).strip().casefold()


def aliases(brand):
    return {x.strip() for x in re.split(r"[()]", brand_name(brand)) if len(x.strip()) >= 2}


def same_brand(a, b):
    a, b = brand_name(a), brand_name(b)
    # 两边有完整中英文名称时避免同缩写误配。
    return bool(a and b and (a == b or a in aliases(b) or b in aliases(a)))


def context(snap, preferences, needs):
    current = stamp(snap["time"])
    result = []
    index = {}
    for n in needs:
        brand=brand_name(n.get("brand"))
        # 已关联清单的部分只按采购行展示，避免重复提示有货待买。
        if n.get("unlistedQty", n.get("qty")) and brand:
            # 既能匹配完整品牌，也能匹配括号内的中文名。保留需求的原始顺序。
            for key in aliases(brand)|{brand}:
                index.setdefault(key,[]).append(n)
    for c in unique_coupons(snap["coupons"]):
        mark = preferences["marks"].get(c["key"], "public")
        matches,seen = [],set()
        brand=brand_name(c["brand"])
        for key in [brand,*sorted(aliases(brand)-{brand})]:
            for n in index.get(key,()):
                if id(n) in seen or not same_brand(n.get("brand"),brand):
                    continue
                seen.add(id(n))
                matches.append(dict(name=n["name"], qty=n.get("unlistedQty", n["qty"]),
                                    source=n["source"], label=n["label"], code=n.get("code",""),
                                    review=bool(n.get("review"))))
                if len(matches)==12:
                    break
            if len(matches)==12:
                break
        watched = c["brand"] in preferences["watched"]
        eligible = not c["blocked"] and (not c["condition"] or mark=="held") and mark not in ("ignore","used")
        bargain = c["threshold"] - c["amount"] <= 500 and c["amount"]*100 >= 60*c["threshold"]
        hours = (stamp(c["end"])-current).total_seconds()/3600
        info = preferences.get("markInfo", {}).get(c["key"], {})
        result.append(dict(**c, mark=mark, markSource=info.get("source", ""), markAt=info.get("at", ""),
                           watched=watched, eligible=eligible, matches=matches,
                           relevant=bool(matches or watched), bargain=bargain, expiring=0 <= hours <= 48))
    return sorted(result, key=lambda c:(not c["eligible"], c["mark"]!="held", not c["relevant"],
                                         not c["expiring"], not c["bargain"], c["end"], c["threshold"]-c["amount"],
                                         -c["amount"], c["brand"]))


def notification(root, rows, snap, record=True):
    """同一张公开券只通知一次。匹配需求、已领券临近过期各有独立提醒。"""
    t = stamp(snap["time"])
    if snap["stale"] or snap["error"]:
        return None
    with _LOCK:
        cfg = prefs(root)
        if cfg["mode"] == "off" or cfg["muteUntil"] and t < stamp(cfg["muteUntil"]):
            return None
        keys, endings, related, normal = {}, [], [], []
        for c in rows:
            if not c["eligible"]:
                continue
            if c["mark"] == "held" and c["expiring"]:
                kind, group = "end", endings
            elif c["relevant"] and (c["bargain"] or c["watched"] or c["mark"]=="held" or any(x["source"]=="cart" for x in c["matches"])):
                kind, group = "match", related
            elif cfg["mode"] == "digest" and c["bargain"] and c["mark"] == "public" and not c["categories"]:
                kind, group = "new", normal
            else:
                continue
            key = c["key"] + "/" + kind
            if key not in cfg["seen"]:
                keys[key] = c["end"]
                group.append(c)
        if not keys:
            return None
        if record:
            cfg["seen"] = {k:v for k,v in cfg["seen"].items() if stamp(v) >= t-timedelta(days=7)}
            cfg["seen"].update(keys)
            _write(root, PREFS, cfg)
        segments = []
        if endings:
            segments.append(f"{len(endings)} 张已领券将在 48 小时内到期")
        if related:
            segments.append(f"{len(related)} 张券匹配所需或关注品牌")
        if normal:
            segments.append(f"{len(normal)} 张新公开品牌券值得看看")
        return dict(message="，".join(segments), count=len(keys), desktop=cfg["desktop"],
                    tab="held" if endings else "matches" if related else "bargains")
