# -*- coding: utf-8 -*-
"""全项目共用的小工具：单元格规整、数量解析、元件身份、时间、备份打包。"""
import os
import re
import zipfile
from datetime import datetime


def cell(v) -> str:
    """Excel 单元格 → 规整字符串：None→""，10.0→"10"，其余 str().strip()。所有比较都走这里。"""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def parse_qty(v) -> int:
    """「10个」「1,000」「5.0」→ 整数；取不出数字为 0。"""
    m = re.match(r"\s*(\d+(?:\.\d+)?)", cell(v).replace(",", ""))
    return int(float(m.group(1))) if m else 0


def identity(row) -> tuple:
    """元件身份使用名称、品牌、封装和规格。有明确库位时追加第 5 项。"""
    base = tuple(cell(row[i]) if len(row) > i else "" for i in (0, 1, 2, 6))
    return base + ((cell(row[4]),) if len(row) > 4 and cell(row[4]) else ())


def units(value, label="数量"):
    text = cell(value).replace(",", "")
    if not re.fullmatch(r"[0-9]{1,9}(?:\.0+)?\s*(?:个|件|只|片|颗|pcs)?", text, re.I) or parse_qty(text) < 1:
        raise ValueError(f"{label}必须是大于 0 的整数")
    return parse_qty(text)


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def backup_zip(data_dir: str, tag: str, files: list) -> str:
    """把 data_dir 下的若干文件/目录打包到 data/backups/<tag>-<时间>.zip；没东西可打包返回 ""。"""
    paths = []
    for p in files:
        if os.path.isdir(p):
            paths += [os.path.join(r, f) for r, _d, fs in os.walk(p) for f in fs]
        elif os.path.isfile(p):
            paths.append(p)
    if not paths:
        return ""
    bk_dir = os.path.join(data_dir, "backups")
    os.makedirs(bk_dir, exist_ok=True)
    out = os.path.join(bk_dir, f"{tag}-{datetime.now():%Y%m%d-%H%M%S-%f}.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in paths:
            z.write(p, os.path.relpath(p, data_dir))
    return out
