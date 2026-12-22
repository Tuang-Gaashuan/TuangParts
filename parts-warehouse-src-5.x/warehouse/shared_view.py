"""已登录账号的只读共享视图。普通 Excel、出入库和项目预留始终只认物理表。"""
import re
import time
from collections import Counter

from warehouse import category_match, config, sharing, tables

OTHER = "好友待分类"
OTHER_GROUP = "shared_other"
ONLINE_TTL = 45
_SUBS = frozenset(tables.physical_subs())

# 早期共享清单没有子分类。只读视图可依赖明确的类型说明，不能反写原仓库。
_LEGACY = (
    ("场效应管(MOSFET)", r"\bMOSFET\b|[NP]\s*沟道|[NP][- ]CHANNEL\b"),
    ("静电和浪涌保护(TVS / ESD)", r"\bTVS\b|\bESD\b|瞬态抑制二极管|峰值脉冲电流"),
    ("三极管(BJT)", r"\b(?:NPN|PNP)\b"),
    ("DC-DC电源芯片", r"\b(?:BUCK|BOOST)\b|(?:升降|升|降)压型"),
    ("肖特基二极管", r"肖特基|SCHOTTKY"),
    ("无源晶振", r"无源晶振|晶体谐振器"),
    ("有源晶振", r"有源晶振|晶体振荡器"),
    ("LED数码管", r"数码管"),
    ("线性稳压器(LDO)", r"\bLDO\b|低压差线性稳压"),
    ("USB连接器", r"USB[- ]?(?:TYPE[- ]?)?C.{0,12}(?:母座|公头)|TYPE[- ]?C.{0,8}母座"),
    ("开关二极管", r"开关二极管"),
    ("共模滤波器", r"共模滤波器|共模电感"),
    ("运算放大器", r"运算放大器|\bOP[ -]?AMP\b"),
    ("NTC热敏电阻", r"NTC热敏"),
    ("PTC热敏电阻", r"PTC热敏"),
)
_MATCHERS = [(s,re.compile(p,re.I)) for s,p in _LEGACY if s in _SUBS]


def infer(row, history):
    decision = category_match.match({k:row.get(k,"") for k in sharing.FIELDS}, history)
    if decision["automatic"] and decision["sub"] in _SUBS:
        return decision["sub"]
    text = row["name"]+" "+row.get("spec","")
    if decision["options"] or category_match.untyped_cable(text) or re.search("模块|开发板|转接板|保护板|芯片座", text):
        return OTHER
    types = {s for s,pattern in _MATCHERS if pattern.search(text)}
    return next(iter(types)) if len(types)==1 else OTHER


def current(session, now=None):
    if not session:
        return None
    view = session.get("_view")
    now = time.time() if now is None else now
    if view and view["viewer"] == session["uid"] and view["loaded"] <= now < view["until"]:
        return view
    return None


def tags(session):
    view = current(session)
    # 单次总览请求上限 32 KiB。更多的好友仍可收到完整清单。
    return dict(list(view["tags"].items())[:250]) if view and not view["offline"] else {}


def expand(data, previous):
    """只有服务重新确认整个可见范围相同，才复用同一会话上一次的行。"""
    for friend in data["friends"]:
        if not friend.pop("reuseStock", False):
            continue
        owner, grant = friend["id"], friend.get("received") or {}
        if (not previous or previous["offline"] or friend["state"] != "friends" or
                grant.get("level") != 3 or not friend.get("stockTag") or
                previous["tags"].get(owner) != friend["stockTag"]):
            raise ValueError("共享清单已变化，请重新刷新")
        data["offers"].extend(dict(item, updated=friend["updated"]) for item in previous["stock"].get(owner, ()))


def eligible(friend, offline):
    rights = friend.get("received") or {}
    if friend["state"] != "friends" or rights.get("level") != 3:
        return False
    if offline:
        return rights.get("cache") is True and rights.get("combined") is True
    return rights.get("pickup") is True


def prepare(root, session, data):
    """在仓库锁内截取必要的分类依据，耗时的旧版推断留到锁外。"""
    offline = bool(data.get("offline"))
    owners = {f["id"] for f in data["friends"] if eligible(f, offline)}
    offers = [dict(o) for o in data["offers"] if o["owner"] != session["uid"] and not o.get("direct")]
    stock, authorized = {}, []
    seen = set()
    for o in offers:
        if o.get("kind") != "stock":
            continue
        stock.setdefault(o["owner"], []).append(o)
        key = o["owner"], o["id"]
        if (o["owner"] not in owners or key in seen or type(o.get("available")) is not int or
                o["available"] <= 0 or (not offline and o.get("pickup") is not True)):
            continue
        seen.add(key)
        authorized.append(o)
    tags = {f["id"]: f["stockTag"] for f in data["friends"] if f.get("stockTag") and not offline}
    # 更新时间不是库存变化。只在数量、分类、来源、权限变化时重新分类或刷新表格。
    revision = sharing.signature([offline, sorted(owners),
        [[o.get(k) for k in ("owner", "id", "display", "handle", *sharing.FIELDS, "sub", "available")]
         for o in authorized]])
    previous = session.get("_view")
    rows, history = None, None
    if previous and previous["revision"] == revision:
        rows = previous["rows"]
    elif any(o.get("sub") not in _SUBS for o in authorized):
        history = category_match.history(root)
    now = time.time()
    view = dict(viewer=session["uid"], tags=tags, stock=stock, offers=offers, rows=rows,
                offline=offline, revision=revision, loaded=now, saved=data.get("saved", 0),
                until=data.get("expires", 0) if offline else now + ONLINE_TTL)
    return view, authorized, history


def project(view, authorized, history):
    if view["rows"] is None:
        rows = []
        for offer in authorized:
            sub = offer.get("sub")
            inferred = sub not in _SUBS
            if inferred:
                sub = infer(offer, history)
            group = config.primary_owner(sub) or OTHER_GROUP
            row = {k: offer.get(k, "") for k in (*sharing.FIELDS, "id", "owner", "display", "handle")}
            rows.append(dict(row, friend=True, kind="stock", sub=sub, group=group,
                             cat=config.CATEGORIES[group][0] if group in config.CATEGORIES else OTHER,
                             key=["shared", row["owner"], row["id"]], inferred=inferred,
                             qty=offer["available"], available=offer["available"], held=0,
                             offline=view["offline"], pickup=not view["offline"]))
        view["rows"] = rows
    view["counts"] = Counter(r["sub"] for r in view["rows"])
    return view


def merged(session):
    view = current(session)
    return view["rows"] if view else []


def summary(view):
    return dict(sharedCount=len(view["rows"]), sharedVersion=view["revision"],
                sharedUntil=view["until"], sharedOther=view["counts"].get(OTHER, 0))
