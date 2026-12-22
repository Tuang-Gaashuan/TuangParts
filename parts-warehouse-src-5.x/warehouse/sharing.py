"""好友库存的本机投影。库位、备注、账本及项目内容始终留在本地。"""
import ctypes
import json
import os
from pathlib import Path
import time
import uuid

from community.grants import FIELDS, WIDTH, signature
from warehouse import tables, workspace
from warehouse.transaction import replace
from warehouse.util import identity, parse_qty

TTL = 86400
CACHE = ".friends-offline.bin"
ORIGIN = ".catalog-id"


def origin(root, create=False):
    target = Path(root)/ORIGIN
    if not target.exists():
        if not create:
            return ""
        replace(target,uuid.uuid4().hex.encode())
    return target.read_text("ascii").strip()


def _aggregate(root):
    held = workspace.reserved(workspace.read(root))
    result = {}
    skipped = 0
    for sub,rows in tables.all_tables(root).items():
        for row in rows:
            key = identity(row)
            public = key[:4]
            if not public[0] or any(len(v)>n for v,n in zip(public,WIDTH)):
                skipped += 1
                continue
            full = parse_qty(row[3])
            slot = (sub,key)
            used = min(full,held.get(slot,0))
            held[slot] = held.get(slot,0)-used
            count = full-used
            if count>0:
                result.setdefault(public,[]).append((sub,key,count,row))
    return result,skipped


def item_id(source, key):
    return signature([source, *key])


def catalog(root, level, previous=""):
    source = origin(root,True)
    groups, skipped = _aggregate(root)
    items = []
    for key, slots in sorted(groups.items()):
        row = dict(zip(FIELDS,key))
        row["id"] = item_id(source,key)
        if level>=3:
            row["available"] = sum(slot[2] for slot in slots)
            # 同一物料在多个分类时按可用量最多的分类展示一次，保留原物料标识和扣减顺序。
            counts = {}
            for sub, _, count, _ in slots:
                counts[sub] = counts.get(sub, 0) + count
            row["sub"] = min(counts, key=lambda sub: (-counts[sub], sub))
        items.append(row)
    return dict(origin=source,items=items,previous=previous), skipped


def pick(root, source, detail):
    """共享确认页只在提供方的原仓库解析物理库位。"""
    k=tuple(detail[n] for n in FIELDS)
    if not source or item_id(source,k)!=detail["item"]:
        raise ValueError("共享物料已变更，请刷新后再处理")
    slots=_aggregate(root)[0].get(k,[])
    slots=sorted(slots,key=lambda x:(-x[2],x[0],x[1]))
    if len({(s,key) for s,key,_,_ in slots})!=len(slots):
        raise ValueError("库位有重复记录，请先合并相同物料再共享")
    remaining=detail["qty"]
    picks=[]
    for sub,key,count,row in slots:
        qty=min(count,remaining)
        item=tables.item_from_row(sub,row)
        item["qty"]=str(qty)
        picks.append(dict(sub=sub,key=list(key),item=item,qty=qty))
        remaining-=qty
        if not remaining:
            break
    if remaining:
        raise ValueError(f"扣除项目预留后，此物料仅余 {detail['qty']-remaining} 件。请与好友核对后重新申请")
    return picks, signature([source,detail["offer"],picks])


def _protect(data, opening=False):
    """Windows 使用当前系统用户的 DPAPI。其他平台仅供开发，使用权限受限的文件。"""
    if os.name!="nt":
        return data
    class Blob(ctypes.Structure):
        _fields_=[("length",ctypes.c_uint32),("bytes",ctypes.c_void_p)]
    buf=ctypes.create_string_buffer(data)
    src=Blob(len(data),ctypes.cast(buf,ctypes.c_void_p))
    out=Blob()
    api=ctypes.windll.crypt32
    fn=api.CryptUnprotectData if opening else api.CryptProtectData
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(out)):
        raise OSError("本机系统账户无法读取或写入好友离线缓存")
    try:
        return ctypes.string_at(out.bytes,out.length)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.bytes))


def discard(root):
    (Path(root)/CACHE).unlink(missing_ok=True)


def remember(root, uid, result, now=None):
    """仅在持有明确离线许可时缓存允许的字段。每次联网替换，不合并旧授权。"""
    now=int(time.time() if now is None else now)
    allowed={}
    for f in result["friends"]:
        grant=f.get("received") or {}
        if f["state"]=="friends" and grant.get("cache") is True and grant.get("level",0)>=1:
            view={k:f[k] for k in ("id","display","handle","state")}
            view["received"]=dict(level=grant["level"],cache=True)
            if grant.get("level")==3 and grant.get("pickup") is True:
                # 只记录合并展示范围。离线状态不保存任何操作权限。
                view["received"]["combined"]=True
            allowed[f["id"]]=view
    if not allowed:
        discard(root)
        return
    items=[]
    for row in result["offers"]:
        owner=allowed.get(row["owner"])
        if not owner or row["owner"]==uid:
            continue
        tier=owner["received"]["level"]
        stock=row.get("kind")=="stock"
        if (stock and tier<2) or row.get("direct"):
            continue
        entry={k:row[k] for k in ("id","owner","display","handle",*FIELDS,"kind","updated","created") if k in row}
        if (not stock or tier>=3) and "available" in row:
            entry["available"]=row["available"]
        if stock and owner["received"].get("combined") and row.get("sub"):
            entry["sub"]=row["sub"]
        items.append(entry)
    payload=dict(viewer=uid,saved=now,friends=list(allowed.values()),offers=items)
    target=Path(root)/CACHE
    try:
        replace(target,_protect(json.dumps(payload,ensure_ascii=False).encode()))
        if os.name!="nt":
            target.chmod(0o600)
    except Exception:
        discard(root)
        raise


def recall(root, uid, now=None):
    now=int(time.time() if now is None else now)
    target=Path(root)/CACHE
    empty=dict(friends=[],loans=[],offers=[],expires=0)
    if not target.is_file():
        return empty
    try:
        data=json.loads(_protect(target.read_bytes(),True))
        if data["viewer"]==uid and 0<=now-data["saved"]<TTL:
            return dict(friends=data["friends"],loans=[],offers=data["offers"],
                        expires=data["saved"]+TTL,saved=data["saved"])
    except (KeyError,OSError,TypeError,ValueError):
        pass
    discard(root)
    return empty
