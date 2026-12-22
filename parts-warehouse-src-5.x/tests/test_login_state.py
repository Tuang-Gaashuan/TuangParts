"""使用临时 HTTPS 共享站和本机档案，验证重开、失效、断网和主动退出。"""
from contextlib import contextmanager, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import time

from _helper import ROOT
from test_friends import Client
from test_public import Site, ORIGIN
from server import create_app
from bridge import Bridge
from api import social
from warehouse import device


@contextmanager
def desktops():
    with TemporaryDirectory() as td,patch.dict(os.environ,{"LOCALAPPDATA":td,"TUANGPARTS_DATA_DIR":""}):
        site=Site(td)
        owner=site.register("host",site.key)
        site.invite_friend(owner["token"],"viewer")
        folder=Path(td)/"desktop"
        folder.mkdir()
        def connect():
            return Client(Bridge(create_app(folder,Path(ROOT)/"web"),lambda:folder/"data"))
        def transport(s,action,payload):
            assert s["url"]==ORIGIN
            return site.hub.run(action,payload,s.get("token",""))
        def login(handle="viewer",remember=True):
            c=connect()
            result=c.act("login",handle=handle,password=site.password,server=ORIGIN,remember=remember)
            c.session=result["session"]
            c.user=result["user"]
            return c
        with patch.object(social,"_run",transport):
            yield site,folder,owner,connect,login


def test_reopen_friend_and_owner_exact_warehouse():
    if os.name!="nt":return
    with desktops() as (s,app,owner,connect,login):
        root=app/"data"
        device.pair(app,root,dict(url=ORIGIN,instance=s.hub.instance),owner["user"]["id"])
        connect().seed(9)
        c=login()
        assert c.user["remembered"] and not c.user["primary"]
        c.seed(19)
        assert not device.site(app,root).get("remember")
        assert device.login_path(app,root).is_file()
        assert s.password.encode() not in device.login_path(app,root).read_bytes()
        assert not device.remembered(app,app/"other") and not device.remembered(app.parent,root)
        for _ in range(3):
            b=connect()
            status=b.act("device")
            assert status["saved"] and not status["savedPrimary"] and "token" not in str(status)
            r=b.act("resume")
            assert r["user"]==c.user and "token" not in r
            b.session=r["session"]
            assert b.stock()==19 and len(b.act("overview")["friends"])==1
        host=login("host")
        assert host.user["primary"] and host.stock()==9 and host.act("device")["savedPrimary"]
        # 旧窗口退出不能清掉新的站主登录。
        c.act("logout")
        assert connect().act("resume")["user"]==host.user
        assert not device.login_path(app,root).exists()
        host.act("logout")
        assert not connect().act("device")["saved"]
        assert not connect().act("resume",bad=True)["ok"]
        assert connect().stock()==9


def test_reconnect_interruption_and_expiry():
    if os.name!="nt":return
    with desktops() as (s,app,owner,connect,login):
        c=login()
        for error in (social.Unavailable("临时断网"),ValueError("操作太频繁，请稍后再试")):
            with patch.object(social,"_run",side_effect=error):
                connect().act("resume",bad=True)
            assert connect().act("device")["saved"]
            assert connect().act("resume")["user"]==c.user
        with closing(s.hub.connect()) as db, db:
            db.execute("UPDATE sessions SET expires=0 WHERE uid=?",(c.user["id"],))
        assert "过期" in connect().act("resume",bad=True)["error"]
        assert not connect().act("device")["saved"]
        assert connect().act("resume",bad=True)["error"]=="本机没有保持登录的账号"


def test_keep_off_logout_during_outage_and_forget():
    if os.name!="nt":return
    with desktops() as (s,app,owner,connect,login):
        assert not login(remember=False).user["remembered"]
        assert not connect().act("device")["saved"]
        c=login()
        with patch.object(social,"_run",side_effect=social.Unavailable("临时断网")):
            c.act("logout")
        assert not connect().act("device")["saved"]
        login()
        connect().act("forget")
        assert not connect().act("device")["saved"]
        login()
        login(remember=False)
        assert not connect().act("device")["saved"]


def test_storage_failure_still_signs_in_without_remembering():
    if os.name!="nt":return
    with desktops() as (s,app,owner,connect,login):
        with patch.object(device,"save_login",side_effect=OSError("测试设备不可写")):
            c=login()
        assert not c.user["remembered"] and not connect().act("device")["saved"]
        assert len(c.act("overview")["friends"])==1


def test_logout_offline_warehouse_cancels_same_saved_login():
    if os.name!="nt":return
    with desktops() as (s,app,owner,connect,login):
        c=login()
        c.seed(23)
        c.act("local_set",passphrase=s.password)
        b=connect()
        pid=b.act("local_list")["profiles"][0]["id"]
        b.session=b.act("local_open",id=pid,passphrase=s.password)["session"]
        assert b.stock()==23
        b.act("logout")
        assert not connect().act("device")["saved"]


def test_login_record_bound_to_original_instance_and_account():
    if os.name!="nt":return
    with desktops() as (s,app,owner,connect,login):
        expected=login()
        for info in (dict(user=owner["user"],instance=s.hub.instance),dict(user=expected.user,instance="other")):
            with patch.object(social,"_run",return_value=dict(info,expires=time.time()+8000)):
                assert "不匹配" in connect().act("resume",bad=True)["error"]
        assert connect().act("resume")["user"]==expected.user
        # 非桌面、非同源的调试客户端不继承桌面身份。
        other=create_app(app,Path(ROOT)/"web").test_client()
        assert not other.post("/api/social/device",json={}).get_json()["saved"]
        assert not other.post("/api/social/resume",json={}).get_json()["ok"]


def test_web_login_cookie_expiry_and_browser_tab_change():
    with TemporaryDirectory() as td:
        s=Site(td)
        host=s.register("host",s.key)
        s.invite_friend(host["token"],"viewer")
        def web(action,view="",**data):
            return s.http.post("/v1/web/"+action,base_url=ORIGIN,headers={
                "Origin":ORIGIN,"X-TP-Portal":"1","X-TP-View":view
            },json=data)
        assert not web("identity").get_json()["user"]
        result=web("login",handle="viewer",password=s.password,remember_device=True)
        data=result.get_json()
        assert data["remembered"] and "token" not in data
        assert all(t in result.headers["Set-Cookie"] for t in ("Secure","HttpOnly","SameSite=Strict","Max-Age=2592000","Path=/"))
        assert web("identity").get_json()["user"]==data["user"]
        assert web("overview",data["view"]).get_json()["user"]["id"]==data["user"]["id"]
        assert s.http.post("/v1/overview",base_url=ORIGIN,json={}).status_code==401
        assert s.http.post("/v1/web/identity",base_url=ORIGIN,json={}).status_code==403
        other=web("login",handle="host",password=s.password,remember_device=True).get_json()
        assert web("overview",data["view"]).status_code==401
        assert web("logout",data["view"]).status_code==401
        assert web("identity").get_json()["user"]["id"]==other["user"]["id"]
        assert web("logout",other["view"]).get_json()["ok"]
        assert not web("identity").get_json()["user"]
        once=web("login",handle="viewer",password=s.password,remember_device=False)
        assert not once.get_json()["remembered"] and "Max-Age=" not in once.headers["Set-Cookie"]
        assert web("overview",once.get_json()["view"]).get_json()["ok"]
        assert not web("identity").get_json()["user"]
        renewed=web("login",handle="viewer",password=s.password,remember_device=True).get_json()
        with closing(s.hub.connect()) as db,db:
            db.execute("UPDATE sessions SET expires=0")
        assert not web("identity").get_json()["user"]
        assert web("overview",renewed["view"]).status_code==401
