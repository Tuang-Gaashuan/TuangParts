"""补货按可用库存计算。只有明确关联的采购行抵扣待列数量。"""
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import lru_cache
import json
import os
import sys
import unicodedata

from warehouse import config, ledger, tables, workspace, withdraw_match
from warehouse.util import identity, parse_qty, units

SCOPES = ("default", "frequent", "chips", "all")
CHIPS = {"mcu", "logic", "power_mgmt", "comm_ic", "clock", "adc_dac", "led_driver",
         "memory", "isolator", "opamp"}
CHIP_SUBS = {"射频前端芯片", "无线收发芯片", "射频卡芯片", "射频功率放大器", "RF放大器",
             "射频低噪声放大器", "RF调制器和解调器", "射频开关", "触摸芯片", "电容传感IC"}
ELECTRONICS = {"capacitor", "resistor", "inductor", "diode", "transistor", "sic", "gan",
               "protection", "connector", "terminal", "switch", "rf", "opto", "optocoupler",
               "emi", "oscillator", "sensor", "relay"}


def family(sub):
    """只依据仓库分类，混合类别按子表区分。未知分类不默认提醒。"""
    owner = config.primary_owner(sub)
    if owner in CHIPS or sub in CHIP_SUBS:
        return "chip"
    if owner in ELECTRONICS and not any(word in sub for word in ("模块", "配件", "附件", "外壳")):
        return "electronic"
    return "other"


def default_limit(sub, threshold=10, chip_threshold=2):
    return chip_threshold if family(sub) == "chip" else threshold


def _usage(root):
    try:
        stamp = os.stat(ledger.path(root))
        return _recent(os.path.abspath(root), date.today(), stamp.st_mtime_ns, stamp.st_size)
    except (OSError, TypeError, ValueError, AttributeError, KeyError):
        # 损坏的旧账本不能挡住现有库存和用户设置的下限。
        return {}, {}, {}


@lru_cache(maxsize=4)
def _recent(root, today, mtime, size):
    """同一笔跨库位只计一次。只缓存汇总，换库、跨日或账本变化后重新计算。"""
    by_group, by_bin, last_empty = {}, {}, {}
    start = (today - timedelta(days=89)).isoformat()
    for record in ledger.query(root, start=start, end=today.isoformat(), limit=sys.maxsize):
        if record["status"] == "已恢复" or record.get("flags", {}).get("restored"):
            continue
        day = str(record["time"])[:10]
        try:
            date.fromisoformat(day)
        except ValueError:
            continue
        outgoing = record.get("action") == "出库" and record.get("source") in ("manual", "bom")
        seen_groups, seen_bins = set(), set()
        for d in record["details"]:
            sub, key, delta = d.get("table"), d.get("key"), d.get("delta")
            if (d["undone"] or not config.primary_owner(sub) or not isinstance(key, list)
                    or len(key) not in (4, 5) or not all(isinstance(k, str) for k in key) or not key[0]):
                continue
            group = (sub, tuple(key[:4]))
            issued = outgoing and type(delta) is int and delta < 0 and d.get("kind") in ("update", "remove")
            # 账本从新到旧，最近一次是删行、移位或共享时不推断为领空。
            last_empty.setdefault(group, issued and d["kind"] == "remove")
            if not issued:
                continue
            for stats, seen, slot in ((by_group, seen_groups, group), (by_bin, seen_bins, (sub, tuple(key)))):
                usage = stats.setdefault(slot, dict(issueCount=0, usedQty=0, lastIssued=day))
                usage["usedQty"] -= delta
                if slot not in seen:
                    usage["issueCount"] += 1
                    seen.add(slot)
    return by_group, by_bin, last_empty


def material(item):
    """与桌面采购来源一致，防止同一批次改行、换料后抵扣旧用途。"""
    fields = [item.get(k) for k in ("name","brand","package","spec")] + [withdraw_match.item_code(item)]
    return tuple(unicodedata.normalize("NFKC",str(v or "")).strip() for v in fields)


def linked(item, qty):
    """只认购物车显式来源。混合来源中任何一条无效或越量，整行都不推测用途。"""
    sources = item.get("sources")
    counted = Counter()
    if not isinstance(sources,list):
        return counted
    for source in sources:
        if not isinstance(source,dict):
            return Counter()
        n = source.get("qty")
        if type(n) is not int or not 0 < n <= qty:
            return Counter()
        qty -= n
        material = None
        if "material" in source:
            try:
                fields = json.loads(source["material"])
            except (ValueError, TypeError, RecursionError):
                return Counter()
            if not isinstance(fields,list) or len(fields)!=5 or not all(isinstance(v,str) for v in fields):
                return Counter()
            material = tuple(fields)
        if source.get("kind")=="bom":
            batch, index = source.get("batchId"), source.get("rootIndex")
            if not isinstance(batch,str) or not batch.strip() or type(index) is not int or index < 0:
                return Counter()
            counted[("bom",batch,index,material)] += n
        elif source.get("kind")=="low":
            key = source.get("lowKey")
            if not isinstance(key,str) or not key.strip():
                return Counter()
            counted[("low",key,material)] += n
        else:
            return Counter()
    return counted


def stock(root, threshold=10, *, chip_threshold=2, scope="default", pinned=False, paused=False, data=None):
    """默认按同分类下完全一致的物料合计。自定义下限优先，并独立跟踪每个库位。"""
    if scope not in SCOPES:
        raise ValueError("请选择有效的补货范围")
    data = workspace.read(root) if data is None else data
    by_group, by_bin, last_empty = _usage(root)
    reserved = workspace.reserved(data)
    staples = dict(data.get("staples", {}))
    watched = {workspace.staple_slot(r["sub"], r["key"][:4]) for r in staples.values()}
    muted = data.get("pausedStock", {})
    listed = Counter()
    for row in data.get("cart", []):
        if not isinstance(row, dict):
            continue
        try:
            listed.update(linked(row, units(row.get("qty"))))
        except ValueError:
            continue
    groups = {}
    for sub, rows in tables.all_tables(root).items():
        rule = default_limit(sub, threshold, chip_threshold)
        for raw in rows:
            key = identity(raw)
            slot = workspace.staple_slot(sub, key)
            group = workspace.staple_slot(sub, key[:4])
            entry = staples.get(slot)
            if not entry and (pinned or group in watched):
                continue
            if paused != (not entry and group in muted):
                continue
            token = slot if entry else group
            it = groups.get(token)
            if it is None:
                it = groups[token] = dict(tables.item_from_row(sub, raw), sub=sub, key=list(key),
                                          qty=0, held=0, locations=[], pinned=bool(entry),
                                          threshold=entry["threshold"] if entry else rule)
            if key not in it["locations"]:
                it["locations"].append(key)
                it["held"] += reserved.get((sub, key), 0)
            else:
                it["dup"] = True
            it["qty"] += parse_qty(raw[tables.QTY])
    if not pinned:
        # 普通料领空会删行。只恢复近期多次真实领用的电子料，绝不回写库存或沿用旧库位。
        for (sub, key), usage in by_group.items():
            if usage["issueCount"] < 2 or not last_empty[sub, key] or family(sub) == "other":
                continue
            group = workspace.staple_slot(sub, key)
            if group in groups or group in watched or paused != (group in muted):
                continue
            groups[group] = dict(sub=sub, key=list(key), qty=0, held=0, locations=[], pinned=False,
                                 name=key[0], brand=key[1], package=key[2], spec=key[3], location="",
                                 threshold=default_limit(sub, threshold, chip_threshold), depleted=True)
    if paused:
        # 即使原行删除、历史过期或清空，仍允许用户恢复自己暂停过的规格。
        for group, record in muted.items():
            if group in groups or not isinstance(record, dict):
                continue
            sub, key = record.get("sub"), record.get("key")
            if not config.primary_owner(sub) or not isinstance(key, list) or len(key) != 4:
                continue
            groups[group] = dict(sub=sub, key=key, qty=0, held=0, locations=[], pinned=False, absent=True,
                                 name=key[0], brand=key[1], package=key[2], spec=key[3], location="",
                                 threshold=default_limit(sub, threshold, chip_threshold))
    else:
        for slot, record in staples.items():
            if slot in groups:
                continue
            key = record["key"]
            groups[slot] = dict(record, qty=0, held=0, locations=[tuple(key)], name=key[0], brand=key[1],
                                package=key[2], spec=key[3], location=key[4] if len(key)>4 else "", pinned=True)
    result = []
    for it in groups.values():
        sub = it["sub"]
        kind = family(sub)
        history = by_bin if it["pinned"] else by_group
        key = tuple(it["key"] if it["pinned"] else it["key"][:4])
        usage = history.get((sub, key), dict(issueCount=0, usedQty=0, lastIssued=""))
        frequent = usage["issueCount"] >= 2 and kind != "other"
        if not (pinned or paused):
            if scope == "default" and kind == "other" and not it["pinned"]:
                continue
            if scope == "frequent" and not frequent or scope == "chips" and kind != "chip":
                continue
        it.update(**usage, family=kind, frequent=frequent, depleted=bool(it.get("depleted")))
        available = max(0, it["qty"]-it["held"])
        gap = max(0, it["threshold"]-available)
        if not (gap or pinned or paused):
            continue
        owner = config.primary_owner(it["sub"])
        keys = it.pop("locations")
        # 多库位合并时保留原库位入口。旧清单若已有多个来源，不擅自合并其用途。
        it["bins"] = [k[4] if len(k)>4 else "无库位" for k in keys]
        it["code"] = withdraw_match.item_code(it)
        slot = workspace.staple_slot(it["sub"], it["key"] if it["pinned"] else it["key"][:4])
        # 旧版普通补货按库位建来源。保留这些采购行，只在新的合并来源中补足差额。
        prior = {workspace.staple_slot(it["sub"], key) for key in keys} - {slot}
        ref = material(it)
        old = sum(listed[("low", k, None)] + listed[("low", k, ref)] for k in prior)
        n = old + listed[("low", slot, None)] + listed[("low", slot, ref)]
        it.update(available=available, gap=gap, lowKey=slot, listedQty=n, unlistedQty=max(0, gap-n),
                  targetQty=max(0, gap-old),
                  cat=config.CATEGORIES[owner][0] if owner else "", paused=paused)
        result.append(it)
    return sorted(result, key=lambda i: (not i["unlistedQty"], not i["pinned"], i["family"] == "other",
                                         -i["issueCount"], -i["usedQty"], i["available"], -i["gap"], i["name"]))


def review(items, needs, errors):
    """同料号或疑似同规格的其他用途只提示，不能直接冲抵常备下限。"""
    by_code, by_name = defaultdict(set), defaultdict(set)
    def keys(r):
        name = unicodedata.normalize("NFKC", str(r.get("name") or "")).strip()
        # 保留 m / M 等值单位的大小写。
        cat = withdraw_match.infer_value_cat(name)
        value = withdraw_match.norm_value(cat, name) if cat else None
        return (cat, value) if value else name.casefold()
    for i, r in enumerate(needs):
        if r["source"] in ("cart", "bom"):
            if r["code"]:
                by_code[r["code"]].add(i)
            if r["name"]:
                by_name[keys(r)].add(i)
    for item in items:
        possible = by_code.get(item["code"], set()).copy()
        pkg = withdraw_match.normalized_package(item.get("package"))
        for idx in by_name.get(keys(item), ()):
            r = needs[idx]
            if item["code"] and r["code"] and item["code"] != r["code"]:
                continue
            other = withdraw_match.normalized_package(r.get("package"))
            if not pkg or not other or pkg == other:
                possible.add(idx)
        projects = {needs[i]["batchId"] for i in possible if needs[i]["source"] == "bom"}
        cart = sum(needs[i]["qty"] for i in possible if needs[i]["source"] == "cart")
        other = max(0, cart-item["listedQty"])
        item.update(projectCount=len(projects), otherCartQty=other,
                    review=bool(errors or projects or other or item.get("dup") or item["depleted"]
                                or item["family"] == "other" and not item["pinned"]))
