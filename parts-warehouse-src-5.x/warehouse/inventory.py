# -*- coding: utf-8 -*-
"""库存操作的唯一入口。一次用户操作 = 一个 Op：

    op = Op(data_dir, "出库", reason="…", source="manual")
    op.adjust("贴片电阻", key, -5)
    rec = op.commit()          # 写盘 + 记一条账本；没变化返回 None

元件按身份 key = (名称, 品牌, 封装, 规格[, 库位]) 定位，不用行号。commit 前所有改动只在内存；
commit 逐表原子写，任何一张写失败就把已写的表还原成旧样并抛 OpError，不记账本。
"""
from pathlib import Path
from uuid import uuid4
from warehouse import ledger, tables, transaction, workspace
from warehouse.tables import QTY, UNCAT
from warehouse.util import cell, identity, parse_qty, units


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

    from collections import Counter
    n_old = Counter(identity(r)[:4] for r in old)
    n_new = Counter(identity(r)[:4] for r in new)
    one = {identity(r)[:4]: identity(r) for r in old}
    for r in new:
        base = identity(r)[:4]
        if n_old[base] == n_new[base] == 1 and one[base] != identity(r):
            put("update", pool[one[base]].pop(), r)
            continue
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
        self.files = {}
        self.state = None
        self.flags = {}

    def aux(self):
        if self.state is None:
            self.state = workspace.read(self.data_dir)
        return self.state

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
        if i < 0 and len(key) == 4:
            hits = [j for j,r in enumerate(self.rows(sub)) if identity(r)[:4] == tuple(key)]
            if len(hits) == 1:
                return hits[0]
            if hits:
                raise OpError("该元件有多个库位，请刷新并选择具体库位")
        if i < 0:
            raise OpError(f"「{sub}」里找不到「{cell(key[0] if key else "") or '(无名称)'}」，可能已被删除或改名，请刷新")
        return i

    # ── 操作 ───────────────────────────────────────────
    def add(self, sub: str, item: dict) -> list:
        """入库/新增：同身份已存在就合并数量。返回库存里的那一行。"""
        row = tables.row_from_item(sub, item)
        if sub != UNCAT and parse_qty(row[QTY]) <= 0:
            raise OpError(f"「{_name(row)}」数量必须大于 0")
        if row[QTY]:
            row[QTY] = str(units(row[QTY]))
        if not row[0]:
            raise OpError("名称/型号不能为空")
        i = self.find(sub, identity(row))
        if i < 0 and row[4] and not self.old[sub]:
            # 同一批入库时允许补齐刚刚录入的空库位。
            i = self.find(sub, identity(row)[:4])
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

    def _move_staple(self, src, old_key, dst, new_key):
        """原位置已空才迁移常备提醒。记录涉及的两个位置，撤回时不覆盖后续设置。"""
        if UNCAT in (src, dst) or (src, old_key) == (dst, new_key) or self.find(src, old_key) >= 0:
            return
        state = self.state if self.state is not None else workspace.read(self.data_dir)
        entries = state.get("staples", {})
        old = workspace.staple_slot(src, old_key)
        if old not in entries:
            return
        new = workspace.staple_slot(dst, new_key)
        if new in entries and entries[new]["threshold"] != entries[old]["threshold"]:
            raise OpError("目标位置已有不同的常备下限，请选择旧位置继续常备，或先调整下限")
        self.state = state
        self.flags["linked"] = True
        change = self.flags.setdefault("staples", {"before": {}, "after": {}})
        for slot in (old, new):
            change["before"].setdefault(slot, entries.get(slot))
        entries[new] = dict(entries.pop(old), sub=dst, key=list(new_key))
        change["after"].update({old: None, new: entries[new]})

    def update(self, sub: str, key, fields: dict, merge: bool = False, move_staple: bool = True) -> None:
        """改字段（可含数量）。改后身份撞上另一条元件：merge=True 就并过去，否则报错。"""
        rows = self.rows(sub)
        i = self._need(sub, key)
        old_key = identity(rows[i])
        new = list(rows[i])
        for k, v in fields.items():
            if k in tables.keys(sub):
                new[tables.keys(sub).index(k)] = cell(v)
        if sub != UNCAT:
            new[tables.SUBCAT_COL] = sub
            if parse_qty(new[QTY]) <= 0:
                raise OpError("数量必须大于 0；不要了请用删除")
        if new[QTY]:
            new[QTY] = str(units(new[QTY]))
        if not new[0]:
            raise OpError("名称/型号不能为空")
        j = next((n for n, r in enumerate(rows) if n != i and (identity(r) == identity(new) or (identity(r)[:4] == identity(new)[:4] and not (r[4] and new[4])))), -1)
        if identity(new)[:4] != identity(rows[i])[:4] or j >= 0:
            self.flags["linked"] = True
        if j < 0:
            rows[i] = new
        elif not merge:
            raise OpError(f"已存在相同的元件「{_name(new)}」（名称、品牌、封装、规格都一样），可选择合并")
        else:
            dst_key = identity(rows[j])
            _merge_into(rows[j], new)
            new = rows[j]
            del rows[i]
            if move_staple:
                self._move_staple(sub, dst_key, sub, identity(new))
        if move_staple:
            self._move_staple(sub, old_key, sub, identity(new))

    def remove(self, sub: str, key) -> list:
        rows = self.rows(sub)
        return rows.pop(self._need(sub, key))

    def move(self, src: str, key, dst: str, fields: dict = None, move_staple: bool = True) -> None:
        """移到另一张表（归类）；目标里有同身份元件就合并数量。"""
        if src == dst:
            if fields:
                self.update(src, key, fields, move_staple=move_staple)
            return
        self.flags["linked"] = True
        row = self.remove(src, key)
        item = tables.item_from_row(src, row)
        item.update(fields or {})
        new = self.add(dst, item)
        if move_staple:
            self._move_staple(src, identity(row), dst, identity(new))

    def merge_duplicates(self, sub: str) -> int:
        """同身份的多行并成一行，返回并掉的行数。"""
        self.flags["linked"] = True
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
        for b in self.flags.get("bom_added", []):
            details.append({"table": "BOM清单", "kind": "bom", "name": b["name"], "delta": 0})
        if self.flags.get("friendUsed"):
            count = sum(self.flags["friendUsed"].values())
            details.append({"table": "项目备料", "kind": "friend", "name": f"好友已领用 {count} 件", "delta": 0})
        if not details and not self.undo_of and not self.files and self.state is None:
            return None
        if changed and self.source=="friends":
            # 独立于账本的交接标记，避免还原点退回已经交付的库存。
            self.aux()["share_revision"]=uuid4().hex
        paths = [tables.path(self.data_dir, sub) for sub, _ in changed] + list(self.files)
        paths.append(ledger.path(self.data_dir))
        if self.state is not None:
            paths.append(Path(self.data_dir) / transaction.STATE)
        workspace.validate(self.state if self.state is not None else workspace.read(self.data_dir), dict(changed))
        for sub, _ in changed:
            if tables.load(self.data_dir, sub) != self.old[sub]:
                raise OpError(f"「{sub}」已被其他程序修改，请刷新重试")
        try:
            with transaction.protect(self.data_dir, paths):
                for sub, new in changed:
                    tables.save(self.data_dir, sub, new)
                for path, data in self.files.items():
                    if data is None:
                        Path(path).unlink()
                    else:
                        transaction.replace(path, data)
                if self.state is not None:
                    workspace.save(self.data_dir, self.state)
                return ledger.append(self.data_dir, self.action, details, reason=self.reason, source=self.source,
                                     undo_of=self.undo_of, undo_idx=self.undo_idx, flags=self.flags)
        except Exception as e:
            hint = "（文件可能正被 Excel 打开）" if isinstance(e, PermissionError) else ""
            state = "保留了恢复日志，请关闭占用的文件后重试" if (Path(self.data_dir) / transaction.JOURNAL).exists() else "本次操作已取消"
            raise OpError(f"写入失败{hint}：{e}，{state}") from e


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
        receipt = str(it.get("receipt_id") or "").strip()
        if receipt:
            source_ids = op.aux().setdefault("receipts", {})
            if receipt in source_ids:
                raise OpError(f"「{it['name']}」已经收货，请勿重复入库")
            source_ids[receipt] = str(it["name"])
            op.flags.setdefault("receipts", []).append(receipt)
            op.flags["linked"] = True
        row = dict(it, qty=cell(it.get("qty")), source=it.get("raw", ""))
        if sub != UNCAT and parse_qty(row["qty"]) <= 0:
            raise OpError(f"「{row['name']}」数量必须大于 0")
        op.add(sub, row)
        n += 1
    if not n:
        raise OpError("没有可入库的条目")
    return op.commit()
