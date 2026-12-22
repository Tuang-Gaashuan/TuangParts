"""只使用临时目录和虚拟身份。"""
from _helper import TempData, ROOT, item
from bridge import Bridge
from server import create_app
from community.hub import Hub
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import os, uuid


class Client:
    def __init__(self,bridge,handle="",server="",invite="",login=False):
        self.b=bridge
        self.session=""
        if handle:
            response=self.act("login" if login else "register",handle=handle,display=handle+"测试",password="Test-"+handle+"-51",server=server,invite=invite)
            self.session=response["session"]
            self.user=response["user"]

    def call(self,path,body=None,bad=False):
        r=self.b.request("GET" if body is None else "POST", "/api/"+path,body,session=self.session)
        assert r.get("ok") is not bad,r
        return r

    def act(self,action,bad=False,**kwargs):
        return self.call("social/"+action,kwargs,bad)

    def stock(self):
        return self.call("dashboard")["stats"]["qty"]

    def seed(self,qty=17):
        self.call("items/add",{"sub":"贴片电阻","item":item("10k",qty,location="secret-bin",note="test-private")})
        return self.call("table?sub=贴片电阻")["items"][0]["key"]


def bridge(d):
    return Bridge(create_app(d,Path(ROOT)/"web"),lambda:d)


def connect(a,b):
    a.act("add",code=b.user["code"])
    a.act("accept",id=b.user["id"],bad=True)
    b.act("accept",id=a.user["id"])


def test_friends_loan_cycle():
    with TempData() as d:
        api=bridge(d)
        guest=Client(api)
        guest.seed(2)
        a,b,c=[Client(api,x) for x in ("alice","ben","chris")]
        key=a.seed()
        assert a.stock()==17 and guest.stock()==2 and b.stock()==0
        a.act("publish",sub="贴片电阻",key=key,qty=10)
        assert a.stock()==7 and not b.act("overview")["offers"]
        connect(a,b)
        offer=b.act("overview")["offers"][0]
        assert offer["available"]==10 and not ("total" in offer or "secret-bin" in str(offer) or "test-private" in str(offer))
        oid=offer["id"]
        c.act("request",id=oid,qty=1,bad=True)
        loan=b.act("request",id=oid,qty=4,note="样板")["id"]
        assert a.act("overview")["offers"][0]["available"]==6
        a.act("withdraw",id=oid,bad=True)
        b.act("request",id=oid,qty=1,bad=True)
        b.act("approve",id=loan,bad=True)
        b.act("receive",id=loan,bad=True)
        a.act("approve",id=loan)
        b.act("receive",id=loan)
        assert b.stock()==0
        b.act("return",id=loan)
        a.act("not_yet",id=loan)
        b.act("return",id=loan)
        a.act("remove",id=b.user["id"])
        assert b.act("overview")["offers"]==[]
        a.act("confirm",id=loan)
        a.act("confirm",id=loan,bad=True)
        assert a.act("overview")["offers"][0]["available"]==10
        a.act("withdraw",id=oid)
        a.act("withdraw",id=oid,bad=True)
        assert a.stock()==17 and b.stock()==0 and guest.stock()==2
        a.act("logout")
        a.call("dashboard",bad=True)
        assert Client(api,"alice",login=True).stock()==17


def test_pending_sync_and_retry():
    with TempData() as d:
        a=Client(bridge(d),"alice")
        key=a.seed(5)
        from api import social
        run=social._run
        def offline(s,action,b):
            res=run(s,action,b)
            if action in ("publish","withdraw"):
                raise ValueError("测试丢失回执")
            return res
        with patch.object(social,"_run",offline):
            assert a.act("publish",sub="贴片电阻",key=key,qty=3)["pending"]
        assert a.stock()==2
        oid=a.act("overview")["pending"][0]["id"]
        a.act("retry",id=oid)
        assert len(a.act("overview")["offers"])==1
        a.call("data/clear",{"scope":"all"},bad=True)
        with patch.object(social,"_run",offline):
            assert a.act("withdraw",id=oid)["pending"]
        assert a.stock()==2
        a.act("retry",id=oid)
        assert a.stock()==5
        a.act("retry",id=oid,bad=True)


def test_competing_requests():
    with TempData() as d:
        h=Hub(d)
        a,b,c=[h.run("register",dict(handle=k,password="test-account-"+k)) for k in ("alice","bob","cara")]
        for person in [b,c]:
            h.run("add",dict(code=a["user"]["code"]),person["token"])
            h.run("accept",dict(id=person["user"]["id"]),a["token"])
        i=uuid.uuid4().hex
        h.run("publish",dict(id=i,name="1k",qty=5),a["token"])
        def request(p):
            try:
                return (p,h.run("request",dict(id=i,qty=4),p["token"])["id"])
            except ValueError:
                return None
        with ThreadPoolExecutor(2) as pool:
            res=list(filter(None,pool.map(request,[b,c])))
        assert len(res)==1 and h.run("overview",{},a["token"])["offers"][0]["available"]==1
        person,loan=res[0]
        h.run("cancel",dict(id=loan),person["token"])
        assert h.run("overview",{},a["token"])["offers"][0]["available"]==5
