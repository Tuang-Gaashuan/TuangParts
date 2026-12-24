"""临时仓库和模拟商城窗口。先构建 web，或用 TP_WEB_DIR 指向隔离构建。"""
import logging
import os
import subprocess
import threading
from pathlib import Path
from unittest.mock import patch

from flask import request
from werkzeug.serving import make_server
from _helper import ROOT, TempData
from server import create_app
from test_api import Api
from test_market import coupon, part
from warehouse import cart_snapshot, deals, mall_window, settings, studio, workspace


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    code, brand = "C17702047", "华轩阳电子"
    shop = part(code=code, brand=brand, model="HT7536S", package="SOT-23")
    regular = coupon(1, brand, 20, 21, couponName="20元华轩阳电子品牌商品券")
    student = coupon(2, brand, 21, 22, brandIds="1", customerType="student_auth",
                     couponName="21元华轩阳电子学生认证券")
    with (
        TempData() as root,
        patch.object(deals, "fetch", side_effect=[OSError("offline"), [regular, student]]) as network,
        patch.object(studio, "home", return_value=root),
        patch.object(studio, "_details", return_value={code: shop}),
        patch.object(cart_snapshot, "_downloads", return_value=Path(root)),
    ):
        os.environ.update(LOCALAPPDATA=root, CODEX_HOME=root, PARTS_STUDIO_HOME="")
        settings.save_settings(root, dict(theme="dark", accent="#9a6bff", font_family="notosc",
                                          heading_font="notoserif", line_weight=1.5))
        workspace.save(root, dict(cart=[dict(name="HT7536S", brand=brand, package="SOT-23",
                                            code=code, spec="", qty=23)], cart_version=1))
        app = create_app(root, Path(os.environ.get("TP_WEB_DIR") or Path(ROOT) / "web"))
        bridge = Api(root)
        downloads = Path(root) / "TuangParts"
        downloads.mkdir()

        @app.post("/_test/desktop-wallet")
        def desktop_wallet():
            # 仅临时服务器暴露本测试入口，走真实桌面桥的下载读取和时间判断。
            return bridge.post("/api/market/wallet", request.get_json())

        @app.post("/_test/desktop-window")
        def desktop_window():
            payload = request.get_json()
            body, result = payload["body"], payload["result"]
            if body.get("action") not in ("wallet-state", "wallet-connect", "wallet-forget",
                                          "wallet-auto", "wallet-automatic"):
                return {"ok": False, "error": "未知的测试操作"}

            # 保留真实桌面路由和按仓库保存的选项。仅替换 WebView2 窗口，不访问商城。
            def simulated_window(folder, remember, clear, *, background=False):
                assert folder.resolve().is_relative_to(Path(root).resolve())
                assert background == (body["action"] == "wallet-auto")
                marker = folder / "remember"
                if result.get("error"):
                    raise ValueError(result["error"])
                if clear:
                    marker.unlink(missing_ok=True)
                elif remember:
                    folder.mkdir(parents=True, exist_ok=True)
                    marker.touch()
                if "scan" in result or result.get("loginRequired"):
                    return {"snapshot": None, "scan": {}, **result}
                return result.get("snapshot")

            with patch.object(mall_window, "_run", side_effect=simulated_window):
                return bridge.post("/api/market/desktop", body)

        server = make_server("127.0.0.1", 0, app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(__file__).with_suffix(".cjs").resolve()),
                            str(server.server_port), str(downloads)], cwd=root, check=True, timeout=115)
            assert network.call_count == 2, "首次失败后应能重试，已有快照时不重复联网"
            assert deals.prefs(root)["marks"] == {regular["key"]: "used", student["key"]: "used"}
            assert workspace.read(root)["cart"][0]["qty"] == 23
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
