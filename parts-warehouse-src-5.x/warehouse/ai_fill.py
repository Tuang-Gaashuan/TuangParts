# -*- coding: utf-8 -*-
"""AI 快速填入：一段描述（如 "100个 0805 10K 1% 电阻，村田"）→ 一条元件的字段。"""
import json

from warehouse import llm
from warehouse.config import COMMON_FIELDS, all_subcat_labels, primary_owner, CATEGORIES


def fill(cfg: dict, sub: str, text: str) -> dict:
    """返回 {name, brand, …}（只含认出来的字段）；子分类没给时让 AI 从全部子分类里挑。"""
    fields = COMMON_FIELDS
    labels = [label for _, label in fields]
    owner = primary_owner(sub)
    category = CATEGORIES[owner][0] if owner else "未知"
    subcats_hint = ("\n子分类(从中选一个最匹配的填入 subcat 字段, 没有匹配的填空): "
                    + json.dumps(all_subcat_labels(), ensure_ascii=False))
    prompt = f"""你是电子元器件仓库管理员。把用户的元器件描述解析为结构化 JSON。

分类: {category}
可用字段(键名用英文 key): {json.dumps(labels, ensure_ascii=False)}
{subcats_hint}

用户描述: {text}

要求:
1. 只输出 JSON，不要多余文字。
2. 名称/型号提取具体型号(如 STM32F103C8T6、RC0805FR-0710KL)，没有型号时提取类别名。
   注意: 位号编号(如 C1、R2、L3、U5 这种 字母+数字)不是型号, 绝不要作为名称, 名称应填规格值(如 10uF、10kΩ)。
   电容: 名称只填容值(如 10uF、100nF), 耐压(如 50V、25V)和材质(如 X7R、X5R、C0G、电解、钽)必须放进 spec, 格式如 "50V X7R"。
3. 品牌、封装、数量、库位尽量提取，缺失的字段省略。
4. 所有电气参数(阻值/容值/耐压/精度/功率/频率/电流等)合并写入 spec 字段，
   保留原始写法(如 10K ±1% 50V X7R)。
5. 描述中类别明显不属于本分类时，在 note 字段注明"疑似分类:xx"。
6. 数量默认 10。"""
    data = llm.extract_json(llm.Client(cfg).chat(prompt, max_tokens=1024, timeout=60))
    if not isinstance(data, dict):
        raise ValueError("AI 没有返回可用字段")
    by_label = {label: k for k, label in fields}
    out = {}
    for k, v in data.items():
        key = k if k in dict(fields) else by_label.get(k)
        if key and v is not None and str(v).strip():
            out[key] = str(v).strip()
    if sub:
        out["subcat"] = sub
    return out
