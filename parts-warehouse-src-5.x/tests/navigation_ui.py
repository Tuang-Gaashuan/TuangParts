"""仅在回环临时仓库中验证全局键盘、切页和迁移流程。可传入独立的前端构建目录。"""
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
from unittest.mock import patch

from werkzeug.serving import make_server

from _helper import ROOT, item
from test_warehouse_copy import accounts
from server import create_app


def main():
    web = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(ROOT) / "web"
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with accounts() as (_, old, peer):
        root = Path(os.environ["TUANGPARTS_DATA_DIR"])
        old.seed(9)
        old.call("items/add", dict(sub="未分类", item=item("待识别", "")))
        old.call("boms/save", dict(name="样板", items=[dict(item=item("10k", 3), selected={})]))
        with patch.dict(os.environ, {"LOCALAPPDATA": str(root)}):
            server = make_server("127.0.0.1", 0, create_app(root, web), threaded=True)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port)],
                               cwd=ROOT, check=True, timeout=95)
                assert old.stock() == peer.stock() == 9
            finally:
                server.shutdown()
                worker.join()
                server.server_close()


if __name__ == "__main__":
    main()
