"""授权领用和私有云库存。所有写入与好友服务共用一个 SQLite 写事务。"""
import json
import re
from uuid import uuid4

from community import grants

STAGED = "@paired"  # 正式用户 ID 为 32 位十六进制，不会与这个私有占位符重复。
SCHEMA = """
CREATE TABLE IF NOT EXISTS private_stock(owner TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS pickups(
 viewer TEXT, request TEXT, loan TEXT UNIQUE NOT NULL, owner TEXT NOT NULL,
 kind TEXT NOT NULL, item TEXT NOT NULL, origin TEXT NOT NULL,
 synced INTEGER NOT NULL, seen INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(viewer,request));
CREATE INDEX IF NOT EXISTS pending_pickups ON pickups(owner,synced);
"""


def adopt(db,uid):
    """站主首次注册和私有清单认领在同一事务内完成。"""
    db.execute("UPDATE private_stock SET owner=? WHERE owner=?", (uid,STAGED))
    db.execute("UPDATE catalogs SET owner=? WHERE owner=?", (uid,STAGED))


def private(db,uid,b,now):
    if b.get("enabled") is True:
        if b.get("previous") and not grants.metadata(db,uid):
            raise ValueError("同步已停止，刷新后再开启")
        db.execute("INSERT OR IGNORE INTO private_stock VALUES(?)",(uid,))
        grants.store(db,uid,b,now,first=True)
    elif b.get("enabled") is False:
        db.execute("DELETE FROM private_stock WHERE owner=?",(uid,))
        grants.cleanup(db,uid)
    else:
        raise ValueError("请选择是否同步私有库存")
    return inventory(db,uid,summary=True)


def inventory(db,uid,summary=False):
    meta=grants.metadata(db,uid)
    if not meta:
        return dict(catalog=None,count=0,quantity=0,items=[])
    items=json.loads(db.execute("SELECT payload FROM catalogs WHERE owner=?",(uid,)).fetchone()[0])
    return dict(catalog=meta,count=len(items),
                quantity=sum(row["available"] for row in items) if meta["level"]==3 else None,
                items=[] if summary else items)


def pickup(db,uid,b,qty,note,now):
    """已核实好友关系。必须重新读取授权和可用数，不能信任网页缓存。"""
    token=b.get("requestId")
    kind,mode,owner,item=b.get("kind"),b.get("mode","share"),b["owner"],b.get("id")
    if (not isinstance(token,str) or not re.fullmatch("[a-f0-9]{32}",token) or
            kind not in ("box","stock") or mode not in ("share","loan") or not isinstance(item,str)):
        raise ValueError("请从共享清单重新选择领用方式")
    old=db.execute("""SELECT p.*,l.state,l.qty,l.note,m.mode FROM pickups p JOIN loans l ON l.id=p.loan
        JOIN share_modes m ON m.loan=p.loan WHERE p.viewer=? AND p.request=?""",(uid,token)).fetchone()
    if old:
        if tuple(old[k] for k in ("kind","mode","owner","item","qty","note"))!=(kind,mode,owner,item,qty,note):
            raise ValueError("该次领用已经登记，请刷新记录")
        return dict(id=old["loan"],mode=mode,state=old["state"],replayed=True)
    permission=grants.grant(db,owner,uid)
    if not permission["pickup"] or (kind=="stock" and permission["level"]!=3):
        raise ValueError("好友未开放直接领用或已收回权限，请刷新")
    if kind=="stock":
        row=db.execute("SELECT origin,payload FROM catalogs WHERE owner=?",(owner,)).fetchone()
        if not row:
            raise ValueError("好友库存已停止共享，请刷新")
        origin=row["origin"]
        items=json.loads(row["payload"])
        part=next((p for p in items if p["id"]==item),None)
        if not part or qty>part.get("available",0):
            raise ValueError("可用数量已变化，请刷新后核对")
        if db.execute("""SELECT 1 FROM loans l JOIN direct d ON d.offer=l.offer JOIN offers o ON o.id=l.offer
                WHERE o.owner=? AND l.borrower=? AND d.item=? AND l.state IN ('asking','ready')""",
                (owner,uid,item)).fetchone():
            raise ValueError("该物料有待处理的申请，请先核对共享记录")
        part["available"]-=qty
        grants._save(db,owner,origin,now,[p for p in items if p["available"]>0])
        oid=uuid4().hex
        db.execute("INSERT INTO offers VALUES(?,?,?,?,?,?,?,0,?,?)",
                   (oid,owner,*(part[k] for k in grants.FIELDS),qty,int(mode=="share"),now))
        db.execute("INSERT INTO direct VALUES(?,?,?,?)",(oid,item,origin,uuid4().hex))
    else:
        origin=""
        oid=item
        if db.execute("SELECT 1 FROM loans WHERE borrower=? AND offer=? AND state IN ('requested','ready')",
                      (uid,oid)).fetchone():
            raise ValueError("该批物料有待处理的申请，请先核对共享记录")
        changed=db.execute("""UPDATE offers SET available=available-? WHERE id=? AND owner=? AND closed=0
             AND available>=? AND NOT EXISTS (SELECT 1 FROM direct WHERE offer=?)""",(qty,oid,owner,qty,oid))
        if changed.rowcount!=1:
            raise ValueError("共享箱数量已变化，请刷新后核对")
    lid=uuid4().hex
    state="completed" if mode=="share" else "borrowed"
    db.execute("INSERT INTO loans VALUES(?,?,?,?,?,?,?,?)",(lid,oid,uid,qty,note,state,now,now))
    db.execute("INSERT INTO share_modes VALUES(?,?)",(lid,mode))
    db.execute("INSERT INTO history VALUES(?,?,?,?)",(lid,uid,state,now))
    db.execute("""INSERT INTO pickups(viewer,request,loan,owner,kind,item,origin,synced)
               VALUES(?,?,?,?,?,?,?,?)""",(uid,token,lid,owner,kind,item,origin,int(kind=="box")))
    if kind=="box" and mode=="share":
        db.execute("""UPDATE offers SET closed=1 WHERE id=? AND total=(
                   SELECT coalesce(sum(qty),0) FROM loans WHERE offer=? AND state='completed')""",(oid,oid))
    return dict(id=lid,state=state,mode=mode)


def pending(db,uid):
    return [dict(r) for r in db.execute("""SELECT p.loan,p.item,p.origin,l.offer,l.qty,m.mode,
            o.name,o.brand,o.package,o.spec,u.handle FROM pickups p JOIN loans l ON l.id=p.loan
            JOIN offers o ON o.id=l.offer JOIN users u ON u.id=p.viewer JOIN share_modes m ON m.loan=l.id
            WHERE p.owner=? AND p.synced=0 ORDER BY p.rowid""",(uid,))]


def acknowledge(db,uid,b,sync):
    ids=b.get("ids")
    if not isinstance(ids,list) or not 1<=len(ids)<=500 or any(
            not isinstance(k,str) or not re.fullmatch("[a-f0-9]{32}",k) for k in ids):
        raise ValueError("领用记录格式无效")
    origin=b.get("origin")
    if sync and (not isinstance(origin,str) or not re.fullmatch("[a-f0-9]{32}",origin)):
        raise ValueError("请从原仓库同步")
    for lid in ids:
        result=(db.execute("UPDATE pickups SET synced=1 WHERE owner=? AND loan=? AND origin=?",(uid,lid,origin))
                if sync else db.execute("UPDATE pickups SET seen=1 WHERE owner=? AND loan=?",(uid,lid)))
        if result.rowcount!=1:
            raise ValueError("领用记录不属于当前仓库")
    return dict(count=len(ids))
