"""在临时仓库中核对淘宝导入入口、窄屏布局、取消、确认和重导。先构建 web。"""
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
from warehouse import deals, studio, taobao


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with (
        TempData() as root,
        patch.object(deals, "fetch", side_effect=AssertionError("禁止联网")) as network,
        patch.object(studio, "home", side_effect=ValueError("未连接工作台")),
        patch.object(taobao, "status", return_value={"ok": True, "clientRunning": False}),
        patch.object(taobao, "read_orders", return_value={"ok": False, "error": "请先登录"}) as read,
    ):
        os.environ.update(LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME="")
        server = make_server("127.0.0.1", 0, create_app(root, Path(ROOT) / "web"), threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port)],
                           cwd=ROOT, check=True, timeout=95)
            read.assert_called_once()
            network.assert_not_called()
            api = Api(root)
            assert api.must(api.get("/api/dashboard"))["stats"]["qty"] == 192
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
