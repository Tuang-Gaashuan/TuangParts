"""5.2.3 只在临时仓库验证合并、权限、条件读取和后台同步并发。"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from _helper import TempData, item
from api import social
from test_friends import Client
from test_grants import people, folder, allow
from test_live_stock import permission, take
from warehouse import sharing, shared_view, tables, workspace


def test_combined_categories_and_owner_boundaries():
    with TempData() as d:
        a,b,c=people(d)
        key=a.seed(13)
        a.call("items/add",{"sub":"插件电阻","item":item("10k",4,location="A-second")})
        a.call("items/add",{"sub":"贴片电容(MLCC)","item":item("100nF",26,location="hidden")})
        data=workspace.read(folder(d,a))
        data["holds"]={"project":{"lines":[dict(sub="贴片电阻",key=key,qty=3)]}}
        workspace.save(folder(d,a),data)
        b.seed(7)
        permission(a,b,cache=True)
        allow(a,c,3,True)
        base=b.act("overview")
        assert base["sharedCount"]==2 and not base["sharedOther"]
        assert c.act("overview")["sharedCount"]==0
        assert c.call("shelf?scope=both")["total"]==0 and b.call("shelf")["total"]==1
        assert not any("sub" in o for o in c.act("overview")["offers"])
        cards=b.call("categories?scope=both")
        assert (cards["mine"],cards["shared"],cards["total"],cards["uncat"])==(1,2,3,0)
        group=next(c for c in cards["cards"] if c["key"]=="resistor")
        assert group["count"]==2
        combined=b.call("shelf?scope=both&group=resistor")
        assert (combined["total"],combined["shared"],combined["quantity"],combined["sharedQuantity"])==(2,1,7,14)
        part=combined["items"][1]
        assert part["friend"] and part["pickup"] and part["sub"]=="贴片电阻" and part["display"]==a.user["display"]
        assert "hidden" not in str(combined) and "secret-bin" not in str(part) and "test-private" not in str(part)
        assert b.call("search?scope=both&q=10k")["total"]==2
        assert b.call("search?scope=friends&q=0.1%20µF")["total"]==1
        assert b.call("search?scope=friends&q=owner")["total"]==2
        assert b.call("shelf?scope=friends&size=1&offset=1&sort=qty&desc=1")["items"][0]["qty"]==14
        assert b.call("shelf?kind=low&scope=both")["total"]==1
        assert not b.call("shelf?kind=held&scope=both")["total"]
        assert b.call("shelf?kind=uncat&scope=both")["total"]==0
        assert len(b.call("table?sub=贴片电阻&scope=both")["items"])==1
        assert b.stock()==7 and a.stock()==43
        assert b.call("boms/plan",dict(items=[dict(item=item("10k",10))]))["shortage"]==3
        with patch.object(social,"_run",side_effect=AssertionError("浏览或本地核料访问了服务器")):
            assert b.call("shelf?scope=both")["shared"]==2
            assert b.call("search?scope=both&q=10k")["total"]==2
            report=b.act("match_local",combined=True,needs=[item("10k",9),item("10k",9)])
            assert sum(x["available"] for x in report["results"])==14
            assert report["results"][0]["item"]["owner"]==a.user["id"]
        assert not b.act("overview")["loans"]
        receipt=take(part,5)
        b.act("pickup",**receipt)
        assert not b.call("shelf?scope=friends")["total"]
        b.act("overview")
        assert b.call("shelf?scope=friends&group=resistor")["sharedQuantity"]==9
        assert a.act("overview")["stockChanged"]==1
        assert a.stock()==38 and b.stock()==7 and not a.act("overview").get("stockChanged")
        assert Client(b.b).call("shelf?scope=both")["shared"]==0


def test_conditional_visibility_and_removal():
    with TempData() as d:
        a,b,c=people(d)
        a.seed(11)
        permission(a,b,cache=True)
        old=social._run
        records=[]
        def observe(s,action,payload):
            value=old(s,action,payload)
            if action=="overview" and s.get("uid")==b.user["id"]:
                records.append((payload, json.loads(json.dumps(value))))
            return value
        with patch.object(social,"_run",observe):
            first=b.act("overview")
            second=b.act("overview")
            assert first["sharedVersion"]==second["sharedVersion"]
            assert len(first["offers"])==len(second["offers"])==1
            assert not records[-1][1]["offers"] and records[-1][1]["friends"][0]["reuseStock"]
            assert records[-1][0]["stockTags"]
            assert b.act("overview",force=True)["offers"] and records[-1][1]["offers"]
            allow(a,b,3,True)
            less=b.act("overview")
            assert less["sharedCount"]==0 and not less["offers"][0]["pickup"]
            assert not b.call("shelf?scope=both")["items"]
            allow(a,b,2,True)
            hidden=b.act("overview")
            assert all(k not in hidden["offers"][0] for k in ("available","sub"))
            assert "stockTag" not in hidden["friends"][0]
            permission(a,b,cache=True)
            b.act("overview")
            b.act("remove",id=a.user["id"])
            assert b.call("shelf?scope=both")["total"]==0
            assert not b.act("cached")["offers"]
            assert not b.act("overview")["offers"]


def test_offline_cache_only_with_permission_expiry_and_session():
    with TempData() as d:
        a,b,c=people(d)
        a.seed(12)
        permission(a,b,cache=False)
        b.act("overview")
        assert not b.act("cached")["sharedCount"]
        permission(a,b,cache=True)
        b.act("overview")
        snap=b.act("cached")
        assert snap["sharedCount"]==1 and snap["offline"]
        part=b.call("shelf?scope=both")["items"][0]
        assert part["offline"] and not part["pickup"]
        b.act("pickup",bad=True,**take(part,1))
        assert not b.act("overview")["loans"]
        with patch.object(social,"_run",side_effect=social.Unavailable("网络暂不可用")):
            offline=b.act("overview")
            assert offline["sharedCount"]==1
            assert b.call("search?q=10k&scope=both")["shared"]==1
        session=b.b._app.extensions["social_sessions"][b.session]
        session["_view"]["until"]=time.time()-1
        assert not b.call("shelf?scope=both")["shared"]
        assert not b.act("match_local",needs=[item("10k",1)])["matched"]
        assert not c.call("shelf?scope=both")["shared"]
        b.act("logout")
        assert "_view" not in session and b.call("shelf?scope=both",bad=True)["error"]


def test_old_catalog_and_unknown_categories_remain_readonly():
    with TempData() as d:
        a,b,c=people(d)
        a.seed()
        a.call("items/add",{"sub":"插件电阻","item":item("QZX-unknown",5)})
        permission(a,b,cache=True)
        old=social._run
        def legacy(s,action,payload):
            data=old(s,action,{}) if action=="overview" else old(s,action,payload)
            if action=="overview":
                for entry in data["offers"]:
                    entry.pop("sub",None)
                    if entry["name"]=="QZX-unknown":
                        entry["sub"]="../../unsupported"
            return data
        with patch.object(social,"_run",legacy):
            result=b.act("overview")
            assert result["sharedCount"]==2 and result["sharedOther"]==1
            unknown=b.call("shelf?group=shared_other&scope=both")["items"]
            assert len(unknown)==1 and unknown[0]["sub"]==shared_view.OTHER
            assert b.call("shelf?group=resistor&scope=both")["items"][0]["inferred"]
            assert not b.call("categories/pending")["items"]
            assert b.call("categories?scope=both")["uncat"]==0
            b.call("table?sub=好友待分类",bad=True)
        assert not b.act("overview",force=True)["sharedOther"]


def test_overview_wait_never_holds_a_local_transaction():
    with TempData() as d:
        a,b,c=people(d)
        a.seed()
        permission(a,b,cache=True)
        b.act("overview")
        entered,release=threading.Event(),threading.Event()
        old=social._run
        def slow(s,action,payload):
            if action=="overview":
                entered.set()
                assert release.wait(6)
            return old(s,action,payload)
        with patch.object(social,"_run",slow),ThreadPoolExecutor(max_workers=3) as pool:
            refresh=pool.submit(b.act,"overview")
            assert entered.wait(2)
            try:
                shelf=pool.submit(b.call,"shelf?scope=both")
                assert shelf.result(timeout=2)["shared"]==1 and not refresh.done()
                report=pool.submit(b.act,"match_local",combined=True,needs=[item("10k",2)])
                assert report.result(timeout=2)["covered"]==1 and not refresh.done()
            finally:
                release.set()
            assert refresh.result(timeout=3)["sharedCount"]==1


def test_cache_loads_only_changed_files():
    with TempData() as d:
        for sub in ["贴片电阻","插件电阻"]:
            tables.save(d,sub,[tables.row_from_item(sub,item("10k",4))])
        assert len(tables.all_tables(d))==2
        with patch.object(tables,"load",wraps=tables.load) as read:
            tables.all_tables(d)
            assert not read.call_count
            tables.save(d,"插件电阻",[tables.row_from_item("插件电阻",item("10k",10))])
            assert tables.all_tables(d)["插件电阻"][0][3]=="10"
            assert read.call_count==1
            tables.save(d,"贴片电阻",[])
            assert list(tables.all_tables(d))==["插件电阻"]
