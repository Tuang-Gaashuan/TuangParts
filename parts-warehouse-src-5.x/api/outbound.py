# -*- coding: utf-8 -*-
"""BOM 项目、预留、出库、待补领与进度查询。"""
from pathlib import Path
from uuid import uuid4

from flask import Blueprint

from api import arg, body, ctx, fail, ok
from warehouse import bom_lists, withdraw_match, workspace, planning, project_credit, project_progress, transaction
from warehouse.inventory import OpError
from warehouse.util import units

bp = Blueprint("outbound", __name__)


def _match(items: list, data_dir: str) -> dict:
    results = withdraw_match.match_items(items, data_dir)
    return {"results": results, "matched": sum(1 for r in results if r.get("candidates")), "total": len(results)}


@bp.post("/api/outbound/match")
def match():
    return ok(**_match(body().get("items") or [], ctx().data_dir))


@bp.get("/api/boms")
def boms():
    d = ctx().data_dir
    data = workspace.read(d)
    items = bom_lists.list_lists(d)
    remaining = {}
    for ref, task in data.get("remaining",{}).items():
        rows = [dict(item=r["item"],unit=units(r["item"]["qty"])) for r in task["items"]]
        project_credit.apply_credits(d,{"remaining":ref},rows,1,data=data)
        remaining[ref] = dict(task,friendQty=sum(r["friendQty"] for r in rows),
                              outstanding=sum(r["unit"]-r["friendQty"] for r in rows))
    for row in items:
        hold = data.get("holds",{}).get(row["id"])
        row["held"] = sum(l["qty"] for l in hold["lines"]) if hold else 0
        row["copies"] = hold["copies"] if hold else row.get("copies",1)
        row["batchId"] = project_credit.batch_id(data, row)
    return ok(items=items, remaining=remaining)


@bp.get("/api/boms/get")
def bom_get():
    item = bom_lists.get_list(ctx().data_dir, arg("id"))
    if not item:
        return fail("清单不存在")
    item["revision"]=bom_lists.revision(item)
    item.pop("_path", None)
    hold = workspace.read(ctx().data_dir).get("holds",{}).get(item["id"])
    return ok(item=item, hold=hold)


@bp.post("/api/boms/save")
def bom_save():
    root, b = ctx().data_dir, body()
    if b.get("resolveExcel") in ("sheet","saved"):
        saved = bom_lists.resolve_excel(root,b)
    elif b.get("remaining"):
        raise ValueError("补领任务只能更换库存选择，不能覆盖原项目")
    elif not b.get("id") and b.get("draftId"):
        if not project_credit.batch_id(workspace.read(root),b):
            raise ValueError("临时需求标识无效，请重新打开")
        # Excel 与临时批次关联必须一起保存，异常中断也不能遗留第二份项目。
        payload = dict(b,id=uuid4().hex,name=str(b.get("name") or "").strip()[:120])
        target = bom_lists._path_for(root,payload)
        with transaction.protect(root,[target,Path(root)/transaction.STATE]):
            saved = bom_lists.save_list(root,payload)
            project_credit.adopt_draft(root,b,saved["id"])
    else:
        saved = bom_lists.save_list(root,b)
    return ok(id=saved["id"],revision=bom_lists.revision(saved))


@bp.post("/api/boms/delete")
def bom_delete():
    if not bom_lists.delete_list(ctx().data_dir, body().get("id", ""),body().get("revision","")):
        return fail("删除失败：清单不存在或文件被占用")
    return ok()


@bp.post("/api/boms/prepare")
def bom_prepare():
    """旧接口保留放大后的 item.qty 和 saved_selected，套数和匹配使用实际核料口径。"""
    b, root = body(), ctx().data_dir
    data = workspace.read(root)
    item, saved = project_progress.choose(root,data,b.get("id"),b.get("copies"),b.get("remaining"))
    res = planning.plan(root,item,saved=saved,data=data)
    for r, entry in zip(res["results"], item["items"]):
        r["item"] = dict(r["item"],qty=str(r["need"]))
        if entry.get("selected"):
            r["saved_selected"] = entry["selected"]
    return ok(name=item["name"], matched=sum(bool(r["candidates"]) for r in res["results"]),
              total=len(res["results"]), simulation=bool(item.get("simulation")), **res)

@bp.post("/api/boms/plan")
def plan():
    return ok(**planning.plan(ctx().data_dir,body()))


@bp.post("/api/boms/action")
def apply():
    return ok(**planning.apply(ctx().data_dir,body()))


@bp.get("/api/projects/summary")
def summary():
    d = ctx().data_dir
    data = workspace.read(d)
    rows = []
    for b, saved in project_progress.current(d,data):
        result = {k:b[k] for k in ("name","id","projectId","batchId","remaining","copies","held")}
        result.update(count=len(b["items"]), excelConflictCount=len((saved or {}).get("excelConflicts",[])))
        try:
            r = planning.plan(d,b,saved=saved,data=data)
            result.update(missing=r["missing_rows"], shortage=r["shortage"], kits=r["kits"])
        except (OpError, ValueError):
            result.update(missing=None,shortage=None,kits=0)
        rows.append(result)
        if len(rows)>=6:
            break
    return ok(items=rows)
