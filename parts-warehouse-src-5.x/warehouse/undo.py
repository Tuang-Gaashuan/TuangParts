# -*- coding: utf-8 -*-
"""撤回账本里的一笔（或其中几项）：只把那几项的变化反向做一遍，不整表回滚，
所以之后的出入库不会被冲掉。撤回本身也记一条账本（undo_of + undo_idx）。"""
from warehouse import ledger
from warehouse.inventory import Op, OpError
from warehouse.tables import QTY
from warehouse.util import identity, parse_qty


def _reverse(rows: list, d: dict, msgs: list) -> None:
    kind, key, name = d["kind"], tuple(d["key"]), d.get("name", "")
    before, after, delta = d.get("before"), d.get("after"), int(d.get("delta") or 0)
    hits = [i for i, r in enumerate(rows) if identity(r) == key]
    prefer = before if kind == "remove" else after
    i = next((h for h in hits if rows[h] == prefer), hits[0] if hits else -1)
    if kind == "remove":
        if i < 0:
            rows.append(list(before))
        else:
            rows[i][QTY] = str(parse_qty(rows[i][QTY]) + parse_qty(before[QTY]))
        return
    if i < 0:
        if delta < 0:      # 出库后这行后来被取空/删了：按原样加回出掉的数量
            rows.append(list(before[:QTY]) + [str(-delta)] + list(before[QTY + 1:]))
        elif delta > 0:
            msgs.append(f"「{name}」已不在库存里（之后被出完或删除），没东西可减")
        return
    if kind == "update":
        fb, fa = before[:QTY] + before[QTY + 1:], after[:QTY] + after[QTY + 1:]
        if fb != fa:
            if rows[i][:QTY] + rows[i][QTY + 1:] == fa:
                rows[i] = before[:QTY] + [rows[i][QTY]] + before[QTY + 1:]
            else:
                msgs.append(f"「{name}」之后又改过，库位/备注等字段没有改回")
    if delta:
        left = parse_qty(rows[i][QTY]) - delta
        if left > 0:
            rows[i][QTY] = str(left)
            return
        if left < 0:
            msgs.append(f"「{name}」只剩 {parse_qty(rows[i][QTY])} 件，少减 {-left} 件")
        del rows[i]


def undo(data_dir: str, rec_id: str, idx=None) -> dict:
    rec = ledger.get(data_dir, rec_id)
    if not rec:
        raise OpError("找不到这条记录")
    if not rec["undoable"]:
        raise OpError("这条记录不能撤回（撤回记录、4.x 旧记录，或已经全部撤回）")
    dets = rec["details"]
    want = range(len(dets)) if idx is None else sorted({int(i) for i in idx})
    todo = [i for i in want if 0 <= i < len(dets) and not dets[i]["undone"]]
    if not todo:
        raise OpError("选中的明细已经撤回过了")
    label = rec.get("reason") or rec.get("action", "")
    op = Op(data_dir, ledger.UNDO, f"撤回：{label}", rec.get("source", ""), undo_of=rec_id, undo_idx=todo)
    msgs: list = []
    for i in todo:
        _reverse(op.rows(dets[i]["table"]), dets[i], msgs)
    new = op.commit()
    left = len(dets) - sum(d["undone"] for d in dets) - len(todo)
    return {"record": new, "status": "部分撤回" if left else "已撤回", "message": "；".join(msgs)}
