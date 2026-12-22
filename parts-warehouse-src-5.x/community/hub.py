"""按好友的单向授权处理共享箱、精简库存和交接记录。独立应用，不加载个人仓库路由。"""
from contextlib import closing
from community import grants, enrollment, live
from pathlib import Path
import hashlib
import json
import re
import secrets
import sqlite3
import time
from uuid import uuid4

from flask import Flask, request, jsonify
from werkzeug.security import check_password_hash, generate_password_hash


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,handle TEXT UNIQUE NOT NULL,
 display TEXT NOT NULL, password TEXT NOT NULL, code TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(digest TEXT PRIMARY KEY, uid TEXT NOT NULL, expires INT NOT NULL);
CREATE TABLE IF NOT EXISTS friends(a TEXT, b TEXT, created_by TEXT, state TEXT, PRIMARY KEY(a,b));
CREATE TABLE IF NOT EXISTS offers(id TEXT PRIMARY KEY, owner TEXT, name TEXT, brand TEXT,
 package TEXT, spec TEXT, total INT, available INT, closed INT DEFAULT 0, created INT);
CREATE TABLE IF NOT EXISTS loans(id TEXT PRIMARY KEY, offer TEXT, borrower TEXT, qty INT,
 note TEXT, state TEXT, created INT, updated INT);
CREATE TABLE IF NOT EXISTS share_modes(loan TEXT PRIMARY KEY, mode TEXT NOT NULL CHECK(mode IN ('share','loan')));
CREATE TABLE IF NOT EXISTS history(loan TEXT, actor TEXT, state TEXT, at INT);
CREATE TABLE IF NOT EXISTS limits(target TEXT, at INT);
CREATE INDEX IF NOT EXISTS loan_item ON loans(offer);
CREATE INDEX IF NOT EXISTS loan_user ON loans(borrower);
CREATE INDEX IF NOT EXISTS available_item ON offers(owner, closed);
"""
TRANSITIONS = {
    "approve": ("owner", ("requested",), "ready"),
    "reject": ("owner", ("requested","asking","ready"), "rejected"),
    "cancel": ("borrower", ("requested","asking","ready"), "cancelled"),
    "receive": ("borrower", ("ready",), "borrowed"),
    "return": ("borrower", ("borrowed",), "returning"),
    "confirm": ("owner", ("returning",), "returned"),
    "not_yet": ("owner", ("returning",), "borrowed"),
}


def shared_count(db, oid):
    """原始转入量不变。仅把已确认收到的直接共享计为永久转出。"""
    return db.execute("SELECT coalesce(sum(qty),0) FROM loans WHERE offer=? AND state='completed'",(oid,)).fetchone()[0]


def num(v):
    if not re.fullmatch(r"[1-9]\d{0,7}",str(v)):
        raise ValueError("请填写正整数数量")
    return int(v)


def trim(v,n=80):
    return str(v or "").strip()[:n]


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def mutual(db, uid, other):
    a,b=sorted((uid,other))
    return db.execute("SELECT 1 FROM friends WHERE a=? AND b=? AND state='friends'",(a,b)).fetchone()


def user_view(row):
    return {k:row[k] for k in ("id","handle","display","code")}


class Hub:
    def __init__(self, directory, registration=""):
        root=Path(directory)
        root.mkdir(exist_ok=True, parents=True)
        self.path=root/"borrow.sqlite"
        identity = root / "service-id.txt"
        if not identity.exists():
            identity.write_text(uuid4().hex,encoding="utf8")
        self.instance=identity.read_text(encoding="utf8").strip()
        self.registration=registration
        with closing(self.connect()) as db:
            db.executescript(SCHEMA+grants.SCHEMA+enrollment.SCHEMA+live.SCHEMA)

    def connect(self):
        db=sqlite3.connect(self.path,timeout=15)
        db.row_factory=sqlite3.Row
        return db

    def login(self, action, b, client):
        username=trim(b.get("handle")).lower()
        password=str(b.get("password") or "")
        if not re.fullmatch(r"[a-z0-9_]{3,32}", username):
            raise ValueError("账号需 3–32 个英文字母、数字或下划线")
        if not 8<=len(password)<=128:
            raise ValueError("密码长度应为 8–128 位")
        now=int(time.time())
        gate=self.registration if isinstance(self.registration,enrollment.Gate) else None
        with closing(self.connect()) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("DELETE FROM limits WHERE at<?",(now-300,))
                db.execute("DELETE FROM sessions WHERE expires<=?",(now,))
                client=digest("addr-"+str(client))
                if db.execute("SELECT count(*) FROM limits WHERE target=?",(client,)).fetchone()[0]>=30:
                    raise ValueError("尝试过于频繁，请稍后重试")
                db.execute("INSERT INTO limits VALUES (?,?)",(client,now))
            if action=="register":
                if gate:
                    gate.verify(db,b.get("invite",""),now)
                elif self.registration and not secrets.compare_digest(str(b.get("invite","")).strip().encode(),self.registration.encode()):
                    raise ValueError("请向服务创建者索取正确的注册邀请码")
                try:
                    hashed=generate_password_hash(password,method="scrypt")
                    uid=uuid4().hex
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        if gate:
                            gate.consume(db,b.get("invite",""),uid,int(time.time()))
                            if enrollment.admin(db,uid):
                                live.adopt(db,uid)
                        db.execute("INSERT INTO users VALUES(?,?,?,?,?)",(uid,username,trim(b.get("display"),32) or username,
                                    hashed,secrets.token_hex(6).upper()))
                except sqlite3.IntegrityError as e:
                    raise ValueError("账号不可用，请换一个") from e
            row=db.execute("SELECT * FROM users WHERE handle=?",(username,)).fetchone()
            if not row or (action!="register" and not check_password_hash(row["password"],password)):
                raise ValueError("账号或密码错误")
            token=secrets.token_urlsafe(36)
            user=user_view(row)
            if gate:
                user["admin"]=enrollment.admin(db,row["id"])
            # 共享站的站主和受邀成员都可以选择保持登录。局域网和仅本机账号仍用普通会话。
            long_lived=gate is not None and b.get("remember_device") is True
            expires=now+(30*86400 if long_lived else 43200)
            with db:
                db.execute("INSERT INTO sessions VALUES(?,?,?)",(digest(token),row["id"],expires))
            invited=bool(gate and action=="register" and not user.get("admin"))
            return {"token":token,"user":user,"instance":self.instance,"expires":expires,
                    "remembered":long_lived,"invited":invited}

    def run(self,action,b,token="",client="local"):
        if action in ("login","register"):
            return self.login(action,b,client)
        with closing(self.connect()) as db, db:
            # 读操作保持同一个一致快照，不争抢写事务。
            db.execute("BEGIN" if action in ("overview","identity","my_stock","paired_status") else "BEGIN IMMEDIATE")
            now=int(time.time())
            if action in ("paired_status","paired_stock"):
                # 仅已配对的原设备可在站主开户前维护私有清单，注册成功后此入口自动失效。
                if (not isinstance(self.registration,enrollment.Gate) or
                        db.execute("SELECT 1 FROM site_owner").fetchone() or b.get("instance")!=self.instance or
                        not token or not secrets.compare_digest(enrollment.fingerprint(token),self.registration.seed_digest)):
                    raise ValueError("请通过已配对的原电脑或已开通的站主账号同步")
                if action=="paired_status":
                    return live.inventory(db,live.STAGED,summary=True)
                return live.private(db,live.STAGED,b,now)
            me=db.execute("SELECT u.* FROM users u JOIN sessions s ON s.uid=u.id WHERE s.digest=? AND s.expires>?",
                          (digest(token),now)).fetchone()
            if not me:
                raise ValueError("登录已过期，请重新登录")
            uid=me["id"]
            if action=="private_stock":
                return live.private(db,uid,b,now)
            if action=="my_stock":
                return live.inventory(db,uid)
            if action in ("sync_ack","read_pickups"):
                return live.acknowledge(db,uid,b,action=="sync_ack")
            if action=="pickup":
                owner=trim(b.get("owner"))
                if not mutual(db,uid,owner):
                    raise ValueError("只能领用已授权好友的物料")
                return live.pickup(db,uid,dict(b,owner=owner),num(b.get("qty")),trim(b.get("note"),160),now)
            if action=="identity" and isinstance(self.registration,enrollment.Gate):
                expires=db.execute("SELECT expires FROM sessions WHERE digest=?",(digest(token),)).fetchone()[0]
                return dict(user=dict(user_view(me),admin=enrollment.admin(db,uid)),instance=self.instance,expires=expires)
            if action in ("invite_create","invite_list","invite_revoke") and isinstance(self.registration,enrollment.Gate):
                return self.registration.manage(db,uid,action,b,now)
            if action=="logout":
                db.execute("DELETE FROM sessions WHERE digest=?",(digest(token),))
                return {}
            if action=="overview":
                friends = [dict(r) for r in db.execute("""SELECT users.id,display,handle,f.state,f.created_by
                    FROM friends f JOIN users ON users.id=CASE WHEN f.a=? THEN f.b ELSE f.a END
                    WHERE f.a=? OR f.b=? ORDER BY display""",(uid,uid,uid))]
                offers = []
                for r in db.execute("""SELECT o.*, u.display, u.handle, d.offer IS NOT NULL AS direct
                    FROM offers o JOIN users u ON u.id=o.owner LEFT JOIN direct d ON d.offer=o.id
                    WHERE o.closed=0 AND (d.offer IS NULL OR d.commitment IS NOT NULL) AND (owner=? OR (available>0 AND EXISTS (SELECT 1 FROM friends f
                    WHERE f.state='friends' AND ((f.a=? AND f.b=owner) OR (f.b=? AND f.a=owner))))) ORDER BY created DESC""",(uid,uid,uid)):
                    x=dict(r)
                    if x["owner"] != uid:
                        x.pop("total")
                    offers.append(x)
                grants.visible(db,uid,friends,offers,b.get("stockTags"))
                loans=[dict(r) for r in db.execute("""SELECT l.*,coalesce(m.mode,'loan') AS mode,o.owner,o.name,o.brand,o.package,o.spec,
                    p.loan IS NOT NULL AS pickup,p.kind AS pickup_kind,
                    CASE WHEN p.owner=? AND p.seen=0 THEN 1 ELSE 0 END AS unread,
                    EXISTS(SELECT 1 FROM direct d WHERE d.offer=o.id) AS direct,
                    u.display AS owner_name, v.display AS borrower_name, u.handle AS owner_handle,v.handle AS borrower_handle
                    FROM loans l LEFT JOIN share_modes m ON m.loan=l.id LEFT JOIN pickups p ON p.loan=l.id
                    JOIN offers o ON o.id=l.offer JOIN users u ON u.id=o.owner JOIN users v ON v.id=l.borrower
                    WHERE o.owner=? OR l.borrower=? ORDER BY l.updated DESC,l.rowid DESC""",(uid,uid,uid))]
                sent={}
                for row in loans:
                    if row["owner"]==uid and row["state"]=="completed":
                        sent[row["offer"]]=sent.get(row["offer"],0)+row["qty"]
                for o in offers:
                    if o["owner"]==uid:
                        o["shared"]=sent.get(o["id"],0)
                        o["remaining"]=o["total"]-o["shared"]
                user=user_view(me)
                if isinstance(self.registration,enrollment.Gate):
                    user["admin"]=enrollment.admin(db,uid)
                return dict(user=user,friends=friends,offers=offers,loans=loans,catalog=grants.metadata(db,uid),
                            shareModes=True,categorizedStock=True,pickupSync=live.pending(db,uid))
            if action in ("add","accept","remove"):
                if action=="add":
                    raw=str(b.get("code") or "")
                    code=re.sub(r"[\s-]+","",raw).upper()
                    if len(raw)>64 or not re.fullmatch(r"[0-9A-F]{12}",code):
                        raise ValueError("请输入对方的 12 位好友码。注册邀请链接请在登录页使用。")
                    user=db.execute("SELECT id FROM users WHERE code=?",(code,)).fetchone()
                    if not user:
                        if not self.registration:
                            raise ValueError("当前是「仅本机」账号。跨电脑加好友，请先用邀请链接连接同一共享站。")
                        raise ValueError("本共享站没有这个好友码。请确认双方登录同一共享站，本机账号的码不能跨电脑使用。")
                    if user["id"]==uid:
                        raise ValueError("这是你自己的好友码，请填写对方的好友码。")
                    other=user["id"]
                else:
                    other=trim(b.get("id"))
                a,c=sorted((uid,other))
                row=db.execute("SELECT * FROM friends WHERE a=? AND b=?",(a,c)).fetchone()
                if action=="add":
                    if row:
                        if row["state"]=="friends":
                            raise ValueError("你们已经是好友，无需再次申请。")
                        if row["created_by"]==uid:
                            raise ValueError("好友申请已发出，正在等待对方通过。")
                        raise ValueError("对方已经发来申请，请在好友申请中点「通过」。")
                    db.execute("INSERT INTO friends VALUES(?,?,?,'pending')",(a,c,uid))
                elif not row:
                    raise ValueError("关系已改变，请刷新")
                elif action=="accept":
                    if row["created_by"]==uid or row["state"]!="pending":
                        raise ValueError("只能由对方通过申请")
                    db.execute("UPDATE friends SET state='friends' WHERE a=? AND b=?",(a,c))
                else:
                    db.execute("DELETE FROM friends WHERE a=? AND b=?",(a,c))
                    grants.remove(db,uid,other,now)
                    # 交接记录保留，双方仍能处理取消和约定的归还。
                return {}
            oid=trim(b.get("id"))
            if action=="grant":
                if not mutual(db,uid,oid):
                    raise ValueError("仅可对已通过的好友设置权限")
                return grants.set_grant(db,uid,oid,b,now)
            if action=="pause":
                db.execute("DELETE FROM pickup_grants WHERE owner=?",(uid,))
                friends=db.execute("SELECT a,b FROM friends WHERE (a=? OR b=?) AND state='friends'",(uid,uid)).fetchall()
                for row in friends:
                    other=row["b"] if row["a"]==uid else row["a"]
                    db.execute("INSERT OR REPLACE INTO grants VALUES(?,?,0,0,?)",(uid,other,uuid4().hex))
                    grants.stop_pending(db,uid,other,0,now,uid)
                grants.cleanup(db,uid)
                return {"count":len(friends)}
            if action=="snapshot":
                return grants.store(db,uid,b,now)
            # 旧客户端没有约定字段，继续按原来的临时借用处理。新入口不会被旧服务器静默误解。
            mode="loan"
            if action=="apply":
                mode=b.get("mode","share")
                if mode not in ("share","loan") or b.get("kind") not in ("box","stock"):
                    raise ValueError("请选择共享方式和物料来源")
                action="inquire" if b["kind"]=="stock" else "request"
            elif action in ("request","inquire") and b.get("mode","loan")!="loan":
                raise ValueError("请从新版好友共享页面提交申请")
            if action=="inquire":
                owner=trim(b.get("owner"))
                if not mutual(db,uid,owner):
                    raise ValueError("请先添加好友")
                result=grants.inquire(db,uid,owner,oid,num(b.get("qty")),trim(b.get("note"),160),now)
                db.execute("INSERT INTO share_modes VALUES(?,?)",(result["id"],mode))
                return dict(result,mode=mode)
            if action=="direct_detail":
                return grants.detail(db,uid,oid,b)
            if action=="direct":
                return grants.commit(db,uid,oid,b,now)
            if action=="publish":
                if not re.fullmatch("[a-f0-9]{32}",oid) or not trim(b.get("name")):
                    raise ValueError("物料标识或名称无效")
                old=db.execute("SELECT * FROM offers WHERE id=?",(oid,)).fetchone()
                qty=num(b.get("qty"))
                if old:
                    if old["owner"]!=uid or old["total"]!=qty or (old["closed"] and shared_count(db,oid)!=qty):
                        raise ValueError("共享记录冲突，请核对")
                else:
                    if not grants.limit_transfer(db,uid,b,now,[b.get(k,"") for k in grants.FIELDS]):
                        return {"accepted":False,"stockChanged":True}
                    db.execute("INSERT INTO offers VALUES(?,?,?,?,?,?,?,?,0,?)",(oid,uid,trim(b.get("name"),150),
                        trim(b.get("brand")),trim(b.get("package")),trim(b.get("spec"),200),qty,qty,now))
                return {"id":oid}
            if action in ("withdraw","request"):
                offer=db.execute("SELECT * FROM offers WHERE id=?",(oid,)).fetchone()
                if action=="withdraw":
                    if not offer or offer["owner"]!=uid:
                        raise ValueError("只有本人可取回")
                    shared=shared_count(db,oid)
                    remaining=offer["total"]-shared
                    if shared and b.get("partial") is not True:
                        raise ValueError("此批已有部分完成共享，请在新版原仓库中取回剩余数量")
                    if offer["available"]!=remaining or remaining<0:
                        raise ValueError("尚有未完成的共享申请，请先处理")
                    db.execute("UPDATE offers SET closed=1 WHERE id=?",(oid,))
                    return {"id":oid,"qty":remaining,"shared":shared}
                if (not offer or offer["closed"] or not mutual(db,uid,offer["owner"])
                    or grants.grant(db,offer["owner"],uid)["level"]<1
                    or db.execute("SELECT 1 FROM direct WHERE offer=?", (oid,)).fetchone()):
                    raise ValueError("该物料未向你开放")
                qty=num(b.get("qty"))
                if qty>offer["available"]:
                    raise ValueError("可申请数量不足，请刷新")
                if db.execute("SELECT 1 FROM loans WHERE borrower=? AND offer=? AND state IN ('requested','ready')",(uid,oid)).fetchone():
                    raise ValueError("该物料已有待处理申请")
                db.execute("UPDATE offers SET available=available-? WHERE id=?",(qty,oid))
                lid=uuid4().hex
                db.execute("INSERT INTO loans VALUES(?,?,?,?,?,'requested',?,?)",
                           (lid,oid,uid,qty,trim(b.get("note"),160),now,now))
                db.execute("INSERT INTO share_modes VALUES(?,?)",(lid,mode))
                db.execute("INSERT INTO history VALUES(?,?,?,?)",(lid,uid,"requested",now))
                return {"id":lid,"mode":mode}
            if action in TRANSITIONS:
                r=db.execute("""SELECT l.*,o.owner,o.total,coalesce(m.mode,'loan') AS mode FROM loans l
                    JOIN offers o ON l.offer=o.id LEFT JOIN share_modes m ON m.loan=l.id WHERE l.id=?""",(oid,)).fetchone()
                role,states,status=TRANSITIONS[action]
                if not r or r[role]!=uid or r["state"] not in states:
                    raise ValueError("当前账号或共享状态不允许此操作，请刷新")
                if action in ("approve","receive"):
                    grants.check_mode(r,b)
                if action=="approve" and not mutual(db,r["owner"],r["borrower"]):
                    raise ValueError("好友关系已解除，请取消申请")
                if action=="receive" and r["mode"]=="share":
                    status="completed"
                db.execute("UPDATE loans SET state=?,updated=? WHERE id=?",(status,now,oid))
                db.execute("INSERT INTO history VALUES(?,?,?,?)",(oid,uid,status,now))
                if r["state"]=="asking":
                    db.execute("UPDATE offers SET closed=1 WHERE id=?", (r["offer"],))
                elif status in ("rejected","cancelled","returned"):
                    db.execute("UPDATE offers SET available=available+? WHERE id=?",(r["qty"],r["offer"]))
                elif status=="completed" and shared_count(db,r["offer"])==r["total"]:
                    db.execute("UPDATE offers SET closed=1 WHERE id=?",(r["offer"],))
                return {"id":oid,"state":status}
            raise ValueError("未知操作")


def create_hub(directory, registration):
    if not registration:
        raise ValueError("独立服务需要注册邀请码")
    app=Flask("tuangparts-borrow",static_folder=None)
    app.config["MAX_CONTENT_LENGTH"]=24*1024*1024
    hub=Hub(directory,registration)
    app.extensions["friend_hub"]=hub
    app.json.ensure_ascii=False
    @app.get("/v1/health")
    def health():
        return jsonify(app="TuangParts Friends",protocol=1)
    @app.post("/v1/<action>")
    def handle(action):
        try:
            if action not in ("grant","snapshot","private_stock","paired_stock") and (request.content_length or 0)>32768:
                raise ValueError("请求内容过大")
            token=request.headers.get("Authorization","").removeprefix("Bearer ")
            body=request.get_json()
            if not isinstance(body,dict):
                raise ValueError("参数格式错误")
            return jsonify(ok=True,**hub.run(action,body,token,request.remote_addr))
        except ValueError as e:
            return jsonify(ok=False,error=str(e)),400
    return app
