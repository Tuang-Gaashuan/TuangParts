"""立创个人券的独立 WebView2 窗口。官网不接入库存应用的 pywebview 桥。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
from urllib.parse import urlsplit

from warehouse import coupon_wallet, deals

_GATE = threading.Lock()
_HOSTS = frozenset(("member.szlcsc.com", "www.szlcsc.com", "passport.jlc.com",
                    "passport.szlcsc.com", "sso.szlcsc.com", "sso.jlc.com"))
_UNAVAILABLE = "无法打开商城窗口，请检查 WebView2，或改用浏览器扩展。"


def _page(url):
    """只保留可信页面的站点和路径。登录返回参数不离开浏览器。"""
    try:
        loc = urlsplit(str(url))
        if loc.scheme == "https" and loc.netloc.lower() in _HOSTS:
            return "https://" + loc.netloc.lower() + loc.path
    except ValueError:
        pass
    return ""


def _folder(root):
    local = os.environ.get("LOCALAPPDATA")
    if not local or not Path(local).is_absolute():
        raise ValueError("无法找到本机应用数据目录，请改用浏览器扩展。")
    key = os.path.normcase(os.path.realpath(root)).encode("utf-8")
    return Path(local) / "TuangParts" / "Mall" / hashlib.sha256(key).hexdigest()


def remembered(root):
    # 仅表示用户选择了保留官网的浏览器配置，不能据此判定其登录有效。
    return (_folder(root) / "remember").is_file()


def connect(root, remember=False):
    if type(remember) is not bool:
        raise ValueError("请选择是否在此仓库记住登录")
    return _run(_folder(root), remember, clear=False)


def forget(root):
    if remembered(root):
        _run(_folder(root), True, clear=True)


def _reader():
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    js = (base / "cart-extension" / "wallet.js").read_text("utf-8-sig")
    # WebView2 直接序列化对象时会把毫秒时间戳变为浮点科学计数法。保留原始整数校验。
    return "(() => { const tuangDesktopRead = true; return JSON.stringify(\n" + js + "\n) })()"


def _run(folder, remember, clear):
    if not _GATE.acquire(blocking=False):
        raise ValueError("请先关闭已打开的立创商城窗口")
    try:
        import webview
        from System import Action

        owner = webview.windows[0].native
        result = {}

        def show():
            try:
                _dialog(owner, folder, remember, clear, result)
            except Exception:
                # 不把第三方页面的地址、返回参数或内部异常传给前端和日志。
                result["error"] = _UNAVAILABLE

        owner.Invoke(Action(show))
        if result.get("error"):
            raise ValueError(result["error"])
        if clear and not result.get("cleared"):
            raise ValueError("登录清除未完成，请稍后重试")
        return result.get("snapshot")
    except ValueError:
        raise
    except Exception:
        raise ValueError(_UNAVAILABLE) from None
    finally:
        _GATE.release()


def _show(form, owner, view, ready):
    view.CoreWebView2InitializationCompleted += ready
    view.EnsureCoreWebView2Async(None)
    form.ShowDialog(owner)


def _dialog(owner, folder, remember, clear, result):
    """在现有 STA 线程中托管原生控件，官网从未获得本机 API。"""
    from Microsoft.Web.WebView2.WinForms import CoreWebView2CreationProperties, WebView2
    from Microsoft.Web.WebView2.Core import CoreWebView2PermissionState
    from System import Action
    from System.Drawing import Color, ContentAlignment, Font, Size
    from System.Windows.Forms import (Button, DockStyle, FlatStyle, Form, FormStartPosition,
                                      Label, Padding, Panel, Screen, Timer)

    form = Form()
    form.Name = "TuangPartsMall"
    form.Text = "立创商城 · 我的优惠券"
    form.Icon = owner.Icon
    form.StartPosition = FormStartPosition.CenterParent
    form.ShowInTaskbar = False
    form.Font = Font("Microsoft YaHei UI", 9.5)
    scale = max(1, owner.DeviceDpi / 96)
    px = lambda n: int(n * scale)
    area = Screen.FromControl(owner).WorkingArea
    form.MinimumSize = Size(min(px(680), area.Width), min(px(450), area.Height))
    form.Size = Size(min(px(1200), area.Width), min(px(820), area.Height))

    view = WebView2()
    props = CoreWebView2CreationProperties()
    # InPrivate 不使用已有登录。开启记住登录时也与主窗口、系统浏览器和其他仓库隔离。
    props.UserDataFolder = str(folder / ("profile" if remember else "private"))
    props.set_IsInPrivateModeEnabled(not remember)
    view.CreationProperties = props
    view.Name = "OfficialSite"
    view.Dock = DockStyle.Fill
    form.Controls.Add(view)
    bar = Panel()
    bar.Dock = DockStyle.Top
    bar.Height = px(68)
    bar.Padding = Padding(px(16), px(15), px(16), px(15))
    bar.BackColor = Color.FromArgb(248, 249, 252)
    form.Controls.Add(bar)

    def button(title, width, primary=False):
        item = Button()
        item.Text = title
        item.Width = px(width)
        item.FlatStyle = FlatStyle.Flat
        item.FlatAppearance.BorderSize = 0
        item.BackColor = Color.FromArgb(101, 66, 199) if primary else bar.BackColor
        item.ForeColor = Color.White if primary else Color.FromArgb(60, 65, 81)
        item.Dock = DockStyle.Right
        item.Enabled = False
        return item

    def label(height, color):
        item = Label()
        item.Height = px(height)
        item.TextAlign = ContentAlignment.MiddleLeft
        item.AutoEllipsis = True
        item.ForeColor = Color.FromArgb(*color)
        return item

    read = button("读取本页", 110, True)
    home = button("我的优惠券", 110)
    refresh = button("刷新", 65)
    status = label(24, (40, 43, 55))
    domain = label(20, (94, 97, 112))
    status.Name, domain.Name = "MallHint", "MallOrigin"
    domain.Font = Font("Segoe UI", 8.5)
    status.Text = "正在打开立创商城…"
    status.Dock, domain.Dock = DockStyle.Fill, DockStyle.Bottom
    for control in (status, domain, refresh, home, read):
        bar.Controls.Add(control)
    if clear:
        # 清除用同一 WebView2 配置，不加载任何网页。
        form.Opacity = 0

    timer = Timer()
    timer.Interval = 120
    marker = folder / "remember"
    job = None
    reading = ""
    loaded = ""
    deadline = time.monotonic() + 25
    script = "" if clear else _reader()

    def finish(error=""):
        if error:
            result["error"] = error
        timer.Stop()
        # WebView2 回调返回前不能销毁控件。
        if not form.IsDisposed and form.IsHandleCreated:
            form.BeginInvoke(Action(form.Close))

    def update_buttons():
        read.Enabled = not job and loaded in (coupon_wallet.WALLET, deals.CENTER)
        refresh.Enabled = home.Enabled = not job

    def start(_sender, event):
        nonlocal loaded, reading
        target = _page(event.Uri)
        if not target:
            event.Cancel = True
            status.Text = "此窗口只支持立创商城和官方登录页"
            return
        reading = loaded = ""
        domain.Text = urlsplit(target).hostname
        status.Text = "正在打开官网…"
        read.Enabled = False

    def complete(_sender, event):
        nonlocal loaded
        current = _page(view.CoreWebView2.Source)
        if not event.IsSuccess or event.HttpStatusCode >= 400 or not current:
            loaded = ""
            status.Text = "网页未能加载，请刷新或改用浏览器扩展"
        else:
            loaded = current
            domain.Text = urlsplit(current).hostname
            if current in (coupon_wallet.WALLET, deals.CENTER):
                status.Text = "确认页面加载完毕，点击「读取本页」核对品牌券"
            elif urlsplit(current).hostname in ("www.szlcsc.com", "member.szlcsc.com"):
                status.Text = "已打开官网，请进入「我的优惠券」"
            else:
                status.Text = "请在官网完成登录，再进入「我的优惠券」"
        update_buttons()

    def popup(_sender, event):
        event.Handled = True
        target = str(event.Uri)
        if _page(target):
            form.BeginInvoke(Action(lambda: view.CoreWebView2.Navigate(target)))
        else:
            status.Text = "此窗口只支持立创商城和官方登录页"

    def collect(_sender, _event):
        nonlocal job, reading, deadline
        current = _page(view.CoreWebView2.Source)
        if job or current != loaded or current not in (coupon_wallet.WALLET, deals.CENTER):
            return
        status.Text = "正在核对当前页…"
        reading = current
        deadline = time.monotonic() + 12
        try:
            job = view.CoreWebView2.ExecuteScriptAsync(script)
            update_buttons()
            timer.Start()
        except Exception:
            finish("无法读取官网券面，请重试或改用浏览器扩展。")

    def tick(_sender, _event):
        nonlocal job
        if time.monotonic() > deadline:
            finish("商城窗口响应超时，请重试或改用浏览器扩展。")
            return
        if job is None or not job.IsCompleted:
            return
        timer.Stop()
        task, job = job, None
        try:
            if task.IsCanceled or task.IsFaulted:
                finish("清除登录失败，请重试。" if clear else "读取失败，请重试或改用浏览器扩展。")
            elif clear:
                marker.unlink(missing_ok=True)
                result["cleared"] = True
                finish()
            elif reading and reading == _page(view.CoreWebView2.Source):
                raw = json.loads(str(task.Result))
                if raw is None or raw in ("null", "undefined", ""):
                    status.Text = "本页未识别到已领或已用品牌券，请检查登录和页码"
                elif not isinstance(raw, str):
                    raise ValueError()
                else:
                    data = coupon_wallet.parse(raw.encode("utf-8"))
                    if data["source"] != reading:
                        raise ValueError()
                    result["snapshot"] = data
                    finish()
            update_buttons()
        except ValueError:
            status.Text = "券面无法核对，请刷新或改用浏览器扩展"
            update_buttons()
        except Exception:
            finish("清除登录失败，请重试。" if clear else _UNAVAILABLE)

    def ready(_sender, event):
        nonlocal job
        try:
            if not event.IsSuccess:
                finish(_UNAVAILABLE)
                return
            core = view.CoreWebView2
            if clear:
                job = core.Profile.ClearBrowsingDataAsync()
                return
            timer.Stop()
            cfg = core.Settings
            cfg.AreHostObjectsAllowed = False
            cfg.IsWebMessageEnabled = False
            cfg.IsPasswordAutosaveEnabled = False
            cfg.IsGeneralAutofillEnabled = False
            cfg.AreDevToolsEnabled = False
            cfg.AreDefaultContextMenusEnabled = False
            core.PermissionRequested += lambda s, e: setattr(e, "State", CoreWebView2PermissionState.Deny)
            core.DownloadStarting += lambda s, e: setattr(e, "Cancel", True)
            core.LaunchingExternalUriScheme += lambda s, e: setattr(e, "Cancel", True)
            core.NavigationStarting += start
            core.NavigationCompleted += complete
            core.NewWindowRequested += popup
            core.ProcessFailed += lambda s, e: finish("商城页面已中断，请重新连接。")
            if remember:
                marker.touch()
            home.Click += lambda s, e: core.Navigate(coupon_wallet.WALLET)
            refresh.Click += lambda s, e: core.Reload()
            read.Click += collect
            update_buttons()
            core.Navigate(coupon_wallet.WALLET)
        except Exception:
            finish(_UNAVAILABLE)

    try:
        timer.Tick += tick
        timer.Start()
        _show(form, owner, view, ready)
    finally:
        timer.Dispose()
        form.Dispose()
