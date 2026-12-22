# -*- coding: utf-8 -*-
"""前端产物 web/index.html：单文件、无外链资源；桌面 boot 脚本能注入且转义 </script>。"""
import re
from pathlib import Path

from _helper import ROOT

from bridge import desktop_html

WEB = Path(ROOT) / "web"


def test_single_file_no_external():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert '<div id="app">' in html and "<head>" in html
    assert not re.search(r'<(script|link|img)[^>]+(src|href)="(https?:)?//', html), "有外链资源"
    assert not re.search(r'<script[^>]+src=', html), "脚本没有内联"
    assert not re.search(r'<link[^>]+rel="?stylesheet', html), "样式没有内联"
    assert 'id="i-cat-unclassified"' in html  # 图标 sprite 在


def test_desktop_boot_inject():
    out = desktop_html(WEB, {"sidebar_width": 240, "x": "</script><b>"})
    head = out.split("<head>", 1)[1][:300]
    assert head.startswith("<script>window.__TP_DESKTOP__=true;window.__TP_UI__=")
    assert "</script><b>" not in head and "<\\/script>" in head
