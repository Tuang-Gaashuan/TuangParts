"""当前仓库的本机业务还原点。和可对外交换的库存 ZIP 分开。"""
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile

from warehouse import tables, transaction, ledger, workspace, brands, bom_lists, packfile

META="tuangparts-restore.json"
FOLDER=Path("backups")/"还原点"
PATTERN=r"tp-(\d{8}-\d{6}-\d{6})-(手动|清理前|还原前)\.zip"


def _scope(folder):
    return folder.name if folder.parent.name==".accounts" else "local"


def _allowed(root):
    inventory={Path(tables.path(root,s)).relative_to(root).as_posix():s
               for s in tables.physical_subs()+[tables.UNCAT]}
    files=set(inventory)|{ledger.NAME,transaction.STATE,transaction.WORKFLOW_ORDERS,bom_lists.LEGACY_NAME,"品牌库.xlsx"}
    return inventory,files


def _live(root):
    _,files=_allowed(root)
    paths=[root/name for name in files]
    paths.extend(Path(it["_path"]) for it in bom_lists._all_xlsx(str(root)))
    paths.extend(p for p in (root/"采购清单").glob("采购清单-*") if p.suffix in (".txt",".json"))
    result={}
    for p in paths:
        if p.is_file():
            if p.is_symlink() or p.resolve()!=p:
                raise ValueError("还原点只处理本仓库的普通文件，请核对 "+p.name)
            result[p.relative_to(root).as_posix()]=p
    return result


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _files(root):
    files=_live(root)
    if sum(f.stat().st_size for f in files.values())>packfile.MAX_BYTES:
        raise ValueError("业务文件合计超过 200 MB，请先退出并备份整个数据目录")
    return {k:p.read_bytes() for k,p in files.items()}


def _checksums(files):
    return {name:_hash(data) for name,data in files.items()}


def _state(files):
    state=json.loads(files.get(transaction.STATE,b"{}"))
    if not isinstance(state,dict):
        raise ValueError("仓库业务状态格式有误")
    if state.get("shares") or state.get("outbox"):
        raise ValueError("请先刷新好友共享，完成待同步记录并取回剩余物料，避免重复入库")
    return state


def _check_path(root,name,files):
    if not isinstance(name,str) or any(c in name for c in ("\\",":","\x00")):
        raise ValueError("还原点包含未知路径")
    path=root/name
    rel=Path(name)
    if (rel.is_absolute() or not path.resolve().is_relative_to(root) or path.resolve()!=path
            or (name!=transaction.WORKFLOW_ORDERS and any(p.startswith(".") or p.endswith((" ",".")) for p in rel.parts))
            or rel.as_posix()!=name):
        raise ValueError("请核对还原点文件路径")
    if name in files:
        return
    if len(rel.parts)==2:
        if rel.parts[0]==bom_lists.DIR_NAME and rel.suffix.lower()==".xlsx":
            return
        if rel.parts[0]=="采购清单" and rel.name.startswith("采购清单-") and rel.suffix in (".json",".txt"):
            return
    raise ValueError("还原点包含非仓库文件")


def _summary(root,items):
    from warehouse.workflow_ports import decode_orders, order_state
    inventory,files=_allowed(root)
    state=_state(items)
    workflow = (decode_orders(items[transaction.WORKFLOW_ORDERS]) if transaction.WORKFLOW_ORDERS in items
                else order_state(state, legacy=True))
    tabs={}
    boms=set()
    for name,raw in items.items():
        _check_path(root,name,files)
        if name in inventory:
            sub=inventory[name]
            tabs[sub]=list(packfile._inventory(sub,raw))
        elif name.startswith(bom_lists.DIR_NAME+"/"):
            bom=bom_lists._read_xlsx(io.BytesIO(raw))
            if not bom or bom["id"] in boms:
                raise ValueError("还原点含重复或无效的 BOM 清单")
            boms.add(bom["id"])
        elif name==ledger.NAME:
            for line in raw.decode("utf-8-sig").splitlines():
                if line.strip() and not isinstance(json.loads(line),dict):
                    raise ValueError("还原点的账本记录无效")
        elif name==bom_lists.LEGACY_NAME:
            json.loads(raw)
    if any(sub not in tabs for sub,_ in workspace.reserved(state)):
        raise ValueError("还原点缺少预留物料所在的库存表")
    workspace.validate(state,tabs)
    return dict(rows=sum(len(t) for k,t in tabs.items() if k!=tables.UNCAT),
                unclassified=len(tabs.get(tables.UNCAT,[])),boms=len(boms),
                holds=len(state.get("holds",{})),cart=len(state.get("cart",[])),
                receipts=sum(1 for x in state.get("arrivals",{}).values() if x),
                workflowOrders=len(workflow["orders"]),
                ledger=len(items.get(ledger.NAME,b"").splitlines()))


def _read(root,filename):
    if not isinstance(filename,str) or not re.fullmatch(PATTERN,filename):
        raise ValueError("请选择本仓库的还原点")
    path=root/FOLDER/filename
    if not path.is_file() or path.resolve()!=path:
        raise ValueError("还原点不存在")
    try:
        with zipfile.ZipFile(path) as z:
            names=z.namelist()
            if (len(names)!=len(set(names)) or META not in names or
                    sum(i.file_size for i in z.infolist())>packfile.MAX_BYTES+2*1024*1024):
                raise ValueError("还原点不完整或超过大小限制")
            meta=json.loads(z.read(META))
            if meta.get("format")!=1 or meta.get("warehouse")!=_scope(root):
                raise ValueError("只允许还原当前仓库自己的还原点")
            files={name:z.read(name) for name in names if name!=META}
            if meta.get("files")!=_checksums(files):
                raise ValueError("还原点文件校验失败，已保留当前数据")
    except (zipfile.BadZipFile,KeyError,RuntimeError,UnicodeError) as exc:
        raise ValueError("无法读取此还原点，当前数据未改动") from exc
    return files


def create(data_dir,kind="手动",*,snapshot=None):
    root=Path(data_dir).resolve()
    files=_files(root) if snapshot is None else snapshot
    if not files and kind=="手动":
        raise ValueError("当前仓库没有要保存的业务数据")
    summary=_summary(root,files)
    folder=root/FOLDER
    if folder.resolve()!=folder:
        raise ValueError("还原点目录不能指向其他位置")
    folder.mkdir(parents=True,exist_ok=True)
    name=f"tp-{datetime.now():%Y%m%d-%H%M%S-%f}-{kind}.zip"
    path=folder/name
    manifest=dict(format=1,warehouse=_scope(root),files=_checksums(files),summary=summary)
    with zipfile.ZipFile(path,"x",zipfile.ZIP_DEFLATED) as z:
        for rel,data in files.items():
            z.writestr(rel,data)
        z.writestr(META,json.dumps(manifest,ensure_ascii=False))
    _read(root,name)
    return dict(name=name,path=str(path),summary=summary)


def points(data_dir):
    root=Path(data_dir).resolve()
    folder=root/FOLDER
    if folder.resolve()!=folder:
        return []
    out=[]
    for p in sorted(folder.glob("tp-*.zip"),reverse=True):
        m=re.fullmatch(PATTERN,p.name)
        if m and p.is_file() and not p.is_symlink():
            try:
                date=datetime.strptime(m[1],"%Y%m%d-%H%M%S-%f")
            except ValueError:
                continue
            out.append(dict(name=p.name,time=date.strftime("%Y-%m-%d %H:%M:%S"),kind=m[2],size=p.stat().st_size))
    return out


def apply(data_dir,filename,digest=""):
    root=Path(data_dir).resolve()
    old=_files(root)
    incoming=_read(root,filename)
    before,after=_summary(root,old),_summary(root,incoming)
    state=_state(incoming)
    current=_state(old)
    if (state.get("share_revision")!=current.get("share_revision") or
            state.get("cloud_receipts",{})!=current.get("cloud_receipts",{})):
        raise ValueError("该还原点与当前好友交接记录不一致。为避免重复入库，请选择交接后的还原点或按实物核对库存")
    signature=_hash(json.dumps([filename,_checksums(old),_checksums(incoming)],sort_keys=True).encode())
    if not digest:
        return dict(before=before,after=after,digest=signature)
    if digest!=signature:
        raise ValueError("当前仓库或还原点已变化，请重新预览")
    # 禁止还原旧的收货凭证、旧的购物清单写入版本。服务状态不随本机文件回滚。
    state.pop("sheets",None)
    state["cart_version"]=max(state.get("cart_version",0),current.get("cart_version",0))+1
    incoming[transaction.STATE]=json.dumps(state,ensure_ascii=False,indent=2).encode()
    files=set(old)|set(incoming)
    for name in files:
        if name not in old and (root/name).exists():
            raise ValueError("目标文件名被其他文件占用，请先核对 "+name)
    backup=create(root,"还原前",snapshot=old)
    if _files(root)!=old:
        raise ValueError("文件已被其他程序修改，请重新预览")
    with transaction.protect(root,[root/k for k in files]):
        for name in sorted(files):
            path=root/name
            if name not in incoming:
                path.unlink()
            elif incoming[name]!=old.get(name):
                transaction.replace(path,incoming[name])
        if _files(root)!=incoming:
            raise ValueError("写回校验未通过，已取消还原")
    brands.invalidate(str(root))
    return dict(restored=True,backup=backup["name"],after=after)
