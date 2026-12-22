"""在隔离仓库测试设置界面，不读取用户配置或连接在线 AI。"""
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
from unittest.mock import patch

from werkzeug.serving import make_server

from _helper import ROOT, TempData, item
from server import create_app
from warehouse import settings, tables, workspace


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    web = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(ROOT) / "web"
    with TempData() as td, patch.dict(os.environ, {"LOCALAPPDATA": "", "CODEX_HOME": ""}):
        root = Path(td)
        os.environ.update(LOCALAPPDATA=td, CODEX_HOME=td)
        settings.save_settings(td, dict(theme="dark", accent="#9a6bff", font_family="notosc", heading_font="notoserif"))
        rows = [item("10kΩ", 23, brand="厚声", location="R03"), item("1kΩ", 110, brand="国巨", location="R01")]
        tables.save(td, "贴片电阻", [tables.row_from_item("贴片电阻", row) for row in rows])
        cart = [dict(name="RC0603FR-0710KL", brand="国巨", package="0603", spec="10kΩ ±1% 100mW",
                     qty=i + 1, code="C12345") for i in range(15)]
        workspace.save(td, dict(cart=cart, cart_version=1))
        server = make_server("127.0.0.1", 0, create_app(root, web), threaded=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port)],
                           cwd=ROOT, check=True, timeout=90)
            assert len(list((root / "backgrounds").glob("*.png"))) == 2
            assert settings.load_settings(td)["background"] == ""
        finally:
            server.shutdown()
            worker.join()
            server.server_close()


if __name__ == "__main__":
    main()
