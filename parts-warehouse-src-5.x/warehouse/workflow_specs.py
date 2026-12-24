"""同封装候选的二次核对。检索条件只缩小范围，最终以双方实际参数为准。"""
import re

from warehouse import withdraw_match

_POWER = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)(?:/(\d+))?\s*(m?W)(?![a-z])", re.I)


def _power(part):
    value = f"{part.get('power') or ''} {part.get('name') or ''}"
    m = _POWER.search(value)
    if not m or m[2] == "0":
        return None
    return float(m[1]) / int(m[2] or "1") / (1000 if m[3].lower() == "mw" else 1)


def _tolerance(part):
    text = f"{part.get('tolerance') or ''} {part.get('name') or ''}"
    hit = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
    return float(hit[1]) if hit else None


def _passive_value(part, kind):
    return (withdraw_match.norm_value(kind, part.get("value") or "")
            or withdraw_match.norm_value(kind, part.get("name") or ""))


def passive_ok(a, b, kind):
    expected = _passive_value(a, kind)
    if not expected or expected != _passive_value(b, kind):
        return False
    target, offered = _tolerance(a), _tolerance(b)
    if target is not None and (offered is None or offered > target):
        return False
    if kind == "resistor":
        old_power, new_power = _power(a), _power(b)
        if old_power is not None and (new_power is None or new_power < old_power):
            return False
        if "电流采样" in (a.get("category") or "") or "分流器" in (a.get("category") or ""):
            if not old_power or not new_power or offered is None or offered > 1:
                return False
    return True


_DISCRETE_MODEL_RE = {
    "SS36": re.compile(r"SS36(?:B|-SMB)?"),
    "SMBJ30CA": re.compile(r"(?:TP)?SMBJ30CA(?:[-/,(].*)?"),
    "SMBJ33CA": re.compile(r"(?:TP)?SMBJ33CA(?:[-/,(].*)?"),
    "USBLC6-2SC6": re.compile(r"(?:TP)?USBLC6-2SC6(?:Y|[-/,(].*)?"),
    "PESD2CAN": re.compile(r"PESD2CAN(?:[-/,(].*)?"),
    "BSS138": re.compile(r"(?:H)?BSS138(?:LT1G|BK|L|AKAR)?(?:[-/,(].*)?"),
    "2N7002": re.compile(r"(?:H|HT)?2N7002(?:E|BK|K)?(?:[-/,(].*)?"),
}
_TVS_ESD_FAMILIES = {"SMBJ30CA", "SMBJ33CA", "USBLC6-2SC6", "PESD2CAN"}


def _discrete_model_ok(name, family):
    pat = _DISCRETE_MODEL_RE.get(family)
    return bool(pat and pat.fullmatch(name))


def discrete_ok(a, b, family, voltage, amps):
    model = str(a.get("model") or "").strip().upper()
    other = str(b.get("model") or "").strip().upper()
    if not model or not other:
        return False
    # 白名单内的通用分立/TVS/ESD/肖特基型号允许厂商前缀及编带/品牌后缀，
    # 拒绝异系列及不同封装派生型号（如 PESD2CANFD、2N7002KW、BSS138PW）。
    if family == "SS36":
        if not all(_discrete_model_ok(name, family) for name in (model, other)):
            return False
        if not all("肖特基" in (p.get("category") or "") for p in (a, b)):
            return False
    elif family in _DISCRETE_MODEL_RE:
        if not all(_discrete_model_ok(name, family) for name in (model, other)):
            return False
        if a.get("category") != b.get("category"):
            return False
    elif model != other or a.get("category") != b.get("category"):
        return False
    left, right = (str(p.get("name") or "") for p in (a, b))
    for tag in ("单向", "双向", "N沟道", "P沟道"):
        if tag in left and tag not in right:
            return False
    ev, ov = voltage(left), voltage(right)
    ei, oi = amps(left), amps(right)
    if ev is None or ov is None or ei is None or oi is None:
        return False
    if family in _TVS_ESD_FAMILIES:
        if family == "USBLC6-2SC6":
            if abs(ov - ev) > 0.25:
                return False
        elif ov != ev:
            return False
        if oi < ei:
            return False
    elif ov < ev or oi < ei:
        return False
    return True
