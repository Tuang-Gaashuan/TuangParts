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
    if not hits and kind == "update" and before[4] != after[4]:
        candidates = [i for i,r in enumerate(rows) if identity(r)[:4] == key[:4]]
        if len(candidates) == 1:
            hits = candidates
        else:
            raise OpError("库位已变化，请先核对库存")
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
    if kind == "add" and not delta:
        if rows[i] != after:
            raise OpError(f"「{name}」之后发生过变化，不能撤回新增")
        del rows[i]
        return
    if kind == "update":
        fb, fa = before[:QTY] + before[QTY + 1:], after[:QTY] + after[QTY + 1:]
        if fb != fa:
            if rows[i][:QTY] + rows[i][QTY + 1:] == fa:
                if any(j != i and identity(r) == identity(before) for j,r in enumerate(rows)):
                    raise OpError("原库位已有同一物料，不能自动撤回")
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


def _reverse_staples(op, flags):
    change = flags.get("staples")
    if not change:
        return
    entries = op.aux().setdefault("staples", {})
    if any(entries.get(slot) != expected for slot, expected in change["after"].items()):
        raise OpError("常备下限已被重新设置，请先核对原位置和目标位置")
    for slot, previous in change["before"].items():
        if previous is None:
            entries.pop(slot, None)
        else:
            entries[slot] = previous
    op.flags["staples"] = {"before": change["after"], "after": change["before"]}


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
    flags = rec.get("flags") or {}
    if flags.get("linked") and len(todo) != len(dets):
        raise OpError("关联操作必须整笔撤回")
    if flags.get("workflowReceipt"):
        from warehouse.workflow_ports import TuangPartsHost
        TuangPartsHost(data_dir).adjust_receipt(op, flags["workflowReceipt"], -1)
    _reverse_staples(op, flags)
    if flags.get("friendUsed") or flags.get("batchChange") or flags.get("closedDraft"):
        from warehouse import project_credit
        if len(todo) == len(dets):
            project_credit.reverse(op, flags)
    if flags.get("hold_before"):
        from warehouse import bom_lists
        holds = op.aux().setdefault("holds",{})
        for pid, previous in flags["hold_before"].items():
            saved = bom_lists.get_list(data_dir,pid)
            if pid in holds:
                raise OpError("已有新预留，请先释放再撤回")
            if saved and not saved.get("excelConflicts") and saved["items"]==previous["items"]:
                holds[pid]=previous
            else:
                raise OpError("原预留项目已更改，无法还原预留，请核对后手动入库")
    if flags.get("remaining"):
        if not op.aux().setdefault("remaining",{}).pop(flags["remaining"],None):
            raise OpError("未领部分已另行处理，请先撤回后续领料")
    if flags.get("pending_before"):
        op.aux().setdefault("remaining",{}).update(flags["pending_before"])
    for receipt, count in flags.get("arrivals",{}).items():
        arrived = op.aux().setdefault("arrivals",{})
        if arrived.get(receipt,0) < count:
            raise OpError("实收记录不完整，请核对")
        arrived[receipt] -= count
    if flags.get("receipts"):
        for k in flags["receipts"]:
            op.aux().setdefault("receipts", {}).pop(k, None)
    if flags.get("bom_added"):
        from pathlib import Path
        from hashlib import sha256
        from warehouse import bom_lists
        for b in flags["bom_added"]:
            saved = bom_lists.get_list(data_dir, b["id"])
            if not saved or sha256(Path(saved["_path"]).read_bytes()).hexdigest() != b["hash"] or b["id"] in op.aux().get("holds", {}):
                raise OpError(f"清单「{b['name']}」已改动或已预留，不能自动撤回")
            op.files[saved["_path"]] = None
    msgs: list = []
    for i in todo:
        if dets[i]["kind"] not in ("bom", "friend"):
            _reverse(op.rows(dets[i]["table"]), dets[i], msgs)
    if msgs and (flags.get("linked") or rec.get("action") == "移动" or rec.get("source") == "pack"):
        raise OpError("后续操作已改变库存，无法完整撤回：" + "，".join(msgs))
    if not msgs and not flags.get("friendUsed") and not flags.get("hold_before") and not flags.get("arrivals") and not flags.get("bom_added") and not flags.get("receipts") and not flags.get("remaining") and not flags.get("pending_before"):
        op.flags["can_restore"] = True
    new = op.commit()
    left = len(dets) - sum(d["undone"] for d in dets) - len(todo)
    return {"record": new, "status": "部分撤回" if left else "已撤回", "message": "；".join(msgs)}

def restore(data_dir, rec_id):
    """只重做撤回产生的精确变化，拒绝覆盖后续编辑。"""
    rec = ledger.get(data_dir, rec_id)
    if not rec or not rec.get("can_restore"):
        raise OpError("该记录不可取消撤回")
    op = Op(data_dir, "取消撤回", rec["reason"], "restore")
    op.flags = {"restored": rec_id, "locked": True}
    if rec.get("flags", {}).get("workflowReceipt"):
        from warehouse.workflow_ports import TuangPartsHost
        TuangPartsHost(data_dir).adjust_receipt(op, rec["flags"]["workflowReceipt"], 1)
    from warehouse import project_credit
    project_credit.redo(op, rec.get("flags") or {})
    _reverse_staples(op, rec.get("flags") or {})
    for d in rec["details"]:
        rows = op.rows(d["table"])
        if d["after"] and d["after"] not in rows:
            raise OpError("撤回后库存已变化，请核对后手动调整")
        if d["before"] and any(identity(r)==identity(d["before"]) and r != d["after"] for r in rows):
            raise OpError("原库位已被占用，请核对后手动调整")
        if d["after"]:
            rows.remove(d["after"])
        if d["before"]:
            rows.append(d["before"])
    return op.commit()
