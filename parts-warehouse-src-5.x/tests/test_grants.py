"""隔离测试逐人权限、服务端过滤、离线副本、定向共享和取回。"""
from pathlib import Path
from unittest.mock import patch
import sqlite3

from _helper import TempData, item
from test_friends import Client, bridge, connect
from api import social
from warehouse import sharing, workspace


def people(d):
    api=bridge(d)
    a,b,c=[Client(api,k) for k in ("owner","friend1","friend2")]
    connect(a,b)
    connect(a,c)
    return a,b,c


def folder(d,person):
    # 真实登录时的账户目录随服务标识与用户标识区分。
    import hashlib
    base=Path(d)
    instance=(base/".friends"/"service-id.txt").read_text("utf8").strip()
    return base/".accounts"/hashlib.sha256((instance+"/"+person.user["id"]).encode()).hexdigest()[:40]


def allow(a,b,level,cache=False):
    row=next(f for f in a.act("overview")["friends"] if f["id"]==b.user["id"])
    return a.act("grant",id=b.user["id"],rev=row["given"]["rev"],level=level,cache=cache)["grant"]


def ordinary(b):
    return [o for o in b.act("overview")["offers"] if o.get("kind")=="stock"]


def borrow(a,b,qty):
    return b.act("inquire",id=ordinary(b)[0]["id"],owner=a.user["id"],qty=qty,note="用途样本")["id"]


def test_four_visibility_levels_are_directional():
    with TempData() as d:
        a,b,c=people(d)
        key=a.seed(17)
        a.act("publish",sub="贴片电阻",key=key,qty=2)
        before=b.act("overview")
        assert len(before["offers"])==1
        assert before["friends"][0]["given"]["level"]==1
        oid=before["offers"][0]["id"]
        allow(a,b,0,True)
        assert not b.act("overview")["offers"]
        b.act("request",id=oid,qty=1,bad=True)
        assert c.act("overview")["offers"][0]["available"]==2
        rev=allow(a,b,2,True)
        assert "available" not in ordinary(b)[0] and not ordinary(c)
        assert "secret-bin" not in str(ordinary(b)) and "test-private" not in str(ordinary(b))
        with sqlite3.connect(Path(d)/".friends"/"borrow.sqlite") as db:
            assert "available" not in db.execute("SELECT payload FROM catalogs").fetchone()[0]
        allow(a,c,3)
        assert ordinary(c)[0]["available"]==15 and "available" not in ordinary(b)[0]
        assert not ordinary(a)
        a.act("grant",id=b.user["id"],level=3,rev="",bad=True)
        a.act("grant",id=b.user["id"],level=1,rev=rev["rev"])
        assert not ordinary(b)
        b.act("inquire",id=ordinary(c)[0]["id"],owner=a.user["id"],qty=1,bad=True)
        allow(a,c,2)
        with sqlite3.connect(Path(d)/".friends"/"borrow.sqlite") as db:
            assert "available" not in db.execute("SELECT payload FROM catalogs").fetchone()[0]
        a.act("pause")
        assert not b.act("overview")["offers"] and not c.act("overview")["offers"]
        with sqlite3.connect(Path(d)/".friends"/"borrow.sqlite") as db:
            assert db.execute("SELECT count(*) FROM catalogs").fetchone()[0]==0
        assert a.stock()==15


def test_offline_only_visible_fields_expiry_and_downgrade():
    with TempData() as d:
        a,b,c=people(d)
        a.seed()
        connect(c,b)
        c.seed()
        allow(a,b,3,True)
        allow(c,b,3,False)
        assert len(ordinary(b))==2
        root=folder(d,b)
        cache=root/sharing.CACHE
        assert cache.exists()
        def offline(*args):
            raise social.Unavailable("暂时离线")
        with patch.object(social,"_run",offline):
            snap=b.act("overview")
            assert [o["owner"] for o in snap["offers"]]==[a.user["id"]]
            assert snap["offers"][0]["available"]==17
            assert not snap["loans"] and "code" not in str(snap["friends"])
            assert snap["expires"]-snap["saved"]==86400
            b.act("request",id="a",qty=1,bad=True)
            assert b.act("match",needs=[item("10k",10)])["covered"]==1
        allow(a,b,2,True)
        assert "available" not in next(x for x in ordinary(b) if x["owner"]==a.user["id"])
        with patch.object(social,"_run",offline):
            result=b.act("match",needs=[item("10k",1)])
            assert result["covered"]==0 and result["matched"]==1 and result["results"][0]["ask"]
            assert "available" not in b.act("overview")["offers"][0]
        assert sharing.recall(root,b.user["id"],snap["expires"]+20)["offers"]==[]
        assert not cache.exists()
        b.act("overview")
        assert cache.exists()
        allow(a,b,2,False)
        b.act("overview")
        assert not cache.exists()
        allow(a,b,2,True)
        b.act("overview")
        a.act("remove",id=b.user["id"])
        b.act("overview")
        assert not cache.exists()
        connect(a,b)
        assert not ordinary(b) or all(x["owner"]!=a.user["id"] for x in ordinary(b))


def test_direct_request_recheck_and_recover_multibin():
    with TempData() as d:
        a,b,c=people(d)
        key=a.seed(7)
        a.call("items/add",{"sub":"贴片电阻","item":item("10k",8,location="private-B")})
        root=folder(d,a)
        state=workspace.read(root)
        state["holds"]={"board":{"lines":[dict(sub="贴片电阻",key=key,qty=4)]}}
        workspace.save(root,state)
        allow(a,b,2)
        allow(a,c,3)
        assert len(ordinary(c))==1 and ordinary(c)[0]["available"]==11
        lid=borrow(a,b,999)
        a.act("direct_preview",id=lid,bad=True)
        b.act("cancel",id=lid)
        lid=borrow(a,b,10)
        assert not a.act("overview")["offers"] and a.stock()==15
        b.act("direct_preview",id=lid,bad=True)
        a.act("approve",id=lid,bad=True)
        preview=a.act("direct_preview",id=lid)
        assert sorted(x["qty"] for x in preview["picks"])==[2,8]
        a.act("direct",id=lid,digest="wrong",bad=True)
        assert a.stock()==15
        a.act("direct",id=lid,digest=preview["digest"])
        assert a.stock()==5
        oid=a.act("overview")["offers"][0]["id"]
        assert ordinary(c)[0]["available"]==1
        assert "private-B" not in str(b.act("overview")) and "secret-bin" not in str(c.act("overview"))
        b.act("receive",id=lid)
        b.act("return",id=lid)
        a.act("confirm",id=lid)
        assert not any(o["id"]==oid for o in c.act("overview")["offers"])
        c.act("request",id=oid,qty=1,bad=True)
        a.act("withdraw",id=oid)
        assert a.stock()==15
        assert sorted(int(x["qty"]) for x in a.call("table?sub=贴片电阻")["items"])==[7,8]
        assert workspace.read(root)["holds"]==state["holds"]


def test_direct_network_interruption_and_revocation():
    with TempData() as d:
        a,b,c=people(d)
        a.seed(9)
        allow(a,b,2)
        for after in (False,True):
            lid=borrow(a,b,3)
            digest=a.act("direct_preview",id=lid)["digest"]
            old=social._run
            def interrupt(s,action,body):
                if action=="direct":
                    if after:
                        old(s,action,body)
                    raise social.Unavailable("测试网络中断")
                return old(s,action,body)
            with patch.object(social,"_run",interrupt):
                assert a.act("direct",id=lid,digest=digest)["pending"]
            assert a.stock()==6
            oid=a.act("overview")["pending"][0]["id"]
            b.act("cancel",id=lid)
            a.act("retry",id=oid)
            if after:
                assert a.stock()==6
                a.act("withdraw",id=oid)
            assert a.stock()==9
            a.act("retry",id=oid,bad=True)
        lid=borrow(a,b,1)
        allow(a,b,1)
        assert next(x for x in a.act("overview")["loans"] if x["id"]==lid)["state"]=="cancelled"
        a.act("direct_preview",id=lid,bad=True)
        assert a.stock()==9
