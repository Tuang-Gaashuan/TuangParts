"""桌面窗口回到前台时的核价联调。商品、活动、下载回执均为合成数据。"""
import logging
from datetime import timedelta
from pathlib import Path
import subprocess
import threading
from unittest.mock import patch

from werkzeug.serving import make_server
from _helper import ROOT, TempData
from test_market import coupon, part
from warehouse import studio, deals, workspace
from server import create_app


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    code = "C17702047"
    brand = "示例电子"
    record = part(code=code, brand=brand, model="HT7536S", package="SOT-23",
                  quantityMultiple=10, tiers=[dict(ladder=1, priceAfterDiscount=0.3296)])
    offer = coupon(brand=brand, minimum=21, amount=20,
                   couponValidEndTime=(deals.now()+timedelta(hours=4)).isoformat())
    alternatives = [coupon(i, brand, amount, minimum, brandIds="1")
                    for i,amount,minimum in [(2,21,22),(3,20,24),(4,15,19)]]
    with TempData() as root, patch.object(deals, "fetch", return_value=[offer,*alternatives]), \
            patch.object(studio, "home", return_value=root), \
            patch.object(studio, "_details", return_value={code:record}):
        deals.save_pref(root, dict(mode="digest"))
        deals.snapshot(root, "force")
        workspace.save(root, dict(cart=[dict(name="HT7536S", brand=brand, package="SOT-23",
                                           code=code, spec="", qty=67)], cart_version=1))
        server=make_server("127.0.0.1", 0, create_app(root, Path(ROOT)/"web"), threaded=True)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            subprocess.run(["node", str(Path(ROOT)/"tests/cart_focus.cjs"),str(server.server_port)],
                           cwd=root, check=True,timeout=75)
            assert workspace.read(root)["cart"][0]["qty"]==67
        finally:
            server.shutdown()
            server.server_close()


if __name__=="__main__":
    main()
