"""在临时仓库中用虚构物料走采购与领券两条路径。TP_WEB_DIR 可指向隔离构建。"""
import logging
import os
import subprocess
import threading
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook
from werkzeug.serving import make_server
from _helper import ROOT, TempData
from server import create_app
from test_market import coupon, part
from warehouse import deals, settings, studio, workspace


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    parts = {p["code"]: p for p in [
        part(1, "甲牌", minBuy=5, quantityMultiple=5),
        part(2, "乙牌"),
        part(3, "丙牌", package=""),
        part(4, "丁牌", tiers=[dict(ladder=1, priceAfterDiscount=1), dict(ladder=10, priceAfterDiscount=.5)]),
        part(5, "乙牌", tiers=[dict(ladder=1, priceAfterDiscount=1.05)]),
        part(6, "丁牌", minBuy=1245, quantityMultiple=5, tiers=[dict(ladder=1, priceAfterDiscount=.01)]),
    ]}
    coupons = [coupon(1, "甲牌", 5, 10, couponName="甲牌满十减五"),
               coupon(2, "乙牌", 6, 12, couponName="乙牌满十二减六"),
               coupon(3, "丙牌", 3, 10, couponName="丙牌满十减三")]
    cart = [dict(name=f"EX-{i}", code=f"C1100{i}", qty=qty, brand=parts[f"C1100{i}"]["brand"],
                 spec="", package="0603") for i, qty in [(1, 3), (1, 5), (2, 10), (3, 10), (4, 8)]]
    cart += [dict(name=f"待补型号-{i}", code=f"C21{i:03}", qty=1, brand="", spec="", package="")
             for i in range(36)]
    cart[5]["name"] = "LONGPART" * 13
    cart.append(dict(name="待填编码", code="", qty=1, brand="", spec="", package=""))

    # 工作台原方案不使用券。本机独立核价时，前两批会命中同一张个人券。
    project = dict(id="multi", name="分批核价样例", items=3, version=1)
    binding = dict(projectVersion=1)
    batches, items = [], []
    for i, (code, qty) in enumerate([("C11001", 10), ("C11001", 15), ("C11002", 12)], 1):
        row = dict(itemId=f"line{i}", code=code, batchId=f"batch{i}", batchName=f"第{i}批",
                   actualQuantity=qty, amountCents=qty*100, model=parts[code]["model"],
                   package="0603", brand=parts[code]["brand"])
        items.append(row)
        batches.append(dict(id=row["batchId"], name=row["batchName"], items=[row],
                            goodsCents=qty*100, discountCents=0, payCents=qty*100))

    def call(_, tool, **data):
        if tool == "get_part_details":
            return {"parts": [parts.get(code, dict(code=code, error="未收录")) for code in data["codes"]]}
        if tool == "open_task":
            return dict(taskId=data["projectId"])
        if tool == "analyze_purchase_risk" and data["taskId"] == "incomplete":
            raise ValueError("工作台无法核实整组金额")
        if "input" in data:
            result = {
                "get_project": dict(binding=binding, project=dict(batches=batches)),
                "get_shopping_list": dict(batches=batches, items=items),
                "analyze_purchase_risk": dict(binding=binding, scenarios=[], margins=[],
                    baseline=dict(orders=3, withinBindingLimit=True, totals=dict(goodsCents=3700, payCents=3700))),
                "preview_edit": dict(previewId="preview-one"),
                "stage_proposal": dict(status="staged"),
            }[tool]
            return dict(status="ok", result=result)
        return {"get_capabilities": {}, "get_data_status": {"catalog": {"parts": len(parts), "brands": 4}},
                "list_projects": {"projects": [project]}, "close_task": {},
                "create_project": dict(project=dict(project, id="incomplete"))}[tool]

    with (TempData() as root, patch.object(studio, "home", return_value=root),
          patch.object(studio, "call", side_effect=call),
          patch.object(deals, "fetch", side_effect=AssertionError("不应访问商城"))):
        os.environ.update(LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME="")
        settings.save_settings(root, dict(theme="dark", accent="#9a6bff", font_family="notosc",
                                          heading_font="notoserif", line_weight=1.5))
        workspace.save(root, dict(cart=cart, cart_version=7))
        deals._write(root, deals.SNAP, dict(time=deals.now().isoformat(), coupons=coupons))
        for c in coupons[:2]:
            deals.save_pref(root, dict(key=c["key"], mark="held"))
        app = create_app(root, Path(os.environ.get("TP_WEB_DIR") or Path(ROOT) / "web"))
        server = make_server("127.0.0.1", 0, app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port)],
                           cwd=root, check=True, timeout=90)
            assert deals.prefs(root)["marks"] == {c["key"]: "held" for c in coupons[:2]}
            books = list(Path(root).rglob("*.xlsx"))
            assert len(books) == 1, books
            book = load_workbook(books[0], read_only=True)
            try:
                rows = list(book.active.values)
                assert all(len(row) == 2 for row in rows)
                assert {code: int(qty) for code, qty in rows if code in parts} == {
                    "C11001": 10, "C11002": 10, "C11003": 10, "C11004": 8
                }, rows
            finally:
                book.close()
            print("PASS actual two-column workbook, no proposed top-up quantities or coupon writes")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
