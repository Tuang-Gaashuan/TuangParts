"""消费云端已登记的领用事件。库位和预留只在原仓库内解析。"""
import re

from warehouse import sharing
from warehouse.inventory import Op, OpError


def apply_pickup(root, receipt):
    """必须在仓库写锁内执行。扣料、去重标记、库位记录和账本同时提交。"""
    source=sharing.origin(root)
    if not source or receipt.get("origin")!=source:
        raise ValueError("请在原仓库同步这笔领用")
    loan=receipt.get("loan")
    oid=receipt.get("offer")
    qty=receipt.get("qty")
    mode=receipt.get("mode")
    if (any(not isinstance(k,str) or not re.fullmatch("[a-f0-9]{32}",k) for k in (loan,oid))
            or type(qty) is not int or not 1<=qty<=99999999 or mode not in ("share","loan")
            or not isinstance(receipt.get("handle"),str)
            or not re.fullmatch("[a-z0-9_]{3,32}",receipt["handle"])
            or any(not isinstance(receipt.get(f),str) for f in sharing.FIELDS)):
        raise ValueError("云端领用记录不完整，请重新同步")
    proof=sharing.signature([source,receipt.get("item"),oid,qty,mode])
    op=Op(root,"出库","好友直接领用 @"+receipt["handle"],"friends")
    state=op.aux()
    done=state.setdefault("cloud_receipts",{})
    if loan in done:
        if done[loan]!=proof:
            raise ValueError("这笔领用已处理但内容不同，请核对共享记录")
        return False
    if oid in state.get("shares",{}):
        raise ValueError("共享记录重复，请核对")
    rows,_=sharing.pick(root,source,receipt)
    for pick in rows:
        op.adjust(pick["sub"],pick["key"],-pick["qty"])
    if mode=="loan":
        public={k:receipt[k] for k in (*sharing.FIELDS,"qty")}
        state.setdefault("shares",{})[oid]=dict(rows=rows,public=public)
    done[loan]=proof
    op.flags.update(locked=True,cloud_receipt=loan)
    op.commit()
    return True


def reconcile(root,rows):
    source=sharing.origin(root)
    ack,issues,changed=[],[],0
    blocked=set()
    for r in rows:
        if r.get("origin")!=source or r.get("item") in blocked:
            continue
        try:
            changed+=int(apply_pickup(root,r))
            ack.append(r["loan"])
        except (ValueError,KeyError,TypeError,OSError,OpError) as exc:
            blocked.add(r.get("item"))
            issues.append(dict(id=r.get("loan"),name=r.get("name",""),qty=r.get("qty"),reason=str(exc)[:180]))
    return ack,issues,changed,blocked


def own_snapshot(root,meta):
    if meta and sharing.origin(root)!=meta["origin"]:
        raise ValueError("另一个仓库正在同步，请先从原仓库停用同步")
    snap,skipped=sharing.catalog(root,3,(meta or {}).get("signature",""))
    return dict(snap,enabled=True),skipped


def transfer_limit(root, public, meta):
    """共享箱/定向交接转出后，只发送该规格的余量。仅查有无时不传数量。"""
    source = sharing.origin(root)
    if not meta or not source or meta["origin"] != source:
        return {}
    key = tuple(public[k] for k in sharing.FIELDS)
    slots = sharing._aggregate(root)[0].get(key, ())
    remaining = sum(qty for _, _, qty, _ in slots)
    return dict(origin=source, item=sharing.item_id(source, key), previous=meta["signature"],
                remaining=remaining if meta["level"] == 3 else bool(remaining))
