"""只读试算和实际领料使用同一个分配器，所有行共享可用量。"""
import hashlib
import uuid
import json
from collections import Counter
from warehouse import withdraw_match, workspace, bom_lists, project_credit
from warehouse.inventory import Op, OpError
from warehouse.util import units, now


def selected(c, choice):
    if c["subcat"] != choice.get("subcat"):
        return False
    if choice.get("key"):
        return c["key"] == choice["key"]
    snap = choice.get("snapshot") or {}
    return all((snap.get(k) or "") == c[k] for k in ("name","brand","package","spec")) and (
        "location" not in snap or snap["location"] == c["location"])


def _slot(c):
    return c.get("subcat") or c.get("sub"), tuple(c["key"])


def _split(rows, count):
    """按件数做容量匹配。先延用原预留，缺货时沿可替换库位调整，避免贪心误报缺料。"""
    from collections import deque
    need = [r["unit"] * count for r in rows]
    # 好友实领按行归属，不能从本库再取一次，也不能跨行挪用。
    covered = [min(n, r.get("friendQty", 0)) for n,r in zip(need,rows)]
    left = [n-c for n,c in zip(need,covered)]
    order = sorted(range(len(rows)), key=lambda i: (len(rows[i]["eligible"]), i))
    options = [{_slot(c): c for c in r["eligible"]} for r in rows]
    backups = [{_slot(c): c for c in r.get("supplements", [])} for r in rows]
    free = {k:int(c["qty"]) for opts in options + backups for k,c in opts.items()}
    owners = {k:{} for k in free}

    def allocate(k, i, n):
        owners[k][i] = owners[k].get(i, 0) + n
        if not owners[k][i]:
            del owners[k][i]
        free[k] -= n
        left[i] -= n

    def augment(i):
        queue = deque([i])
        seen = {i:None}
        visited = {}
        while queue:
            cur = queue.popleft()
            for k in options[cur]:
                if k in visited:
                    continue
                visited[k] = cur
                if free[k]:
                    # 空闲库位 → 前一个需求 → 腾出所占库位，按整段最小容量一次迁移多件。
                    n = min(left[i], free[k])
                    path = []
                    while True:
                        owner = visited[k]
                        path.append((k,owner))
                        k = seen[owner]
                        if k is None:
                            break
                        n = min(n, owners[k][owner])
                    for k, owner in path:
                        previous = seen[owner]
                        if previous is not None:
                            allocate(previous,owner,-n)
                        allocate(k,owner,n)
                    return True
                for j in owners[k]:
                    if j not in seen:
                        queue.append(j)
                        seen[j] = k
        return False

    for i in order:
        for pick in rows[i].get("preferred",[]):
            k = _slot(pick)
            if k in options[i] or k in backups[i]:
                allocate(k,i,min(left[i],free[k],pick["qty"]))
    for i in order:
        for k in options[i]:
            if not left[i]:
                break
            if free[k]:
                allocate(k,i,min(free[k],left[i]))
        while left[i] and augment(i):
            pass
    # 先按原料完成整单分配，再开放逐行确认过的替代库位。两轮共用容量与预留。
    if any(backups):
        for opts, extra in zip(options, backups):
            opts.update(extra)
        for i in order:
            while left[i] and augment(i):
                pass
    result=[]
    for i, opts in enumerate(options):
        picks=[dict(sub=c["subcat"],key=c["key"],qty=owners[k][i],location=c["location"],name=c["name"])
               for k,c in opts.items() if i in owners[k]]
        result.append(dict(need=need[i], friendQty=covered[i], missing=left[i],
                           allocated=need[i]-covered[i]-left[i], picks=picks))
    return result


def _approved_supplements(match, choice):
    """用户确认的子分类和完整库存身份必须仍与实时核对的候选一致。"""
    approved = []
    extras = choice.get("supplements") or []
    if not extras or choice.get("none") or match["review"]:
        return approved
    if not isinstance(extras, list):
        raise OpError("请重新确认替代料")
    by_slot = {_slot(c): c for c in match["candidates"] if c["basis"]}
    for saved in extras:
        if (not isinstance(saved,dict) or not isinstance(saved.get("key"),list)
                or not all(isinstance(x,str) for x in saved["key"])
                or not isinstance(saved.get("subcat"),str) or saved.get("approved") is not True
                or _slot(saved) not in by_slot):
            match.update(review=True, reviewReason="有替代料已变化或未经确认，请重新核对")
            continue
        c = by_slot.pop(_slot(saved))
        if c not in match["eligible"]:
            approved.append(c)
    return approved


def _pending(data, b):
    """补领只允许更换库存选择。数量、原始行和所属项目始终以后端任务为准。"""
    ref = b.get("remaining")
    if not ref:
        return None
    task = data.get("remaining",{}).get(ref)
    rows = b.get("items")
    if (not task or b.get("id") or units(b.get("copies",1)) != 1
            or not isinstance(rows,list) or len(rows)!=len(task["items"])
            or any(not isinstance(r,dict) or not isinstance(r.get("selected",{}),dict)
                   or {k:v for k,v in r.items() if k!="selected"} !=
                      {k:v for k,v in original.items() if k!="selected"}
                   for r,original in zip(rows,task["items"]))):
        raise OpError("待补领内容已变化，请从项目页重新核对")
    return task


def plan(root, b, *, saved=None, data=None):
    pid = str(b.get("id") or "")
    if data is None:
        data = workspace.read(root)
    pending = _pending(data,b)
    if pid:
        if saved is None:
            saved = next((x for x in bom_lists._all_xlsx(root) if x["id"]==pid), None)
        if not saved:
            raise OpError("项目不存在，请刷新")
        bom_lists.require_resolved(saved)
    hold = data.get("holds",{}).get(pid) if pid else None
    copies = units(b.get("copies",(hold or saved or {}).get("copies",1)), "套数")
    rows = b.get("items") or []
    if not rows:
        raise OpError("请先解析物料或打开项目")
    if len(rows)>3000:
        raise OpError("单次核料最多 3000 行，请分批")
    matches = withdraw_match.match_items([r["item"] for r in rows], root, pid)
    original = hold.get("by_row", []) if hold and hold.get("items")==rows else []
    for i, (m, row) in enumerate(zip(matches, rows)):
        if i < len(original):
            m["preferred"] = original[i]
        choice = row.get("selected") or {}
        m["unit"] = units(m["item"].get("qty"), f"「{m['item'].get('name','')}」单板用量")
        if m["unit"]*copies>99999999:
            raise OpError("单行总需求超过 99,999,999 件，请分批处理")
        m["review"] = False
        if choice.get("none"):
            eligible = []
        elif choice.get("subcat"):
            bound = [c for c in m["candidates"] if selected(c,choice)]
            eligible = [c for c in bound if c["match_type"]=="exact" or (
                c["match_type"]=="similar" and choice.get("approved") is True)]
            if len(eligible) != 1:
                m["review"] = True
                if not bound:
                    m["reviewReason"] = "原选库存已用完、已移位或不可用，请重新选择"
                elif len(bound)>1:
                    m["reviewReason"] = "原选择对应多个库位，请重新指定"
                elif bound[0]["match_type"]=="blocked":
                    m["reviewReason"] = "原选物料参数冲突，请重新选择"
                else:
                    m["reviewReason"] = "替代料需要人工核对"
                eligible = []
        else:
            eligible = [c for c in m["candidates"] if c["match_type"]=="exact"]
        m["eligible"] = eligible
        m["supplements"] = _approved_supplements(m, choice)
    batch = project_credit.batch_id(data,b)
    indices = (pending or {}).get("rootIndices",list(range(len(rows))))
    project = (pending or {}).get("projectId",pid)
    project_credit.apply_credits(root,b,matches,copies,data=data)
    allocations = _split(matches,copies)
    lo, hi = 0,copies
    while lo < hi:
        test = (lo + hi + 1)//2
        if any(l["missing"] for l in _split(matches,test)):
            hi = test-1
        else:
            lo = test
    if 0 < lo < copies:
        # 部分出库至少要能组成显示的套数。先保证每行齐套，再分配剩余库存。
        for m,a in zip(matches,_split(matches,lo)):
            m["preferred"] = a["picks"]
        allocations = _split(matches,copies)
    lines = []
    used = Counter()
    for allocation in allocations:
        for pick in allocation["picks"]:
            used[_slot(pick)] += pick["qty"]
    for m, a in zip(matches, allocations):
        m.pop("eligible")
        m.pop("preferred",None)
        approved = {_slot(c): c for c in m.pop("supplements")}
        here = {_slot(p): p["qty"] for p in a["picks"]}
        m["substituted"] = sum(here.get(slot,0) for slot in approved)
        m["confirmed"] = [dict(c, available=int(c["qty"])-used[k]+here.get(k,0))
                          for k,c in approved.items()]
        m["alternatives"] = []
        m.update(a)
        if m["missing"]:
            m["supplierCode"] = withdraw_match.item_code(m["item"])
            for c in m["candidates"]:
                if not c["basis"] or _slot(c) in approved:
                    continue
                available = int(c["qty"]) - used[_slot(c)]
                if available > 0:
                    m["alternatives"].append(dict(c, available=available))
            m["alternatives"].sort(key=lambda c: -c["available"])
        lines.extend(a["picks"])
    ref = b.get("remaining") or ""
    digest = hashlib.sha256(json.dumps([pid,batch,ref,indices,copies,rows,allocations],
                                       ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    return dict(results=matches, kits=lo, copies=copies, lines=lines, digest=digest,
                projectId=project, batchId=batch, rootIndices=indices, remaining=ref,
                savedCopies=saved.get("copies",1) if saved else None,
                shortage=sum(r["missing"] for r in matches), missing_rows=sum(bool(r["missing"]) for r in matches))


def apply(root, b):
    pid = str(b.get("id") or "")
    method = b.get("action")
    if method not in ("reserve","release","issue","partial"):
        raise OpError("不支持的备料操作")
    name = str(b.get("name") or "临时 BOM")
    data = workspace.read(root)
    holds = data.setdefault("holds",{})
    pending = _pending(data,b)
    if method=="release":
        if not pid or pid not in holds:
            raise OpError("预留已释放")
        del holds[pid]
        workspace.save(root, data)
        return {"message":"已释放项目预留"}
    if pending:
        if method=="reserve":
            raise OpError("待补领任务无需重复预留")
        name = pending["name"]
    saved = bom_lists.get_list(root,pid) if pid else None
    if b.get("revision") and saved and b["revision"]!=bom_lists.revision(saved):
        raise OpError("项目已在其他窗口修改，请重新打开后核对")
    if pid and not saved:
        raise OpError("项目不存在，请刷新")
    if pid:
        name = saved["name"]
    result = plan(root,b,saved=saved,data=data)
    if result["digest"] != b.get("digest"):
        raise OpError("库存或需求已改变，请重新核料后确认")
    if saved and saved["items"]!=[dict(r,selected=r.get("selected") or {}) for r in b.get("items")]:
        raise OpError("项目内容已变更，请先保存或重新打开")
    if method=="reserve":
        if not saved or not result["lines"]:
            raise OpError("请先保存项目并匹配可用库存")
        holds[pid] = dict(name=name, lines=result["lines"], by_row=[r["picks"] for r in result["results"]], copies=result["copies"],time=now(),items=b["items"])
        workspace.save(root,data)
        return {"message":"已预留可用物料"}
    if pid in holds and (b["items"]!=holds[pid]["items"] or result["copies"]!=holds[pid]["copies"]):
        raise OpError("与预留版本不同，请先释放或更新预留")
    if result["shortage"] and method != "partial":
        raise OpError("库存不足，无法整单出库")
    if not result["lines"] and not any(r["friendQty"] for r in result["results"]):
        raise OpError("没有可领用的库存")
    op = Op(root, "出库", f"BOM · {name} × {result['copies']}" + ("（部分领料）" if result["shortage"] else ""), "bom")
    previous_hold = holds.pop(pid,None)
    if previous_hold:
        op.flags.update(hold_before={pid:previous_hold},linked=True)
    op.state = data
    project_credit.consume_credits(op,b,result)
    if result["shortage"]:
        outstanding = uuid.uuid4().hex
        missing = [i for i,r in enumerate(result["results"]) if r["missing"]]
        data.setdefault("remaining",{})[outstanding] = dict(
            name=name, time=now(), projectId=result["projectId"], batchId=result["batchId"] or outstanding,
            rootIndices=[result["rootIndices"][i] for i in missing],
            items=[dict(item=dict(b["items"][i]["item"],qty=str(result["results"][i]["missing"])),
                        selected=b["items"][i].get("selected") or {}) for i in missing])
        op.flags.update(remaining=outstanding, linked=True)
    if b.get("remaining"):
        ref = b["remaining"]
        if ref not in data.get("remaining",{}):
            raise OpError("余料任务已处理，请刷新")
        op.flags.update(pending_before={ref:data["remaining"].pop(ref)},linked=True)
    for line in result["lines"]:
        op.adjust(line["sub"],line["key"],-line["qty"])
    return {"record":op.commit(), "message":"已部分领料，未领部分保存在项目页" if result["shortage"] else "已整单领料"}
