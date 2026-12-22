# -*- coding: utf-8 -*-
"""库存表的读写：每个子分类一个 xlsx（9 列），未分类一个 xlsx（多一列「来源描述」）。

  data/<一级分类>/<子分类>.xlsx      同名子分类挂在多个一级分类下时，只存在第一个归属里
  data/未分类/未分类.xlsx

读出来的每一行都是规整后的字符串列表（util.cell）；表空了就删文件，分类自动从界面消失。
正式表不收数量 ≤0 的行；未分类可以没数量（等人补）。
"""
import os
from functools import lru_cache

from openpyxl import Workbook, load_workbook

from warehouse.config import CATEGORIES, COMMON_FIELDS, primary_owner, safe_filename
from warehouse.util import cell, parse_qty

UNCAT = "未分类"
HEADERS = [lbl for _, lbl in COMMON_FIELDS]
UNCAT_HEADERS = HEADERS + ["来源描述"]
FIELD_KEYS = [k for k, _ in COMMON_FIELDS]          # name brand package qty location subcat spec datasheet note
UNCAT_KEYS = FIELD_KEYS + ["source"]
QTY = 3
SUBCAT_COL = 5


def headers(sub: str) -> list:
    return UNCAT_HEADERS if sub == UNCAT else HEADERS


def keys(sub: str) -> list:
    return UNCAT_KEYS if sub == UNCAT else FIELD_KEYS


def exists_sub(sub: str) -> bool:
    return sub == UNCAT or primary_owner(sub) is not None


def path(data_dir: str, sub: str) -> str:
    if sub == UNCAT:
        return os.path.join(data_dir, UNCAT, f"{UNCAT}.xlsx")
    owner = primary_owner(sub)
    if owner is None:
        raise ValueError(f"子分类不存在：{sub}")
    return os.path.join(data_dir, safe_filename(CATEGORIES[owner][0]), f"{safe_filename(sub)}.xlsx")


def normalize(sub: str, rows) -> list:
    """补齐/截断列宽并规整单元格；正式表去掉数量 ≤0 的行。"""
    w = len(headers(sub))
    out = []
    for r in rows:
        r = [cell(v) for v in (list(r) + [""] * w)[:w]]
        if not any(r):
            continue
        if sub != UNCAT and parse_qty(r[QTY]) <= 0:
            continue
        out.append(r)
    return out


def load(data_dir: str, sub: str) -> list:
    p = path(data_dir, sub)
    if not os.path.exists(p):
        return []
    wb = load_workbook(p, read_only=True)
    try:
        rows = list(wb.active.iter_rows(min_row=2, values_only=True))
    finally:
        wb.close()
    return normalize(sub, rows)


def save(data_dir: str, sub: str, rows: list) -> None:
    """原子写（先写 .tmp 再替换），空表删文件。文件被 Excel 占用时抛 PermissionError。"""
    rows = normalize(sub, rows)
    p = path(data_dir, sub)
    if not rows:
        if os.path.exists(p):
            os.remove(p)
            invalidate(data_dir, [p])
            try:
                os.rmdir(os.path.dirname(p))
            except OSError:
                pass
        return
    os.makedirs(os.path.dirname(p), exist_ok=True)
    invalidate(data_dir, [p])
    hs = headers(sub)
    wb = Workbook()
    ws = wb.active
    ws.title = safe_filename(sub)[:31]
    ws.append(hs)
    for r in rows:
        q = parse_qty(r[QTY])
        ws.append(r[:QTY] + [q if q > 0 else r[QTY]] + r[QTY + 1:])
    for i, h in enumerate(hs, 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = max(10, min(28, len(h) * 2 + 4))
    tmp = p + ".tmp"
    try:
        wb.save(tmp)
        os.replace(tmp, p)
    finally:
        wb.close()
        if os.path.exists(tmp):
            os.remove(tmp)


def physical_subs() -> list:
    """所有子分类（同名只算一次），按 CATEGORIES 顺序。"""
    return list(dict.fromkeys(s for _, subs in CATEGORIES.values() for s in subs))


_CACHE: dict = {}


@lru_cache(maxsize=1)
def _inventory_paths():
    return {os.path.normcase(path("", sub)):sub for sub in [*physical_subs(), UNCAT]}


@lru_cache(maxsize=1)
def _inventory_folders():
    return {os.path.dirname(p) for p in _inventory_paths()}


def invalidate(data_dir, changed):
    """原位写入只清除相关工作表。跨进程和 Excel 修改由读取时的文件指纹发现。"""
    cache = _CACHE.get(os.path.abspath(data_dir))
    if not cache:
        return
    index = _inventory_paths()
    for name in changed:
        rel = os.path.normcase(os.path.relpath(name, data_dir))
        cache.pop(index.get(rel), None)


def all_tables(data_dir: str, with_uncat: bool = False) -> dict:
    """只扫描已定义的物理表目录。每个文件独立复用，修改一个库位无需重读整个仓库。"""
    root = os.path.abspath(data_dir)
    index = _inventory_paths()
    previous = _CACHE.get(root, {})
    current = {}
    folders = _inventory_folders()
    try:
        with os.scandir(root) as entries:
            children = [e.path for e in entries if os.path.normcase(e.name) in folders and e.is_dir()]
    except FileNotFoundError:
        children = []
    for child in children:
        try:
            with os.scandir(child) as entries:
                for e in entries:
                    if not e.name.lower().endswith(".xlsx"):
                        continue
                    rel = os.path.join(os.path.basename(child), e.name)
                    sub = index.get(os.path.normcase(rel))
                    if not sub or not e.is_file():
                        continue
                    st = e.stat()
                    stamp = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
                    old = previous.get(sub)
                    current[sub] = old if old and old[0] == stamp else (stamp, load(root, sub))
        except FileNotFoundError:
            continue
    _CACHE[root] = current
    return {s: current[s][1] for s in index.values()
            if s in current and (s != UNCAT or with_uncat) and current[s][1]}


def row_from_item(sub: str, item: dict) -> list:
    """{name, brand, …} → 行；正式表的「子分类」列固定写表名。"""
    r = [cell(item.get(k, "")) for k in keys(sub)]
    if sub != UNCAT:
        r[SUBCAT_COL] = sub
    return r


def item_from_row(sub: str, row: list) -> dict:
    return dict(zip(keys(sub), row))
