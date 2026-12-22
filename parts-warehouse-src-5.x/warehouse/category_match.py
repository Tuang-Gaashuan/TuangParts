"""嘉立创导入和待归类共用的本机分类器。只为有确定证据的行选择子分类。"""
from collections import Counter, defaultdict
import re
import unicodedata
from warehouse import config, tables, withdraw_match as wm
from warehouse.inventory import Op, OpError
from warehouse.util import identity, units

BUFFER = "缓冲器 / 驱动器 / 收发器"
LEVEL = "转换器 / 电平移位器"
TEST = "测试点 / 测试环"
PIN = "线对板针座"
KEY = "机械键盘轴"
SLIDE = "滑动开关"
SWITCH_ACCESSORY = "开关配件 / 盖帽"
_PASSIVE = {"capacitor": "贴片电容(MLCC)", "resistor": "贴片电阻", "inductor": "贴片电感"}
ALIASES = {
    BUFFER:["总线缓冲器","线路驱动器","三态缓冲","总线收发器","buffer","74HC244","74HC125","Buffers, Drivers, Receivers, Transceivers"],
    LEVEL:["电平转换器","电平转换","电压转换器","电平移位","level shifter","TXU","TXS","TXB","Translators, Level Shifters"],
    TEST:["测试点","测试环","PCB测试针","PCB电路板测试点/测试针","test point","Test Points"],
    PIN:["贴片针座","JST PH","JST SH","PH针座","XH针座","板端针座","线对板连接器","wire to board"],
    SLIDE:["拨动开关","滑动拨码开关","滑动式开关","slide switch","Slide Switches","SK12D"],
    KEY:["键盘轴","键轴","红轴","青轴","黑轴","茶轴","MX轴","keyboard switch"],
    SWITCH_ACCESSORY:["轴座","键帽","开关帽","按键帽","开关盖帽","开关配件","switch cap","keycap"],
    "轻触开关":["贴片轻触开关","TACT switch","tactile switches"],
    "按键开关":["按钮开关","pushbutton switches"],
    "贴片电容(MLCC)":["MLCC","陶瓷贴片电容","贴片电容","积层陶瓷电容","SMD capacitor","多层陶瓷电容器","Multilayer Ceramic Capacitors MLCC - SMD/SMT"],
    "贴片电阻":["片式电阻","SMD resistor","chip resistor","厚膜贴片电阻","薄膜贴片电阻","Chip Resistor - Surface Mount"],
    "插件电阻":["色环电阻","直插电阻","轴向电阻"],
    "可调电阻 / 电位器":["电位器","可变电阻","可调电阻","potentiometer"],
    "贴片电感":["SMD inductor","片式电感"],
    "单片机(MCU / MPU / SOC)":["单片机","微控制器","MCU","STM32","STC","ESP32"],
    "线性稳压器(LDO)":["低压差线性稳压器","稳压芯片","LDO","AMS1117"],
    "DC-DC电源芯片":["buck","boost","DCDC","开关稳压器","降压芯片"],
    "场效应管(MOSFET)":["MOS管","场效应管","N沟道","P沟道","MOSFET","NMOS","PMOS"],
    "运算放大器":["运放","op amp","LM358"],
    "发光二极管 / LED":["LED","指示灯","发光二极管","贴片LED"],
    "USB连接器":["Type-C","USB-C","USB座","MicroUSB"],
    "排针":["针排","单排针","双排针","pin header"],
    "排母":["单排母","双排母","female header","female pin header"],
    "无源晶振":["晶体谐振器","石英晶体","crystal"],
    "有源晶振":["晶体振荡器","oscillator"],
    "肖特基二极管":["肖特基","Schottky","SS14","SS34"],
    "螺钉式接线端子":["螺丝端子","螺钉端子","KF301","WJ500"],
    "旋转编码开关":["旋转编码器","EC11"],
    "静电和浪涌保护(TVS / ESD)":["TVS","ESD","静电保护二极管","瞬态抑制二极管"],
}

def norm(v):
    return re.sub(r"[\W_]+","",unicodedata.normalize("NFKC", str(v or "")).casefold())


# 只将含义明确的别名用于自动判断。模糊关键词仅用于手动搜索。
_EXACT = {}
for _name in tables.physical_subs():
    _EXACT.setdefault(norm(_name),_name)
for _name in (BUFFER,LEVEL,TEST,SLIDE,KEY,"贴片电容(MLCC)","贴片电阻","按键开关"):
    for _alias in ALIASES[_name]:
        if len(norm(_alias))>=4 and _alias not in ("电压转换器","线路驱动器","buffer","滑动拨码开关"):
            _EXACT.setdefault(norm(_alias),_name)


_ALL = frozenset(tables.physical_subs())


def catalog(name):
    s = str(name or "").strip()
    if s in _ALL:
        return s
    return _EXACT.get(norm(s),"")


supplier = wm.item_code


def untyped_cable(text):
    """线缆描述里的接口或充电用途不能直接当商品类型。"""
    return re.search(r"充电线(?!圈)|数据线|转接线|延长线|USB\s*CABLE", text, re.I) is not None


def model_key(row):
    model=unicodedata.normalize("NFKC",str(row.get("name") or "")).strip().upper()
    if (len(model)<5 or not re.search("[A-Z]",model) or not re.search("[0-9]",model)
            or wm.explicit_code(model) or wm.infer_value_cat(row.get("name"))
            or re.fullmatch(r"[RLC]\d{4,5}|[\d.]+\s*(?:MW|W|V|MHZ|KHZ|HZ)",model)):
        return None
    return model,norm(row.get("brand")),norm(row.get("package"))


def history(root):
    codes,models=defaultdict(set),defaultdict(set)
    for sub,rows in tables.all_tables(root).items():
        for row in rows:
            item=tables.item_from_row(sub,row)
            key=model_key(item)
            code=supplier(item)
            if code:
                codes[code].add(sub)
            if key:
                models[key].add(sub)
    return codes,models


def signals(row, index=None):
    found={}
    def hit(sub,why,weight):
        if sub and config.primary_owner(sub) and (sub not in found or weight>found[sub]["score"]):
            found[sub]=dict(sub=sub,reason=why,score=weight)
    name=str(row.get("name") or "").strip()
    spec=str(row.get("spec") or "")
    text=unicodedata.normalize("NFKC",f"{name} {spec}").upper()
    model=unicodedata.normalize("NFKC", name).upper().replace(" ","")
    if index:
        for s in index[0].get(supplier(row),()):
            hit(s,"本库相同立创编码",100)
        for s in index[1].get(model_key(row),()):
            hit(s,"本库同型号、品牌和封装",99)
    hit(catalog(row.get("category")),"商城商品分类",100)
    hit(catalog(name),"名称与分类相同",96)
    def has(pattern):
        return bool(re.search(pattern,text,re.I))
    if has(r"(?:机械)?键盘轴(?:座|套|拔轴器)|(?:开关|按键)(?:盖帽|帽|配件)|键帽|KEYCAP|SWITCH CAP"):
        hit(SWITCH_ACCESSORY,"开关或键轴配件说明",98)
        return sorted(found.values(),key=lambda r:(-r["score"],r["sub"]))
    if untyped_cable(text):
        if has("射频连接线|同轴线"):
            hit("射频连接线","射频线缆说明",96)
        return sorted(found.values(),key=lambda r:(-r["score"],r["sub"]))
    if re.match(r"^(?:SN|MC|CD|TC)?(?:74|54)(?:AHCT|AHC|HCT|HC|LVC|LV|ALVC|AVC|AUC|LS|F|AC|ACT|VHC|VHCT|CBT)(?:[124]G)?(?:125|126|240|241|244|245|541|540|367|368|07|17|34)(?!\d)",model):
        hit(BUFFER,"74 系列缓冲器型号",97)
    if has(r"三态输出.{0,12}(?:缓冲|线路驱动)|(?:线路|总线|三态)(?:缓冲器|缓冲门)|总线收发器|TRI.STATE BUFFER|OCTAL BUFFER"):
        hit(BUFFER,"说明中标明缓冲或总线收发",96)
    if re.match(r"^(?:SN)?(?:TX[SUB]\d{4}|(?:74|54)(?:LVC|AXC|AVC)\d{0,2}T\d{2,4})",model) or has(r"(?:电压)?电平(?:转换器|移位器)|LEVEL (?:TRANSLATOR|SHIFTER)"):
        hit(LEVEL,"电平转换型号或功能说明",97)
    if re.match(r"^(?:SK|SS)(?:12|13|22|23)D\d{2,3}[A-Z0-9-]*$",model) or has(r"滑动开关|拨动开关|SLIDE SWITCH"):
        hit(SLIDE,"滑动开关系列或商品说明",96)
    if has(r"(?:机械)?键盘轴|机械键轴|KEYBOARD SWITCH") or (
            model.startswith("CPG15") and has("红轴|黑轴|青轴|茶轴|银轴|白轴|黄轴|RED SWITCH")):
        hit(KEY,"键轴系列和轴体类型",99)
    if has(r"(?:PCB|电路板).{0,8}(?:测试点|测试环|测试针)|测试点\s*[/、]\s*测试针|PCB TEST POINT"):
        hit(TEST,"电路板测试点说明",96)
    if re.match(r"^(?:S|B|SM|BM)\d{1,3}B-(?:SRSS|PH|PASK|ZR|XH|EH|GH|VH|PHD|GHS|ZPD|PUD)",model) or (
            (has(r"系列\s*[:：]?\s*(?:PH|SH|XH|VH|ZH|GH|EH|PHD)\b") or re.match(r"^(?:PH|SH|XH|VH|ZH|GH|EH|PHD)[-_.]?\d{1,3}P",model))
            and has(r"卧贴|立贴|弯插|立插|直插|针座|贴片座|直针|弯针") and not has("胶壳|线束|带线|排线")):
        hit(PIN,"板端针座系列和安装方式",97)
    if has(r"线对板针座|线对板连接器.{0,8}(?:贴片|卧贴|立贴|直插)"):
        hit(PIN,"线对板针座说明",97)
    if has(r"(?<![A-Z0-9])MLCC(?![A-Z0-9])|陶瓷贴片电容|贴片(?:陶瓷)?电容") and not has("插件|直插|独石|电解|钽电容|排容"):
        hit("贴片电容(MLCC)","贴片陶瓷电容说明",95)
    if has(r"贴片(?:厚膜|薄膜)?电阻|CHIP RESISTOR") and not has("采样|分流|排阻|热敏|压敏|可调|电位器"):
        hit("贴片电阻","贴片电阻说明",96)
    if re.match(r"^(?:STM32[FGHLUCWB][A-Z0-9]{4,}|STC(?:8|12|15|89)\w{4,})$",model) and not has("开发板|核心板|模块"):
        hit("单片机(MCU / MPU / SOC)","单片机系列型号",96)
    if re.match(r"^(?:AMS1117|XC6206|ME6211|TLV755|AP2112)",model) and not has("模块|开发板"):
        hit("线性稳压器(LDO)","LDO 系列型号",96)
    if re.match(r"^(?:EC11[A-Z0-9]{4,}|PEC11R)",model) and not has("帽|旋钮"):
        hit("旋转编码开关","旋转编码器型号",94)
    if re.match(r"^(?:KF301|WJ500)[-_]",model):
        hit("螺钉式接线端子","接线端子系列",94)
    if has("拨码开关|DIP SWITCH"):
        hit("拨码开关","拨码开关说明",95)
    if has("轻触开关|TACTILE SWITCH"):
        hit("轻触开关","轻触开关说明",95)
    if has(r"按键开关|PUSHBUTTON SWITCH") and KEY not in found:
        hit("按键开关","按键开关说明",95)
    if has(r"旋转编码器|旋转编码开关"):
        hit("旋转编码开关","旋转编码器说明",96)
    if has(r"排针|(?<!FEMALE )PIN HEADER") and PIN not in found:
        hit("排针","排针说明",96)
    if has("排母|FEMALE (?:PIN )?HEADER"):
        hit("排母","排母说明",96)
    # 标称值与明确分类独立核对。相同大类保留更细的子分类，如采样电阻、功率电感。
    families = {config.primary_owner(sub) for sub in found}
    cat = wm.infer_value_cat(name)
    if not cat and families.intersection(_PASSIVE):
        cat = wm.infer_value_cat(spec)
    if cat and cat not in families and (not found or families.intersection(_PASSIVE) or re.match(r"^\d", name)):
        prior = row.get("sub")
        if config.primary_owner(prior) == cat:
            hit(prior,"名称或规格匹配",95)
        else:
            from warehouse.rules import RuleParser
            label = wm.value_label(cat,name) or wm.value_label(cat,spec)
            detail = RuleParser().parse_line(f"{label} {spec}") or {}
            sub = detail.get("subcat")
            hit(sub if config.primary_owner(sub) == cat else _PASSIVE[cat],"标称值与单位",95)
    return sorted(found.values(),key=lambda r:(-r["score"],r["sub"]))


def match(row,index=None):
    options=signals(row,index)
    if len(options)==1:
        return dict(options[0],automatic=True,options=options)
    return dict(sub="",automatic=False,reason="有多种可能，需核对" if options else "证据不足，请选择",
                options=options)


def enrich(items,root=None):
    index=history(root) if root else None
    for row in items:
        rec=match(row,index)
        row.pop("suggestedSub",None)
        row.setdefault("sub",tables.UNCAT)
        row["suggestions"]=rec["options"]
        if rec["automatic"] and (not row.get("sub") or row["sub"]==tables.UNCAT or row["sub"]==rec["sub"]):
            row["sub"]=rec["sub"]
            row["categoryReason"]=rec["reason"]
        elif rec["options"] and (len(rec["options"])>1 or row.get("sub")!=rec["sub"]):
            row["categoryReason"]="分类信号有冲突，请核对"
            row["sub"]=tables.UNCAT
        if row.get("sub") and row["sub"]!=tables.UNCAT:
            row["suggestedSub"]=row["sub"]
            row.setdefault("categoryReason","名称或规格匹配")
        else:
            row.setdefault("categoryReason",rec["reason"])
    return items


def pending(root):
    rows=tables.load(root,tables.UNCAT)
    counts=Counter(identity(r) for r in rows)
    index=history(root)
    result=[]
    for row in rows:
        item=tables.item_from_row(tables.UNCAT,row)
        rec=match(item,index)
        conflict=counts[identity(row)]>1 or not item["name"]
        try:
            qty=units(item.get("qty"))
        except ValueError:
            qty=0
        blocked="重复行请先核对" if conflict else "请先填写数量" if not qty else ""
        result.append(dict(key=list(identity(row)), qty=qty, name=item["name"], brand=item["brand"],
                           package=item["package"], spec=item["spec"], code=supplier(item), blocked=blocked,
                           sub=rec["sub"] if not blocked else "", reason=blocked or rec["reason"],options=rec["options"]))
    return result


def apply(root, selected=None):
    """当前表重新匹配并验量，所有选中行一次提交。自动模式跳过无证据或有冲突的行。"""
    current=pending(root)
    if selected is None:
        selected=[x for x in current if x["sub"] and not x["blocked"]]
    if not isinstance(selected,list) or not selected:
        raise OpError("没有可直接归类的物料，请先选择分类")
    index={tuple(x["key"]):x for x in current}
    seen=set()
    op=Op(root,"移动",f"智能归类 · {len(selected)} 条","categorize")
    total=0
    for choice in selected:
        key=tuple(choice.get("key") or [])
        row=index.get(key)
        sub=choice.get("sub")
        if not row or row["blocked"] or key in seen or row["qty"]!=choice.get("qty") or not config.primary_owner(sub):
            raise OpError("待归类物料有变化或分类无效，请重新核对")
        seen.add(key)
        spec=row["spec"]
        if row["code"] and not re.search(r"(?<![a-zA-Z0-9])"+re.escape(row["code"])+r"(?![a-zA-Z0-9])",spec,re.I):
            spec=(spec+" "+row["code"]).strip()
        op.move(tables.UNCAT,key,sub,{"spec":spec})
        total+=row["qty"]
    return dict(count=len(seen),quantity=total,record=op.commit())
