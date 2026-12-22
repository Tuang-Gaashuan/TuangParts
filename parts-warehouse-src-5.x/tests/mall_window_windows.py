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
    from Microsoft.Web.WebView2.Core import CoreWebView2WebResourceContext
    from System import Array, Byte
    from System.IO import MemoryStream
    from System.Windows.Forms import Timer

    a = Api(str(stock))
    v = voucher(11)
    feed(stock, [v])
    show = mall_window._show
    mode = "read"
    events, errors = [], []

    def hidden(form, owner, view, ready):
        timer = Timer()
        timer.Interval = 175
        form.Opacity = 0
        start = time.monotonic()
        captured = []

        def handle(_sender, e):
            html = """<!doctype html><meta charset="utf-8"><p>不应回传的页面信息</p>
                <article><strong>￥10</strong><span>满11元可用</span>
                <p>10元甲牌品牌商品券</p><button>去使用</button></article>"""
            if mode == "empty":
                html = html.replace("去使用", "立即领取")
            stream = MemoryStream(Array[Byte](html.encode("utf-8")))
            e.Response = view.CoreWebView2.Environment.CreateWebResourceResponse(
                stream, 200, "OK", "Content-Type: text/html; charset=utf-8")

        def intercept(_sender, e):
            if e.IsSuccess and mode != "official":
                core = view.CoreWebView2
                core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All)
                core.WebResourceRequested += handle

        def tick(_sender, _e):
            try:
                assert time.monotonic()-start < 25, "原生窗口超时"
                core = view.CoreWebView2
                if not core or mode == "forget":
                    return
                bar = form.Controls[1]
                read = next(c for c in bar.Controls if c.Text == "读取本页")
                hint = bar.Controls["MallHint"]
                assert hint.Width > 0 and read.Width > 0
                assert not core.Settings.AreHostObjectsAllowed and not core.Settings.IsWebMessageEnabled
                assert not core.Settings.IsGeneralAutofillEnabled and not core.Settings.IsPasswordAutosaveEnabled
                if mode == "official":
                    if "在官网完成登录" in hint.Text:
                        assert not read.Enabled and bar.Controls["MallOrigin"].Text == "passport.jlc.com"
                        assert "登录" in core.DocumentTitle
                        print("PASS official login redirect", core.DocumentTitle, "reader disabled", flush=True)
                        events.append(mode)
                        form.Close()
                    return
                if read.Enabled and not captured:
                    assert mall_window._page(core.Source) == coupon_wallet.WALLET
                    captured.append(1)
                    events.append(mode)
                    if mode == "cancel":
                        form.Close()
                    else:
                        read.PerformClick()
                elif mode == "empty" and "未识别" in hint.Text:
                    events.append("no rows")
                    form.Close()
            except Exception:
                errors.append(traceback.format_exc())
                form.Close()

        view.CoreWebView2InitializationCompleted += intercept
        timer.Tick += tick
        timer.Start()
        try:
            show(form, owner, view, ready)
        finally:
            timer.Dispose()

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
        assert native("connect", remember=False)["cancelled"] and events[-1] == "no rows"
        assert not deals.prefs(stock)["marks"]
        mode = "read"
        preview = native("connect", remember=True)
        assert events[-1] == "read" and "不应回传" not in str(preview)
        assert preview["rows"][0]["name"] == v["name"] and not deals.prefs(stock)["marks"]
        assert native("state")["remembered"] and not mall_window.remembered(stock/"another")
        saved = a.must(a.post("/api/market/wallet/apply", selection(preview)))
        assert saved["count"] == 1
        mode = "forget"
        assert not native("forget")["remembered"] and not native("state")["remembered"]
        assert deals.prefs(stock)["marks"] == {v["key"]:"held"}
        print("PASS native modal, cancel, empty, selective read, confirmation, profile isolation, clear", events)


if __name__ == "__main__":
    main()
