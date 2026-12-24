"""通过 PartsStudio 官方随包 CLI 对接。只访问选择的本机安装，不读取或复制其凭据。"""
import json
from pathlib import Path
import re
import subprocess
import tempfile
from uuid import uuid4

from warehouse.util import units
from warehouse.studio_install import home, release_info, identity, start, CALL


def call(base, tool_name, **payload):
    base = Path(base)
    args = [str(base / "runtime/node.exe"), str(base / CALL), "--home", str(base), "--name", tool_name]
    with tempfile.TemporaryDirectory(prefix="parts-bridge-") as folder:
        p = Path(folder) / "args.json"
        p.write_text(json.dumps(payload,ensure_ascii=False),encoding="utf8")
        for attempt in range(2):
            try:
                output = subprocess.run(args+["--args",str(p)],cwd=base,timeout=50,
                                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                                        capture_output=True,encoding="utf8",errors="replace")
            except subprocess.TimeoutExpired as e:
                raise ValueError("工作台未及时响应，请核对项目状态再重试") from e
            except OSError as e:
                raise ValueError("无法调用 PartsStudio 随包接口，请检查软件目录") from e
            if not output.returncode:
                break
            error = (output.stderr or "请启动 PartsStudio 并检查外部 Agent 接入").strip()[:240]
            # 只为可安全重试的读取请求唤起工作台。写入超时不能自动重放。
            if (attempt == 0 and tool_name in {"get_capabilities", "get_data_status", "list_projects",
                    "search_components", "get_part_details", "analyze_bom_quotes"}
                    and any(v in error for v in ("请先启动这份配单工作台", "工作台未连接", "请先启动工作台"))):
                start(base)
                continue
            raise ValueError(error)
        try:
            data = json.loads(output.stdout)
        except ValueError as e:
            raise ValueError("工作台返回异常，请检查版本和外部 Agent 接入") from e
        if not isinstance(data, dict):
            raise ValueError("工作台未返回预期的结果")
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


def _normalize_part(part):
    """兼容 PartsStudio 2.8.0 bom-v1 无 tiers 字段的扁平起购单价格式。"""
    if part.get("tiers"):
        return part
    if part.get("moqSource") != "bom":
        return part
    if part.get("priceState") == "需询价":
        return dict(part, tiers=[])
    from decimal import Decimal, InvalidOperation
    mb = part.get("minBuy")
    raw_unit = part.get("unit")
    if type(mb) is int and mb > 0 and raw_unit is not None and type(raw_unit) is not bool:
        try:
            d = Decimal(str(raw_unit))
            if d.is_finite() and d > 0:
                return dict(part, tiers=[{"ladder": mb, "priceAfterDiscount": str(d)}])
        except (InvalidOperation, ValueError):
            pass
    return dict(part, tiers=[])


def _details(base, codes):
    parts = {}
    for i in range(0,len(codes),40):
        batch = codes[i:i+40]
        # 工作台会给未收录的编码返回 {code, error} 占位行，不能当作商品继续核价。
        for p in call(base,"get_part_details",codes=batch)["parts"]:
            if (not isinstance(p,dict) or p.get("error") or p.get("code") not in batch
                    or not p.get("model") or "brand" not in p or "package" not in p):
                continue
            parts[p["code"]] = _normalize_part(p)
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
    missing = [code for code in changes if code not in parts]
    checks=[]
    for row in rows:
        code = str(row["code"]).strip().upper()
        p = parts.get(code)
        if not p:
            checks.append(dict(need=row.get("name",""), qty=units(row["qty"]), code=code,
                               model="目录未覆盖", brand="", package="", name="", stock=None,
                               planned=None, minBuy=None, quantityMultiple=None, sameModel=False,
                               rank=2, note="本机商品库未收录完整资料，请单独核价或重新匹配"))
            continue
        fit=check_part(dict(row,code=code,qty=changes[code]),p)
        checks.append({"need":row.get("name",""),"qty":units(row["qty"]),
                      **{k:p.get(k) for k in ("code","model","name","package","brand","stock")},
                      **fit})
    binding=hashlib.sha256(json.dumps([identity(base),payload.get("name"),rows,checks],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    result=dict(lines=checks,distinct=len(changes),digest=binding,changes=changes,
                covered=len(changes)-len(missing), missingCodes=missing,
                blocked=any(r["rank"]==2 for r in checks))
    if pricing is not None and not result["blocked"]:
        from warehouse import estimate
        result["quote"]=estimate.estimate(rows,estimate.bom_prices(base, rows, parts),*pricing)
    return result


def validate_version(base, project, version):
    current=next((x for x in call(base,"list_projects")["projects"] if x["id"]==project),None)
    if not current or current.get("version")!=version:
        raise ValueError("PartsStudio 项目已经变化，请重新读取已保存清单再登记")


def ident():
    return str(uuid4())


def transfer(base, payload, staging=False, *, coupon_ids=None, auto_topup=False):
    """新项目只创建待确认方案。已有项目只读回实际保存的清单。"""
    if staging:
        checked = review(base,payload)
        if checked["missingCodes"]:
            raise ValueError(f"本机商品库未覆盖 {len(checked['missingCodes'])} 种编码，请先单独核价或重新匹配")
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
    topup_applied = False
    topup_note = ""
    try:
        project = task("get_project")
        bind = project["binding"]
        preview = None
        if staging:
            batch = project["project"]["batches"][0]["id"]
            edits = [dict(kind="add",itemId=None,batchId=batch,code=code,qty=qty,targetBatchId=None,name=None)
                     for code,qty in changes.items()]
            preview = task("preview_edit",binding=bind,basePreviewId=None,changes=edits)["previewId"]
            if auto_topup:
                valid_ids = list(dict.fromkeys(
                    str(cid).strip() for cid in (coupon_ids or [])
                    if re.fullmatch(r"\d{1,40}", str(cid).strip())
                ))[:500]
                if valid_ids:
                    try:
                        res = task(
                            "preview_bom_topup",
                            binding=bind,
                            previewId=preview,
                            batchId=None,
                            options={"couponIds": valid_ids, "maxExtraCents": None},
                        )
                        report_ok = (res.get("report") or {}).get("ok") is not False
                        preview_obj = res.get("preview")
                        next_preview = (
                            (preview_obj.get("previewId") if isinstance(preview_obj, dict) else None)
                            or res.get("previewId")
                        )
                        if report_ok and isinstance(next_preview, str) and next_preview:
                            preview = next_preview
                            topup_applied = True
                            topup_note = "已按本机已领券在 PartsStudio 生成凑券预览，待人工确认后生效"
                        else:
                            issues = res.get("previewIssues") or []
                            detail = ""
                            if isinstance(issues, list) and issues:
                                first = issues[0]
                                detail = (
                                    str(first.get("message") or first.get("reason") or first)
                                    if isinstance(first, dict) else str(first)
                                )[:80]
                            topup_note = f"凑券预览未生成可用方案，已按原清单生成方案{('：' + detail) if detail else ''}"
                    except (ValueError, TypeError, KeyError, OSError):
                        topup_note = "当前 PartsStudio 未完成凑券预览，已按原清单生成方案"
                else:
                    topup_note = "本机暂无有效已领券，已按原清单生成方案"
        result = task("get_shopping_list",binding=bind,previewId=preview,batchId=None)
        if result.get("items"):
            try:
                analysis=task("analyze_purchase_risk",binding=bind,previewId=preview,
                              budgetCents=None,shippingReserveCents=None)
                risk=project_risk(analysis,bind,preview,result["batches"])
            except (ValueError,TypeError,KeyError,OSError,AttributeError):
                warning = "批次金额或用券情况未核实，暂不显示合计。请核对缺价、重复用券或从「立创领券」单独试算。"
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
                amount=risk["quotedCents"] if risk else None,warning=warning,risk=risk,
                topupApplied=topup_applied,topupNote=topup_note)


def stage_batches(base, payload):
    """在 PartsStudio 创建多批次待确认方案（每批独立对应订单/5 张券上限），不直接下单。"""
    if not isinstance(payload, dict):
        raise ValueError("请求格式不正确")
    name = str(payload.get("name") or "TuangParts 多批配单").strip()[:64]
    req = str(payload.get("request_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9-]{12,80}", req):
        raise ValueError("缺少配单请求编号")
    raw_batches = payload.get("batches")
    if not isinstance(raw_batches, list) or not 1 <= len(raw_batches) <= 9:
        raise ValueError("单次支持 1 到 9 个批次")

    norm_batches = []
    all_codes = []
    for idx, b in enumerate(raw_batches, 1):
        if not isinstance(b, dict):
            raise ValueError("批次格式不正确")
        bname = str(b.get("name") or f"第 {idx} 批").strip()[:40]
        raw_items = b.get("items") or []
        if not isinstance(raw_items, list) or not raw_items:
            raise ValueError(f"「{bname}」为空，请剔除空批次")
        merged = {}
        for row in raw_items:
            if not isinstance(row, dict):
                raise ValueError("物料行格式不正确")
            code = str(row.get("code") or "").strip().upper()
            if not re.fullmatch(r"C\d{3,12}", code):
                raise ValueError(f"「{bname}」存在无效立创编码：{code or '空'}")
            qty = units(row.get("qty"))
            merged[code] = merged.get(code, 0) + qty
        if len(merged) > 100:
            raise ValueError(f"「{bname}」超过 100 种编码，请先拆分")
        norm_batches.append({"name": bname, "items": merged})
        all_codes.extend(merged.keys())

    unique_codes = list(dict.fromkeys(all_codes))
    parts = _details(base, unique_codes)
    missing = [c for c in unique_codes if c not in parts]
    if missing:
        raise ValueError(f"本机商品库未覆盖 {len(missing)} 种编码，无法直接提交 PartsStudio：{', '.join(missing[:5])}")
    for b in norm_batches:
        for code, qty in b["items"].items():
            purchase_quantities(parts[code], qty)

    p = call(base, "create_project", name=name, requestId=req)["project"]
    t = call(base, "open_task", projectId=p["id"], version=p["version"], batchId=None,
             userMessage="TuangParts 多批次寻优方案，预览后待人工确认。",
             clientName="TuangParts", requestId=ident())

    def task(tool, **params):
        res = call(base, tool, taskId=t["taskId"], callId=ident(), input=params)
        if res.get("status") != "ok":
            raise ValueError(str(res.get("message") or res.get("status")))
        return res["result"]

    warning = ""
    risk = None
    try:
        project = task("get_project")
        bind = project["binding"]
        batch_0 = project["project"]["batches"][0]["id"]
        preview = None
        batch_ids = [batch_0]

        if len(norm_batches) > 1:
            create_changes = [
                {"kind": "create_batch", "itemId": None, "batchId": None, "code": None,
                 "qty": None, "targetBatchId": None, "name": b["name"]}
                for b in norm_batches[1:]
            ]
            preview = task("preview_edit", binding=bind, basePreviewId=None, changes=create_changes)["previewId"]
            listed = task("get_shopping_list", binding=bind, previewId=preview, batchId=None)
            listed_ids = [x["id"] for x in (listed.get("batches") or []) if x.get("id")]
            extra_ids = [bid for bid in listed_ids if bid != batch_0]
            if len(extra_ids) < len(norm_batches) - 1:
                raise ValueError("工作台未返回预期的新建批次，请到 PartsStudio 核对")
            batch_ids.extend(extra_ids[:len(norm_batches) - 1])

        edits = []
        if norm_batches[0]["name"]:
            edits.append({"kind": "rename", "itemId": None, "batchId": batch_0, "code": None,
                          "qty": None, "targetBatchId": None, "name": norm_batches[0]["name"]})
        for bid, b in zip(batch_ids, norm_batches):
            for code, qty in b["items"].items():
                edits.append({"kind": "add", "itemId": None, "batchId": bid, "code": code,
                              "qty": qty, "targetBatchId": None, "name": None})
        preview = task("preview_edit", binding=bind, basePreviewId=preview, changes=edits)["previewId"]
        result = task("get_shopping_list", binding=bind, previewId=preview, batchId=None)
        if result.get("items"):
            try:
                analysis = task("analyze_purchase_risk", binding=bind, previewId=preview,
                                budgetCents=None, shippingReserveCents=None)
                risk = project_risk(analysis, bind, preview, result["batches"])
            except (ValueError, TypeError, KeyError, OSError, AttributeError):
                warning = "多批次金额或用券情况未核实，请在 PartsStudio 内复核。"
        stage = task("stage_proposal", binding=bind, previewId=preview, sourceTurnId="current")
        if stage.get("status") != "staged":
            raise ValueError("未生成待确认方案，请到 PartsStudio 检查")
    finally:
        try:
            call(base, "close_task", taskId=t["taskId"], summary="TuangParts 结束多批次提交，未应用方案或下单。")
        except Exception:
            warning += "工作台任务关闭未确认，请在工作台核对"
    return dict(
        project=p["id"], version=bind["projectVersion"], name=p["name"], staged=True,
        preview=preview, items=result["items"], amount=risk["quotedCents"] if risk else None,
        warning=warning, risk=risk, batchCount=len(norm_batches),
    )


def project_risk(analysis,binding,preview,batches):
    """保留工作台原始配单的用券范围与批次，不把公开券当作个人已领券。"""
    from warehouse.deals import coupon_id

    if analysis["binding"]!=binding or analysis.get("previewId")!=preview:
        raise ValueError("工作台报价已变更")
    b=analysis["baseline"]
    money = ("goodsCents", "discountCents", "payCents")
    if any(type(x.get(k)) is not int or x[k] < 0 for x in batches for k in money):
        raise ValueError("批次金额不完整")
    if (b.get("duplicateCouponIds") or b.get("complete") is False or analysis.get("complete") is False or
            any(type(b["totals"].get(key)) is not int for key in ("goodsCents", "payCents")) or
            any(b["totals"][k] != sum(x[k] for x in batches) for k in money if k in b["totals"])):
        raise ValueError("请核对重复用券或方案金额变化")
    nonempty=[x for x in batches if x.get("items")]
    ids={x["id"] for x in nonempty}
    if (len(ids) != len(nonempty) or any(m["batchId"] not in ids for m in analysis["margins"])
            or b.get("orders", len(ids)) != len(ids)
            or any(x.get("goodsCents") or x.get("payCents") or x.get("discountCents")
                   for x in batches if not x.get("items"))):
        raise ValueError("批次不匹配")
    seen = {}
    for x in nonempty:
        margins = [m for m in analysis["margins"] if m["batchId"] == x["id"]]
        if (x.get("complete") is False or x.get("unknown")
                or x["goodsCents"] <= 0
                or x["goodsCents"] - x["discountCents"] != x["payCents"]
                or x.get("couponsUsed", len(margins)) != len(margins) or len(margins) > 5
                or bool(margins) != bool(x["discountCents"])):
            raise ValueError("批次金额或用券数量不符")
        items = x["items"]
        if any("amountCents" in row or "code" in row for row in items):
            if (any(type(row.get("amountCents")) is not int or row["amountCents"] <= 0 for row in items)
                    or sum(row["amountCents"] for row in items) != x["goodsCents"]):
                raise ValueError("商品行缺价或与批次金额不符")
        if any("discountCents" in m for m in margins):
            if (any(type(m.get("discountCents")) is not int or m["discountCents"] <= 0 for m in margins)
                    or sum(m["discountCents"] for m in margins) != x["discountCents"]):
                raise ValueError("优惠券抵扣额与批次不符")
        for margin in margins:
            if "couponId" not in margin and "couponsUsed" not in x and "coupons" not in b:
                # 旧版工作台只提供门槛余量和整组重复券检查结果。
                continue
            key = coupon_id(margin.get("couponId"))
            if not key or key in seen:
                raise ValueError("券号缺失或重复抵扣")
            seen[key] = x["id"]
    if "coupons" in b:
        baseline = {coupon_id(c.get("couponId")): c["batchId"] for c in b["coupons"]}
        if len(baseline) != len(b["coupons"]) or baseline != seen:
            raise ValueError("已选券号及对应批次与报价不符")
    return dict(batches=[dict(id=x["id"],name=x["name"],payCents=x["payCents"],
                             goodsCents=x["goodsCents"],discountCents=x["discountCents"],
                             margins=[m for m in analysis["margins"] if m["batchId"]==x["id"]])
                         for x in nonempty],
                scenarios=analysis["scenarios"],quotedCents=b["totals"]["payCents"],
                noCouponCents=b["totals"]["goodsCents"],
                withinBindingLimit=b["withinBindingLimit"] and len(nonempty) <= 9,
                reachesShippingAmount=any(x["payCents"]>=990 for x in nonempty),
                warning=analysis.get("warning",""))

