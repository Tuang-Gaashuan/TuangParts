# -*- coding: utf-8 -*-
"""账本 data/ledger.jsonl：一行一笔操作，是库存的唯一历史，只追加、不回写。

撤回也是一条记录（undo_of 指向原记录，undo_idx 是撤了哪几项明细）；
原记录的「正常 / 部分撤回 / 已撤回」在读取时由这些撤回记录算出来。
4.x 的旧记录（record_id、没有 table/kind）照常显示，但不能撤回。
"""
import json
import os
import uuid

from warehouse.util import backup_zip, now

NAME = "ledger.jsonl"
UNDO = "撤回"


def path(data_dir: str) -> str:
    return os.path.join(data_dir, NAME)


def append(data_dir: str, action: str, details: list, *, reason: str = "", source: str = "",
           undo_of: str = "", undo_idx=None, flags=None) -> dict:
    rec = {"id": "L-" + uuid.uuid4().hex[:12], "time": now(), "action": action, "reason": reason,
           "flags": flags or {}, "source": source, "undo_of": undo_of, "undo_idx": list(undo_idx or []),
           "total_delta": sum(int(d.get("delta") or 0) for d in details), "details": details}
    os.makedirs(data_dir, exist_ok=True)
    with open(path(data_dir), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return rec


def _read(data_dir: str) -> list:
    p = path(data_dir)
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def _decorate(recs: list) -> list:
    """补上 status / undoable / 每条明细的 undone；旧记录的 record_id、subcat 映射成新字段名。"""
    restored = {r.get("flags", {}).get("restored") for r in recs}
    undone: dict = {}
    for r in recs:
        if r.get("id") not in restored and r.get("undo_of") and str(r.get("id", "")).startswith("L-"):
            undone.setdefault(r["undo_of"], set()).update(r.get("undo_idx") or [])
    out = []
    for r in recs:
        r = dict(r)
        new = str(r.get("id", "")).startswith("L-")
        r["id"] = r.get("id") or r.get("record_id", "")
        done = undone.get(r["id"], set())
        dets = []
        for i, d in enumerate(r.get("details") or []):
            d = dict(d)
            d.setdefault("table", d.get("subcat", ""))
            d["undone"] = (i in done) if new else d.get("status") == "已撤回"
            dets.append(d)
        r["details"] = dets
        n = sum(d["undone"] for d in dets)
        r["status"] = "已撤回" if dets and n == len(dets) else "部分撤回" if n else "正常"
        r["undoable"] = new and r.get("action") != UNDO and not r.get("flags", {}).get("locked") and bool(dets) and n < len(dets)
        r["can_restore"] = r["id"] not in restored and r.get("flags",{}).get("can_restore",False) and bool(dets)
        if r["id"] in restored:
            r["status"] = "已恢复"
        out.append(r)
    return out


def get(data_dir: str, rec_id: str):
    return next((r for r in _decorate(_read(data_dir)) if r["id"] == rec_id), None)


def query(data_dir: str, start: str = "", end: str = "", action: str = "", undoable: bool = False,
          limit: int = 500) -> list:
    """新记录在前；日期按 YYYY-MM-DD 前缀筛。"""
    out = []
    for r in reversed(_decorate(_read(data_dir))):
        day = str(r.get("time", ""))[:10]
        if (start and day < start) or (end and day > end) or (action and r.get("action") != action):
            continue
        if undoable and not r["undoable"]:
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return out


def clear(data_dir: str) -> str:
    """先打包到 data/backups 再删账本，返回备份路径。"""
    bk = backup_zip(data_dir, "ledger", [path(data_dir)])
    if os.path.exists(path(data_dir)):
        os.remove(path(data_dir))
    return bk

