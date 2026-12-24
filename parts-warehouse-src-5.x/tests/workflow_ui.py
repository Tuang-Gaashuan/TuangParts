"""BOM 文件到分批收货，走实际解析、寻优、导出和实收接口，只替换外部报价和券来源。"""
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
from test_bom_workflow import _coupon, _part
from warehouse import deals, studio, workspace
from warehouse.workflow_ports import TuangPartsHost


def lookup(base, tool, **kwargs):
    if tool == "get_part_details":
        part = _part("C2906982", "FOJAN(富捷)", "FRC0603F1002TS", "0603", "贴片电阻",
                     "10kΩ ±1%", 0.01, value="10kΩ", tolerance="±1%", min_buy=100, mult=100)
        return {"parts": [part]}
    if tool == "analyze_bom_quotes":
        return {"report": {"currency": "CNY", "batches": [{"mode": "estimate", "rows": []}]}}
    return {"parts": []}


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    web = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(ROOT) / "web"
    coupon = _coupon(1001, "FOJAN(富捷)", 10, 99, 50)
    coupon.pop("mark")
    coupon.pop("eligible")
    snap = dict(stale=False, time=deals.now().isoformat(), coupons=[coupon], error=None)
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root, CODEX_HOME=root), \
            patch.object(deals, "fetch", side_effect=AssertionError("禁止联网")) as fetch, \
            patch.object(deals, "snapshot", return_value=snap), \
            patch.object(studio, "call", side_effect=lookup), \
            patch.object(studio, "home", return_value=Path(root)), \
            patch.object(studio, "identity", return_value="isolated"):
        server = make_server("127.0.0.1", 0, create_app(root, web), threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()),
                            str(server.server_port)], cwd=ROOT, check=True, timeout=120)
            data = workspace.read(root)
            assert not data.get("cart")
            assert "workflow_received_requests" not in data and "workflow_orders" not in data
            state = TuangPartsHost(root).load_orders()
            assert len(state["orders"]) == 1
            rows = state["orders"][0]["items"]
            assert len(rows) == 1 and rows[0]["code"] == "C2906982"
            assert (rows[0]["requested"], rows[0]["planned"], rows[0]["received"]) == (20, 100, 83)
            assert len(state["received_requests"]) == 1
            assert list((Path(root) / "采购清单").rglob("*.xlsx"))
            fetch.assert_not_called()
            print("PASS temporary workspace verified 20 required / 100 planned / 83 received")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
