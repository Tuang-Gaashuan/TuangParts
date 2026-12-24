# -*- coding: utf-8 -*-
"""元器件仓库 — 统一设置 (数据路径 / AI 接口 / 界面主题)。

存于 data/settings.json (exe 旁的可写文件), 不打包进程序。
兼容旧版 data/ai_config.json (迁移后优先 settings.json)。

主题色系: theme 为 CSS 主题名 (light-blue / dark / green / orange / purple)。
背景图: 上传后存 data/backgrounds/<文件>, 路径记录在 settings。
"""

import json
import os
import shutil

DEFAULT_SETTINGS = {
    "auto_update": True,       # 启动后静默检查正式版，下载和安装均由用户确认
    "studio_dir": "",
    "data_dir": "",            # 空 = 使用程序默认 data/ 目录
    "theme": "light-blue",     # 界面色系
    "background": "",          # 背景图相对 data 的路径 (如 backgrounds/xxx.png)
    "bg_brightness": 100,      # 背景图亮度 % (30-200)
    "bg_opacity": 100,         # 背景图透明度 % (0-100)
    "card_opacity": 100,       # 卡片透明度 % (0-100)
    "bg_fill": "cover",        # 背景图填充方式
    "font_size": 100,          # 全局字号比例 %
    "dark_strength": 72,       # 背景遮罩深色强度 %
    "font_family": "system",  # 正文字体 id（见 web/static/app.js 的 FONT_STACKS）
    "heading_font": "auto",    # 标题字体 id（auto = 跟随主题自带的显示字体）
    "line_weight": 1.5,        # 线框粗细 px（1 / 1.5 / 2）
    "accent": "",              # 主体色 hex（空 = 跟随主题自带的强调色）
    "ai": {
        "provider": "online",   # online=在线API | ollama=本地离线模型
        "base_url": "https://api.deepseek.com",
        "api_key": "",          # 仅由本机 data/settings.json 或设置页保存
        "model": "deepseek-chat",
    },
}


def settings_path(app_dir: str) -> str:
    return os.path.join(app_dir, "data", "settings.json")


def _migrate_legacy(app_dir: str, s: dict) -> dict:
    """旧版 ai_config.json 迁移到 settings.json 的 ai 段。"""
    legacy = os.path.join(app_dir, "data", "ai_config.json")
    if os.path.exists(legacy) and not s["ai"].get("api_key"):
        try:
            with open(legacy, encoding="utf-8") as f:
                old = json.load(f)
            s["ai"] = {
                "base_url": old.get("base_url", DEFAULT_SETTINGS["ai"]["base_url"]),
                "api_key": old.get("api_key", ""),
                "model": old.get("model", DEFAULT_SETTINGS["ai"]["model"]),
            }
        except (json.JSONDecodeError, OSError):
            pass
    return s


def load_settings(app_dir: str) -> dict:
    """读取设置 (应用默认值 + 迁移旧配置)。"""
    s = json.loads(json.dumps(DEFAULT_SETTINGS))  # 深拷贝
    saved = {}
    p = settings_path(app_dir)
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                saved = json.load(f)
            for k in s:
                if k in saved:
                    if isinstance(s[k], dict) and isinstance(saved[k], dict):
                        s[k].update(saved[k])
                    else:
                        s[k] = saved[k]
        except (json.JSONDecodeError, OSError):
            pass
    s = _migrate_legacy(app_dir, s)
    return s


def save_settings(app_dir: str, patch: dict) -> dict:
    """合并保存设置。patch 可为部分字段；ai.api_key 不传 = 不改，传 "" = 清除。"""
    key = (patch.get("ai") or {}).get("api_key") if isinstance(patch.get("ai"), dict) else None
    if key and ("*" in key or "\u2022" in key):
        raise ValueError("API Key 里有 * 或 •，像是打码后的值，没有保存")
    s = load_settings(app_dir)
    for k, v in patch.items():
        if k == "ai" and isinstance(v, dict):
            s["ai"].update(v)
        elif k in s:
            s[k] = v
    p = settings_path(app_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)
    return s


def resolve_data_dir(app_dir: str) -> str:
    """实际数据目录: 用户配置优先, 否则默认 app_dir/data。"""
    s = load_settings(app_dir)
    custom = (s.get("data_dir") or "").strip()
    if custom:
        return os.path.abspath(custom)
    return os.path.join(app_dir, "data")


def public_view(s: dict) -> dict:
    """对外展示：API Key 只告诉有没有，不回传任何片段。"""
    view = {k: v for k, v in s.items() if k != "ai"}
    ai = s.get("ai", {})
    view["ai"] = {"provider": ai.get("provider", "online"), "base_url": ai.get("base_url", ""),
                  "model": ai.get("model", ""), "api_key_set": bool(ai.get("api_key"))}
    return view
