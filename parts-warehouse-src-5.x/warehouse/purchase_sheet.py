"""只读采购计划。每个明细表独立复核，不能把采购替代和凑券加购写回 BOM。"""
import csv
import re
from contextlib import ExitStack
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO, StringIO
from pathlib import PureWindowsPath
from zipfile import ZipFile

from openpyxl import load_workbook


MAX_BYTES = 8 * 1024 * 1024
MAX_EXPANDED = 48 * 1024 * 1024
MAX_ROWS = 5000
MAX_COLS = 96
MAX_SHEETS = 64
MAX_TOTAL_ROWS = 24000
MAX_CELLS = 400000
_EMPTY = {"", "-", "—", "–", "待询", "另询", "另计", "待定", "待核", "待核价", "未知", "无", "N/A"}

# 仅按完整表头匹配，防止把“原设计编号”当采购编码，或把“无券单价”当用券价。
_LABELS = {
    "plan": ("方案", "方案编号", "采购方案"),
    "batch": ("渠道或批次", "分批或渠道", "渠道/批", "去向", "批次", "渠道", "采购批次"),
    "model": ("采购或取用厂号", "采购或取用型号", "采购厂号", "选用料号", "采购型号", "厂号", "型号", "物料型号", "商品型号", "MPN"),
    "original": ("原设计厂号", "设计厂号", "原板型号", "原厂型号", "原设计型号", "原型号"),
    "brand": ("采购品牌", "品牌", "商品品牌"),
    "code": ("采购编码", "采购码", "立创编号", "立创编码", "商品编号", "商品编码", "C编码", "LCSC", "编码"),
    "refs": ("位号", "板上位号", "Refs", "Designator"),
    "requested": ("净需", "净需求", "需求", "需求量", "需求数量", "分摊需求", "所需数量"),
    "planned": ("用券量", "有券量", "用券数量", "拟用券量"),
    "actual": ("购或取", "购取", "购取量", "拟购或取库", "实购/取", "实购或取用", "实购", "采购量", "实购量", "实购数量", "采购数量"),
    "baseQty": ("无券量", "退回量", "无券数量", "按需量", "基础量"),
    "unit": ("询价单价", "含折扣单价元", "含折扣单价", "折后单价", "折后单价元", "报价单价", "参考单价/元", "单价", "单价元"),
    "override": ("实价覆盖", "实际单价", "实填单价"),
    "baseUnit": ("无券单价", "无券单价元", "按需单价", "回退单价"),
    "baseOverride": ("回退实价", "无券实价"),
    "baseAmount": ("无券行额元", "无券行额", "按需金额", "无券金额", "无券小计"),
    "plannedAmount": ("用券前金额", "原量试算", "拟用券行额"),
    "amount": ("券前行额元", "券前行额", "行额/元（券前）", "券前小计", "行小计", "小计", "金额"),
    "minimum": ("起订", "起购", "起订量", "起购量", "最小起订量", "MOQ"),
    "multiple": ("倍数", "步长", "采购倍数", "包装倍数"),
    "step": ("起订步长", "起订或步长", "起购步长"),
    "stock": ("可售或可用", "可售或仓库可用", "报价库存或可用数", "报价或可用数", "可售库存", "库存", "可用数"),
    "couponId": ("券号", "启用券号", "活动号", "活动编号", "优惠券编号"),
    "action": ("处理", "复核", "处置", "状态"),
    "note": ("核对重点", "核对要点", "工程及采购说明", "下单及验证说明", "装配或采购注意", "备注", "说明"),
    "board": ("适用板序", "装配板序", "板序"),
    "package": ("封装", "采购封装"),
}
_LOOKUP = {name.upper(): key for key, names in _LABELS.items() for name in names}
_NUM = re.compile(r"\+?(?:\d{1,12}|\d{1,3}(?:,\d{3}){1,3})(?:\.\d{1,12})?")
_TOTAL = re.compile(r"^(?:合计|总计|小计|整批核对|汇总|TOTAL\b|SUBTOTAL\b)|(?:合计|总计|小计)$", re.I)


def _text(value):
    if value is None:
        return ""
    if type(value) is float and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _number(value, label, *, count=False):
    text = _text(value)
    if text.upper() in _EMPTY:
        return None
    if text.startswith("="):
        raise ValueError(f"{label}是公式，请提供原始数值或粘贴为值")
    if not count:
        text = text.lstrip("¥￥").strip().removesuffix("元").strip()
    if type(value) in (int, float):
        text = format(Decimal(str(value)), "f")
    if not _NUM.fullmatch(text):
        raise ValueError(f"{label}须为非负{'整数' if count else '数字'}")
    num = Decimal(text.replace(",", ""))
    if count and (num != num.to_integral_value() or num > 999999999):
        raise ValueError(f"{label}须为不超过 9 位的非负整数")
    return int(num) if count else num


def _unit_text(value):
    return format(value.normalize(), "f") if value is not None else None


def _cents(amount):
    result = int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))
    if result > 1_000_000_000:
        raise ValueError("行金额过大，请检查单价和数量")
    return result


def _kind(batch):
    if re.match(r"^(?:本仓|本库|仓库|库存|取用|领用)", batch):
        return "stock"
    if re.search(r"待询|另询|缺口|缺件|缺货|停售|待报价|未报价|待定", batch):
        return "pending"
    if re.search(r"单询|单订|单购|独立订货|外购|外采|淘宝|得捷|京东|贸泽|直购|其他渠道", batch):
        return "external"
    if re.match(r"^(?:\d{1,4}(?!\d)|立创|嘉立创|商城|LCSC)", batch, re.I):
        return "mall"
    # 未知渠道不按商城批次计券。
    return "external"


def _columns(row):
    result = {}
    for i, value in enumerate(row):
        label = re.sub(r"\s+", "", _text(value)).upper()
        key = _LOOKUP.get(label)
        if key:
            result.setdefault(key, []).append(i)
    if not {"batch", "model", "requested"}.issubset(result) or not result.keys() & {"planned", "actual"}:
        return None
    for indices in result.values():
        if len(indices) > 1:
            raise ValueError(f"存在重复或含义相同的列「{row[indices[0]]}」「{row[indices[1]]}」，请只保留一列")
    return {k: indices[0] for k, indices in result.items()}


def _row(fields, row, cache, line):
    def get(key, *, cached=False):
        values = cache if cached else row
        i = fields.get(key)
        return values[i] if i is not None and i < len(values) else None

    def text(key):
        return _text(get(key))

    def count(key, label):
        return _number(get(key), label, count=True)

    def reference(key, label):
        formula = text(key).startswith("=")
        value = get(key, cached=formula)
        if formula and type(value) not in (int, float):
            return None
        return _number(value, label)

    batch, model = text("batch"), text("model")
    if not model and not text("code") and _TOTAL.search(batch):
        return None
    if not any(text(k) for k in ("model", "code", "requested", "planned", "actual", "unit", "amount", "refs")):
        return None  # 空行或表后的说明
    if not batch or not model:
        raise ValueError("请补充采购批次和型号")
    if any(text(k).startswith("=") for k in ("plan", "batch", "model", "code", "couponId", "brand", "original", "refs")):
        raise ValueError("方案、批次、型号、品牌、位号和编号不可使用公式，请粘贴为值")
    kind = _kind(batch)
    requested = count("requested", "需求")
    # “购取”可能随券状态动态切换。存在原始用券量时不读取这个公式的缓存。
    actual = count("planned", "用券量")
    if actual is None:
        actual = count("actual", "实购数量")
    if requested is None or actual is None:
        raise ValueError("需求与实购数量不能为空，无采购量请明确填 0")
    base_qty = count("baseQty", "无券量")
    minimum = count("minimum", "起订量")
    multiple = count("multiple", "采购倍数")
    step = count("step", "起订步长")
    minimum = step if minimum is None else minimum
    multiple = step if multiple is None else multiple
    if minimum == 0 or multiple == 0:
        raise ValueError("起订量和采购倍数应为正整数，未知请留空")

    issues = []
    unit = base = amount = None
    if kind in ("mall", "external"):
        unit = _number(get("override"), "实价覆盖")
        if unit is None:
            unit = _number(get("unit"), "折后单价")
        if unit == 0:
            unit = None
            issues.append("单价为零，需重新核价")
        if actual == base_qty:
            base = unit
        elif base_qty is not None:
            base = _number(get("baseOverride"), "回退实价")
            if base is None:
                base = _number(get("baseUnit"), "无券单价")
            if base == 0:
                base = None
        # 金额公式的已有缓存只用作对照，不能代替单价。动态购取量与拟用量不同时不能跨量比较。
        target = "plannedAmount" if text("plannedAmount") else "amount"
        same_qty = True
        if target == "amount" and text("planned") and text("actual"):
            same_qty = reference("actual", "实购数量") == actual
        quoted = reference(target, "券前行额") if same_qty else None
        if unit is not None and actual:
            amount = _cents(unit * actual)
            if quoted is not None and amount != _cents(quoted):
                issues.append("券前行额与数量乘单价不一致，已按单价重算")
        elif actual and quoted and not text(target).startswith("="):
            amount = _cents(quoted)
            issues.append("缺少有效单价，仅保留表内券前行额")
        if amount == 0:
            amount = None
            issues.append("券前行额不足一分，需核价")
        if base is not None and base_qty:
            base_quote = reference("baseAmount", "无券行额")
            if base_quote is not None and _cents(base * base_qty) != _cents(base_quote):
                issues.append("无券行额与无券量乘单价不一致，回退时按单价重算")
    note = " · ".join(dict.fromkeys(text(k) for k in ("board", "package", "action", "note")
                                      if text(k) and text(k) != "全部板" and not text(k).startswith("=")))
    return dict(line=line, batch=batch, kind=kind, model=model, original=text("original"), brand=text("brand"),
                code=text("code").upper(), refs=text("refs"), requested=requested, actual=actual,
                baseQty=base_qty, unit=_unit_text(unit), baseUnit=_unit_text(base), amountCents=amount,
                minimum=minimum, multiple=multiple, stock=count("stock", "库存"), couponId=text("couponId"),
                note=note, issues=issues)


def _sheet(name, rows, budget):
    fields, items, plan = None, [], ""
    for line, (row, cache) in enumerate(rows, 1):
        budget[0] += 1
        budget[1] += len(row)
        if line > MAX_ROWS or budget[0] > MAX_TOTAL_ROWS:
            raise ValueError(f"「{name}」行数过多，每张表限 {MAX_ROWS} 行，合计限 {MAX_TOTAL_ROWS} 行")
        if len(row) > MAX_COLS or budget[1] > MAX_CELLS:
            raise ValueError(f"「{name}」列数或单元格过多，每行限 {MAX_COLS} 列")
        if any(isinstance(v, str) and len(v) > 8000 for v in row):
            raise ValueError(f"「{name}」第 {line} 行单元格过长")
        try:
            if fields is None:
                if line <= 40:
                    fields = _columns(row)
                continue
            entry = _row(fields, row, cache, line)
            if entry:
                if "plan" in fields and fields["plan"] < len(row):
                    ident = _text(row[fields["plan"]])
                    if plan and ident and ident != plan:
                        raise ValueError("一张明细表包含多个采购方案，请按方案拆分后分别复核")
                    plan = ident or plan
                items.append(entry)
        except ValueError as exc:
            raise ValueError(f"「{name}」第 {line} 行，{exc}") from exc
    if fields is not None and not items:
        raise ValueError(f"「{name}」表头下没有采购明细")
    return dict(name=name, rows=items) if items else None


def _workbook(raw, budget):
    try:
        with ZipFile(BytesIO(raw)) as archive:
            members = archive.infolist()
            if len(members) > 1000 or sum(x.file_size for x in members) > MAX_EXPANDED:
                raise ValueError("工作簿展开后过大，请拆分明细或移除图片后再导入")
        with ExitStack() as stack:
            books = []
            for cached in (False, True):
                book = load_workbook(BytesIO(raw), data_only=cached, read_only=True, keep_links=False)
                stack.callback(book.close)
                books.append(book)
            if len(books[0].worksheets) > MAX_SHEETS:
                raise ValueError(f"工作簿最多支持 {MAX_SHEETS} 张工作表")
            result = []
            for ws, cached in zip(books[0].worksheets, books[1].worksheets, strict=True):
                # 不依赖工作表声明的末行、末列。部分导出器会把它们错写成 A1。
                ws.reset_dimensions()
                cached.reset_dimensions()
                pairs = zip(ws.iter_rows(values_only=True), cached.iter_rows(values_only=True), strict=True)
                detail = _sheet(ws.title, pairs, budget)
                if detail:
                    result.append(detail)
            return result
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("无法读取工作簿，请确认文件未加密并另存为有效的 XLSX") from exc


def parse(raw, filename):
    """返回各独立工作表的原始采购明细。仅在内存中读取，不执行工作簿公式。"""
    if not isinstance(raw, bytes) or not raw:
        raise ValueError("采购明细为空")
    if len(raw) > MAX_BYTES:
        raise ValueError("文件大小超过 8 MB，请拆分明细后再导入")
    path = PureWindowsPath(str(filename or ""))
    suffix = path.suffix.lower()
    budget = [0, 0]
    if suffix == ".xlsx":
        result = _workbook(raw, budget)
    elif suffix in (".csv", ".tsv"):
        try:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("gb18030")
            delimiter = "\t" if suffix == ".tsv" or "\t" in text.partition("\n")[0] else ","
            reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
            data = _sheet(path.stem, ((row, ()) for row in reader), budget)
            result = [data] if data else []
        except UnicodeError as exc:
            raise ValueError("CSV 编码不支持，请另存为 UTF-8 或 GB18030") from exc
        except csv.Error as exc:
            raise ValueError(f"CSV 第 {reader.line_num} 行格式有误，请检查引号和分隔符") from exc
    else:
        raise ValueError("不支持此文件格式，请选择采购明细 CSV、TSV 或 XLSX")
    if not result:
        raise ValueError("未识别采购明细表头，请在前 40 行提供批次、型号、需求和实购数量列")
    return result
