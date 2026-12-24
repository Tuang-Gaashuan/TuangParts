"""独立工作流蓝图：统一承载 BOM 寻优、文件直传、待收货单与多批暂存路由。

保持既有 URL 路径完全不变，避免前端或外部调用方改动。
"""
from flask import Blueprint, request

from api import body, ctx, ok
from warehouse import bom_workflow, cli_advisor, studio, transaction, workflow_matching, workflow_quotes
from warehouse.workflow_ports import PartsStudioProvider, SCHEMA_VERSION, TuangPartsHost

bp = Blueprint("workflow", __name__)


def _provider() -> PartsStudioProvider:
    return PartsStudioProvider(studio.home(ctx()))


def _host() -> TuangPartsHost:
    return TuangPartsHost(ctx().data_dir)


@bp.get("/api/workflow/capabilities")
def capabilities():
    try:
        cap = _provider().capabilities()
    except Exception as exc:  # noqa: BLE001
        cap = {
            "provider": "partsstudio",
            "connected": False,
            "identity": "",
            "liveQuote": False,
            "multiBatchStage": False,
            "error": str(exc)[:160],
        }
    return ok(schema=SCHEMA_VERSION, engine="BOMWorkflow", quoteBatchSize=workflow_quotes.BATCH,
              quoteCacheSeconds=workflow_quotes.TTL, modelLookup=cap["connected"], **cap)


@bp.get("/api/workflow/clis")
def list_clis():
    return ok(schema=SCHEMA_VERSION, clis=cli_advisor.detect_clis(ctx().settings))


@bp.post("/api/workflow/cli-review")
def cli_review():
    payload = body()
    c = ctx()
    root = c.data_dir
    host = _host()
    with transaction.local(root):
        from warehouse import workspace
        aux = workspace.read(root)
        version = aux.get("cart_version", 0)
        cart = host.read_cart(version)
    base = studio.home(c)
    review = cli_advisor.run_cli_review(
        root, base, cart,
        cart_version=version,
        cli=str(payload.get("cli") or ""),
        model=str(payload.get("model") or ""),
        focus=str(payload.get("focus") or ""),
        include_student=payload.get("includeStudent") is True,
        include_newcomer=payload.get("includeNewcomer") is True,
        settings=c.settings,
    )
    return ok(schema=SCHEMA_VERSION, review=review)


@bp.post("/api/workflow/cli-verify-code")
def cli_verify_code():
    payload = body()
    qty = payload.get("qty", 1)
    if qty is None:
        qty = 1
    ver = cli_advisor.verify_suggested_code(
        ctx().data_dir,
        studio.home(ctx()),
        str(payload.get("code") or ""),
        qty,
        str(payload.get("suggestedModel") or ""),
        force_live=payload.get("forceLive") is True,
    )
    return ok(schema=SCHEMA_VERSION, verification=ver)


@bp.post("/api/market/workflow/lookup")
def lookup_model():
    return ok(schema=SCHEMA_VERSION, **workflow_matching.lookup(ctx().data_dir, _provider(), body()))


@bp.post("/api/market/workflow/quotes")
def quote_batch():
    return ok(schema=SCHEMA_VERSION, **workflow_quotes.batch(ctx().data_dir, _provider(), body()))


@bp.post("/api/market/workflow")
@bp.post("/api/market/workflow/export")
def bom_workflow_api():
    return ok(**bom_workflow.run_workflow(
        ctx().data_dir,
        lambda: studio.home(ctx()),
        body(),
        export=request.path.endswith("/export"),
    ))


@bp.post("/api/market/workflow/file")
@bp.post("/api/market/workflow/file/export")
def bom_workflow_file_api():
    files = request.files.getlist("file")
    if len(files) != 1 or not files[0].filename:
        raise ValueError("请选择一份 BOM 文件（CSV/TSV/XLSX/XLSM）")
    f = files[0]
    raw = f.read(bom_workflow.MAX_BOM_BYTES + 1)
    return ok(**bom_workflow.run_workflow_from_file(
        ctx().data_dir,
        lambda: studio.home(ctx()),
        raw,
        f.filename,
        request.form.to_dict(),
        export=request.path.endswith("/export"),
    ))


@bp.post("/api/studio/stage-batches")
def stage_batches():
    return ok(**_provider().stage_batches(body()))


@bp.get("/api/purchase/orders")
def list_workflow_orders():
    state = _host().load_orders()
    req = (request.args.get("request_id") or "").strip()
    status = {"recorded": req in state["received_requests"]} if req else {}
    return ok(schema=SCHEMA_VERSION, orders=state["orders"], **status)


@bp.post("/api/purchase/orders/save")
def save_workflow_order():
    return ok(schema=SCHEMA_VERSION, **bom_workflow.save_receipt_order(_host().root, body()))


@bp.post("/api/purchase/orders/receive")
def receive_workflow_order():
    return ok(schema=SCHEMA_VERSION, **bom_workflow.receive_order(_host().root, body()))


@bp.post("/api/purchase/orders/delete")
def delete_workflow_order():
    return ok(schema=SCHEMA_VERSION, **bom_workflow.delete_receipt_order(
        _host().root, str(body().get("order_id") or "")
    ))
