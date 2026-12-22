"""在回环 HTTPS 上运行两组移动端会话。需要 Node.js、Playwright 和 Chromium。"""
import json
import logging
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import threading
from uuid import uuid4
from werkzeug.serving import make_server

from _helper import ROOT
from community.enrollment import fingerprint
from community.public import public_app


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with tempfile.TemporaryDirectory() as td, socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
        sock.close()
        origin="https://127.0.0.1:"+str(port)
        key,password=secrets.token_urlsafe(32),secrets.token_urlsafe(24)
        app=public_app(Path(td)/"hub",origin,fingerprint(key))
        h=app.extensions["friend_hub"]
        host=h.run("register",dict(handle="owner_demo",display="实验室 A",password=password,invite=key))
        a=host["token"]
        friend=h.run("register",dict(handle="friend_demo",display="实验室 B",password=password,
                          invite=h.run("invite_create",{},a)["invite"]))
        h.run("accept",dict(id=friend["user"]["id"]),a)
        part=dict(id="a"*64,name="100nF",brand="Demo",package="0603",spec="50V X7R",available=21)
        h.run("grant",dict(id=friend["user"]["id"],level=3,items=[part],origin=uuid4().hex,pickup=True),a)
        h.run("publish",dict(id=uuid4().hex,name="10kΩ",package="0603",brand="Demo",spec="1%",qty=9),a)
        srv=make_server("127.0.0.1",port,app,threaded=True,ssl_context="adhoc")
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        try:
            subprocess.run(["node",str(Path(ROOT)/"tests/portal_ui.cjs")],cwd=ROOT,
                           input=json.dumps(dict(origin=origin,password=password)).encode(),check=True,timeout=130)
            state=h.run("overview",{},a)
            assert not any(row["unread"] for row in state["loans"])
            assert sorted(row["state"] for row in state["loans"])==["completed","completed","returned"]
            assert h.run("my_stock",{},a)["quantity"]==17
            assert state["offers"][0]["available"]==6
        finally:
            srv.shutdown()
            srv.server_close()
    print("PASS mobile browser totals, transaction states and notifications")


if __name__=="__main__":
    main()
