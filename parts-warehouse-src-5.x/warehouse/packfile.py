"""4.x/5.x 数据交换包。只迁移业务表，BOM 与库存始终分流。"""
import io
import json
import os
import zipfile
from datetime import datetime
from pathlib import Path
from hashlib import sha256

from openpyxl import load_workbook

from warehouse import tables, bom_lists
from warehouse.config import safe_filename
from warehouse.inventory import Op, OpError
from warehouse.tables import UNCAT
from warehouse.util import identity, now, backup_zip, cell, units

MAX_BYTES = 200 * 1024 * 1024


def export_package(data_dir, out_dir=""):
    tabs = tables.all_tables(data_dir, with_uncat=True)
    bom_lists.list_lists(data_dir)
    boms = bom_lists._all_xlsx(data_dir)
    if not tabs and not boms:
        raise OpError("库存与 BOM 清单均为空")
    export_dir = Path(out_dir.strip() or Path(data_dir) / "exports")
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / f"TuangParts_导出_{datetime.now():%Y%m%d-%H%M%S-%f}.zip"
    manifest = {"app": "TuangParts", "format": 5, "exported_at": now(),
                "tables": {s: len(r) for s, r in tabs.items()}, "bom_lists": len(boms)}
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:
        for sub in tabs:
            p = Path(tables.path(data_dir, sub))
            z.write(p, p.relative_to(data_dir).as_posix())
        for b in boms:
            z.write(b["_path"], bom_lists.DIR_NAME + "/" + Path(b["_path"]).name)
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return {"path": str(path), "filename": path.name, "subcats": len(tabs),
            "bom_lists": len(boms), "items": sum(manifest["tables"].values())}


def _inventory(sub, raw):
    wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    try:
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        head = [cell(v) for v in next(it, ())]
        if head[:9] != tables.HEADERS:
            raise OpError(f"「{sub}」表头与库存格式不符，已停止导入")
        for n, values in enumerate(it, 2):
            if not any(cell(x) for x in values):
                continue
            if not cell(values[0]):
                raise OpError(f"「{sub}」第 {n} 行没有型号")
            if sub != UNCAT or cell(values[3]):
                units(values[3], f"「{sub}」第 {n} 行数量")
            r = tables.normalize(sub, [values])[0]
            if sub != UNCAT:
                if r[5] and safe_filename(r[5]) != safe_filename(sub):
                    raise OpError(f"「{sub}」第 {n} 行分类不一致")
                r[tables.SUBCAT_COL] = sub
            yield r
    finally:
        wb.close()


def import_package(data_dir, data, preview=False, expected=""):
    if len(data) > MAX_BYTES:
        raise OpError("数据包超过 200 MB")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise OpError("不是有效的 ZIP 数据包") from e
    by_file = {safe_filename(s): s for s in tables.physical_subs() + [UNCAT]}
    op = Op(data_dir, "导入数据包", "", "pack")
    skipped, seen, changes, new_boms = [], set(), [], []
    existing = {x["id"] for x in bom_lists._all_xlsx(data_dir)}
    dup_boms = 0
    with z:
        if "tuangparts-restore.json" in z.namelist():
            raise OpError("这是本机还原点。请在原仓库的「数据管理 → 本机还原点」中使用")
        if sum(i.file_size for i in z.infolist()) > MAX_BYTES:
            raise OpError("解压后的数据包超过 200 MB")
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if info.is_dir() or name.rsplit("/",1)[-1] == "manifest.json":
                continue
            if not name.lower().endswith(".xlsx"):
                skipped.append(name)
                continue
            parts = name.split("/")
            if any(p.startswith(".") or p in ("", "backups", "撤回日志", "exports") for p in parts):
                skipped.append(name)
                continue
            if bom_lists.DIR_NAME in parts:
                raw = z.read(info)
                b = bom_lists._read_xlsx(io.BytesIO(raw))
                if not b or not b.get("items"):
                    raise OpError(f"无法识别清单 {name}，请检查文件")
                if b["id"] in existing:
                    dup_boms += 1
                    continue
                existing.add(b["id"])
                path = Path(bom_lists._path_for(data_dir, b))
                if path.exists() or path in op.files:
                    raise OpError(f"同名文件冲突 {name}")
                op.files[path] = raw
                new_boms.append({"name": b["name"], "id": b["id"], "hash": sha256(raw).hexdigest()})
                continue
            sub = by_file.get(Path(name).stem)
            if not sub:
                skipped.append(name)
                continue
            rows = op.rows(sub)
            pos = {identity(r): i for i, r in enumerate(rows)}
            if len(pos) != len(rows):
                raise OpError(f"「{sub}」本地有同库位重复料，请先核对合并")
            for r in _inventory(sub, z.read(info)):
                k = identity(r)
                if (sub, k) in seen:
                    raise OpError(f"「{sub} · {r[0]}」在包内同一库位重复，请先核对")
                seen.add((sub, k))
                i = pos.get(k)
                if i is None:
                    rows.append(r)
                else:
                    if r != rows[i]:
                        changes.append({"name": r[0], "sub": sub, "location": r[4],
                                        "before": rows[i][3], "after": r[3]})
                    rows[i] = r
    if not seen and not new_boms and not dup_boms:
        raise OpError(f"ZIP 内没有可识别的库存表或 BOM，跳过 {len(skipped)} 项")
    result = {"items": len(seen), "bom_lists": len(new_boms), "bom_lists_skipped": dup_boms,
              "skipped": skipped, "changes": changes, "preview": preview}
    result["digest"] = sha256(sha256(data).digest()+json.dumps(
        [op.old,sorted(existing),dup_boms],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    if preview:
        return result
    if expected and result["digest"] != expected:
        raise OpError("仓库内容已变动，请重新选择数据包并核对预览")
    backup = ""
    if changes:
        backup = backup_zip(data_dir, "before-import", [tables.path(data_dir, s) for s in op.tabs])
    if new_boms:
        op.flags.update(bom_added=new_boms, linked=True)
        op.reason = f"新增 {len(new_boms)} 份 BOM"
    rec = op.commit()
    msg = f"库存 {len(seen)} 行，新增 BOM {len(new_boms)} 份，已有 {dup_boms} 份"
    if skipped:
        msg += f"，跳过 {len(skipped)} 个未知文件"
    return dict(result, record=rec, backup=backup, message=msg + ("（没有变化）" if not rec else "，可整笔撤回"))
