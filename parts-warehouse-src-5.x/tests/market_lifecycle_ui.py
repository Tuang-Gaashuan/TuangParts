"""本地合成券、清单与桌面桥。验证缓存页的请求与自动检查生命周期。"""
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
from test_market import coupon, part
from warehouse import deals, studio, workspace


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    web = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("TP_WEB_DIR") or Path(ROOT) / "web")
    shop = part()
    coupons = [coupon(i, brandIds="1") for i in range(1, 16)]
    with (TempData() as root,
          patch.dict(os.environ, LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME=""),
          patch.object(deals, "fetch", return_value=coupons),
          patch.object(studio, "home", return_value=root),
          patch.object(studio, "_details", return_value={shop["code"]: shop})):
        workspace.save(root, dict(cart=[dict(name=shop["model"], brand=shop["brand"], package="0603",
                                            code=shop["code"], spec="", qty=10)], cart_version=1))
        deals._write(root, deals.SNAP, dict(time=deals.now().isoformat(), coupons=coupons))
        server = make_server("127.0.0.1", 0, create_app(root, web.resolve()), threaded=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port)],
                           cwd=ROOT, check=True, timeout=100)
            assert not deals.prefs(root)["marks"]
            assert workspace.read(root)["cart"][0]["qty"] == 12
        finally:
            server.shutdown()
            worker.join()
            server.server_close()


if __name__ == "__main__":
    main()
