"""通过 PartsStudio 官方随包 CLI 对接。只访问选择的本机安装，不读取或复制其凭据。"""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from uuid import uuid4

from warehouse.util import units


def home(c):
    path = c.settings.get("studio_dir") or os.environ.get("PARTS_STUDIO_HOME")
    hint = Path(c.app_dir) / "parts-studio.txt"
    if not path and hint.exists():
        path = hint.read_text(encoding="utf-8-sig").strip()
    if not path:
        raise ValueError("请在采购页选择 PartsStudio 软件目录")
    base = Path(path).resolve()
    if not (base / "launcher.mjs").is_file() or not (base / "runtime/node.exe").is_file() or not (base / "skills/parts-workbench-shopping/scripts/call.mjs").is_file():
        raise ValueError("未找到 PartsStudio 的随包接口，请选择含 launcher.mjs 的目录")
    return base


def call(base, tool_name, **payload):
    args = [str(base / "runtime/node.exe"), str(base / "skills/parts-workbench-shopping/scripts/call.mjs"),
            "--home",str(base),"--name",tool_name]
    with tempfile.TemporaryDirectory(prefix="parts-bridge-") as folder:
        p = Path(folder) / "args.json"
        p.write_text(json.dumps(payload,ensure_ascii=False),encoding="utf8")
        try:
            output = subprocess.run(args+["--args",str(p)],cwd=base,timeout=50,
                                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                                    capture_output=True,encoding="utf8",errors="replace")
        except subprocess.TimeoutExpired as e:
            raise ValueError("工作台未及时响应，请核对项目状态再重试") from e
        if output.returncode:
            raise ValueError((output.stderr or "请启动 PartsStudio 并检查外部 Agent 接入")[:240])
        data = json.loads(output.stdout)
        if data.get("status") in ("unsupported","error","failed","rejected") or data.get("error"):
            raise ValueError(str(data.get("message") or data.get("error") or data["status"])[:240])
        return data


def _variants(cat, value):
    from decimal import Decimal
    scales = {
        "capacitor":[("pF",1),("nF",1000),("uF",10**6),("mF",10**9),("F",10**12)],
        "inductor":[("nH",1),("uH",1000),("mH",10**6),("H",10**9)],
        "resistor":[("mΩ",.001),("Ω",1),("kΩ",1000),("MΩ",10**6)]
    }
    # 工作台的 query 采用子串匹配，值类元器件必须用结构化 values 去掉 10kΩ → 510kΩ 等误命中。
    return [format((Decimal(str(value))/Decimal(str(scale))).normalize(),"f")+symbol for symbol, scale in scales[cat]]


def _details(base, codes):
    parts = {}
    for i in range(0,len(codes),40):
        batch = codes[i:i+40]
        parts.update({p["code"]:p for p in call(base,"get_part_details",codes=batch)["parts"]})
    return parts


def purchase_quantities(part, qty):
    """候选、提交预览和用券试算共用同一份采购约束。"""
    source = part.get("dataSource") or {}
    multiple = part.get("quantityMultiple") or part.get("splitRatio")
    if (not part.get("minBuy") or not multiple or source.get("minimumQuantityKnown") is False or
            (source.get("kind") == "brand" and source.get("minimumQuantityKnown") is not True)):
        raise ValueError("起购量或采购倍数未知")
    minimum = units(part["minBuy"], "起购量")
    multiple = units(multiple, "采购倍数")
    planned = ((max(qty, minimum) + multiple - 1) // multiple) * multiple
    if planned > 10_000_000:
        raise ValueError("合并后的实购量过大")
    return minimum, multiple, planned


def check_part(need,p):
    from warehouse import withdraw_match as match
    name = str(need.get("name") or "").strip()
    cat = match.category_of(need)
    want = match.norm_value(cat,name)
    actual = match.norm_value(cat,p.get("value") or p.get("name") or "")
    desc = " ".join(str(p.get(k) or "") for k in ("code","name","value","tolerance","voltage"))
    blocks, warnings = match._requirements(need,[p["model"],p["brand"],p["package"],"","","",desc],
                                          actual_code=match.explicit_code(p.get("code")))
    if want:
        actual_cat = match.candidate_category(p.get("name"), p.get("category"), p.get("value"))
        if actual_cat and actual_cat != cat:
            blocks.append("元件类型不同")
        elif not actual:
            warnings.append("缺少标称值")
        elif want != actual:
            blocks.append("标称值不符")
    elif name and match._norm_name(name) not in (match._norm_name(p["model"]),match._norm_name(p["code"])):
        warnings.append("型号不同")
    pkg, actual_pkg = need.get("package"), p.get("package")
    if pkg and actual_pkg and not match.pkg_match(pkg, actual_pkg):
        blocks.append("封装不符")
    elif not pkg or not actual_pkg:
        warnings.append("请核对封装")
    qty = units(need.get("qty") or 1)
    try:
        minimum, multiple, planned = purchase_quantities(p, qty)
    except ValueError as exc:
        minimum = multiple = planned = None
        blocks.append(str(exc))
    else:
        if p.get("stock") is None or int(p["stock"])<planned:
            warnings.append("历史库存不足或未知")
    exact_model=bool(name and match._norm_name(name) in (match._norm_name(p.get("model")),match._norm_name(p.get("code"))))
    return dict(planned=planned, minBuy=minimum, quantityMultiple=multiple,
                sameModel=exact_model, rank=2 if blocks else 1 if warnings else 0,
                note="，".join(blocks+warnings) or "主要参数相符")


def search(base, query, need=None):
    from warehouse import withdraw_match as match
    q = str(query or "").strip()
    if not q:
        raise ValueError("请输入料号或 C 编码")
    need = need or {"name":q}
    if re.fullmatch(r"C\d{3,12}",q.upper()):
        codes=[q.upper()]
    else:
        filters = dict.fromkeys("category brandIds packages values tolerancePct minVoltage inStock excludeCodes".split())
        cat = match.infer_value_cat(q)
        value = match.norm_value(cat,q)
        if value:
            filters.update(values=_variants(cat,value[1]))
            pkg = match.normalized_package(need.get("package"))
            if re.fullmatch(r"\d{4}",pkg):
                filters["packages"]=[pkg]
        found = call(base,"search_components",query="" if value else q,filters=filters,cursor=None,limit=40)["parts"]
        codes=[row["code"] for row in found]
    parts = []
    for part in _details(base,codes).values():
        fit = check_part(need,part)
        parts.append(dict(part, fit=fit, minBuy=fit["minBuy"], quantityMultiple=fit["quantityMultiple"]))

    def order(p):
        fit, unit = p["fit"], p.get("unit")
        planned = fit["planned"]
        enough = planned is not None and int(p.get("stock") or 0) >= planned
        cost = planned * float(unit) if planned is not None and unit is not None else float("inf")
        return fit["rank"], not fit["sameModel"], not enough, cost, p["code"]
    return sorted(parts, key=order)


def review(base, payload, *, pricing=None):
    """只读取本地报价，核对实际编码和需求后才允许在工作台创建项目。"""
    import hashlib
    changes = {}
    rows = payload.get("items") or []
    for row in rows:
        code = str(row.get("code") or "").strip().upper()
        if not re.fullmatch(r"C\d{3,12}",code):
            raise ValueError("请先给每个待配单物料选择立创 C 编码")
        changes[code] = changes.get(code,0)+units(row.get("qty"))
    if not changes or len(changes)>100:
        raise ValueError("单次配单支持 1 到 100 种已选编码")
    parts = _details(base,list(changes))
    checks=[]
    for row in rows:
        code = str(row["code"]).strip().upper()
        p = parts.get(code)
        if not p:
            raise ValueError(f"无法在本机目录确认 {code}，请先重新匹配")
        fit=check_part(dict(row,code=code,qty=changes[code]),p)
        checks.append({"need":row.get("name",""),"qty":units(row["qty"]),
                      **{k:p.get(k) for k in ("code","model","name","package","brand","stock")},
                      **fit})
    binding=hashlib.sha256(json.dumps([payload.get("name"),rows,checks],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    result=dict(lines=checks,distinct=len(changes),digest=binding,changes=changes,blocked=any(r["rank"]==2 for r in checks))
    if pricing is not None and not result["blocked"]:
        from warehouse import estimate
        result["quote"]=estimate.estimate(rows,parts,*pricing)
    return result


def validate_version(base, project, version):
    current=next((x for x in call(base,"list_projects")["projects"] if x["id"]==project),None)
    if not current or current.get("version")!=version:
        raise ValueError("PartsStudio 项目已经变化，请重新读取已保存清单再登记")


def ident():
    return str(uuid4())


def transfer(base, payload, staging=False):
    """新项目只创建待确认方案。已有项目只读回实际保存的清单。"""
    if staging:
        checked = review(base,payload)
        if checked["blocked"]:
            raise ValueError("存在明确的参数冲突或起购量未知，请重新匹配料号")
        if checked["digest"]!=payload.get("digest"):
            raise ValueError("清单或工作台数据已改变，请重新核对")
        changes = checked["changes"]
        name = str(payload.get("name") or "TuangParts 缺料").strip()[:64]
        req = str(payload.get("request_id") or "")
        if not re.fullmatch(r"[A-Za-z0-9-]{12,80}",req):
            raise ValueError("缺少配单请求编号")
        p = call(base,"create_project", name=name,requestId=req)["project"]
        message = "TuangParts 选定的采购需求，预览后待人工确认。"
    else:
        p = next((p for p in call(base,"list_projects")["projects"] if p["id"]==payload.get("id")),None)
        if not p:
            raise ValueError("项目不存在，请刷新列表")
        message = "读取当前已保存的采购明细，准备核对实收数量。"
    t = call(base,"open_task",projectId=p["id"],version=p["version"],batchId=None,
             userMessage=message,clientName="TuangParts",requestId=ident())
    def task(tool,**params):
        res = call(base,tool,taskId=t["taskId"],callId=ident(),input=params)
        if res.get("status") != "ok":
            raise ValueError(str(res.get("message") or res.get("status")))
        return res["result"]
    warning = ""
    risk = None
    try:
        project = task("get_project")
        bind = project["binding"]
        preview = None
        if staging:
            batch = project["project"]["batches"][0]["id"]
            edits = [dict(kind="add",itemId=None,batchId=batch,code=code,qty=qty,targetBatchId=None,name=None)
                     for code,qty in changes.items()]
            preview = task("preview_edit",binding=bind,basePreviewId=None,changes=edits)["previewId"]
        result = task("get_shopping_list",binding=bind,previewId=preview,batchId=None)
        if result.get("items"):
            try:
                analysis=task("analyze_purchase_risk",binding=bind,previewId=preview,
                              budgetCents=None,shippingReserveCents=None)
                risk=project_risk(analysis,bind,preview,result["batches"])
            except (ValueError,TypeError,KeyError,OSError,AttributeError):
                warning = "未取得本次降价分析，请核对是否跨批重复用券，或从「立创领券」单独试算。"
        if staging:
            stage = task("stage_proposal",binding=bind,previewId=preview,sourceTurnId="current")
            if stage.get("status")!="staged":
                raise ValueError("未生成待确认方案，请到 PartsStudio 检查")
    finally:
        try:
            call(base,"close_task",taskId=t["taskId"],summary="TuangParts 结束本次操作，未应用方案或下单。")
        except Exception:
            warning += "工作台任务关闭未确认，请在工作台核对"
    return dict(project=p["id"], version=bind["projectVersion"], name=p["name"],staged=staging,preview=preview,items=result["items"],
                amount=sum(x["payCents"] for x in result["batches"]),warning=warning,risk=risk)


def project_risk(analysis,binding,preview,batches):
    """保留工作台原始配单的用券范围与批次，不把公开券当作个人已领券。"""
    if analysis["binding"]!=binding or analysis.get("previewId")!=preview:
        raise ValueError("工作台报价已变更")
    b=analysis["baseline"]
    if b.get("duplicateCouponIds") or b["totals"]["payCents"]!=sum(x["payCents"] for x in batches):
        raise ValueError("请核对重复用券或方案金额变化")
    nonempty=[x for x in batches if x.get("items")]
    ids={x["id"] for x in nonempty}
    if any(m["batchId"] not in ids for m in analysis["margins"]):
        raise ValueError("批次不匹配")
    return dict(batches=[dict(id=x["id"],name=x["name"],payCents=x["payCents"],
                             goodsCents=x["goodsCents"],discountCents=x["discountCents"],
                             margins=[m for m in analysis["margins"] if m["batchId"]==x["id"]])
                         for x in nonempty],
                scenarios=analysis["scenarios"],quotedCents=b["totals"]["payCents"],
                noCouponCents=b["totals"]["goodsCents"],withinBindingLimit=b["withinBindingLimit"],
                reachesShippingAmount=any(x["payCents"]>=990 for x in nonempty),
                warning=analysis.get("warning",""))
