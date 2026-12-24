"""采购表复核的缓存和迟到响应，仅使用临时仓库和虚构报价。"""
from pathlib import Path
import logging
import os
import subprocess
import threading
from unittest.mock import patch

from werkzeug.serving import make_server
from _helper import ROOT, TempData
from purchase_review_ui import example
from server import create_app
from test_market import coupon
from warehouse import deals, studio


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    web = Path(os.environ.get("TP_WEB_DIR") or Path(ROOT) / "web")
    with (TempData() as root, patch.object(studio, "home", side_effect=ValueError("未连接工作台")),
          patch.object(deals, "fetch", side_effect=AssertionError("不应访问商城")) as fetch,
          patch.dict(os.environ, LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME="")):
        held, public = coupon(101, "甲厂", 5, 10), coupon(102, "乙厂", 6, 12)
        deals._write(root, deals.SNAP, dict(time=deals.now().isoformat(), coupons=[held, public]))
        deals.save_pref(root, dict(key=held["key"], mark="held"))
        source = Path(root) / "切页复核.xlsx"
        example(source)
        with make_server("127.0.0.1", 0, create_app(root, web), threaded=True) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()),
                                str(server.server_port), str(source)], cwd=root, check=True, timeout=60)
                fetch.assert_not_called()
                assert deals.prefs(root)["marks"] == {held["key"]: "held"}
                assert not list((Path(root) / "采购清单").glob("*.xlsx"))
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    main()
