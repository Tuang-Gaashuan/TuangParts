from flask import Blueprint, request
from pathlib import Path
from types import SimpleNamespace
import uuid
from api import ctx, body, ok, arg
from warehouse import studio, studio_install, workspace, transaction, tables, category_match, brands, settings
from warehouse.inventory import Op
from warehouse.util import units

bp = Blueprint("studio",__name__)


@bp.get("/api/studio/discover")
def discover():
    return ok(**studio_install.discover(ctx()))


def _status(base):
    base = Path(base)
    cap = studio.call(base,"get_capabilities")
    data = studio.call(base,"get_data_status")
    release = studio.release_info(base)
    revision = data["catalog"].get("catalogRevision")
    mismatch = not studio_install.catalog_matches(release, revision)
    return dict(home=str(base),catalog=data["catalog"],live=data.get("livePrices",False),
              supportsLive=cap.get("livePrices",False), dataDir=str(studio_install.data_dir(base)),
              release=release, catalogMismatch=mismatch, connection=studio.identity(base),
              lastQuote=(data.get("brandCoverage") or {}).get("latestQuoteAt"),
              projects=studio.call(base,"list_projects")["projects"])


@bp.get("/api/studio/status")
def status():
    return ok(**_status(studio.home(ctx())))


@bp.post("/api/studio/connect")
def connect():
    """先通过随包 CLI 连接，成功后再切换。启动过程不占用库存写锁。"""
    if request.environ.get("tuangparts.desktop") is not True:
        raise ValueError("请在桌面版选择本机 PartsStudio 安装目录")
    c = ctx()
    path = body().get("path")
    if not isinstance(path, str):
        raise ValueError("请选择 PartsStudio 目录，或使用自动发现")
    path = path.strip()
    target = SimpleNamespace(app_dir=c.app_dir, settings={"studio_dir":path})
    base = studio.home(target)
    result = _status(base)
    with transaction.WRITE_LOCK:
        if (settings.load_settings(c.app_dir).get("studio_dir") != c.settings.get("studio_dir")
                or studio.home(target) != base):
            raise ValueError("工作台目录已变化，请重新选择")
        settings.save_settings(c.app_dir, {"studio_dir":str(base) if path else ""})
    return ok(**result)


@bp.get("/api/studio/search")
def search():
    return ok(parts=studio.search(studio.home(ctx()),arg("q")))


@bp.post("/api/studio/match")
def match():
    from warehouse import workflow_matching
    c, b = ctx(), body()
    return ok(parts=workflow_matching.match_cached(c.data_dir, studio.home(c), b.get("q"), b.get("need")))


@bp.post("/api/studio/review")
def review():
    from warehouse import deals
    c=ctx()
    snap=deals.snapshot(c.data_dir)
    coupons=deals.context(snap,deals.prefs(c.data_dir),[])
    return ok(**studio.review(studio.home(c),body(),pricing=(coupons,snap["stale"])))


@bp.post("/api/studio/stage")
def stage():
    from warehouse import deals
    c = ctx()
    req = body()
    if req.get("autoTopup") is True:
        snap = deals.snapshot(c.data_dir)
        coupons = deals.context(snap, deals.prefs(c.data_dir), [])
        held_ids = list(dict.fromkeys(
            str(x["id"]).strip()
            for x in coupons
            if x.get("eligible") and not x.get("blocked") and x.get("mark") == "held" and x.get("id")
        ))
        res = studio.transfer(studio.home(c), req, True, coupon_ids=held_ids, auto_topup=True)
        if not held_ids and not res.get("topupNote"):
            res["topupNote"] = "本机暂无有效已领券，已按原清单生成方案"
        return ok(**res)
    return ok(**studio.transfer(studio.home(c), req, True))


@bp.post("/api/studio/read")
def read():
    c = ctx()
    req = body()
    project = str(req.get("id") or "")
    with transaction.local(c.data_dir):
        previous = workspace.read(c.data_dir).get("sheetChanges", {}).get(project)
    base = studio.home(c)
    identity = studio.identity(base)
    if req.get("connection", identity) != identity:
        raise ValueError("工作台已切换，请刷新项目")
    result = studio.transfer(base, req)
    if result["project"] != project:
        raise ValueError("工作台返回的项目不符，请重新读取")
    if not result["items"]:
        raise ValueError("该项目尚无已应用的物料，请在 PartsStudio 确认方案后再读取")
    with transaction.local(c.data_dir):
        if studio.identity(studio.home(ctx())) != identity:
            raise ValueError("工作台已切换，请重新读取项目")
        data = workspace.read(c.data_dir)
        changes = data.setdefault("sheetChanges", {})
        if changes.get(project) != previous:
            raise ValueError("收货清单已在其他窗口更新，请重新读取")
        changes[project] = uuid.uuid4().hex
        return _save_sheet(c, data, result, identity)


def _save_sheet(c, data, result, identity):
    receipts = data.setdefault("arrivals",{})
    expected = data.setdefault("expected",{})
    sheet = uuid.uuid4().hex
    result["sheet"] = sheet
    data.setdefault("sheets",{})[result["project"]]=dict(id=sheet,version=result["version"],connection=identity)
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
    base = studio.home(c)
    if sheet.get("connection") != studio.identity(base):
        raise ValueError("工作台已切换，收货表已过期，请重新读取项目")
    studio.validate_version(base, str(req.get("project") or ""), sheet["version"])
    with transaction.local(c.data_dir):
        op = Op(c.data_dir, "入库", "PartsStudio 实收", "studio")
        data = op.aux()
        if _sheet(data, req) != sheet or sheet["connection"] != studio.identity(studio.home(ctx())):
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
    return ok(items=workspace.cart_rows(d),version=d.get("cart_version",0))


@bp.post("/api/cart")
def cart():
    root = ctx().data_dir
    d, b = workspace.read(root),body()
    if b.get("version") != d.get("cart_version",0):
        raise ValueError("采购清单已更新，请刷新后再试")
    items = b.get("items") or []
    if not isinstance(items,list) or len(items)>5000 or not all(isinstance(item,dict) for item in items):
        raise ValueError("采购清单格式或长度有误")
    d.update(cart=workspace.cart_rows({"cart":items}),cart_version=d.get("cart_version",0)+1)
    workspace.save(root,d)
    return ok(version=d["cart_version"])
