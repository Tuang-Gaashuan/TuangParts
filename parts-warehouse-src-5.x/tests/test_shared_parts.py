"""直接共享和约定归还。仅使用临时仓库、虚拟身份及回环服务。"""
from pathlib import Path
from unittest.mock import patch
import sqlite3
import uuid

from _helper import TempData, item
from test_grants import allow, folder, ordinary, people
from test_public import Site
from api import social
from warehouse import workspace, restore


def publish(owner,n=10):
    key=owner.seed(17)
    owner.act("publish",sub="贴片电阻",key=key,qty=n)
    return owner.act("overview")["offers"][0]["id"]


def test_box_partial_shared_and_temporary_do_not_duplicate_stock():
    with TempData() as d:
        a,b,c=people(d)
        oid=publish(a)
        s=b.act("apply",kind="box",id=oid,qty=4)
        assert s["mode"]=="share"
        loan=c.act("apply",kind="box",id=oid,qty=2,mode="loan")["id"]
        assert a.act("overview")["offers"][0]["available"]==4
        a.act("approve",id=s["id"],bad=True)  # 旧客户端无法错误批准
        a.act("approve",id=s["id"],mode="loan",bad=True)
        a.act("approve",id=s["id"],mode="share")
        c.act("receive",id=s["id"],mode="share",bad=True)
        b.act("receive",id=s["id"],bad=True)
        assert b.act("receive",id=s["id"],mode="share")["state"]=="completed"
        for action in ("return","cancel","receive"):
            b.act(action,id=s["id"],mode="share",bad=True)
        a.act("reject",id=s["id"],bad=True)
        view=a.act("overview")["offers"][0]
        assert (view["available"],view["remaining"],view["shared"],view["total"])==(4,6,4,10)
        assert not set(("shared","remaining","total")) & b.act("overview")["offers"][0].keys()
        assert a.stock()==7 and b.stock()==0
        a.act("withdraw",id=oid,bad=True)
        a.act("approve",id=loan,mode="loan")
        c.act("receive",id=loan,mode="share",bad=True)
        assert c.act("receive",id=loan,mode="loan")["state"]=="borrowed"
        c.act("return",id=loan)
        a.act("confirm",id=loan)
        assert a.act("overview")["offers"][0]["available"]==6
        a.act("withdraw",id=oid)
        a.act("withdraw",id=oid,bad=True)
        assert a.stock()==13 and b.stock()==c.stock()==0
        assert not workspace.read(folder(d,a))["shares"]


def test_direct_share_multibin_preserves_reservations_and_releases_local_record():
    with TempData() as d:
        a,b,c=people(d)
        key=a.seed(7)
        a.call("items/add",{"sub":"贴片电阻","item":item("10k",8,location="private-B")})
        root=folder(d,a)
        holds={"board":{"lines":[dict(sub="贴片电阻",key=key,qty=4)]}}
        workspace.save(root,dict(holds=holds))
        allow(a,b,2)
        allow(a,c,3)
        part=ordinary(b)[0]
        assert "available" not in part
        lid=b.act("apply",kind="stock",id=part["id"],owner=part["owner"],qty=10)["id"]
        a.act("direct_preview",id=lid,bad=True)
        preview=a.act("direct_preview",id=lid,mode="share")
        assert sorted(x["qty"] for x in preview["picks"])==[2,8]
        a.act("direct",id=lid,mode="loan",digest=preview["digest"],bad=True)
        assert a.stock()==15
        a.act("direct",id=lid,mode="share",digest=preview["digest"])
        oid=a.act("overview")["offers"][0]["id"]
        assert a.stock()==5 and ordinary(c)[0]["available"]==1
        assert "private-B" not in str(b.act("overview"))
        b.act("receive",id=lid,mode="share")
        assert not a.act("overview")["offers"]
        assert not a.act("overview")["pending"]
        state=workspace.read(root)
        assert state["holds"]==holds and not state["shares"]
        assert restore.create(str(root))
        a.act("withdraw",id=oid,bad=True)
        b.act("return",id=lid,bad=True)
        assert a.stock()==5 and not b.stock()


def test_box_share_cancellation_and_invalid_mode_leave_counts_intact():
    with TempData() as d:
        a,b,c=people(d)
        oid=publish(a,5)
        for mode in ("",True,None,"unrecognized"):
            b.act("apply",kind="box",id=oid,qty=5,mode=mode,bad=True)
        b.act("apply",kind="invalid",id=oid,qty=5,bad=True)
        b.act("request",id=oid,qty=5,mode="share",bad=True)
        assert a.act("overview")["offers"][0]["available"]==5
        lid=b.act("apply",kind="box",id=oid,qty=5)["id"]
        c.act("apply",kind="box",id=oid,qty=1,bad=True)
        a.act("approve",id=lid,mode="share")
        b.act("cancel",id=lid)
        b.act("receive",id=lid,mode="share",bad=True)
        assert a.act("overview")["offers"][0]["available"]==5
        a.act("withdraw",id=oid)
        assert a.stock()==17


def test_interrupted_partial_withdraw_retries_only_unshared_quantity():
    with TempData() as d:
        a,b,_=people(d)
        oid=publish(a)
        lid=b.act("apply",kind="box",id=oid,qty=6)["id"]
        a.act("approve",id=lid,mode="share")
        b.act("receive",id=lid,mode="share")
        old=social._run
        def drop(s,action,payload):
            result=old(s,action,payload)
            if action=="withdraw":
                raise social.Unavailable("丢失回执")
            return result
        with patch.object(social,"_run",drop):
            assert a.act("withdraw",id=oid)["pending"]
        assert a.stock()==7 and a.act("overview")["pending"]
        a.act("retry",id=oid)
        a.act("retry",id=oid,bad=True)
        assert a.stock()==11 and not workspace.read(folder(d,a))["shares"]


def test_direct_share_lost_confirmation_can_finish_before_retry():
    with TempData() as d:
        a,b,_=people(d)
        a.seed(9)
        allow(a,b,2)
        part=ordinary(b)[0]
        lid=b.act("apply",kind="stock",id=part["id"],owner=a.user["id"],qty=4)["id"]
        preview=a.act("direct_preview",id=lid,mode="share")
        old=social._run
        def drop(s,action,payload):
            result=old(s,action,payload)
            if action=="direct":
                raise social.Unavailable("丢失回执")
            return result
        with patch.object(social,"_run",drop):
            assert a.act("direct",id=lid,mode="share",digest=preview["digest"])["pending"]
        b.act("receive",id=lid,mode="share")
        assert a.stock()==5
        oid=a.act("overview")["pending"][0]["id"]
        a.act("retry",id=oid)
        assert not a.act("overview")["offers"]
        assert not workspace.read(folder(d,a))["shares"] and a.stock()==5


def test_pre_upgrade_record_without_mode_remains_a_loan():
    with TempData() as d:
        a,b,_=people(d)
        oid=publish(a)
        lid=b.act("request",id=oid,qty=4)["id"]
        a.act("approve",id=lid)
        with sqlite3.connect(Path(d)/".friends"/"borrow.sqlite") as db:
            db.execute("DROP TABLE share_modes")
        assert b.act("overview")["loans"][0]["mode"]=="loan"
        b.act("receive",id=lid,mode="share",bad=True)
        b.act("receive",id=lid)
        b.act("return",id=lid)
        a.act("confirm",id=lid)
        a.act("withdraw",id=oid)
        assert a.stock()==17


def test_portal_shared_completion_survives_service_restart():
    with TempData() as d:
        site=Site(d)
        a=site.register("alice",site.key)["token"]
        b=site.invite_friend(a,"bob")["token"]
        oid=uuid.uuid4().hex
        site.post("publish",a,id=oid,name="100nF",qty=8)
        lid=site.post("apply",b,kind="box",id=oid,qty=8)["id"]
        site.post("approve",a,id=lid,mode="share")
        site.post("receive",b,id=lid,mode="share")
        site=Site(d)
        view=site.post("overview",a)
        assert not view["offers"] and view["loans"][0]["state"]=="completed"
        assert site.post("overview",b)["loans"][0]["mode"]=="share"
        site.post("return",b,id=lid,fail=True)
        site.post("withdraw",a,id=oid,fail=True)
        assert site.post("withdraw",a,id=oid,partial=True)["qty"]==0
