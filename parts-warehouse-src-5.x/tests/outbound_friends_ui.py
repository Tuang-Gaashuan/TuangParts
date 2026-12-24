"""核料与好友共享的缓存、切页和迟到响应回归。仅使用回环站点和临时测试账号。"""
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
from unittest.mock import patch

from werkzeug.serving import make_server

from _helper import ROOT, TempData
from bridge import Bridge
from server import create_app
from test_friends import Client, connect
from test_grants import allow, borrow


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    web = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(ROOT) / "web"
    with TempData() as root, patch.dict(os.environ, LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME=""):
        app = create_app(root, web)
        api = Bridge(app, lambda: root)
        owner, peer = Client(api, "owner"), Client(api, "friend1")
        owner.seed(17)
        peer.seed(5)
        connect(owner, peer)
        allow(owner, peer, 3)
        allow(peer, owner, 3)
        borrow(owner, peer, 2)
        server = make_server("127.0.0.1", 0, app, threaded=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()), str(server.server_port)],
                           cwd=ROOT, check=True, timeout=100)
            assert owner.stock() == 17 and peer.stock() == 5
            overview = owner.act("overview")
            assert len(overview["loans"]) == 1 and overview["loans"][0]["state"] == "asking"
        finally:
            server.shutdown()
            worker.join()
            server.server_close()


if __name__ == "__main__":
    main()
