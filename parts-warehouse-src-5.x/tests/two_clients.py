"""Two independent inventories, same loopback TLS service. No device network exposure."""
import os,sys,subprocess,tempfile,time,socket
from pathlib import Path
import httpx
base=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base))
from community.controller import Controller
from warehouse.app_version import VERSION
os.environ.pop("TUANGPARTS_DATA_DIR",None)
exe=sys.argv[1:] or [sys.executable,str(base/"app.py")]
def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]

class Desktop:
    def __init__(self,path):
        self.path=path
        port=free()
        self.proc=subprocess.Popen(exe+["--no-window","--data-dir",str(path),"--port",str(port)],cwd=base,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.client=httpx.Client(base_url=f"http://127.0.0.1:{port}/api/",trust_env=False,timeout=45)
        self.token=""
        for i in range(100):
            if self.proc.poll()!=None:raise RuntimeError("desktop quit")
            try:
                assert self.client.get("health").json()["version"]==VERSION
                break
            except httpx.ConnectError:time.sleep(.1)
        else:raise RuntimeError("desktop timed out")
    def close(self):
        self.client.close()
        if self.proc.poll()==None:self.proc.terminate()
        self.proc.wait(10)
    def send(self,path,body=None,bad=False):
        h={"X-TP-Session":self.token} if self.token else {}
        r=(self.client.post(path,json=body,headers=h) if body!=None else self.client.get(path,headers=h)).json()
        assert bool(r["ok"])!=bad,r.get("error","unexpected result")
        return r
    def a(self,action,bad=False,**kw):
        return self.send("social/"+action,kw,bad=bad)
    def login(self,action,**kw):
        self.token=""
        res=self.a(action,**kw)
        self.token=res["session"];self.user=res["user"]
        return self.user
    def stock(self):
        return self.send("dashboard")["stats"]["qty"]
    def logout(self):self.a("logout");self.token=""

with tempfile.TemporaryDirectory(dir=base,ignore_cleanup_errors=True) as td:
    td=Path(td)
    ss=Controller(td/"host")
    port=free()
    c=ss.start("127.0.0.1",port)
    assert c["active"]
    a=b=None
    try:
        a=Desktop(td/"a")
        b=Desktop(td/"b")
        users=[dict(handle=x,password="TemporaryTest-"+x,server=c["url"],invite=c["invite"]) for x in ("alice","bob")]
        u=a.login("register",**users[0]);v=b.login("register",**users[1])
        a.a("add",code=v["code"]);b.a("accept",id=u["id"])
        assert a.a("local_set",passphrase="temp-offline-check")["enabled"]
        a.send("items/add",{"sub":"贴片电阻","item":dict(name="10kΩ",package="0603",qty=21,location="private-bin",note="private-note")})
        k=a.send("table?sub=贴片电阻")["items"][0]["key"]
        assert a.stock()==21 and b.stock()==0
        print("PASS two independent desktop processes and TLS friend pairing",flush=True)
        assert not ss.stop()["active"]
        assert a.a("publish",sub="贴片电阻",key=k,qty=9)["pending"]
        res=a.a("overview")
        assert res["offline"] and res["pending"][0]["qty"]==9 and a.stock()==12
        print("PASS offline transaction and visible outbox",flush=True)
        a.close()
        a=Desktop(td/"a")
        ls=a.a("local_list")["profiles"]
        assert len(ls)==1 and ls[0]["handle"]=="alice" and not b.stock()
        user=a.login("local_open",id=ls[0]["id"],passphrase="temp-offline-check")
        assert user["offline"] and a.stock()==12
        a.a("publish",bad=True,sub="贴片电阻",key=k,qty=5)
        a.logout()
        online=ss.start("127.0.0.1",port)
        assert online["url"]==c["url"]
        a.login("login",**users[0])
        assert a.stock()==12
        a.a("retry",id=res["pending"][0]["id"])
        print("PASS full app restart, local-only access and reconnection",flush=True)
        ov=b.a("overview")
        assert len(ov["offers"])==1 and "private-bin" not in str(ov) and "private-note" not in str(ov)
        needs=[dict(name="10k",package="0603",qty=6),dict(name="10kΩ",package="0603",qty=7)]
        matched=b.a("match",needs=needs)
        assert sum(i["available"] for i in matched["results"])==9
        oid=ov["offers"][0]["id"]
        loan=b.a("request",id=oid,qty=5)["id"]
        b.a("request",id=oid,qty=1,bad=True)
        a.a("approve",id=loan);b.a("receive",id=loan);b.a("return",id=loan);a.a("confirm",id=loan)
        a.a("withdraw",id=oid)
        assert a.stock()==21 and b.stock()==0
        rev=a.a("overview")["friends"][0]["given"]["rev"]
        gr=a.a("grant",id=v["id"],level=2,rev=rev,cache=True)["grant"]
        a.logout();a.close();a=None
        offers=b.a("overview")["offers"]
        assert len(offers)==1 and "available" not in offers[0] and "private-bin" not in str(offers)
        assert b.a("local_set",passphrase="b-local-grant")["enabled"]
        assert b.a("match",needs=needs)["covered"]==0
        inquiry=b.a("inquire",id=offers[0]["id"],owner=u["id"],qty=11,note="样例共享")["id"]
        print("PASS owner completely offline, presence only and a queued request",flush=True)
        a=Desktop(td/"a")
        a.login("login",**users[0])
        assert a.stock()==21
        pre=a.a("direct_preview",id=inquiry)
        assert len(pre["picks"])==1 and pre["picks"][0]["location"]=="private-bin"
        a.a("direct",id=inquiry,digest=pre["digest"])
        assert a.stock()==10
        a.a("overview")
        a.a("grant",id=v["id"],level=3,rev=gr["rev"],cache=True)
        assert b.a("overview")["offers"][0]["available"]==10
        b.a("receive",id=inquiry)
        b.logout();b.close();b=None
        ss.stop()
        b=Desktop(td/"b")
        user=b.login("local_open",id=b.a("local_list")["profiles"][0]["id"],passphrase="b-local-grant")
        cached=b.a("overview")
        assert cached["offers"][0]["available"]==10 and cached["expires"]-cached["saved"]==86400
        assert not cached["loans"] and not cached["pending"]
        assert b.a("match",needs=needs)["covered"]==1
        b.a("return",id=inquiry,bad=True)
        print("PASS server off, new process and local password, no loans in the read-only snapshot",flush=True)
        ss.start("127.0.0.1",port)
        a.a("pause")
        b.logout();b.login("login",**users[1])
        assert not b.a("overview")["offers"]
        assert not list((td/"b").rglob(".friends-offline.bin"))
        b.a("return",id=inquiry);a.a("confirm",id=inquiry)
        oid=a.a("overview")["offers"][0]["id"]
        a.a("withdraw",id=oid)
        assert a.stock()==21 and b.stock()==0
        print("PASS reconnect applies revoked grants, outstanding loan can be returned without extra stock",flush=True)
        a.a("publish",sub="贴片电阻",key=k,qty=9)
        friend=a.a("overview")["friends"][0]
        a.a("grant",id=v["id"],level=1,rev=friend["given"]["rev"])
        oid=b.a("overview")["offers"][0]["id"]
        share=b.a("apply",kind="box",id=oid,qty=4)
        assert share["mode"]=="share"
        a.a("approve",id=share["id"],mode="share")
        b.a("receive",id=share["id"],mode="share")
        b.a("return",id=share["id"],bad=True)
        assert a.a("overview")["offers"][0]["remaining"]==5
        a.a("withdraw",id=oid)
        assert a.stock()==17 and b.stock()==0
        print("PASS default sharing completes on receipt, only 5 of 9 return to original bin",flush=True)
        assert not a.a("local_disable")["enabled"]
        a.logout()
        assert not a.a("local_list")["profiles"]
        print("PASS retry without double count, receipt status, return and withdrawal",flush=True)
    finally:
        if a:a.close()
        if b:b.close()
        ss.stop()
