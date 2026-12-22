"""5.1 回归用例。只操作临时目录，不访问个人仓库、工作台和外部服务。"""
import io
import itertools
from pathlib import Path
from random import Random
from unittest.mock import patch
from zipfile import ZipFile

from _helper import TempData, item, key
from test_api import Api, R, table
from test_friends import Client, bridge
from warehouse import bom_lists, inventory, ledger, planning, studio, tables, transaction, workspace, withdraw_match
from warehouse import taobao, order_ai


def add(a, qty, location="", name="10k", **fields):
    return a.must(a.post("/api/items/add", {"sub":R,"item":item(name,qty,location=location,**fields)}))["record"]


def project(a, qty=4, copies=1, name="测试项目", model="10k"):
    req = dict(name=name,copies=copies,items=[{"item":item(model,qty),"selected":{}}])
    req["id"]=a.must(a.post("/api/boms/save",req))["id"]
    return req


def run(a, b, action):
    r=a.must(a.post("/api/boms/plan",b))
    return a.must(a.post("/api/boms/action",dict(b,digest=r["digest"],action=action)))


def test_ledger_failure_recovers_all_files():
    with TempData() as d:
        a=Api(d)
        add(a,9)
        workspace.save(d,{"cart":[{"qty":1}]})
        files=[Path(tables.path(d,R)),Path(ledger.path(d)),Path(d)/"workspace.json"]
        old=[f.read_bytes() for f in files]
        real=ledger.append
        def stop(*args,**kwargs):
            real(*args,**kwargs)
            raise OSError("模拟账本写入中断")
        with patch.object(ledger,"append",stop):
            a.bad(a.post("/api/intake/commit",{"items":[dict(item("10k",2),sub=R,receipt_id="test"),dict(item("件",1),sub="未分类")]}),"已取消")
        assert [f.read_bytes() for f in files]==old
        assert not Path(tables.path(d,"未分类")).exists() and not (Path(d)/transaction.JOURNAL).exists()


def test_incomplete_operation_recovers_before_read():
    with TempData() as d:
        a=Api(d)
        add(a,12)
        path=Path(tables.path(d,R))
        with ZipFile(Path(d)/transaction.JOURNAL,"w") as pack:
            pack.write(path,"file/"+path.relative_to(d).as_posix())
            pack.writestr("absent/workspace.json",b"")
        path.write_bytes(b"interrupted")
        workspace.save(d,{"cart":[{}]})
        assert table(a,R)["10k"]["qty"]=="12"
        assert not workspace.read(d) and not (Path(d)/transaction.JOURNAL).exists()


def test_allocation_against_capacity_bound():
    # 需求与库位二分图。枚举需求子集，按最小割独立计算最大可配总数。
    rng=Random(20261221)
    for _ in range(160):
        stock=[rng.randint(0,6) for _ in range(5)]
        rows=[]
        for i in range(5):
            choices=[dict(subcat=R,key=[str(k)],qty=n,name=str(k),location=str(k)) for k,n in enumerate(stock) if rng.choice([False,True])]
            rng.shuffle(choices)
            rows.append({"unit":rng.randint(1,5),"eligible":choices})
        best=10**6
        for mask in itertools.product([True,False],repeat=len(rows)):
            required=sum(r["unit"] for r,inside in zip(rows,mask) if not inside)
            unique={int(c["key"][0]) for r,inside in zip(rows,mask) if inside for c in r["eligible"]}
            best=min(best,required+sum(stock[k] for k in unique))
        result=planning._split(rows,1)
        assert sum(r["allocated"] for r in result)==best
        for k,n in enumerate(stock):
            assert sum(p["qty"] for r in result for p in r["picks"] if p["key"]==[str(k)])<=n


def test_preserve_binding_and_protect_reservations():
    with TempData() as d:
        a=Api(d)
        add(a,2,"A1");add(a,3,"A2")
        b=project(a,4)
        plan=a.must(a.post("/api/boms/plan",b))
        assert {l["location"]:l["qty"] for l in plan["lines"]}=={"A2":3,"A1":1}
        run(a,b,"reserve")
        other=project(a,3,name="二号板")
        assert a.must(a.post("/api/boms/plan",other))["shortage"]==2
        a.bad(a.post("/api/stock",dict(direction="out",lines=[dict(sub=R,key=key("10k")+["A2"],qty=1)])),"预留")
        a.bad(a.post("/api/boms/delete",dict(id=b["id"])),"预留")
        a.bad(a.post("/api/data/clear",dict(scope="inventory")),"预留")
        add(a,50,"B7")
        replanned=a.must(a.post("/api/boms/plan",b))
        assert {l["location"]:l["qty"] for l in replanned["lines"]}=={"A2":3,"A1":1}
        run(a,b,"issue")
        assert sum(int(r[3]) for r in tables.load(d,R))==51 and not workspace.read(d)["holds"]


def test_digest_and_partial_tasks():
    with TempData() as d:
        a=Api(d)
        b=project(a,5)
        add(a,1)
        old=a.must(a.post("/api/boms/plan",b))
        add(a,1)
        a.bad(a.post("/api/boms/action",dict(b,digest=old["digest"],action="partial")),"重新核料")
        first=run(a,b,"partial")["record"]
        add(a,2)
        second=run(a,b,"partial")["record"]
        assert len(workspace.read(d)["remaining"])==2
        a.must(a.post("/api/ledger/undo",{"id":first["id"]}))
        pending=workspace.read(d)["remaining"]
        assert len(pending)==1 and second["flags"]["remaining"] in pending
        ref=next(iter(pending))
        add(a,1)
        third=run(a,dict(pending[ref],copies=1,remaining=ref),"issue")["record"]
        a.bad(a.post("/api/ledger/undo",{"id":second["id"]}),"已另行处理")
        a.must(a.post("/api/ledger/undo",{"id":third["id"]}))
        assert workspace.read(d)["remaining"]==pending


def test_empty_bin_staples_and_restore():
    with TempData() as d:
        a=Api(d)
        add(a,8,"D1")
        k=key("10k")+["D1"]
        a.must(a.post("/api/restock",dict(sub=R,key=k,threshold=6)))
        assert not a.must(a.get("/api/lowstock"))["items"]
        out=a.must(a.post("/api/stock",dict(direction="out",lines=[dict(sub=R,key=k,qty=8)])))["record"]
        entry=a.must(a.get("/api/lowstock"))["items"][0]
        assert entry["qty"]==0 and entry["location"]=="D1" and entry["pinned"]
        u=a.must(a.post("/api/ledger/undo",{"id":out["id"]}))["record"]
        assert not a.must(a.get("/api/lowstock"))["items"]
        a.must(a.post("/api/ledger/restore",{"id":u["id"]}))
        assert not tables.load(d,R)
        a.must(a.post("/api/restock",dict(sub=R,key=k,remove=True)))
        assert not a.must(a.get("/api/lowstock"))["items"]


def test_bom_only_zip_and_duplicate_name():
    with TempData() as d:
        a=Api(d)
        project(a);project(a,6)
        assert len(bom_lists.list_lists(d))==2
        raw=Path(a.must(a.post("/api/data/export"))["path"]).read_bytes()
    with TempData() as d:
        a=Api(d)
        f={"example.zip":raw}
        preview=a.must(a.post("/api/data/import",dict(preview="1"),files=f))
        assert preview["bom_lists"]==2 and not bom_lists.list_lists(d)
        r=a.must(a.post("/api/data/import",dict(digest=preview["digest"]),files=f))
        assert not tables.all_tables(d) and len(bom_lists.list_lists(d))==2
        assert a.must(a.post("/api/data/import",files=f))["bom_lists_skipped"]==2
        a.must(a.post("/api/ledger/undo",dict(id=r["record"]["id"])))
        assert not bom_lists.list_lists(d)


def test_pack_stale_preview_and_managed_only_clear():
    with TempData() as d:
        a=Api(d)
        add(a,8)
        f={"p.zip":Path(a.must(a.post("/api/data/export"))["path"]).read_bytes()}
        add(a,2)
        before=a.must(a.post("/api/data/import",dict(preview="1"),files=f))
        assert before["changes"][0]["before"]=="10" and before["changes"][0]["after"]=="8"
        add(a,2)
        a.bad(a.post("/api/data/import",dict(digest=before["digest"]),files=f),"已变动")
        assert table(a,R)["10k"]["qty"]=="12"
        other=Path(tables.path(d,R)).with_name("我的其他工作簿.xlsx")
        other.write_bytes(b"not-a-stock-file")
        stashed=Path(d)/"history.log"
        stashed.write_text("ok")
        a.must(a.post("/api/data/clear",{"scope":"all"}))
        assert other.read_bytes()==b"not-a-stock-file" and stashed.read_text()=="ok"


def test_cart_concurrent_save_and_profile():
    with TempData() as d:
        b=bridge(d)
        guest=Client(b)
        alice=Client(b,"alice")
        req=dict(items=[{"name":"R1","qty":7}],version=0)
        assert guest.call("cart",req)["version"]==1
        guest.call("cart",req,bad=True)
        assert not alice.call("cart")["items"]
        alice.call("cart",dict(req,items=[{"name":"C1","qty":33}]))
        assert guest.call("cart")["items"]==req["items"]


def test_order_line_stability_batches_and_undo():
    order="2026-10-07订单号: 100000001样品店旺旺在线订单详情交易成功采购订单贴片电阻10kΩ 0603加入购物车￥0.96x10实付款￥9.60\n"
    first=taobao.parse_orders(order)
    second=taobao.parse_orders(order.replace("100000001","100000999")+order)
    assert first and len(second)==2 and first[0]["lineNo"]==second[-1]["lineNo"]==0
    assert order_ai.to_intake(first,[{}])[0]["receipt_id"]==order_ai.to_intake(second[-1:],[{}])[0]["receipt_id"]
    with TempData() as d:
        a=Api(d)
        rows=[dict(first[0],orderId=str(i+100000000)) for i in range(41)]
        rows[-1]["status"]="待发货"
        req={"source":"orders","orders":rows}
        items=a.must(a.post("/api/intake/parse",req))["items"]
        assert len(items)==41 and not items[-1]["stock"]
        payload=dict(source="orders",items=[dict(items[0],name="10k",sub=R,qty="7")])
        rec=a.must(a.post("/api/intake/commit",payload))["record"]
        a.bad(a.post("/api/intake/commit",payload),"已经收货")
        assert a.must(a.post("/api/intake/parse",req))["items"][0]["duplicate"]
        a.must(a.post("/api/ledger/undo",dict(id=rec["id"])))
        a.must(a.post("/api/intake/commit",payload))
        assert table(a,R)["10k"]["qty"]=="7"


def test_parameter_matching():
    wm=withdraw_match
    assert wm.norm_value("resistor","0603 1% 4k7 ±1%")==("res",4700)
    assert wm.norm_value("resistor","精度 1% 0603") is None
    assert wm.norm_value("resistor","10mΩ")!=wm.norm_value("resistor","10MΩ")
    assert wm.norm_value("capacitor","1F")==("cap",1e12)
    a=item("0.1uF",2,spec="X7R 50V")
    ok=item("100nF",50,spec="X7R 63V",package="C0603")
    assert wm.offer_fit(a,ok)["rank"]==0
    assert wm.offer_fit(a,dict(ok,spec="X7R 10V"))["rank"]==2
    assert wm.offer_fit(a,dict(ok,spec="X5R 50V"))["rank"]==2
    assert wm.offer_fit(a,dict(ok,spec=""))["rank"]==1
    assert wm.offer_fit(item("LDO",1,spec="3.3V"),item("LDO",3,spec="5V"))["rank"]==2
    assert wm.offer_fit(item("10mΩ",1),item("10MΩ",1))["rank"]==2


def test_studio_review_and_receipt_binding():
    part=dict(code="C100111",name="厚膜 10kΩ ±1% 0.1W",model="R10",brand="A",package="0603",value="10kΩ",
              minBuy=10,quantityMultiple=10,stock=100,description="10kΩ 1%",category=R,actualQuantity=20,itemId="i")
    req=dict(items=[dict(name="10kΩ",code=part["code"],package="0603",qty=17)])
    with patch.object(studio,"_details",return_value={part["code"]:part}):
        assert studio.review(".",req)["lines"][0]["planned"]==20
        for bad in [dict(name="510kΩ"),dict(package="0805"),dict(spec="0.1%")]:
            assert studio.review(".",dict(items=[dict(req["items"][0],**bad)]))["blocked"]
    with patch.object(studio,"_details",return_value={part["code"]:dict(part,minBuy=None)}):
        assert studio.review(".",req)["blocked"]
    with TempData() as d, patch.object(studio,"home",return_value="."),patch.object(studio,"transfer",side_effect=lambda h,b:dict(items=[part.copy()],project="p",version=7)):
        a=Api(d)
        first=a.must(a.post("/api/studio/read",{"id":"p"}))
        latest=a.must(a.post("/api/studio/read",{"id":"p"}))
        payload=dict(project="p",request_id="once",sheet=first["sheet"],items=[dict(receipt="p-i",received=0,qty=7,location="F9")])
        a.bad(a.post("/api/studio/receive",payload),"已过期")
        payload["sheet"]=latest["sheet"]
        with patch.object(studio,"call",return_value={"projects":[{"id":"p","version":8}]}):
            a.bad(a.post("/api/studio/receive",payload),"已经变化")
        with patch.object(studio,"call",return_value={"projects":[{"id":"p","version":7}]}):
            rec=a.must(a.post("/api/studio/receive",payload))["record"]
            a.bad(a.post("/api/studio/receive",payload),"重复")
            assert workspace.read(d)["arrivals"]["p-i"]==7
            assert table(a,R)["R10"]["location"]=="F9"
            a.must(a.post("/api/ledger/undo",dict(id=rec["id"])))
            assert workspace.read(d)["arrivals"]["p-i"]==0 and not table(a,R)

def test_bulk_prefers_real_model_before_cheaper_near_match():
    base=dict(brand="sample",package="SOT-23",value="",minBuy=10,quantityMultiple=10,stock=300)
    rows=[dict(base,code="C11111",model="MHT7536S",unit=".2"),dict(base,code="C22222",model="HT7536S",unit=".3")]
    with patch.object(studio,"call",return_value=dict(parts=rows)), patch.object(studio,"_details",return_value={x["code"]:x for x in rows}):
        found=studio.search(".","HT7536S",dict(name="HT7536S",qty=11))
    assert found[0]["code"]=="C22222" and found[0]["fit"]["sameModel"] and found[0]["fit"]["rank"]==1
    assert found[0]["fit"]["planned"]==20 and not found[1]["fit"]["sameModel"]


def test_search_engineering_values_and_friend_index():
    from warehouse.lookup import contains,terms,candidates
    from warehouse.withdraw_match import offer_fit
    for q,expected in [
        ("0.1 µF 0603",["100nF"]),("10 kΩ",["10kΩ"]),("10mΩ",["10mΩ"]),("10MΩ",["10MΩ"]),("4k7",["4700Ω"])]:
        names=["100nF","10kΩ","510kΩ","10MΩ","10mΩ","4700Ω","HT7536S"]
        assert [n for n in names if contains(terms(q),[n,"0603"],n,"")]==expected
    choices=[item(n,2) for n in names]+[item("Part",1,spec="C123456"),item("0.1uF",4,package="0402")]
    needs=[item("100nF",5),item("10k",3),item("4K7",1),item("芯片",1,spec="C123456"),item("HT-7536S",2)]
    for need,pool in zip(needs,candidates(choices,needs)):
        ref=[x for x in choices if offer_fit(need,x)["rank"]<3]
        assert ref==[x for x in pool if offer_fit(need,x)["rank"]<3]
