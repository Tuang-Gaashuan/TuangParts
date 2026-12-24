"""以临时本机库存和离线券样例检查入库、补货、品牌、账本及领券页。"""
import logging
import os
import subprocess
import threading
from pathlib import Path
from unittest.mock import patch
from werkzeug.serving import make_server
from _helper import ROOT, TempData
from server import create_app
from test_api import Api
from test_workflows import add
from test_market import coupon
from warehouse import deals, studio, workspace


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TempData() as root, patch.object(deals, "fetch", side_effect=AssertionError("禁止联网")) as fetch, \
            patch.object(studio, "home", side_effect=ValueError("未连接工作台")):
        os.environ.update(LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME="")
        api = Api(root)
        for name, qty, loc, brand in [("4.7kΩ", 6, "A-01", "风华高科"), ("10kΩ", 3, "A-02", "厚声"),
                                      ("1kΩ", 7, "B-03", "厚声"), ("100Ω", 15, "B-04", "风华高科")]:
            add(api, qty, loc, name=name, brand=brand, spec="1% · 1/10W")
        deals._write(root, deals.SNAP, dict(time=deals.now().isoformat(), coupons=[
            coupon(1, "厚声"), coupon(2, "风华高科", 10, 13), coupon(3, "示例电子", 20, 21)]))
        server = make_server("127.0.0.1", 0, create_app(root, Path(ROOT) / "web"), threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port)],
                           cwd=ROOT, check=True, timeout=95)
            fetch.assert_not_called()
            dashboard = api.must(api.get("/api/dashboard"))
            assert dashboard["stats"]["qty"] == 31 and dashboard["low_count"] == 2
            [entry] = workspace.read(root)["cart"]
            assert entry["qty"] == 7 and entry["sources"][0]["kind"] == "low"
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
