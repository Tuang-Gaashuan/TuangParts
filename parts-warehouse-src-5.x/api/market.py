"""桌面本机优惠、领料建议与 Codex 连接。此蓝图不在公网好友服务注册。"""
from pathlib import Path
import os
import subprocess
from flask import Blueprint, g, request
from api import ctx, body, ok, fail
from warehouse import assistant_data, cart_snapshot, checkout, codex_link, deals, estimate, studio, transaction, settings

bp = Blueprint("market", __name__)


def _desktop():
    return request.environ.get("tuangparts.desktop") is True


def _display(cfg):
    return {k:cfg[k] for k in ("mode","desktop","muteUntil","watched")}


@bp.get("/api/market/preferences")
def options():
    return ok(prefs=_display(deals.prefs(ctx().data_dir)))


@bp.post("/api/market/preferences")
def save():
    return ok(prefs=_display(deals.save_pref(ctx().data_dir,body())))


@bp.post("/api/market/read")
def market():
    req=body()
    c=ctx()
    root=c.data_dir
    mode=req.get("refresh","cache")
    if mode not in ("auto","cache","force"):
        raise ValueError("刷新方式不正确")
    short=req.get("summary") is True
    cfg=deals.prefs(root)
    if short and cfg["mode"]=="off":
        return ok(prefs=_display(cfg),notice=None,relevant=0)
    snap=deals.snapshot(root,mode)
    with transaction.writer(root):
        needs=assistant_data.demands(root)
        dashboard={} if short else assistant_data.summary(root)
    cfg=deals.prefs(root)
    coupons=deals.context(snap,cfg,needs["items"])
    notice=deals.notification(root,coupons,snap) if short else None
    relevant=sum(x["eligible"] and (x["relevant"] or x["mark"]=="held") for x in coupons)
    if short:
        return ok(prefs=_display(cfg),notice=notice,relevant=relevant,stale=snap["stale"])
    if req.get("brief"):
        coupons=[x for x in coupons if x["eligible"] and (x["relevant"] or x["mark"]=="held")]
    return ok(prefs=_display(cfg),coupons=coupons,stale=snap["stale"],problem=snap["error"],now=snap["time"],
              fetchedAt=snap["fetchedAt"],needs=needs,summary=dashboard,center=deals.CENTER,relevant=relevant)


@bp.post("/api/market/estimate")
def preview():
    c=ctx()
    b=body()
    # 工作台快照独立于采购清单。每次只接收一个批次的行，按实购量与商品编码核对。
    batch=b.get("batch")
    if batch is not None:
        if not isinstance(batch,list) or not 1<=len(batch)<=100:
            raise ValueError("请按实际批次核对，每批最多 100 行")
        cart=[]
        for item in batch:
            if not isinstance(item,dict) or not isinstance(item.get("code"),str) or type(item.get("qty")) is not int:
                raise ValueError("工作台批次明细无效")
            cart.append(dict(code=item["code"],qty=item["qty"]))
    else:
        with transaction.writer(c.data_dir):
            from warehouse import workspace
            aux=workspace.read(c.data_dir)
            if aux.get("cart_version",0)!=b.get("version"):
                raise ValueError("采购清单已变化，请重新读取")
            cart=aux.get("cart",[])
            if not cart:
                raise ValueError("请先将需要的器件加入采购清单")
    snap=deals.snapshot(c.data_dir)
    coupons=deals.context(snap,deals.prefs(c.data_dir),[])
    q=estimate.from_studio(studio.home(c),cart,coupons,snap["stale"],
                           observed=b.get("observed",[]),drop=b.get("dropPercent",5))
    if batch is not None and (not q["complete"] or len(q["lines"])!=len(batch) or
                              any(x["actual"]!=x["requested"] for x in q["lines"])):
        raise ValueError("批次编码、数量或历史库存无法逐行核实，请回工作台重新核对")
    return ok(quote=q,fetchedAt=snap["fetchedAt"])


@bp.post("/api/market/parse")
def parse_sheet():
    if request.files:
        f=request.files.get("file")
        if not f:
            raise ValueError("请选择结算表")
        return ok(rows=checkout.parse_file(f.read(checkout.MAX_SIZE+1),f.filename or ""))
    return ok(rows=checkout.parse_text(body().get("text")))


@bp.post("/api/market/cart")
def read_cart():
    """从浏览器端只能提交手选文件。下载目录只允许本机桌面桥读取。"""
    if request.files:
        f = request.files.get("file")
        if not f or not (f.filename or "").lower().endswith(".json"):
            raise ValueError("请选择扩展保存的 cart-v1.json")
        snapshot = cart_snapshot.parse(f.read(cart_snapshot.MAX_BYTES + 1))
    elif _desktop():
        snapshot = cart_snapshot.latest()
    else:
        return fail("请在桌面端读取下载目录，或点「选择文件」打开 cart-v1.json")
    return ok(rows=snapshot["rows"], capturedAt=snapshot["capturedAt"],
              subtotalCents=snapshot["subtotalCents"])


@bp.post("/api/market/desktop")
def native():
    if not _desktop():
        return fail("请在 Windows 桌面端操作")
    c=ctx()
    b=body()
    action=b.get("action")
    if action == "cart":
        os.startfile(cart_snapshot.CART_URL)
        return ok()
    if action == "cart-extension":
        folder = Path(c.app_dir) / "cart-extension"
        if not (folder / "manifest.json").is_file():
            return fail("未找到扩展，请在完整安装包中查找 cart-extension 文件夹")
        os.startfile(folder)
        return ok()
    if action=="center":
        os.startfile(deals.CENTER)
        return ok()
    if action in ("tray","notify"):
        from warehouse.desktop_alert import deliver
        if action=="tray":
            if not deliver(hide=True):
                return fail("通知区域暂不可用，工作台仍然打开")
            return ok()
        message=str(b.get("message") or "")[:155]
        return ok(delivered=bool(message and deals.prefs(c.data_dir)["desktop"] and deliver(message)))
    if action=="studio":
        base=studio.home(c)
        try:
            res=subprocess.run([str(base/"runtime/node.exe"),str(base/"launcher.mjs"),"--no-browser"],cwd=base,
                               creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                               capture_output=True,timeout=35)
        except (OSError,subprocess.SubprocessError):
            return fail("PartsStudio 启动超时或程序不可用")
        if res.returncode:
            return fail("请检查 PartsStudio 安装目录以及工作台端口是否已被使用")
        return ok()
    if g.base_root != c.data_dir or Path(c.data_dir).resolve()!=Path(
            settings.resolve_data_dir(c.app_dir)).resolve():
        return fail("Codex 仅连接本机原仓库。请切回原仓库。")
    if action=="status":
        return ok(link=codex_link.status(c.app_dir))
    if action=="configure":
        return ok(link=codex_link.configure(c.app_dir,b.get("enabled") is True,
                       locations=b.get("locations") is True,friends=b.get("friends") is True))
    if action=="test":
        return ok(**codex_link.test(c.app_dir))
    if action=="ask":
        state=codex_link.status(c.app_dir)
        if not state["allowed"] or not state["configured"]:
            return fail("请先连接本机 Codex 接口")
        try:
            os.startfile(codex_link.link(b.get("kind")))
        except OSError:
            return fail("未找到 Codex 桌面入口，请复制问题后打开 Codex")
        return ok()
    return fail("未知的桌面操作")
