"""在临时仓库中回归多表复核。使用虚构物料、活动和离线文件，不访问用户商城。"""
from pathlib import Path
import logging
import os
import subprocess
import threading
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from werkzeug.serving import make_server
from _helper import ROOT, TempData
from server import create_app
from test_market import coupon
from warehouse import deals, settings, studio, workspace


def example(path):
    labels = "批次,型号,采购编码,品牌,位号,需求,实购,单价,券号,无券量,无券单价,原厂型号,起订步长,库存,备注".split(",")
    first = ["01 电源", "XA01", "C10001", "甲厂", "U1", 6, 10, 1, "101", 6, 1, "XA00", 1, 80]
    second = ["02 接口", "XB02", "C10002", "乙厂", "J1", 8, 12, 1, "102", 8, 1, "", 1, 80]
    other = ["外购", "X-D", "", "丁厂", "D1", 3, 3, 3, "", 3, 3, "", 1, 30]
    stock = ["库存", "X-R", "", "甲厂", "R8", 5, 5, "", "", 5, "", "", 1, 10]
    pending = ["待询", "X-C", "", "", "C2", 9, 0]
    book = Workbook()
    book.active.title = "清单总览"
    book.active.append(["说明页不参与复核"])

    def append(title, *items):
        ws = book.create_sheet(title)
        ws.append(labels)
        for row in items:
            ws.append(row)

    append("分批采购", first, second, other, stock, pending)
    append("另一份计划", first, ["03 备料", "X-F", "C10005", "甲厂", "F1", 10, 10, 1, "101", 10, 1, "", 1, 80])
    append("回退价待核", [*first[:10], None, *first[11:]])
    append("仅外购和库存", other, stock, pending)
    append("缺价", [*first[:7], None, *first[8:]], [*other[:7], None, *other[8:]])
    append("长行", *[[*stock[:1], "XYZ"*34 + str(i), *stock[2:]] for i in range(50)])
    book.save(path)
    book.close()


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    held = coupon(101, "甲厂", 5, 10)
    public = coupon(102, "乙厂", 6, 12)
    cart = [dict(name="测试物料", brand="", package="", code="", spec="", qty=13)]
    with (TempData() as root, patch.object(studio, "home", side_effect=ValueError("未连接工作台")),
          patch.object(deals, "fetch", side_effect=AssertionError("不应访问商城")) as fetch):
        os.environ.update(LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME="")
        settings.save_settings(root, dict(theme="dark", accent="#9a6bff", font_family="notosc",
                                          heading_font="notoserif", line_weight=1.5, auto_update=False))
        workspace.save(root, dict(cart=cart, cart_version=3))
        deals._write(root, deals.SNAP, dict(time=deals.now().isoformat(), coupons=[held, public]))
        deals.save_pref(root, dict(key=held["key"], mark="held"))
        source = Path(root) / "采购复核样表.xlsx"
        example(source)
        raw = source.read_bytes()
        server = make_server("127.0.0.1", 0, create_app(root, Path(os.environ.get("TP_WEB_DIR") or Path(ROOT) / "web")),
                             threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()),
                            str(server.server_port), str(source), str(Path(ROOT) / "示例" / "分批采购核对.csv")],
                           cwd=root, check=True, timeout=105)
            assert source.read_bytes() == raw
            assert deals.prefs(root)["marks"] == {held["key"]: "held"}
            assert workspace.read(root)["cart"] == cart and workspace.read(root)["cart_version"] == 3
            fetch.assert_not_called()
            exports = list((Path(root) / "采购清单").glob("*.xlsx"))
            assert len(exports) == 1, exports
            book = load_workbook(exports[0], read_only=True)
            try:
                assert list(book.active.values) == [("C10002", 8)]
            finally:
                book.close()
            print("PASS original workbook, cart and coupon marks untouched, one confirmed two-column batch only")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
