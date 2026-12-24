"""桌面本机优惠、领料建议与 Codex 连接。此蓝图不在公网好友服务注册。"""
from pathlib import Path
import os
from flask import Blueprint, g, request
from api import ctx, body, ok, fail
from warehouse import assistant_data, cart_snapshot, checkout, codex_link, coupon_wallet, deals, estimate, studio, transaction, settings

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
            cart=workspace.cart_rows(aux)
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


@bp.post("/api/market/batch")
@bp.post("/api/market/batch/export")
def priced_batch():
    from warehouse import priced_batch
    return ok(**priced_batch.run(ctx().data_dir, lambda: studio.home(ctx()), body(),
                                 export=request.path.endswith("/export")))


@bp.post("/api/market/batch/export-excluded")
def export_excluded_batch():
    from warehouse import priced_batch
    return ok(**priced_batch.run(ctx().data_dir, lambda: studio.home(ctx()), body(), export_excluded=True))


@bp.post("/api/market/sheets")
@bp.post("/api/market/sheets/export")
def review_sheets():
    """按原文件分表复核。只在明确导出时保存所选批次的两列数量表。"""
    from warehouse import purchase_sheet, sheet_batch
    files = request.files.getlist("file")
    if len(files) != 1 or not files[0].filename:
        raise ValueError("请选择一份采购明细 CSV 或 XLSX")
    f = files[0]
    if any(len(values) != 1 for _, values in request.form.lists()):
        raise ValueError("每次只能核对一套用券选择")
    return ok(**sheet_batch.run(ctx().data_dir, f.read(purchase_sheet.MAX_BYTES + 1), f.filename,
                                request.form.to_dict(), export=request.path.endswith("/export")))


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


@bp.post("/api/market/wallet")
def read_wallet():
    root = ctx().data_dir
    if request.files:
        f = request.files.get("file")
        if not f or not (f.filename or "").lower().endswith((".json",".csv")):
            raise ValueError("请选择扩展保存的 coupons-v1.json 或券包 CSV")
        if (f.filename or "").lower().endswith(".csv"):
            from warehouse import wallet_archive
            data = wallet_archive.parse(f.read(wallet_archive.MAX_BYTES + 1))
        else:
            data = coupon_wallet.parse(f.read(coupon_wallet.MAX_BYTES + 1))
    elif "text" in body():
        data = coupon_wallet.pasted(root, body()["text"])
    elif _desktop():
        data = coupon_wallet.latest(body().get("after", 0))
    else:
        return fail("请选择券面 JSON、券包 CSV 或粘贴单张券面")
    return ok(**coupon_wallet.preview(root, data))


@bp.post("/api/market/wallet/apply")
def apply_wallet():
    return ok(count=coupon_wallet.apply(ctx().data_dir, body()))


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
    if action == "wallet":
        os.startfile(coupon_wallet.WALLET)
        return ok()
    if action in ("wallet-state", "wallet-connect", "wallet-forget", "wallet-automatic", "wallet-auto",
                  "wallet-progress", "wallet-stop"):
        from warehouse import mall_window
        if action == "wallet-progress":
            return ok(**mall_window.progress(c.data_dir))
        if action == "wallet-stop":
            return ok(stopped=mall_window.stop(c.data_dir))
        if action == "wallet-automatic":
            mall_window.set_automatic(c.data_dir, b.get("automatic"))
        elif action == "wallet-forget":
            mall_window.forget(c.data_dir)
        if action in ("wallet-state", "wallet-automatic", "wallet-forget"):
            return ok(remembered=mall_window.remembered(c.data_dir), automatic=mall_window.automatic(c.data_dir))
        # 登录过程不持有仓库写锁。扫描只生成预览，确认后再校验并写入。
        result = (mall_window.check(c.data_dir) if action == "wallet-auto" else
                  mall_window.connect(c.data_dir, b.get("remember", False), b.get("automatic", False)))
        if result is None:
            return ok(cancelled=True)
        if result.get("loginRequired"):
            return ok(loginRequired=True)
        scan = result.get("scan")
        if deals.snapshot(c.data_dir)["stale"]:
            deals.snapshot(c.data_dir, "force")
        plan = (dict(empty=True) if result.get("empty") else
                coupon_wallet.preview(c.data_dir, result.get("snapshot", result)))
        if scan and not scan.get("partial") and not scan.get("skipped") and not plan.get("unmatched"):
            missing = coupon_wallet.missing_held(c.data_dir, plan.get("rows", []))
            if missing:
                scan = dict(scan, missing=missing)
        return ok(**plan, scan=scan)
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
    if action in ("studio", "studio-window"):
        base=studio.home(c)
        if action == "studio-window":
            if studio.release_info(base)["kind"] != "desktop" or not (base/"PartsStudio.exe").is_file():
                return fail("请从便携版原目录打开工作台")
            os.startfile(str(base/"PartsStudio.exe"))
        else:
            studio.start(base)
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
