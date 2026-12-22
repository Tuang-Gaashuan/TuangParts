# -*- coding: utf-8 -*-
"""BOM 核料与好友物料的参数核对。只有规格明确的候选参与自动分配。
其余候选区分需要人工确认和明确冲突。库存身份包含库位。
"""

from collections import Counter
from decimal import Decimal
from fractions import Fraction
from difflib import SequenceMatcher
import re
import unicodedata

from warehouse import tables
from warehouse.config import primary_owner
from warehouse.util import identity, parse_qty
from warehouse.workspace import read, reserved


def _unify_micro(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).replace("μ", "u")


# 同一份模式用于订单提取与核料。短写的尾数最多三位，避免把 1N4148、2N7002 当作电容。
_CAP_MULT = {"p": 1, "P": 1, "n": 1e3, "N": 1e3, "u": 1e6, "U": 1e6, "m": 1e9, "": 1e12}
_IND_MULT = {"n": 1, "N": 1, "u": 1e3, "U": 1e3, "m": 1e6, "": 1e9}
_RES_MULT = {"R": 1, "r": 1, "k": 1e3, "K": 1e3, "M": 1e6, "m": 1e-3, "": 1}
_VALUES = {
    "capacitor": ("cap", _CAP_MULT, "F", r"[fF]", "pPnNuU"),
    "inductor": ("ind", _IND_MULT, "H", r"[hH]", "nNuUm"),
    "resistor": ("res", _RES_MULT, "Ω", r"(?:Ω|ω|(?i:ohms?)|欧姆?)", "RrkKMm"),
}
VALUE_CATS = tuple(_VALUES)
_SIZES = frozenset("01005 0201 0402 0603 0805 1206 1210 1812 2010 2512 1005 1608 2012 3216 3225".split())


def _value_pattern(prefixes, suffix):
    # 小数点与字母小数写法互斥。单位字母后有数字时，须读取全部数字。
    gap = r"\s*" if suffix else ""
    return re.compile(
        rf"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*([{prefixes}]{'?' if suffix else ''})"
        rf"((?<=[A-Za-z])\d{{1,3}})?{gap}{suffix}(?![A-Za-z0-9])"
    )


_PATTERNS = {
    cat: (_value_pattern("".join(mult), suffix), _value_pattern(short, ""))
    for cat, (_, mult, _, suffix, short) in _VALUES.items()
}


def _value_parts(cat, text, *, short=True):
    for regex in (_PATTERNS[cat] if short else _PATTERNS[cat][:1]):
        m = regex.search(text)
        if not m:
            continue
        num, prefix, digits = m.groups()
        if digits and "." in num:
            continue
        # 1N60、2N305 等型号也符合字母小数简写。缺少 F 时保留为型号，
        # 避免把二极管、晶体管当作 MLCC。4n7、2n2 等简写仍可使用。
        if cat == "capacitor" and re.fullmatch(r"[12][Nn]\d{2,3}", m[0]):
            continue
        return (num + "." + digits if digits else num), prefix
    return None


def value_label(cat, text):
    """提取带单位的名称。型号、封装和不带单位的数字留在原字段。"""
    parts = _value_parts(cat, _unify_micro(text)) if cat in _VALUES else None
    if not parts:
        return ""
    num, prefix = parts
    if cat == "resistor":
        prefix = {"r":"", "R":"", "K":"k"}.get(prefix, prefix)
    else:
        prefix = prefix.lower()
    return num + prefix + _VALUES[cat][2]


def norm_value(cat: str, text: str) -> tuple | None:
    """值类元件统一成 pF、Ω、nH。只有已知是电阻的行才接受裸数字。"""
    if not text or cat not in _VALUES:
        return None
    text = _unify_micro(text)
    parts = _value_parts(cat, text)
    if parts:
        num, prefix = parts
        tag, mult = _VALUES[cat][:2]
        return tag, round(float(num) * mult[prefix], 6)
    if cat == "resistor":
        bare = re.match(r"^\s*(\d+(?:\.\d+)?)(?=\s|$)(?!\s*(?:%|/|[wWvV]))", text)
        if bare and bare[1] not in _SIZES:
            return "res", float(bare[1])
    return None


def infer_value_cat(name: str) -> str:
    """明确单位优先。只有名称形似元件值时才将简写当作标称值。"""
    n = _unify_micro(name).strip()
    for cat in VALUE_CATS:
        if _value_parts(cat, n, short=False):
            return cat
    if re.fullmatch(r"\d+(?:\.\d+)?\s*[pPnNuU]\d{0,3}", n) and _value_parts("capacitor", n):
        return "capacitor"
    if _PATTERNS["resistor"][1].match(n):
        return "resistor"
    return ""


def category_of(item):
    return (item.get("cat_key") or primary_owner(item.get("sub") or item.get("subcat") or "")
            or infer_value_cat(item.get("name")))


def candidate_category(name, sub, spec):
    """先查候选本身的元件类型，避免将电感的直流电阻等附属参数当作标称值。"""
    return primary_owner(sub or "") or infer_value_cat(name) or infer_value_cat(spec)


def norm_pkg(text):
    return re.sub(r"[\W_]+", "", _unify_micro(text).casefold())


def normalized_package(pkg):
    value = norm_pkg(pkg)
    return value[1:] if value[:1] in ("r","c","l") and value[1:] in _SIZES else value


def pkg_match(a: str, b: str) -> bool:
    """忽略分隔符和单侧无源件前缀，保留脚位数、系列和不同的前缀。"""
    x, y = norm_pkg(a), norm_pkg(b)
    return bool(x and y and (x == y or x == normalized_package(y) or y == normalized_package(x)))


def _norm_name(text) -> str:
    return re.sub(r"[\s_-]+", "", _unify_micro(text).casefold())


def _name_similar(a: str, b: str) -> bool:
    """仅用于人工候选，模糊匹配不能直接扣库存。"""
    if not a or not b:
        return False
    if len(a) >= 3 and len(b) >= 3 and (a in b or b in a):
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.72


def explicit_code(text):
    """允许明确填在商品编码列中的短编号。"""
    s = _unify_micro(text).strip().upper()
    return s if re.fullmatch(r"C[0-9]{3,12}", s) else ""


_CODE = re.compile(r"(?<![A-Z0-9_-])(C[0-9]{3,12})(?![A-Z0-9_-])", re.I)
_CODE_LABEL = re.compile(r"(?:立创(?:商城)?(?:编码|编号|料号)?|LCSC|C编码)\s*[:#]?\s*$", re.I)


def _codes(text):
    s = _unify_micro(text).upper()
    return {m[1] for m in _CODE.finditer(s)
            if (len(m[1]) >= 5 and m[1][1:] not in _SIZES) or _CODE_LABEL.search(s[:m.start()])}


def code_of(text):
    """自由文本只采用唯一可信的编码。位号、封装和型号片段不作编码。"""
    codes = _codes(text)
    return next(iter(codes)) if len(codes) == 1 else ""


def item_code(item):
    code = explicit_code(item.get("code"))
    if code:
        return code
    name = explicit_code(item.get("name"))
    return code_of(" ".join((name, str(item.get("spec") or ""), str(item.get("source") or ""))))


_RATINGS = (
    ("耐压", re.compile(r"(?<![a-z0-9.])(\d+(?:\.\d+)?)\s*V(DC|AC)?(?![a-z0-9])", re.I)),
    ("介质", re.compile(r"(?<![a-z0-9])(X\d[A-Z]|Y5V|Z5U|C0G|NP0|NPO)(?![a-z0-9])", re.I)),
    ("精度", re.compile(r"(\d+(?:\.\d+)?)\s*%")),
    ("功率", re.compile(r"(?<![a-z0-9.])(\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*W(?![a-z0-9])", re.I)),
)


def _ratings_text(text):
    def convert(m):
        return format(Decimal(m[1]) / 1000, "f") + m[2].upper()
    return re.sub(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*m([WwVv])(?=(?:DC|AC)?(?![A-Za-z0-9]))",
                  convert, _unify_micro(text))


def _ratings(pattern, text):
    return {tuple(re.sub(r"\s+", "", v).upper() for v in m.groups("")) for m in pattern.finditer(text)}


def _brands(text):
    """同一品牌的中英双语写法可互认，品牌片段和相似拼写不推断。"""
    key = _norm_name(text)
    match = re.fullmatch(r"([a-z0-9.]+)\(([\u3400-\u9fff]+)\)|([\u3400-\u9fff]+)\(([a-z0-9.]+)\)", key)
    return set(filter(None, match.groups())) if match else {key}


def _requirements(it, r, *, actual_code=None):
    """抽取双方可比较的参数。不可证实的要求需要人工确认。"""
    want = _ratings_text(f"{it.get('name','')} {it.get('spec','')}")
    have = _ratings_text(f"{r[0]} {r[6]}")
    warnings, blocked = [], []
    cat = category_of(it)
    for label, pattern in _RATINGS:
        requested = _ratings(pattern, want)
        if not requested:
            continue
        available = _ratings(pattern, have)
        if not available:
            warnings.append(label + "未知")
            continue
        if len(requested) != 1 or len(available) != 1:
            warnings.append(label + "有多组数值，请核对")
            continue
        a, *a_type = requested.pop()
        b, *b_type = available.pop()
        if label == "介质":
            aliases = {"NP0":"C0G", "NPO":"C0G"}
            wrong = aliases.get(a, a) != aliases.get(b, b)
        else:
            try:
                x, y = Fraction(a), Fraction(b)
                if label == "耐压" and cat not in ("capacitor", "resistor"):
                    wrong = y != x
                else:
                    wrong = y > x if label == "精度" else y < x
            except (ValueError, ZeroDivisionError):
                wrong = True
        if wrong:
            blocked.append(f"{label}不符 {a} / {b}")
        if label == "耐压" and a_type != b_type:
            if all(a_type + b_type):
                blocked.append("交流与直流耐压不符")
            elif "AC" in a_type + b_type or "DC" in a_type:
                warnings.append("请核对交流或直流耐压")
    spec = str(it.get("spec") or "").strip()
    if spec and cat not in VALUE_CATS:
        description = _CODE.sub("", spec).strip()
        if description and _norm_name(description) not in _norm_name(have) and not blocked:
            warnings.append("请核对器件参数")
    if it.get("brand") and _brands(it["brand"]).isdisjoint(_brands(r[1])):
        warnings.append("品牌不符或未知")
    code = item_code(it)
    if actual_code is None:
        actual_code = code_of(have)
    if code and code != actual_code:
        warnings.append("立创编码不符或未知")
    elif len(_codes(spec) | ({code} if code else set())) > 1:
        warnings.append("需求包含多个立创编码")
    return blocked, warnings


def _model_like(name):
    return (not explicit_code(name) and re.search(r"[a-z]", name, re.I)
            and re.search(r"\d", name) and not infer_value_cat(name))


def _check_candidate(need, row, *, same_code, actual_code, same_name, have_value, need_value):
    blocks, notes = _requirements(need, row, actual_code=actual_code)
    target = str(need.get("name") or "").strip()
    if need_value is not None:
        actual_cat = candidate_category(row[0], row[5], row[6])
        if actual_cat and actual_cat != category_of(need):
            blocks.append("元件类型不同")
        elif have_value is not None and have_value != need_value:
            blocks.append("标称值不同")
        elif have_value is None:
            notes.append("标称值未知")
        required_sub = need.get("sub") or need.get("subcat")
        if row[5] and primary_owner(required_sub) and required_sub != row[5]:
            blocks.append("子分类不同")
        elif not required_sub and row[5] in {"NTC热敏电阻","PTC热敏电阻","压敏电阻","光敏电阻",
                                             "排阻","排容","可调电阻 / 电位器","磁珠"}:
            notes.append("特殊元件，请核对子分类")
    elif not same_name:
        if same_code and _model_like(target) and _model_like(row[0]):
            blocks.append("同编码但型号不同")
        elif not same_code or _model_like(target):
            notes.append("型号不同")
    pkg = need.get("package")
    if pkg and row[2] and not pkg_match(pkg, row[2]):
        blocks.append("封装不同")
    elif pkg and not row[2]:
        notes.append("封装未知")
    elif not pkg and not same_code:
        notes.append("需求未注明封装")
    return blocks, notes


def offer_fit(need, offer):
    """在本机核对已授权的公开字段。原始 BOM 和搜索条件不发给好友服务。"""
    target = _norm_name(need.get("name"))
    actual = str(offer.get("name") or "").strip()
    spec = str(offer.get("spec") or "")
    wanted, code = item_code(need), item_code(offer)
    same_code = bool(wanted and wanted == code)
    cat = category_of(need)
    wanted_value = norm_value(cat, f"{need.get('name','')} {need.get('spec','')}")
    real_value = norm_value(cat, actual+" "+spec)
    same_name = bool(target and target == _norm_name(actual))
    if not (same_code or same_name or (wanted_value is not None and wanted_value == real_value)):
        return {"rank":3,"note":"请核对型号或标称值"}
    row = [actual, str(offer.get("brand") or ""), str(offer.get("package") or ""),
           "", "", offer.get("sub") or offer.get("subcat") or "", spec]
    blocks, warnings = _check_candidate(need, row, same_code=same_code, actual_code=code, same_name=same_name,
                                        have_value=real_value, need_value=wanted_value)
    return {"rank":2 if blocks else 1 if warnings else 0,
            "note":"，".join(blocks+warnings) or ("编码相同" if same_code else "主要参数相符")}


def match_items(items, data_dir, skip=""):
    holds = reserved(read(data_dir), skip)
    # 型号、编码、库位和标称值只需随库存行解析一次，不随 BOM 行数重复计算。
    stock_rows = []
    for sub, rows in tables.all_tables(data_dir).items():
        cat = primary_owner(sub)
        for row in rows:
            code = item_code({"name":row[0], "spec":row[6]})
            value = norm_value(cat, row[0]+" "+row[6])
            stock_rows.append((sub, row, identity(row), _norm_name(row[0]), code, cat, value))
    occurrences = Counter((sub, key) for sub, _, key, *_ in stock_rows)
    results = []
    for it in items:
        cat = category_of(it)
        need_val = norm_value(cat, f"{it.get('name','')} {it.get('spec','')}")
        name, code = _norm_name(it.get("name")), item_code(it)
        candidates = []
        for sub, r, key, actual, actual_code, row_cat, value in stock_rows:
            same_code = bool(code and code == actual_code)
            same_name = bool(name and name == actual)
            if not same_code:
                if need_val is not None:
                    if row_cat != cat or value != need_val:
                        continue
                elif not same_name and not _name_similar(name, actual):
                    continue
            blocked, notes = _check_candidate(it, r, same_code=same_code, actual_code=actual_code,
                                              same_name=same_name, have_value=value, need_value=need_val)
            if occurrences[(sub,key)] > 1:
                blocked.append("同库位有重复行，请在库存中先合并")
            qty = parse_qty(r[3])
            held = holds.get((sub,key),0)
            candidates.append(dict(subcat=sub, key=list(key), name=r[0], brand=r[1], package=r[2],
                                   qty=str(max(0,qty-held)), stock=qty, held=held, location=r[4],
                                   spec=r[6], match_type="blocked" if blocked else "similar" if notes else "exact",
                                   pkg_note="，".join(blocked+notes)))
        candidates.sort(key=lambda c: ({"exact":0,"similar":1,"blocked":2}[c["match_type"]],-int(c["qty"])))
        results.append({"item":it, "candidates":candidates})
    return results
