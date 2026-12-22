"""用临时仓库和本地模拟发行频道验收桌面更新，禁止实际下载、启动安装程序。"""
from pathlib import Path
import logging
import os
import subprocess
import threading
from unittest.mock import patch
from werkzeug.serving import make_server
from _helper import ROOT, TempData
from server import create_app
from warehouse import settings, app_version


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME=""), \
            patch.object(app_version,"check_latest_release",side_effect=AssertionError("禁止联网")) as online:
        settings.save_settings(root, dict(theme="dark", accent="#9a6bff", font_family="notosc", heading_font="notoserif"))
        server = make_server("127.0.0.1",0,create_app(root,Path(ROOT)/"web"),threaded=True)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            subprocess.run(["node",Path(__file__).with_suffix(".cjs").resolve(),str(server.server_port)],
                           cwd=ROOT, check=True, timeout=90)
            online.assert_not_called()
            assert settings.load_settings(root)["auto_update"] is False
        finally:
            server.shutdown()
            server.server_close()
