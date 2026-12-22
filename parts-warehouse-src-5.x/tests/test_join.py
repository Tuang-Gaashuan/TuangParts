"""跨设备注册、好友码与显式切换。仅使用独立的临时仓库及服务。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from _helper import TempData
from test_friends import Client, bridge
from community.hub import Hub
from community.enrollment import Gate, fingerprint
from warehouse import device

SITE="https://demo.example.test"
def create(hub, name, invite=""):
    return hub.run("register",dict(handle=name, password="example-hello", invite=invite))

def message(hub,actor,code):
    try:
        hub.run("add",dict(code=code),actor["token"])
    except ValueError as ex:
        return str(ex)
    raise AssertionError("unexpected friend request")

def test_different_devices_do_not_report_self():
    with TemporaryDirectory() as d:
        one,two=Hub(Path(d)/"a",Gate(fingerprint("setup"))),Hub(Path(d)/"b")
        a,b=create(one,"alice","setup"),create(two,"bob")
        for host,actor,peer,expected in [(one,a,b,"共享站"),(two,b,a,"仅本机")]:
            why=message(host,actor,peer["user"]["code"])
            assert expected in why and "自己" not in why,why
            assert "自己" in message(host,actor,actor["user"]["code"].lower())
            assert not host.run("overview",{},actor["token"])["friends"]

def test_malformed_invite_is_not_a_friend_code():
    with TemporaryDirectory() as d:
        hub=Hub(d)
        a=create(hub,"alice")
        for invalid in ("", "QQQQQQQQQQQQ", "ABCDE", SITE+"/#invite=12345678", a["user"]["code"]+"0"):
            text=message(hub,a,invalid)
            assert "12 位" in text and "自己" not in text,text
        assert not hub.run("overview",{},a["token"])["friends"]

def test_pending_friend_and_member_messages_do_not_duplicate():
    with TemporaryDirectory() as d:
        hub=Hub(d,Gate(fingerprint("demo")))
        a=create(hub,"alice","demo")
        ticket=hub.run("invite_create",{},a["token"])["invite"]
        b=create(hub,"bob",ticket)
        assert "通过" in message(hub,a,b["user"]["code"])
        assert "等待" in message(hub,b,a["user"]["code"])
        f=hub.run("overview",{},a["token"])["friends"]
        assert len(f)==1 and f[0]["state"]=="pending" and f[0]["created_by"]==b["user"]["id"]
        hub.run("accept",dict(id=b["user"]["id"]),a["token"])
        assert "已经是好友" in message(hub,b,a["user"]["code"])
        assert len(hub.run("overview",{},a["token"])["friends"])==1

def test_code_grouping_and_lowercase_accepted():
    with TemporaryDirectory() as d:
        hub=Hub(d)
        a,b=create(hub,"alice"),create(hub,"bob")
        val=b["user"]["code"].lower()
        hub.run("add",dict(code=val[:4]+" "+val[4:8]+"-"+val[8:]),a["token"])
        req=hub.run("overview",{},b["token"])["friends"]
        assert len(req)==1 and req[0]["created_by"]==a["user"]["id"]

def test_optional_site_is_only_an_address_and_never_a_pairing():
    with TempData() as d:
        root=Path(d)
        app=Client(bridge(d))
        p=root/"friends-site.txt"
        for bad in ("","http://site.example",SITE+"/#invite=abcd",SITE+"/path",SITE+"?x=1","https://user@demo.example.test","https://demo.example.test:bad","https://bad host","https://[broken",SITE+"\nmore"):
            p.write_text(bad,encoding="utf8")
            assert not app.act("device").get("suggested")
        p.write_text(SITE+"/\n",encoding="utf8")
        info=app.act("device")
        assert info["suggested"]==SITE and not any(info[k] for k in ("setup","primary","server","saved"))
        with patch.object(device,"site",return_value={"url":"https://owner.example.test","uid":"example"}):
            info=app.act("device")
            assert info["primary"] and not info["suggested"] and info["server"]=="https://owner.example.test"

def test_join_preserves_local_and_does_not_create_a_local_fallback():
    from api import social
    with TempData() as d:
        root=Path(d)
        hub=Hub(root/"sample-hub", Gate(fingerprint("setup")))
        owner=create(hub,"owner","setup")
        ticket=hub.run("invite_create",{},owner["token"])["invite"]
        api=bridge(d)
        me=Client(api,"localdemo")
        me.seed(9)
        target=dict(handle="localdemo",password="Test-localdemo-51",server=SITE,invite=ticket)
        original=social._run
        def run(session,action,payload):
            if session["url"]==SITE:
                return hub.run(action,payload,session.get("token",""))
            return original(session,action,payload)
        with patch.object(social,"_run",run):
            me.act("register",bad=True,**target)
            me.act("register",bad=True,**dict(target,switchFromLocal=True,server=""))
            me.act("register",bad=True,**dict(target,switchFromLocal=True,invite="wrong"))
            assert me.stock()==9 and not me.act("overview")["friends"]
            result=me.act("register",switchFromLocal=True,**target)
            peer=Client(api)
            peer.session=result["session"]
            assert result["user"]["remote"] and not result["user"]["primary"] and result.get("invited")
            assert peer.stock()==0
            assert len(peer.act("overview")["friends"])==1
            assert peer.act("overview")["server"]==SITE
            assert me.act("overview",bad=True)["error"].startswith("账户已过期")
            peer.act("login",switchFromLocal=True,**target,bad=True)
            peer.act("logout")
            local=Client(api,"localdemo",login=True)
            assert local.stock()==9
            assert not local.act("overview")["friends"]
            assert len(hub.run("overview",{},owner["token"])["friends"])==1
