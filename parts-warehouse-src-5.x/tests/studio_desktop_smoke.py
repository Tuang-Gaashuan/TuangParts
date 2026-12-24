"""显式指定 b2 安装目录，在临时 Windows 用户目录验证真实接口。不会使用当前用户项目。"""
import argparse
import json
import logging
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
from unittest.mock import patch
from werkzeug.serving import make_server

from _helper import ROOT
from test_api import Api
from server import create_app
from warehouse import settings, studio, studio_install, workspace


def browser_check(root, release, browser_env):
    """沿用同一临时项目库，走编译后的采购页面，不写入工作台。"""
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    settings.save_settings(str(root), dict(theme="dark", accent="#9a6bff", font_family="notosc",
                                           heading_font="notoserif", line_weight=1.5, auto_update=False))
    workspace.save(root, dict(cart=[dict(code="C17702047", qty=17, name="HT7536S", package="SOT-23",
                                         brand="", spec="")], cart_version=1))
    server = make_server("127.0.0.1", 0, create_app(str(root), Path(ROOT)/"web"), threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with patch.object(studio, "transfer", side_effect=AssertionError("预览不应写入工作台")) as write:
            subprocess.run(["node", Path(__file__).with_suffix(".cjs").resolve(), str(server.server_port),
                            str(release["build"]), release["catalogVersion"]], cwd=ROOT, env=browser_env,
                           check=True, timeout=135)
            write.assert_not_called()
    finally:
        server.shutdown()
        server.server_close()


def run(base, browser=False):
    base = studio_install.checked(base)
    release = studio.release_info(base)
    assert release["kind"] == "desktop" and release["build"] and (base/"stop.mjs").is_file()
    with tempfile.TemporaryDirectory(prefix="tuangparts-b2-") as tmp:
        root = Path(tmp).resolve()
        settings = {}
        for name in ("LOCALAPPDATA", "APPDATA", "CODEX_HOME", "USERPROFILE", "HOME"):
            (root/name).mkdir()
            settings[name] = str(root/name)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        settings.update(PORT=str(port), PARTS_NONINTERACTIVE="1", TUANGPARTS_DATA_DIR=str(root/"stock"))
        (root/"stock").mkdir()
        # Playwright 自建临时浏览器配置。工作台的模拟 Windows 用户目录会干扰 Chrome 识别该配置。
        browser_env = os.environ.copy()
        with patch.dict(os.environ, settings), patch.object(studio_install, "installed", return_value=[base]):
            os.environ.pop("PARTS_STUDIO_HOME", None)
            library = studio_install.data_dir(base)
            assert library.is_relative_to(root) and not library.exists()
            api = Api(root/"stock")
            def cli(script, *args):
                return subprocess.run([str(base/"runtime/node.exe"), str(base/script), *args], cwd=base,
                                      capture_output=True, encoding="utf8", timeout=120, check=True,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            try:
                assert api.must(api.get("/api/studio/discover"))["current"]["home"] == str(base)
                with patch.object(studio, "start", wraps=studio.start) as launch:
                    status = api.must(api.get("/api/studio/status"))
                    assert status["projects"] == [] and not status["catalogMismatch"]
                    assert api.must(api.post("/api/studio/connect", {"path":str(base)}))["dataDir"] == str(library)
                    assert launch.call_count == 1
                catalog = json.loads(cli("cli.mjs", "update", "status", "--json"))["catalog"]
                assert status["catalog"]["parts"] == catalog["products"]
                assert status["release"]["catalogVersion"] == catalog["version"]
                print("PASS", release["version"], release["date"], "b"+str(release["build"]),
                      catalog["products"], "products, one cold start, reused, latest historical quote", status["lastQuote"])
                capabilities = api.must(api.get("/api/workflow/capabilities"))
                assert capabilities["schema"] == "workflow.v1" and capabilities["connected"]
                assert capabilities["multiBatchStage"] and capabilities["liveQuote"]
                request = dict(name="HT7536S", package="SOT-23", qty=17, code="C17702047")
                fits = api.must(api.post("/api/studio/match", dict(q=request["code"], need=request)))["parts"]
                assert fits[0]["fit"]["planned"] == 20
                if browser:
                    browser_check(root/"stock", release, browser_env)
                for qty in (101, 17):
                    payload = dict(name="隔离验收", items=[dict(request, qty=qty)])
                    review = api.must(api.post("/api/studio/review",payload))
                    assert not review["blocked"] and review["quote"]["complete"]
                    actual, price = review["quote"]["lines"][0]["actual"], review["quote"]["subtotalCents"]
                    print("PASS BOM",qty,"->", actual,"pieces,",price,"cents")
                    if release["catalogVersion"] == "20261220.1":
                        assert (actual, price) == ((110, 2648) if qty == 101 else (20, 580))
                staged = api.must(api.post("/api/studio/stage", dict(**payload, digest=review["digest"],
                                                                    request_id=studio.ident())))
                assert staged["staged"] and staged["items"][0]["actualQuantity"] == 20
                assert len(api.must(api.get("/api/studio/status"))["projects"]) == 1
                api.bad(api.post("/api/studio/read", dict(id=staged["project"])), "尚无已应用")
                assert not workspace.read(root/"stock").get("arrivals")
                print("PASS pending proposal",staged["amount"],"cents, no receipt from unconfirmed project")
                batches = [dict(name="模拟批次 "+str(n), items=[dict(code=request["code"], qty=n)]) for n in (20, 110)]
                group = api.must(api.post("/api/studio/stage-batches", dict(
                    name="隔离多批测试", batches=batches, request_id=studio.ident())))
                assert group["staged"] and group["batchCount"] == 2
                assert group["project"] != staged["project"]
                api.bad(api.post("/api/studio/read", dict(id=group["project"])), "尚无已应用")
                assert not workspace.read(root/"stock").get("arrivals")
                print("PASS workflow.v1 capabilities, two batches staged for confirmation only")
            finally:
                if (library/"server-control.json").is_file():
                    cli("stop.mjs")
                    print("PASS isolated instance stopped")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--browser", action="store_true", help="同时用本机 Playwright 验证采购和连接设置")
    args = parser.parse_args()
    run(args.directory, args.browser)
