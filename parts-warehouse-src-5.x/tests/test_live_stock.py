"""离线领用、云端一致性和站主开户前的私有同步。"""
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from pathlib import Path
import os

from _helper import TempData, item
from test_grants import people, folder, ordinary, allow
from test_friends import connect, Client, bridge
from test_public import Site, ORIGIN
from api import social
from warehouse import workspace, device, sharing


def permission(a,b,level=3,pickup=True,cache=False):
    f=next(f for f in a.act("overview")["friends"] if f["id"]==b.user["id"])
    return a.act("grant",id=b.user["id"],level=level,rev=f["given"]["rev"],pickup=pickup,cache=cache)


def take(o,qty,mode="share"):
    return dict(id=o["id"],owner=o["owner"],kind=o.get("kind","box"),qty=qty,
                mode=mode,requestId=uuid.uuid4().hex)


def test_owner_offline_real_time_stock_and_notification():
    with TempData() as d:
        a,b,c=people(d)
        a.seed(18)
        permission(a,b)
        allow(a,c,3)
        p=ordinary(b)[0]
        assert p["pickup"] and not ordinary(c)[0]["pickup"]
        c.act("pickup",bad=True,**take(p,3))
        a.act("logout")
        receipt=take(p,6)
        result=b.act("pickup",**receipt)
        assert result["state"]=="completed"
        assert b.act("pickup",**receipt)["id"]==result["id"]
        b.act("pickup",bad=True,**dict(receipt,qty=8))
        assert ordinary(c)[0]["available"]==12
        assert not b.act("overview")["loans"][0]["unread"]
        a=Client(bridge(d),"owner",login=True)
        assert a.stock()==18
        update=a.act("overview")
        assert update["stockChanged"]==1 and a.stock()==12
        assert update["loans"][0]["unread"] and update["loans"][0]["pickup"]
        assert a.act("my_stock")["quantity"]==12
        b.act("read_pickups",ids=[result["id"]],bad=True)
        a.act("read_pickups",ids=[result["id"]])
        assert not a.act("overview")["loans"][0]["unread"] and a.stock()==12
        assert not b.stock() and not c.stock() and not c.act("overview")["loans"]
        b.act("return",id=result["id"],bad=True)


def test_pickup_permission_revoke_and_stale_view():
    with TempData() as d:
        a,b,c=people(d)
        key=a.seed(7)
        a.act("publish",sub="贴片电阻",key=key,qty=3)
        o=b.act("overview")["offers"][0]
        b.act("pickup",**take(o,1),bad=True)
        permission(a,b,1,True,True)
        assert b.act("overview")["offers"][0]["pickup"]
        assert "pickup" not in sharing.recall(folder(d,b),b.user["id"])["offers"][0]
        assert not ordinary(b)
        c.act("pickup",bad=True,**take(o,1))
        a.act("pause")
        b.act("pickup",bad=True,**take(o,1))
        permission(a,b)
        part=ordinary(b)[0]
        allow(a,b,2)
        b.act("pickup",bad=True,**take(part,1))
        assert "available" not in ordinary(b)[0]
        permission(a,b)
        a.act("remove",id=b.user["id"])
        connect(a,b)
        b.act("pickup",bad=True,**take(part,1))
        b.act("pickup",bad=True,**take(o,1))
        assert a.stock()==4
        assert not a.act("overview")["loans"]


def test_cloud_box_partial_and_optional_temporary_stock():
    with TempData() as d:
        a,b,_=people(d)
        key=a.seed(15)
        a.act("publish",sub="贴片电阻",key=key,qty=6)
        permission(a,b)
        box=next(o for o in b.act("overview")["offers"] if not o.get("kind"))
        assert b.act("pickup",**take(box,4))["state"]=="completed"
        assert a.stock()==9
        a.act("withdraw",id=box["id"])
        assert a.stock()==11
        a.act("overview")
        res=b.act("pickup",**take(ordinary(b)[0],5,"loan"))
        assert res["state"]=="borrowed"
        b.act("return",id=res["id"])
        a.act("confirm",id=res["id"])
        current=a.act("overview")
        assert a.stock()==6 and len(current["offers"])==1
        assert current["offers"][0]["direct"] and current["offers"][0]["local"]
        a.act("withdraw",id=current["offers"][0]["id"])
        assert a.stock()==11
        assert not workspace.read(folder(d,a)).get("shares")


def test_conflict_preserves_reservations_and_prevents_stale_republish():
    with TempData() as d:
        a,b,_=people(d)
        key=a.seed(12)
        permission(a,b)
        p=ordinary(b)[0]
        b.act("pickup",**take(p,7))
        root=folder(d,a)
        state=workspace.read(root)
        state["holds"]={"board":{"lines":[dict(sub="贴片电阻",key=key,qty=8)]}}
        workspace.save(root,state)
        view=a.act("overview",force=True)
        assert view["syncIssues"] and not view["stockChanged"] and a.stock()==12
        assert not ordinary(b)
        b.act("pickup",bad=True,**take(p,1))
        state["holds"]={}
        workspace.save(root,state)
        assert a.act("overview")["stockChanged"]==1
        assert a.stock()==5 and ordinary(b)[0]["available"]==5


def test_cloud_lost_ack_duplicate_and_full_consumption():
    with TempData() as d:
        a,b,_=people(d)
        a.seed(5)
        a.call("items/add",{"sub":"贴片电阻","item":item("10k",4,location="private-B")})
        permission(a,b)
        p=ordinary(b)[0]
        b.act("pickup",**take(p,9))
        assert not ordinary(b)
        old=social._run
        def lost(s,action,payload):
            if action=="sync_ack":
                raise social.Unavailable("模拟离线")
            return old(s,action,payload)
        with patch.object(social,"_run",lost):
            assert a.act("overview")["stockChanged"]==1
            assert a.act("overview")["stockChanged"]==0
        assert a.stock()==0 and not ordinary(b)
        a.act("overview")
        assert not a.act("overview").get("syncIssues") and a.stock()==0
        assert len(workspace.read(folder(d,a))["cloud_receipts"])==1


def test_concurrent_cloud_pickups_and_replay():
    with TempData() as d:
        site=Site(d)
        owner=site.register("owner",site.key)
        a=owner["token"]
        b,c=[site.invite_friend(a,n) for n in ("bob","chris")]
        h=site.hub
        part=dict(id="f"*64,name="10kΩ",available=8)
        for f in (b,c):
            old=h.run("overview",{},a)["catalog"] or {}
            h.run("grant",dict(level=3,id=f["user"]["id"],pickup=True,items=[part],origin="1"*32,
                   previous=old.get("signature","")),a)
        o=h.run("overview",{},b["token"])["offers"][0]
        def consume(pair):
            r,t=pair
            try:return h.run("pickup",r,t)
            except ValueError:return None
        arr=[(take(o,5),f["token"]) for f in (b,c)]
        with ThreadPoolExecutor(2) as pool:
            assert sum(bool(x) for x in pool.map(consume,arr))==1
        assert h.run("my_stock",{},a)["quantity"]==3
        dup=(take(o,3),b["token"])
        with ThreadPoolExecutor(2) as pool:
            assert len({x["id"] for x in pool.map(consume,[dup,dup])})==1
        assert not h.run("my_stock",{},a)["items"]
        assert len(h.run("overview",{},a)["loans"])==2


def test_private_paired_before_owner_registration_and_explicit_access():
    with TempData() as d,patch.dict(os.environ,{"LOCALAPPDATA":d}):
        site=Site(d)
        instance=site.hub.instance
        site.post("paired_status","wrong",instance=instance,fail=True)
        site.post("paired_stock",site.key,instance="invalid",enabled=True,fail=True)
        conf=dict(url=ORIGIN,instance=instance,key=site.key)
        def transport(s,action,b):
            return site.hub.run(action,b,s.get("token",""))
        with patch.object(device,"site",return_value=conf),patch.object(social,"_run",transport):
            desk=Client(bridge(d))
            desk.seed(23)
            assert not desk.act("paired_sync")["enabled"]
            pre=desk.act("paired_sync",enabled=True)
            assert pre["quantity"]==23 and pre["count"]==1 and "items" not in pre
            desk.seed(2)
            assert desk.act("paired_sync")["quantity"]==25
        a=site.register("owner",site.key)["token"]
        site.post("paired_status",site.key,instance=instance,fail=True)
        mine=site.post("my_stock",a)
        assert mine["quantity"]==25 and mine["catalog"]["private"]
        assert "secret-bin" not in str(mine) and "test-private" not in str(mine)
        b=site.invite_friend(a,"viewer")["token"]
        assert not site.post("overview",b)["offers"] and not site.post("my_stock",b)["items"]
        site.post("private_stock",a,enabled=False)
        assert not site.post("my_stock",a)["items"]
