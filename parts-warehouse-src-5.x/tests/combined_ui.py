"""两个隔离账号、真实浏览器。联网状态用临时标记模拟，绝不连接真实共享站。"""
import json
import logging
import os
from pathlib import Path
import subprocess
import threading
from unittest.mock import patch
from werkzeug.serving import make_server

from _helper import ROOT, TempData, item
from test_grants import people
from test_live_stock import permission
from api import social


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TempData() as d:
        root = Path(d)
        (root/"data").mkdir()
        (root/"data/settings.json").write_text(json.dumps(dict(theme="dark",font_family="notosc",heading_font="notoserif")))
        a, b, _ = people(d)
        a.seed(17)
        b.call("items/add",dict(sub="贴片电阻",item=item("10k",4,location="A-01")))
        for sub,name,pkg,brand,spec,n in [
            ("贴片电容(MLCC)","100nF","0603","风华高科","X7R · 50V · ±10%",64),
            ("单片机(MCU / MPU / SOC)","STM32F103C8T6","LQFP-48","ST","嵌入式微控制器",5),
            ("磁珠","BLM18AG601SN1D","0603","村田","600Ω @ 100MHz",21),
            ("贴片电阻","4.7kΩ","0402","国巨","±1% · 1/16W",78),
            ("贴片电阻","220Ω","0603","厚声","±1% · 1/10W",120),
            ("肖特基二极管","SS34","SMA","长电科技","3A 40V",13),
            ("线性稳压器(LDO)","AMS1117-3.3","SOT-223","华润微","3.3V",9)]:
            a.call("items/add",dict(sub=sub,item=item(name,n,brand,pkg,spec,location="hidden-source")))
        b.call("items/add",dict(sub="贴片电阻",item=item("1kΩ",28,"风华高科","0603","±1%",location="A-02")))
        permission(a,b,cache=True)
        app=b.b._app
        flag=root/"simulate-offline"
        original=social._run
        def transport(s,action,payload):
            if flag.exists():
                raise social.Unavailable("模拟离线")
            return original(s,action,payload)
        server=make_server("127.0.0.1",0,app,threaded=True)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with patch.object(social,"_run",transport):
                subprocess.run(["node",str(Path(ROOT)/"tests/combined_ui.cjs"),str(server.server_port),str(flag)],
                               cwd=ROOT,env=os.environ.copy(),check=True,timeout=120)
        finally:
            server.shutdown()
            server.server_close()
        flag.unlink(missing_ok=True)
        result=a.act("overview")
        assert result.get("stockChanged")==1 and len(result["loans"])==1
        assert a.stock()==325 and b.stock()==32
        print("PASS one explicit pickup, local Excel unaffected, owner reconciled exactly once")


if __name__=="__main__":
    main()
