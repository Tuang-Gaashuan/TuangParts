"""采购来源、收货与核料的浏览器测试。工作台使用临时项目，不连接实际服务。"""
import logging
import os
import subprocess
import threading
from pathlib import Path
from unittest.mock import patch

from werkzeug.serving import make_server
from _helper import ROOT, TempData
from test_api import Api
from test_workflows import add, project
from test_receipt_progress import _snapshot
from warehouse import studio, workspace
from server import create_app


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TempData() as d:
        os.environ.update(LOCALAPPDATA=d,CODEX_HOME=d,PARTS_STUDIO_HOME="")
        a=Api(d)
        add(a,6,"A")
        project(a,4,name="温控板")
        project(a,6,name="采集板")
        web=make_server("127.0.0.1",0,create_app(d,Path(ROOT)/"web"),threaded=True)
        threading.Thread(target=web.serve_forever,daemon=True).start()
        def call(_,name):
            return {"get_capabilities":{},"get_data_status":{"catalog":{"parts":12,"brands":1}},
                    "list_projects":{"projects":[dict(id="p",version=1,name="供电前级",items=1)]}}[name]
        try:
            with patch.object(studio,"home",return_value="."), patch.object(studio,"call",side_effect=call), \
                    patch.object(studio,"transfer",side_effect=lambda *_:dict(_snapshot(1),name="供电前级")):
                subprocess.run(["node",str(Path(ROOT)/"tests/purchase_ui.cjs"),str(web.server_port)],
                               cwd=ROOT,check=True,timeout=100)
        finally:
            web.shutdown()
            web.server_close()
        state=workspace.read(d)
        assert len(state["cart"])==1 and state["cart"][0]["qty"]==12
        assert sorted(s["qty"] for s in state["cart"][0]["sources"])==[6,6]
        assert state["arrivals"]["p-i"]==3 and len(state["received_requests"])==1


if __name__=="__main__":
    main()
