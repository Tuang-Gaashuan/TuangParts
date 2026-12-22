"""Windows 通知区域随桌面窗口生存，不注册后台任务或开机服务。"""
import os
import sys
import threading

_tray = None
_notification = "tp-market-open"


def deliver(message="", hide=False, friends=False):
    if os.name != "nt":
        return False
    try:
        import webview
        from System import Action
        from System.Drawing import Icon, SystemIcons
        from System.Windows.Forms import NotifyIcon, FormWindowState, ToolTipIcon
        win=webview.windows[0]
        form=win.native
        success=[]
        def show(*_):
            form.Show()
            if form.WindowState==FormWindowState.Minimized:
                form.WindowState=FormWindowState.Normal
            form.Activate()
        def view(*_):
            show()
            threading.Thread(target=win.evaluate_js,
                             args=("window.dispatchEvent(new Event('"+_notification+"'))",),daemon=True).start()
        def close(*_):
            global _tray
            if _tray is not None:
                _tray.Visible=False
                _tray.Dispose()
                _tray=None
        def apply():
            global _tray, _notification
            try:
                if _tray is None:
                    icon=NotifyIcon()
                    icon.Icon=Icon.ExtractAssociatedIcon(sys.executable) if getattr(sys,"frozen",False) else SystemIcons.Application
                    icon.Text="TuangParts · 单击返回元件工作台"
                    icon.Click+=show
                    icon.BalloonTipClicked+=view
                    form.FormClosed+=close
                    icon.Visible=True
                    _tray=icon
                if message:
                    _notification="tp-share-open" if friends else "tp-market-open"
                    title="好友共享" if friends else "立创领券"
                    _tray.ShowBalloonTip(9000,"TuangParts · "+title,message[:160],ToolTipIcon.Info)
                if hide:
                    form.Hide()
                success.append(True)
            except Exception:
                if hide:
                    show()
        form.Invoke(Action(apply))
        return bool(success)
    except Exception:
        return False
