"""单批结算核对。只识别用户提供的折后、用券前商品行小计，不推断订单总额或账户价格。"""
from decimal import Decimal
import csv
import io
import re
import zipfile

MAX_SIZE = 2 * 1024 * 1024
LIMIT = 100
CODE = re.compile(r"C[0-9]{3,12}")
HEADERS = (
    {"编码","商品编码","商品编号","c编码","立创编号","立创编码","立创商城编号","立创c编码","code"},
    {"数量","采购数量","购买数量","实购数量","实购量","qty","quantity"},
    {"折后小计","折后小计(元)","券前小计","用券前小计","商品折后小计","折后券前小计","折后券前小计(元)","subtotalcny"},
)


def parse_file(raw, filename):
    if not raw or len(raw)>MAX_SIZE:
        raise ValueError("请使用 2 MB 以内的结算表")
    if filename.lower().endswith(".xlsx"):
        import openpyxl
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                if len(z.infolist())>300 or sum(i.file_size for i in z.infolist())>16*1024*1024:
                    raise ValueError()
            book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
            try:
                sheet = book.active
                if len(book.worksheets)!=1 or (sheet.max_row or 0)>LIMIT+1 or (sheet.max_column or 0)>3:
                    raise ValueError()
                # 拒绝公式、额外列及多个工作表，避免误把支付总额或其他批次混入。
                rows = list(sheet.iter_rows(max_row=LIMIT+2,max_col=4,values_only=True))
            finally:
                book.close()
        except Exception as exc:
            raise ValueError("请使用单张工作表、三列纯值的 xlsx，最多 100 行物料") from exc
        return parse_rows(rows)
    if not filename.lower().endswith((".csv",".tsv",".txt")):
        raise ValueError("请上传 CSV、TSV 或 XLSX")
    for enc in ("utf-8-sig","gb18030"):
        try:
            return parse_text(raw.decode(enc))
        except UnicodeError:
            pass
    raise ValueError("请另存为 UTF-8 CSV 后重试")


def parse_text(text):
    if not isinstance(text,str) or len(text)>65000:
        raise ValueError("请粘贴不超过 100 行的三列结算明细")
    text=text.strip("\r\n \ufeff")
    sep="\t" if "\t" in text else ","
    try:
        return parse_rows(csv.reader(io.StringIO(text),delimiter=sep,strict=True))
    except csv.Error as exc:
        raise ValueError("无法识别表格，请复制三列纯值") from exc


def parse_rows(rows):
    result,known=[],set()
    started=False
    for i,values in enumerate(rows,1):
        vals=[str(v).strip() if v is not None else "" for v in values]
        while vals and vals[-1]=="":
            vals.pop()
        if not vals:
            continue
        if len(vals)!=3:
            raise ValueError(f"第 {i} 行需要编码、实购量、折后券前小计三列")
        if not started:
            started=True
            titles=[v.lower().replace(" ","").replace("（","(").replace("）",")") for v in vals]
            if titles[0] in HEADERS[0]:
                if not all(title in allowed for title,allowed in zip(titles,HEADERS)):
                    raise ValueError("表头请用「C 编码、实购量、折后券前小计」。金额须为整行用券前商品小计（元）")
                continue
        code=vals[0].upper()
        if not CODE.fullmatch(code):
            raise ValueError(f"第 {i} 行的立创 C 编码有误")
        if code in known:
            raise ValueError(f"{code} 重复，请按同批次同编码合并后核对")
        if not re.fullmatch(r"[0-9]{1,8}",vals[1]) or not 0<int(vals[1])<=10000000:
            raise ValueError(f"{code} 的实购量须为正整数")
        money=re.sub(r"^[¥￥]\s*","",vals[2])
        if not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?",money) or not 0<Decimal(money)<=10000000:
            raise ValueError(f"{code} 请填写整行折后、用券前的小计（元），大于零，最多两位小数")
        known.add(code)
        result.append(dict(code=code,qty=int(vals[1]),amountCents=int(Decimal(money)*100)))
        if len(result)>LIMIT:
            raise ValueError("单批最多核对 100 行")
    if not result:
        raise ValueError("请提供折后券前明细")
    return result


def checked(rows, values):
    """完整校验后才返回映射。金额仅绑定一个批次内同一编码、同一实购量。"""
    expected={x["code"]:x["actual"] for x in rows}
    if not isinstance(values,list) or len(values)>LIMIT:
        raise ValueError("单批最多核对 100 行")
    result={}
    for v in values:
        if not isinstance(v,dict) or set(v)-{"code","qty","amountCents","excluded"}:
            raise ValueError("请仅提供 C 编码、实购数量、券前小计及是否不计券")
        code=str(v.get("code","")).strip().upper()
        if not CODE.fullmatch(code) or code not in expected:
            raise ValueError(f"{code[:14]} 不在本批已核价的清单中，请核对编码和批次")
        if code in result:
            raise ValueError(f"{code} 重复，请按同批次同编码合并后核对")
        if type(v.get("qty")) is not int or v["qty"]!=expected[code]:
            raise ValueError(f"{code} 实购量不符，本批为 {expected[code]} 件，请核对起购量和倍数")
        if type(v.get("amountCents")) is not int or not 0<v["amountCents"]<=1000000000:
            raise ValueError(f"{code} 折后券前小计必须是正整数分")
        if type(v.get("excluded",False)) is not bool:
            raise ValueError("请明确商品是否不计入用券门槛")
        result[code]=v
    return result
