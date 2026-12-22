"""单向好友授权、可离线查阅的精简库存和定向共享。"""
import hashlib
import json
import re
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS grants(owner TEXT, viewer TEXT, level INTEGER NOT NULL,
 cache INTEGER NOT NULL, rev TEXT NOT NULL, PRIMARY KEY(owner, viewer));
CREATE TABLE IF NOT EXISTS pickup_grants(owner TEXT,viewer TEXT,rev TEXT NOT NULL,PRIMARY KEY(owner,viewer));
CREATE TABLE IF NOT EXISTS catalogs(owner TEXT PRIMARY KEY, origin TEXT NOT NULL,
 stamp INTEGER NOT NULL, signature TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS direct(offer TEXT PRIMARY KEY, item TEXT NOT NULL,
 origin TEXT NOT NULL, commitment TEXT);
CREATE INDEX IF NOT EXISTS viewer_lookup ON grants(viewer,owner);
"""
FIELDS = ("name", "brand", "package", "spec")
WIDTH = (150, 80, 80, 200)


def signature(items):
    text = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def grant(db, owner, viewer):
    row = db.execute("""SELECT g.level,g.cache,g.rev,p.rev IS NOT NULL AS pickup FROM grants g
            LEFT JOIN pickup_grants p ON p.owner=g.owner AND p.viewer=g.viewer AND p.rev=g.rev
            WHERE g.owner=? AND g.viewer=?""", (owner,viewer)).fetchone()
    if not row:
        return dict(level=1,cache=False,rev="",pickup=False)
    return dict(level=row["level"],cache=bool(row["cache"]),rev=row["rev"],pickup=bool(row["level"] and row["pickup"]))


def maxlevel(db, uid):
    if db.execute("SELECT 1 FROM private_stock WHERE owner=?",(uid,)).fetchone():
        return 3
    return db.execute("SELECT coalesce(max(level),0) FROM grants WHERE owner=?", (uid,)).fetchone()[0]


def metadata(db, uid):
    row = db.execute("SELECT origin,stamp,signature FROM catalogs WHERE owner=?", (uid,)).fetchone()
    return dict(row,level=maxlevel(db,uid),private=bool(db.execute(
        "SELECT 1 FROM private_stock WHERE owner=?",(uid,)).fetchone())) if row else None


def store(db, uid, payload, now, *, first=False):
    old = metadata(db,uid)
    level = maxlevel(db,uid)
    if level < 2 or not first and not old:
        raise ValueError("没有正在生效的普通库存授权")
    origin = payload.get("origin")
    if not isinstance(origin,str) or not re.fullmatch("[a-f0-9]{32}", origin):
        raise ValueError("请从原仓库授权")
    if old and old["origin"] != origin:
        raise ValueError("该账号在另一台设备共享库存。请从原仓库操作，或先撤销全部普通库存授权")
    if old and old["signature"] != payload.get("previous"):
        raise ValueError("共享清单已改变，请刷新后再试")
    source = payload.get("items")
    if not isinstance(source,list) or len(source)>30000:
        raise ValueError("共享清单格式不正确或超过 3 万种物料")
    items = []
    seen = set()
    for row in source:
        if not isinstance(row,dict) or not isinstance(row.get("id"),str) or not re.fullmatch("[a-f0-9]{64}",row["id"]):
            raise ValueError("共享物料标识无效")
        if row["id"] in seen or not str(row.get("name","")).strip():
            raise ValueError("共享物料重复或缺少名称")
        seen.add(row["id"])
        out = {"id":row["id"]}
        for k, n in zip(FIELDS,WIDTH):
            value = row.get(k,"")
            if not isinstance(value,str) or len(value)>n:
                raise ValueError("共享清单有过长字段，请先在原仓库调整")
            out[k] = value
        if level==3:
            value = row.get("available")
            if type(value) is not int or not 1 <= value <= 10**13:
                raise ValueError("请在原仓库重新同步可用数")
            out["available"] = value
            if "sub" in row:
                sub = row["sub"]
                if not isinstance(sub,str) or not 1<=len(sub)<=100 or any(ord(c)<32 for c in sub):
                    raise ValueError("共享分类格式不正确")
                out["sub"] = sub
        items.append(out)
    # 未对账的领用不能被原电脑的旧清单覆盖。其他型号仍可正常同步。
    pending=db.execute("SELECT item,origin FROM pickups WHERE owner=? AND synced=0",(uid,)).fetchall()
    if pending:
        if any(r["origin"]!=origin for r in pending):
            raise ValueError("请先在原仓库同步好友领用记录")
        protected={r["item"] for r in pending}
        row=db.execute("SELECT payload FROM catalogs WHERE owner=?",(uid,)).fetchone()
        live={r["id"]:r.get("available",0) for r in json.loads(row["payload"])} if row else {}
        items=[r for r in items if r["id"] not in protected or live.get(r["id"],0)>0]
        for r in items:
            if r["id"] in protected and "available" in r:
                r["available"]=min(r["available"],live[r["id"]])
    _save(db, uid, origin, now, items)
    return {"catalog":metadata(db,uid)}


def _save(db, uid, origin, stamp, items):
    db.execute("INSERT OR REPLACE INTO catalogs VALUES(?,?,?,?,?)",
               (uid,origin,stamp,signature(items),json.dumps(items,ensure_ascii=False,separators=(",",":"))))


def limit_transfer(db, uid, payload, now, key):
    """与转入共享箱或确认普通库存申请同时收紧可用数。重复提交在调用前已去重。"""
    # 暂停共享、撤销权限等会移除清单，但之前领用的回执仍需由原电脑处理。
    if db.execute("""SELECT 1 FROM pickups p JOIN loans l ON l.id=p.loan JOIN offers o ON o.id=l.offer
            WHERE p.owner=? AND p.synced=0 AND o.name=? AND o.brand=? AND o.package=? AND o.spec=?
            LIMIT 1""", (uid,*key)).fetchone():
        return False
    change = payload.get("stockChange")
    if not change:
        return True
    if not isinstance(change,dict):
        raise ValueError("请重新核对转出物料")
    meta = metadata(db, uid)
    if not meta or meta["origin"] != change.get("origin"):
        return True
    item = signature([meta["origin"], *key])
    if change.get("item") != item:
        raise ValueError("请核对转出物料和原仓库")
    remaining = change.get("remaining")
    valid = (type(remaining) is int and 0 <= remaining <= 10**13) if meta["level"] == 3 else type(remaining) is bool
    if not valid or change.get("previous") != meta["signature"]:
        raise ValueError("共享库存已刷新，请重试本次同步")
    rows = json.loads(db.execute("SELECT payload FROM catalogs WHERE owner=?", (uid,)).fetchone()[0])
    part = next((r for r in rows if r["id"] == item), None)
    if part:
        if not remaining:
            rows.remove(part)
        elif meta["level"] == 3:
            part["available"] = min(part["available"], remaining)
        _save(db, uid, meta["origin"], now, rows)
    return True


def cleanup(db, uid):
    level = maxlevel(db,uid)
    if level<2:
        db.execute("DELETE FROM catalogs WHERE owner=?", (uid,))
    elif level==2:
        row = db.execute("SELECT * FROM catalogs WHERE owner=?", (uid,)).fetchone()
        if row:
            items = json.loads(row["payload"])
            for it in items:
                it.pop("available",None)
                it.pop("sub",None)
            _save(db,uid,row["origin"],row["stamp"],items)


def stop_pending(db, owner, viewer, level, now, actor):
    # 只终止尚未同意的申请，保留交接记录。
    if level>=2:
        return
    for r in db.execute("""SELECT l.* FROM loans l JOIN offers o ON l.offer=o.id
            WHERE o.owner=? AND l.borrower=? AND l.state IN ('requested','asking')""",(owner,viewer)).fetchall():
        if level and r["state"]=="requested":
            continue
        db.execute("UPDATE loans SET state='cancelled', updated=? WHERE id=?", (now,r["id"]))
        db.execute("INSERT INTO history VALUES(?,?,?,?)",(r["id"],actor,"cancelled",now))
        if r["state"]=="asking":
            db.execute("UPDATE offers SET closed=1 WHERE id=?", (r["offer"],))
        else:
            db.execute("UPDATE offers SET available=available+? WHERE id=?", (r["qty"],r["offer"]))


def remove(db, uid, other, now):
    for owner,viewer in ((uid,other),(other,uid)):
        db.execute("DELETE FROM grants WHERE owner=? AND viewer=?", (owner,viewer))
        db.execute("DELETE FROM pickup_grants WHERE owner=? AND viewer=?", (owner,viewer))
        stop_pending(db,owner,viewer,0,now,uid)
        cleanup(db,owner)


def set_grant(db, uid, other, b, now):
    level, cache = b.get("level"), b.get("cache",False)
    pickup=b.get("pickup",False)
    if type(level) is not int or level not in range(4) or type(cache) is not bool or type(pickup) is not bool:
        raise ValueError("请选择有效权限")
    if pickup and level==2:
        raise ValueError("免审批领用普通库存需要开放可用数量，请选择「可看数量」")
    old = grant(db,uid,other)
    if b.get("rev","")!=old["rev"]:
        raise ValueError("好友权限已改变，请刷新后再试")
    rev=uuid4().hex
    db.execute("INSERT OR REPLACE INTO grants VALUES(?,?,?,?,?)",(uid,other,level,int(cache and level>0),rev))
    db.execute("DELETE FROM pickup_grants WHERE owner=? AND viewer=?",(uid,other))
    if level and pickup:
        db.execute("INSERT INTO pickup_grants VALUES(?,?,?)",(uid,other,rev))
    if level>=2 and level>old["level"]:
        store(db,uid,b,now,first=True)
    else:
        cleanup(db,uid)
    stop_pending(db,uid,other,level,now,uid)
    return {"grant":grant(db,uid,other),"catalog":metadata(db,uid)}


def visible(db, uid, friends, offers, known=None):
    allowed = {}
    for friend in friends:
        if friend["state"]!="friends":
            continue
        owner = friend["id"]
        friend["given"] = grant(db,uid,owner)
        access = grant(db,owner,uid)
        friend["received"] = {k:access[k] for k in ("level","cache","pickup")}
        allowed[owner] = friend["received"]
    offers[:] = [o for o in offers if o["owner"]==uid or allowed.get(o["owner"],{}).get("level",0)>=1 and not o.get("direct")]
    for offer in offers:
        if offer["owner"]!=uid:
            offer["pickup"]=allowed[offer["owner"]]["pickup"]
    for f in friends:
        owner=f["id"]
        level=allowed.get(owner,{}).get("level",0)
        if level<2:
            continue
        row = db.execute("SELECT stamp,signature FROM catalogs WHERE owner=?", (owner,)).fetchone()
        if not row:
            continue
        f["updated"]=row["stamp"]
        # 仅对数量可见的清单启用条件读取。逐次检查双向关系和当前授权，旧版始终收到完整清单。
        if level==3 and isinstance(known,dict):
            tag = signature([uid,owner,row["signature"],allowed[owner],f["display"],f["handle"]])
            f["stockTag"]=tag
            if known.get(owner)==tag:
                f["reuseStock"]=True
                continue
        payload=db.execute("SELECT payload FROM catalogs WHERE owner=?", (owner,)).fetchone()[0]
        for it in json.loads(payload):
            if level<3:
                it.pop("available",None)
            if level<3 or not allowed[owner]["pickup"]:
                it.pop("sub",None)
            offers.append(dict(it,owner=owner,display=f["display"],handle=f["handle"],kind="stock",updated=row["stamp"],
                               pickup=level==3 and allowed[owner]["pickup"]))


def inquire(db, uid, owner, item, qty, note, now):
    cat = db.execute("SELECT origin,payload FROM catalogs WHERE owner=?", (owner,)).fetchone()
    if not cat or grant(db,owner,uid)["level"]<2:
        raise ValueError("对方未授权查看此物料，请刷新")
    row = next((x for x in json.loads(cat["payload"]) if x["id"]==item),None)
    if not row:
        raise ValueError("共享清单已更新，请重新查找")
    if db.execute("""SELECT 1 FROM direct d JOIN loans l ON l.offer=d.offer JOIN offers o ON o.id=d.offer
            WHERE d.item=? AND l.borrower=? AND o.owner=? AND l.state IN ('asking','ready')""",(item,uid,owner)).fetchone():
        raise ValueError("此物料已有待处理的申请")
    # 仅保存申请量，不比较实际可用数，避免通过试填数量推测真实库存。
    oid, lid = uuid4().hex, uuid4().hex
    db.execute("INSERT INTO offers VALUES(?,?,?,?,?,?,?,0,0,?)",(oid,owner,*(row[k] for k in FIELDS),qty,now))
    db.execute("INSERT INTO direct VALUES(?,?,?,NULL)",(oid,item,cat["origin"]))
    db.execute("INSERT INTO loans VALUES(?,?,?,?,?,'asking',?,?)",(lid,oid,uid,qty,note,now,now))
    db.execute("INSERT INTO history VALUES(?,?,?,?)",(lid,uid,"asking",now))
    return {"id":lid}


def direct_info(db, uid, lid, origin):
    row = db.execute("""SELECT l.state,l.offer,l.qty,l.borrower,o.name,o.brand,o.package,o.spec,
        coalesce(m.mode,'loan') AS mode,d.item,d.origin,d.commitment,u.display,u.handle FROM loans l
        LEFT JOIN share_modes m ON m.loan=l.id JOIN offers o ON l.offer=o.id
        JOIN direct d ON o.id=d.offer JOIN users u ON u.id=l.borrower WHERE l.id=? AND o.owner=?""",(lid,uid)).fetchone()
    if not row or row["origin"]!=origin:
        raise ValueError("请从开放库存的原仓库处理这笔申请")
    return row


def check_mode(row, payload):
    # 无此字段的旧版只能同意和接收原先约定须归还的物料。
    if payload.get("mode","loan")!=row["mode"]:
        raise ValueError("共享方式不一致，请在新版好友共享页面核对后再确认")


def detail(db, uid, lid, b):
    row = direct_info(db,uid,lid,b.get("origin"))
    check_mode(row,b)
    if row["state"]!="asking" or row["commitment"]:
        raise ValueError("申请状态已更新，请刷新")
    return {k:row[k] for k in (*FIELDS,"item","qty","offer","handle","display","mode")}


def commit(db, uid, lid, b, now):
    row = direct_info(db,uid,lid,b.get("origin"))
    check_mode(row,b)
    receipt = b.get("commitment")
    if not isinstance(receipt,str) or not re.fullmatch("[a-f0-9]{32}", receipt) or row["offer"]!=b.get("offer"):
        raise ValueError("共享确认单无效")
    if row["commitment"]:
        return {"accepted":row["commitment"]==receipt}
    if row["state"]!="asking" or grant(db,uid,row["borrower"])["level"]<2:
        return {"accepted":False}
    if not limit_transfer(db, uid, b, now, [row[k] for k in FIELDS]):
        return {"accepted":False, "stockChanged":True}
    db.execute("UPDATE direct SET commitment=? WHERE offer=?", (receipt,row["offer"]))
    db.execute("UPDATE loans SET state='ready',updated=? WHERE id=?", (now,lid))
    db.execute("INSERT INTO history VALUES(?,?,?,?)",(lid,uid,"ready",now))
    return {"accepted":True}
