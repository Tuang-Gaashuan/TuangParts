"""将型号检索、用户确认的补码和报价复用分开。只读分析不改原采购需求。"""
import json
from pathlib import Path
import re

from warehouse import checkout, deals, studio, withdraw_match, workflow_quotes
from warehouse.util import units


def _model(value):
    return value.strip() if isinstance(value, str) else ""


def is_mpn(value):
    """避免把 10k、100nF、封装及自然语言备注当作明确的制造商型号。"""
    value = _model(value)
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9()_.,+/#%\-]{2,119}", value)
                and withdraw_match._model_like(value)
                and not re.fullmatch(r"\d+(?:\.\d+)?(?:k|M|R|V|mW|W|A|mA|MHz|kHz|Hz)", value, re.I))


def check_model(row, part):
    actual = _model(part.get("model"))
    confirmed = _model(row.get("confirmedModel"))
    if confirmed and confirmed.casefold() != actual.casefold():
        return f"清单确认的是 {confirmed}，当前编码返回 {actual or '未知型号'}，请重新核对"
    # 同码多行在合并时也必须逐个核对原型号。
    for expected in row.get("models", [] if confirmed else [_model(row.get("name"))]):
        if is_mpn(expected) and actual and expected.casefold() != actual.casefold():
            return f"原清单型号 {expected}，当前编码返回 {actual}，请核对编码或型号"
    return ""


def _array(raw, label):
    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError):
            raise ValueError(f"{label}格式有误") from None
    if not isinstance(raw, list) or len(raw) > 10000:
        raise ValueError(f"{label}应为列表，最多 10000 项")
    return raw


def selections(cart, options):
    """按解析后的行号和原型号绑定确认，禁止覆盖已有有效编码。"""
    rows = list(cart)
    accepted, seen = [], set()
    for choice in _array(options.get("codeChoices"), "补码记录"):
        if not isinstance(choice, dict):
            raise ValueError("请检查补码记录")
        line = choice.get("line")
        code = _model(choice.get("code")).upper()
        model = _model(choice.get("model"))
        if (type(line) is not int or not 1 <= line <= len(cart) or line in seen
                or not checkout.CODE.fullmatch(code) or not model):
            raise ValueError("补码行号、型号或编码无效，请重新核对")
        row = cart[line - 1]
        expected = _model(row.get("name") or row.get("mpn"))
        confirmed = _model(row.get("confirmedModel"))
        if (checkout.CODE.fullmatch(_model(row.get("code")).upper()) or model != expected
                or (confirmed and model.casefold() != confirmed.casefold())):
            raise ValueError("补码对应的原始物料已变化，请重新核对")
        rows[line - 1] = dict(row, code=code, confirmedModel=model)
        seen.add(line)
        accepted.append(dict(line=line, code=code, model=model))
    excluded = set()
    for code in _array(options.get("excludeSubstitutions"), "保留原料号"):
        code = _model(code).upper()
        if not checkout.CODE.fullmatch(code):
            raise ValueError("请检查要保留的原料号")
        excluded.add(code)
    return rows, accepted, sorted(excluded)


def excluded_coupons(options):
    codes = {deals.coupon_id(item) for item in _array(options.get("excludeTopupCoupons"), "排除凑单券号")}
    if "" in codes:
        raise ValueError("请检查需要排除的凑单券号")
    return sorted(codes)


def _suggestion(part, source):
    return dict(code=part["code"], model=_model(part.get("model")), brand=_model(part.get("brand")),
                package=_model(part.get("package")), source=source,
                quotedAt=workflow_quotes.iso_time(part) or (part.get("dataSource") or {}).get("fetchedAt") or "")


def _same(part, model):
    return (isinstance(part, dict) and checkout.CODE.fullmatch(_model(part.get("code")))
            and model and _model(part.get("model")).casefold() == model.casefold()
            and not part.get("error") and part.get("status") != "not_found")


def suggest_cached(provider, cache, missing):
    by_model = {}
    for part in cache.values():
        model = _model(part.get("model"))
        if _same(part, model):
            by_model.setdefault(model.casefold(), []).append(_suggestion(part, "立创核价"))
    # 上传大量无编码物料时不逐行启动数百次目录进程。批量匹配仍可分页处理。
    queries = 0
    for row in missing:
        model = _model(row.get("name"))
        key = model.casefold()
        if key not in by_model and is_mpn(model) and queries < 10 and getattr(provider, "catalog_key", True):
            queries += 1
            try:
                matches = provider.search(model, {}, limit=12)
            except (ValueError, OSError):
                matches = []
            by_model[key] = [_suggestion(p, "PartsStudio 目录") for p in matches if _same(p, model)]
        row["suggestions"] = by_model.get(key, [])[:10]


def lookup(root, provider, payload):
    """显式查询单个型号，只取完全同型号候选。已选编码可单独复查。"""
    identity = provider.identity()
    if not isinstance(payload, dict) or payload.get("quoteSource") != workflow_quotes.source_key(root, identity):
        raise ValueError("仓库或工作台已切换，请重新分析")
    model = _model(payload.get("model"))
    code = _model(payload.get("code")).upper()
    qty = units(payload.get("qty"))
    if not model or len(model) > 120 or qty > 10_000_000 or any(ord(c) < 32 for c in model):
        raise ValueError("请核对原型号和需求数量")
    directory = Path(root) / ".market"
    if code:
        if not checkout.CODE.fullmatch(code):
            raise ValueError("请输入完整的立创 C 编码")
        found = [dict(code=code, model=model, source="立创核价")]
        warning = ""
    else:
        from warehouse import workflow_catalog
        found, warning = workflow_catalog.lookup(model, base=provider.base)
    candidates = {p["code"]: p for p in found[:10] if _same(p, model)}
    if not candidates:
        return dict(suggestions=[], warning=warning or "没有完全相符的型号，可手填 C 编码再核实")
    # 按编码复核详情并记入本仓库报价缓存，避免仅凭搜索结果对用户计价。
    requested = [dict(code=c, qty=qty) for c in candidates]
    checked, quote_note = workflow_quotes.fetch(provider, requested, identity=identity, cache_dir=directory)
    warning = "；".join(filter(None, (warning, quote_note)))
    suggestions = []
    for c, part in checked.items():
        if _same(part, model):
            suggestions.append(_suggestion(part, "立创核价"))
        elif part.get("model"):
            warning = f"{c} 对应 {part['model']}，与原型号 {model} 不一致，未采用"
    if not suggestions and not warning:
        warning = "商城未返回同型号的准确编码，请保留原型号并另行核对"
    return dict(suggestions=suggestions, warning=warning)


def match_cached(root, base, query, need):
    """复用当前工作台及仓库的报价，只在完整型号或 C 编码精确命中时补充。"""
    q = _model(query).upper()
    if not q:
        raise ValueError("请输入料号或 C 编码")
    need = need if isinstance(need, dict) and need else {"name": q}
    qty = units(need.get("qty") or 1)
    cache = workflow_quotes.read(studio.identity(base), Path(root) / ".market")
    extras = []
    for code, row in cache.items():
        if q != code and not _same(row, q):
            continue
        info = workflow_quotes.verified_line(row, qty)
        if info.get("kind"):
            continue
        # 匹配页只需要当前需求的商品字段。不能带出另一批次的原需求、链接和小计。
        part = {k: _model(row.get(k)) for k in (
            "code", "model", "brand", "name", "package", "category", "value", "tolerance", "voltage")}
        part.update(source="live", inCatalog=False, quotedAt=info["quotedAt"], minBuy=info["minimum"],
                    quantityMultiple=info["multiple"], stock=info["stock"], unit=info["unitCny"])
        fit = studio.check_part(need, part)
        problem = check_model(need, part)
        if problem:
            fit.update(rank=2, note=problem)
        extras.append(dict(part, fit=fit))
    try:
        parts = studio.search(base, query, need)
    except (ValueError, OSError):
        if not extras:
            raise
        parts = []
    known = {item["code"] for item in parts}
    parts = parts + [item for item in extras if item["code"] not in known]
    return sorted(parts, key=lambda p: (p["fit"]["rank"], not p["fit"]["sameModel"]))
