"""离线浏览器回归。运行 python tests/workflow_quotes_ui.py [web 目录]。

真实读取人工 CSV、配单、报价缓存和重新计算，只替换工作台、商城和券来源。
Playwright 模块与 Chromium 路径可通过 PLAYWRIGHT_MODULE 和 CHROME_BIN 指定。
"""
from datetime import timedelta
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
from warehouse import deals, studio, workflow_catalog, workspace
from warehouse.workflow_ports import TuangPartsHost


# 第一件按 50 件取整，91 件需求先买 100 件。加到 150 件多花 62 分，用券净省 38 分。
CART = [
    dict(code="C8100", name="SW-901", qty=91),
    dict(code="C8200", name="CON-002", qty=2),
    dict(code="C8300", name="SN74LVC1G17DBVR", qty=2),
    dict(code="", name="AMP7781", qty=4),
]
CATALOG = {
    "C8100": _part("C8100", "TestSwitch", "SW-901", "SMD", "开关", "侧按开关",
                   0.0124, min_buy=50, mult=50),
    "C8200": _part("C8200", "TestSocket", "CON-002", "DIP", "插座", "双排插座",
                   1, min_buy=1, mult=1, brand_id="11"),
    "C8301": _part("C8301", "TestLogic", "SN74LVC1G17DBVR", "SOT-23-5", "逻辑门", "施密特缓冲",
                   0.2, min_buy=1, mult=1, brand_id="12"),
}


def snapshot():
    now = deals.now()
    coupons = [_coupon(451, "TestSwitch", 10, 150, 100),
               _coupon(452, "TestSocket", 11, 250, 150)]
    for coupon in coupons:
        coupon.pop("mark")
        coupon.pop("eligible")
        coupon["end"] = (now + timedelta(days=2)).isoformat()
    return dict(stale=False, time=now.isoformat(), coupons=coupons, error=None)


def quote(code, quantity):
    model = {"C8300": "SN74LVC1G17DBVR", "C8401": "AMP7781", "C8402": "AMP7781-A"}.get(
        code, "TEST" + code[1:])
    return dict(code=code, model=model, brand="RemoteParts", package="SOT-23-5",
                category="逻辑门" if code == "C8300" else "运放", currency="CNY", status="quoted",
                stock=5000, minimumQuantity=1, quantityMultiple=1,
                requestedQuantity=quantity, actualQuantity=quantity, amountCents=100 * quantity,
                tiers=[dict(start=1, unitPrice=1)])


def call(base, tool, **kwargs):
    if tool == "get_part_details":
        return {"parts": [CATALOG[c] for c in kwargs["codes"] if c in CATALOG]}
    if tool == "analyze_bom_quotes":
        return {"report": {"currency": "CNY", "batches": [{"mode": "estimate", "rows": []}]}}
    if tool == "search_components":
        return {"parts": [CATALOG["C8301"]] if kwargs["query"].startswith("SN74LVC1G17") else []}
    if tool == "get_live_component_quotes":
        return {"rows": [quote(**item) for item in kwargs["items"]]}
    raise AssertionError(f"未预期的工作台调用 {tool}")


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    web = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(ROOT) / "web"
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root, CODEX_HOME=root), \
            patch.object(deals, "fetch", side_effect=AssertionError("禁止联网")) as fetch, \
            patch.object(deals, "snapshot", return_value=snapshot()), \
            patch.object(studio, "home", return_value=Path(root)), \
            patch.object(studio, "identity", return_value="quotes-ui"), \
            patch.object(studio, "call", side_effect=call), \
            patch.object(workflow_catalog, "lookup",
                         return_value=([dict(code="C8401", model="AMP7781")], "")) as lookup:
        workspace.save(root, {"cart": CART, "cart_version": 7})
        server = make_server("127.0.0.1", 0, create_app(root, web), threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()),
                            str(server.server_port)], cwd=ROOT, check=True, timeout=120)
            lookup.assert_called_once_with("AMP7781", base=Path(root))
            fetch.assert_not_called()
            data = workspace.read(root)
            assert data["cart"] == CART and data["cart_version"] == 7
            assert not TuangPartsHost(root).load_orders()["orders"]
            print("PASS real local workflow, isolated quote cache, cart and receipt orders unchanged")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
