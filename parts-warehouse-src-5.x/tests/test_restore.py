from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from _helper import TempData, item
from test_api import Api, R, table
from test_workflows import add, project, run
from test_friends import Client,bridge
from warehouse import workspace,transaction,restore


def test_point_includes_business_data_only_and_reset_stale_carts():
    with TempData() as d:
        a=Api(d)
        add(a,23,"A1")
        b=project(a,3,2)
        run(a,b,"reserve")
        state=workspace.read(d)
        state.update(cart=[item("HT7536S",4)],cart_version=2,arrivals={"p-a":4},sheets={"p":{"id":"x","version":2}})
        workspace.save(d,state)
        root=Path(d)
        keep=[root/"user.txt",root/"settings.json",root/".friends-offline.bin",root/".local-access.json",root/".catalog-id"]
        for path in keep:
            path.write_text("{}")
        created=a.must(a.post("/api/data/point"))
        name=created["name"]
        with ZipFile(created["path"]) as z:
            assert not any(p.name in z.namelist() for p in keep)
            assert "workspace.json" in z.namelist() and "ledger.jsonl" in z.namelist()
        a.bad(a.post("/api/data/import",dict(preview="1"),files={"point.zip":Path(created["path"]).read_bytes()}),"本机还原点")
        add(a,4,"A1")
        first=a.must(a.post("/api/data/restore",dict(name=name)))
        assert first["after"]["holds"]==1 and first["after"]["boms"]==1
        add(a,7,"A1")
        a.bad(a.post("/api/data/restore",dict(name=name,digest=first["digest"])),"已变化")
        current=a.must(a.post("/api/data/restore",dict(name=name)))
        old_files=restore._files(root)
        old_replace=transaction.replace
        def interrupt(path,data):
            if Path(path).name=="workspace.json" and data!=old_files["workspace.json"]:
                raise OSError("模拟目标被占用")
            old_replace(path,data)
        with patch.object(transaction,"replace",interrupt):
            try:
                restore.apply(root,name,current["digest"])
                raise AssertionError("expected rollback")
            except OSError:
                pass
        assert restore._files(root)==old_files
        a.must(a.post("/api/data/restore",dict(name=name,digest=current["digest"])))
        assert table(a,R)["10k"]["qty"]=="23"
        new=workspace.read(d)
        assert "sheets" not in new and new["cart_version"]==3
        assert new["cart"]==state["cart"] and new["holds"]==state["holds"]
        for path in keep:
            assert path.read_text()=="{}"
        assert len(a.must(a.get("/api/data/stat"))["points"])==3


def test_clear_and_recover_to_preclear_point():
    with TempData() as d:
        a=Api(d)
        add(a,6)
        project(a)
        a.must(a.post("/api/data/clear",dict(scope="all")))
        assert not table(a,R)
        point=restore.points(d)[0]
        assert point["kind"]=="清理前"
        review=restore.apply(d,point["name"])
        restore.apply(d,point["name"],review["digest"])
        assert table(a,R)["10k"]["qty"]=="6"
        assert a.must(a.get("/api/data/stat"))["bom_lists"]==1


def test_share_stops_time_travel_and_no_unknown_files():
    with TempData() as d:
        a=Client(bridge(d),"owner")
        key=a.seed()
        created=a.call("data/point",{})
        a.act("publish",sub=R,key=key,qty=4)
        a.call("data/restore",dict(name=created["name"]),bad=True)
        a.call("data/point",{},bad=True)
        a.act("withdraw",id=a.act("overview")["offers"][0]["id"])
        with ZipFile(created["path"],"a") as z:
            z.writestr("unknown.txt","not inventory")
        a.call("data/restore",dict(name=created["name"]),bad=True)
        assert a.stock()==17 and not (Path(d)/"unknown.txt").exists()
