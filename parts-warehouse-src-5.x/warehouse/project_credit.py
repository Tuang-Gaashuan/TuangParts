"""本机按备料批次核销好友实领。好友服务只接收领用请求，项目内容留在本机。"""
from collections import defaultdict
import re
from uuid import uuid4

from warehouse import bom_lists, shared_view, withdraw_match, workspace
from warehouse.util import units


def batch_id(data, b):
    if b.get("remaining"):
        task = data.get("remaining", {}).get(b["remaining"], {})
        return task.get("batchId") or b["remaining"]
    if b.get("id"):
        return data.get("projectBatches", {}).get(b["id"], "project-" + b["id"])
    draft = b.get("draftId")
    if isinstance(draft, str) and re.fullmatch("[a-f0-9]{32}", draft):
        key = "draft-" + draft
        if key in data.get("projectBatches", {}).values() or key in data.get("closedDrafts", {}):
            raise ValueError("此临时需求已保存或结单，请重新打开项目")
        return key
    return ""


def adopt_draft(root, b, pid):
    """临时表先领料或加入采购，再保存时保持本批关联。"""
    data = workspace.read(root)
    batch = batch_id(data, b)
    if batch:
        data.setdefault("projectBatches", {})[pid] = batch
        workspace.save(root, data)


def _identity(item):
    return [str(item.get(k) or "").strip() for k in ("name", "brand", "package", "spec", "refs")] + [
        withdraw_match.item_code(item)]


def apply_credits(root, b, rows, copies, data=None):
    if data is None:
        data = workspace.read(root)
    batch = batch_id(data, b)
    task = data.get("remaining", {}).get(b.get("remaining"), {})
    indices = task.get("rootIndices", range(len(rows)))
    credits = defaultdict(list)
    for rid, entry in data.get("projectCredits", {}).items():
        if batch and entry["batchId"] == batch and not entry.get("used"):
            credits[entry["rootIndex"]].append((rid, entry))
    for i, row in enumerate(rows):
        row["friendQty"] = 0
        for rid, entry in credits[indices[i]]:
            if entry["material"] != _identity(row["item"]):
                row["creditWarning"] = "物料已变更，原好友领用未抵扣"
                continue
            count = min(entry["qty"], row["unit"] * copies - row["friendQty"])
            if count:
                row.setdefault("friendReceipts", {})[rid] = count
                row["friendQty"] += count
            if count < entry["qty"]:
                row["creditWarning"] = "实领超过本次需求，余量不会转到下一批"


def prepare(root, session, binding, payload):
    """仅接受当前方案中完全匹配的缺口。实际扣减、权限和可用量由好友服务再次核实。"""
    from warehouse import planning
    if payload["mode"] != "share" or not isinstance(binding, dict):
        raise ValueError("只有已拿到的直接共享物料可以计入项目")
    view = shared_view.current(session)
    offer = next((o for o in (view or {}).get("offers", []) if o.get("pickup")
                  and (o.get("kind") or "box") == payload["kind"] and o["id"] == payload["id"]
                  and o["owner"] == payload["owner"]), None)
    if not offer or view["offline"]:
        raise ValueError("请刷新好友库存后重新选择")
    if binding.get("id"):
        saved = bom_lists.get_list(root, binding["id"])
        if not saved or saved["items"] != binding.get("items") or (
                binding.get("revision") and bom_lists.revision(saved) != binding["revision"]):
            raise ValueError("请先保存或重新打开当前项目，再关联领用")
    plan = planning.plan(root, binding)
    i = binding.get("rowIndex")
    if (not plan["batchId"] or binding.get("digest") != plan["digest"]
            or type(i) is not int or not 0 <= i < len(plan["results"])):
        raise ValueError("备料方案已变化，请重新核料再领用")
    row = plan["results"][i]
    qty = units(payload["qty"])
    if qty > row["missing"]:
        raise ValueError("领用量超过本行缺口，请减少数量或取消计入项目")
    if withdraw_match.offer_fit(row["item"], offer)["rank"] != 0:
        raise ValueError("物料参数需要核对，无法直接抵扣项目缺口")
    return dict(batchId=plan["batchId"], rootIndex=plan["rootIndices"][i],
                material=_identity(row["item"]), qty=qty, requestId=payload["requestId"])


def record(root, receipt, entry):
    if receipt.get("state") != "completed" or receipt.get("mode") != "share" or not receipt.get("id"):
        return False
    data = workspace.read(root)
    credits = data.setdefault("projectCredits", {})
    old = credits.get(receipt["id"])
    if old:
        return all(old.get(k) == v for k, v in entry.items())
    # 服务端重放的旧回执不能补挂到另一仓库或另一项目上。
    if receipt.get("replayed"):
        return False
    credits[receipt["id"]] = entry
    data["share_revision"] = uuid4().hex
    workspace.save(root, data)
    return True


def consume_credits(op, b, result):
    data = op.state
    batch = result["batchId"]
    if b.get("id"):
        following = uuid4().hex
        data.setdefault("projectBatches", {})[b["id"]] = following
        op.flags["batchChange"] = dict(project=b["id"], before=batch, after=following)
    elif batch and not b.get("remaining"):
        data.setdefault("closedDrafts", {})[batch] = True
        op.flags["closedDraft"] = batch
    if batch:
        op.flags["batchId"] = batch
    for row in result["results"]:
        for rid, count in row.get("friendReceipts", {}).items():
            credit = data["projectCredits"][rid]
            if credit.get("used") or credit["batchId"] != batch:
                raise ValueError("好友领用回执已被使用，请重新核对")
            credit["used"] = count
            op.flags.setdefault("friendUsed", {})[rid] = count
            op.flags["linked"] = True


def reverse(op, flags):
    """仅撤销本地用途，不替好友撤销交付。后续批次已经开始时不可倒退覆盖。"""
    data = op.aux()
    change = flags.get("batchChange")
    if change:
        pid = change["project"]
        if (data.get("projectBatches", {}).get(pid) != change["after"]
                or pid in data.get("holds", {})
                or any(c["batchId"] == change["after"] for c in data.get("projectCredits", {}).values())):
            if flags.get("friendUsed"):
                raise ValueError("该项目已有后续备料，请先核对后续批次")
        else:
            data["projectBatches"][pid] = change["before"]
            op.flags["reopenedBatch"] = change
    if flags.get("closedDraft"):
        if data.get("closedDrafts", {}).pop(flags["closedDraft"], None):
            op.flags["reopenedDraft"] = flags["closedDraft"]
    for rid, count in flags.get("friendUsed", {}).items():
        entry = data.get("projectCredits", {}).get(rid)
        if not entry or entry.pop("used", None) != count:
            raise ValueError("无法还原本次好友领用，请核对回执")


def redo(op, flags):
    """重做整笔出库时重新封存本批，不能覆盖撤回后新建的预留或好友实领。"""
    change, draft = flags.get("reopenedBatch"), flags.get("reopenedDraft")
    if not change and not draft:
        return
    data = op.aux()
    batch = change["before"] if change else draft
    if any(c["batchId"] == batch and not c.get("used") for c in data.get("projectCredits", {}).values()):
        raise ValueError("撤回后本批已有好友实领，请重新核料")
    batches = data.get("projectBatches", {})
    if change:
        pid = change["project"]
        if batches.get(pid) != batch or pid in data.get("holds", {}):
            raise ValueError("撤回后项目备料已变化，请重新核料")
        batches[pid] = change["after"]
    else:
        if draft in batches.values() or draft in data.get("closedDrafts", {}):
            raise ValueError("撤回后临时需求已保存或结单，请重新核料")
        data.setdefault("closedDrafts", {})[draft] = True
