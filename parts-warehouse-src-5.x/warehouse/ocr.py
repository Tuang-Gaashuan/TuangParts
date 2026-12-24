# -*- coding: utf-8 -*-
"""元器件仓库 — 图片文字识别 (OCR)。

基于 RapidOCR (PP-OCRv6) 本地离线识别, 免费无联网。
识别图片中的元器件文字 (料袋标签 / 元器件照片 / BOM 截图),
输出文本行供 AI 解析录入。
"""

import os
import re
import sys
from statistics import median



_ocr = None


def get_ocr():
    """RapidOCR 单例 (模型只加载一次)。"""
    global _ocr
    if _ocr is None:
        # PyInstaller frozen: onnxruntime 的 DLL 走默认搜索路径找不到
        # _MEIPASS/onnxruntime/capi, 必须先 add_dll_directory (否则 DLL 初始化失败)
        if getattr(sys, "frozen", False):
            for sub in ("onnxruntime", "onnxruntime/capi"):
                d = os.path.join(sys._MEIPASS, sub)
                if os.path.isdir(d):
                    try:
                        os.add_dll_directory(d)
                    except Exception:
                        pass
        from rapidocr import RapidOCR
        _ocr = RapidOCR()
    return _ocr


def recognize(image_bytes: bytes) -> list:
    """保留原始文本块接口，供诊断使用。"""
    out = get_ocr()(image_bytes)
    return list(out.txts or [])


_UNIT = r"(?:个|件|片|只|颗|盘|包|pcs?)"
_COUNT = re.compile(
    rf"(?<![A-Za-z0-9.,+-])(?:(?:qty|数量|[x×*])\s*[:：]?\s*(\d+)(?:\s*{_UNIT})?|(\d+)\s*{_UNIT})"
    r"(?=[x×*]\s*\d|[^A-Za-z0-9.]|$)", re.I)


def _has_part(text):
    from warehouse.rules import CAP_RE, IND_RE, RES_RE
    return bool(CAP_RE.search(text) or IND_RE.search(text)
                or any(m[2] or m[4] for m in RES_RE.finditer(text))
                or re.search(r"\b[A-Za-z]{2,}\d{2,}[A-Za-z0-9-]*\b", text))


def _lines(texts, boxes):
    # RapidOCR 的一个框可能只是封装或数量，先按文字中心与行高分组再从左到右排序。
    if boxes is None or len(boxes) != len(texts):
        return [t.strip() for t in texts if t.strip()]
    blocks = []
    for text, box in zip(texts, boxes):
        if not text.strip():
            continue
        left = min(float(p[0]) for p in box)
        ys = [float(p[1]) for p in box]
        blocks.append((sum(ys) / len(ys), left, max(max(ys) - min(ys), 1), text.strip()))
    rows = []
    for y, left, height, text in sorted(blocks):
        if not rows or y - median(b[1] for b in rows[-1]) > 0.55 * min(
                height, median(b[2] for b in rows[-1])):
            rows.append([])
        rows[-1].append((left, y, height, text))
    return [" ".join(b[3] for b in sorted(row)) for row in rows]


def recognize_layout(image_bytes: bytes) -> dict:
    result = get_ocr()(image_bytes)
    lines = _lines(list(result.txts or []), getattr(result, "boxes", None))
    # 一袋物料常把名称、封装、数量分开打印。多条带数量的行优先按清单处理。
    counted = [line for line in lines if _COUNT.search(line)]
    single = len(lines) <= 1 or (len(counted) == 1 and sum(map(_has_part, lines)) <= 1)
    return dict(lines=lines, layout="single" if single else "rows",
                text=(" " if single else "\n").join(lines))


def parse_labels(text):
    """保留每行原文。多个数量或无明确数量时不猜测入库件数。"""
    from warehouse.parse import parse_text_rules
    items, dropped = [], 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        counts = [m[1] or m[2] for m in _COUNT.finditer(line)]
        # 数量可能夹在型号和封装之间，先提取，避免规则解析把它当作规格。
        desc = _COUNT.sub(" ", line).strip() if counts else line
        result = parse_text_rules(desc or line)
        dropped += result["dropped_nc"]
        for it in result["items"]:
            it["raw"] = line
            multiple = len(counts) > 1 or bool(counts and desc and not it["inferred_qty"])
            if len(counts) == 1 and len(counts[0]) <= 9 and int(counts[0]) > 0 and not multiple and desc:
                it.update(qty=counts[0], inferred_qty=False)
            else:
                reason = "同一行有多个数量" if multiple else "数量不明确"
                it.update(qty="", inferred_qty=True, needsQtyReview=True, qtyReviewReason=reason)
            items.append(it)
    return dict(items=items, dropped_nc=dropped)


