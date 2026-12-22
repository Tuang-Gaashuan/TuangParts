# -*- coding: utf-8 -*-
"""BOM清单 Excel 持久化。

每个已确认的 BOM 清单独立保存为 data/BOM清单/<名称>--<标识>.xlsx。
Excel 既供用户查看，也保存仓库匹配绑定所需的 JSON 原始字段。
"""
from __future__ import annotations

import json
import os
import re
import uuid
import hashlib
import zipfile
from datetime import datetime

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from warehouse.util import cell, units

DIR_NAME = "BOM清单"
LEGACY_NAME = "bom_lists.json"
SHEET_NAME = "BOM清单"
HEADERS = [
    "序号", "需求名称/型号", "品牌", "封装", "单板用量", "规格参数",
    "器件分类", "仓库子分类", "仓库行号", "仓库型号", "仓库品牌",
    "仓库封装", "当前库存", "仓库规格", "匹配状态", "来源图片/行", "item_json", "selected_json",
]
REQUEST_FIELDS = ("name", "brand", "package", "qty", "spec", "cat_key")
MATCH_FIELDS = ("selected.subcat", "selected.row", "snapshot.name", "snapshot.brand",
                "snapshot.package", "snapshot.qty", "snapshot.spec")
INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _dir(data_dir: str) -> str:
    return os.path.join(data_dir, DIR_NAME)


def _legacy_path(data_dir: str) -> str:
    return os.path.join(data_dir, LEGACY_NAME)


def _clean_filename(value: str) -> str:
    value = INVALID_FILENAME_RE.sub("_", str(value or "").strip())
    value = value.rstrip(" .")[:100]
    return value or "未命名BOM"


def _json_cell(value) -> str:
    return json.dumps(value or {}, ensure_ascii=False, separators=(",", ":"))


def _json_value(value, default):
    if not isinstance(value, str):
        return value if isinstance(value, type(default)) else default
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, type(default)) else default
    except (TypeError, ValueError):
        return default


def _meta(ws) -> dict:
    return {
        "id": str(ws["B4"].value or ""),
        "name": str(ws["B1"].value or ""),
        "source": str(ws["B2"].value or ""),
        "created_at": str(ws["B3"].value or ""),
        "updated_at": str(ws["B5"].value or ""),
        "copies": units(ws["E1"].value or 1,"计划套数") if ws["D1"].value=="计划套数" else 1,
    }


def _path_for(data_dir: str, item: dict) -> str:
    base = _clean_filename(item["name"])[:65]
    marker = hashlib.sha256(str(item["id"]).encode()).hexdigest()[:16]
    return os.path.join(_dir(data_dir), f"{base}--{marker}.xlsx")


def _visible(entry):
    req, selected = entry.get("item") or {}, entry.get("selected") or {}
    snapshot = selected.get("snapshot") or {}
    return [req.get(k, "") for k in REQUEST_FIELDS] + [
        selected.get("subcat", ""), selected.get("row", ""),
        *(snapshot.get(k, "") for k in ("name", "brand", "package", "qty", "spec")),
    ]


def _status(selected):
    if selected.get("supplements"):
        return f"已确认替代 · {len(selected['supplements'])} 项"
    if selected.get("approved"):
        return "已确认替代"
    return "已匹配" if selected.get("subcat") else "未匹配/待补料"


def _item_column(ws):
    # 新格式有匹配状态列，旧格式的 JSON 在 P/Q。表右边增列不应改变判断。
    if ws["P6"].value == "item_json":
        return 16
    return 17 if ws["Q6"].value == "item_json" or (ws.max_column or 0) >= 18 else 16


def _read_xlsx(path) -> dict | None:
    wb = None
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb[SHEET_NAME] if SHEET_NAME in wb.sheetnames else wb.active
        meta = _meta(ws)
        if not meta["id"] or not meta["name"]:
            return None
        rows, conflicts = [], []
        col = _item_column(ws)
        for row, values in enumerate(ws.iter_rows(min_row=7, values_only=True), 7):
            if not any(v not in (None, "") for v in values):
                continue
            values = values + (None,) * max(0, col + 1 - len(values))
            item_cell, selected_cell = values[col - 1:col + 1]
            item = _json_value(item_cell, {})
            selected = _json_value(selected_cell, {})
            has_selected_json = isinstance(selected_cell, str) and selected_cell.strip().startswith("{")
            if not item:
                item = dict(zip(REQUEST_FIELDS, map(cell, values[1:7])))
            if not selected and not has_selected_json and values[7]:
                selected = {
                    "subcat": values[7] or "", "row": values[8] or -1,
                    "snapshot": {"name": values[9] or "", "brand": values[10] or "",
                                 "package": values[11] or "", "spec": values[13] or ""},
                }
            entry = {"item": item, "selected": selected}
            for pos, (field, value) in enumerate(zip(REQUEST_FIELDS + MATCH_FIELDS, _visible(entry)), 1):
                if pos >= 7 and not has_selected_json:
                    continue
                saved, visible = cell(value), cell(values[pos])
                if saved != visible:
                    conflicts.append(dict(index=len(rows), row=row, field=field,
                                          label=HEADERS[pos], saved=saved, visible=visible))
            rows.append(entry)
        meta["items"] = rows
        meta["excelConflicts"] = conflicts
        return meta
    except (OSError, ValueError, KeyError, IndexError, zipfile.BadZipFile):
        return None
    finally:
        if wb is not None:
            wb.close()


def _write_xlsx(data_dir: str, item: dict, path: str | None = None) -> dict:
    os.makedirs(_dir(data_dir), exist_ok=True)
    path = path or _path_for(data_dir, item)
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    ws["A1"], ws["B1"] = "BOM清单名称", item["name"]
    ws["D1"], ws["E1"] = "计划套数",item.get("copies",1)
    ws["A2"], ws["B2"] = "来源文件", item.get("source", "")
    ws["A3"], ws["B3"] = "创建时间", item["created_at"]
    ws["A4"], ws["B4"] = "清单ID", item["id"]
    ws["A5"], ws["B5"] = "更新时间", item["updated_at"]
    for col, title in enumerate(HEADERS, 1):
        ws.cell(6, col, title)
        if 2 <= col <= 7:
            ws.cell(6, col).comment = Comment("可编辑。请在 TuangParts 中核对差异后再核料。", "TuangParts")
        elif col >= 8:
            ws.cell(6, col).comment = Comment("仓库快照与内部记录。请在 TuangParts 中调整匹配。", "TuangParts")
    for index, entry in enumerate(item.get("items", []), 1):
        req = entry.get("item") or {}
        selected = entry.get("selected") or {}
        values = [
            index, *_visible(entry),
            _status(selected),
            req.get("source_image", req.get("raw", "")), _json_cell(req), _json_cell(selected),
        ]
        for col, value in enumerate(values, 1):
            ws.cell(6 + index, col, value)
    ws.freeze_panes = "A7"
    ws.auto_filter.ref = f"A6:R{max(6, 6 + len(item.get('items', [])))}"
    widths = [8, 24, 16, 14, 12, 32, 18, 28, 12, 24, 16, 14, 12, 32, 18, 24, 28, 28]
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i) if i <= 26 else "R"].width = width
    _save_workbook(wb, path)
    return item


def _save_workbook(wb, path, expected=None):
    tmp = path + ".tmp"
    try:
        wb.save(tmp)
        if expected and revision(_read_xlsx(path) or {}) != expected:
            raise ValueError("项目表再次变动，请重新打开后核对")
        os.replace(tmp, path)
    finally:
        wb.close()
        if os.path.exists(tmp):
            os.remove(tmp)


def _legacy_read(data_dir: str) -> list[dict]:
    path = _legacy_path(data_dir)
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _migrate_legacy(data_dir: str) -> list[dict]:
    legacy = _legacy_read(data_dir)
    if not legacy:
        return []
    os.makedirs(_dir(data_dir), exist_ok=True)
    migrated = []
    for item in legacy:
        if not item.get("id"):
            item["id"] = uuid.uuid4().hex
        item.setdefault("created_at", datetime.now().isoformat(timespec="seconds"))
        item.setdefault("updated_at", item["created_at"])
        _write_xlsx(data_dir, item)
        migrated.append(item)
    try:
        os.replace(_legacy_path(data_dir), _legacy_path(data_dir) + ".migrated")
    except OSError:
        pass
    return migrated


def _all_xlsx(data_dir: str) -> list[dict]:
    folder = _dir(data_dir)
    if not os.path.isdir(folder):
        return []
    result = []
    for name in os.listdir(folder):
        if not name.lower().endswith(".xlsx"):
            continue
        item = _read_xlsx(os.path.join(folder, name))
        if item:
            item["_path"] = os.path.join(folder, name)
            result.append(item)
    result.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    return result


def list_lists(data_dir: str) -> list[dict]:
    _migrate_legacy(data_dir)
    return [{
        "id": x.get("id", ""), "name": x.get("name", ""), "source": x.get("source", ""),
        "created_at": x.get("created_at", ""), "updated_at": x.get("updated_at", ""),
        "count": len(x.get("items", [])), "copies":x.get("copies",1),"revision":revision(x),
        "excelConflictCount": len(x.get("excelConflicts", [])),
    } for x in _all_xlsx(data_dir)]


def get_list(data_dir: str, list_id: str) -> dict | None:
    _migrate_legacy(data_dir)
    return next((x for x in _all_xlsx(data_dir) if x.get("id") == list_id), None)


def revision(item):
    # 对内容做比较，避免两台窗口在同一秒保存时只凭时间漏检。
    fields = [item.get(k) for k in ("id","name","source","copies")]
    fields.append([dict(x,selected=x.get("selected") or {}) for x in item.get("items",[])])
    if item.get("excelConflicts"):
        fields.append(item["excelConflicts"])
    return hashlib.sha256(json.dumps(fields,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def require_resolved(item):
    if item and item.get("excelConflicts"):
        raise ValueError("项目 Excel 与保存记录不一致，请先在项目中核对差异")


def resolve_excel(data_dir: str, payload: dict) -> dict:
    """仅采纳刚核对过的工作簿内容，忽略客户端传回的物料和绑定。"""
    from warehouse.workspace import read
    choice = payload.get("resolveExcel")
    if choice not in ("sheet", "saved"):
        raise ValueError("请选择使用表格内容或恢复保存记录")
    item = get_list(data_dir, str(payload.get("id") or ""))
    if not item or not item.get("excelConflicts") or revision(item) != payload.get("revision"):
        raise ValueError("项目表已变化，请重新打开后核对")
    if item["id"] in read(data_dir).get("holds", {}):
        raise ValueError("该项目已预留库存，请先释放再处理表格差异")
    changed = {}
    for diff in item.pop("excelConflicts"):
        entry = item["items"][diff["index"]]
        req, field = entry["item"], diff["field"]
        changed[diff["row"]] = entry
        if choice == "saved":
            continue
        value = diff["visible"]
        if field == "qty":
            req["qty"] = str(units(value, f"第 {diff['row']} 行单板用量"))
            req.pop("inferred_qty", None)
            continue
        if field == "name" and not value:
            raise ValueError(f"第 {diff['row']} 行的需求名称不能为空")
        if field in REQUEST_FIELDS:
            req[field] = value
        if field in ("name", "cat_key"):
            req.pop("sub", None)
            req.pop("subcat", None)
        if field == "name":
            req.pop("cat_key", None)
        if field in ("name", "brand", "package", "spec"):
            req.pop("code", None)
        # 仓库列仅为快照，不能据外部行号或库存数字生成新的确认绑定。
        entry["selected"] = {}
    path = item.pop("_path")
    wb = load_workbook(path)
    ws = wb[SHEET_NAME] if SHEET_NAME in wb.sheetnames else wb.active
    col = _item_column(ws)
    ws["B5"] = item["updated_at"] = datetime.now().isoformat(timespec="seconds")
    for row, entry in changed.items():
        for pos, value in enumerate(_visible(entry), 2):
            ws.cell(row, pos).value = value
        if col == 17:
            ws.cell(row, 15).value = _status(entry["selected"])
        ws.cell(row, col).value = _json_cell(entry["item"])
        ws.cell(row, col + 1).value = _json_cell(entry["selected"])
    _save_workbook(wb, path, payload["revision"])
    return item


def save_list(data_dir: str, payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()[:120]
    rows = payload.get("items") or []
    if not name:
        raise ValueError("BOM 清单名称不能为空")
    if not isinstance(rows, list) or not rows:
        raise ValueError("BOM 清单至少需要一条物料")
    now = datetime.now().isoformat(timespec="seconds")
    existing = get_list(data_dir, str(payload.get("id") or "")) if payload.get("id") else None
    require_resolved(existing)
    if payload.get("revision") and (not existing or revision(existing)!=payload["revision"]):
        raise ValueError("项目已在其他窗口修改或删除，请重新打开后核对")
    item = {
        "copies":units(payload.get("copies",1),"计划套数"),
        "id": str(payload.get("id") or uuid.uuid4().hex), "name": name,
        "source": str(payload.get("source") or "").strip()[:200],
        "created_at": (existing or {}).get("created_at", now), "updated_at": now,
        "items": rows,
    }
    target = existing["_path"] if existing else _path_for(data_dir, item)
    if not existing and os.path.exists(target):
        raise ValueError("清单目标文件已存在，请另存")
    from warehouse.workspace import read
    if item["id"] in read(data_dir).get("holds", {}):
        raise ValueError("该项目已预留库存，请先释放再编辑清单")
    return _write_xlsx(data_dir, item, target)


def delete_list(data_dir: str, list_id: str, expected="") -> bool:
    from warehouse.workspace import read
    if list_id in read(data_dir).get("holds", {}):
        raise ValueError("该项目已预留库存，请先释放再删除")
    item = get_list(data_dir, list_id)
    if not item:
        return False
    if expected and revision(item)!=expected:
        raise ValueError("项目已在其他窗口修改，请重新核对后删除")
    try:
        os.remove(item["_path"])
    except OSError:
        return False
    return True
