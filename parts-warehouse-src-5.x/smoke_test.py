# -*- coding: utf-8 -*-
"""HTTP 冒烟测试（5.0 API）：对着 `app.py --no-window --data-dir <临时目录>` 跑一遍主流程。

用法: python smoke_test.py [base]      失败时退出码 1。务必用临时数据目录，它会写入演示数据。
"""
import json
import sys
import urllib.parse
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5099"
SAMPLE = "100nF 0402 贴片电容 100个\n10kΩ 0402 电阻 20个\nSTM32F103C8T6 LQFP48 12个"
fails = []


def call(path, body=None, params=None):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def check(title, cond, info=""):
    print(("ok  " if cond else "FAIL") + f" {title} {info}")
    if not cond:
        fails.append(title)


with urllib.request.urlopen(BASE + "/", timeout=10) as r:
    check("首页", b'<div id="app">' in r.read())
check("health", call("/api/health").get("ok"))
items = call("/api/intake/parse", {"source": "text", "text": SAMPLE, "mode": "rules"})["items"]
check("规则解析", [i["qty"] for i in items] == ["100", "20", "12"], [(i["name"], i["sub"], i["qty"]) for i in items])
rec = call("/api/intake/commit", {"items": items, "reason": "smoke"}).get("record") or {}
check("入库一条账本", rec.get("action") == "入库" and len(rec.get("details", [])) == 3)
check("分类", call("/api/categories").get("total") == 3)
sub = items[0]["sub"]
rows = call("/api/table", params={"sub": sub}).get("items") or []
check("元件表", len(rows) == 1 and rows[0]["qty"] == "100", sub)
check("搜索", len(call("/api/search", params={"q": "STM32"}).get("items") or []) == 1)
check("首页统计", call("/api/dashboard").get("ok"))
check("低库存", call("/api/lowstock").get("ok"))
m = call("/api/outbound/match", {"items": [{"name": "100nF", "package": "0402", "qty": "30"}]})
c = (m["results"][0]["candidates"] or [{}])[0]
check("BOM 匹配", c.get("match_type") == "exact" and c.get("key"), c)
out = call("/api/stock", {"direction": "out", "lines": [{"sub": c["subcat"], "key": c["key"], "qty": 30}], "source": "bom"})
check("按 key 出库", out.get("ok") and call("/api/table", params={"sub": sub})["items"][0]["qty"] == "70")
led = call("/api/ledger", params={"undoable": 1})["records"]
u = call("/api/ledger/undo", {"id": led[0]["id"]})
check("撤回出库", u.get("ok") and call("/api/table", params={"sub": sub})["items"][0]["qty"] == "100", u)
check("撤回记录不可再撤", call("/api/ledger/undo", {"id": call("/api/ledger")["records"][0]["id"]}).get("ok") is False)
check("品牌库", call("/api/brands").get("ok"))
check("导出数据包", call("/api/data/export", {}).get("path", "").endswith(".zip"))
print(f"\n{'全部通过' if not fails else '失败: ' + ', '.join(fails)}")
sys.exit(1 if fails else 0)
