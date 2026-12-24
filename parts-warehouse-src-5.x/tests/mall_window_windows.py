"""临时仓库中的原生 WebView2。默认只用离线券面，--official 另验官网未登录跳转。"""
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

from _helper import ROOT
from test_api import Api
from test_coupon_wallet import feed, selection, voucher
from warehouse import coupon_wallet, deals, mall_window


def main():
    import webview
    outcome = []
    with tempfile.TemporaryDirectory(prefix="tp-mall-qa-", ignore_cleanup_errors=True) as temp:
        root = Path(temp)
        stock = root / "stock"
        os.environ.update(LOCALAPPDATA=temp, TUANGPARTS_DATA_DIR=str(stock))
        stock.mkdir()
        win = webview.create_window("QA", html="<h1>QA</h1>", hidden=True, focus=False)

        def run():
            try:
                assert win.events.loaded.wait(15)
                exercise(stock)
                outcome.append(True)
            except Exception:
                traceback.print_exc()
            finally:
                win.destroy()

        webview.start(run, gui="edgechromium", storage_path=str(root / "main"))
        assert outcome == [True]


def exercise(stock):
    import json
    from Microsoft.Web.WebView2.Core import CoreWebView2WebResourceContext
    from System import Array, Byte
    from System.Drawing import Size
    from System.IO import MemoryStream
    from System.Windows.Forms import Timer, TextRenderer

    a = Api(str(stock))
    v = voucher(11)
    feed(stock, [v])
    show = mall_window._show
    events, errors = [], []
    mode = ""
    card = """<article><strong>￥10</strong><span>满11元可用</span>
              <p>10元甲牌品牌商品券</p><button>去使用</button></article>"""
    next_btn = '<nav class="pagination"><b aria-current="page">1</b><a href="?pageNo=2">下一页</a></nav>'
    fixture = '<!doctype html><meta charset="utf-8"><p>不应回传的页面信息</p>'
    inspect = """(() => {
      const rect = s => {
        const el = document.querySelector(s)
        if (!el) return null
        const {left, top, right, bottom, width} = el.getBoundingClientRect()
        return [left, top, right, bottom, width]
      }
      return {w:innerWidth, h:innerHeight, scroll:document.documentElement.scrollWidth,
        qr:rect('.scan-login .qr-wrap'), tabs:rect('.base-tabs__nav'), login:rect('.login-init-card')}
    })()"""

    def hidden(form, owner, view, ready):
        timer = Timer()
        timer.Interval = 170
        form.Opacity = 0
        start = time.monotonic()
        probe = None
        stage = 0
        entered = 0
        background = form.Name == "TuangPartsMallHidden"

        def handle(_sender, e):
            html = fixture
            if mode == "empty":
                html += "<p>暂无可用优惠券</p>"
            elif mode == "expired":
                html += '<div class="login-init-card">扫码登录</div>'
            elif mode == "delayed":
                html += """<main aria-busy="true">暂无可用优惠券</main>
                  <script>setTimeout(()=>document.querySelector("main").outerHTML=""" + json.dumps(card) + ",700)</script>"
            elif mode == "repeat":
                html += card + next_btn
            elif mode in ("two", "conflict", "partial"):
                if "?pageNo=2" in str(e.Request.Uri):
                    if mode == "partial":
                        html += "<p>暂无可用优惠券</p>"
                    else:
                        html += card.replace("甲牌", "乙牌")
                        if mode == "conflict":
                            html += card.replace("去使用", "已使用")
                        html += '<nav class="pagination"><b aria-current="page">2</b><button disabled>下一页</button></nav>'
                else:
                    html += card + next_btn
            elif mode == "ajax":
                html += card + """<nav class="pagination"><button onclick="this.disabled=true;
                  setTimeout(()=>document.querySelector('article p').innerText='10元乙牌品牌商品券',600)">下一页</button></nav>"""
            else:
                html += card
            stream = MemoryStream(Array[Byte](html.encode("utf-8")))
            e.Response = view.CoreWebView2.Environment.CreateWebResourceResponse(
                stream, 200, "OK", "Content-Type: text/html; charset=utf-8")

        def intercept(_sender, e):
            if e.IsSuccess and mode not in ("official", "official-auto"):
                core = view.CoreWebView2
                core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All)
                core.WebResourceRequested += handle

        def tick(_sender, _e):
            nonlocal probe, stage, entered
            try:
                assert time.monotonic()-start < 32, "原生窗口超时"
                core = view.CoreWebView2
                if not core or mode == "forget":
                    return
                assert not core.Settings.AreHostObjectsAllowed and not core.Settings.IsWebMessageEnabled
                assert not core.Settings.IsGeneralAutofillEnabled and not core.Settings.IsPasswordAutosaveEnabled
                if background:
                    assert owner.Enabled and not form.Visible, "自动检查不能抢焦点或禁用主窗口"
                    if not entered:
                        events.append("hidden")
                        entered = time.monotonic()
                    return
                bar = form.Controls[1]
                hint = bar.Controls["MallHint"]
                assert not any(c.Text == "读取本页" for c in bar.Controls)
                for item in bar.Controls:
                    need = TextRenderer.MeasureText(item.Text, item.Font)
                    assert item.Width >= need.Width and item.Height >= need.Height, (item.Name, item.Bounds, need)
                    assert item.Right <= bar.Width and item.Bottom <= bar.Height
                if mode == "official":
                    if "请扫码登录" not in hint.Text:
                        return
                    assert bar.Controls["MallOrigin"].Text == "passport.jlc.com"
                    assert "登录" in core.DocumentTitle
                    if not entered:
                        entered = time.monotonic()
                    if time.monotonic()-entered < 0.7:
                        return
                    if probe is None:
                        probe = core.ExecuteScriptAsync(inspect)
                    elif probe.IsCompleted:
                        d = json.loads(str(probe.Result))
                        probe = None
                        if not d or not d["qr"]:
                            return
                        assert d["scroll"] <= d["w"]+1, d
                        for key in ("tabs","qr","login"):
                            x,y,r,b,w = d[key]
                            assert x >= 0 and y >= 0 and r <= d["w"]+1 and b <= d["h"]+1, d
                        assert d["qr"][4] >= 190, d
                        print("PASS official login", stage, "view", d["w"], d["h"], "QR width", d["qr"][4], flush=True)
                        if stage == 0:
                            form.Size = form.MinimumSize
                        elif stage == 1:
                            bar.Controls["MallMode"].PerformClick()
                        elif stage == 2:
                            bar.Controls["MallMode"].PerformClick()
                            form.Size = Size(form.MinimumSize.Width+360, form.MinimumSize.Height+390)
                        else:
                            events.append(mode)
                            form.Close()
                        entered = time.monotonic()
                        stage += 1
                elif mode == "cancel" and "正在读取" in hint.Text:
                    events.append(mode)
                    bar.Controls["MallCancel"].PerformClick()
            except Exception:
                errors.append(traceback.format_exc())
                form.Close()

        view.CoreWebView2InitializationCompleted += intercept
        timer.Tick += tick
        form.Disposed += lambda s,e: timer.Dispose()
        timer.Start()
        show(form, owner, view, ready)

    def native(action, **kw):
        response = a.post("/api/market/desktop", dict(action="wallet-"+action, **kw))
        assert not errors, errors
        return a.must(response)

    with patch.object(mall_window, "_show", hidden):
        assert not native("state")["remembered"]
        if "--official" in sys.argv:
            mode = "official"
            assert native("connect", remember=False)["cancelled"] and events == ["official"]
        mode = "cancel"
        assert native("connect", remember=False)["cancelled"] and events[-1] == "cancel"
        assert not native("state")["remembered"]
        mode = "empty"
        assert native("connect", remember=False)["empty"]
        assert not deals.prefs(stock)["marks"]
        mode = "delayed"
        preview = native("connect", remember=True, automatic=True)
        assert "不应回传" not in str(preview)
        assert preview["rows"][0]["name"] == v["name"] and not deals.prefs(stock)["marks"]
        assert native("state")["automatic"] and not mall_window.remembered(stock/"another")
        print("PASS cancel, explicit empty, delayed rendering, independent warehouse and opt-in", flush=True)
        mode = "expired"
        assert native("auto")["loginRequired"]
        assert "hidden" in events
        if "--official" in sys.argv:
            mode = "official-auto"
            assert native("auto")["loginRequired"]
        for mode in ("two", "ajax", "conflict", "partial", "repeat"):
            preview = native("auto" if mode in ("two", "ajax") else "connect", remember=True, automatic=True)
            info = preview["scan"]
            if mode in ("partial", "repeat"):
                assert info["partial"] and info["pages"] == 1 and info["reason"], info
            else:
                assert not info["partial"] and info["pages"] == 2, info
                assert len(preview["unmatched"]) == (2 if mode == "conflict" else 1)
            assert bool(preview["rows"]) == (mode != "conflict")
            assert not deals.prefs(stock)["marks"]
            print("PASS", mode, info, flush=True)
        mode = "read"
        preview = native("auto")
        saved = a.must(a.post("/api/market/wallet/apply", selection(preview)))
        assert saved["count"] == 1
        mode = "forget"
        assert not native("forget")["remembered"] and not native("state")["automatic"]
        assert deals.prefs(stock)["marks"] == {v["key"]:"held"}
        print("PASS silent checks, preview only, explicit confirmation and profile clearing", flush=True)


if __name__ == "__main__":
    main()
