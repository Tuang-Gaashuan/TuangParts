"""桌面项目摘要、助手、MCP 共用的备料视图。仅按标识关联，旧任务独立保留。"""
from warehouse import bom_lists, project_credit


def current(root, data, *, simulate=False):
    """一份待补领代表一个批次。仅在另有预留或显式试算时同时展示原项目。"""
    linked = set()
    if not simulate:
        for ref, task in data.get("remaining", {}).items():
            pid = task.get("projectId", "")
            linked.add(pid)
            yield dict(id="", name=task["name"], items=task["items"], copies=1,
                       held=False, remaining=ref, projectId=pid,
                       batchId=project_credit.batch_id(data, {"remaining":ref})), None
    for saved in bom_lists._all_xlsx(root):
        pid = saved["id"]
        hold = data.get("holds", {}).get(pid)
        if pid in linked and not hold:
            continue
        source = hold or saved
        yield dict(id=pid, name=saved["name"], items=source["items"], copies=source.get("copies",1),
                   held=bool(hold), remaining="", projectId=pid,
                   batchId=project_credit.batch_id(data, {"id":pid})), saved


def lookup_id(b):
    # 老任务及未保存的临时单没有项目 ID，仍可从只读接口逐单检查。
    return b["projectId"] or "remaining:" + b["remaining"]


def choose(root, data, ident, copies=None, remaining=None):
    if remaining and copies is not None:
        raise ValueError("待补领为本批未领总量，不能另设套数。试算原项目请仅指定项目与套数")
    options = [(b, saved) for b, saved in current(root, data, simulate=copies is not None)
               if lookup_id(b)==ident and (remaining is None or b["remaining"]==remaining)]
    if not options:
        raise ValueError("未找到所选项目或待补领任务，请重新列出本机 BOM")
    if len(options)>1:
        raise ValueError("该项目有多个进行中的批次，请指定 remaining 检查待补领，或指定 copies 试算完整项目")
    b, saved = options[0]
    if copies is not None:
        b.update(copies=copies, simulation=True)
    return b, saved
