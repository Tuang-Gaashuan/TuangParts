# -*- coding: utf-8 -*-
"""数据包（ZIP）：导出全部库存表 + 未分类 + manifest.json；导入走 Op（整包一条账本，可撤回）。

导入按快照合并：同身份以包内那一行为准（数量不翻倍，重复导入无变化），包里没有的本地元件不动。
"""
import io
import json
import os
import zipfile
from datetime import datetime

from openpyxl import load_workbook

from warehouse import tables
from warehouse.config import safe_filename
from warehouse.inventory import Op, OpError
from warehouse.tables import UNCAT
from warehouse.util import identity, now

EXPORT_SUBDIR = "exports"
MAX_BYTES = 200 * 1024 * 1024


def export_package(data_dir: str, out_dir: str = "") -> dict:
    tabs = tables.all_tables(data_dir, with_uncat=True)
    if not tabs:
        raise OpError("库存为空，没有可导出的数据")
    export_dir = out_dir.strip() or os.path.join(data_dir, EXPORT_SUBDIR)
    os.makedirs(export_dir, exist_ok=True)
    filename = f"parts-warehouse_导出_{datetime.now():%Y%m%d-%H%M%S}.zip"
    path = os.path.join(export_dir, filename)
    manifest = {"app": "TuangParts", "format": 5, "exported_at": now(),
                "tables": {s: len(r) for s, r in tabs.items()}}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for sub in tabs:
            p = tables.path(data_dir, sub)
            z.write(p, os.path.relpath(p, data_dir))
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return {"path": path, "filename": filename, "subcats": len(tabs), "items": sum(manifest["tables"].values())}


def import_package(data_dir: str, data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise OpError("数据包太大（超过 200MB）")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise OpError("不是有效的 ZIP 数据包") from e
    by_file = {safe_filename(s): s for s in tables.physical_subs()}
    by_file[UNCAT] = UNCAT
    op = Op(data_dir, "导入数据包", "", "pack")
    skipped, n = [], 0
    with z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if info.is_dir() or not name.lower().endswith(".xlsx") or "/backups/" in f"/{name}":
                continue
            sub = by_file.get(os.path.splitext(os.path.basename(name))[0])
            if not sub:
                skipped.append(name)
                continue
            wb = load_workbook(io.BytesIO(z.read(info)), read_only=True, data_only=True)
            try:
                pkg = tables.normalize(sub, wb.active.iter_rows(min_row=2, values_only=True))
            finally:
                wb.close()
            rows = op.rows(sub)
            for r in pkg:
                if sub != UNCAT:
                    r[tables.SUBCAT_COL] = sub
                i = op.find(sub, identity(r))
                if i >= 0:
                    rows[i] = r
                else:
                    rows.append(r)
                n += 1
    if not n:
        raise OpError("数据包里没有可识别的库存表" + (f"（跳过 {len(skipped)} 个未知文件）" if skipped else ""))
    rec = op.commit()
    return {"record": rec, "items": n, "skipped": skipped,
            "message": f"导入 {n} 条" + ("（与本地完全相同，没有变化）" if not rec else "，可在账本里撤回")}
