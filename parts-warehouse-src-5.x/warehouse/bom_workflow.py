"""可复用的 BOM 排雷、安全平替、多批用券寻优与导出工作流。

流程：
1. audit()           合并同码，核对离线库（可选拉取立创实时报价），分离整盘/缺货/缺码/未核实项；
2. find_substitutes() 仅在 PartsStudio 本地发券品牌库中匹配满足工程底线的平替料号；
3. build_plans()     生成 原始料号 / 同封装候选 / 扩展候选 三套方案，严格净省门禁与 5 券/¥9.90 拆单；
4. export_plan() / run_workflow() 绑定版本与摘要后导出两列直传 Excel、排雷补采表与操作摘要。
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from uuid import uuid4

from warehouse import checkout, deals, estimate, priced_batch, studio, transaction, workflow_matching, workflow_quotes, workflow_specs
from warehouse.util import units
from warehouse.workflow_ports import PartsStudioProvider, SCHEMA_VERSION, TuangPartsHost


def _as_provider(base_or_provider):
    """兼容传入 PartsStudio 目录路径，或任意实现了 CatalogProvider 的适配器对象。"""
    if hasattr(base_or_provider, "details") and hasattr(base_or_provider, "search"):
        return base_or_provider
    return PartsStudioProvider(base_or_provider)

LIVE_CACHE_TTL = workflow_quotes.TTL
LIVE_CACHE_MAX = workflow_quotes.LIMIT
PRACTICAL_THRESHOLD_MAX = 5000
SHIPPING_CENTS = 990
MAX_COUPONS_PER_BATCH = 5
MAX_BATCHES = 9
MAX_TOPUP_EXTRA_QTY = 2000

_LIVE_CACHE = workflow_quotes._MEMORY

_PREC_TOL_RE = re.compile(r"0\.(?:1|25|5)\s*%")
_PRECISION_MPN_RE = re.compile(r"^RT\d{4}", re.I)
_GH_PIN_RE = re.compile(r"SM0?(\d{1,2})B-GHS-TB|GH1\.25[-_ ]?(\d{1,2})P", re.I)
_BODY_DIM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)", re.I)
_CURR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(m?A)(?![a-z])", re.I)
_VOLT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*V(?![a-z])", re.I)
_PKG_SIZE_RE = re.compile(r"\b(0201|0402|0603|0805|1206|1210|2010|2512)\b")
_POWER_PKG_TOKENS = ("SON", "VSON", "QFN", "WQFN", "VQFN", "DFN", "TO-252", "TO-220", "TO-263", "PDFN", "DPAK")
_LOCKED_CAT_TOKENS = (
    "单片机", "MCU", "MPU", "SOC", "电机驱动", "DC-DC", "稳压", "LDO", "比较器", "运放",
    "CAN收发器", "监控", "复位", "I/O扩展", "模拟开关", "多路复用", "保险丝", "浪涌保护器",
    "电源连接器", "触发器",
)
_ALERT_LABELS = {
    "no_code": "缺立创编码",
    "invalid_code": "编码格式无效",
    "not_found": "本次未命中",
    "quote_error": "报价查询失败",
    "mismatch": "型号待核对",
    "unverified": "起购/报价未核实",
    "reel_moq": "整盘起购拦截",
    "short_stock": "库存不足",
    "low_stock": "低库存预警",
    "uncatalogued": "库外待报价",
}
_PLAN_META = {
    "conservative": ("原始料号", "保留原料号，按起购量、阶梯价和可用券计算。"),
    "balanced": ("同封装候选", "优先匹配同封装和基本参数的候选料，请核对规格后再使用。"),
    "aggressive": ("扩展候选", "额外考虑尺寸相近的电感，请核对焊盘间距、额定电流和高度。"),
}
_PREFERRED_BRAND_ORDER = (
    "HXY MOSFET(华轩阳电子)",
    "HC(虹成电子)",
    "FOJAN(富捷)",
    "Milliohm(毫欧)",
    "TECH PUBLIC(台舟)",
    "XINGLIGHT(成兴光)",
    "SXN(顺翔诺)",
    "JIERR(捷而瑞)",
    "SHOU HAN(首韩)",
    "XUNPU(讯普)",
    "UMW(友台半导体)",
    "GOODWORK(固得沃克)",
    "Chinocera(华瓷)",
)


def _code(value) -> str:
    return str(value or "").strip().upper()


def _to_cents(yuan) -> int:
    try:
        val = Decimal(str(yuan))
        if not val.is_finite() or val < 0:
            return 0
        return int((val * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, TypeError):
        return 0


def _tier_unit_cents(tiers: list[dict], qty: int) -> tuple[float, int]:
    """先选本档，再验证上限和单价，不能借用前一档或详情页展示价。"""
    if not isinstance(tiers, list) or not 0 < qty <= 10_000_000:
        return 0.0, 0
    chosen = None
    seen = set()
    for t in tiers:
        if not isinstance(t, dict):
            return 0.0, 0
        start = _parse_int(t.get("ladder", t.get("start")))
        if not start or start in seen:
            return 0.0, 0
        seen.add(start)
        if qty >= start and (chosen is None or start > chosen[0]):
            chosen = (start, t)
    if chosen is None:
        return 0.0, 0
    tier = chosen[1]
    if tier.get("end") is not None and qty > (_parse_int(tier["end"]) or 0):
        return 0.0, 0
    unit_val = tier.get("priceAfterDiscount", tier.get("unitPrice", tier.get("price")))
    try:
        d = Decimal(str(unit_val))
        if not d.is_finite() or not 0 < d <= 10_000_000:
            return 0.0, 0
        cents = int((d * qty * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        return float(d), cents
    except (InvalidOperation, ValueError, TypeError):
        return 0.0, 0


def _parse_int(value) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    raw = str(value).strip()
    if re.fullmatch(r"\d{1,15}", raw):
        return int(raw)
    return None


def _current_amps(text: str) -> float | None:
    m = _CURR_RE.search(text or "")
    if not m:
        return None
    val = float(m.group(1))
    return val / 1000.0 if m.group(2).lower() == "ma" else val


def _voltage_num(text: str) -> float | None:
    m = _VOLT_RE.search(text or "")
    return float(m.group(1)) if m else None


def _tolerance_pct(text: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", str(text or ""))
    return float(m.group(1)) if m else None


def _body_dims(text: str) -> tuple[float, float] | None:
    m = _BODY_DIM_RE.search(str(text or ""))
    if not m:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    return (max(a, b), min(a, b))


def _norm_pkg_family(pkg: str, model: str = "") -> str:
    s = f"{pkg} {model}".upper()
    if re.search(r"(?<!\d)0603\s*[X×*]\s*4(?!\d)", s):
        return "0603x4"
    if "SOT-23-6" in s or "SOT23-6" in s:
        return "SOT-23-6"
    if "SOT-23-5" in s or "SOT23-5" in s:
        return "SOT-23-5"
    if "SOT-353" in s or "SC-70-5" in s:
        return "SOT-353"
    if "SOT-323" in s or "SC-70" in s:
        return "SOT-323"
    if "SOT-553" in s:
        return "SOT-553"
    if "SOT-23" in s or "SOT23" in s:
        return "SOT-23"
    if "SOD-128" in s:
        return "SOD-128"
    if "SMC" in s or "DO-214AB" in s:
        return "SMC"
    if "SMB" in s or "DO-214AA" in s:
        return "SMB"
    if "SMAF" in s:
        return "SMAF"
    if "SMA" in s or "DO-214AC" in s:
        return "SMA"
    m = _PKG_SIZE_RE.search(s)
    if m:
        return m.group(1)
    return re.sub(r"[^A-Z0-9.-]", "", str(pkg or "").upper())


def _parse_value_str(text: str) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    for pat in (
        r"\b(\d+(?:\.\d+)?)\s*(pF|nF|uF|μF|mF)\b",
        r"\b(\d+(?:\.\d+)?)\s*(nH|uH|μH|mH)\b",
        r"\b(\d+(?:\.\d+)?)\s*(mΩ|kΩ|MΩ|Ω)\b",
    ):
        m = re.search(pat, s, re.I)
        if m:
            unit = m.group(2).replace("μ", "u")
            return f"{m.group(1)}{unit}"
    return ""


def _parse_ohm_exact(text: str) -> float | None:
    s = str(text or "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(mΩ|mR|MΩ|kΩ|Ω)", s)
    if not m:
        return None
    v = float(m.group(1))
    unit = m.group(2)
    return v * {"mΩ": 1e-3, "mR": 1e-3, "Ω": 1.0, "kΩ": 1e3, "MΩ": 1e6}[unit]


def _dielectric(text: str) -> str:
    s = str(text or "").upper()
    for d in ("C0G", "NP0", "X7R", "X5R", "Y5V"):
        if d in s:
            return "C0G" if d == "NP0" else d
    # 标准厂商料号介质编码兜底（华瓷 HGC/HHV、富捷 FCC、风华、三星 CL）
    m = re.search(r"\bH(?:GC|HV)\d{4}(R7|R5|CG)", s)
    if m:
        return {"R7": "X7R", "R5": "X5R", "CG": "C0G"}[m.group(1)]
    m = re.search(r"\bFCC\d{4}([BXN])", s)
    if m:
        return {"B": "X7R", "X": "X5R", "N": "C0G"}[m.group(1)]
    m = re.search(r"\b(?:0201|0402|0603|0805|1206)(CG|B|X)\d{3}", s)
    if m:
        return {"B": "X7R", "X": "X5R", "CG": "C0G"}[m.group(1)]
    m = re.search(r"\bCL\d{2}([ABC])\d{3}", s)
    if m:
        return {"B": "X7R", "A": "X5R", "C": "C0G"}[m.group(1)]
    return ""


def _led_color(text: str) -> str:
    s = str(text or "")
    if any(k in s for k in ("单闪", "-DS", "反极", "-FJ", "双色", "RGB")):
        return ""
    for color, keys in (
        ("绿", ("翠绿", "黄绿", "绿", "KT-0805G", "UGC", "SYGC")),
        ("黄", ("黄灯", "黄", "KT-0805Y", "UYC")),
        ("红", ("红灯", "红", "KT-0805R", "SURC", "URC")),
        ("蓝", ("蓝灯", "蓝", "KT-0805B", "UBC")),
        ("白", ("白灯", "暖白", "白", "KT-0805W", "UWC")),
    ):
        if any(k in s.upper() if k.isascii() else k in s for k in keys):
            return color
    return ""


def fetch_live_quotes(base, items: list[dict], *, identity: str = "",
                      cache_dir=None, force: bool = False) -> tuple[dict[str, dict], str]:
    """兼容独立引擎和命令行调用。逐批缓存，关闭窗口后无需重查已完成的批次。"""
    return workflow_quotes.fetch(_as_provider(base), items, identity=identity,
                                 cache_dir=cache_dir, force=force)


def _match_coupons_for_brand(brand: str, coupons: list[dict], brand_id="") -> list[dict]:
    if not brand:
        return []
    out = []
    for c in coupons or []:
        if c.get("blocked"):
            continue
        if deals.same_brand(c.get("brand") or "", brand):
            out.append(c)
    if not out:
        return []
    keys = [(estimate._brand_id(c.get("brandId")), deals.brand_name(c.get("brand"))) for c in out]
    if not any(k for k, label in keys) and not brand_id:
        return out
    matched, _ = estimate._coupon_brand({"brand":brand, "brandId":brand_id}, keys)
    return [c for c in out if matched and estimate._brand_id(c.get("brandId")) == matched]


def _compact_coupon(c: dict) -> dict:
    return {
        "id": str(c.get("id") or ""),
        "key": c.get("key") or f"{c.get('id')}-{c.get('brandId')}",
        "brand": c.get("brand") or "",
        "brandId": str(c.get("brandId") or ""),
        "name": c.get("name") or "",
        "threshold": int(c.get("threshold") or 0),
        "amount": int(c.get("amount") or 0),
        "condition": str(c.get("condition") or ""),
        "mark": str(c.get("mark") or "public"),
        "end": str(c.get("end") or ""),
        "categories": list(c.get("categories") or []),
    }


def _merge_cart(cart: list[dict]) -> tuple[list[dict], list[dict]]:
    """合并重复有效 C 编码，保留缺码/非法码行以便排雷。"""
    merged: OrderedDict[str, dict] = OrderedDict()
    bad_rows: list[dict] = []
    for idx, row in enumerate(cart or [], 1):
        code = _code(row.get("code"))
        qty = units(row.get("qty"), f"第 {idx} 行数量")
        meta = {
            "line": idx,
            "code": code,
            "qty": qty,
            "name": str(row.get("name") or row.get("mpn") or "").strip(),
            "confirmedModel": str(row.get("confirmedModel") or "").strip(),
            "package": str(row.get("package") or "").strip(),
            "brand": str(row.get("brand") or "").strip(),
            "spec": str(row.get("spec") or row.get("refs") or "").strip(),
        }
        if not code:
            bad_rows.append({**meta, "kind": "no_code"})
            continue
        if not checkout.CODE.fullmatch(code):
            bad_rows.append({**meta, "kind": "invalid_code"})
            continue
        meta["models"] = [meta["name"]] if meta["name"] and not meta["confirmedModel"] else []
        if code in merged:
            merged[code]["models"].extend(meta["models"])
            merged[code]["qty"] += qty
            if merged[code]["qty"] > 999_999_999:
                raise ValueError(f"第 {idx} 行同码总数量过大，请核对用量")
            if meta["confirmedModel"]:
                if merged[code]["confirmedModel"] and meta["confirmedModel"].upper() != merged[code]["confirmedModel"].upper():
                    raise ValueError(f"第 {idx} 行的 {code} 对应多个已确认型号，请核对")
                merged[code]["confirmedModel"] = meta["confirmedModel"]
            if meta["spec"] and meta["spec"] != merged[code]["spec"]:
                merged[code]["spec"] = " ".join(filter(None, (merged[code]["spec"], meta["spec"])))
            if not merged[code]["name"] and meta["name"]:
                merged[code]["name"] = meta["name"]
            if not merged[code]["package"] and meta["package"]:
                merged[code]["package"] = meta["package"]
            if not merged[code]["brand"] and meta["brand"]:
                merged[code]["brand"] = meta["brand"]
        else:
            merged[code] = meta
    return list(merged.values()), bad_rows


def _offline_line(part, qty):
    """目录存在不等于能买。保留整盘、缺货和未知起购量各自的原因。"""
    try:
        minimum, multiple, actual = studio.purchase_quantities(part, qty)
        if max(minimum, multiple) >= 500 and qty < max(50, max(minimum, multiple) // 5):
            return dict(kind="reel_moq", note=f"需求 {qty} 件，至少要买 {actual} 件，建议核对剪带或散料")
        stock = _parse_int(part.get("stock"))
        if stock is not None and stock < actual:
            return dict(kind="short_stock", stock=stock, shortage=actual - stock,
                        note=f"按起购量需 {actual} 件，目录可售 {stock} 件，可联网复核")
        line = estimate.line(part, qty)
        _, verified = _tier_unit_cents(part.get("tiers"), actual)
        if not verified or verified != line["amountCents"]:
            raise ValueError("目录当前档价格与小计不一致，请联网复核")
    except (ValueError, InvalidOperation, KeyError, TypeError, OverflowError) as exc:
        return dict(kind="unverified", note=str(exc) if isinstance(exc, ValueError) else "目录报价不完整，请联网复核")
    return dict(line, tiers=part.get("tiers") or [], stock=stock)


def audit(base, cart: list[dict], coupons: list[dict], *, fetch_live: bool = False,
          identity: str = "", cache_dir=None) -> dict:
    """按原编码依次核对目录、已查询的商城报价和用户明确要求的联网补查。"""
    valid_rows, bad_rows = _merge_cart(cart)
    provider = _as_provider(base)
    codes = [r["code"] for r in valid_rows]
    warnings = []
    try:
        offline = provider.details(codes) if codes else {}
    except (ValueError, OSError) as exc:
        warnings.append(f"工作台目录暂不可用，已保留可复核的商城报价。{str(exc)[:100]}")
        offline = {}
    offline_rows = [r for r in valid_rows if r["code"] in offline]
    if offline_rows:
        offline = provider.bom_prices(offline_rows, offline)
    local = {r["code"]: _offline_line(offline[r["code"]], r["qty"]) for r in offline_rows if r["code"] in offline}
    # 目录里有记录但没有可靠报价或可售量的商品，也可重新核价。
    pending = {r["code"]: r for r in valid_rows if r["code"] not in local or local[r["code"]].get("kind")}
    cached = workflow_quotes.read(identity, cache_dir, None if bad_rows else pending) if bad_rows or pending else {}
    if bad_rows:
        workflow_matching.suggest_cached(provider, cached, bad_rows)
        cached = {k: v for k, v in cached.items() if k in pending}
    live = dict(cached)
    if fetch_live and pending:
        fresh, warning = fetch_live_quotes(base, list(pending.values()), identity=identity, cache_dir=cache_dir)
        live.update(fresh)
        if warning:
            warnings.append(warning)

    orderable, alerts, external = [], [], []
    request_rows, refresh_rows = [], []
    matched = set(local)
    shortfall_cost = 0
    timestamps = []
    cached_count = 0

    def issue(row, kind, note, *, part=None, **extra):
        part = part or {}
        entry = dict(kind=kind, label=_ALERT_LABELS[kind], code=row["code"], line=row["line"],
                     model=row["name"] if kind == "mismatch" else (part.get("model") or row["name"]),
                     package=part.get("package") or row["package"], brand=part.get("brand") or row["brand"],
                     category=part.get("category") or "", name=part.get("name") or "", refs=row["spec"],
                     qty=row["qty"], note=note, suggestions=row.get("suggestions", []), **extra)
        if kind != "uncatalogued":
            alerts.append(entry)
        if kind != "low_stock":
            external.append(entry)

    for bad in bad_rows:
        note = ("缺少 C 编码，保留原型号，核对后可补码或外采" if bad["kind"] == "no_code" else "立创编码格式无效")
        issue(bad, bad["kind"], note)

    for row in valid_rows:
        code, qty = row["code"], row["qty"]
        remote = code in live
        p = live[code] if remote else offline.get(code, {})
        if remote:
            detail = workflow_quotes.verified_line(p, qty)
            if detail.get("kind") not in ("not_found", "quote_error"):
                matched.add(code)
        else:
            detail = local.get(code) or dict(kind="uncatalogued", note="工作台目录未收录，可按原编码联网核价")
        if code in pending and qty <= 10_000_000:
            target = refresh_rows if remote and detail.get("kind") != "quote_error" else request_rows
            target.append({"code": code, "qty": qty})
        mismatch = workflow_matching.check_model(row, p) if p.get("model") else ""
        if mismatch:
            issue(row, "mismatch", mismatch, part=p)
            continue
        if detail.get("kind"):
            shortfall_cost += detail.pop("cost", 0)
            issue(row, part=p, **detail)
            continue
        if remote and code in cached:
            cached_count += 1
        if remote and p.get("_quoteTime"):
            timestamps.append(p["_quoteTime"])
        brand = p.get("brand") or row["brand"]
        item = {
            **detail,
            "code": code,
            "model": p.get("model") or row["name"],
            "brand": brand,
            "brandId": str(p.get("brandId") or ""),
            "package": p.get("package") or row["package"],
            "category": p.get("category") or "",
            "name": p.get("name") or row["name"],
            "value": p.get("value") or _parse_value_str(p.get("name") or ""),
            "tolerance": p.get("tolerance") or "",
            "voltage": p.get("voltage") or "",
            "requested": qty,
            "source": "live" if remote else "offline",
            # 库外资料或已被在线报价修正的异常目录记录都不能静默交给工作台。
            "inCatalog": not remote,
            "refs": row["spec"],
            "matchedCoupons": [_compact_coupon(c) for c in _match_coupons_for_brand(brand, coupons, p.get("brandId"))],
        }
        if item["stock"] is not None and item["actual"] <= item["stock"] <= max(10, item["actual"] * 2):
            issue(row, "low_stock", f"可售 {item['stock']} 件，按起购量需 {item['actual']} 件，下单前请复核",
                  part=p, stock=item["stock"])
        orderable.append(item)

    return {
        "orderable": orderable,
        "alerts": alerts,
        "external": external,
        "catalogCount": len(local),
        "matchedCount": len(matched),
        "lookupCount": len(valid_rows) + len(bad_rows),
        "sourceLines": len(cart),
        "sourceQuantity": sum(r["qty"] for r in valid_rows + bad_rows),
        "offlineCount": sum(1 for x in orderable if x["inCatalog"]),
        "liveCount": sum(1 for x in orderable if not x["inCatalog"]),
        "cachedCount": cached_count,
        "quotedAt": min(timestamps, default=None),
        "quoteRequests": request_rows,
        "refreshRequests": refresh_rows,
        "uncataloguedCount": sum(1 for x in external if x["kind"] == "uncatalogued"),
        "liveWarning": "；".join(warnings),
        "baselineCents": sum(x["amountCents"] for x in orderable) + shortfall_cost,
        "shortfallCents": shortfall_cost,
    }


def _is_locked(row: dict) -> tuple[bool, bool]:
    """返回 (locked, allow_exact_single_gate)。锁定高风险器件防止误替。"""
    cat = str(row.get("category") or "")
    name = str(row.get("name") or "")
    model = str(row.get("model") or "")
    pkg = str(row.get("package") or "").upper()
    tol = str(row.get("tolerance") or "")

    # 精密薄膜电阻 (0.1% / 0.25% / 0.5% / RTxxxx)
    if _PREC_TOL_RE.search(tol) or _PREC_TOL_RE.search(name) or _PRECISION_MPN_RE.match(model) or "薄膜" in name:
        return True, False

    # 单门逻辑（如 SN74LVC1G17DBVR）只允许完全同型号同封装平替
    if re.search(r"74LVC1G\d+", model, re.I) or ("缓冲器" in cat and "1G" in model.upper()):
        return True, True

    # 74HCS 带施密特抗毛刺逻辑锁定
    if re.search(r"74HCS\d+", model, re.I):
        return True, False

    # 功率 MOSFET（>=5A 或功率封装）锁定
    if "场效应管" in cat or "MOSFET" in cat.upper():
        amps = _current_amps(name)
        if (amps is not None and amps >= 5.0) or any(tok in pkg for tok in _POWER_PKG_TOKENS):
            return True, False

    # 保险丝、大电流连接器、特殊封装
    if any(k in model.upper() for k in ("XT30", "MR30", "XT60")):
        return True, False
    if any(tok in pkg for tok in ("SOD-128", "SOT-553")):
        return True, False

    # 核心有源 IC
    if any(tok in cat for tok in _LOCKED_CAT_TOKENS):
        return True, False

    return False, False


def _search_local(base, query: str = "", *, category: str | None = None, brand_ids: list[str] | None = None,
                  packages: list[str] | None = None, values: list[str] | None = None,
                  tolerance_pct: float | None = None, min_voltage: float | None = None, limit: int = 20) -> list[dict]:
    filters = {
        "category": category,
        "brandIds": brand_ids,
        "packages": packages,
        "values": values,
        "tolerancePct": tolerance_pct,
        "minVoltage": min_voltage,
        "inStock": True,
        "excludeCodes": None,
    }
    return _as_provider(base).search(query, filters, limit=limit)


def _cand_to_line(part: dict, qty: int, coupons: list[dict], refs: str = "") -> dict | None:
    if part.get("bomProblem") or part.get("currency", "CNY") != "CNY" or not checkout.CODE.fullmatch(_code(part.get("code"))):
        return None
    try:
        mn, mult, planned = studio.purchase_quantities(part, qty)
    except ValueError:
        return None
    stock = _parse_int(part.get("stock"))
    if stock is None or stock < planned or (max(mn, mult) >= 500 and qty < max(50, max(mn, mult) // 5)):
        return None
    tiers = part.get("tiers") or []
    unit_cny, cents = _tier_unit_cents(tiers, planned)
    if cents <= 0:
        return None
    matched = [_compact_coupon(c) for c in _match_coupons_for_brand(part.get("brand") or "", coupons, part.get("brandId"))]
    return {
        "code": part["code"],
        "model": part.get("model") or part["code"],
        "brand": part.get("brand") or "",
        "brandId": str(part.get("brandId") or ""),
        "quotedAt": (part.get("dataSource") or {}).get("fetchedAt") or "",
        "package": part.get("package") or "",
        "category": part.get("category") or "",
        "name": part.get("name") or "",
        "value": part.get("value") or "",
        "tolerance": part.get("tolerance") or "",
        "voltage": part.get("voltage") or "",
        "requested": qty,
        "actual": planned,
        "minimum": mn,
        "multiple": mult,
        "unitCny": unit_cny,
        "amountCents": cents,
        "tiers": tiers,
        "stock": stock,
        "source": "offline",
        "inCatalog": True,
        "refs": refs,
        "matchedCoupons": matched,
    }


def _brand_priority(brand: str) -> int:
    for idx, name in enumerate(_PREFERRED_BRAND_ORDER):
        if deals.same_brand(brand, name):
            return idx
    return len(_PREFERRED_BRAND_ORDER)


def _match_discrete_mpn(model: str) -> str:
    up = model.upper()
    for key in ("SMBJ30CA", "SMBJ33CA", "USBLC6-2SC6", "PESD2CAN", "BSS138", "2N7002", "SS36"):
        if key in up:
            return key
    return ""


def _pick_candidates(base, row: dict, coupons: list[dict], *, exact_single_gate: bool = False) -> list[dict]:
    """针对单行返回候选平替列表（带 risk / reason / line）。"""
    qty = int(row.get("requested") or row.get("qty") or 1)
    model = str(row.get("model") or "")
    cat = str(row.get("category") or "")
    name = str(row.get("name") or "")
    pkg = str(row.get("package") or "")
    if not pkg or pkg.strip() in {"-", "未知"}:
        return []
    fam = _norm_pkg_family(pkg)
    refs = str(row.get("refs") or "")
    out: list[dict] = []

    def add_cand(part: dict, risk: str, reason: str):
        if part.get("code") == row.get("code"):
            return
        if risk == "safe" and (not fam or fam != _norm_pkg_family(part.get("package") or "")):
            return
        ln = _cand_to_line(part, qty, coupons, refs=refs)
        if not ln:
            return
        out.append({"risk": risk, "reason": reason, "line": ln, "_part": part})

    # 1. 单门施密特缓冲器：严格同型号同封装（允许纯厂商尾缀如 -HXY/-JSM/-TP/(UMW)）
    if exact_single_gate:
        base_mpn = model.strip().upper()
        for p in _search_local(base, query=base_mpn[:12], limit=15):
            pm = re.sub(r"(?:-HXY|-JSM|-TP|\(UMW\))$", "", str(p.get("model") or "").strip().upper())
            gate_groups = {"缓冲器/驱动器/收发器", "逻辑门"}
            if (base_mpn and base_mpn == pm and (p.get("category") == cat
                    or cat in gate_groups and p.get("category") in gate_groups)):
                add_cand(p, "safe", f"同型号、同封装 {fam}，跨厂商请核对电平与引脚")
        return out

    # 2. 合金电流采样电阻 (2512/1206 <= 1Ω 1%)
    if ("电流采样" in cat or "分流器" in cat) and fam in ("2512", "1206"):
        val = row.get("value") or _parse_value_str(name)
        ohm = _parse_ohm_exact(val)
        if val and ohm is not None and ohm <= 1.0:
            cands = _search_local(base, query="", category="电流采样电阻/分流器", packages=[fam], values=[val], limit=15)
            if not cands:
                cands = _search_local(base, query="", packages=[fam], values=[val], limit=15)
            for p in cands:
                ptol = _tolerance_pct(p.get("tolerance") or p.get("name") or "")
                if ptol is None or ptol > 1.0 or not workflow_specs.passive_ok(row, p, "resistor"):
                    continue
                if "电流采样" not in str(p.get("category") or "") and "合金" not in str(p.get("name") or ""):
                    continue
                add_cand(p, "safe", f"同封装 {fam} {val}，功率及精度不低于原件，请核对温漂")
        return out

    # 3. 通用 1% 贴片电阻 / 0603x4 排阻
    if "排阻" in cat or fam == "0603x4":
        val = row.get("value") or _parse_value_str(name)
        if val:
            for p in _search_local(base, query="", packages=["0603x4"], values=[val], limit=10):
                if "排阻" not in (p.get("category") or "") or not workflow_specs.passive_ok(row, p, "resistor"):
                    continue
                add_cand(p, "safe", f"同封装 0603x4 {val} 排阻")
        return out
    if cat in ("电阻", "贴片电阻", "厚膜电阻") and fam in ("0402", "0603", "0805", "1206"):
        val = row.get("value") or _parse_value_str(name)
        tol = _tolerance_pct(row.get("tolerance") or name)
        if val and (tol is None or tol >= 1.0):
            for p in _search_local(base, query="", packages=[fam], values=[val], tolerance_pct=1, limit=10):
                if (p.get("category") not in ("贴片电阻", "厚膜电阻")
                        or "厚膜" not in (p.get("name") or "")
                        or (_tolerance_pct(p.get("tolerance") or p.get("name")) or 999) > 1
                        or not workflow_specs.passive_ok(row, p, "resistor")):
                    continue
                add_cand(p, "safe", f"同封装 {fam} {val} ±1% 厚膜电阻")
        return out

    # 4. 同型号同封装分立/ESD/TVS/肖特基/小信号 MOS
    disc = _match_discrete_mpn(model)
    if disc:
        for p in _search_local(base, query=disc, limit=25):
            if workflow_specs.discrete_ok(row, p, disc, _voltage_num, _current_amps):
                add_cand(p, "safe", f"同封装 {fam}，同系列候选，请核对具体型号、电压电流额定值和特性曲线")
        return out

    # 5. 常亮 0805/0603 LED（排除单闪 -DS、反极 -FJ）
    if ("发光二极管" in cat or "LED" in cat.upper()) and fam in ("0805", "0603"):
        color = _led_color(f"{model} {name}")
        if color:
            q = {"绿": "UGC", "黄": "UYC", "红": "SURC", "蓝": "UBC", "白": "UWC"}.get(color, "")
            for p in _search_local(base, query=q, packages=[fam], limit=12):
                pname = f"{p.get('model') or ''} {p.get('name') or ''}"
                if any(bad in pname for bad in ("单闪", "-DS", "反极", "-FJ", "双色", "RGB")):
                    continue
                if _led_color(pname) != color or p.get("category") != cat:
                    continue
                add_cand(p, "safe", f"同封装 {fam} 常亮{color}光 LED")
        return out

    # 6. JST GH1.25 卧贴接插件
    pin_m = _GH_PIN_RE.search(f"{model} {name}")
    if pin_m and ("卧贴" in name or "卧贴" in pkg or "SM0" in model.upper() or "PWB" in model.upper() or "PWT" in model.upper()):
        pins = pin_m.group(1) or pin_m.group(2)
        if pins:
            for p in _search_local(base, query=f"GH1.25-{pins}P", limit=15):
                pname = f"{p.get('model') or ''} {p.get('name') or ''} {p.get('package') or ''}"
                if "卧贴" not in pname or "立贴" in pname or "胶壳" in pname:
                    continue
                if not re.search(rf"(?<!\d){pins}P(?!\d)", pname.upper()) or p.get("category") != cat:
                    continue
                add_cand(p, "safe", f"GH1.25 {pins}P 卧贴同接口")
        return out

    # 7. 通用 MLCC（电压 >= 原件、同介质、同封装）
    if "MLCC" in cat.upper() or "贴片电容" in cat:
        if fam in ("0402", "0603", "0805", "1206"):
            val = row.get("value") or _parse_value_str(name)
            orig_v = _voltage_num(row.get("voltage") or name)
            orig_d = _dielectric(f"{model} {name}")
            if val and orig_v and orig_d and _tolerance_pct(row.get("tolerance") or name) is not None:
                for p in _search_local(base, query="", packages=[fam], values=[val], min_voltage=orig_v, limit=12):
                    pd = _dielectric(f"{p.get('model') or ''} {p.get('name') or ''}")
                    pv = _voltage_num(p.get("voltage") or p.get("name") or "")
                    if orig_v and (pv is None or pv < orig_v):
                        continue
                    if (pd != orig_d and not (orig_d == "X5R" and pd == "X7R")) or "贴片电容" not in str(p.get("category") or "") \
                            or not workflow_specs.passive_ok(row, p, "capacitor"):
                        continue
                    diel_note = f"{orig_d}→{pd}" if pd != orig_d else orig_d
                    add_cand(p, "safe", f"同封装 {fam} {val} {diel_note}，耐压 ≥ {orig_v:g}V，容差不放宽")
        return out

    # 8. 高价屏蔽功率电感 -> check_footprint
    if ("功率电感" in cat or "一体成型电感" in cat) and int(row.get("amountCents") or 0) >= 1000:
        val = row.get("value") or _parse_value_str(name)
        orig_dims = _body_dims(pkg) or _body_dims(name)
        orig_current = _current_amps(name)
        if val and orig_dims and orig_current:
            code_num = ""
            m_uh = re.match(r"(\d+)uH", val, re.I)
            if m_uh:
                code_num = f"{int(m_uh.group(1)):02d}0M"
            cands = _search_local(base, query=f"0530-{code_num}" if code_num else val, limit=15)
            if not cands:
                cands = _search_local(base, query=val, limit=15)
            for p in cands:
                if (not workflow_specs.passive_ok(row, p, "inductor")
                        or not any(k in (p.get("category") or "") for k in ("功率电感", "一体成型电感"))):
                    continue
                curr = _current_amps(p.get("name") or "")
                if curr is None or curr < orig_current:
                    continue
                pdims = _body_dims(p.get("package") or "")
                if not pdims or abs(pdims[0] - orig_dims[0]) > 0.8 or abs(pdims[1] - orig_dims[1]) > 0.8:
                    continue
                add_cand(p, "check_footprint", f"{val} ≥{curr:g}A 一体成型，请核对 PCB 焊盘与周边间隙")
        return out

    return out


def _practical_coupon_face(coupons: list[dict], *, include_student: bool = False,
                           include_newcomer: bool = False) -> int:
    """只把小额实用券（门槛 ≤ ¥50）计入品牌评分，避免 1000-150 批发券扭曲选型。"""
    faces = [
        int(c.get("amount") or 0)
        for c in (coupons or [])
        if _coupon_allowed(c, include_student, include_newcomer)
        and int(c.get("threshold") or 0) <= PRACTICAL_THRESHOLD_MAX
    ]
    return max(faces, default=0)


def find_substitutes(base, orderable_lines: list[dict], alerts: list[dict], coupons: list[dict], *,
                     include_student: bool = False, include_newcomer: bool = False) -> list[dict]:
    """阶段 2：在 PartsStudio 本地发券品牌库中查找安全平替与焊盘复核平替（保留多品牌候选供联合寻优）。"""
    provider = _as_provider(base)
    targets = list(orderable_lines)
    for al in alerts:
        # 严格使用已核实的商品分类和封装，后缀本身不足以判断焊盘。
        if (al.get("kind") in ("unverified", "short_stock") and al.get("code") and al.get("model")
                and al.get("package") and al.get("category")):
            targets.append(dict(al, requested=al["qty"], amountCents=0, unverified=True, matchedCoupons=[]))

    def match(row):
        locked, allow_single = _is_locked(row)
        if locked and not allow_single:
            return []
        return _pick_candidates(provider, row, coupons, exact_single_gate=allow_single)

    installed = isinstance(provider, PartsStudioProvider) and provider.catalog_key
    if installed and len(targets) > 1:
        # 限制并发仅用于随包的只读目录检索，商城报价始终串行。
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="tp-directory") as pool:
            found = list(pool.map(match, targets))
    else:
        found = [match(row) for row in targets]
    # 详情页的展示价格不能替代 BOM 折后价。按不同的实购数量分组回查本地目录。
    if installed:
        groups = []
        for cands in found:
            for candidate in cands:
                part = candidate.pop("_part")
                qty = candidate["line"]["requested"]
                code = part["code"]
                group = next((g for g in groups if code not in g or g[code][1] == qty), None)
                if group is None:
                    group = {}
                    groups.append(group)
                group.setdefault(code, (part, qty, []))[2].append(candidate)
        for group in groups:
            parts = {code: spec[0] for code, spec in group.items()}
            rows = [dict(code=code, qty=spec[1]) for code, spec in group.items()]
            checked = provider.bom_prices(rows, parts)
            for code, (_, qty, candidates) in group.items():
                for cand in candidates:
                    cand["line"] = _cand_to_line(checked[code], qty, coupons, refs=cand["line"]["refs"])

    raw_matches: list[tuple[dict, list[dict]]] = []
    brand_hits: dict[str, int] = {}
    for row, raw in zip(targets, found):
        cands = [c for c in raw if c.get("line")]
        if not cands:
            continue
        for c in cands:
            c.pop("_part", None)
        raw_matches.append((row, cands))
        for b in {c["line"]["brand"] for c in cands}:
            brand_hits[b] = brand_hits.get(b, 0) + 1

    subs: list[dict] = []
    for row, cands in raw_matches:
        orig_cents = int(row.get("amountCents") or 0)

        def rank(c: dict):
            ln = c["line"]
            face = _practical_coupon_face(ln["matchedCoupons"], include_student=include_student,
                                          include_newcomer=include_newcomer)
            has_cp = 0 if face > 0 else 1
            return (
                has_cp,
                -face,
                -brand_hits.get(ln["brand"], 0),
                _brand_priority(ln["brand"]),
                ln["amountCents"],
            )

        # 每个品牌保留最优（最低价）候选，最多 6 个品牌，供 build_plans 做联合寻优
        per_brand: dict[str, dict] = {}
        for c in sorted(cands, key=rank):
            ln = c["line"]
            face = _practical_coupon_face(ln["matchedCoupons"], include_student=include_student,
                                          include_newcomer=include_newcomer)
            if not row.get("unverified") and ln["amountCents"] >= orig_cents:
                # 同一品牌、同一分类涨价不增加用券范围。为凑门槛选更贵的同类件容易误导。
                if not face or (ln["category"] == row.get("category")
                                and deals.same_brand(ln["brand"], row.get("brand") or "")):
                    continue
            b = ln["brand"]
            if b not in per_brand or ln["amountCents"] < per_brand[b]["line"]["amountCents"]:
                per_brand[b] = c
        ranked_brands = sorted(per_brand.values(), key=rank)[:6]
        if not ranked_brands:
            continue

        best = ranked_brands[0]
        ln = best["line"]
        subs.append({
            "fromCode": row["code"],
            "fromModel": row.get("model") or row["code"],
            "fromBrand": row.get("brand") or "",
            "fromCents": orig_cents,
            "toCode": ln["code"],
            "toModel": ln["model"],
            "toBrand": ln["brand"],
            "toCents": ln["amountCents"],
            "risk": best["risk"],
            "reason": best["reason"],
            "resolvesAlert": bool(row.get("unverified")),
            "line": ln,
            "candidates": ranked_brands,
            "alternatives": [
                {"code": c["line"]["code"], "model": c["line"]["model"], "brand": c["line"]["brand"],
                 "amountCents": c["line"]["amountCents"]}
                for c in ranked_brands[1:4]
            ],
        })
    return subs


def _coupon_allowed(c: dict, include_student: bool, include_newcomer: bool) -> bool:
    if c.get("blocked") or c.get("mark") in ("ignore", "used"):
        return False
    # 多个资格条件必须同时满足，不能只凭“学生”两个字放行 PLUS 等附加限制。
    conditions = {s.strip() for s in str(c.get("condition") or "").split("·") if s.strip()}
    allowed = set()
    if include_student:
        allowed.add("学生认证")
    if include_newcomer:
        allowed.update(("新人首购", "商城新人", "品牌新人"))
    return conditions <= allowed


def _line_total_cents(line: dict, qty: int) -> int:
    if qty == line.get("actual") and line.get("amountCents"):
        return int(line["amountCents"])
    return _tier_unit_cents(line.get("tiers"), qty)[1]


def _topup_to_target(lines: list[dict], target: int) -> tuple[list[int], int]:
    """贪心最小溢购补量直到达到目标金额。"""
    qtys = [int(x["actual"]) for x in lines]
    total = sum(_line_total_cents(lines[i], qtys[i]) for i in range(len(lines)))
    if total < target:
        for _ in range(120):
            if total >= target:
                break
            pick = None
            for i, x in enumerate(lines):
                mult = max(1, int(x.get("multiple") or 1))
                stock = x.get("stock")
                nq = qtys[i] + mult
                if (stock is None or nq > min(stock, 10_000_000)
                        or nq - int(x["actual"]) > MAX_TOPUP_EXTRA_QTY):
                    continue
                new_line_c = _line_total_cents(x, nq)
                old_line_c = _line_total_cents(x, qtys[i])
                if new_line_c <= old_line_c:
                    continue
                new_total = total + (new_line_c - old_line_c)
                rank = (0, new_total - target, i) if new_total >= target else (1, -(new_line_c - old_line_c), i)
                if pick is None or rank < pick[0]:
                    pick = (rank, i, nq, new_total)
            if pick is None:
                break
            _, idx, nq, total = pick
            qtys[idx] = nq
    return qtys, total


def _optimize_brand(brand: str, lines: list[dict], coupons: list[dict], *,
                    include_student: bool, include_newcomer: bool, drop_buffer_pct: int,
                    allow_topup=True, excluded_topups=()) -> dict:
    base_cents = sum(int(x["amountCents"]) for x in lines)
    named = [c for c in deals.unique_coupons(coupons) if deals.same_brand(c.get("brand") or "", brand)]
    eligible = [c for c in named if _coupon_allowed(c, include_student, include_newcomer)]
    # 无编号的简称可能指向多个厂商。先按同一组品牌信息消歧，再判断商品范围与金额。
    brand_keys = [(estimate._brand_id(c.get("brandId")), deals.brand_name(c["brand"])) for c in named]
    missing_id = estimate._coupon_brand({"brand": brand}, brand_keys)[0] if eligible else ""
    line_ids = [estimate._brand_id(x.get("brandId")) if x.get("brandId") else missing_id for x in lines]
    best = None
    skipped = []
    for c in eligible:
        cid = deals.coupon_id(c.get("id"))
        brand_id = estimate._brand_id(c.get("brandId"))
        if not brand_id:
            continue
        th = int(c.get("threshold") or 0)
        face = int(c.get("amount") or 0)
        if face <= 0:
            continue
        # 分类券的门槛、凑单和抵扣只覆盖适用分类，品牌下其他物料原量原价保留。
        categories = c.get("categories")
        indices = [i for i, x in enumerate(lines)
                   if (not categories or x.get("category") in categories)
                   and line_ids[i] == brand_id]
        if not indices:
            continue
        applicable = [lines[i] for i in indices]
        applicable_base = sum(int(row["amountCents"]) for row in applicable)
        base_qtys = [int(row["actual"]) for row in applicable]
        base_total = sum(_line_total_cents(row, qty) for row, qty in zip(applicable, base_qtys))
        cliff_floor = max(30, th * 2 // 100)
        needs_topup = base_total < th
        if needs_topup and (not allow_topup or cid in excluded_topups):
            gap = th - base_total
            if gap < face:
                reason = ("已排除此券的凑单" if cid in excluded_topups
                          else f"可用商品还差 ¥{gap/100:.2f}，可试算凑单")
                skipped.append(dict(brand=brand, couponId=cid, name=c.get("name") or "", reason=reason))
            continue
        if not needs_topup:
            # 原始数量已达门槛：不强制为缓冲余量多买而误伤可用券
            qtys, total = list(base_qtys), base_total
        else:
            target = math.ceil(th * (1 + max(0, drop_buffer_pct) / 100.0)) if th > 0 else 0
            qtys, total = _topup_to_target(applicable, target)
            if total >= th and (total - min(face, total)) >= applicable_base and target > th + cliff_floor:
                # 缓冲目标过量导致不划算时，回退到安全余量门槛 th + cliff_floor
                qtys, total = _topup_to_target(applicable, th + cliff_floor)
        if total < th:
            skipped.append({"brand": brand, "couponId": cid, "name": c.get("name") or "", "reason": "库存或倍数限制未达门槛"})
            continue
        discount = min(face, total)
        pay = total - discount
        if pay >= applicable_base:
            skipped.append({
                "brand": brand, "couponId": cid, "name": c.get("name") or "",
                "reason": f"凑单后实付 ¥{pay / 100:.2f} 不低于原价 ¥{applicable_base / 100:.2f}",
            })
            continue
        margin = total - th
        if needs_topup and margin < cliff_floor:
            safe_qtys, safe_total = _topup_to_target(applicable, th + cliff_floor)
            safe_disc = min(face, safe_total)
            safe_pay = safe_total - safe_disc
            if safe_total >= th + cliff_floor and safe_pay < applicable_base:
                qtys, total, discount, pay, margin = safe_qtys, safe_total, safe_disc, safe_pay, safe_total - th
            else:
                skipped.append({
                    "brand": brand, "couponId": cid, "name": c.get("name") or "",
                    "reason": f"达标余量过小（仅 ¥{margin / 100:.2f}），降价易失券",
                })
                continue
        net_save = applicable_base - pay
        rank = (net_save, not needs_topup, c.get("mark") == "held")
        if best is None or rank > best["rank"]:
            adj_lines = [dict(x, extraQty=0) for x in lines]
            for i, qty in zip(indices, qtys):
                row = lines[i]
                adj_lines[i].update(actual=qty, amountCents=_line_total_cents(row, qty),
                                    extraQty=qty - int(row["actual"]))
            other = base_cents - applicable_base
            best = {
                "rank": rank,
                "brand": brand,
                "coupon": {
                    "id": cid,
                    "mark": c.get("mark") or "public",
                    "brand": c.get("brand") or brand,
                    "name": c.get("name") or "",
                    "thresholdCents": th,
                    "faceCents": face,
                    "discountCents": discount,
                    "condition": str(c.get("condition") or ""),
                    "marginCents": total - th,
                    "discountRisk10": (th > 0 and (total * 90 // 100) < th),
                },
                "baseCents": base_cents,
                "goodsCents": total + other,
                "discountCents": discount,
                "payCents": pay + other,
                "netSaveCents": net_save,
                "lines": adj_lines,
            }
    if best is None:
        return {
            "brand": brand, "coupon": None, "baseCents": base_cents,
            "goodsCents": base_cents, "discountCents": 0, "payCents": base_cents,
            "netSaveCents": 0, "lines": [dict(x, extraQty=0) for x in lines], "skipped": skipped,
        }
    best["skipped"] = skipped
    best.pop("rank", None)
    return best


def _pack_batches(brand_groups: list[dict]) -> list[dict]:
    """每批最多 5 张券。优先使一批独立达到绑定发货参考额，不跨批累加。"""
    with_cp = sorted([g for g in brand_groups if g["coupon"]], key=lambda g: -g["netSaveCents"])
    no_cp = sorted([g for g in brand_groups if not g["coupon"]], key=lambda g: -g["payCents"])

    chunks: list[list[dict]] = []
    for i in range(0, len(with_cp), MAX_COUPONS_PER_BATCH):
        chunks.append(list(with_cp[i:i + MAX_COUPONS_PER_BATCH]))
    if not chunks:
        chunks = [[]]
    batch_pay = [sum(g["payCents"] for g in ch) for ch in chunks]
    if len(chunks) > 1 and max(batch_pay) < SHIPPING_CENTS:
        # 净省较大的券并不一定有较高实付。必要时把券后实付较高的几组放在同一批。
        by_pay = sorted(with_cp, key=lambda g: -g["payCents"])
        if sum(g["payCents"] for g in by_pay[:MAX_COUPONS_PER_BATCH] + no_cp) >= SHIPPING_CENTS:
            chunks = [by_pay[i:i + MAX_COUPONS_PER_BATCH] for i in range(0, len(by_pay), MAX_COUPONS_PER_BATCH)]
            batch_pay = [sum(g["payCents"] for g in ch) for ch in chunks]
    for g in no_cp:
        choose = max if max(batch_pay) < SHIPPING_CENTS else min
        target_idx = choose(range(len(chunks)), key=lambda i: batch_pay[i])
        chunks[target_idx].append(g)
        batch_pay[target_idx] += g["payCents"]

    batches = []
    for idx, ch in enumerate(chunks, 1):
        lines = [ln for g in ch for ln in g["lines"]]
        if not lines:
            continue
        cps = [g["coupon"] for g in ch if g["coupon"]]
        goods = sum(g["goodsCents"] for g in ch)
        disc = sum(g["discountCents"] for g in ch)
        pay = goods - disc
        batches.append({
            "index": idx,
            "name": f"第 {idx} 批",
            "lines": [
                {
                    "code": ln["code"], "model": ln["model"], "brand": ln["brand"],
                    "package": ln["package"], "requested": ln["requested"], "actual": ln["actual"],
                    "minimum": ln.get("minimum"), "multiple": ln.get("multiple"),
                    "extraQty": ln.get("extraQty", 0), "amountCents": ln["amountCents"],
                    "inCatalog": bool(ln.get("inCatalog")), "source": ln.get("source", "offline"),
                    "quotedAt": ln.get("quotedAt") or "",
                }
                for ln in lines
            ],
            "catalogLines": [
                {"code": ln["code"], "qty": ln["actual"], "model": ln["model"], "brand": ln["brand"]}
                for ln in lines if ln.get("inCatalog")
            ],
            "coupons": cps,
            "goodsCents": goods,
            "discountCents": disc,
            "payCents": pay,
            "reachesShipping": pay >= SHIPPING_CENTS,
            "overCouponLimit": len(cps) > MAX_COUPONS_PER_BATCH,
        })
    return batches


def _merge_line_list(items: list[dict]) -> list[dict]:
    merged: OrderedDict[str, dict] = OrderedDict()
    for raw in items:
        code = raw["code"]
        if code in merged:
            cur = merged[code]
            cur["requested"] = int(cur["requested"]) + int(raw["requested"])
            # 多个原型号可能对应同一候选。合并需求后只按该商品的起购量取整一次。
            multiple = max(1, int(cur.get("multiple") or 1))
            need = max(cur["requested"], int(cur.get("minimum") or 1))
            actual = ((need + multiple - 1) // multiple) * multiple
            cur["amountCents"] = _line_total_cents(cur, actual)
            cur["actual"] = actual
        else:
            merged[code] = dict(raw)
    return list(merged.values())


def _is_cliff_group(g: dict) -> bool:
    cp = g.get("coupon")
    if not cp:
        return False
    has_topup = any(ln.get("extraQty", 0) > 0 for ln in g.get("lines") or [])
    if not has_topup:
        return False
    th = int(cp.get("thresholdCents") or 0)
    return int(cp.get("marginCents") or 0) < max(30, th * 3 // 100)


def build_plans(audited: dict, substitutes: list[dict], coupons: list[dict], *,
                include_student: bool = False, include_newcomer: bool = False, drop_buffer_pct: int = 4,
                allow_topup: bool = True, excluded_topups=()) -> dict:
    """阶段 3：构建 原始料号 / 同封装候选 / 扩展候选 三套方案（多品牌候选联合算券 + 防悬崖单）。"""
    baseline_cents = int(audited["baselineCents"]) - int(audited.get("shortfallCents", 0))
    sub_map = {s["fromCode"]: s for s in substitutes}
    unavailable = {r["code"] for r in audited.get("external", []) if r.get("code")}
    coupon_groups = {}

    def brand_coupons(brand):
        if brand not in coupon_groups:
            coupon_groups[brand] = [c for c in coupons if deals.same_brand(brand, c.get("brand") or "")]
        return coupon_groups[brand]

    def assemble(key: str, *, seed_mode: str = "ranked") -> dict:
        label, desc = _PLAN_META[key]
        def candidates(s, *, unresolved=False):
            if not s or key == "conservative":
                return []
            allowed = {"safe"}
            if key == "aggressive" and not unresolved:
                allowed.add("check_footprint")
            return [c for c in (s.get("candidates") or [s]) if c.get("risk") in allowed
                    and c["line"]["code"] not in unavailable]

        def pick_seed(opt_list, orig_opt):
            if seed_mode == "original":
                return orig_opt
            if seed_mode == "cheapest":
                return min(opt_list, key=lambda pair: (pair[1]["line"]["amountCents"], pair[1]["risk"] != "orig"))[1]
            if seed_mode == "base_ranked":
                def base_key(pair):
                    opt = pair[1]
                    if opt["risk"] == "orig":
                        return (2, 0, opt["line"]["amountCents"])
                    face = _practical_coupon_face(opt["line"].get("matchedCoupons") or [],
                                                   include_student=False, include_newcomer=False)
                    return (0 if face > 0 else 1, -face, opt["line"]["amountCents"])
                return min(opt_list, key=base_key)[1]
            return opt_list[0][1]

        # 每个决策变量：("orig" | cand_dict)，保留原行和全部合格候选品牌
        choices: dict[str, dict] = {}
        options: dict[str, list[tuple[str, dict]]] = {}
        order_keys: list[str] = []

        for row in audited["orderable"]:
            fc = row["code"]
            order_keys.append(fc)
            orig_opt = {"risk": "orig", "reason": "", "line": dict(row), "resolvesAlert": False}
            s = sub_map.get(fc)
            cands = candidates(s)
            if cands:
                opt_list = [(c["line"]["brand"], {
                    "risk": c["risk"], "reason": c["reason"], "line": dict(c["line"]),
                    "fromCode": fc, "fromModel": s["fromModel"], "fromBrand": s["fromBrand"],
                    "fromCents": s["fromCents"], "resolvesAlert": False,
                }) for c in cands]
                # 允许联合寻优在原件更省时回退保持原件
                opt_list.append((row.get("brand") or "__orig__", orig_opt))
                options[fc] = opt_list
                choices[fc] = pick_seed(opt_list, orig_opt)
            else:
                options[fc] = [(row.get("brand") or "__orig__", orig_opt)]
                choices[fc] = orig_opt

        # 可解决 unverified 卡单的同款平替（如 C7836 -> 台舟 C19829662）
        if key in ("balanced", "aggressive"):
            for s in substitutes:
                cands = candidates(s, unresolved=True)
                if s.get("resolvesAlert") and cands:
                    fc = s["fromCode"]
                    if fc in choices:
                        continue
                    order_keys.append(fc)
                    opt_list = [(c["line"]["brand"], {
                        "risk": c["risk"], "reason": c["reason"], "line": dict(c["line"]),
                        "fromCode": fc, "fromModel": s["fromModel"], "fromBrand": s["fromBrand"],
                        "fromCents": 0, "resolvesAlert": True,
                    }) for c in cands]
                    options[fc] = opt_list
                    choices[fc] = opt_list[0][1]

        # 联合品牌重分配（按原价降序遍历，优先给 WSL2512/XAL5050 等大额件找独立新券）
        movable = [fc for fc in order_keys if len(options[fc]) > 1]
        movable.sort(key=lambda fc: -(choices[fc].get("fromCents") or choices[fc]["line"]["amountCents"]))
        if movable:
            def eval_brands(target_brands: set[str], temp_choices: dict[str, dict]) -> dict[str, dict]:
                res: dict[str, dict] = {}
                for tb in target_brands:
                    blines = [c["line"] for c in temp_choices.values() if (c["line"].get("brand") or "其他") == tb]
                    if blines:
                        res[tb] = _optimize_brand(
                            tb, _merge_line_list(blines), brand_coupons(tb),
                            include_student=include_student, include_newcomer=include_newcomer,
                            drop_buffer_pct=drop_buffer_pct, allow_topup=allow_topup, excluded_topups=excluded_topups,
                        )
                return res

            for _ in range(3):
                moved = False
                for fc in movable:
                    cur = choices[fc]
                    old_b = cur["line"].get("brand") or "其他"
                    best_move = None
                    best_delta = (0, 0, 0)
                    for _, alt in options[fc]:
                        if alt["line"]["code"] == cur["line"]["code"] and alt["risk"] == cur["risk"]:
                            continue
                        new_b = alt["line"].get("brand") or "其他"
                        affected = {old_b, new_b}
                        before_map = eval_brands(affected, choices)
                        trial = dict(choices)
                        trial[fc] = alt
                        after_map = eval_brands(affected, trial)
                        pay_before = sum(g["payCents"] for g in before_map.values())
                        pay_after = sum(g["payCents"] for g in after_map.values())
                        cliff_before = sum(1 for g in before_map.values() if _is_cliff_group(g))
                        cliff_after = sum(1 for g in after_map.values() if _is_cliff_group(g))
                        d_pay = pay_after - pay_before
                        d_cliff = cliff_after - cliff_before
                        delta = (d_pay, d_cliff, int(alt["risk"] != "orig") - int(cur["risk"] != "orig"))
                        if delta < best_delta:
                            best_delta = delta
                            best_move = alt
                    if best_move is not None:
                        choices[fc] = best_move
                        moved = True
                if not moved:
                    break

        # 各候选单独够货，合并后可能不够。退回原件或保留待核对项，不生成超库存批次。
        while True:
            final_lines = _merge_line_list([choices[fc]["line"] for fc in order_keys])
            short = {ln["code"] for ln in final_lines if not ln["amountCents"]
                     or (ln.get("stock") is not None and ln["actual"] > ln["stock"])}
            revert = [fc for fc in order_keys
                      if choices[fc]["risk"] != "orig" and choices[fc]["line"]["code"] in short]
            if not revert:
                break
            for fc in revert:
                if choices[fc]["resolvesAlert"]:
                    order_keys.remove(fc)
                else:
                    choices[fc] = next(opt for _, opt in options[fc] if opt["risk"] == "orig")
        applied_subs = []
        for fc in order_keys:
            ch = choices[fc]
            if ch["risk"] == "orig":
                continue
            ln = ch["line"]
            applied_subs.append({
                "fromCode": ch["fromCode"],
                "fromModel": ch["fromModel"],
                "fromBrand": ch["fromBrand"],
                "fromCents": ch["fromCents"],
                "toCode": ln["code"],
                "toModel": ln["model"],
                "toBrand": ln["brand"],
                "toCents": ln["amountCents"],
                "risk": ch["risk"],
                "reason": ch["reason"],
                "resolvesAlert": ch["resolvesAlert"],
            })

        by_brand: dict[str, list[dict]] = {}
        for ln in final_lines:
            by_brand.setdefault(ln.get("brand") or "其他", []).append(ln)

        brand_groups = [
            _optimize_brand(b, blines, brand_coupons(b), include_student=include_student,
                            include_newcomer=include_newcomer, drop_buffer_pct=drop_buffer_pct,
                            allow_topup=allow_topup, excluded_topups=excluded_topups)
            for b, blines in by_brand.items()
        ]
        # 同一品牌可能同时出现中英文别名。整份方案每个券号只计一次，
        # 超出分批上限或券号冲突时，连同为该券增加的购买量一起回退。
        claimed = set()
        for group in sorted(brand_groups, key=lambda g: -g["netSaveCents"]):
            coupon = group["coupon"]
            if not coupon:
                continue
            cid = deals.coupon_id(coupon["id"])
            if cid and cid not in claimed and len(claimed) < MAX_COUPONS_PER_BATCH * MAX_BATCHES:
                claimed.add(cid)
                continue
            reason = "同一券号已在其他品牌行使用" if cid in claimed else "已达到分批用券上限"
            plain = _optimize_brand(group["brand"], by_brand[group["brand"]], [],
                                    include_student=False, include_newcomer=False, drop_buffer_pct=0)
            plain["skipped"] = group["skipped"] + [dict(brand=group["brand"], couponId=cid,
                                                        name=coupon["name"], reason=reason)]
            group.update(plain)
        topups = []
        for group in brand_groups:
            extra = [x for x in group["lines"] if x.get("extraQty")]
            if not extra:
                continue
            brand, cp = group["brand"], group["coupon"]
            others = claimed - {deals.coupon_id(cp["id"])}
            without = _optimize_brand(
                brand, by_brand[brand], [c for c in brand_coupons(brand) if deals.coupon_id(c.get("id")) not in others],
                include_student=include_student, include_newcomer=include_newcomer,
                drop_buffer_pct=0, allow_topup=False)
            topups.append(dict(
                couponId=cp["id"], brand=brand, mark=cp["mark"],
                extraCostCents=group["goodsCents"] - group["baseCents"],
                netSaveCents=without["payCents"] - group["payCents"],
                lines=[dict(code=x["code"], model=x["model"], requested=x["requested"],
                            before=x["actual"] - x["extraQty"], after=x["actual"], extraQty=x["extraQty"])
                       for x in extra]))
        batches = _pack_batches(brand_groups)
        goods = sum(b["goodsCents"] for b in batches)
        disc = sum(b["discountCents"] for b in batches)
        pay = sum(b["payCents"] for b in batches)
        coupon_count = sum(len(b["coupons"]) for b in batches)
        skipped = [sk for g in brand_groups for sk in g.get("skipped", [])]
        qty_updates = [
            {"code": ln["code"], "actual": ln["actual"], "extraQty": ln["extraQty"]}
            for b in batches for ln in b["lines"] if ln.get("extraQty", 0) > 0
        ]
        comparable = not any(s["resolvesAlert"] for s in applied_subs)
        return {
            "key": key,
            "label": label,
            "description": desc,
            "baselineCents": baseline_cents,
            "goodsCents": goods,
            "discountCents": disc,
            "payCents": pay,
            "comparable": comparable,
            "netSaveCents": baseline_cents - pay if comparable else None,
            "couponCount": coupon_count,
            "batchCount": len(batches),
            "lineCount": sum(len(b["lines"]) for b in batches),
            "catalogLineCount": sum(len(b["catalogLines"]) for b in batches),
            "substitutions": applied_subs,
            "qtyUpdates": qty_updates,
            "topups": topups,
            "batches": batches,
            "skippedCoupons": skipped,
        }

    def score(plan):
        # 先保证覆盖需求，再比较实际应付、替换数与加量。不能因多了一种候选而丢掉原方案。
        resolved = sum(s["resolvesAlert"] for s in plan["substitutions"])
        return (-resolved, plan["payCents"], len(plan["substitutions"]),
                sum(row["extraQty"] for row in plan["qtyUpdates"]))

    result = {"conservative": assemble("conservative")}
    for key, previous in (("balanced", "conservative"), ("aggressive", "balanced")):
        options = [result[previous]]
        wanted = "safe" if key == "balanced" else "check_footprint"
        if any(c["risk"] == wanted for s in substitutes for c in s.get("candidates") or [s]):
            options.append(assemble(key, seed_mode="ranked"))
            if coupons:
                # 逐品牌优化可能停在不同局部解。补跑原件、最低价及不含资格券的基础排序起点，
                # 避免为小额券换掉一批已有物料，或因多开学生/新人券反而落到更贵方案。
                options.append(assemble(key, seed_mode="original"))
                options.append(assemble(key, seed_mode="cheapest"))
                if include_student or include_newcomer:
                    options.append(assemble(key, seed_mode="base_ranked"))
        label, description = _PLAN_META[key]
        result[key] = dict(min(options, key=score), key=key, label=label, description=description)
    return result


def _summary_text(plan: dict, alerts: list[dict], external: list[dict]) -> str:
    checked = [ln for batch in plan["batches"] for ln in batch["lines"]]
    requested = sum(ln.get("requested", ln["actual"] - ln.get("extraQty", 0)) for ln in checked)
    purchased = sum(ln["actual"] for ln in checked)
    extra = sum(ln.get("extraQty", 0) for ln in checked)
    offline = sum(bool(ln.get("inCatalog")) for ln in checked)
    quoted = sum(ln.get("source") == "live" for ln in checked)
    times = [ln["quotedAt"] for ln in checked if ln.get("source") == "live" and ln.get("quotedAt")]
    lines = [
        f"TuangParts BOM 配单 · {plan['label']}",
        f"已核 {len(checked)} 项，另有 {len(external)} 项未计价。以下均为参考金额，未含运费。",
        f"已核项需求 {requested} 件，起购和倍数取整增加 {purchased-requested-extra} 件，凑单增加 {extra} 件，合计实购 {purchased} 件。",
        f"目录估价 {offline} 项，商城核价 {quoted} 项。" + (f"最早核价时间为 {min(times)}。" if times else ""),
        f"已核项券前 ¥{plan['goodsCents']/100:.2f}，抵扣 ¥{plan['discountCents']/100:.2f}，预计小计 ¥{plan['payCents']/100:.2f}。",
        f"共 {plan['batchCount']} 批，计入 {plan['couponCount']} 张券。请在商城确认价格、库存和优惠资格。",
    ]
    if plan.get("comparable", True):
        lines.append(f"相同范围的原料号券前金额为 ¥{plan['baselineCents']/100:.2f}，差额 ¥{plan['netSaveCents']/100:.2f}。")
    else:
        lines.append("方案包含原先未能核价的需求，省款金额不可直接比较。")
    if any(c.get("mark") != "held" for b in plan["batches"] for c in b["coupons"]):
        lines.append("含未确认持有的券，仅作领券后试算。")
    if plan.get("topups"):
        lines.append("按当前料号与同品牌不凑单的可用券组合比较")
        for t in plan["topups"]:
            qty = sum(x["extraQty"] for x in t["lines"])
            lines.append(f"  - 券 {t['couponId']} {t['brand']} 加购 {qty} 件，"
                         f"多买 ¥{t['extraCostCents']/100:.2f}，用券后预计净省 ¥{t['netSaveCents']/100:.2f}。")
    if plan.get("codeChoices"):
        lines.append("本次确认的编码")
        lines.extend(f"  - 第 {c['line']} 行，{c['model']} → {c['code']}" for c in plan["codeChoices"])
    lines.append("")
    if plan["batches"]:
        lines.append("=== 分批下单与用券明细（未含运费，实际以结算页为准） ===")
        lines.append("绑定发货参考额按单批券后金额判断，不跨批累加。达到金额后仍需核对运费券和绑定发货状态。")
        for b in plan["batches"]:
            ship = "已达 ¥9.90 参考额" if b["reachesShipping"] else "未达 ¥9.90 参考额"
            lines.append(f"[{b['name']}] {len(b['lines'])} 项  小计 ¥{b['goodsCents']/100:.2f}  抵扣 -¥{b['discountCents']/100:.2f}  预计 ¥{b['payCents']/100:.2f} ({ship})")
            for ln in b["lines"]:
                if ln.get("extraQty"):
                    lines.append(f"  - {ln['code']} 凑单增加 {ln['extraQty']} 件，本批购买 {ln['actual']} 件")
            for cp in b["coupons"]:
                cond = f" [{cp['condition']}]" if cp["condition"] else ""
                status = "已领" if cp.get("mark") == "held" else "未确认持有，仅试算"
                lines.append(f"  - 券 {cp['id']} {cp['brand']}{cond} [{status}] 满 {cp['thresholdCents']/100:.2f} 减 {cp['faceCents']/100:.2f}（余量 ¥{cp['marginCents']/100:.2f}）")
        lines.append("")
    if plan["substitutions"]:
        lines.append("=== 候选替代料（请复核规格） ===")
        for s in plan["substitutions"]:
            tag = "核对焊盘" if s["risk"] == "check_footprint" else "参数匹配"
            lines.append(f"  - {s['fromCode']} ({s['fromModel']}) -> {s['toCode']} ({s['toModel']}, {s['toBrand']}) [{tag}] {s['reason']}")
        lines.append("")
    if alerts or external:
        lines.append("=== 排雷与补采提醒 ===")
        for a in alerts:
            lines.append(f"  - [{a['label']}] {a['code'] or '无码'} {a.get('model','')} x{a.get('qty','')}：{a.get('note','')}")
    return "\n".join(lines) + "\n"


def _external_workbook(external: list[dict]) -> bytes:
    import openpyxl
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = "排雷及补采清单"
    ws.append(["类型", "型号/位号", "原立创编码", "需求数量", "说明", "品牌", "封装"])
    ws.freeze_panes = "A2"
    for name, width in zip("ABCDEFG", (20, 42, 18, 12, 66, 22, 26)):
        ws.column_dimensions[name].width = width
    for e in external:
        label = e.get("model") or ""
        if e.get("refs"):
            label = f"{label} ({e['refs']})".strip()
        ws.append([e.get("label") or e.get("kind") or "", label, e.get("code") or "", e.get("qty") or "",
                   e.get("note") or "", e.get("brand") or "", e.get("package") or ""])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    book.save(buf)
    book.close()
    return buf.getvalue()


def export_plan(plan: dict, alerts: list[dict], external: list[dict], out_dir: Path) -> dict:
    """阶段 4：导出分批两列无表头立创上传表、排雷补采表与领券摘要。"""
    resolved = {s["fromCode"] for s in plan.get("substitutions", []) if s.get("resolvesAlert")}
    external = [row for row in external if row.get("code") not in resolved]
    alerts = [row for row in alerts if row.get("code") not in resolved]
    alerts.extend(row for row in external if row.get("kind") == "uncatalogued")
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    files: list[str] = []
    for b in plan.get("batches") or []:
        pairs = [(ln["code"], int(ln["actual"])) for ln in b["lines"] if checkout.CODE.fullmatch(ln["code"])]
        for sub_idx in range(0, len(pairs), checkout.LIMIT):
            chunk = pairs[sub_idx:sub_idx + checkout.LIMIT]
            suffix = f"-{sub_idx // checkout.LIMIT + 1}" if len(pairs) > checkout.LIMIT else ""
            fname = f"第{b['index']}批{suffix}-立创上传.xlsx"
            data = priced_batch.quantity_workbook(chunk, f"第{b['index']}批")
            target = out_dir / fname
            transaction.replace(target, data)
            files.append(str(target))
    if external:
        target = out_dir / "排雷及补采清单.xlsx"
        transaction.replace(target, _external_workbook(external))
        files.append(str(target))
    summary_path = out_dir / "领券与替换摘要.txt"
    transaction.replace(summary_path, _summary_text(plan, alerts, external).encode("utf-8"))
    files.append(str(summary_path))
    return {"dir": str(out_dir), "files": files, "count": len(files)}


def run_workflow(root, current_base, request: dict, *, export: bool = False) -> dict:
    """供 HTTP/Bridge 调用的锁外工作流入口，遵循与 priced_batch 相同的版本与摘要校验。"""
    root = Path(root).resolve()
    if not isinstance(request, dict):
        raise ValueError("请求格式不正确")
    version = request.get("version")
    fetch_live = request.get("fetchLive") is True
    include_student = request.get("includeStudent") is True
    include_newcomer = request.get("includeNewcomer") is True
    plan_key = str(request.get("plan") or "conservative")
    if plan_key not in _PLAN_META:
        raise ValueError("方案类型不正确")

    host = TuangPartsHost(root)
    with transaction.local(root):
        cart = host.read_cart(version)
    base = current_base()
    source = _as_provider(base).identity()
    payload, audited = _build_workflow_result(
        root, source, cart, base=base, fetch_live=fetch_live,
        include_student=include_student, include_newcomer=include_newcomer,
        include_public=request.get("includePublic") is True,
        extra_meta={"version": version}, selections=request,
    )
    if export:
        if request.get("digest") != payload["digest"]:
            raise ValueError("清单、报价或用券条件已变化，请重新生成方案")
        folder = host.export_root() / f"BOM寻优-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
        if not folder.resolve().is_relative_to(root):
            raise ValueError("请核对采购清单目录")
        with transaction.local(root):
            if host.read_cart(version) != cart or _as_provider(current_base()).identity() != source:
                raise ValueError("清单或报价来源已变化，请重新生成方案")
            return export_plan(payload["plans"][plan_key], audited["alerts"], audited["external"], folder)
    return {"workflow": payload}


MAX_BOM_BYTES = 10 * 1024 * 1024
MAX_RECEIPT_ORDERS = 50


def _read_bom_file(raw: bytes, filename: str, sets: int) -> tuple[list[dict], dict]:
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        raise ValueError("BOM 文件为空")
    if len(raw) > MAX_BOM_BYTES:
        raise ValueError("BOM 文件超过 10 MB 限制")
    if type(sets) is not int or not 1 <= sets <= 1000:
        raise ValueError("套数必须是 1 到 1000 的整数")
    ext = Path(str(filename or "")).suffix.lower()
    if ext not in (".csv", ".tsv", ".xlsx", ".xlsm"):
        raise ValueError(f"暂不支持的 BOM 格式：{ext or '无扩展名'}（支持 CSV/TSV/XLSX/XLSM）")

    board = TuangPartsHost.read_bom(raw, str(filename))
    rows = []
    for item in board["items"]:
        qty = units(item["qty"]) * sets
        if qty > 999_999_999:
            raise ValueError(f"「{item['name']}」总数量过大，请核对单板用量和套数")
        rows.append({
            "code": item["code"], "name": item["name"], "qty": qty,
            "spec": item["refs"] or item["spec"], "package": item["package"], "brand": item["brand"],
        })
    meta = {k: board[k] for k in ("bomSheet", "fromQuote", "mergedBoardRows", "partialRefs")}
    meta.update(dropped=board["dropped_nc"], sourceLines=len(rows), sourceQuantity=sum(r["qty"] for r in rows))
    return rows, meta


def parse_bom_bytes(raw: bytes, filename: str, sets: int = 1) -> list[dict]:
    """解析单板 BOM 和带原板位号的采购表，返回按套数倍增的需求。"""
    return _read_bom_file(raw, filename, sets)[0]


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _build_workflow_result(root, source, cart, *, include_public: bool,
                           fetch_live: bool, include_student: bool, include_newcomer: bool,
                           base, extra_meta: dict | None = None, digest_extra: list | None = None,
                           selections: dict | None = None) -> dict:
    # 文件与采购清单共用券口径。公开活动仅在主动试算时参与，不修改持券状态。
    host = TuangPartsHost(root)
    raw_coupons, stale_coupons = host.read_coupons()
    coupons = [] if stale_coupons else [
        c for c in raw_coupons
        if (c["mark"] == "held" or (include_public and c["mark"] == "public"))
        and _coupon_allowed(c, include_student, include_newcomer)
    ]
    selections = selections or {}
    rows, choices, excluded = workflow_matching.selections(cart, selections)
    allow_topup = _as_bool(selections.get("allowTopup"))
    excluded_topups = workflow_matching.excluded_coupons(selections)
    provider = _as_provider(base)
    audited = audit(provider, rows, coupons, fetch_live=fetch_live, identity=source, cache_dir=host.cache_dir())
    ignore = set(excluded)
    targets = [r for r in audited["orderable"] if r["code"] not in ignore]
    alerts = [r for r in audited["alerts"] if r.get("code") not in ignore]
    substitutes = find_substitutes(provider, targets, alerts, coupons,
                                   include_student=include_student, include_newcomer=include_newcomer)
    plans = build_plans(
        audited, substitutes, coupons,
        include_student=include_student, include_newcomer=include_newcomer,
        allow_topup=allow_topup, excluded_topups=excluded_topups,
    )
    for plan in plans.values():
        plan["codeChoices"] = choices
    payload = {
        "schema": SCHEMA_VERSION,
        "engine": "BOMWorkflow",
        "quoteSource": workflow_quotes.source_key(root, source),
        "codeChoices": choices,
        "excludedSubstitutions": excluded,
        "allowTopup": allow_topup,
        "excludedTopupCoupons": excluded_topups,
        **{key: audited[key] for key in (
            "quoteRequests", "refreshRequests", "lookupCount", "matchedCount", "catalogCount",
            "sourceLines", "sourceQuantity", "cachedCount", "quotedAt") if key in audited},
        **(extra_meta or {}),
        "fetchLive": fetch_live,
        "includeStudent": include_student,
        "includeNewcomer": include_newcomer,
        "offlineCount": audited["offlineCount"],
        "liveCount": audited["liveCount"],
        "uncataloguedCount": audited["uncataloguedCount"],
        "liveWarning": "；".join(filter(None, (audited["liveWarning"], getattr(provider, "search_error", "")))),
        "alerts": audited["alerts"],
        "external": audited["external"],
        "plans": plans,
        "staleCoupons": stale_coupons,
        "includePublic": include_public,
    }
    # 只看过型号搜索结果、没有确认补码时，导出方案没有变化。
    issues = [[{k: v for k, v in row.items() if k != "suggestions"} for row in audited[kind]]
              for kind in ("alerts", "external")]
    digest_obj = [str(root), source, *(digest_extra or []), cart, fetch_live, include_student, include_newcomer,
                  include_public, plans, choices, excluded, allow_topup, excluded_topups, issues]
    payload["digest"] = hashlib.sha256(
        json.dumps(digest_obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()
    return payload, audited


def run_workflow_from_file(root, current_base, raw: bytes, filename: str, options: dict, *, export: bool = False) -> dict:
    """直接基于上传的 BOM 文件运行寻优工作流，不要求先写入采购清单。"""
    root = Path(root).resolve()
    opts = options if isinstance(options, dict) else {}
    try:
        sets = int(str(opts.get("sets", "1")).strip())
    except ValueError as exc:
        raise ValueError("套数必须是正整数") from exc
    fetch_live = _as_bool(opts.get("fetchLive"))
    include_student = _as_bool(opts.get("includeStudent"))
    include_newcomer = _as_bool(opts.get("includeNewcomer"))
    plan_key = str(opts.get("plan") or "conservative")
    if plan_key not in _PLAN_META:
        raise ValueError("方案类型不正确")

    cart, file_meta = _read_bom_file(raw, filename, sets)
    host = TuangPartsHost(root)
    base = current_base()
    source = _as_provider(base).identity()
    safe_name = Path(str(filename or "bom")).name
    payload, audited = _build_workflow_result(
        root, source, cart, include_public=_as_bool(opts.get("includePublic")),
        fetch_live=fetch_live, include_student=include_student, include_newcomer=include_newcomer,
        base=base,
        extra_meta={**file_meta, "sourceMode": "file", "filename": safe_name, "sets": sets, "version": None},
        digest_extra=["file", safe_name, sets], selections=opts,
    )
    if export:
        if str(opts.get("digest") or "") != payload["digest"]:
            raise ValueError("BOM、报价或用券条件已变化，请重新生成方案")
        folder = host.export_root() / f"BOM寻优-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
        if not folder.resolve().is_relative_to(root):
            raise ValueError("请核对采购清单目录")
        with transaction.local(root):
            if _as_provider(current_base()).identity() != source:
                raise ValueError("报价来源已变化，请重新生成方案")
            return export_plan(payload["plans"][plan_key], audited["alerts"], audited["external"], folder)
    return {"workflow": payload}


def _load_bom_file(path: Path, sets: int = 1) -> list[dict]:
    return parse_bom_bytes(path.read_bytes(), path.name, sets=sets)


def list_receipt_orders(root) -> list[dict]:
    return list(TuangPartsHost(root).load_orders()["orders"])


def save_receipt_order(root, payload: dict) -> dict:
    """将智能配单方案存为独立待收货单（.market/workflow_orders.json），不污染 workspace.json。"""
    if not isinstance(payload, dict):
        raise ValueError("请求格式不正确")
    host = TuangPartsHost(root)
    name = str(payload.get("name") or "智能配单待收货").strip()[:80]
    plan_label = str(payload.get("planLabel") or "").strip()[:40]

    raw_items: list[dict] = []
    if isinstance(payload.get("batches"), list):
        for b in payload["batches"]:
            if not isinstance(b, dict):
                continue
            bname = str(b.get("name") or "").strip()
            for ln in b.get("lines") or []:
                if isinstance(ln, dict):
                    raw_items.append({**ln, "batchName": bname})
    elif isinstance(payload.get("items"), list):
        raw_items = [x for x in payload["items"] if isinstance(x, dict)]

    items: list[dict] = []
    for row in raw_items:
        code = _code(row.get("code"))
        model = str(row.get("model") or row.get("name") or code).strip()
        if not code and not model:
            continue
        planned = _parse_int(row.get("actual") if row.get("actual") is not None else row.get("planned"))
        requested = _parse_int(row.get("requested"))
        if planned is None or planned <= 0:
            planned = requested if (requested is not None and requested > 0) else 1
        # 同一物料可以分批采购，批次的显示名称也可能相同。按独立明细 ID 收货。
        items.append({
            "id": uuid4().hex[:12],
            "code": code,
            "model": model,
            "name": model,
            "brand": str(row.get("brand") or "").strip(),
            "package": str(row.get("package") or "").strip(),
            "spec": str(row.get("spec") or code).strip(),
            "batchName": str(row.get("batchName") or "").strip(),
            "requested": requested if requested is not None else planned,
            "planned": planned,
            "received": 0,
        })
    if not items:
        raise ValueError("待收货单中没有有效物料")
    host.enrich_categories(items)
    order = {
        "id": f"wo-{uuid4().hex[:10]}",
        "name": name,
        "planLabel": plan_label,
        "createdAt": datetime.now().isoformat(timespec="seconds"),
        "items": items,
    }
    state = host.load_orders()
    if len(state["orders"]) >= MAX_RECEIPT_ORDERS:
        raise ValueError(f"已有 {MAX_RECEIPT_ORDERS} 张待收货单，请先移除已完成的单据。原有单据均已保留")
    state["orders"].insert(0, order)
    host.save_orders(state)
    return {"order": order}


def receive_order(root, payload: dict) -> dict:
    """按实际购买/到货数量登记入库，不强制等于计划数量（允许少买、多买或分批到货）。"""
    if not isinstance(payload, dict):
        raise ValueError("请求格式不正确")
    order_id = str(payload.get("order_id") or "").strip()
    req_id = str(payload.get("request_id") or "").strip()
    if not order_id or not req_id:
        raise ValueError("缺少待收单编号或请求编号")
    lines = payload.get("items") or []
    if not isinstance(lines, list) or not lines:
        raise ValueError("请填写至少一项本次实际入库数量")

    host = TuangPartsHost(root)
    state = host.load_orders()
    if req_id in state["received_requests"]:
        raise ValueError("该次收货已登记，请勿重复提交")
    order = next((o for o in state["orders"] if o.get("id") == order_id), None)
    if not order:
        raise ValueError("待收货单不存在或已被删除")
    item_map = {it["id"]: it for it in order.get("items") or []}
    commit_lines: list[dict] = []
    updates: list[tuple[dict, int, str]] = []
    quantities = {}
    total_qty = 0
    for line in lines:
        if not isinstance(line, dict):
            raise ValueError("待收明细格式无效，请刷新后重试")
        iid = str(line.get("id") or "")
        it = item_map.get(iid)
        if not it:
            raise ValueError("待收明细已变化，请刷新后重试")
        if iid in quantities:
            raise ValueError("同一收货明细不能重复提交")
        if "received" in line and _parse_int(line["received"]) != it.get("received", 0):
            raise ValueError("已收数量有变化，请核对本次实收量后再确认")
        qty = units(line.get("qty"), "实际入库数量")
        quantities[iid] = qty
        if qty > 10_000_000:
            raise ValueError(f"「{it.get('model') or it.get('code')}」数量过大")
        sub = host.normalize_sub(line.get("sub") or it.get("sub") or "")
        spec_val = f"{it.get('code') or ''} {it.get('model') or ''}".strip()
        commit_lines.append({
            "sub": sub,
            "name": it.get("model") or it.get("code") or "未命名",
            "qty": qty,
            "brand": it.get("brand") or "",
            "package": it.get("package") or "",
            "location": str(line.get("location") or "").strip(),
            "spec": spec_val,
            "note": f"智能配单实收（{order.get('name') or ''}）",
        })
        updates.append((it, qty, sub))
        total_qty += qty
    if not commit_lines:
        raise ValueError("请填写大于 0 的实际入库数量")
    for it, qty, sub in updates:
        it["received"] = int(it.get("received") or 0) + qty
        it["sub"] = sub
    state["received_requests"][req_id] = True
    record = host.commit_receipt(
        f"智能配单实收 · {order.get('name') or order_id}",
        commit_lines,
        {"orderId": order_id, "count": len(commit_lines), "totalQty": total_qty, "linked": True,
         "workflowReceipt": {"orderId": order_id, "quantities": quantities}},
        state=state,
    )
    return {"order": order, "count": len(commit_lines), "totalQty": total_qty, "record": record}


def delete_receipt_order(root, order_id: str) -> dict:
    host = TuangPartsHost(root)
    state = host.load_orders()
    before = len(state["orders"])
    state["orders"] = [o for o in state["orders"] if o.get("id") != order_id]
    if len(state["orders"]) == before:
        raise ValueError("待收货单不存在")
    host.save_orders(state)
    return {"deleted": True}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="TuangParts BOM 排雷与多批用券寻优")
    ap.add_argument("bom", help="BOM 文件路径（CSV/TSV/XLSX）")
    ap.add_argument("--sets", type=int, default=1, help="套数（默认 1）")
    ap.add_argument("--live", action="store_true", help="显式拉取库外料号实时报价与排雷")
    ap.add_argument("--student", action="store_true", help="计入学生认证券")
    ap.add_argument("--newcomer", action="store_true", help="计入品牌新人首购券")
    ap.add_argument("--plan", choices=tuple(_PLAN_META), default="conservative", help="导出方案")
    ap.add_argument("--public", action="store_true", help="主动联网读取公开活动并试算未领券")
    ap.add_argument("--topup", action="store_true", help="允许在券后实付更低时增加采购量")
    ap.add_argument("--confirm-substitutions", action="store_true", help="导出前已核对所选方案的候选料")
    ap.add_argument("--studio", default="", help="PartsStudio 安装目录（省略则自动发现）")
    ap.add_argument("--export", default="", help="导出目录")
    args = ap.parse_args(argv)

    from types import SimpleNamespace
    from warehouse import studio_install
    base = Path(args.studio) if args.studio else studio.home(SimpleNamespace(app_dir=Path.cwd(), settings={}))
    cart = _load_bom_file(Path(args.bom), args.sets)
    coupons = deals.fetch() if args.public else []
    audited = audit(base, cart, coupons, fetch_live=args.live, identity=studio_install.identity(base))
    subs = find_substitutes(base, audited["orderable"], audited["alerts"], coupons,
                            include_student=args.student, include_newcomer=args.newcomer)
    plans = build_plans(audited, subs, coupons, include_student=args.student,
                        include_newcomer=args.newcomer, allow_topup=args.topup)

    print(f"BOM 行数：{len(cart)} | 库内：{audited['offlineCount']} | 实时：{audited['liveCount']} | 待报价：{audited['uncataloguedCount']} | 排雷：{len(audited['alerts'])}")
    for k in ("conservative", "balanced", "aggressive"):
        p = plans[k]
        comparison = f"原料号差额 ¥{p['netSaveCents']/100:.2f}" if p["comparable"] else "覆盖范围变化，无法直接比较"
        print(f"  [{k:12s}] {p['label']}  券 {p['couponCount']} 张 / {p['batchCount']} 批  替 {len(p['substitutions'])} 项  已核项预计 ¥{p['payCents']/100:.2f}，未含运费（{comparison}）")
    for sub in plans[args.plan]["substitutions"]:
        print(f"  {sub['fromCode']} {sub['fromModel']} → {sub['toCode']} {sub['toModel']}  {sub['reason']}")
    for topup in plans[args.plan]["topups"]:
        print(f"  券 {topup['couponId']} {topup['brand']} 加购 ¥{topup['extraCostCents']/100:.2f}，"
              f"用券后预计净省 ¥{topup['netSaveCents']/100:.2f}")
    if args.export:
        if plans[args.plan]["substitutions"] and not args.confirm_substitutions:
            ap.error("请核对以上候选，再使用 --confirm-substitutions 导出")
        res = export_plan(plans[args.plan], audited["alerts"], audited["external"], Path(args.export))
        print(f"已导出 {res['count']} 个文件至：{res['dir']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
