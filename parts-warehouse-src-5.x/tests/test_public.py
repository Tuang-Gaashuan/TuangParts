"""5.2 门户业务回归。所有凭证和库存都来自临时测试库。"""
import json
import secrets
import sqlite3
import time
import os
from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory
from unittest.mock import patch
from _helper import TempData
from community.public import public_app
from community.enrollment import fingerprint
from server import create_app
from warehouse import device

ORIGIN="https://friends.example.test:10000"

class Site:
    def __init__(self,root):
        self.key=secrets.token_urlsafe(32)
        self.app=public_app(Path(root)/"site",ORIGIN,fingerprint(self.key))
        self.http=self.app.test_client()
        self.hub=self.app.extensions["friend_hub"]
        self.password=secrets.token_urlsafe(24)
    def post(self,action,token="",fail=False,**payload):
        h={"Authorization":"Bearer "+token} if token else {}
        r=self.http.post("/v1/"+action,base_url=ORIGIN,headers=h,json=payload)
        result=r.get_json()
        assert bool(result.get("ok"))!=fail, (action,r.status_code,result.get("error"))
        return result
    def register(self,name,key,fail=False,remember=False):
        return self.post("register",handle=name,password=self.password,invite=key,fail=fail,remember_device=remember)
    def invite_friend(self,owner,name):
        t=self.post("invite_create",owner)["invite"]
        friend=self.register(name,t)
        self.post("accept",owner,id=friend["user"]["id"])
        return friend

def test_public_portal_available():
    with TemporaryDirectory() as td:
        s=Site(td)
        r=s.http.get("/",base_url=ORIGIN)
        try:
            assert r.status_code==200 and "好友共享" in r.get_data(as_text=True)
            assert "no-store" in r.headers["Cache-Control"]
            assert r.headers["Referrer-Policy"]=="no-referrer"
            assert s.http.get("/v1/health",base_url=ORIGIN).get_json()["protocol"]==1
        finally:r.close()

def test_public_single_use_invite_and_expiry():
    with TemporaryDirectory() as td:
        s=Site(td)
        root=s.register("host",s.key,remember=True)
        assert root["user"]["admin"] and root["expires"]>time.time()+29*86400
        token=root["token"]
        assert s.post("identity",token)["instance"]==root["instance"]
        s.register("other",s.key,True)
        ticket=s.post("invite_create",token)
        s.post("invite_revoke",token,id=ticket["id"])
        s.register("revoked",ticket["invite"],True)
        ticket=s.post("invite_create",token)
        with closing(s.hub.connect()) as db, db:
            db.execute("UPDATE invitations SET expires=0")
        s.register("expired",ticket["invite"],True)
        ticket=s.post("invite_create",token)
        invited=s.register("friend",ticket["invite"],remember=True)
        assert not invited["user"]["admin"] and invited["remembered"] and invited["expires"]>time.time()+29*86400
        plain=s.post("login",handle="friend",password=s.password)
        assert not plain["remembered"] and plain["expires"]<time.time()+13*3600
        s.register("repeat",ticket["invite"],True)
        assert s.post("invite_list",token)["items"]==[]
        assert s.post("overview",token)["friends"][0]["state"]=="pending"
        s.post("invite_create",invited["token"],fail=True)
        s.post("logout",token)
        s.post("identity",token,fail=True)

def test_public_offline_different_levels_and_persistence():
    with TemporaryDirectory() as td:
        s=Site(td)
        root=s.register("host",s.key)
        t=root["token"]
        a=s.invite_friend(t,"viewer")
        b=s.invite_friend(t,"count")
        part=dict(id="f"*64,name="10kΩ",brand="例",package="0603",spec="1%",available=17)
        o="1"*32
        s.post("grant",t,level=2,id=a["user"]["id"],items=[part],origin=o)
        with closing(s.hub.connect()) as db:
            assert "available" not in db.execute("SELECT payload FROM catalogs").fetchone()[0]
        meta=s.post("overview",t)["catalog"]
        s.post("grant",t,level=3,id=b["user"]["id"],items=[part],origin=o,previous=meta["signature"])
        s.post("logout",t)
        s.http=public_app(Path(td)/"site",ORIGIN,fingerprint(s.key)).test_client()
        view=s.post("overview",a["token"])
        assert "available" not in view["offers"][0]
        assert s.post("overview",b["token"])["offers"][0]["available"]==17
        s.post("inquire",a["token"],owner=root["user"]["id"],id=part["id"],qty=3)
        host=s.post("login",handle="host",password=s.password)["token"]
        assert s.post("overview",host)["loans"][0]["state"]=="asking"
        s.post("pause",host)
        assert not s.post("overview",b["token"])["offers"]
        assert s.post("overview",a["token"])["loans"][0]["state"]=="cancelled"
        assert s.post("overview",host)["catalog"] is None

def test_desktop_owner_pairing_and_explicit_resume():
    if os.name!="nt":return
    with TemporaryDirectory() as td,patch.dict(os.environ,{"LOCALAPPDATA":td,"TUANGPARTS_DATA_DIR":""}):
        s=Site(td)
        path=Path(td)/"desktop"
        path.mkdir()
        device.replace(device.device_path(path),device._protect(json.dumps(dict(url=ORIGIN,instance=s.hub.instance,key=s.key)).encode()))
        def transport(session,action,b):
            return s.hub.run(action,b,session.get("token",""))
        def client():return create_app(path,Path(td)).test_client()
        with patch("api.social._run",transport):
            c=client()
            def call(action,payload=None,session=""):
                r=c.post("/api/social/"+action,json=payload or {},headers={"X-TP-Session":session},
                         environ_overrides={"tuangparts.desktop":True}).get_json()
                assert r["ok"],r.get("error")
                return r
            assert call("device")["setup"]
            r=call("register",dict(handle="host",password=s.password,server=ORIGIN,remember=True,enroll=True))
            assert r["user"]["primary"] and call("device")["saved"]
            assert not device.site(path,path/"data").get("key")
            assert not device.site(path,path/"other")
            assert s.password.encode() not in device.device_path(path).read_bytes()
            c=client()
            owner=call("resume")
            assert owner["user"]["primary"] and owner["user"]["remembered"]
            call("logout",session=owner["session"])
            assert not call("device")["saved"]
