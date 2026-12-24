"""工作台新安装优先、显式目录保留、按需启动与切换期间的绑定。"""
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

from _helper import TempData
from test_api import Api
from test_studio_release import sample
from test_receipt_progress import _snapshot
from warehouse import studio_install as si, studio, settings, workspace


def fake(folder, desktop):
    files = ["launcher.mjs","runtime/node.exe",si.CALL]
    if desktop:
        files.extend(["PartsStudio.exe","runtime/update-public.pem"])
    for name in files:
        where = folder/name
        where.parent.mkdir(parents=True, exist_ok=True)
        where.touch()
    manifest = dict(version="2.7.0-beta.1", releaseDate="2026-12-22", revision="0123", portable=not desktop)
    if desktop:
        manifest.update(setupBuild=2, catalogVersion="20261220.1", catalogPackageId="a"*64)
    (folder/"发布清单.json").write_text(json.dumps(manifest),"utf8")
    return folder


def test_temp_data_never_starts_a_registered_workbench_and_restores_environment():
    with patch.dict(os.environ, PARTS_STUDIO_HOME="user-choice", TUANGPARTS_DATA_DIR="user-stock"):
        with TempData() as root, patch.object(si, "installed") as detect, patch.object(studio, "start") as launch:
            desktop = fake(Path(root) / "registered", True)
            detect.return_value = [desktop]
            api = Api(root)
            assert api.must(api.get("/api/studio/discover"))["current"] is None
            api.bad(api.get("/api/studio/status"), "未发现 PartsStudio")
            assert not api.must(api.get("/api/workflow/capabilities"))["connected"]
            detect.assert_not_called()
            launch.assert_not_called()
            with TempData() as inner:
                assert os.environ["TUANGPARTS_DATA_DIR"] == inner
            assert os.environ["TUANGPARTS_DATA_DIR"] == root
            assert os.environ["PARTS_STUDIO_HOME"] == ""
        assert os.environ["TUANGPARTS_DATA_DIR"] == "user-stock"
        assert os.environ["PARTS_STUDIO_HOME"] == "user-choice"


def test_registered_install_and_hint_are_distinct_and_explicit_path_wins():
    with TempData() as root, patch.dict(os.environ,LOCALAPPDATA=root):
        os.environ.pop("PARTS_STUDIO_HOME",None)
        c = SimpleNamespace(settings={}, app_dir=root)
        portable = fake(Path(root)/"old",False)
        desktop = fake(Path(root)/"new",True)
        (Path(root)/"parts-studio.txt").write_text(str(portable),"utf8")
        with patch.object(si,"installed",return_value=[desktop]):
            result = si.discover(c)
            assert si.home(c) == desktop and len(result["candidates"])==2
            assert result["current"]["release"]["build"] == 2
            assert result["current"]["dataDir"] == str(Path(root)/"PartsStudio/data")
            assert si.catalog_matches(result["current"]["release"],"0123-"+"a"*12)
            assert not si.catalog_matches(result["current"]["release"],"0123-"+"b"*12)
            c.settings.update(studio_dir=str(portable))
            assert si.home(c)==portable and si.discover(c)["automatic"]["home"]==str(desktop)
            assert si.data_dir(portable) == portable/"data"
            c.settings.update(studio_dir=str(Path(root)/"moved"))
            assert si.discover(c)["current"] is None
            assert si.discover(c)["problem"] and si.discover(c)["automatic"]
            assert not (portable/"data").exists() and not (Path(root)/"PartsStudio").exists()


def test_only_retry_known_cold_reads_not_creation():
    with TempData() as root:
        cold = subprocess.CompletedProcess([],1,stderr="请先启动这份配单工作台，再重新连接。")
        warm = subprocess.CompletedProcess([],0,stdout='{"projects":[]}')
        with patch.object(studio,"start") as start, patch.object(studio.subprocess,"run",side_effect=[cold,warm,cold]):
            assert studio.call(root,"list_projects")=={"projects":[]}
            start.assert_called_once_with(Path(root))
            try:
                studio.call(root,"create_project")
                assert False
            except ValueError as e:
                assert "请先启动" in str(e)
            assert start.call_count==1


def test_failed_directory_switch_does_not_write_and_changes_invalidate_old_previews():
    with TempData() as root, patch.dict(os.environ,LOCALAPPDATA=root,PARTS_STUDIO_HOME=""):
        a = Api(root)
        old, new = fake(Path(root)/"portable",False), fake(Path(root)/"desktop",True)
        settings.save_settings(a.app_dir,dict(studio_dir=str(old)))
        with patch.object(studio,"call",side_effect=ValueError("网络中断")):
            a.bad(a.post("/api/studio/connect",dict(path=str(new))),"网络中断")
        assert settings.load_settings(a.app_dir)["studio_dir"]==str(old)
        with patch.object(studio,"transfer",side_effect=lambda *_:_snapshot(1)):
            first=a.must(a.post("/api/studio/read",dict(id="p")))
        with patch.object(studio,"call",side_effect=[{"livePrices":True},
            {"catalog":dict(parts=1,brands=1,catalogRevision="0123-"+"a"*12),"livePrices":False},
            {"projects":[]}]):
            status=a.must(a.post("/api/studio/connect",dict(path=str(new/"PartsStudio.exe"))))
        assert not status["catalogMismatch"] and not status["live"] and status["supportsLive"]
        assert settings.load_settings(a.app_dir)["studio_dir"]==str(new)
        a.bad(a.post("/api/studio/receive",dict(project="p",sheet=first["sheet"],request_id="capture")),"已过期")
        a.bad(a.post("/api/studio/read",dict(id="p",connection=si.identity(old))),"已切换")
        assert not workspace.read(root)["arrivals"]
        part,_=sample()
        req=dict(items=[dict(name=part["model"],package=part["package"],code=part["code"],qty=17)])
        with patch.object(studio,"_details",return_value={part["code"]:part}):
            req["digest"]=studio.review(old,req)["digest"]
            with patch.object(studio,"call") as create:
                a.bad(a.post("/api/studio/stage",req),"已改变")
                create.assert_not_called()
