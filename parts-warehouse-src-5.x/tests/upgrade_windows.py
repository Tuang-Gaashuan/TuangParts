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
from warehouse import codex_link, inventory, settings, updater
from warehouse.app_version import VERSION

ROOT = Path(ROOT)
DIST = Path(os.environ.get("TP_TEST_DIST") or ROOT/"dist"/"TuangParts").resolve()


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


def install(exe, app, log, previous):
    proc = subprocess.run([exe, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                           "/DIR="+str(app), "/LOG="+str(log)], timeout=150)
    report = log.read_text("utf-8-sig", errors="replace")
    print("setup", proc.returncode, [s[24:] for s in report.splitlines() if
          "RestartManager" in s or "TuangParts MCP" in s or "TuangParts upgrade" in s or "applications using" in s], flush=True)
    assert proc.returncode == 0, report[-1900:]
    assert f"TuangParts upgrade {previous} -> {VERSION}" in report, previous
    assert "TuangParts MCP workers drained" in report
    assert "RestartManager found no applications using one of our files." in report
    assert not (app/"LegacyMcp.exe").exists()
    assert not (app/"unins000.exe").exists()


def exercise(exe, work, legacy, *, relay=False):
    app = work/"含 空格"/"TuangParts"
    with zipfile.ZipFile(legacy) as archive:
        archive.extractall(app.parent)
    other = work/"another"
    shutil.copytree(app, other)
    records = app/"data"
    inventory.intake(str(records), [item("10kΩ",17,"sample",spec="C78664",sub="贴片电阻")])
    codex_link.grant(app,True)
    settings.save_settings(str(app), dict(theme="dark", accent="#9a6bff", studio_dir="D:/示例/PartsStudio",
                                         font_family="notosc", heading_font="notoserif", auto_update=False))
    market = records/".market"
    market.mkdir(exist_ok=True)
    (market/"watch.json").write_text('{"marks":{"before":"held"},"watched":["示例"]}',encoding="utf8")
    (market/"workflow_orders.json").write_text(json.dumps({
        "schema": "workflow.v1", "received_requests": {"qa-delivery": True},
        "orders": [{"id": "qa-order", "name": "升级前待收货", "items": [
            {"id": "qa-line", "model": "R0603", "planned": 100, "received": 17}]}],
    }, ensure_ascii=False), encoding="utf8")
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
        relay_name = "TuangParts-MCP.exe"
        relay_before = (app/relay_name).read_bytes()
        print(legacy.name, "8 clients + control ready",flush=True)
        install(exe,app,work/"first.log",legacy.name.removeprefix("TuangParts-").removesuffix("-Portable.zip"))
        updater._check_setup(app/"TuangParts.exe",VERSION)
        assert (app/"cart-extension/wallet.js").is_file()
        if relay:
            assert all(r["serverInfo"]["version"] == VERSION for r in pool.map(request, old))
            assert request(old[0], "tools/call", query)["structuredContent"]["quantity"] == 17
        else:
            assert all(p.poll() is not None for p in old)
        assert request(independent,"ping")=={}
        assert original == private_files()
        # 已有 1.0.0.0 查询入口会保留。重新编译同源码的 .NET 程序集标识不同。
        for p in DIST.rglob("*"):
            if p.is_file():
                rel = p.relative_to(DIST)
                expected = relay_before if relay and rel == Path(relay_name) else p.read_bytes()
                assert hashlib.sha256((app/rel).read_bytes()).digest() == hashlib.sha256(expected).digest(), rel
        print("upgrade ok",flush=True)
        current = old if relay else [client(stack,app) for _ in range(8)]
        assert all(r["serverInfo"]["version"]==VERSION for r in pool.map(request,current))
        # Keep a query open across setup, then send a new one during file replacement.
        current[0].stdin.write(b'{"jsonrpc":"2.0","method":"ping",')
        current[0].stdin.flush()
        log = work/"repeat.log"
        upgrading = pool.submit(install,exe,app,log,VERSION)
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
        subprocess.run([sys.executable, ROOT/"installer/build.py", "--dist",DIST, "--test-output",work],check=True)
        with patch.dict(os.environ, LOCALAPPDATA=str(work/"local"), CODEX_HOME=str(work/"codex"),
                        TUANGPARTS_DATA_DIR=""):
            exercise(work/"upgrade-qa.exe", work/"legacy", ROOT/"release/TuangParts-5.2.5-Portable.zip")
            for v in ("5.2.6","5.2.7","5.2.8","5.2.9"):
                previous = ROOT/f"release/{v}/TuangParts-{v}-Portable.zip"
                if previous.exists():
                    exercise(work/"upgrade-qa.exe", work/("relay-"+v), previous, relay=True)
