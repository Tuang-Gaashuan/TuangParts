"""Excel 兼容写入。先持久化旧文件，再写业务文件和账本，最后移除恢复标记。"""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import threading
import uuid
import zipfile

from warehouse import tables, bom_lists

JOURNAL = ".tuangparts-recovery.zip"
STATE = "workspace.json"
WORKFLOW_ORDERS = ".market/workflow_orders.json"
WRITE_LOCK = threading.RLock()


@contextmanager
def local(root):
    """仅保护仓库事务，外部网络请求在调用方释放锁后发出。"""
    with WRITE_LOCK, writer(os.path.abspath(root)):
        yield


def replace(path, data):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def writer(root):
    """SQLite 只负责跨进程互斥。持锁时完成读、改、写及上一次异常退出后的恢复。"""
    Path(root).mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(str(Path(root) / ".tuangparts-lock.sqlite"), timeout=15)
    try:
        db.execute("BEGIN EXCLUSIVE")
        recover(root)
        yield
    finally:
        db.close()


def recover(root):
    folder = Path(root).resolve()
    journal = folder / JOURNAL
    if not journal.exists():
        return
    inventory = {Path(tables.path(folder, s)).resolve() for s in tables.physical_subs() + [tables.UNCAT]}
    with zipfile.ZipFile(journal) as z:
        for name in z.namelist():
            op, rel = name.split("/", 1)
            dst = (folder / rel).resolve()
            is_bom = dst.parent == folder / bom_lists.DIR_NAME and dst.suffix.lower() == ".xlsx"
            managed = dst in (folder / bom_lists.LEGACY_NAME, folder / "品牌库.xlsx") or (
                dst.parent==folder/"采购清单" and dst.name.startswith("采购清单-") and dst.suffix in (".txt",".json"))
            if op not in ("file", "absent") or not dst.is_relative_to(folder) or not (
                dst in inventory or is_bom or managed or dst in (folder / STATE, folder / "ledger.jsonl", folder / WORKFLOW_ORDERS)
            ):
                raise ValueError("恢复清单有未知路径，请保留恢复包并核对")
            if op == "absent":
                dst.unlink(missing_ok=True)
            else:
                data = z.read(name)
                if not dst.exists() or dst.read_bytes() != data:
                    replace(dst, data)
    journal.unlink()
    tables._CACHE.pop(str(root), None)


@contextmanager
def protect(root, paths):
    paths = tuple(paths)
    folder = Path(root).resolve()
    folder.mkdir(exist_ok=True, parents=True)
    journal = folder / JOURNAL
    if journal.exists():
        raise ValueError("存在待恢复的操作，请重新打开仓库")
    temp = folder / (JOURNAL + ".tmp")
    try:
        with temp.open("wb") as out:
            with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
                for p in set(map(Path, paths)):
                    rel = p.resolve().relative_to(folder).as_posix()
                    if p.exists():
                        z.write(p, "file/" + rel)
                    else:
                        z.writestr("absent/" + rel, b"")
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, journal)
        try:
            yield
            journal.unlink()
        except BaseException:
            recover(root)
            raise
    finally:
        temp.unlink(missing_ok=True)
        tables.invalidate(root, paths)
