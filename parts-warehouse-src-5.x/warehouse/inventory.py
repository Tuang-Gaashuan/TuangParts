# -*- coding: utf-8 -*-
"""库存操作的唯一入口。一次用户操作 = 一个 Op：

    op = Op(data_dir, "出库", reason="…", source="manual")
    op.adjust("贴片电阻", key, -5)
    rec = op.commit()          # 写盘 + 记一条账本；没变化返回 None

元件按身份 key = (名称, 品牌, 封装, 规格) 定位，不用行号。commit 前所有改动只在内存；
commit 逐表原子写，任何一张写失败就把已写的表还原成旧样并抛 OpError，不记账本。
"""
from warehouse import ledger, tables
from warehouse.tables import QTY, UNCAT
from warehouse.util import cell, identity, parse_qty


class OpError(Exception):
    pass


def _name(row) -> str:
    return row[0] or "(无名称)"


def _merge_into(dst: list, src: list) -> None:
    """同身份合并：数量相加，dst 的空字段用 src 补，备注不同就拼起来。"""
    dst[QTY] = str(parse_qty(dst[QTY]) + parse_qty(src[QTY]))
    for i, v in enumerate(src):
        if i == QTY or not v:
            continue
        if not dst[i]:
            dst[i] = v
        elif i == 8 and v not in dst[i].split(" / "):
            dst[i] = f"{dst[i]} / {v}"


def diff(sub: str, old: list, new: list) -> list:
    """两版表按身份配对出明细。同身份多行（历史重复行）时先配全字段相同的，再按顺序配。"""
    pool: dict = {}
    for r in old:
        pool.setdefault(identity(r), []).append(r)
    out = []

    def put(kind, before, after):
        row = after or before
        out.append({"table": sub, "kind": kind, "key": list(identity(row)), "name": _name(row),
                    "before": before, "after": after,
                    "delta": (parse_qty(after[QTY]) if after else 0) - (parse_qty(before[QTY]) if before else 0)})

    for r in new:
        cands = pool.get(identity(r)) or []
        if r in cands:
            cands.remove(r)
        elif cands:
            put("update", cands.pop(0), r)
        else:
            put("add", None, r)
    for rows in pool.values():
        for r in rows:
            put("remove", r, None)
    return out


class Op:
    def __init__(self, data_dir: str, action: str, reason: str = "", source: str = "manual",
                 undo_of: str = "", undo_idx=None):
        self.data_dir, self.action, self.reason, self.source = data_dir, action, reason, source
        self.undo_of, self.undo_idx = undo_of, list(undo_idx or [])
        self.old: dict = {}
        self.tabs: dict = {}

    def rows(self, sub: str) -> list:
        """该表的工作副本（第一次访问时读盘并留快照）。"""
        if sub not in self.tabs:
            if not tables.exists_sub(sub):
                raise OpError(f"子分类不存在：{sub}")
            self.old[sub] = tables.load(self.data_dir, sub)
            self.tabs[sub] = [list(r) for r in self.old[sub]]
        return self.tabs[sub]

    def find(self, sub: str, key) -> int:
        key = tuple(cell(k) for k in key)
        return next((i for i, r in enumerate(self.rows(sub)) if identity(r) == key), -1)

    def _need(self, sub: str, key) -> int:
        i = self.find(sub, key)
        if i < 0:
            raise OpError(f"「{sub}」里找不到「{cell(key[0]) or '(无名称)'}」，可能已被删除或改名，请刷新")
        return i

    # ── 操作 ───────────────────────────────────────────
    def add(self, sub: str, item: dict) -> list:
        """入库/新增：同身份已存在就合并数量。返回库存里的那一行。"""
        row = tables.row_from_item(sub, item)
        if sub != UNCAT and parse_qty(row[QTY]) <= 0:
            raise OpError(f"「{_name(row)}」数量必须大于 0")
        if not row[0]:
            raise OpError("名称/型号不能为空")
        i = self.find(sub, identity(row))
        if i < 0:
            self.rows(sub).append(row)
            return row
        _merge_into(self.rows(sub)[i], row)
        return self.rows(sub)[i]

    def adjust(self, sub: str, key, delta: int) -> None:
        """数量加减：结果 <0 报错，=0 删行。"""
        rows = self.rows(sub)
        i = self._need(sub, key)
        left = parse_qty(rows[i][QTY]) + int(delta)
        if left < 0:
            raise OpError(f"「{_name(rows[i])}」库存只有 {parse_qty(rows[i][QTY])}，不够出 {-int(delta)}")
        if left == 0:
            del rows[i]
        else:
            rows[i][QTY] = str(left)

    def update(self, sub: str, key, fields: dict, merge: bool = False) -> None:
        """改字段（可含数量）。改后身份撞上另一条元件：merge=True 就并过去，否则报错。"""
        rows = self.rows(sub)
        i = self._need(sub, key)
        new = list(rows[i])
        for k, v in fields.items():
            if k in tables.keys(sub):
                new[tables.keys(sub).index(k)] = cell(v)
        if sub != UNCAT:
            new[tables.SUBCAT_COL] = sub
            if parse_qty(new[QTY]) <= 0:
                raise OpError("数量必须大于 0；不要了请用删除")
        if not new[0]:
            raise OpError("名称/型号不能为空")
        j = next((n for n, r in enumerate(rows) if n != i and identity(r) == identity(new)), -1)
        if j < 0:
            rows[i] = new
            return
        if not merge:
            raise OpError(f"已存在相同的元件「{_name(new)}」（名称、品牌、封装、规格都一样），可选择合并")
        _merge_into(rows[j], new)
        del rows[i]

    def remove(self, sub: str, key) -> list:
        rows = self.rows(sub)
        return rows.pop(self._need(sub, key))

    def move(self, src: str, key, dst: str, fields: dict = None) -> None:
        """移到另一张表（归类）；目标里有同身份元件就合并数量。"""
        if src == dst:
            if fields:
                self.update(src, key, fields)
            return
        item = tables.item_from_row(src, self.remove(src, key))
        item.update(fields or {})
        self.add(dst, item)

    def merge_duplicates(self, sub: str) -> int:
        """同身份的多行并成一行，返回并掉的行数。"""
        rows, seen, gone = self.rows(sub), {}, 0
        for r in list(rows):
            k = identity(r)
            if k in seen:
                _merge_into(seen[k], r)
                rows.remove(r)
                gone += 1
            else:
                seen[k] = r
        return gone

    def clear(self, sub: str) -> None:
        self.rows(sub).clear()

    # ── 提交 ───────────────────────────────────────────
    def commit(self):
        details, changed = [], []
        for sub, rows in self.tabs.items():
            new = tables.normalize(sub, rows)
            if new != self.old[sub]:
                changed.append((sub, new))
                details += diff(sub, self.old[sub], new)
        done = []
        try:
            for sub, new in changed:
                tables.save(self.data_dir, sub, new)
                done.append(sub)
        except Exception as e:
            for sub in done:
                try:
                    tables.save(self.data_dir, sub, self.old[sub])
                except Exception:
                    pass
            hint = "（文件可能正被 Excel 打开）" if isinstance(e, PermissionError) else ""
            raise OpError(f"写入失败{hint}：{e}；本次操作已全部取消") from e
        if not details and not self.undo_of:
            return None
        return ledger.append(self.data_dir, self.action, details, reason=self.reason, source=self.source,
                             undo_of=self.undo_of, undo_idx=self.undo_idx)


def intake(data_dir: str, items: list, reason: str = "", source: str = "text"):
    """入库页提交：每条按 sub 落表（无效子分类进未分类，原文记到「来源描述」），整批一条账本。"""
    op = Op(data_dir, "入库", reason, source)
    n = 0
    for it in items:
        if not str(it.get("name") or "").strip():
            continue
        sub = it.get("sub") or UNCAT
        if not tables.exists_sub(sub):
            sub = UNCAT
        row = dict(it, qty=str(parse_qty(it.get("qty"))), source=it.get("raw", ""))
        if sub != UNCAT and parse_qty(row["qty"]) <= 0:
            raise OpError(f"「{row['name']}」数量必须大于 0")
        op.add(sub, row)
        n += 1
    if not n:
        raise OpError("没有可入库的条目")
    return op.commit()
