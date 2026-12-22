"""领用和实收的跨步骤回归。测试只使用临时仓库和本地共享站。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from _helper import TempData, item
from test_api import Api, R
from test_grants import people, ordinary, folder
from test_live_stock import permission, take
from api import social
from warehouse import studio, workspace


def test_friend_binding_checked_before_pickup_and_never_sent_to_hub():
    with TempData() as d:
        a,b,_ = people(d)
        a.seed(17)
        b.seed(4)
        permission(a,b)
        draft = dict(draftId=uuid4().hex, name="本机设计", items=[dict(item=item("10k",12),selected={})])
        p = b.call("boms/plan",draft)
        assert p["shortage"] == 8
        binding = dict(draft,rowIndex=0,digest=p["digest"])
        offer = ordinary(b)[0]
        b.act("pickup",bad=True,projectBinding=binding,**take(offer,9))
        b.act("pickup",bad=True,projectBinding=dict(binding,digest="expired"),**take(offer,2))
        b.act("pickup",bad=True,projectBinding=binding,**take(offer,1,"loan"))
        assert ordinary(b)[0]["available"] == 17
        req = take(offer,2)
        with patch.object(social,"_run",wraps=social._run) as transport:
            receipt = b.act("pickup",projectBinding=binding,**req)
            assert all("projectBinding" not in c.args[2] and "本机设计" not in str(c.args[2])
                       for c in transport.call_args_list)
        assert receipt["credited"] and b.stock()==4
        assert ordinary(b)[0]["available"]==15
        p = b.call("boms/plan",draft)
        assert p["shortage"] == 6 and p["results"][0]["friendQty"]==2
        assert b.act("pickup",projectBinding=dict(binding,digest=p["digest"]),**req)["credited"]
        assert len(workspace.read(folder(d,b))["projectCredits"])==1
        assert b.call("boms/plan",draft)["shortage"]==6
        other = dict(draft,draftId=uuid4().hex)
        assert b.call("boms/plan",other)["shortage"]==8
        b.act("pickup",**take(ordinary(b)[0],1))
        assert b.call("boms/plan",draft)["shortage"]==6
        saved=b.call("boms/save",draft)
        draft.update(id=saved["id"],revision=saved["revision"])
        p=b.call("boms/plan",draft)
        assert p["shortage"]==6
        record=b.call("boms/action",dict(draft,digest=p["digest"],action="partial"))["record"]
        assert b.stock()==0
        task=b.call("boms")["remaining"][record["flags"]["remaining"]]
        assert task["items"][0]["item"]["qty"]=="6"
        assert b.call("boms/plan",draft)["shortage"]==12
        b.call("ledger/undo",{"id":record["id"]})
        assert b.stock()==4 and b.call("boms/plan",draft)["shortage"]==6


def _snapshot(version):
    return dict(project="p",version=version,items=[dict(itemId="i",code="C12345",model="10k",
                package="0603",brand="",description="",actualQuantity=6,category=R)])


def test_studio_wait_keeps_local_reads_free_and_discards_stale_results():
    with TempData() as d, patch.object(studio,"home",return_value="."), ThreadPoolExecutor(3) as pool:
        a=Api(d)
        for mode in ("read","receive"):
            entered, release = Event(), Event()
            def slow(*args):
                entered.set()
                assert release.wait(8)
                return _snapshot(1)
            with patch.object(studio,"transfer",side_effect=lambda *_:_snapshot(2)):
                initial=a.must(a.post("/api/studio/read",{"id":"p"}))
                req=dict(project="p",request_id="once",sheet=initial["sheet"],
                         items=[dict(receipt="p-i",received=0,qty=5)])
                method = "transfer" if mode=="read" else "validate_version"
                with patch.object(studio,method,side_effect=slow):
                    waiting=pool.submit(a.post,"/api/studio/"+mode,{"id":"p"} if mode=="read" else req)
                    try:
                        assert entered.wait(4)
                        a.must(pool.submit(a.get,"/api/dashboard").result(3))
                        with patch.object(studio,"transfer",side_effect=lambda *_:_snapshot(3)):
                            latest=a.must(a.post("/api/studio/read",{"id":"p"}))
                    finally:
                        release.set()
                    a.bad(waiting.result(4),"更新" if mode=="read" else "过期")
                state=workspace.read(d)
                assert state["sheets"]["p"]["id"]==latest["sheet"] and not state["arrivals"]


def test_redo_closes_original_batch_for_saved_project_and_draft():
    from test_workflows import add, project, run
    for saved in (True, False):
        with TempData() as d:
            a = Api(d)
            add(a, 5)
            b = project(a, 5) if saved else dict(draftId=uuid4().hex, name="试制", items=[dict(item=item("10k", 5))])
            def plan():
                return a.must(a.post("/api/boms/plan", b))["batchId"]
            before = plan()
            record = run(a, b, "issue")["record"]
            after = plan() if saved else None
            undone = a.must(a.post("/api/ledger/undo", dict(id=record["id"])))["record"]
            assert plan() == before
            a.must(a.post("/api/ledger/restore", dict(id=undone["id"])))
            if saved:
                assert before != after and plan() == after
            else:
                a.bad(a.post("/api/boms/plan", b), "结单")


def test_redo_does_not_steal_a_new_reservation():
    from test_workflows import add, project, run
    with TempData() as d:
        a = Api(d)
        add(a, 10)
        b = project(a, 5)
        record = run(a, b, "issue")["record"]
        undone = a.must(a.post("/api/ledger/undo", dict(id=record["id"])))["record"]
        run(a, b, "reserve")
        a.bad(a.post("/api/ledger/restore", dict(id=undone["id"])), "已变化")
        assert b["id"] in workspace.read(d)["holds"]
        assert a.must(a.get("/api/dashboard"))["stats"]["qty"] == 10
