"""Hidden desktop view on an isolated data root. Neither launches a public listener nor changes user data."""
import os,sys,time,tempfile,traceback,threading,socket
from pathlib import Path
from server import create_app
from bridge import desktop_html
from community.controller import Controller

def check_desktop(web, api_class):
    import webview
    done=False
    with tempfile.TemporaryDirectory(prefix="tuangparts-check-",ignore_cleanup_errors=True) as temp:
        root=Path(temp)
        os.environ["TUANGPARTS_DATA_DIR"]=str(root/"guest")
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
