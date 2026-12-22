"""公网注册只接受首台设备凭证或站主单次邀请。数据库保存凭证摘要。"""
from dataclasses import dataclass
import hashlib
import re
import secrets
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS site_owner(singleton INTEGER PRIMARY KEY CHECK(singleton=1),uid TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS invitations(id TEXT PRIMARY KEY, issuer TEXT, digest TEXT UNIQUE, expires INTEGER, created INTEGER);
CREATE INDEX IF NOT EXISTS expiry_invite ON invitations(expires);
CREATE INDEX IF NOT EXISTS expiry_session ON sessions(expires);
CREATE INDEX IF NOT EXISTS limit_index ON limits(target, at);
CREATE INDEX IF NOT EXISTS time_index ON limits(at);
"""
LIFETIME = 86400

def fingerprint(key):
    return hashlib.sha256(str(key).strip().encode()).hexdigest()

def admin(db, uid):
    return bool(db.execute("SELECT 1 FROM site_owner WHERE singleton=1 AND uid=?", (uid,)).fetchone())

@dataclass(frozen=True)
class Gate:
    seed_digest: str
    def __post_init__(self):
        if not re.fullmatch(r"[a-f0-9]{64}", self.seed_digest):
            raise ValueError("必须先配置站主开户凭证")

    def verify(self, db, code, now):
        token = fingerprint(code)
        if not db.execute("SELECT 1 FROM site_owner").fetchone():
            if secrets.compare_digest(self.seed_digest, token):
                return None
        else:
            ticket = db.execute("SELECT * FROM invitations WHERE digest=? AND expires>?", (token,now)).fetchone()
            if ticket:
                return ticket
        raise ValueError("邀请无效、已使用或已过期，请索取新邀请")

    def consume(self, db, code, uid, now):
        # 再次检查并在同一写事务中开户、消耗邀请和建立待确认的好友关系。
        ticket = self.verify(db,code,now)
        if ticket is None:
            db.execute("INSERT INTO site_owner VALUES(1,?)", (uid,))
            return
        db.execute("DELETE FROM invitations WHERE id=?", (ticket["id"],))
        a,b = sorted((uid,ticket["issuer"]))
        db.execute("INSERT INTO friends VALUES(?,?,?,'pending')", (a,b,uid))

    def manage(self, db, uid, action, b, now):
        if not admin(db,uid):
            raise ValueError("只有站主可以管理注册邀请")
        db.execute("DELETE FROM invitations WHERE expires<=?",(now,))
        if action=="invite_create":
            if db.execute("SELECT count(*) FROM invitations").fetchone()[0]>=20:
                raise ValueError("已有 20 份有效邀请，请先撤销未使用的邀请")
            secret=secrets.token_urlsafe(24)
            iid=uuid4().hex
            db.execute("INSERT INTO invitations VALUES(?,?,?,?,?)",(iid,uid,fingerprint(secret),now+LIFETIME,now))
            return dict(id=iid,invite=secret,expires=now+LIFETIME)
        if action=="invite_revoke":
            db.execute("DELETE FROM invitations WHERE id=? AND issuer=?",(str(b.get("id")),uid))
            return {}
        return dict(items=[dict(r) for r in db.execute("SELECT id,created,expires FROM invitations WHERE issuer=? ORDER BY created DESC,rowid DESC",(uid,))])
