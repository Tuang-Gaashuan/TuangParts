"""按单板位号读取装配表。与采购、实收数量分开，保持原厂型号和设计值可追溯。"""
import re

from warehouse import category_match, withdraw_match
from warehouse.util import units


_FIELDS = {
    "refs": ("位号", "板上位号", "元件位号", "器件位号", "ref", "refs", "reference", "references",
             "refdes", "designator", "designators", "referencedesignator"),
    "model": ("原板型号", "设计厂号", "原厂型号", "mpn", "manufacturerpartnumber", "manufacturerpart", "制造商型号",
              "型号", "元件型号", "厂商型号", "商品型号", "model", "partnumber", "名称", "name"),
    "fallback": ("型号", "元件型号", "厂商型号", "商品型号", "model", "partnumber", "名称", "name"),
    "value": ("设计值", "标称", "标称值", "value", "值", "comment"),
    "code": ("lcsc", "lcscpart#", "lcscpart", "lcscpartnumber", "supplierpart", "原立创号", "立创编号", "立创编码",
             "立创料号", "立创商城编号", "嘉立创编号", "c编码", "c码", "商品编码", "商品编号", "code"),
    "purchase": ("采购厂号", "选用料号", "采购或取用型号", "采购或取用厂号", "用券增购", "实购或取用"),
    "plan": ("方案",),
    "boards": ("装配板序",),
    "original": ("原板型号", "设计厂号", "原厂型号"),
    "trace": ("原编号（只作追溯）", "原编号(只作追溯)", "原立创号", "原设计编号", "原编号"),
    "qty": ("单板用量", "每板", "单板数量", "数量", "用量", "qty", "quantity"),
    "assembly": ("装配", "装配状态", "是否贴装", "贴装", "assembly", "populate", "fitted", "mount"),
    "exclude": ("dnp", "dnf", "dni", "不贴装", "不装", "excludefrombom", "选装"),
    "package": ("封装", "封装格式", "package", "footprint"),
    "brand": ("品牌", "厂牌", "制造商", "brand", "manufacturer"),
    "spec": ("规格参数", "规格", "描述", "description"),
    "note": ("备注", "note", "remarks"),
    "category": ("分类", "子分类", "元件类型", "器件分类", "category", "type"),
}


def _columns(row):
    labels = {str(value).strip().lower().replace(" ", ""): i for i, value in enumerate(row) if value}
    return {key: next(labels[name] for name in names if name in labels)
            for key, names in _FIELDS.items() if any(name in labels for name in names)}


def header(rows):
    """优先装配表，其次按原型号及位号还原的采购表。"""
    best = (0, 0, {})
    for index, row in enumerate(rows[:20]):
        cols = _columns(row)
        if not (cols.keys() & {"model", "code", "value", "purchase"}):
            continue
        if "refs" not in cols and not ("qty" in cols and cols.keys() & {"assembly", "exclude"}):
            continue
        score = len(cols) + 5 * ("refs" in cols) + 5 * bool(cols.keys() & {"assembly", "exclude"})
        if "purchase" in cols:
            score = 1
        if score > best[0]:
            best = score, index, cols
    return best


_OMIT = re.compile(
    r"^(?:(?:DNP|DNF|DNI|DNL|NC|N/C|OPTIONAL|PCB[ -]?ONLY|NOT (?:FITTED|MOUNTED)|DO NOT (?:FIT|POPULATE))\b"
    r"|不装|不贴|空贴|选装|仅焊盘|板上焊盘)", re.I)
_MARK = re.compile(r"(?:^|[/,\s(（])(?:DNP|DNF|DNI|DNL|不装|不贴装|不贴|空贴|选装)(?:[/,\s)）]|$)", re.I)
_RANGE = re.compile(r"([a-zA-Z]+)(\d{1,7})[-~～–—]([a-zA-Z]*)(\d{1,7})")
_REF = re.compile(r"[a-zA-Z]+[0-9]+[a-zA-Z]?")


def _refs(text):
    refs = []
    for token in re.split(r"[,，、;；\s]+", text.strip()):
        if not token:
            continue
        match = _RANGE.fullmatch(token)
        if not match:
            if not _REF.fullmatch(token):
                return []  # 非标准位号可配合明确用量保留，但不能据此推算数量。
            refs.append(token)
            continue
        prefix, start, other, end = match.groups()
        if (other and other.upper() != prefix.upper()) or not 0 <= int(end) - int(start) < 3000:
            raise ValueError(f"请核对位号范围 {token}")
        width = len(start) if start.startswith("0") else 1
        refs.extend(prefix + str(n).zfill(width) for n in range(int(start), int(end) + 1))
    return refs


def _passive(prefix, model, value, package):
    """限于对应的位号解读无源件简记。不能把芯片型号中的数字当作封装或耐压。"""
    if prefix not in ("C", "R", "RN", "L"):
        return value, package
    if prefix == "C":
        value = re.sub(r"^(\d+(?:\.\d+)?[pnuµμ]\d*(?:f)?)\s*/\s*(\d+(?:\.\d+)?)(?:v)?(?=\s|$)",
                       r"\1 \2V", value, flags=re.I)
    elif prefix == "RN":
        value = re.sub(r"^(\d+)\s*[x×]\s*(?=\d)", r"\1 × ", value, flags=re.I)
    cat = {"C": "capacitor", "L": "inductor"}.get(prefix, "resistor")
    if value and value != model:
        tokens = value.split()
        i = 2 if prefix == "RN" and len(tokens) >= 3 and tokens[1] == "×" else 0
        token = tokens[i]
        unit = re.match(r"\d+(?:\.\d+)?(?:[pnuµμmrk]\d{0,3})?(?:[fhΩ]|ohms?)?", token, re.I)
        formatted = withdraw_match.value_label(cat, unit[0]) if unit else ""
        if formatted:
            tokens[i] = formatted + token[unit.end():]
        elif prefix == "R" and re.fullmatch(r"\d+(?:\.\d+)?", token):
            tokens[i] += "Ω"
        value = " ".join(tokens)
    if not package and prefix in ("R", "C") and withdraw_match.value_label(cat, value):
        match = re.match(r"^[A-Za-z]{0,4}(0201|0402|0603|0805|1206|1210|1812|2010|2512)(?=[A-Za-z])", model)
        if match:
            package = match[1]
    return value, package


def _board_numbers(text, line):
    """拆分采购只能用明确列出的板号证明互斥。「全部板」或含糊描述不能作为去重依据。"""
    match = re.fullmatch(r"第\s*([1-9][0-9]*(?:\s*[,，、]\s*[1-9][0-9]*)*)\s*板", text)
    if not match:
        return set()
    numbers = re.findall(r"[0-9]+", match[1])
    if len(numbers) != len(set(numbers)):
        raise ValueError(f"第 {line} 行装配板序重复，请核对采购方案")
    return set(numbers)


def parse(rows, sheet="", *, for_pricing=False):
    score, index, cols = header(rows)
    # 单独核价也接收只有型号 / 编码及数量的清单。优先级低于带位号的原板表。
    if not score and for_pricing:
        for index, row in enumerate(rows[:20]):
            cols = _columns(row)
            if "qty" in cols and cols.keys() & {"model", "code", "value"}:
                score = 1
                break
    if not score:
        return None
    from_quote = "purchase" in cols
    if from_quote and not {"original", "refs"}.issubset(cols):
        raise ValueError("采购方案缺少原板型号或位号，请用单板 BOM 导入，避免把实购数量当成单板用量")
    items, seen = {}, set()
    dropped = counted = merged = partial_refs = 0
    split_rows, plans = {}, set()
    for line, row in enumerate(rows[index + 1:], index + 2):
        def get(key):
            col = cols.get(key)
            return str(row[col]).strip() if col is not None and col < len(row) and row[col] is not None else ""

        model = get("original") if from_quote else get("model") or get("fallback")
        value, ref = get("value"), get("refs")
        raw_code = get("trace" if from_quote else "code")
        code = withdraw_match.explicit_code(raw_code)
        if for_pricing and not code and not from_quote:
            code = raw_code.upper()  # 保留错误输入，供核价页标出无效编码。
        flag = get("assembly")
        if (_OMIT.match(flag) or flag.casefold() in ("0", "false", "否", "no")
                or get("exclude").casefold() in ("1", "true", "yes", "y", "是", "✓", "x", "dnp", "dnf", "dni", "选装")
                or _OMIT.fullmatch(model) or _OMIT.fullmatch(value)
                or _MARK.search(" ".join((model, value) if from_quote else (model, value, get("spec"), get("note"))))):
            dropped += 1
            continue
        if not ref and (not (model or value or code) or re.match(r"^(合计|总计|小计|total\b)", model, re.I)):
            continue
        refs = _refs(ref)
        if from_quote:
            if not refs:
                raise ValueError(f"第 {line} 行无法按位号还原单板用量，请改用原始 BOM")
            plan = get("plan")
            plans.add(plan)
            if len(plans) > 1:
                raise ValueError(f"第 {line} 行混入其他方案或缺少方案名，请按单一方案导入")
            # 只在还原单板时折叠跨板采购行。位号集合、原件、标称均须相同，
            # 不用替代件、补查编码、整批需求或凑单量推测原板。
            boards = _board_numbers(get("boards"), line)
            positions = frozenset(pos.upper() for pos in refs)
            if boards and plan and model and code and len(positions) == len(refs):
                prior = split_rows.setdefault((positions, model, code, value), set())
                if prior.intersection(boards):
                    raise ValueError(f"第 {line} 行装配板序与位号重复，请核对采购方案")
                repeated = bool(prior)
                prior.update(boards)
                if repeated:
                    merged += 1
                    continue
        for pos in refs:
            if pos.upper() in seen:
                raise ValueError(f"第 {line} 行位号 {pos} 重复，请检查是否混入其他方案或多套用量")
            seen.add(pos.upper())
        if get("qty") and not from_quote:
            qty = units(get("qty"), f"第 {line} 行数量")
            if for_pricing and refs and qty > len(refs):
                # 报价表可能仅列样例位号，保留明确的采购数量并向用户提示。
                partial_refs += 1
            elif refs and qty != len(refs):
                raise ValueError(f"第 {line} 行数量为 {qty}，与 {len(refs)} 个位号不符，请核对单板用量")
        else:
            qty = len(refs)
            counted += qty
        if for_pricing and not qty:
            raise ValueError(f"第 {line} 行缺少有效数量或位号，无法计算采购量")
        prefix = re.match(r"[A-Za-z]+", ref)
        prefix = prefix[0].upper() if prefix else ""
        # 采购替代行的封装和品牌属于实际采购件，不能反填为原板选型条件。
        brand, package, note = ("", "", "") if from_quote else (get("brand"), get("package"), get("note"))
        # PCB 私有焊盘名称和商品编号不是实物封装，留在备注供回查。
        if package and (package.upper() in ("LAND_" + ref.upper(), "PAD_" + ref.upper()) or
                        (code and (package.upper() == code or package.upper().startswith(code + "-")))):
            note = (note + " " + package).strip()
            package = ""
        source_package = package
        value, package = _passive(prefix, model, value, package)
        name = model or value or code
        if not name:
            raise ValueError(f"第 {line} 行位号 {ref} 没有型号、标称值或立创编码，请补充后再导入")
        if prefix in ("J", "CN", "P") and model and code and value and value != model:
            note = (note + f" {ref} {value}").strip()
            value = ""  # 接插件的 Value 通常记录接口名称，同一连接器可用于不同接口。
        spec = " ".join(dict.fromkeys(x for x in (value, "" if from_quote else get("spec"), code) if x and x != name))
        key = name, code, package, brand, spec, get("category"), prefix, line if not qty or not refs else None
        if key not in items:
            items[key] = dict(name=name, code=code, package=package, brand=brand, spec=spec,
                              qty="", refs="", category=get("category"), note="", location="", inferred_qty=False,
                              raw=" ".join(filter(None, (name, spec, package))))
        entry = items[key]
        if package and not source_package:
            entry["packageInferred"] = True
        entry["qty"] = str(int(entry["qty"] or 0) + qty) if qty else ""
        entry["refs"] = " ".join(filter(None, (entry["refs"], " ".join(refs) or ref)))
        if note and note not in entry["note"].split("；"):
            entry["note"] = "；".join(filter(None, (entry["note"], note)))
        if prefix == "RN":
            entry["sub"] = "排阻"
    if for_pricing:
        return dict(items=list(items.values()), dropped_nc=dropped, partialRefs=partial_refs,
                    bomSheet=sheet, fromQuote=from_quote, mergedBoardRows=merged)
    return dict(items=category_match.enrich(list(items.values())), mode="rules", dropped_nc=dropped,
                countedRefs=counted, bomSheet=sheet, fromQuote=from_quote, mergedBoardRows=merged)
