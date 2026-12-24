"""用临时仓库和浏览器网络记录检查 KeepAlive 的读请求与草稿边界。"""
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
from warehouse import deals, inventory


def main():
    web = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(ROOT) / "web"
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root, CODEX_HOME=root), \
            patch.object(deals, "fetch", side_effect=AssertionError("禁止联网")) as fetch:
        inventory.intake(root, [
            item("STM32F103C8T6", 1, "ST", "LQFP-48", sub="单片机(MCU / MPU / SOC)"),
            *(item(f"R{i:03d}", 20, f"厂商{i:03d}", sub="贴片电阻", location=f"A-{i:03d}")
              for i in range(60)),
        ])
        server = make_server("127.0.0.1", 0, create_app(root, web), threaded=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port)],
                           cwd=ROOT, check=True, timeout=100)
            fetch.assert_not_called()
        finally:
            server.shutdown()
            worker.join()
            server.server_close()


if __name__ == "__main__":
    main()
