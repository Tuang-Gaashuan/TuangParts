# -*- coding: utf-8 -*-
"""经 Bridge（桌面模式的进程内调用）走一遍新 API：正常路径 + 出错路径。app 目录也是临时的，settings.json 不落到真实目录。"""
import base64
import io
import os
import tempfile

from _helper import ROOT, TempData, item, key

from bridge import Bridge
from server import create_app

R, U = "贴片电阻", "未分类"


class Api:
    def __init__(self, data_dir):
        self.app_dir = tempfile.mkdtemp(prefix="tp-app-", dir=data_dir)
        self.b = Bridge(create_app(self.app_dir, os.path.join(ROOT, "web")), lambda: data_dir)

    def get(self, path):
        return self.b.request("GET", path)

    def post(self, path, body=None, files=None):
        if files:
            fs = [{"field": "file", "name": n, "b64": base64.b64encode(raw).decode()} for n, raw in files.items()]
            return self.b.request("POST", path, form={"fields": body or {}, "files": fs})
        return self.b.request("POST", path, body or {})

    def must(self, res):
        assert res.get("ok"), res
        return res

    def bad(self, res, text=""):
        assert res.get("ok") is False and text in res.get("error", ""), res
        return res


def table(a, sub):
    return {it["name"]: it for it in a.must(a.get(f"/api/table?sub={sub}"))["items"]}


def test_api_items_and_undo():
    with TempData() as d:
        a = Api(d)
        a.must(a.post("/api/items/add", {"sub": R, "item": item("10k", 100)}))
        a.must(a.post("/api/items/add", {"sub": R, "item": item("1k", 5)}))
        t = table(a, R)
        assert t["10k"]["qty"] == "100" and t["10k"]["key"] == key("10k") and not t["10k"]["dup"]
        cats = a.must(a.get("/api/categories"))
        assert cats["total"] == 2
        a.must(a.post("/api/stock", {"direction": "out", "lines": [{"sub": R, "key": key("10k"), "qty": 30}]}))
        a.bad(a.post("/api/stock", {"direction": "out", "lines": [{"sub": R, "key": key("1k"), "qty": 9}]}), "不够出")
        a.bad(a.post("/api/stock", {"direction": "out", "lines": [{"sub": R, "key": key("nope"), "qty": 1}]}), "找不到")
        a.must(a.post("/api/items/update", {"sub": R, "key": key("1k"), "fields": {"location": "A1"}}))
        a.bad(a.post("/api/items/update", {"sub": R, "key": key("1k"), "fields": {"name": "10k"}}), "已存在相同")
        a.bad(a.post("/api/items/add", {"sub": "不存在的分类", "item": item("x", 1)}), "子分类不存在")
        assert table(a, R)["10k"]["qty"] == "70"
        recent = a.must(a.get("/api/ledger?undoable=1"))["records"]
        assert [r["action"] for r in recent] == ["调整", "出库", "入库", "入库"]
        # 撤回出库：数量回到 100，撤回记录本身不出现在「可撤回」里
        u = a.must(a.post("/api/ledger/undo", {"id": recent[1]["id"]}))
        assert u["status"] == "已撤回" and table(a, R)["10k"]["qty"] == "100"
        a.bad(a.post("/api/ledger/undo", {"id": recent[1]["id"]}), "不能撤回")
        assert all(r["action"] != "撤回" for r in a.must(a.get("/api/ledger?undoable=1"))["records"])
        # 移动到未分类、搜索、首页
        a.must(a.post("/api/items/move", {"src": R, "keys": [key("1k")], "dst": U}))
        assert "1k" in table(a, U) and "1k" not in table(a, R)
        assert a.must(a.get("/api/search?q=10k"))["total"] == 1
        dash = a.must(a.get("/api/dashboard"))
        assert dash["stats"]["kinds"] == 1 and dash["stats"]["uncat"] == 1 and dash["recent"]
        a.bad(a.get("/api/table?sub=xx"), "子分类不存在")
        a.bad(a.get("/api/nope"), "404")


def test_api_intake_and_outbound():
    with TempData() as d:
        a = Api(d)
        p = a.must(a.post("/api/intake/parse", {"source": "text", "text": "100个 10K 0603 电阻\n2个 某种奇怪的东西"}))
        assert len(p["items"]) == 2 and p["mode"] == "rules"
        a.bad(a.post("/api/intake/parse", {"source": "text", "text": "  "}), "内容为空")
        a.bad(a.post("/api/intake/parse", {"source": "text", "text": "10k", "mode": "ai"}), "AI")
        rec = a.must(a.post("/api/intake/commit", {"items": p["items"], "source": "text"}))["record"]
        assert rec["action"] == "入库" and len(rec["details"]) == 2
        a.bad(a.post("/api/intake/commit", {"items": []}), "没有可入库")
        # Excel（表头能认出就不用 AI）
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active
        ws.append(["型号", "封装", "数量"]); ws.append(["100nF", "0603", 20])
        buf = io.BytesIO(); wb.save(buf)
        x = a.must(a.post("/api/intake/parse", files={"bom.xlsx": buf.getvalue()}))
        assert x["items"][0]["name"] == "100nF"
        # 出库匹配：候选带 key，按 key 出库
        m = a.must(a.post("/api/outbound/match", {"items": [{"name": "10k", "package": "0603", "qty": "10"}]}))
        cand = m["results"][0]["candidates"][0]
        a.must(a.post("/api/stock", {"direction": "out", "source": "bom",
                                     "lines": [{"sub": cand["subcat"], "key": cand["key"], "qty": 10}]}))
        assert table(a, cand["subcat"])[cand["name"]]["qty"] == "90"
        # BOM 清单
        bid = a.must(a.post("/api/boms/save", {"name": "测试板", "items": [{"item": {"name": "10k", "package": "0603", "qty": "2"}}]}))["id"]
        assert a.must(a.get("/api/boms"))["items"][0]["id"] == bid
        prep = a.must(a.post("/api/boms/prepare", {"id": bid, "copies": 3}))
        assert prep["results"][0]["candidates"]
        a.must(a.post("/api/boms/delete", {"id": bid}))
        a.bad(a.post("/api/boms/delete", {"id": bid}), "删除失败")


def test_api_settings_and_data():
    with TempData() as d:
        a = Api(d)
        s = a.must(a.get("/api/settings"))["settings"]
        assert s["ai"]["api_key_set"] is False and "git_sync" not in s and s["resolved_data_dir"] == d
        a.bad(a.post("/api/settings", {"ai": {"api_key": "sk-1****abcd"}}), "打码")
        s = a.must(a.post("/api/settings", {"theme": "dark", "ai": {"api_key": "sk-real"}}))["settings"]
        assert s["theme"] == "dark" and s["ai"]["api_key_set"] and "sk-real" not in str(s)
        assert os.path.exists(os.path.join(a.app_dir, "data", "settings.json"))
        a.must(a.post("/api/items/add", {"sub": R, "item": item("10k", 1)}))
        a.must(a.post("/api/items/add", {"sub": U, "item": item("??", "")}))
        assert a.must(a.get("/api/data/stat"))["uncat"] == 1
        a.must(a.post("/api/data/clear", {"scope": "unclassified"}))
        a.bad(a.post("/api/data/clear", {"scope": "xx"}), "未知")
        res = a.must(a.post("/api/data/clear", {"scope": "inventory"}))
        assert res["backup"] and os.path.exists(res["backup"])
        st = a.must(a.get("/api/data/stat"))
        assert st["kinds"] == 0 and st["ledger"] == 0
        assert a.must(a.get("/api/health"))["version"]
        # /data 不能越界读
        assert a.b.data_url("../../etc/passwd") == ""


def test_api_pack_roundtrip():
    with TempData() as d:
        a = Api(d)
        a.must(a.post("/api/items/add", {"sub": R, "item": item("10k", 100)}))
        a.must(a.post("/api/items/add", {"sub": U, "item": item("怪东西", 2)}))
        path = a.must(a.post("/api/data/export"))["path"]
        raw = open(path, "rb").read()
        a.must(a.post("/api/stock", {"direction": "out", "lines": [{"sub": R, "key": key("10k"), "qty": 40}]}))
        a.must(a.post("/api/items/add", {"sub": R, "item": item("1k", 5)}))
        r = a.must(a.post("/api/data/import", files={"p.zip": raw}))
        t = table(a, R)
        assert r["items"] == 2 and t["10k"]["qty"] == "100" and t["1k"]["qty"] == "5", (r, t)  # 快照：包内为准，本地多出的不动
        assert "没有变化" in a.must(a.post("/api/data/import", files={"p.zip": raw}))["message"]
        a.must(a.post("/api/ledger/undo", {"id": r["record"]["id"]}))
        assert table(a, R)["10k"]["qty"] == "60"
        a.bad(a.post("/api/data/import", files={"x.zip": b"not a zip"}), "ZIP")


def test_api_lock_policy():
    from server import _needs_repo_lock

    unlocked = (
        "/api/health",
        "/api/open",
        "/api/update",
        "/api/update/latest",
        "/api/market/parse",
        "/api/market/wallet",
        "/api/market/read",
        "/api/market/workflow",
        "/api/market/workflow/export",
        "/api/market/workflow/file",
        "/api/market/workflow/file/export",
        "/api/workflow/capabilities",
        "/api/studio/status",
        "/api/studio/stage-batches",
        "/api/social/overview",
        "/api/studio/read",
    )
    locked = (
        "/api/market/wallet/apply",
        "/api/items/add",
        "/api/intake/commit",
        "/api/settings",
        "/api/boms/save",
        "/api/cart",
        "/api/ledger/undo",
        "/api/purchase/orders/save",
        "/api/purchase/orders/receive",
        "/api/purchase/orders/delete",
    )
    for path in unlocked:
        assert _needs_repo_lock(path) is False, path
    for path in locked:
        assert _needs_repo_lock(path) is True, path
