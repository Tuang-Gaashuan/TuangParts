from flask import Blueprint
import uuid
from api import ctx, body, ok, arg
from warehouse import studio, workspace, transaction, tables, category_match, brands
from warehouse.inventory import Op
from warehouse.util import units

bp = Blueprint("studio",__name__)


@bp.get("/api/studio/status")
def status():
    base = studio.home(ctx())
    cap = studio.call(base,"get_capabilities")
    data = studio.call(base,"get_data_status")
    return ok(home=str(base),catalog=data["catalog"],live=cap.get("livePrices",False),
              projects=studio.call(base,"list_projects")["projects"])


@bp.get("/api/studio/search")
def search():
    return ok(parts=studio.search(studio.home(ctx()),arg("q")))


@bp.post("/api/studio/match")
def match():
    b=body()
    return ok(parts=studio.search(studio.home(ctx()),b.get("q"),b.get("need")))


@bp.post("/api/studio/review")
def review():
    from warehouse import deals
    c=ctx()
    snap=deals.snapshot(c.data_dir)
    coupons=deals.context(snap,deals.prefs(c.data_dir),[])
    return ok(**studio.review(studio.home(c),body(),pricing=(coupons,snap["stale"])))


@bp.post("/api/studio/stage")
def stage():
    return ok(**studio.transfer(studio.home(ctx()),body(),True))


@bp.post("/api/studio/read")
def read():
    c = ctx()
    req = body()
    project = str(req.get("id") or "")
    with transaction.local(c.data_dir):
        previous = workspace.read(c.data_dir).get("sheetChanges", {}).get(project)
    result = studio.transfer(studio.home(c), req)
    if result["project"] != project:
        raise ValueError("工作台返回的项目不符，请重新读取")
    if not result["items"]:
        raise ValueError("该项目尚无已应用的物料，请在 PartsStudio 确认方案后再读取")
    with transaction.local(c.data_dir):
        data = workspace.read(c.data_dir)
        changes = data.setdefault("sheetChanges", {})
        if changes.get(project) != previous:
            raise ValueError("收货清单已在其他窗口更新，请重新读取")
        changes[project] = uuid.uuid4().hex
        return _save_sheet(c, data, result)


def _save_sheet(c, data, result):
    receipts = data.setdefault("arrivals",{})
    expected = data.setdefault("expected",{})
    sheet = uuid.uuid4().hex
    result["sheet"] = sheet
    data.setdefault("sheets",{})[result["project"]]=dict(id=sheet,version=result["version"])
    for x in result["items"]:
        key = result["project"]+"-"+x["itemId"]
        if receipts.get(key,0) and (expected.get(key) or {}).get("code") not in (None, x["code"]):
            raise ValueError("已收货明细的商品编码已改变，请在工作台拆成两行并核对")
        x["receipt"] = key
        x["received"] = receipts.get(key,0)
        expected[key] = {f:x.get(f) for f in ("code","model","brand","package","category","description","actualQuantity")}
        expected[key]["sheet"] = sheet
        x.update(name=x.get("model") or x.get("code"),spec=x.get("description") or "")
    category_match.enrich(result["items"],c.data_dir)
    workspace.save(c.data_dir,data)
    return ok(**result)


@bp.post("/api/studio/receive")
def receive():
    c, req = ctx(), body()
    with transaction.local(c.data_dir):
        sheet = _sheet(workspace.read(c.data_dir), req)
    studio.validate_version(studio.home(c), str(req.get("project") or ""), sheet["version"])
    with transaction.local(c.data_dir):
        op = Op(c.data_dir, "入库", "PartsStudio 实收", "studio")
        data = op.aux()
        if _sheet(data, req) != sheet:
            raise ValueError("收货表已过期，请重新读取项目")
        return _receive(op, data, req, sheet)


def _sheet(data, req):
    req_id = str(req.get("request_id",""))
    if not req_id or req_id in data.setdefault("received_requests",{}):
        raise ValueError("缺少或重复的收货请求，请重新读取项目")
    project = str(req.get("project") or "")
    sheet = data.get("sheets",{}).get(project)
    if not sheet or sheet["id"]!=req.get("sheet"):
        raise ValueError("收货表已过期，请重新读取项目")
    return sheet


def _receive(op, data, req, sheet):
    arrivals = data.setdefault("arrivals", {})
    additions = {}
    req_id, project = str(req["request_id"]), str(req["project"])
    for line in req.get("items",[]):
        key = line["receipt"]
        rec = data.get("expected",{}).get(key)
        if not rec or key in additions or rec.get("sheet")!=sheet["id"] or line.get("received")!=arrivals.get(key,0):
            raise ValueError("请重新读取采购清单")
        n = units(line["qty"])
        if arrivals.get(key,0)+n > rec["actualQuantity"]:
            raise ValueError(f"「{rec['code']}」超过未收货数量，请核对")
        sub = line.get("sub") or rec["category"]
        if not tables.exists_sub(sub):
            sub = tables.UNCAT
        op.add(sub,dict(name=rec["model"] or rec["code"],qty=n,brand=rec["brand"],package=rec["package"],
                        location=line.get("location",""),spec=f"{rec['code']} {rec['description'] or ''}".strip(),
                        note="PartsStudio 实收"))
        additions[key] = n
        arrivals[key] = arrivals.get(key,0)+n
    if not additions:
        raise ValueError("请填写本次实收数量")
    data["received_requests"][req_id] = True
    del data["sheets"][project]
    data.setdefault("sheetChanges", {})[project] = uuid.uuid4().hex
    op.flags.update(arrivals=additions,linked=True)
    record = op.commit()
    brands.invalidate(ctx().data_dir)
    return ok(record=record)


@bp.get("/api/cart")
def get_cart():
    d = workspace.read(ctx().data_dir)
    return ok(items=d.get("cart",[]),version=d.get("cart_version",0))


@bp.post("/api/cart")
def cart():
    root = ctx().data_dir
    d, b = workspace.read(root),body()
    if b.get("version") != d.get("cart_version",0):
        raise ValueError("采购清单已更新，请刷新后再试")
    items = b.get("items") or []
    if not isinstance(items,list) or len(items)>5000:
        raise ValueError("采购清单格式或长度有误")
    d.update(cart=items,cart_version=d.get("cart_version",0)+1)
    workspace.save(root,d)
    return ok(version=d["cart_version"])
