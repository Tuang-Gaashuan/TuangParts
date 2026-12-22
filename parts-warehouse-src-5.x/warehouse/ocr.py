# -*- coding: utf-8 -*-
"""元器件仓库 — 图片文字识别 (OCR)。

基于 RapidOCR (PP-OCRv6) 本地离线识别, 免费无联网。
识别图片中的元器件文字 (料袋标签 / 元器件照片 / BOM 截图),
输出文本行供 AI 解析录入。
"""

import os
import sys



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
    """识别图片, 返回文本行列表。失败抛异常。"""
    out = get_ocr()(image_bytes)
    return list(out.txts or [])
