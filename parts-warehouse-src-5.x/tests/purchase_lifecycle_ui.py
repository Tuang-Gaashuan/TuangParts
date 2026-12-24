"""真实临时收货单与采购清单，外部商城和工作台仅使用浏览器夹具。"""
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
from unittest.mock import patch

from werkzeug.serving import make_server
from _helper import ROOT, TempData
from server import create_app
from warehouse import bom_workflow, deals, workspace
from warehouse.workflow_ports import TuangPartsHost


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    web = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(ROOT)/"web"
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root, CODEX_HOME=root), \
            patch.object(deals, "fetch", side_effect=AssertionError("禁止联网")) as fetch:
        workspace.save(root, {"cart":[dict(name="FRC0603", qty=2, code="C2906982",
                                           brand="", package="0603", spec="")], "cart_version":1})
        orders = [bom_workflow.save_receipt_order(root, {
            "name": "测试收货 " + label,
            "items": [dict(model="FRC0603", code="C2906982", package="0603", requested=3, actual=5)],
        })["order"] for label in ("A", "B")]
        server = make_server("127.0.0.1", 0, create_app(root, web), threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port),
                            *(o["id"] for o in orders)], cwd=ROOT, check=True, timeout=90)
            data = workspace.read(root)
            assert "workflow_received_requests" not in data and "workflow_orders" not in data
            assert len(data["cart"]) == 1 and data["cart"][0]["qty"] == 2
            state = TuangPartsHost(root).load_orders()
            assert len(state["received_requests"]) == 1
            assert {o["id"]: o["items"][0]["received"] for o in state["orders"]} == {
                orders[0]["id"]: 0, orders[1]["id"]: 7}
            fetch.assert_not_called()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
