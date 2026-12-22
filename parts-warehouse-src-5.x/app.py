"""TuangParts 启动器：桌面窗口（默认，不开端口）/ 本地 HTTP 服务（调试）。

为什么要自己写：旧发行包把 Flask 入口编译进 exe，绑定死 5000 端口、且以 GUI 子系统运行
（没有 stdout，Flask 启动横幅写日志时会抛 OSError 22，服务直接起不来）。这里：

- 桌面模式：页面内联进 WebView2，前端经 pywebview js_api 在进程内调路由表（bridge.py），
  不监听任何端口，也就没有「端口被占 / 被系统保留 → 白屏」和本机其他网页越权调接口的问题；
- --no-window：用 werkzeug 的 make_server 起服务，不经过 `flask run` 的日志横幅；
- HTTP 模式端口先试 5000，被占用/被系统保留时自动换一个空闲端口；
- 桌面窗口用 pywebview（WebView2）；不可用时退回默认浏览器；
- stdout/stderr 在窗口模式下重定向到 logs/app.log，避免写控制台崩溃。

命令行：
  python app.py                 # 正常启动（窗口，无端口）
  python app.py --no-window     # 只起 HTTP 服务，便于调试/被浏览器访问/跑 smoke_test
  python app.py --no-window --port 5099  # 指定端口（仅 HTTP 模式）
  python app.py --data-dir DIR  # 临时覆盖数据目录（不写 settings.json）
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
    parser = argparse.ArgumentParser(description="TuangParts")
    parser.add_argument("--port", type=int, default=5000, help="仅 HTTP 模式使用")
    parser.add_argument("--no-window", action="store_true")
    parser.add_argument("--data-dir", default="")
    args = parser.parse_args(argv)

    base = app_dir()
    setup_logging(base)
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
