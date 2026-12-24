"""立创独立窗口的 DPI、原生标题栏和官网布局。没有登录内容或二维码的读取接口。"""
from __future__ import annotations

import ctypes

LOGIN = "https://passport.jlc.com/login"

# 仅调整桌面官网外框的最小宽度、留白和换行。二维码、过期刷新、验证、协议等均由官网绘制。
_COMPACT = """
  const frame = '.container-pc:has(main .login-init-card)'
  const css = document.createElement('style')
  css.id = 'tuangparts-login-layout'
  css.textContent = `
    ${frame} {min-width:0!important; width:100%!important}
    ${frame} > header {padding:0 20px!important; min-height:48px; height:auto!important}
    ${frame} .clause-notice {box-sizing:border-box; min-height:44px; height:auto!important;
      padding:8px 16px!important; flex-wrap:wrap; white-space:normal!important; line-height:22px}
    ${frame} main {min-width:0!important; width:min(440px, 96%)!important;
      margin:14px auto!important; padding:0!important}
    ${frame} .copyright {height:auto!important; white-space:normal!important;
      padding:8px 12px!important; overflow-wrap:anywhere}
    ${frame} .copyright > div {flex-wrap:wrap; white-space:normal!important; height:auto!important}
  `
  document.head.appendChild(css)
"""


def login_layout(compact):
    return """(() => {
      if (window !== window.top || location.origin + location.pathname !== 'https://passport.jlc.com/login'
          || !document.head) return
      document.getElementById('tuangparts-login-layout')?.remove()
    """ + (_COMPACT if compact else "") + "})()"


def _scale(window):
    # .NET Framework 的 DeviceDpi 在系统缩放 200% 时仍可能返回 96。
    try:
        dpi = ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(window.Handle.ToInt64()))
        if dpi:
            return max(1, dpi / 96)
    except (AttributeError, OSError):
        pass
    graphics = window.CreateGraphics()
    try:
        return max(1, graphics.DpiX / 96)
    finally:
        graphics.Dispose()


class MallBar:
    def __init__(self, form, owner, view):
        from System.Drawing import Color, ContentAlignment
        from System.Windows.Forms import (Button, Cursors, DockStyle, FlatStyle, FormStartPosition,
                                         Label, Panel)
        self.form, self.view = form, view
        self.scale = 0
        self.compact = True
        self.page = ""
        form.StartPosition = FormStartPosition.CenterParent
        form.Icon = owner.Icon
        form.ShowInTaskbar = True
        form.Text = "立创商城 · 我的优惠券"
        host = Panel()
        host.Dock = DockStyle.Fill
        form.Controls.Add(host)
        host.Controls.Add(view)
        self.progress = _Progress(host)
        self.scanning = False
        self.bar = bar = Panel()
        bar.Dock = DockStyle.Top
        bar.BackColor = Color.FromArgb(246, 247, 251)
        form.Controls.Add(bar)

        def label(name, color):
            item = Label()
            item.Name = name
            item.TextAlign = ContentAlignment.MiddleLeft
            item.ForeColor = Color.FromArgb(*color)
            bar.Controls.Add(item)
            return item

        def button(name, title):
            item = Button()
            item.Name, item.Text = name, title
            item.FlatStyle = FlatStyle.Flat
            item.FlatAppearance.BorderSize = 0
            item.FlatAppearance.MouseOverBackColor = Color.FromArgb(230, 233, 246)
            item.ForeColor = Color.FromArgb(69, 72, 123)
            item.Cursor = Cursors.Hand
            bar.Controls.Add(item)
            return item

        self.status = label("MallHint", (31, 36, 54))
        self.domain = label("MallOrigin", (90, 96, 116))
        self.status.Text = "正在打开立创商城…"
        self.domain.Text = "member.szlcsc.com"
        self.mode = button("MallMode", "完整网页")
        self.refresh = button("MallRefresh", "刷新")
        self.cancel = button("MallCancel", "取消")
        self.cancel.Click += lambda s, e: form.Close()
        form.CancelButton = self.cancel
        self.mode.Enabled = self.refresh.Enabled = False
        self.layout(owner, initial=True)
        form.ClientSizeChanged += lambda s, e: self.layout(form)
        form.LocationChanged += lambda s, e: self.layout(form)
        form.Shown += self.opened
        self.status.TextChanged += lambda s, e: self.layout(form)

    def opened(self, *_):
        self.layout(self.form)
        if self.form.Opacity:
            self.form.BringToFront()
            self.form.Activate()

    def layout(self, window, initial=False):
        from System.Drawing import Font, GraphicsUnit, Size
        from System.Windows.Forms import Screen, TextRenderer

        form, bar = self.form, self.bar
        if form.IsDisposed or form.Disposing:
            return
        scale = _scale(window)
        px = lambda n: round(n * scale)
        if scale != self.scale:
            self.scale = scale
            area = Screen.FromControl(window).WorkingArea
            size = lambda w, h: Size(min(px(w), area.Width), min(px(h), area.Height))
            form.Font = Font("Microsoft YaHei UI", px(13), GraphicsUnit.Pixel)
            self.domain.Font = Font("Segoe UI", px(12), GraphicsUnit.Pixel)
            self.progress.resize(scale)
            form.MinimumSize = size(510, 574)
            if initial:
                form.Size = size(624, 866)
        w = form.ClientSize.Width
        right = w-px(10)
        buttons = (self.cancel, self.refresh, self.mode)
        for btn in buttons:
            width = TextRenderer.MeasureText(btn.Text, btn.Font).Width + px(18)
            right -= width
            btn.SetBounds(right, 0, width, px(34))
            right -= px(3)
        left = px(16)
        space = max(1, right-left)
        need = TextRenderer.MeasureText(self.status.Text, self.status.Font)
        h = max(px(21), need.Height) * (2 if need.Width > space else 1)
        h2 = max(px(18), TextRenderer.MeasureText(self.domain.Text, self.domain.Font).Height)
        bar.Height = px(20)+h+h2
        self.status.SetBounds(left, px(9), space, h)
        self.domain.SetBounds(left, px(10)+h, space, h2)
        for btn in buttons:
            btn.Top = (bar.Height-btn.Height)//2
        self.fit()

    def fit(self):
        view = self.view
        if not self.page or not view.CoreWebView2 or view.Width < 1 or view.Height < 1:
            return
        width, height = view.Width / self.scale, view.Height / self.scale
        if self.page == LOGIN and self.compact:
            zoom = max(0.6, min(1.0, width / 505, height / 705))
        else:
            zoom = max(0.35, min(1.0, width / 1224))
        if abs(view.ZoomFactor-zoom) > 0.001:
            view.ZoomFactor = zoom

    def display(self, page):
        self.page = page
        if page == LOGIN:
            self.mode.Text = "完整网页" if self.compact else "扫码视图"
            self.view.CoreWebView2.ExecuteScriptAsync(login_layout(self.compact))
        elif not self.scanning:
            self.mode.Text = "返回券包"
        self.layout(self.form)

    def show_progress(self, scan):
        if not self.scanning:
            self.scanning = True
            self.set_progress(True)
        self.mode.Enabled = True
        self.refresh.Enabled = False
        self.progress.update(scan)

    def set_progress(self, shown):
        self.progress.panel.Visible = shown
        if shown:
            self.progress.panel.BringToFront()
        self.mode.Text = "查看官网" if shown else "查看进度"


class _Progress:
    """翻页时显示稳定的进度，可随时切回官网或取消。"""
    def __init__(self, host):
        from System.Drawing import Color, ContentAlignment
        from System.Windows.Forms import DockStyle, Label, Panel
        self.panel = panel = Panel()
        panel.Name = "WalletProgress"
        panel.BackColor = Color.White
        panel.Dock = DockStyle.Fill
        panel.Visible = False
        host.Controls.Add(panel)
        self.scale = 1
        self.ratio = 0

        def text(name, color):
            label = Label()
            label.Name = name
            label.TextAlign = ContentAlignment.MiddleCenter
            label.ForeColor = Color.FromArgb(*color)
            panel.Controls.Add(label)
            return label
        self.title = text("Matched", (31, 36, 54))
        self.pages = text("ReadPages", (82, 60, 170))
        self.note = text("PreviewHint", (95, 100, 119))
        self.note.Text = "读完后会返回核对页，你确认后才会更新持券记录。"
        self.track, self.fill = Panel(), Panel()
        self.track.BackColor = Color.FromArgb(236, 235, 245)
        self.fill.BackColor = Color.FromArgb(109, 78, 205)
        self.track.Controls.Add(self.fill)
        panel.Controls.Add(self.track)
        panel.SizeChanged += self.arrange

    def resize(self, scale):
        from System.Drawing import Font, FontStyle, GraphicsUnit
        self.scale = scale
        self.title.Font = Font("Microsoft YaHei UI", round(22*scale), FontStyle.Bold, GraphicsUnit.Pixel)
        self.arrange()

    def update(self, scan):
        count = len(scan.rows)
        self.title.Text = f"已识别 {count} 张品牌券" if count else "正在核对你的优惠券"
        total = f" / {scan.total_pages}" if scan.total_pages else ""
        self.pages.Text = f"已读取 {scan.pages}{total} 页"
        self.ratio = min(1, scan.pages / scan.total_pages) if scan.total_pages else 0
        self.track.Visible = bool(scan.total_pages)
        self.arrange()

    def arrange(self, *_):
        w, h = self.panel.Width, self.panel.Height
        px = lambda n: round(n*self.scale)
        y = max(0, (h-px(160))//2)
        self.title.SetBounds(0, y, w, px(44))
        self.pages.SetBounds(0, y+px(50), w, px(26))
        track = max(0, min(w-px(60), px(345)))
        self.track.SetBounds((w-track)//2, y+px(92), track, px(5))
        self.fill.SetBounds(0, 0, round(track*self.ratio), self.track.Height)
        self.note.SetBounds(0, y+px(112), w, px(40))
