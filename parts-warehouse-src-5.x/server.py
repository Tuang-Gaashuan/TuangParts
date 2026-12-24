"""TuangParts 服务端：Flask 应用工厂。业务都在 warehouse/，路由在 api/ 各蓝图里。

约定：
- 所有接口返回 JSON，失败也是 200 + {ok: false, error}，前端统一弹提示；
- 改数据的请求串行执行（都是「读整张 xlsx → 改 → 写回」），只读但耗时的 POST 不占锁；
- 桌面模式经 bridge.py 进程内调用，--no-window 走 HTTP，两边同一张路由表。
"""
from __future__ import annotations

import traceback
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from api import Ctx, browse, intake, items, ledger, outbound, purchase, studio, social, system, market, workflow  # noqa: F401  Ctx 供 app.py 用
from warehouse.inventory import OpError
from warehouse import transaction, settings
import os

_WRITE_LOCK = transaction.WRITE_LOCK
_STUDIO_TRANSACTIONS = {"/api/studio/read", "/api/studio/receive"}
_SOCIAL_READS = {"/api/social/overview", "/api/social/match", "/api/social/cached", "/api/social/match_local", "/api/social/resume"}
_UNLOCKED_EXACT = {
    "/api/health",
    "/api/open",
    "/api/update",
    "/api/market/parse",
    "/api/market/wallet",
    "/api/workflow/capabilities",
    "/api/workflow/clis",
}
UNLOCKED_POSTS = ("/api/intake/parse",  "/api/taobao/", "/api/social/paired_sync", "/api/market/cart",
                  "/api/ai/", "/api/settings/ai/",
                  "/api/intake/ocr", "/api/intake/camera", "/api/studio/search", "/api/studio/status",
                  "/api/studio/discover", "/api/studio/connect", "/api/update/",
                  "/api/studio/stage", "/api/studio/review", "/api/studio/match", "/api/market/read", "/api/market/estimate",
                  "/api/market/batch", "/api/market/workflow", "/api/workflow/cli-", "/api/market/sheets", "/api/market/desktop")


def _needs_repo_lock(path: str) -> bool:
    return (
        path.startswith("/api/")
        and path not in _SOCIAL_READS
        and path not in _STUDIO_TRANSACTIONS
        and path not in _UNLOCKED_EXACT
        and not path.startswith(UNLOCKED_POSTS)
    )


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
        if request.path.startswith("/api/"):
            root = os.environ.get("TUANGPARTS_DATA_DIR") or settings.resolve_data_dir(str(app_dir))
            g.profile_root = social.profile(os.path.abspath(root))
        if request.path.startswith("/api/social/") and g.get("social") and request.path not in ("/api/social/device", "/api/social/match_local"):
            # 同一会话内的刷新和权限变更保持有序。等待网络时其他本地请求不需要此锁。
            gate = social.session_lock(g.social)
            gate.acquire()
            g.social_lock = gate
            social.check_active(g.social)
        if _needs_repo_lock(request.path):
            # 涉及本机仓库的读取和提交使用同一进程锁并先检查未完成的恢复事务。前端刷新不会读到半次提交。
            _WRITE_LOCK.acquire()
            g.locked = True
            folder = g.profile_root
            guard_dir = transaction.writer(os.path.abspath(folder))
            guard_dir.__enter__()
            g.writer = guard_dir
            # 旧版撤回快照和活动日志留在原处，仅显式迁移工具可归档。
        return None

    @app.teardown_request
    def release(_exc):
        try:
            guard_dir = g.pop("writer", None)
            if guard_dir:
                guard_dir.__exit__(None, None, None)
        finally:
            if g.pop("locked", False):
                _WRITE_LOCK.release()
            gate = g.pop("social_lock", None)
            if gate:
                gate.release()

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
        if Path(rel).suffix.lower() not in {".png",".jpg",".jpeg",".webp",".bmp",".gif"}:
            return ("", 404)
        if any(f.startswith(".") for f in Path(rel).parts):
            return ("",404)
        for base in (root / "backgrounds", root):
            target = (base / rel).resolve()
            if target.is_relative_to(root) and target.is_file():
                return send_from_directory(target.parent, target.name)
        return ("", 404)

    for bp in (browse.bp, items.bp, intake.bp, outbound.bp, ledger.bp, purchase.bp, studio.bp, social.bp, system.bp, market.bp, workflow.bp):
        app.register_blueprint(bp)
    return app
