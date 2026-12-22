# -*- coding: utf-8 -*-
from _helper import TempData

import os
import zipfile

from warehouse import ledger, migrate


def test_migrate_legacy():
    with TempData() as d:
        os.makedirs(os.path.join(d, "撤回日志", "x"))
        open(os.path.join(d, "撤回日志", "x", "a.xlsx"), "w").close()
        for n in ("undo_log.jsonl", "activity_log.jsonl", ledger.NAME):
            open(os.path.join(d, n), "w").write("{}\n")
        bk = migrate.run(d)
        names = zipfile.ZipFile(bk).namelist()
        assert "undo_log.jsonl" in names and "activity_log.jsonl" in names and any("a.xlsx" in n for n in names)
        assert not any(os.path.exists(os.path.join(d, n)) for n in migrate.LEGACY)
        assert os.path.exists(os.path.join(d, ledger.NAME))       # 账本保留
        assert migrate.run(d) == ""


def test_ledger_clear_backs_up():
    with TempData() as d:
        ledger.append(d, "入库", [])
        bk = ledger.clear(d)
        assert os.path.exists(bk) and not os.path.exists(ledger.path(d)) and ledger.query(d) == []


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)
