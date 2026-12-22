"""独立本机仓库。界面确认、撤销候选均不写库存。"""
import logging
import os
from pathlib import Path
import subprocess
import threading
from unittest.mock import patch
from werkzeug.serving import make_server
from _helper import ROOT, TempData
from server import create_app
from test_api import Api
from test_workflows import add


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME=""):
        api = Api(root)
        add(api, 2, "R01", "10kΩ", brand="国巨", spec="±1% 1/8W C12345")
        add(api, 4, "R03", "10000Ω", brand="厚声", spec="±0.5% 250mW C23456")
        add(api, 1, "R05", "10kΩ", brand="风华", spec="±1% 125mW C34567")
        add(api, 10, "R04", "10kΩ", brand="示例", spec="±5% C99999")
        web = os.environ.get("TP_BOM_BUILD") or Path(ROOT)/"web"
        server = make_server("127.0.0.1", 0, create_app(root, web), threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port)],
                           cwd=ROOT, check=True, timeout=60)
            assert api.must(api.get("/api/dashboard"))["stats"]["qty"] == 17
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
