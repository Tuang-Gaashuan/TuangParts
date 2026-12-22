"""真实本机 HTTPS 共享站、两台独立桌面和一个浏览器配置。仅用临时数据。"""
import hashlib,json,logging,os,secrets,socket,ssl,subprocess,threading,tempfile
from pathlib import Path
from unittest.mock import patch
from werkzeug.serving import make_server
import httpx
from _helper import ROOT,item
from community.enrollment import fingerprint
from community.public import public_app
from community.service import make_certificate
from server import create_app
from warehouse import device,tables
from api import social

def main():
    if os.name!="nt":
        print("Windows DPAPI required for desktop test")
        return
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td,patch.dict(os.environ,{"LOCALAPPDATA":td,"TUANGPARTS_DATA_DIR":""}):
        folder=Path(td)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        origin="https://127.0.0.1:"+str(port)
        seed,password=secrets.token_urlsafe(25),secrets.token_urlsafe(21)
        site=public_app(folder/"site",origin,fingerprint(seed))
        hub=site.extensions["friend_hub"]
        a=hub.run("register",dict(handle="host_demo",password=password,invite=seed))
        invite=hub.run("invite_create",{},a["token"])["invite"]
        b=hub.run("register",dict(handle="peer_demo",password=password,invite=invite))
        hub.run("accept",dict(id=b["user"]["id"]),a["token"])
        pair=folder/"host"
        other=folder/"peer"
        tls=tuple(map(str,make_certificate(folder,["127.0.0.1"])))
        shared=make_server("127.0.0.1",port,site,threaded=True,ssl_context=tls)
        tmp=folder/"offline"
        endpoints=[shared]
        options=dict(origin=origin,password=password,marker=str(tmp),browser=str(folder/"browser"))
        for name,path in [("host",pair),("peer",other)]:
            root=path/"data"
            root.mkdir(parents=True)
            if name=="host":
                device.pair(path,root,dict(url=origin,instance=hub.instance),a["user"]["id"])
            else:
                (path/"friends-site.txt").write_text(origin,encoding="utf-8")
                pid=hashlib.sha256((hub.instance+"/"+b["user"]["id"]).encode()).hexdigest()[:40]
                profile=root/".accounts"/pid
                profile.mkdir(parents=True)
                tables.save(str(profile),"贴片电阻",[tables.row_from_item("贴片电阻",item("1k",41))])
            (root/"settings.json").write_text(json.dumps(dict(theme="dark",font_family="notosc",heading_font="notoserif",accent="#9a6bff")))
            tables.save(str(root),"贴片电阻",[tables.row_from_item("贴片电阻",item("10k",73 if name=="host" else 2))])
            ui=make_server("127.0.0.1",0,create_app(path,Path(ROOT)/"web"),threaded=True)
            endpoints.append(ui)
            options[name]="http://127.0.0.1:"+str(ui.server_port)
        for srv in endpoints:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
        try:
            ca=ssl.create_default_context(cadata=Path(tls[0]).read_text("ascii"))
            client_type=httpx.Client
            original=social._run
            def client(**kw):
                if kw.get("verify") is True:kw["verify"]=ca
                return client_type(**kw)
            def transport(s,action,payload):
                assert s["url"]==origin
                if tmp.exists():raise social.Unavailable("共享站暂时无法连接")
                return original(s,action,payload)
            with patch("api.social.httpx.Client",client),patch.object(social,"_run",transport):
                subprocess.run(["node",str(Path(ROOT)/"tests/login_ui.cjs")],cwd=ROOT,
                    input=json.dumps(options).encode(),check=True,timeout=150)
            assert not device.remembered(pair,pair/"data") and not device.remembered(other,other/"data")
            assert device.site(pair,pair/"data")["uid"]==a["user"]["id"]
            assert not device.site(other,other/"data")
            assert len(hub.run("overview",{},a["token"])["friends"])==1
        finally:
            for srv in endpoints:
                srv.shutdown()
                srv.server_close()
    print("PASS logout clears saved logins and preserves pairing and friendship")
if __name__=="__main__":main()
