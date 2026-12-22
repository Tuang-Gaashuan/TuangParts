"""用真实桌面网页、独立 HTTPS 共享站、临时测试证书和手机网页验证加入流程。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json, logging, os, secrets, ssl, subprocess, threading, socket
from werkzeug.serving import make_server
import httpx
from _helper import ROOT
from community import enrollment
from community.public import public_app
from community.service import make_certificate
from server import create_app

def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as folder, socket.socket() as sock:
        root=Path(folder)
        os.environ["LOCALAPPDATA"]=str(root/"local")
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
        sock.close()
        origin="https://127.0.0.1:"+str(port)
        setup,password=secrets.token_urlsafe(28),secrets.token_urlsafe(22)
        public=public_app(root/"public",origin,enrollment.fingerprint(setup))
        hub=public.extensions["friend_hub"]
        owner=hub.run("register",dict(handle="owner_demo",password=password,invite=setup))
        tls=tuple(str(p) for p in make_certificate(root,["127.0.0.1"]))
        shared=make_server("127.0.0.1",port,public,threaded=True,ssl_context=tls)
        client=root/"desktop"
        client.mkdir()
        (client/"friends-site.txt").write_text(origin,encoding="utf8")
        os.environ["TUANGPARTS_DATA_DIR"]=str(client/"data")
        ui=make_server("127.0.0.1",0,create_app(client,Path(ROOT)/"web"),threaded=True)
        for srv in (shared,ui):
            threading.Thread(target=srv.serve_forever,daemon=True).start()
        try:
            cert=ssl.get_server_certificate(("127.0.0.1",port),timeout=4)
            # 临时证书由本次测试生成，仅此回环站点的测试进程信任它。
            ca=ssl.create_default_context(cadata=cert)
            client_type=httpx.Client
            def test_client(**kwargs):
                if kwargs.get("verify") is True:kwargs["verify"]=ca
                return client_type(**kwargs)
            with patch("api.social.httpx.Client",test_client):
                subprocess.run(["node",str(Path(ROOT)/"tests/join_ui.cjs")],cwd=ROOT,
                      input=json.dumps(dict(origin=origin,password=password,desktop=f"http://127.0.0.1:{ui.server_port}")).encode(),
                      check=True,timeout=150)
            rows=hub.run("overview",{},owner["token"])["friends"]
            assert len(rows)==2 and {f["state"] for f in rows}=={"friends","pending"}
            assert all(f["given"]["level"]==1 and not f["given"]["pickup"] for f in rows if f["state"]=="friends")
            assert not hub.run("invite_list",{},owner["token"])["items"]
        finally:
            for srv in (ui,shared):
                srv.shutdown()
                srv.server_close()
    print("PASS desktop + phone, two distinct invited peers, default permission and invite consumption")

if __name__=="__main__":main()
