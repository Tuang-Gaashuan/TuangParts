"""Run the real Windows installer in a disposable directory, without shell integration."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
import zipfile

from _helper import ROOT, item
from warehouse import codex_link, inventory
from warehouse.app_version import VERSION

ROOT = Path(ROOT)
DIST = ROOT/"dist"/"TuangParts"


def client(stack, app):
    p = stack.enter_context(subprocess.Popen([app/"TuangParts-MCP.exe", "--mcp"],
                            cwd=app, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW))
    return p


def request(p, method="initialize", params=None):
    assert p.poll() is None, p.stderr.read()
    p.stdin.write(json.dumps(dict(jsonrpc="2.0",method=method,id=1,params=params or {}), ensure_ascii=False).encode()+b"\n")
    p.stdin.flush()
    line = p.stdout.readline()
    assert line, p.stderr.read()
    return json.loads(line)["result"]


def install(exe, app, log):
    proc = subprocess.run([exe, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                           "/DIR="+str(app), "/LOG="+str(log)], timeout=150)
    report = log.read_text("utf-8-sig", errors="replace")
    print("setup", proc.returncode, [s[24:] for s in report.splitlines() if
          "RestartManager" in s or "TuangParts MCP" in s or "applications using" in s], flush=True)
    assert proc.returncode == 0, report[-1900:]
    assert "TuangParts MCP workers drained" in report
    assert "RestartManager found no applications using one of our files." in report
    assert not (app/"LegacyMcp.exe").exists()
    assert not (app/"unins000.exe").exists()


def exercise(exe, work, legacy):
    app = work/"含 空格"/"TuangParts"
    with zipfile.ZipFile(legacy) as archive:
        archive.extractall(app.parent)
    other = work/"another"
    shutil.copytree(app, other)
    records = app/"data"
    inventory.intake(str(records), [item("10kΩ",17,"sample",spec="C78664",sub="贴片电阻")])
    codex_link.grant(app,True)
    (app/"friends-site.txt").write_bytes(b"https://example.invalid")
    (app/"parts-studio.txt").write_bytes(b"test")
    def private_files():
        return {p.relative_to(app):p.read_bytes() for p in [*records.rglob("*"), *app.glob("*-*.txt")]
                if p.is_file()}
    with ExitStack() as stack, ThreadPoolExecutor(10) as pool:
        independent = client(stack,other)
        old = [client(stack,app) for _ in range(8)]
        assert all(r["serverInfo"]["name"]=="tuangparts" for r in pool.map(request,old+[independent]))
        # Start with an actual query, including the warehouse's SQLite mutex.
        query = {"name":"inventory_summary","arguments":{}}
        assert request(old[0],"tools/call",query)["structuredContent"]["quantity"] == 17
        original = private_files()
        print("8 legacy clients + control ready",flush=True)
        install(exe,app,work/"first.log")
        assert all(p.poll() is not None for p in old)
        assert request(independent,"ping")=={}
        assert original == private_files()
        assert all(hashlib.sha256((app / p.relative_to(DIST)).read_bytes()).digest() ==
                   hashlib.sha256(p.read_bytes()).digest() for p in DIST.rglob("*") if p.is_file())
        print("legacy migration ok",flush=True)
        current = [client(stack,app) for _ in range(8)]
        assert all(r["serverInfo"]["version"]==VERSION for r in pool.map(request,current))
        # Keep a query open across setup, then send a new one during file replacement.
        current[0].stdin.write(b'{"jsonrpc":"2.0","method":"ping",')
        current[0].stdin.flush()
        log = work/"repeat.log"
        upgrading = pool.submit(install,exe,app,log)
        time.sleep(3)
        assert not upgrading.done()
        current[0].stdin.write(b'"id":42}\n')
        current[0].stdin.flush()
        assert json.loads(current[0].stdout.readline())["id"]==42
        while not upgrading.done():
            if log.exists() and b"TuangParts MCP workers drained" in log.read_bytes():
                break
            time.sleep(0.05)
        assert not upgrading.done(), "expected a live setup lease"
        pending = pool.submit(request,current[1],"tools/call",{"name":"inventory_summary","arguments":{}})
        upgrading.result()
        assert pending.result()["structuredContent"]["quantity"]==17
        assert all(r["serverInfo"]["version"]==VERSION for r in pool.map(request,current))
        assert request(independent,"ping")=={}
        assert original == private_files()
        codex_link.grant(app,False)
        assert request(current[0],"tools/call",{"name":"inventory_summary","arguments":{}})["isError"]
        print("8 relay connections preserved, partial frame drained, mid-upgrade call and revocation ok")
        # More than one pipe buffer, a split UTF-8 frame and chained calls after idle.
        time.sleep(3.6)
        assert request(current[2],"ping",{"text":"Ω"*15000}) == {}
        assert request(current[2],"ping") == {}
        assert all(p.poll() is None for p in current)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="tp-upgrade-") as temp:
        work = Path(temp)
        subprocess.run([sys.executable, ROOT/"installer/build.py", "--test-output",work],check=True)
        with patch.dict(os.environ, LOCALAPPDATA=str(work/"local"), CODEX_HOME=str(work/"codex"),
                        TUANGPARTS_DATA_DIR=""):
            exercise(work/"upgrade-qa.exe", work, ROOT/"release/TuangParts-5.2.5-Portable.zip")
