"""回环临时仓库，校验切换分类、键盘重复提交、失败重试与定位。"""
import logging
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from werkzeug.serving import make_server

from _helper import ROOT, item
from server import create_app
from warehouse import tables


def main():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "data"
        root.mkdir()
        os.environ["TUANGPARTS_DATA_DIR"] = str(root)
        def save(sub, *rows):
            tables.save(str(root), sub, [tables.row_from_item(sub, row) for row in rows])
        save("贴片电阻", item("10kΩ", 12, location="A2", spec="1% C0603"),
             item("10kΩ", 4, location="A3", spec="1% C12345"))
        save("插件电阻", item("4.7kΩ", 20, package="直插", location="R07"))
        save("磁珠", item("BLM18AG601SN1D", 5, location="B4"))
        app = create_app(td, Path(ROOT) / "web")
        server = make_server("127.0.0.1", 0, app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(Path(ROOT) / "tests/inventory_ui.cjs"), str(server.server_port)],
                           cwd=ROOT, check=True, timeout=95)
            stock = {row[4]: int(row[tables.QTY]) for row in tables.load(str(root), "贴片电阻")}
            assert stock == {"A2": 10, "A3": 4}, stock
            assert int(tables.load(str(root), "插件电阻")[0][tables.QTY]) == 20
        finally:
            server.shutdown()
            server.server_close()
    print("PASS single deduction verified in stored Excel files")


if __name__ == "__main__":
    main()
