"""前端 ↔ 后端的进程内桥：桌面模式不开端口、不走网络。

- 页面：web/index.html（Vite 单文件产物）注入 boot 脚本后直接交给 WebView2（html=），
  不需要任何本地 HTTP 服务；
- 接口：前端调用 window.pywebview.api.request(method, path, body, form)，这里把请求交给
  server.create_app() 的同一张路由表在本进程内执行（Flask test_client，不创建 socket）。
  路由表仍是唯一业务入口；--no-window 调试模式下同一套路由走 HTTP。
- 内联页面的 origin 是 about:blank，localStorage 不可用 → 界面小状态存 <data>/ui_state.json。
"""
from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
from urllib.parse import quote

UI_STATE = "ui_state.json"


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def desktop_html(web_dir: Path, ui_state: dict) -> str:
    """web/index.html 是 Vite 打出来的单文件（CSS/JS/图标都已内联），只需在 <head> 里注入 boot 脚本。"""
    html = (Path(web_dir) / "index.html").read_text(encoding="utf-8")
    boot = "window.__TP_DESKTOP__=true;window.__TP_UI__=" + json.dumps(ui_state, ensure_ascii=False) + ";"
    if "<head>" not in html:
        raise RuntimeError("index.html 缺少 <head>，无法注入启动脚本")
    # "</" 转义，防止 ui_state 里的字符串提前闭合 <script>
    return html.replace("<head>", "<head><script>" + boot.replace("</", "<\\/") + "</script>", 1)


class Bridge:
    """进程内调用路由表。方法会被 pywebview 暴露给前端（window.pywebview.api.*）。"""

    def __init__(self, flask_app, data_dir_fn):
        self._app = flask_app
        self._data_dir = data_dir_fn  # 每次现取：设置里改了数据目录要立即生效

    def request(self, method="GET", path="/", body=None, form=None, session=None):
        method = str(method or "GET").upper()
        path = str(path or "")
        if not path.startswith("/api/"):
            return {"ok": False, "error": f"不支持的路径: {path}"}
        kw: dict = {"headers": {"X-TP-Session": str(session)}} if session else {}
        kw["environ_overrides"] = {"tuangparts.desktop": True}
        if form:
            data: dict = {k: str(v) for k, v in (form.get("fields") or {}).items()}
            for f in form.get("files") or []:
                item = (io.BytesIO(base64.b64decode(f.get("b64") or "")), f.get("name") or "upload")
                data.setdefault(f.get("field") or "file", []).append(item)
            kw.update(data=data, content_type="multipart/form-data")
        elif body is not None:
            kw.update(data=body if isinstance(body, str) else json.dumps(body, ensure_ascii=False),
                      content_type="application/json")
        resp = self._app.test_client().open(path, method=method, **kw)
        try:
            if resp.is_json:
                return resp.get_json()
            if resp.status_code >= 400:
                return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.get_data(as_text=True)[:200]}"}
            return {"ok": True, "mimetype": resp.mimetype, "b64": _b64(resp.get_data())}
        finally:
            resp.close()

    def data_url(self, rel=""):
        """数据目录里的文件（背景图）→ data: URL；越界检查复用 /data/<rel> 路由。"""
        resp = self._app.test_client().get("/data/" + quote(str(rel)))
        try:
            if resp.status_code != 200:
                return ""
            return f"data:{resp.mimetype};base64,{_b64(resp.get_data())}"
        finally:
            resp.close()

    def ui_set(self, key="", value=None):
        path = Path(self._data_dir()) / UI_STATE
        state = load_ui_state(path.parent)
        if value is None:
            state.pop(str(key), None)
        else:
            state[str(key)] = str(value)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        return True


def load_ui_state(data_dir) -> dict:
    try:
        state = json.loads((Path(data_dir) / UI_STATE).read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}
