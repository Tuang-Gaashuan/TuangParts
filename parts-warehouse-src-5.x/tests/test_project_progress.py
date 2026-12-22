"""备料跨入口回归。所有项目、库存、MCP 权限及模拟回执都在临时目录。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from openpyxl import load_workbook

from _helper import TempData, item, key
from test_api import Api, R, table
from test_mcp import ask, fake_env
from test_workflows import add, project, run
from warehouse import assistant_data as assistant, bom_lists, codex_link, project_credit, workspace


def needs(root, source="bom"):
    result = assistant.demands(root)
    assert not result["errors"], result["errors"]
    return [x for x in result["items"] if x["source"]==source]


def pending(root):
    tasks = workspace.read(root)["remaining"]
    assert len(tasks)==1
    ref, task = next(iter(tasks.items()))
    return dict(task, remaining=ref, copies=1)


def test_reserved_copies_and_current_progress_through_mcp():
    with TemporaryDirectory() as d, fake_env(Path(d)):
        a = Api(d)
        app = Path(a.app_dir)
        root = app/"data"
        root.mkdir(exist_ok=True)
        codex_link.grant(app,True,locations=False)
        add(a,6,"库位专有")
        b = project(a,4)
        b["copies"] = 3
        run(a,b,"reserve")
        home = a.must(a.get("/api/projects/summary"))["items"][0]
        assert home["held"] and home["copies"]==3 and home["shortage"]==6
        prep = a.must(a.post("/api/boms/prepare",{"id":b["id"]}))
        assert prep["copies"]==3 and prep["shortage"]==6 and prep["results"][0]["item"]["qty"]=="12"
        assert needs(root)[0]["qty"]==6
        listed = ask(app,"list_boms")["structuredContent"]["items"][0]
        assert listed["held"] and listed["copies"]==3
        default = ask(app,"check_bom",id=b["id"])["structuredContent"]
        assert default["shortage"]==6 and default["copies"]==3 and not default["simulation"]
        assert "库位专有" not in str(default) and "picks" not in default["items"][0]
        trial = ask(app,"check_bom",id=b["id"],copies=1)["structuredContent"]
        assert trial["shortage"]==0 and trial["simulation"]
        run(a,b,"partial")
        task = pending(root)
        listed = ask(app,"list_boms")["structuredContent"]
        assert listed["total"]==1 and listed["items"][0]["remaining"]==task["remaining"]
        current = ask(app,"check_bom",id=b["id"],remaining=task["remaining"])["structuredContent"]
        assert current["shortage"]==6 and current["items"][0]["required"]==6
        assert ask(app,"check_bom",id=b["id"],remaining=task["remaining"],copies=3)["isError"]
        demand = ask(app,"purchase_needs",source="bom")["structuredContent"]["items"][0]
        assert demand["qty"]==6 and demand["remaining"]==task["remaining"]


def test_partial_issue_does_not_count_saved_project_twice():
    with TempData() as root:
        a = Api(root)
        b = project(a,5)
        add(a,2)
        first = run(a,b,"partial")["record"]
        task = pending(root)
        assert task["projectId"]==b["id"] and task["batchId"]==first["flags"]["batchId"]
        home = a.must(a.get("/api/projects/summary"))["items"]
        assert len(home)==1 and home[0]["remaining"]==task["remaining"] and home[0]["shortage"]==3
        assert [x["qty"] for x in needs(root)]==[3]
        assert assistant.check_bom(root,b["id"])["shortage"]==3
        assert assistant.check_bom(root,b["id"],1)["shortage"]==5
        add(a,3)
        assert not needs(root) and assistant.check_bom(root,b["id"])["shortage"]==0
        second = run(a,task,"issue")["record"]
        assert not workspace.read(root)["remaining"]
        next_batch = assistant.check_bom(root,b["id"])
        assert next_batch["batchId"]!=task["batchId"] and next_batch["shortage"]==5
        a.must(a.post("/api/ledger/undo",{"id":second["id"]}))
        assert pending(root)==task and not needs(root)


def test_pending_selection_can_change_but_not_the_demand_or_binding():
    with TempData() as root:
        a = Api(root)
        add(a,2,"A")
        add(a,10,"B")
        add(a,1,"C",name="1k")
        choice = dict(subcat=R,key=key("10k")+["A"])
        b = dict(name="试制",items=[dict(item=item("1k",1),selected={}),
                                    dict(item=item("10k",5),selected=choice)])
        b["id"] = a.must(a.post("/api/boms/save",b))["id"]
        run(a,b,"partial")
        task = pending(root)
        assert task["rootIndices"]==[1] and task["items"][0]["selected"]==choice
        p = a.must(a.post("/api/boms/plan",task))
        assert not p["lines"] and p["shortage"]==3 and p["results"][0]["reviewReason"]
        for bad in [dict(task,copies=2),dict(task,id=b["id"]),dict(task,items=[]),
                    dict(task,items=[dict(item=item("10k",1),selected={})])]:
            a.bad(a.post("/api/boms/plan",bad),"待补领")
            a.bad(a.post("/api/boms/action",dict(bad,action="issue",digest=p["digest"])),"待补领")
        task["items"][0]["selected"] = dict(subcat=R,key=key("10k")+["B"])
        a.bad(a.post("/api/boms/action",dict(task,action="issue",digest=p["digest"])),"重新核料")
        run(a,task,"issue")
        assert table(a,R)["10k"]["qty"]=="7"


def test_pending_substitute_requires_approval_and_retains_original_index():
    with TempData() as root:
        a = Api(root)
        add(a,2,brand="A")
        add(a,1,brand="B")
        add(a,8,brand="B",package="0805")
        add(a,1,name="1k")
        b = dict(name="临时",items=[dict(item=item("1k",1)), dict(item=item("10k",5,"A"))])
        run(a,b,"partial")
        task = pending(root)
        assert task["rootIndices"]==[1]
        entry = task["items"][0]
        entry["selected"] = dict(subcat=R,key=key("10k","B","0805"),approved=True)
        assert a.must(a.post("/api/boms/plan",task))["shortage"]==3
        entry["selected"] = dict(subcat=R,key=key("10k","B"))
        assert a.must(a.post("/api/boms/plan",task))["shortage"]==3
        entry["selected"]["approved"] = True
        run(a,task,"partial")
        again = pending(root)
        assert again["remaining"]!=task["remaining"] and again["batchId"]==task["batchId"]
        assert again["rootIndices"]==[1] and again["items"][0]["selected"]==entry["selected"]
        assert needs(root)[0]["qty"]==2
        add(a,2,brand="B")
        run(a,again,"issue")
        assert not needs(root)


def test_duplicate_names_legacy_tasks_and_multiple_active_batches():
    with TempData() as root:
        a = Api(root)
        b = project(a,5)
        other = project(a,8)
        for n in [2,1]:
            add(a,n)
            run(a,b,"partial")
        data = workspace.read(root)
        data["remaining"]["old"] = dict(name=b["name"],items=[dict(item=item("10k",7),selected={})])
        workspace.save(root,data)
        rows = needs(root)
        assert sorted(x["qty"] for x in rows if x["projectId"]==b["id"])==[3,4]
        assert [x["qty"] for x in rows if x["projectId"]==other["id"]]==[8]
        assert [x["qty"] for x in rows if not x["projectId"]]==[7]
        assert len(set(x["batchId"] for x in rows))==4
        for row in assistant.projects(root):
            p = assistant.check_bom(root,row["id"],remaining=row["remaining"] or None)
            assert p["shortage"]==next(x["qty"] for x in rows if x["batchId"]==row["batchId"])


def test_only_valid_explicit_cart_sources_reduce_unlisted_quantity():
    with TempData() as root:
        a = Api(root)
        b = project(a,5)
        add(a,2)
        a.must(a.post("/api/restock",dict(sub=R,key=key("10k"),threshold=10)))
        run(a,b,"partial")
        task = pending(root)
        source = dict(kind="bom",batchId=task["batchId"],rootIndex=0,qty=2)
        low = dict(kind="low",lowKey=needs(root,"low")[0]["lowKey"],qty=3)
        data = workspace.read(root)
        data["cart"] = [dict(name="10k",qty=10),
                        dict(name="10k",qty=5,sources=[source,low]),
                        dict(name="10k",qty=4,sources=[source,low]),
                        dict(name="10k",qty=8,sources=[source,dict(low,qty=-1)]),
                        dict(name="10k",qty=8,sources=[dict(source,rootIndex=1)])]
        workspace.save(root,data)
        row = needs(root)[0]
        assert row["qty"]==3 and row["listedQty"]==2 and row["unlistedQty"]==1
        low_row = needs(root,"low")[0]
        assert low_row["listedQty"]==3 and low_row["unlistedQty"]==7
        assert [x["linkedQty"] for x in needs(root,"cart")]==[0,5,0,0,2]


def test_friend_credit_shortage_kit_and_undo():
    with TempData() as root:
        a = Api(root)
        b = project(a,4,copies=3)
        add(a,4)
        old = a.must(a.post("/api/boms/plan",b))
        receipt = dict(id="r1",state="completed",mode="share")
        entry = dict(batchId=old["batchId"],rootIndex=0,qty=2,
                     material=project_credit._identity(b["items"][0]["item"]))
        assert project_credit.record(root,receipt,deepcopy(entry))
        a.bad(a.post("/api/boms/action",dict(b,digest=old["digest"],action="partial")),"重新核料")
        row = needs(root)[0]
        assert (row["required"],row["friendQty"],row["allocated"],row["qty"])==(12,2,4,6)
        record = run(a,b,"partial")["record"]
        assert needs(root)[0]["qty"]==6 and needs(root)[0]["friendQty"]==0
        assert workspace.read(root)["projectCredits"]["r1"]["used"]==2
        a.must(a.post("/api/ledger/undo",{"id":record["id"]}))
        assert needs(root)[0]["friendQty"]==2 and table(a,R)["10k"]["qty"]=="4"
        add(a,2)
        assert assistant.check_bom(root,b["id"])["kits"]==2


def test_draft_save_is_atomic_and_cannot_create_duplicates():
    with TempData() as root:
        a = Api(root)
        draft = dict(draftId="ab"*16,name="试制",items=[dict(item=item("10k",2),selected={})])
        batch = a.must(a.post("/api/boms/plan",draft))["batchId"]
        a.bad(a.post("/api/boms/save",dict(draft,draftId="bad")),"标识无效")
        with patch.object(project_credit,"adopt_draft",side_effect=ValueError("模拟批次写入失败")):
            a.bad(a.post("/api/boms/save",draft),"模拟批次写入失败")
        assert not bom_lists._all_xlsx(root)
        pid = a.must(a.post("/api/boms/save",draft))["id"]
        assert assistant.check_bom(root,pid)["batchId"]==batch
        a.bad(a.post("/api/boms/save",draft),"已保存")
        assert len(bom_lists._all_xlsx(root))==1


def test_pure_friend_issue_can_be_reversed_locally():
    with TempData() as root:
        a = Api(root)
        b = project(a,5)
        batch = assistant.check_bom(root,b["id"])["batchId"]
        entry = dict(batchId=batch,rootIndex=0,qty=5,material=project_credit._identity(b["items"][0]["item"]))
        assert project_credit.record(root,dict(id="r2",state="completed",mode="share"),entry)
        ready = a.must(a.post("/api/boms/plan",b))
        assert not ready["lines"] and ready["kits"]==1 and not needs(root)
        record = run(a,b,"issue")["record"]
        assert record["details"][0]["kind"]=="friend" and not table(a,R)
        a.bad(a.post("/api/boms/action",dict(b,action="issue",digest=ready["digest"])),"重新核料")
        a.must(a.post("/api/ledger/undo",dict(id=record["id"])))
        restored = assistant.check_bom(root,b["id"])
        assert restored["batchId"]==batch and restored["lines"][0]["friendQty"]==5 and not table(a,R)


def test_friend_credit_on_pending_updates_project_list_without_mutating_task():
    with TempData() as root:
        a = Api(root)
        b = project(a,12)
        add(a,4)
        run(a,b,"partial")
        task = pending(root)
        entry = dict(batchId=task["batchId"],rootIndex=0,qty=2,
                     material=project_credit._identity(b["items"][0]["item"]))
        assert project_credit.record(root,dict(id="r3",state="completed",mode="share"),entry)
        listed = a.must(a.get("/api/boms"))["remaining"][task["remaining"]]
        assert listed["friendQty"]==2 and listed["outstanding"]==6
        assert needs(root)[0]["qty"]==6 and pending(root)==task


def test_cart_material_snapshot_must_match_even_on_same_row():
    with TempData() as root:
        a = Api(root)
        b = project(a,5)
        batch = assistant.check_bom(root,b["id"])["batchId"]
        source = dict(kind="bom",batchId=batch,rootIndex=0,qty=2,material='["10k","","0603","",""]')
        workspace.save(root,dict(cart=[dict(name="供应商选型",qty=2,sources=[source])]))
        assert needs(root)[0]["listedQty"]==2
        b["items"][0]["item"]["spec"]="1%"
        a.must(a.post("/api/boms/save",b))
        assert needs(root)[0]["listedQty"]==0


def test_excel_conflict_blocks_summary_and_issue_but_allows_release():
    with TempData() as root:
        a = Api(root)
        b = project(a,5)
        add(a,5)
        run(a,b,"reserve")
        path = bom_lists.get_list(root,b["id"])["_path"]
        wb = load_workbook(path)
        wb.active["E7"]=9
        wb.save(path)
        wb.close()
        a.bad(a.post("/api/boms/plan",b),"Excel")
        assert assistant.demands(root)["errors"]
        home = a.must(a.get("/api/projects/summary"))["items"][0]
        assert home["excelConflictCount"] and home["missing"] is None
        a.must(a.post("/api/boms/action",dict(b,action="release")))
        item = a.must(a.get("/api/boms/get?id="+b["id"]))["item"]
        a.must(a.post("/api/boms/save",dict(id=b["id"],revision=item["revision"],resolveExcel="sheet")))
        assert needs(root)[0]["qty"]==4
