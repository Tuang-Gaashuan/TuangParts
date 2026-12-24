"""立创个人券的独立 WebView2 窗口。官网不接入库存应用的 pywebview 桥。"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
from urllib.parse import urlsplit

from warehouse import coupon_wallet, mall_layout, wallet_scan

_GATE = threading.Lock()
_TASKS = {}
_TASK_LOCK = threading.Lock()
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


def automatic(root):
    return remembered(root) and (_folder(root) / "automatic").is_file()


@contextmanager
def _exclusive(root):
    if not _GATE.acquire(blocking=False):
        raise ValueError("正在检查立创商城，请稍后重试或关闭商城窗口")
    try:
        yield _folder(root)
    except OSError:
        raise ValueError("无法保存商城登录设置，请检查本机应用数据目录。") from None
    finally:
        _GATE.release()


def _set_automatic(folder, enabled):
    if type(enabled) is not bool or not (folder / "remember").is_file():
        raise ValueError("请先在此仓库启用记住登录，再设置自动检查")
    marker = folder / "automatic"
    if enabled:
        marker.touch()
    else:
        marker.unlink(missing_ok=True)


def set_automatic(root, enabled):
    with _exclusive(root) as folder:
        _set_automatic(folder, enabled)


def connect(root, remember=False, automatic=False):
    if type(remember) is not bool or type(automatic) is not bool or (automatic and not remember):
        raise ValueError("请确认是否在此仓库记住登录及自动检查")
    with _exclusive(root) as folder:
        result = _run(folder, remember, clear=False)
        if remember and (folder / "remember").is_file():
            _set_automatic(folder, automatic)
        return result


def check(root):
    with _exclusive(root) as folder:
        if not automatic(root):
            raise ValueError("此仓库未启用自动检查")
        with _TASK_LOCK:
            _TASKS[folder] = dict(stop=threading.Event(), pages=0, totalPages=0, matched=0)
        try:
            result = _run(folder, True, clear=False, background=True)
            with _TASK_LOCK:
                return None if _TASKS[folder]["stop"].is_set() else result
        finally:
            with _TASK_LOCK:
                _TASKS.pop(folder, None)


def progress(root):
    with _TASK_LOCK:
        task = _TASKS.get(_folder(root))
        if not task:
            return dict(running=False, pages=0, totalPages=0, matched=0)
        return dict(running=True, pages=task["pages"], totalPages=task["totalPages"], matched=task["matched"])


def stop(root):
    with _TASK_LOCK:
        task = _TASKS.get(_folder(root))
        if not task:
            return False
        task["stop"].set()
        return True


def forget(root):
    with _exclusive(root) as folder:
        if remembered(root):
            _run(folder, True, clear=True)
        (folder / "automatic").unlink(missing_ok=True)


def _reader():
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    js = (base / "cart-extension" / "wallet.js").read_text("utf-8-sig")
    # 只传入当前页的数字摘要，避免嵌入页面文本。内层 JSON 保留整数时间戳。
    def script(next_stamp=None):
        args = json.dumps({"next": next_stamp})
        return "(() => { const tuangDesktopRead = " + args + "; return JSON.stringify(\n" + js + "\n) })()"
    return script


def _run(folder, remember, clear, *, background=False):
    try:
        import webview
        from System import Action

        owner = webview.windows[0].native
        result = {}
        done = threading.Event()

        def show():
            try:
                window = _Window(owner, folder, remember, clear, background, result, done)
                window.open()
            except Exception:
                # 第三方页面的地址、返回参数和内部异常不传给前端或日志。
                result["error"] = _UNAVAILABLE
                done.set()

        owner.Invoke(Action(show))
        # 隐藏检查和清除登录不显示模态框。只在桥的工作线程等待，STA 继续响应主窗口。
        if not done.wait(wallet_scan.TOTAL_WAIT+60):
            raise ValueError("商城检查超时，请稍后重试。")
        if result.get("error"):
            raise ValueError(result["error"])
        if clear and not result.get("cleared"):
            raise ValueError("登录清除未完成，请稍后重试")
        return result or None
    except ValueError:
        raise
    except Exception:
        raise ValueError(_UNAVAILABLE) from None


def _show(form, owner, view, ready):
    view.CoreWebView2InitializationCompleted += ready
    if form.Name == "TuangPartsMallHidden":
        form.Owner = owner
        # 创建控件句柄即可运行 WebView2，绝不 Show / 激活 / 禁用原窗口。
        _ = form.Handle, view.Handle
        view.EnsureCoreWebView2Async(None)
    else:
        view.EnsureCoreWebView2Async(None)
        form.ShowDialog(owner)


class _Window:
    """官网与主窗口的 pywebview 桥隔离。只有经过地址校验的个人券页会运行读取脚本。"""
    def __init__(self, owner, folder, remember, clear, background, result, done):
        from Microsoft.Web.WebView2.WinForms import CoreWebView2CreationProperties, WebView2
        from System.Drawing import Size
        from System.Windows.Forms import DockStyle, Form, Timer

        self.owner, self.folder, self.remember = owner, folder, remember
        self.clear, self.background = clear, background
        self.result, self.done = result, done
        self.hidden = clear or background
        self.form = form = Form()
        self.view = view = WebView2()
        props = CoreWebView2CreationProperties()
        props.UserDataFolder = str(folder / ("profile" if remember else "private"))
        props.set_IsInPrivateModeEnabled(not remember)
        view.CreationProperties = props
        view.Name, view.Dock = "OfficialSite", DockStyle.Fill
        form.Name = "TuangPartsMallHidden" if self.hidden else "TuangPartsMall"
        self.bar = None
        if self.hidden:
            form.ShowInTaskbar = False
            form.ClientSize = Size(2600, 1700)
            form.Controls.Add(view)
        else:
            self.bar = mall_layout.MallBar(form, owner, view)
            self.bar.refresh.Click += self.retry
            self.bar.mode.Click += self.switch
        self.timer = Timer()
        self.timer.Interval = 135
        self.timer.Tick += self.tick
        form.Disposed += self.disposed
        self.scan = wallet_scan.WalletScan()
        with _TASK_LOCK:
            self.task = _TASKS.get(folder) if background else None
        self.reader = _reader() if not clear else None
        self.job = None
        self.advancing = self.closed = self.returned = False
        self.retry_advances = 0
        self.loaded = ""
        self.next_poll = self.total_deadline = 0
        self.deadline = time.monotonic()+25

    def open(self):
        self.timer.Start()
        try:
            _show(self.form, self.owner, self.view, self.ready)
        finally:
            if not self.hidden or sys.exc_info()[0] is not None:
                self.form.Dispose()

    def disposed(self, *_):
        self.closed = True
        self.timer.Dispose()
        self.done.set()

    def finish(self, value=None, error=""):
        if self.closed:
            return
        self.closed = True
        if error:
            self.result["error"] = error
        elif value:
            self.result.update(value)
        self.timer.Stop()
        # WebView2 回调返回前不能销毁控件。
        from System import Action
        self.form.BeginInvoke(Action(self.form.Dispose if self.hidden else self.form.Close))

    def interrupted(self, reason):
        if self.scan.pages:
            self.finish(self.scan.result(reason))
        else:
            self.finish(error=reason + " 持券记录未变。")

    def hint(self, message):
        if self.bar:
            self.bar.status.Text = message

    def retry(self, *_):
        self.scan = wallet_scan.WalletScan()
        self.total_deadline = 0
        self.returned = False
        self.advancing = False
        self.retry_advances = 0
        self.view.CoreWebView2.Navigate(coupon_wallet.WALLET)

    def switch(self, *_):
        if self.bar.scanning:
            self.bar.set_progress(not self.bar.progress.panel.Visible)
        elif self.loaded == mall_layout.LOGIN:
            self.bar.compact = not self.bar.compact
            self.bar.display(self.loaded)
        else:
            self.retry()

    def start(self, _sender, event):
        target = _page(event.Uri)
        if not target:
            event.Cancel = True
            self.hint("请在立创官方网站完成登录")
            return
        self.job, self.loaded = None, ""
        self.scan.begin_page()
        self.deadline = time.monotonic()+25
        if self.bar:
            self.bar.domain.Text = urlsplit(target).hostname
            self.bar.mode.Enabled = False
        if not self.scan.pages:
            self.hint("正在打开立创商城…")

    def complete(self, _sender, event):
        if self.closed:
            return
        current = _page(self.view.CoreWebView2.Source)
        if not event.IsSuccess or event.HttpStatusCode >= 400 or not current:
            self.interrupted("官网未能加载，请重试或改用浏览器扩展。")
            return
        self.loaded = current
        host = urlsplit(current).hostname
        now = time.monotonic()
        if self.bar:
            self.bar.domain.Text = host
            self.bar.refresh.Enabled = True
            self.bar.mode.Enabled = current != coupon_wallet.WALLET
            self.bar.display(current)
        if current == coupon_wallet.WALLET:
            self.total_deadline = self.total_deadline or now+wallet_scan.TOTAL_WAIT
            self.deadline = now+wallet_scan.PAGE_WAIT
            self.next_poll = now+0.25
            self.hint(f"正在读取个人券 · 第 {self.scan.pages+1} 页")
        elif self.scan.pages:
            self.interrupted("登录状态或页面已变化，请重新同步。")
        elif host.startswith(("passport.", "sso.")):
            if self.background:
                # 官网可能在会话仍有效时短暂经过统一登录站点，给自动返回留出时间。
                self.deadline = now+4
                return
            self.deadline = self.total_deadline = 0
            self.hint("请扫码登录，随后自动读取个人券" if current == mall_layout.LOGIN else "请在官网完成验证")
        elif not self.returned:
            # 部分登录返回商城首页，回到券包一次，避免重定向环。
            self.returned = True
            from System import Action
            self.form.BeginInvoke(Action(lambda: self.view.CoreWebView2.Navigate(coupon_wallet.WALLET)))
        elif self.background:
            self.finish(dict(loginRequired=True))
        else:
            self.deadline = self.total_deadline = 0
            self.hint("请完成登录后点「返回券包」")

    def popup(self, _sender, event):
        event.Handled = True
        target = str(event.Uri)
        if not self.hidden and _page(target):
            from System import Action
            self.form.BeginInvoke(Action(lambda: self.view.CoreWebView2.Navigate(target)))
        else:
            self.hint("此窗口仅支持立创官方页面")

    def tick(self, *_):
        if self.closed:
            return
        if self.task and self.task["stop"].is_set():
            self.finish()
            return
        now = time.monotonic()
        try:
            if (self.deadline and now > self.deadline) or (self.total_deadline and now > self.total_deadline):
                if self.clear:
                    self.finish(error="清除登录超时，请重试。")
                elif self.background and self.loaded and self.loaded != coupon_wallet.WALLET:
                    self.finish(dict(loginRequired=True))
                else:
                    self.interrupted("下一页未能加载。" if self.scan.pages else "未能确认券包内容，请重试或改用浏览器扩展。")
                return
            if self.job is not None:
                if not self.job.IsCompleted:
                    return
                task, self.job = self.job, None
                if task.IsCanceled or task.IsFaulted:
                    self.interrupted("清除登录失败，请重试。" if self.clear else "券面读取中断，请重新同步。")
                elif self.clear:
                    (self.folder / "remember").unlink(missing_ok=True)
                    self.finish(dict(cleared=True))
                elif self.loaded == _page(self.view.CoreWebView2.Source) == coupon_wallet.WALLET:
                    self.process(wallet_scan.decode(str(task.Result)), now)
                return
            if self.loaded != coupon_wallet.WALLET or now < self.next_poll:
                return
            core = self.view.CoreWebView2
            if _page(core.Source) != self.loaded:
                return
            stamp, self.scan.next_stamp = self.scan.next_stamp, None
            self.advancing = stamp is not None
            self.job = core.ExecuteScriptAsync(self.reader(stamp))
            self.next_poll = now+0.26
        except Exception:
            self.interrupted("清除登录失败，请重试。" if self.clear else "无法核对券面，请重试或改用扩展。")

    def process(self, data, now):
        if self.advancing:
            self.advancing = False
            if data.get("advanced") is not True:
                if self.retry_advances < 1:
                    self.retry_advances += 1
                    self.scan.begin_page()
                    self.next_poll = now
                    return
                self.interrupted("页面已变化，未继续翻页。")
            else:
                self.retry_advances = 0
            return
        if data.get("state") == "login":
            if self.scan.pages:
                self.interrupted("登录已失效，请重新同步。")
            elif self.background:
                self.finish(dict(loginRequired=True))
            else:
                self.deadline = self.total_deadline = 0
                self.hint("请在官网完成登录")
            return
        if not self.deadline:
            self.deadline, self.total_deadline = now+wallet_scan.PAGE_WAIT, now+wallet_scan.TOTAL_WAIT
        result = self.scan.observe(data, now)
        if self.task:
            with _TASK_LOCK:
                self.task.update(pages=self.scan.pages, totalPages=self.scan.total_pages, matched=len(self.scan.rows))
        if result:
            self.finish(result)
        elif self.scan.next_stamp is not None:
            self.deadline = now+wallet_scan.PAGE_WAIT
            self.next_poll = now
            if self.bar:
                self.bar.show_progress(self.scan)
            self.hint(f"正在读取个人券 · 第 {self.scan.pages+1} 页")

    def ready(self, _sender, event):
        from Microsoft.Web.WebView2.Core import CoreWebView2PermissionState
        if self.closed:
            return
        try:
            if not event.IsSuccess:
                self.finish(error=_UNAVAILABLE)
                return
            core = self.view.CoreWebView2
            if self.clear:
                self.job = core.Profile.ClearBrowsingDataAsync()
                return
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
            core.NavigationStarting += self.start
            core.NavigationCompleted += self.complete
            core.NewWindowRequested += self.popup
            core.ProcessFailed += lambda s, e: self.interrupted("商城页面已中断，请重新连接。")
            if self.remember and not self.background:
                (self.folder / "remember").touch()
            core.Navigate(coupon_wallet.WALLET)
        except Exception:
            self.finish(error=_UNAVAILABLE)
