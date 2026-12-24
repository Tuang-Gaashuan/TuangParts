# -*- coding: utf-8 -*-
"""入库解析：粘贴文本（规则 / AI）、Excel（结构化直读，表头认不出再交 AI）。

所有解析结果统一成预览条目：
  {name, brand, package, qty, spec, location, note, sub, raw}
sub 是有效子分类名，认不出就是「未分类」；预览里可以改，确认后交给 /api/intake/commit。
"""
import difflib
import json
import os
import re
import zipfile
from io import BytesIO

import xlrd
from openpyxl import load_workbook

from warehouse import bom_import, category_match, llm, withdraw_match
from warehouse.config import CATEGORIES, primary_owner
from warehouse.tables import UNCAT

BATCH = 40

# 位号/编号模式: 如 C1、R2、L3、U5、D1、LED1、SW2、FB1、XTAL1 (字母前缀 + 纯数字结尾)。
# 嘉立创等 EDA 导出的 BOM 常把 Comment 列填成位号编号, 不能当作元件名称。
PART_REF_RE = re.compile(
    r"^(C|R|L|D|U|Q|F|J|P|SW|LED|EC|FB|T|CN|XTAL|BZ|LS|BT|RN|JK|X|Y|Z|K)\d+$",
    re.IGNORECASE,
)


def _fix_part_ref_name(items: list) -> list:
    """名称是位号编号 (C1/R2/L3...) 时, 依次用 规格参数 → 原始描述 替换 (原地修改)。

    库存质量红线: 位号编号绝不允许作为元件名称入库。
    """
    for it in items:
        name = (it.get("name") or "").strip()
        if not name or name == it.get("code") or not PART_REF_RE.match(name):
            continue
        spec = (it.get("spec") or "").strip()
        raw = (it.get("raw") or "").strip()
        if spec and not PART_REF_RE.match(spec):
            it["name"] = spec
        elif raw and not PART_REF_RE.match(raw):
            it["name"] = raw[:40]
    return items


# NC/DNP/不贴装 标记：两边必须是分隔符(避免误伤真实型号, 如 NC7SZ08 安森美逻辑门)。
NC_TOKEN_RE = re.compile(
    r"(^|[/,\s(（])\s*(NC|DNP|N/C|不贴装|不贴|空贴)\s*([/,\s)）]|$)",
    re.IGNORECASE,
)


def _drop_nc_items(items: list) -> list:
    """剔除带 NC/DNP/不贴装 标记的行 (不贴装的元件不入库)。"""
    kept = []
    for it in items:
        text = " ".join(str(it.get(k) or "") for k in ("name", "spec", "raw"))
        if NC_TOKEN_RE.search(text):
            continue
        kept.append(it)
    return kept


def _normalize_quantity(value, default="") -> str:
    """把 Excel 中常见的数量写法统一成可参与倍数计算的整数文本。"""
    text = str(value or "").strip()
    if not text:
        return default
    match = re.fullmatch(r"[+]?\d+(?:\.\d+)?(?:\s*(?:件|只|片|个|颗|pcs))?", text.replace(",", ""), re.I)
    if not match:
        return default
    try:
        number = float(re.match(r"[+]?\d+(?:\.\d+)?", match.group(0))[0])
    except ValueError:
        return default
    if number < 0 or not number.is_integer():
        return default
    return str(int(number)) if number.is_integer() else str(number)


# 电容容值模式: 数字 + 单位 (uF/nF/pF/mF/F), 大小写/µ 均可
CAP_VALUE_RE = re.compile(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?\s*[uµμnpm]?F(?![A-Za-z0-9])", re.IGNORECASE)


def _normalize_capacitor(items: list) -> list:
    """电容规格规范化: 名称只留容值, 混入名称的 耐压/材质 拆分到规格参数。

    如 "1UF@35V" → name="1uF", spec="35V";
       "10uF 50V X7R" → name="10uF", spec="50V X7R"。
    """
    for it in items:
        cat = it.get("cat_key") or ""
        subcat = it.get("subcat") or ""
        if cat != "capacitor" and "电容" not in str(subcat):
            continue  # 只处理电容类
        name = (it.get("name") or "").strip()
        m = CAP_VALUE_RE.search(name)
        if not m:
            continue
        cap = withdraw_match.value_label("capacitor", m.group(0))
        if not cap:
            continue
        rest = (name[:m.start()] + " " + name[m.end():]).strip()
        rest = re.sub(r"[/@|,;（）()\s]+", " ", rest).strip()  # 分隔符归一
        it["name"] = cap   # 名称统一为规范化容值 (如 1uF)
        if rest:
            spec = (it.get("spec") or "").strip()
            if rest.lower() not in spec.lower():
                it["spec"] = (rest + " " + spec).strip() if spec else rest
    return items



def _category_tree_text(categories: list[str] | None = None) -> str:
    """生成分类树文本；可限定候选大类以缩短 OCR AI 提示词。"""
    lines = []
    keys = categories or list(CATEGORIES)
    for key in keys:
        name, subs = CATEGORIES[key]
        if subs:
            lines.append(f"{name}: {', '.join(subs)}")
        else:
            lines.append(f"{name}: (无子分类)")
    return "\n".join(lines)



def _match_subcat(name: str, subcat_list: list) -> str:
    """模糊匹配子分类名, 返回最接近的; 无匹配返回空。"""
    best, score = "", 0
    for s in subcat_list:
        r = difflib.SequenceMatcher(None, name.lower(), s.lower()).ratio()
        if r > score:
            best, score = s, r
    return best if score >= 0.5 else ""


def _match_cat_subcat(cat_name: str, subcat_name: str) -> tuple:
    """匹配一级分类+子分类, 返回 (cat_key, subcat)。匹配失败返回 (None, None)。"""
    # 先按一级分类名精确/模糊匹配
    cat_keys = [k for k, (n, _) in CATEGORIES.items() if n == cat_name]
    if not cat_keys:
        best, score = None, 0
        for k, (n, _) in CATEGORIES.items():
            r = difflib.SequenceMatcher(None, cat_name.lower(), n.lower()).ratio()
            if r > score:
                best, score = k, r
        cat_keys = [best] if best and score >= 0.4 else []
    if not cat_keys:
        return None, None
    key = cat_keys[0]
    subs = CATEGORIES[key][1]
    subcat = _match_subcat(subcat_name, subs) if subs else ""
    if not subs:
        subcat = ""   # 无子分类的大类
    return key, subcat



def finalize(items: list) -> tuple:
    """位号名修正 → 电容规范化 → 去 NC，再统一成预览条目。返回 (条目, 剔除的 NC 数)。"""
    n = len(items)
    items = _drop_nc_items(_normalize_capacitor(_fix_part_ref_name(items)))
    out = []
    for it in items:
        sub = str(it.get("subcat") or "").strip()
        out.append({
            "name": str(it.get("name") or "").strip(), "brand": str(it.get("brand") or "").strip(),
            "package": str(it.get("package") or "").strip(), "qty": _normalize_quantity(it.get("qty")),
            "spec": str(it.get("spec") or "").strip(), "location": str(it.get("location") or "").strip(),
            "note": str(it.get("note") or "").strip(), "raw": str(it.get("raw") or "").strip(),
            "inferred_qty": bool(it.get("inferred_qty")), "refs": it.get("refs", ""), "code": it.get("code", ""),
            "sub": sub if sub and primary_owner(sub) else UNCAT, "category": it.get("category", ""),
        })
    return category_match.enrich(out), n - len(items)


def _ai_rows(data, batch: list, idx_key: str) -> list:
    rows = data.get("items", data.get("data", [])) if isinstance(data, dict) else data
    out = []
    for d in rows or []:
        if not isinstance(d, dict):
            continue
        _cat, subcat = _match_cat_subcat(str(d.get("cat", "")), str(d.get("subcat", "")))
        raw = ""
        try:
            i = int(d.get(idx_key, -1))
            for cand in (i, i - 1) if idx_key == "row" else (i,):   # Excel 行号模型可能从 1 数
                if 0 <= cand < len(batch):
                    b = batch[cand]
                    raw = b if isinstance(b, str) else " ".join(str(c) for c in b if c is not None)
                    break
        except (TypeError, ValueError):
            pass
        out.append({**{k: str(d.get(k) or "").strip() for k in ("name", "brand", "package", "spec")},
                    "qty": d.get("qty", ""), "subcat": subcat or "", "raw": raw})
    return out


# ── 文本 ─────────────────────────────────────────────
def parse_text_rules(text: str) -> dict:
    from warehouse.rules import RuleParser
    rp = RuleParser()
    items, dropped = finalize(rp.parse_text(text))
    return {"items": items, "dropped_nc": dropped + rp.dropped_nc}


def parse_text_ai(text: str, cfg: dict) -> dict:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    client = llm.Client(cfg)
    tree = _category_tree_text()
    items = []
    for start in range(0, len(lines), BATCH):    # 分批，防止输出被截断只剩前几条
        batch = lines[start:start + BATCH]
        prompt = f"""你是电子元器件仓库管理员。下面有多条元器件描述, 每条可能是单独一行或编号条目。
请逐条解析, 输出 JSON 数组, 每项结构:
{{"index": 行号, "name": 型号或名称, "brand": 品牌, "package": 封装, "qty": 数量,
  "spec": 电气参数(阻值/容值/耐压/精度/频率等合并), "cat": 一级分类名, "subcat": 子分类名}}

分类体系 (一级分类: 子分类):
{tree}

规则:
- 每条输出一个对象, index 对应用户文本的行号(本批从0开始)。
- 解析不出品牌/封装/数量的字段用空字符串。
- qty 是数字或"个/片/只"等数量, 没有则缺失留空。
- name 填型号或规格值(如 10uF、10kΩ、STM32F103C8T6); 若内容只是位号编号(如 C1、R2、L3、U5 这种 字母+数字), 不要当作 name。
- 电容: name 只填容值(如 10uF、100nF), 耐压(如 50V、25V)和材质(如 X7R、X5R、C0G、电解、钽)必须提取出来放进 spec, 格式如 "50V X7R"。
- cat/subcat 从上面分类体系里选最匹配的, 认不准时 cat 填最接近的, subcat 填空。
- 必须解析本批全部 {len(batch)} 条, 一条都不能漏。
- 只输出紧凑 JSON 数组(不要缩进换行), 不要多余文字。

用户文本:
{chr(10).join(f"[{i}] {ln}" for i, ln in enumerate(batch))}"""

        items += _ai_rows(llm.extract_json(client.chat(prompt, temperature=0.05, max_tokens=8192)), batch, "index")
    items, dropped = finalize(items)
    return {"items": items, "dropped_nc": dropped, "usage": client.usage}


# ── Excel ────────────────────────────────────────────
def _parse_structured_rows(header: list, data_rows: list) -> list | None:
    """直接解析具备明确字段的采购/库存表；表头不明确时返回 None 交给 AI。"""
    normalized = [str(cell).strip().lower().replace(" ", "") for cell in header]

    def column(*names):
        # 精确字段优先，避免商品名称列出现在前面时盖掉后面的型号。
        for name in names:
            if name in normalized:
                return normalized.index(name)
        for index,value in enumerate(normalized):
            if any(len(name)>1 and name in value for name in names):
                return index
        return None

    code_col = column("c编码","立创编号","立创编码","立创商城编号","立创料号","商品编号","商品编码","嘉立创编号","lcscpart#","lcscpartnumber","lcsc","supplierpart","物料编码")
    ref_col = column("位号","designator","reference","ref")
    name_col = column("商品型号", "型号", "制造商型号", "厂商型号", "元件型号", "model", "manufacturerpart", "manufacturerpartnumber", "partnumber", "mpn", "value", "值", "名称","name")
    if name_col is None:
        name_col = code_col if code_col is not None else column("comment","规格")
    location_col = column("库位","location")
    brand_col = next((i for i, v in enumerate(normalized) if v in ("品牌", "商品品牌","厂家品牌","manufacturer", "brand", "制造商","厂牌")),None)
    package_col = column("封装格式", "封装", "package", "footprint")
    qty_col = column("实收数量","发货数量","订购数量","购买数量","商品数量", "单板用量", "数量", "quantity", "qty")
    desc_cols = list(dict.fromkeys([
        column("商品名称", "描述", "description", "comment"),
        column("规格参数","规格"),
    ]))
    note_col = column("备注","remarks","note")
    type_col = column("子分类","商品分类","商品类目","物料分类","元件分类","器件分类","商品类型", "元件类型","产品类别","分类","category","catalog","type")
    if name_col is None or (qty_col is None and desc_cols == [None] and ref_col is None):
        return None

    def value_at(row, index):
        if index is None or index >= len(row) or row[index] is None:
            return ""
        return str(row[index]).strip()

    items = []
    for row in data_rows:
        name = value_at(row, name_col)
        desc = " ".join(dict.fromkeys(filter(None, (value_at(row, c) for c in desc_cols))))
        # 导出的采购报表常在明细后附“合计金额/说明”行；没有型号和描述即不是物料。
        if not name and not desc:
            continue
        raw = " ".join(value_at(row, index) for index in range(len(header))).strip()
        category_text = " ".join((value_at(row, type_col), desc, name))
        explicit = value_at(row,type_col)
        hint = category_match.match({"name":name, "spec":desc, "category":explicit,
                                     "package":value_at(row,package_col)})
        subcat = hint["sub"]
        # 冲突行保留原型号和全部证据，不能用宽松关键词覆盖。无证据时才查旧规则。
        if not hint["options"] and not category_match.untyped_cable(category_text):
            folded = category_text.casefold()
            subcat = max((s for s in category_match._ALL if s and s.casefold() in folded),
                         key=lambda x:(len(x),x), default="")
            if not subcat:
                from warehouse.rules import RuleParser
                classified = RuleParser().parse_line(category_text)
                subcat = classified["subcat"] if classified else ""
        cat_key = primary_owner(subcat)
        # 被动件优先用可检索的数值作名称；商品型号保留在规格，避免丢失精确料号。
        passive_value = withdraw_match.value_label(cat_key, desc)
        spec = desc
        code = withdraw_match.explicit_code(value_at(row,code_col))
        if code and withdraw_match.code_of(spec) != code:
            # 正式库存没有独立编码列，歧义短码需留下明确标签才能与位号、封装区分。
            label = code if withdraw_match.code_of(code) else f"立创编号:{code}"
            spec = f"{spec} {label}".strip()
        if name and passive_value and name.lower() not in spec.lower():
            spec = f"{name} {spec}".strip()
        items.append({
            "name": passive_value or name or desc,
            "brand": value_at(row, brand_col),
            "code": code, "note": value_at(row,note_col), "refs": value_at(row,ref_col), "location": value_at(row, location_col),
            "package": value_at(row, package_col),
            "qty": _normalize_quantity(value_at(row, qty_col)),
            "spec": spec,
            "cat_key": cat_key,
            "subcat": subcat, "category": explicit,
            "raw": raw,
        })
    return items

def _detect_header_row(rows: list) -> int:
    """在前置标题/汇总行之后，自动定位最像字段名的表头行。"""
    header_tokens = {
        "订单", "料号", "商品", "型号", "名称", "品牌", "封装", "规格", "数量",
        "数量", "单位", "价格", "金额", "日期", "编号", "位号", "comment", "value",
        "part", "model", "value", "值", "reference", "ref", "footprint", "package",
        "manufacturer", "quantity", "qty", "description", "remarks", "comment",
    }
    best_index, best_score = 0, -1
    # 仅从前 20 行找表头，避免把后续真实数据误判为表头。
    for index, row in enumerate(rows[:20]):
        cells = [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]
        if not cells:
            continue
        score = 0
        for cell in cells:
            normalized = cell.lower().replace(" ", "")
            if any(token in normalized for token in header_tokens):
                score += 1
        # 表头通常至少有两个字段关键词；同分时取更靠前的一行。
        if score > best_score:
            best_index, best_score = index, score
    return best_index if best_score >= 2 else 0

def _read_excel_rows(file_bytes: bytes, filename: str, *, bom_info=None) -> list:
    """读取 .xlsx/.xls 为行数据；后缀与实际文件格式不一致时给出可理解的错误。"""
    suffix = os.path.splitext(filename)[1].lower()
    is_zip = file_bytes.startswith(b"PK\x03\x04")

    def best_sheet(candidates):
        def score(entry):
            i, _, rows = entry
            board = bom_import.header(rows)[0] if bom_info is not None else 0
            return board, _sheet_header_score(rows), -i
        if not candidates:
            return []
        _, title, rows = max(candidates, key=score)
        if bom_info is not None:
            bom_info["sheet"] = title
        return rows

    if suffix in (".csv", ".tsv", ".txt") and not is_zip:
        import csv, io
        try:
            text = file_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = file_bytes.decode("gb18030")
        return list(csv.reader(io.StringIO(text), delimiter="\t" if "\t" in text.split("\n")[0] else ","))
    if suffix == ".xls" and not is_zip:
        try:
            book = xlrd.open_workbook(file_contents=file_bytes)
            candidates = []
            for index in range(book.nsheets):
                sheet = book.sheet_by_index(index)
                rows = [sheet.row_values(i) for i in range(sheet.nrows)]
                candidates.append((index, sheet.name, rows))
            return best_sheet(candidates)
        except xlrd.biffh.XLRDError as e:
            raise ValueError("该文件不是可读取的 Excel 工作簿，请用 Excel/WPS 另存为 .xlsx 后再导入。") from e

    try:
        wb = load_workbook(BytesIO(file_bytes), data_only=True, read_only=True)
    except zipfile.BadZipFile as e:
        if suffix == ".xls":
            raise ValueError("文件扩展名是 .xls，但实际内容不是标准 Excel 文件。请用 Excel/WPS 打开后“另存为” .xlsx，再导入。") from e
        raise ValueError("该 .xlsx 文件内容不完整或并非真正的 Excel 文件。请用 Excel/WPS 打开并“另存为”新的 .xlsx 后重试。") from e
    try:
        candidates = []
        for index, ws in enumerate(wb.worksheets):
            rows = list(ws.iter_rows(values_only=True))
            candidates.append((index, ws.title, rows))
        return best_sheet(candidates)
    finally:
        wb.close()

def _sheet_header_score(rows: list) -> int:
    """为工作表评分，选择最像 BOM/采购明细的工作表。"""
    if not rows:
        return -1
    header_index = _detect_header_row(rows)
    cells = [str(cell).strip().lower().replace(" ", "")
             for cell in rows[header_index] if cell is not None and str(cell).strip()]
    tokens = (
        "型号", "商品型号", "model", "mpn", "value", "值", "数量", "qty",
        "quantity", "封装", "package", "footprint", "品牌", "brand", "manufacturer",
        "reference", "位号", "description", "描述",
    )
    return sum(1 for cell in cells if any(token in cell for token in tokens))


MAP_FIELDS = {"name":"型号","qty":"数量","package":"封装","brand":"品牌","location":"库位",
              "refs":"位号","spec":"规格参数","code":"立创编码","note":"备注","sub":"元件类型"}


def sample_columns(data, filename):
    rows = _read_excel_rows(data,filename)
    if not rows:
        raise ValueError("文件为空")
    width=max(len(r) for r in rows)
    if width<2:
        raise ValueError("未找到多个字段，可直接用文本解析")
    return {"sample":[[str(x).strip()[:100] if x is not None else "" for x in r[:160]] for r in rows[:23]],
            "count":len(rows),"width":min(width,160),"start":min(_detect_header_row(rows)+2,len(rows))}


def parse_columns(data, filename, mapping):
    rows=_read_excel_rows(data,filename)
    start=int(mapping.get("start",0))-1
    fields=mapping.get("fields",{})
    if start<0 or start>=len(rows) or not isinstance(fields,dict) or not {"name","qty"}.issubset(fields):
        raise ValueError("请设置首行、型号和数量列")
    width=min(160,max(len(r) for r in rows))
    header=[""]*width
    for k,i in fields.items():
        if k not in MAP_FIELDS or type(i)!=int or not 0<=i<width or header[i]:
            raise ValueError("列分配无效，请为每个字段选择不同的列")
        header[i]=MAP_FIELDS[k]
    got = _parse_structured_rows(header,rows[start:])
    items,dropped = finalize(got or [])
    return {"items":items,"dropped_nc":dropped,"mode":"rules"}


def parse_excel(file_bytes: bytes, filename: str, cfg, *, bom=False) -> dict:
    """表头能认出型号/数量列就直接读（不用 AI）；认不出且配了 AI 就分批交给 AI；都不行报错。"""
    info = {} if bom else None
    rows = _read_excel_rows(file_bytes, filename, bom_info=info)
    if not rows:
        return {"items": [], "dropped_nc": 0}
    if filename.lower().endswith(".txt") and all(len(r) < 2 for r in rows):
        return {"mode":"rules", **parse_text_rules("\n".join(r[0] for r in rows if r))}
    if bom:
        board = bom_import.parse(rows, info.get("sheet", ""))
        if board is not None:
            return board
    hi = _detect_header_row(rows)
    header = [str(c).strip() if c is not None else "" for c in rows[hi]]
    data_rows = rows[hi + 1:]
    got = _parse_structured_rows(header, data_rows)
    if got is not None:
        items, dropped = finalize(got)
        return {"items": items, "dropped_nc": dropped, "mode": "rules"}
    if not cfg:
        raise RuntimeError("认不出这张表的表头，请点击「指定列导入」手动对应型号和数量，或主动选择 AI 解析")
    client = llm.Client(cfg)
    tree = _category_tree_text()
    items = []
    for start in range(0, len(data_rows), BATCH):
        batch = data_rows[start:start + BATCH]
        prompt = f"""你是一个电子元器件 BOM 表分析助手。下面是一个 Excel 表格的内容:
表头: {json.dumps(header, ensure_ascii=False)}
本次数据行 (共 {len(batch)} 行, 全部列出):
{json.dumps([[str(c) if c is not None else "" for c in r] for r in batch], ensure_ascii=False)}

请分析每一列的含义, 并逐行解析每条元器件。输出 JSON:
{{"columns": {{"name": 列号, "brand": 列号, "package": 列号, "qty": 列号, "spec": 列号或null}},
 "items": [{{"row": 行号, "name": "...", "brand": "...", "package": "...", "qty": "...",
            "spec": "...", "cat": "一级分类名", "subcat": "子分类名"}}]}}
列号从 0 开始 (0 为第一列)。表头可能是 位号/型号/描述/数量/封装/规格/品牌 等任意叫法, 按实际含义识别。
分类体系 (一级分类: 子分类):
{tree}
找不到对应列的字段填空, qty 未提供时留空。
name 应填型号或规格值(如 10uF、10kΩ、STM32F103C8T6); 若某列只是位号编号(如 C1/R2/L3/U5 这种 字母+数字), 不要把它当 name, 用规格/值列作为 name。
电容: name 只填容值(如 10uF、100nF), 耐压(如 50V、25V)和材质(如 X7R、X5R、C0G、电解、钽)必须提取进 spec, 格式如 "50V X7R"。
必须解析本批全部 {len(batch)} 行, 一条都不能漏。
只输出紧凑 JSON(不要缩进换行), 不要多余文字。"""

        items += _ai_rows(llm.extract_json(client.chat(prompt, temperature=0.05, max_tokens=8192)), batch, "row")
    items, dropped = finalize(items)
    return {"items": items, "dropped_nc": dropped, "usage": client.usage, "mode": "ai"}
