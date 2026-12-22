"""临时目录、回环地址和独立端口下的 HTTP 主流程。"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from werkzeug.serving import make_server
import _helper
from server import create_app

if __name__=="__main__":
    root=Path(_helper.ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["TUANGPARTS_DATA_DIR"]=tmp
        server=make_server("127.0.0.1",0,create_app(tmp,root/"web"),threaded=True)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            subprocess.run([sys.executable,str(root/"smoke_test.py"),"http://127.0.0.1:"+str(server.server_port)],check=True)
        finally:
            server.shutdown()
