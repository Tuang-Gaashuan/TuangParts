"""Hidden desktop view on an isolated data root. Neither launches a public listener nor changes user data."""
import os,sys,time,tempfile,traceback,threading,socket
from datetime import timedelta
from pathlib import Path
from server import create_app
from bridge import desktop_html
from community.controller import Controller


def check_preferences_and_wallet(win, check, root):
    """走真实 WebView2 和进程内桌面桥，测试内容均来自临时仓库。"""
    from warehouse import app_version, deals
    def click(selector):
        check(win, f"!!document.querySelector('{selector}')")
        win.evaluate_js(f"document.querySelector('{selector}').click()")

    def button(selector, label):
        expr = f"Array.from(document.querySelectorAll('{selector}')).find(b=>b.textContent.trim()==='{label}'&&!b.disabled)"
        check(win, "!!" + expr)
        win.evaluate_js(expr + ".click()")

    click('.rail [aria-label="设置"]')
    check(win, "document.querySelectorAll('.preference-nav button').length===6")
    button(".preference-nav button", "关于与更新")
    check(win, f"document.querySelector('.preferences').textContent.includes('TuangParts {app_version.VERSION}')")
    check(win, "document.querySelector('.update-toggle input:enabled')?.checked===false")
    click('[aria-label="关闭设置"]')
    check(win, "!document.querySelector('.preferences')")
    click('.rail [aria-label="立创领券"]')
    check(win, "!!document.querySelector('.voucher')")
    # 主按钮会直接打开官方扫码页。自检只走临时仓库的本地券面导入。
    click('.wallet-entry [aria-label="登录与导入"]:enabled')
    button(".wallet button", "粘贴券面")
    check(win, "!!document.querySelector('.wallet textarea')")
    win.evaluate_js("""(function(){
      const n=document.querySelector('.wallet textarea');
      n.value='￥10 满11可用 10元示例品牌商品券 去使用';
      n.dispatchEvent(new Event('input',{bubbles:true}))
    })()""")
    button(".modal-actions button", "识别券面")
    button(".modal-actions button", "确认同步 1 张")
    check(win, "document.querySelector('.voucher.owned .deal-source')?.textContent.includes('粘贴核对')")
    assert list(deals.prefs(root)["marks"].values()) == ["held"]
    click('.rail [aria-label="工作台"]')
    check(win, "!!document.querySelector('.metrics')")
    print("desktop preferences, update switch, wallet preview and confirmation PASS",flush=True)


def check_desktop(web, api_class):
    import webview
    from warehouse import deals, settings
    done=False
    with tempfile.TemporaryDirectory(prefix="tuangparts-check-",ignore_cleanup_errors=True) as temp:
        root=Path(temp)
        os.environ["TUANGPARTS_DATA_DIR"]=str(root/"guest")
        os.environ["PARTS_STUDIO_HOME"]=""
        settings.save_settings(root, {"auto_update":False})
        now=deals.now()
        card=deals._coupon(dict(couponId="1", couponType="product", orderType="mall_order",
                                brandNames="示例", brandIds="1", couponName="10元示例品牌商品券",
                                couponValidType="time_scope", couponValidBeginTime=(now-timedelta(days=1)).isoformat(),
                                couponValidEndTime=(now+timedelta(days=5)).isoformat(),
                                couponAmount=10, minOrderMoney=11))
        deals._write(root/"guest", deals.SNAP, dict(time=now.isoformat(), coupons=[card]))
        app=create_app(root,web)
        bridge=api_class(app,lambda:root/"guest")
        html=desktop_html(web,{})
        control=Controller(root/"hub")
        host_html=(web/"friends.html").read_text(encoding="utf8")
        win=webview.create_window("Desktop QA",html=html,js_api=bridge,hidden=True,focus=False,text_select=True)
        host=webview.create_window("Service QA",html=host_html,js_api=control,hidden=True,focus=False,text_select=True)
        def check(window,expr,limit=15):
            end=time.monotonic()+limit
            while time.monotonic()<end:
                if window.evaluate_js(expr):return
                time.sleep(.12)
            raise RuntimeError("timed out "+expr)
        def run():
            nonlocal done
            try:
                check(win,"document.querySelectorAll('.metrics strong').length===2 && !!document.querySelector('.queue-tabs')")
                check(host,"!document.getElementById('go').disabled")
                print("desktop Vue dashboard ready, controller ready",flush=True)
                check_preferences_and_wallet(win, check, root/"guest")
                from warehouse import desktop_alert
                assert desktop_alert.deliver(hide=True) and desktop_alert._tray.Visible
                assert not win.native.Visible
                print("desktop tray hide and icon PASS",flush=True)
                win.evaluate_js("document.querySelector('.account').click()")
                check(win,"!!document.querySelector('input[type=password]') && document.querySelector('.auth-modes .active')?.textContent.trim()==='连接好友服务'")
                win.evaluate_js("Array.from(document.querySelectorAll('.auth-modes button')).find(b=>b.textContent.trim()==='仅本机').click()")
                check(win,"document.querySelector('.auth-modes .active')?.textContent.trim()==='仅本机'")
                win.evaluate_js("Array.from(document.querySelectorAll('.modal button')).find(b=>b.textContent.includes('没有账号')).click()")
                check(win,"!!document.querySelector('input[placeholder*=昵称]')||!!document.querySelector('input[placeholder*=好友看到]')")
                win.evaluate_js("""(function(){for(const [k,v] of [['input[autocomplete=username]','tester'],['input[type=password]','self-check-only']]){
                  const n=document.querySelector(k);n.value=v;n.dispatchEvent(new Event('input',{bubbles:true}))}
                  document.querySelector('.modal button[type=submit]').click()
                })()""")
                check(win,"!!document.querySelector('.bell')")
                check(win,"document.querySelector('.connection')?.textContent.includes('仅本机')")
                print("desktop local registration and account switch PASS",flush=True)
                with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
                    sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
                host.evaluate_js("document.querySelector('#addr').value='127.0.0.1';document.querySelector('#port').value='"+str(port)+"';document.querySelector('#go').click()")
                check(host,"document.querySelector('#led').textContent==='正在运行'")
                assert host.evaluate_js("document.querySelector('#url').value.startsWith('https://127.0.0.1:')")
                from api.social import _url
                import httpx
                server,ctx=_url(control.status()["url"])
                with httpx.Client(trust_env=False,verify=ctx) as client:
                    assert client.get(server+"/v1/health").json()["protocol"]==1
                host.evaluate_js("document.querySelector('#go').click()")
                check(host,"document.querySelector('#led').textContent==='尚未启动'")
                print("desktop host window start HTTPS, ping and stop PASS",flush=True)
                done=True
            except Exception:traceback.print_exc()
            finally:
                control.stop()
                host.destroy();win.destroy()
        webview.start(run,gui="edgechromium",storage_path=str(root/"webview"))
        return 0 if done else 1
