# -*- coding: utf-8 -*-
"""4.x 遗留的撤回快照 / undo 日志 / 活动日志：打包进 data/backups 后删除（5.0 只认账本）。"""
import os
import shutil

from warehouse.util import backup_zip

LEGACY = ("撤回日志", "undo_log.jsonl", "activity_log.jsonl")


def run(data_dir: str) -> str:
    found = [os.path.join(data_dir, n) for n in LEGACY if os.path.exists(os.path.join(data_dir, n))]
    if not found:
        return ""
    bk = backup_zip(data_dir, "legacy", found)
    for p in found:
        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    return bk
