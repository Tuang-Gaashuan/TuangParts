"""Only the isolated Friends service is reachable through the HTTPS proxy."""
import logging
import os
import secrets
import sqlite3
import threading
import time
from collections import defaultdict,deque
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from flask import request,jsonify,send_from_directory
from werkzeug.exceptions import HTTPException
from community.enrollment import Gate
from community.hub import create_hub

STATIC=Path(__file__).resolve().parent/"portal"
MAX=24*1024*1024
WEB_COOKIE="__Host-TuangParts"
WEB_ACTIONS=frozenset({
    "login","register","identity","logout","overview","my_stock","read_pickups",
    "invite_create","invite_list","invite_revoke","add","accept","remove","pause","grant",
    "pickup","apply","request","inquire","approve","cancel","reject","receive","return","confirm","not_yet"
})
log=logging.getLogger("friends")
class Traffic:
    def __init__(self):
        self.entries=defaultdict(deque)
        self.lock=threading.Lock()
        self.clean=0
    def take(self,who,login=False):
        now=time.monotonic()
        with self.lock:
            if now>self.clean:
                self.clean=now+60
                for key in list(self.entries):
                    if not self.entries[key] or self.entries[key][-1]<now-60:
                        del self.entries[key]
            q=self.entries[who,login]
            while q and q[0]<now-60:
                q.popleft()
            if len(q)>=(15 if login else 180):
                return False
            q.append(now)
            return True

class Rotation:
    """Once per UTC day on real traffic. Never archive login tokens or pending invites."""
    def __init__(self,root,hub):
        self.root=root/"recovery"
        self.root.mkdir(mode=0o700,exist_ok=True)
        self.lock=threading.Lock()
        self.hub=hub
        self.day=""
    def save(self):
        day=time.strftime("%Y-%m-%d",time.gmtime())
        if self.day==day or not self.lock.acquire(blocking=False):
            return
        try:
            path=self.root/(day+".sqlite")
            if not path.exists():
                tmp=self.root/("."+day+".writing")
                with closing(self.hub.connect()) as source, closing(sqlite3.connect(tmp)) as dest:
                    source.backup(dest)
                    dest.executescript("PRAGMA secure_delete=ON; DELETE FROM sessions; DELETE FROM limits; DELETE FROM invitations; VACUUM;")
                    if dest.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                        raise RuntimeError("backup integrity failed")
                tmp.replace(path)
            for p in self.root.glob("????-??-??.sqlite"):
                if p.stat().st_mtime<time.time()-7*86400:
                    p.unlink()
            self.day=day
        except Exception:
            log.error("recovery snapshot failed")
        finally:
            self.lock.release()

def public_app(directory,origin,seed_digest):
    u=urlsplit(origin)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.path or u.query or u.fragment:
        raise ValueError("HTTPS origin required")
    root=Path(directory)
    gate=Gate(seed_digest)
    app=create_hub(root,gate)
    hub=app.extensions["friend_hub"]
    traffic=Traffic()
    rotation=Rotation(root,hub)
    auth_slots=threading.BoundedSemaphore(2)
    @app.before_request
    def check():
        if request.host.lower()!=u.netloc.lower() or request.headers.get("Origin",origin)!=origin:
            return jsonify(ok=False,error="请通过指定的好友服务地址访问"),403
        if request.method=="POST":
            action=(request.view_args or {}).get("action")
            login=action in ("login","register")
            portal=request.endpoint=="web_action"
            if portal and (request.headers.get("Origin")!=origin or
                           request.headers.get("X-TP-Portal")!="1" or
                           request.headers.get("Sec-Fetch-Site","same-origin")!="same-origin"):
                return jsonify(ok=False,error="请从本站页面操作"),403
            if not traffic.take(request.remote_addr,login):
                return jsonify(ok=False,error="操作太频繁，请稍后再试"),429
            if not request.is_json or request.content_length is None:
                return jsonify(ok=False,error="请提交 JSON 请求"),400
            if action not in ("snapshot","grant","private_stock","paired_stock") and request.content_length>32768:
                return jsonify(ok=False,error="内容超出限制"),413
            if login:
                if not auth_slots.acquire(blocking=False):
                    return jsonify(ok=False,error="正在处理其他登录，请稍候再试"),429
                request.environ["tp.auth"]=True
            elif not portal and not request.headers.get("Authorization","").startswith("Bearer "):
                return jsonify(ok=False,error="请先登录"),401

    @app.post("/v1/web/<action>")
    def web_action(action):
        """网页只持有 HttpOnly Cookie。公开客户端的 Bearer 接口不接受 Cookie 登录。"""
        if action not in WEB_ACTIONS:
            return jsonify(ok=False,error="未找到此操作"),404
        body=request.get_json()
        if not isinstance(body,dict):
            return jsonify(ok=False,error="参数格式错误"),400
        parts=request.cookies.get(WEB_COOKIE,"").split(".")
        mode,view,token=parts if len(parts)==3 else ("","","")
        try:
            if action in ("login","register"):
                result=hub.run(action,body,client=request.remote_addr)
                new_token=result.pop("token")
                # 区分各标签页的账号。旧页面不能在另一个账号下继续操作。
                view=secrets.token_urlsafe(18)
                keep=result["remembered"]
                value=("keep" if keep else "once")+"."+view+"."+new_token
                response=jsonify(ok=True,view=view,**result)
                response.set_cookie(WEB_COOKIE,value,secure=True,httponly=True,samesite="Strict",
                                    max_age=30*86400 if keep else None,path="/")
                if token:
                    try:
                        hub.run("logout",{},token)
                    except ValueError:
                        pass
                return response
            if action=="identity":
                if mode!="keep" or not token:
                    return jsonify(ok=True,user=None)
                return jsonify(ok=True,view=view,**hub.run("identity",{},token))
            if not token or not view or request.headers.get("X-TP-View")!=view:
                return jsonify(ok=False,expired=True,error="登录状态已更改，请刷新页面"),401
            response=jsonify(ok=True,**hub.run(action,body,token,request.remote_addr))
            if action=="logout":
                response.delete_cookie(WEB_COOKIE,path="/",secure=True,httponly=True,samesite="Strict")
            return response
        except ValueError as e:
            expired=str(e)=="登录已过期，请重新登录"
            if expired and action=="identity":
                return jsonify(ok=True,user=None)
            return jsonify(ok=False,error=str(e),expired=expired),401 if expired else 400
    @app.teardown_request
    def finish(_ex):
        if request.environ.pop("tp.auth",False):
            auth_slots.release()
    @app.after_request
    def headers(r):
        r.headers.update({
          "Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
          "X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer",
          "Permissions-Policy":"camera=(), microphone=(), geolocation=()",
          "X-Frame-Options":"DENY","Cache-Control":"private, no-store",
          "Cross-Origin-Opener-Policy":"same-origin","Cross-Origin-Resource-Policy":"same-origin"})
        if r.status_code==200 and request.method=="POST" and (request.view_args or {}).get("action") not in ("logout","identity"):
            rotation.save()
        return r
    @app.errorhandler(Exception)
    def unexpected(e):
        status=e.code if isinstance(e,HTTPException) else 500
        if status==500:
            log.error("request failed: %s",type(e).__name__)
        return jsonify(ok=False,error="请求未完成，请刷新后重试" if status!=404 else "未找到此页面"),status
    @app.get("/")
    def index():
        return send_from_directory(STATIC,"index.html")
    @app.get("/assets/<name>")
    def asset(name):
        if Path(name).suffix not in (".css",".js",".svg",".woff2"):
            return "",404
        return send_from_directory(STATIC/"assets",name)
    @app.get("/v1/service")
    def info():
        with closing(hub.connect()) as db:
            needed=not db.execute("SELECT 1 FROM site_owner").fetchone()
        return jsonify(ok=True,app="TuangParts Friends",protocol=1,version="5.2.4",instance=hub.instance,
                       setup=needed,shareModes=True,liveStock=True,categorizedStock=True,rememberDevice=True)
    return app

def main():
    from waitress import serve
    os.umask(0o077)
    data=Path(os.environ["FRIENDS_DIRECTORY"])
    app=public_app(data,os.environ["FRIENDS_ORIGIN"],(data/"enrollment.sha256").read_text("ascii").strip())
    serve(app,listen="127.0.0.1:"+str(int(os.environ.get("FRIENDS_PORT","17542"))),
          threads=6,channel_timeout=45,connection_limit=96,max_request_body_size=MAX,
          max_request_header_size=16384,trusted_proxy="127.0.0.1",trusted_proxy_count=1,
          trusted_proxy_headers={"x-forwarded-for"},clear_untrusted_proxy_headers=True,
          expose_tracebacks=False,ident="Friends")

if __name__=="__main__":
    main()
