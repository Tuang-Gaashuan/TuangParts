"""Optional, user-started private network lending service. No local warehouse routes."""
from __future__ import annotations
from pathlib import Path
import hashlib
import ipaddress
import socket
import ssl
import threading
import time
from community.hub import create_hub
from community.service import invitation, make_certificate


def addresses():
    try:
        addrs=socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        addrs=[]
    ranges=[ipaddress.ip_network(s) for s in ("10.0.0.0/8","192.168.0.0/16","172.16.0.0/12")]
    valid=sorted({s for s in addrs if any(ipaddress.ip_address(s) in net for net in ranges)})
    return valid+["127.0.0.1"]


def _serve_local(server):
    # 本地共享站独占事件循环。空闲客户端可能没有读取 TLS 关闭通知，
    # 给握手收尾留一秒，正常业务请求仍有完整的优雅停止时间。
    import asyncio
    from functools import partial
    with asyncio.Runner() as runner:
        loop = runner.get_loop()
        loop.create_server = partial(loop.create_server, ssl_shutdown_timeout=1.0)
        runner.run(server.serve())


class Controller:
    def __init__(self,folder):
        self._folder=Path(folder).resolve()
        self._server=None
        self._thread=None
        self._lock=threading.RLock()
        self._url=""
        self._invite=""

    def status(self):
        with self._lock:
            started=bool(self._server and self._server.started and self._thread and self._thread.is_alive())
            return {"active":started, "addresses":addresses(), "folder":str(self._folder),
                    "url":self._url if started else "", "invite":self._invite if started else ""}

    def start(self,address,port):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return self.status()
            try:
                if address not in addresses() or not 1024<=int(port)<=65535:
                    return {"error":"请检查所选网卡和端口"}
                port=int(port)
                import uvicorn
                with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as check:
                    check.bind((address,port))
                invite=invitation(self._folder)
                hub=create_hub(self._folder,invite)
                cert,key=make_certificate(self._folder,addresses())
                pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
                self._url=f"https://{address}:{port}#{pin}"
                self._invite=invite
                cfg=uvicorn.Config(hub,host=address,port=port,interface="wsgi",loop="asyncio",
                    http="h11",ws="none",lifespan="off",ssl_certfile=str(cert),ssl_keyfile=str(key),
                    proxy_headers=False,access_log=False,log_level="warning",timeout_graceful_shutdown=4)
                self._server=uvicorn.Server(cfg)
                self._thread=threading.Thread(target=_serve_local,args=(self._server,),name="friends-hub",daemon=True)
                self._thread.start()
                deadline=time.monotonic()+12
                while time.monotonic()<deadline and self._thread.is_alive() and not self._server.started:
                    time.sleep(.05)
                if not self.status()["active"]:
                    self.stop()
                    return {"error":"启动失败，可能端口被占用。请换一个端口再试。"}
                note="好友服务地址\n"+self._url+"\n注册邀请码\n"+invite+"\n请私下交给认识的好友。双方分别注册，服务窗口关闭后暂停联网共享。"
                (self._folder/"连接邀请.txt").write_text(note,encoding="utf-8-sig")
                return self.status()
            except OSError:
                self.stop()
                return {"error":"无法监听该地址或写入服务目录，请检查端口和权限。"}
            except (TypeError,ValueError):
                self.stop()
                return {"error":"服务配置无效，请检查端口、证书和注册邀请码。"}
            except Exception:
                self.stop()
                import traceback
                traceback.print_exc()
                return {"error":"好友服务启动失败，请检查程序日志和完整发布目录。"}

    def stop(self):
        with self._lock:
            if self._server:
                self._server.should_exit=True
            if self._thread and self._thread.is_alive():
                self._thread.join(timeout=7)
            return self.status()


def window(base, web):
    import webview
    control=Controller(base/"friends-data")
    try:
        html=(web/"friends.html").read_text(encoding="utf8")
        page=webview.create_window("TuangParts · 好友服务",html=html,width=740,height=715,
                                  min_size=(520,560),js_api=control)
        webview.start()
    finally:
        control.stop()
