"""Chrome 补货流转回归，仅使用临时库存和本地构建。"""
import logging
import os
from pathlib import Path
import subprocess
import threading
from unittest.mock import patch
from werkzeug.serving import make_server
from _helper import ROOT, TempData, item, key
from server import create_app
from test_api import Api
from test_replenishment import take
from warehouse import deals, inventory, workspace


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME=""), \
            patch.object(deals, "fetch", side_effect=AssertionError("禁止联网")) as fetch:
        api = Api(root)
        inventory.intake(root, [item("STM32F103C8T6", 1, "ST", "LQFP-48", sub="单片机(MCU / MPU / SOC)"),
                                item("AMS1117-3.3", 2, "AMS", "SOT-223", sub="线性稳压器(LDO)"),
                                item("M2×5", 1, sub="螺丝"), item("M3×6", 3, sub="螺丝"),
                                item("ESP32 开发板", 1, sub="开发板"),
                                item("10kΩ", 9, sub="贴片电阻", location="A-02"),
                                item("4.7kΩ", 6, sub="贴片电阻", location="B-03")])
        take(api, ("10kΩ", "A-02", 1), ("4.7kΩ", "B-03", 3))
        take(api, ("10kΩ", "A-02", 3), ("4.7kΩ", "B-03", 3), source="bom")
        api.must(api.post("/api/restock", dict(sub="螺丝", key=key("M3×6"), threshold=7)))
        web = os.environ.get("TP_RESTOCK_BUILD") or Path(ROOT)/"web"
        server = make_server("127.0.0.1", 0, create_app(root, web), threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port)],
                           cwd=ROOT, check=True, timeout=80)
            assert api.must(api.get("/api/dashboard"))["low_count"] == 4
            assert not workspace.read(root).get("cart")
            fetch.assert_not_called()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
