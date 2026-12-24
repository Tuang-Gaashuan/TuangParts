"""模拟指定仓库发布、下载进度和确认。禁止启动真实安装程序。"""
from concurrent.futures import ThreadPoolExecutor
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import threading
from unittest.mock import patch
from urllib.error import HTTPError
import zipfile

from _helper import TempData
from test_api import Api
from server import create_app
from warehouse import app_version as version, updater as u

NEXT = "5.99.2"
PAYLOAD = dict(version=NEXT)
SETUP = f"TuangParts-{NEXT}-Setup.exe"
ZIP = f"TuangParts-{NEXT}-Portable.zip"
SHA = "SHA256SUMS.txt"
BODY = b"placeholder, never executed"


def release(tag="v"+NEXT, **opts):
    return dict(tag_name=tag, **opts)


def asset(name=SETUP, content=BODY):
    return dict(name=name, size=len(content),
                browser_download_url=f"{version.RELEASE_PAGE}/download/v{NEXT}/{name}",
                digest="sha256:"+hashlib.sha256(content).hexdigest())


def must_fail(fn, expected):
    try:
        fn()
    except ValueError as e:
        assert expected in str(e), e
    else:
        raise AssertionError(expected)


def test_windows_and_frontend_versions_match_release():
    # 5.2.7 曾只改动字符串，向导读取的 FixedFileInfo 仍显示上一版。
    root = Path(__file__).resolve().parents[1]
    resource = ast.parse((root/"installer/version.txt").read_text("utf-8-sig"), mode="eval")
    calls = [node for node in ast.walk(resource) if isinstance(node,ast.Call) and isinstance(node.func,ast.Name)]
    fixed, = (node for node in calls if node.func.id=="FixedFileInfo")
    versions = {kw.arg:ast.literal_eval(kw.value) for kw in fixed.keywords if kw.arg in ("filevers","prodvers")}
    expected = (*map(int,version.VERSION.split(".")),0)
    assert versions == {"filevers":expected,"prodvers":expected}
    labels = {ast.literal_eval(node.args[0]):ast.literal_eval(node.args[1]) for node in calls if node.func.id=="StringStruct"}
    assert labels["FileVersion"] == version.VERSION+".0"
    assert labels["ProductVersion"] == version.VERSION
    for name in ("package.json","package-lock.json"):
        package = json.loads((root/"frontend"/name).read_text("utf-8-sig"))
        assert package["version"] == version.VERSION
        if "packages" in package:
            assert package["packages"][""]["version"] == version.VERSION


def test_release_filter_comparison_and_channel():
    assert version.REPOSITORY == "Tuang-Gaashuan/TuangParts"
    assert version.RELEASES_URL.startswith("https://api.github.com/repos/Tuang-Gaashuan/TuangParts/releases?")
    for rows in [[], [release("v4.0.2"),release("wip"),release("v7.0.0-rc.1"),release(draft=True),
                      release("v9.0.0",prerelease=True)]]:
        assert version.describe(rows)["status"] == "empty"
    assert version.describe([release("v"+version.VERSION)])["status"] == "current"
    assert version.describe([release("5.0.0")])["status"] == "ahead"
    data = [release(assets=[asset(),dict(asset(ZIP),browser_download_url="https://unknown.invalid/download"),
                            asset("Program.exe"),dict(asset("SHA256SUMS.txt"),state="new")],
                    html_url="https://unknown.invalid"),release("v5.22.1")]
    with patch.object(version,"urlopen",return_value=io.BytesIO(json.dumps(data).encode())) as get:
        latest = version.check_latest_release()
        assert get.call_args.args[0].full_url == version.RELEASES_URL
        assert latest["latest_version"] == NEXT and latest["has_update"]
        assert latest["status"] == "available" and len(latest["assets"]) == 1
        assert latest["release_url"] == f"{version.RELEASE_PAGE}/tag/v{NEXT}"
    for exc, why in [(TimeoutError(), "无法连接"), (HTTPError("",403,"",{},None),"检查频率")]:
        with patch.object(version,"urlopen",side_effect=exc):
            must_fail(version.check_latest_release,why)
    for url in ("http://github.com", "https://github.com.invalid", "https://cdn.invalid"):
        must_fail(lambda:u._trusted(url),"下载地址")


def test_only_upstream_assets_can_be_downloaded():
    package = asset()
    fork = dict(package, browser_download_url=f"https://github.com/example/TuangParts/releases/download/v{NEXT}/{SETUP}")
    assert version.describe([release(assets=[package])])["assets"][0]["url"] == package["browser_download_url"]
    assert version.describe([release(assets=[fork])])["assets"] == []


def test_withdrawn_release_cannot_start_a_download():
    with TempData() as td, patch.object(u, "info", return_value=dict(mode="installed")), \
         patch.object(version, "check_latest_release", return_value=version.describe([release(draft=True, assets=[asset()])])), \
         patch.object(u, "_ready", None), patch.object(u, "_open") as download:
        must_fail(lambda: u.fetch(td, NEXT), "可用版本已变化")
        download.assert_not_called()
        assert not u.progress()["active"]


def test_detection_distinguishes_registered_install_and_folder():
    with TempData() as td:
        base = Path(td)
        (base/"_internal").mkdir()
        assert u.info(td)["mode"]=="source"
        with patch.object(u.sys,"frozen",True,create=True), patch.object(u.sys,"executable",str(base/"TuangParts.exe")):
            with patch.object(u,"installed",return_value=False):
                assert u.info(td)["mode"]=="portable"
            with patch.object(u,"installed",return_value=True):
                assert u.info(td)["mode"]=="installed"


def test_update_settings_and_desktop_only_actions():
    with TempData() as td:
        client = create_app(td,Path(td)).test_client()
        for endpoint in ("download","apply","releases","cancel"):
            assert not client.post("/api/update/"+endpoint,json=PAYLOAD).get_json()["ok"]
        a = Api(td)
        info = a.must(a.get("/api/update"))
        assert info["automatic"]
        assert info["repository"] == "Tuang-Gaashuan/TuangParts"
        assert info["release_url"] == "https://github.com/Tuang-Gaashuan/TuangParts/releases"
        a.bad(a.post("/api/settings",dict(auto_update="false")))
        a.must(a.post("/api/settings",dict(auto_update=False)))
        assert not a.must(a.get("/api/update"))["automatic"]
        a.bad(a.post("/api/update/apply",{"path":"evil.exe"}),"请先下载")
        a.bad(a.post("/api/update/download",PAYLOAD),"源码")
        with patch.object(os,"startfile",create=True) as run:
            a.must(a.post("/api/update/releases"))
            run.assert_called_once_with("https://github.com/Tuang-Gaashuan/TuangParts/releases")


def test_update_fetch_verified_then_explicitly_open_and_detect_tamper():
    with TempData() as td, patch.dict(os.environ,LOCALAPPDATA=td), \
         patch.object(u,"info",return_value=dict(mode="installed")), \
         patch.object(u,"_ready",None), patch.object(u,"_wizard",None), \
         patch.object(version,"check_latest_release",return_value=version.describe([release(assets=[asset()])])), \
         patch.object(u,"_open",return_value=io.BytesIO(BODY)), patch.object(u,"_check_setup") as check, \
         patch.object(u.subprocess,"Popen") as launch:
        a = Api(td)
        a.bad(a.post("/api/update/download",{"version":"6.0.1"}),"已变化")
        package = a.must(a.post("/api/update/download",PAYLOAD))["package"]
        path=Path(package["path"])
        assert path.is_relative_to(td) and path.read_bytes()==BODY
        assert check.call_count == 1 and launch.call_count == 0
        assert not u.progress()["active"]
        launch.return_value.poll.return_value = None
        assert a.must(a.post("/api/update/apply",PAYLOAD))["action"]=="wizard"
        assert launch.call_args.args[0]==[str(path),"/DIR="+a.app_dir]
        a.bad(a.post("/api/update/apply",PAYLOAD),"已经打开")
        path.write_bytes(BODY+b"changed")
        a.bad(a.post("/api/update/apply",PAYLOAD),"SHA-256")
        launch.assert_called_once()


def test_download_errors_do_not_leave_partial_packages_or_allow_apply():
    with TempData() as td, patch.dict(os.environ,LOCALAPPDATA=td), \
         patch.object(u,"info",return_value=dict(mode="installed")), patch.object(u,"_ready",None):
        a = Api(td)
        for body, error in [(BODY[:3],"不完整"), (BODY+b"wrong","大小不符"), (b"!"*len(BODY),"SHA-256")]:
            with patch.object(version,"check_latest_release",return_value=version.describe([release(assets=[asset()])])), \
                 patch.object(u,"_open",return_value=io.BytesIO(body)):
                a.bad(a.post("/api/update/download",PAYLOAD),error)
                a.bad(a.post("/api/update/apply",PAYLOAD),"请先下载")
                assert not list(Path(td).rglob("*.part")) and not list(Path(td).rglob("*.exe"))
        with patch.object(version,"check_latest_release",return_value=version.describe([release(assets=[dict(asset(),digest=None)])])):
            a.bad(a.post("/api/update/download",PAYLOAD),"未提供")


def test_portable_checksum_file_and_open_folder_only():
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,"w") as z:
        z.writestr("TuangParts/TuangParts.exe",BODY)
        z.writestr("TuangParts/_internal/web/index.html",BODY)
    data=buffer.getvalue()
    sums=(hashlib.sha256(data).hexdigest()+"  "+ZIP+"\r\n").encode()
    feed=version.describe([release(assets=[asset(SHA,sums),dict(asset(ZIP,data),digest=None)])])
    with TempData() as td, patch.dict(os.environ,LOCALAPPDATA=td), patch.object(u,"_ready",None), \
         patch.object(u,"info",return_value=dict(mode="portable")), \
         patch.object(version,"check_latest_release",return_value=feed), \
         patch.object(u,"_open",side_effect=[io.BytesIO(sums),io.BytesIO(data)]), \
         patch.object(os,"startfile",create=True) as folder, patch.object(u.subprocess,"Popen") as process:
        p=u.fetch(td,NEXT)
        assert p["name"]==ZIP and u.apply(td,NEXT)=="folder"
        process.assert_not_called()
        folder.assert_called_once_with(str(Path(p["path"]).parent))


def test_download_releases_inventory_lock_and_can_be_cancelled():
    entered, release_event = threading.Event(),threading.Event()
    def slow():
        entered.set()
        assert release_event.wait(10)
        return version.describe([release(assets=[asset()])])
    with TempData() as td, patch.dict(os.environ,LOCALAPPDATA=td), patch.object(u,"_ready",None), \
         patch.object(u,"info",return_value=dict(mode="installed")), \
         patch.object(version,"check_latest_release",side_effect=slow), ThreadPoolExecutor(3) as pool:
        a=Api(td)
        task=pool.submit(a.post,"/api/update/download",PAYLOAD)
        try:
            assert entered.wait(5)
            assert a.must(pool.submit(a.get,"/api/update/progress").result(3))["active"]
            a.must(pool.submit(a.get,"/api/dashboard").result(3))
            a.bad(a.post("/api/update/download",PAYLOAD),"另一个更新任务")
            a.must(a.post("/api/update/cancel"))
        finally:
            release_event.set()
        a.bad(task.result(5),"取消")
        assert not u.progress()["active"]
