"""TuangParts 桌面启动器。默认用 WebView2 在进程内操作当前仓库。
--no-window 只在本机提供开发服务。--friends-window 打开独立好友服务面板。
--hub 运行独立好友服务。--self-test 在临时目录自检桌面及本机 HTTPS 服务。
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

from bridge import Bridge, desktop_html, load_ui_state

FROZEN = getattr(sys, "frozen", False)


def app_dir() -> Path:
    if FROZEN:
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def web_dir(base: Path) -> Path:
    # onefile: 资源解包到 _MEIPASS；onedir / 源码: 与程序同级
    meipass = getattr(sys, "_MEIPASS", None)
    for cand in (Path(meipass) / "web" if meipass else None, base / "web", base / "_internal" / "web"):
        if cand and (cand / "index.html").exists():
            return cand
    return base / "web"


def setup_logging(base: Path) -> None:
    if not FROZEN:
        return
    try:
        log_dir = base / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        f = open(log_dir / "app.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = f
        sys.stderr = f
    except Exception:  # noqa: BLE001
        sys.stdout = open(os.devnull, "w")  # noqa: SIM115
        sys.stderr = sys.stdout


def free_port(preferred: int = 5000) -> int:
    for port in (preferred, 0):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
        except OSError:
            continue
    raise RuntimeError("找不到可用端口")


def wait_ready(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                return True
        except OSError:
            time.sleep(0.1)
    return False


class Api(Bridge):
    """暴露给前端的全部能力：request/data_url/ui_set（见 bridge.py）+ 原生对话框。"""

    def friends_host(self):
        """打开好友服务控制面板。面板启动后仍由用户选择地址并启动。"""
        import subprocess
        if FROZEN:
            args=[sys.executable,"--friends-window"]
        else:
            args=[sys.executable,str(Path(__file__).resolve()),"--friends-window"]
        subprocess.Popen(args, cwd=str(app_dir()), creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        return True

    def choose_dir(self) -> str:
        try:
            import webview

            win = webview.windows[0]
            res = win.create_file_dialog(webview.FOLDER_DIALOG)
            if not res:
                return ""
            return res[0] if isinstance(res, (list, tuple)) else str(res)
        except Exception:  # noqa: BLE001
            return ""

    def choose_file(self) -> str:
        """原生"选择文件"对话框（更新用）。"""
        try:
            import webview

            win = webview.windows[0]
            res = win.create_file_dialog(
                webview.OPEN_DIALOG, allow_multiple=False,
                file_types=("可执行程序 (*.exe)", "所有文件 (*.*)"),
            )
            if not res:
                return ""
            return res[0] if isinstance(res, (list, tuple)) else str(res)
        except Exception:  # noqa: BLE001
            return ""


def serve_http(flask_app, preferred: int):
    """HTTP 模式（--no-window 调试 / 桌面窗口不可用时的浏览器兜底）。"""
    from werkzeug.serving import make_server

    port = free_port(preferred)
    srv = make_server("127.0.0.1", port, flask_app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if not wait_ready(port, 10):
        raise RuntimeError("服务启动超时")
    return srv, f"http://127.0.0.1:{port}/"


def block_until_ctrl_c(srv) -> None:
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()


def main(argv: list[str] | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else argv
    if "--mcp" in args_in or (FROZEN and Path(sys.executable).stem=="TuangParts-MCP"):
        from warehouse.mcp_service import serve
        return serve(app_dir())
    if "--self-test" in args_in:
        setup_logging(app_dir())
        from diagnostics import check_desktop
        return check_desktop(web_dir(app_dir()),Api)
    if "--friends-window" in args_in or (FROZEN and Path(sys.executable).stem in ("TuangParts-Friends","启动好友服务")):
        from community.controller import window
        setup_logging(app_dir())
        window(app_dir(),web_dir(app_dir()))
        return 0
    if "--hub" in args_in:
        from community.service import main as run_hub
        setup_logging(app_dir())
        run_hub([x for x in args_in if x!="--hub"])
        return 0
    parser = argparse.ArgumentParser(description="TuangParts")
    parser.add_argument("--port", type=int, default=5000, help="仅 HTTP 模式使用")
    parser.add_argument("--no-window", action="store_true")
    parser.add_argument("--data-dir", default="")
    args = parser.parse_args(argv)

    base = app_dir()
    setup_logging(base)
    if not FROZEN:
        sys.path.insert(0, str(base))

    from server import Ctx, create_app

    if args.data_dir:
        os.environ["TUANGPARTS_DATA_DIR"] = str(Path(args.data_dir).resolve())

    web = web_dir(base)
    flask_app = create_app(base, web)
    data_dir = lambda: Ctx(base).data_dir  # noqa: E731  与请求时同一套解析（--data-dir / settings.data_dir）

    if args.no_window:
        srv, url = serve_http(flask_app, args.port)
        print(f"TuangParts {url}  data={data_dir()}  frozen={FROZEN}", flush=True)
        block_until_ctrl_c(srv)
        return 0

    def warm_inventory():
        from warehouse import tables, transaction
        try:
            path=data_dir()
            with transaction.local(path):
                tables.all_tables(path,with_uncat=True)
        except (OSError, ValueError):
            # 首屏接口会报告文件错误，预读失败不阻止窗口启动。
            return

    threading.Thread(target=warm_inventory, name="inventory-warmup", daemon=True).start()
    try:
        import webview

        html = desktop_html(web, load_ui_state(data_dir()))
        print(f"TuangParts desktop (no port)  data={data_dir()}  frozen={FROZEN}", flush=True)
        # maximized：高分屏（200% 缩放）下，固定像素尺寸等于「窗口只有半个屏幕」，
        # 直接最大化可以保证 CSS 视口够大；同时给出还原尺寸与最小尺寸。
        webview.create_window(
            "TuangParts", html=html,
            width=1280, height=840, min_size=(980, 620),
            maximized=True, js_api=Api(flask_app, data_dir),
        )
        webview.start()
    except Exception as e:  # noqa: BLE001
        print(f"桌面窗口不可用（{e}），改用默认浏览器", file=sys.stderr)
        srv, url = serve_http(flask_app, args.port)
        webbrowser.open(url)
        block_until_ctrl_c(srv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
