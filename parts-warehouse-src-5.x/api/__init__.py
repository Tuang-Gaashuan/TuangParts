# -*- coding: utf-8 -*-
"""路由蓝图共用的小工具：请求上下文、参数读取、统一返回。"""
import os
from pathlib import Path

from flask import current_app, jsonify, request, g, has_request_context

from warehouse import llm, migrate, settings as settings_mod


class Ctx:
    """一次请求的上下文：应用目录、设置、数据目录（TUANGPARTS_DATA_DIR 优先，测试/--data-dir 用）。"""

    def __init__(self, app_dir):
        self.app_dir = str(app_dir)
        self.settings = settings_mod.load_settings(self.app_dir)
        override = os.environ.get("TUANGPARTS_DATA_DIR", "").strip()
        self.data_dir = os.path.abspath(override) if override else settings_mod.resolve_data_dir(self.app_dir)
        if has_request_context():
            self.data_dir = g.get("profile_root", self.data_dir)
        os.makedirs(self.data_dir, exist_ok=True)


    @property
    def ai(self):
        return llm.ai_config(self.settings)


def ctx() -> Ctx:
    return Ctx(current_app.config["APP_DIR"])


def body() -> dict:
    return request.get_json(silent=True) or {}


def arg(name: str, default: str = "") -> str:
    return (request.args.get(name) or default).strip()


def ok(**data):
    return jsonify({"ok": True, **data})


def fail(msg, **extra):
    return jsonify({"ok": False, "error": str(msg), **extra})


def app_dir() -> Path:
    return Path(current_app.config["APP_DIR"])
