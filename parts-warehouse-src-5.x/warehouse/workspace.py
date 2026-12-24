"""与库存提交共用恢复日志的业务状态。"""
from pathlib import Path
import hashlib
import json
from warehouse.transaction import STATE, replace
from warehouse.util import identity, parse_qty


def read(root):
    path = Path(root) / STATE
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else {}


def save(root, data):
    replace(Path(root) / STATE, json.dumps(data, ensure_ascii=False, indent=2).encode())


def cart_rows(data):
    """旧版新建时留下的默认空行不算采购需求，保留有来源及手动改量的草稿。"""
    def placeholder(item):
        return (isinstance(item, dict) and not item.get("sources") and
                item.get("qty") in (None, "", 1, "1") and
                not any(str(item.get(k) or "").strip()
                        for k in ("name", "brand", "package", "spec", "code", "confirmedModel")))
    return [row for row in data.get("cart", []) if not placeholder(row)]


def staple_slot(sub, key):
    return hashlib.sha256(json.dumps([sub, list(key)], ensure_ascii=False).encode()).hexdigest()


def reserved(data, skip=""):
    totals = {}
    for key, project in data.get("holds", {}).items():
        if key == skip:
            continue
        for l in project["lines"]:
            slot = (l["sub"], tuple(l["key"]))
            totals[slot] = totals.get(slot, 0) + l["qty"]
    return totals


def validate(data, tabs):
    for (sub, key), qty in reserved(data).items():
        if sub in tabs:
            available = sum(parse_qty(r[3]) for r in tabs[sub] if identity(r) == key)
            if qty > available:
                raise ValueError(f"「{key[0]}」已预留 {qty} 件，当前操作会占用预留。请先释放或从项目领料")
