# -*- coding: utf-8 -*-
"""入库页：解析（文本/Excel/淘宝订单 × 规则/AI）→ 预览 → 一次提交一条账本；以及单条 AI 补全。"""
from flask import Blueprint, request

from api import body, ctx, fail, ok
from warehouse import category_match, ai_fill, brands, inventory, llm, order_ai, parse

bp = Blueprint("intake", __name__)


@bp.post("/api/intake/parse")
def do_parse():
    """multipart（file）= Excel；JSON {source: text, text, mode: rules|ai} 或 {source: orders, orders: [...]}。
    统一返回 {items: [{name, brand, package, qty, spec, location, note, raw, sub}], dropped_nc, usage?}。"""
    c = ctx()
    def parsed(res):
        if res.get("items"):
            from warehouse import transaction
            with transaction.writer(c.data_dir):
                category_match.enrich(res["items"],c.data_dir)
        return ok(**res)
    if request.files:
        f = next(iter(request.files.values()))
        raw=f.read()
        filename=f.filename or ""
        if request.form.get("mode")=="sample":
            return ok(**parse.sample_columns(raw,filename))
        if request.form.get("mode")=="mapped":
            import json
            return parsed(parse.parse_columns(raw,filename,json.loads(request.form["mapping"])))
        return parsed(parse.parse_excel(raw,filename,c.ai if request.form.get("mode") == "ai" else None))
    b = body()
    if b.get("source") == "orders":
        orders = b.get("orders") or []
        kept = [o for o in orders if str(o.get("title") or "").strip()]
        items, notes, modes = [], set(), set()
        for i in range(0,len(kept),order_ai.MAX_ITEMS):
            batch = kept[i:i+order_ai.MAX_ITEMS]
            res = order_ai.classify(batch,c.ai if b.get("mode")=="ai" else None)
            items.extend(order_ai.to_intake(batch,res.get("results") or []))
            notes.add(res.get("note", ""))
            modes.add(res.get("source"))
        from warehouse.workspace import read
        receipts = read(c.data_dir).get("receipts", {})
        for it, o in zip(items,kept):
            if it["receipt_id"] in receipts:
                it.update(stock=False, reason="此订单行已入库", duplicate=True)
            elif o.get("status") not in ("已签收","交易成功","待评价"):
                it.update(stock=False, reason="请确认实际收货后再勾选")
        return parsed(dict(items=items, dropped_nc=0, mode="ai" if modes=={"ai"} else "rule",
                  note="，".join(x for x in notes if x)))
    text = str(b.get("text") or "")
    if not text.strip():
        return fail("内容为空")
    if b.get("source") == "ocr":
        from warehouse.ocr import parse_labels
        return parsed(dict(mode="rules", **parse_labels(text)))
    if b.get("mode") == "ai":
        if not c.ai:
            return fail(llm.NOT_CONFIGURED)
        return parsed(dict(mode="ai", **parse.parse_text_ai(text, c.ai)))
    return parsed(dict(mode="rules", **parse.parse_text_rules(text)))


@bp.post("/api/intake/commit")
def commit():
    b = body()
    c = ctx()
    if b.get("source") == "orders" and any(not x.get("receipt_id") for x in b.get("items",[])):
        return fail("订单缺少明细编号，请重新读取")
    if b.get("source") == "ocr":
        from warehouse.util import units
        for it in b.get("items") or []:
            units(it.get("qty"), "标签实收数量")
    rec = inventory.intake(c.data_dir, b.get("items") or [], b.get("reason") or "", b.get("source") or "text")
    brands.invalidate(c.data_dir)
    return ok(record=rec)


@bp.post("/api/ai/fill")
def fill():
    b = body()
    c = ctx()
    if not c.ai:
        return fail(llm.NOT_CONFIGURED)
    item = ai_fill.fill(c.ai, b.get("sub") or "", str(b.get("text") or ""))
    if not item:
        return fail("AI 没有返回可用字段")
    return ok(item=item)

@bp.post("/api/intake/ocr")
def recognize():
    from warehouse.ocr import recognize_layout
    files = request.files.getlist("file")
    if not files:
        return fail("请先选择标签图片")
    if len(files)>20:
        return fail("单次最多选择 20 张图片")
    total = 0
    results = []
    for f in files:
        data = f.read(12 * 1024 * 1024 + 1)
        if len(data) > 12 * 1024 * 1024:
            return fail("单张图片请小于 12 MB")
        total+=len(data)
        if total>48*1024*1024:
            return fail("每批总大小请小于 48 MB")
        try:
            with _ocr_lock:
                result = recognize_layout(data)
        except Exception as e:
            raise ValueError("图片无法识别，请检查格式或本地 OCR 组件") from e
        results.append({"file": f.filename, **result})
    return ok(results=results)

import threading
_ocr_lock = threading.Lock()

@bp.post("/api/intake/camera")
def camera():
    """仅显式点击拍照时打开所选摄像头，不保存原图。"""
    import base64
    import cv2
    idx=int(body().get("index",0))
    if not 0<=idx<=9:
        return fail("请填写 0 到 9 的摄像头序号")
    with _ocr_lock:
        cam=cv2.VideoCapture(idx)
        try:
            if not cam.isOpened():
                return fail("摄像头不可用，请检查权限、占用或序号，也可以上传图片")
            cam.set(cv2.CAP_PROP_FRAME_WIDTH,1920)
            cam.set(cv2.CAP_PROP_FRAME_HEIGHT,1080)
            for _ in range(4):
                valid,frame=cam.read()
            if not valid:
                return fail("无法读取画面，请重试")
            valid,out=cv2.imencode(".jpg",frame,[int(cv2.IMWRITE_JPEG_QUALITY),94])
            if not valid:
                return fail("相机图像格式异常")
            return ok(image=base64.b64encode(out).decode("ascii"))
        finally:
            cam.release()
