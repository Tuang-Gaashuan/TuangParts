"""TuangParts 服务端：Flask 应用工厂。业务都在 warehouse/，路由在 api/ 各蓝图里。

约定：
- 所有接口返回 JSON，失败也是 200 + {ok: false, error}，前端统一弹提示；
- 改数据的请求串行执行（都是「读整张 xlsx → 改 → 写回」），只读但耗时的 POST 不占锁；
- 桌面模式经 bridge.py 进程内调用，--no-window 走 HTTP，两边同一张路由表。
"""
from __future__ import annotations

import threading
import traceback
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from api import Ctx, browse, intake, items, ledger, outbound, purchase, system  # noqa: F401  Ctx 供 app.py 用
from warehouse.inventory import OpError

_WRITE_LOCK = threading.RLock()
UNLOCKED_POSTS = ("/api/intake/parse", "/api/outbound/match", "/api/boms/prepare", "/api/taobao/",
                  "/api/ai/", "/api/settings/ai/", "/api/open")


def create_app(app_dir: Path, web_dir: Path) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.update(JSON_AS_ASCII=False, APP_DIR=str(app_dir))
    web_dir = Path(web_dir)

    @app.before_request
    def guard():
        # HTTP 调试模式下本机任意网页都能请求 127.0.0.1：带 Origin 且不是本服务的一律拒绝；桌面模式没有 Origin
        origin = request.headers.get("Origin", "")
        if origin and origin.split("://", 1)[-1] != request.host:
            return jsonify({"ok": False, "error": "拒绝跨站请求"}), 403
        if request.method != "GET" and not request.path.startswith(UNLOCKED_POSTS):
            _WRITE_LOCK.acquire()
            g.locked = True
        return None

    @app.teardown_request
    def release(_exc):
        if g.pop("locked", False):
            _WRITE_LOCK.release()

    @app.errorhandler(Exception)
    def on_error(e):
        if isinstance(e, HTTPException):
            return jsonify({"ok": False, "error": f"{e.code} {e.name}"}), e.code
        if not isinstance(e, (OpError, ValueError)):
            traceback.print_exc()
        return jsonify({"ok": False, "error": str(e)})

    @app.get("/")
    def index():
        return send_from_directory(web_dir, "index.html")

    @app.get("/data/<path:rel>")
    def data_files(rel: str):
        # 背景图等：只允许读数据目录里的文件（旧版设置里背景图只存了文件名，所以先找 backgrounds/）
        root = Path(Ctx(app_dir).data_dir).resolve()
        for base in (root / "backgrounds", root):
            target = (base / rel).resolve()
            if target.is_relative_to(root) and target.is_file():
                return send_from_directory(target.parent, target.name)
        return ("", 404)

    for bp in (browse.bp, items.bp, intake.bp, outbound.bp, ledger.bp, purchase.bp, system.bp):
        app.register_blueprint(bp)
    return app
