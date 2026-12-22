"""使用合成的采购记录验证本地分类、自动入库选择及撤回。"""
from _helper import TempData, item
import csv
import io
from openpyxl import Workbook
from server import create_app
from warehouse import category_match as cm, parse, inventory, ledger, tables, undo

COLUMNS = ["序号","商品名称","商品型号","立创商城编号","商品分类","商品品牌","封装格式","购买数量","备注"]
CASES = [
    ("三态输出","SN74AHCT1G125DBVR","缓冲器/驱动器/收发器",cm.BUFFER),
    ("", "TXU0202QDCURQ1","转换器 /电平移位器",cm.LEVEL),
    ("Octal buffer","SN74HC244DWR","",cm.BUFFER),
    ("","SK12D07VG3","",cm.SLIDE),
    ("红轴","CPG151101D05","",cm.KEY),
    ("PCB电路板测试点/测试针","RH-5013","",cm.TEST),
    ("连接器 PH系列 2P 卧贴","PH-2P卧贴","",cm.PIN),
    ("","SM12B-SRSS-TB(LF)(SN)","",cm.PIN),
]
ROWS = [[i,s,n,"C80%04d"%i,c,"示例品牌","",i,"样例"] for i,(s,n,c,_) in enumerate(CASES,1)]


def check_file(raw, fn):
    data=parse.parse_excel(raw,fn,None)
    assert data["mode"]=="rules"
    assert [x["sub"] for x in data["items"]]==[x[3] for x in CASES],[(x["name"],x["sub"]) for x in data["items"]]
    for r,line in zip(ROWS,data["items"]):
        assert line["name"]==r[2] and r[3] in line["spec"] and line["brand"]==r[5]
        assert line["qty"]==str(r[7]) and line["note"]==r[8] and line["suggestedSub"]==line["sub"]


def test_supplier_xlsx():
    f=io.BytesIO()
    wb=Workbook()
    wb.active.append(["采购汇总表"])
    sheet=wb.create_sheet("商品明细")
    sheet.append(["采购清单"])
    sheet.append(COLUMNS)
    for row in ROWS:
        sheet.append(row)
    wb.save(f)
    wb.close()
    check_file(f.getvalue(),"立创导出.xlsx")


def test_supplier_csv():
    f=io.StringIO()
    writer=csv.writer(f)
    writer.writerows([COLUMNS]+ROWS)
    for enc in ("gb18030","utf-8-sig"):
        check_file(f.getvalue().encode(enc),"采购.csv")


def test_category_conflict_and_ambiguity():
    rows=parse.parse_excel(("型号,元件分类,数量\nSN74HC244DWR,滑动开关,3\n未知型号,连接器,2\n"
                            "TEST-100,,1.5\nXS9988,,1\n").encode(),"parts.csv",None)["items"]
    assert rows[0]["sub"]==tables.UNCAT
    assert rows[1]["sub"]==tables.UNCAT,rows[1]
    assert rows[2]["qty"]==""
    assert not cm.match({"name":"PH-2P胶壳","spec":"线束带线"})["automatic"]
    assert cm.match({"name":"TXU0202","category":cm.BUFFER})["sub"]==""
    assert not cm.match({"name":"红轴"})["automatic"]
    assert cm.supplier({"spec":"ABC12345Z C78"})==""
    assert cm.supplier({"spec":"C1234 C2345"})==""
    assert not cm.model_key({"name":"10kΩ"})
    assert all(k in tables.physical_subs() for k in cm.ALIASES)


def test_inventory_category_reuse_and_conflict():
    with TempData() as root:
        inventory.intake(root,[item("PART-AB12",3,"BRAND","SOT-23","C800041",sub=cm.PIN)])
        ref=cm.history(root)
        assert cm.match({"code":"C800041"},ref)["sub"]==cm.PIN
        assert cm.match(item("part-ab12",1,"brand","SOT23"),ref)["sub"]==cm.PIN
        assert not cm.match(item("part-ab12",1,"Other","SOT23"),ref)["automatic"]
        inventory.intake(root,[item("OTHER-99",2,spec="C800041",sub=cm.TEST)])
        assert not cm.match({"code":"C800041"},cm.history(root))["automatic"]


def test_category_batch_atomic_api_and_undo():
    with TempData() as root:
        inventory.intake(root,[
            item("SN74HC244DWR",2,raw="示例 C812345",sub=tables.UNCAT),
            item("SK12D07VG3",3,raw="示例 C822222",sub=tables.UNCAT),
            item("未确定器件",4,raw="保留原文",sub=tables.UNCAT),
        ])
        client=create_app(root,root).test_client()
        old=tables.load(root,tables.UNCAT)
        rows=client.get("/api/categories/pending").get_json()["items"]
        assert [x["sub"] for x in rows]==[cm.BUFFER,cm.SLIDE,""]
        assert not client.post("/api/categories/apply",json={"items":[rows[0],dict(rows[1],qty=123)]}).get_json()["ok"]
        assert old==tables.load(root,tables.UNCAT)
        result=client.post("/api/categories/apply",json={"auto":True}).get_json()
        assert result["ok"] and result["count"]==2 and result["quantity"]==5
        assert tables.load(root,tables.UNCAT)==old[-1:]
        assert "C812345" in tables.load(root,cm.BUFFER)[0][6]
        rec=ledger.query(root)[0]
        assert rec["total_delta"]==0 and rec["flags"]["linked"]
        assert not client.post("/api/ledger/undo",json={"id":rec["id"],"idx":[1]}).get_json()["ok"]
        undo.undo(root,rec["id"])
        assert sorted(tables.load(root,tables.UNCAT))==sorted(old)
        assert not tables.all_tables(root)


def test_duplicate_or_missing_qty():
    with TempData() as root:
        a=tables.row_from_item(tables.UNCAT,item("TXU0202QDCURQ1",1))
        b=tables.row_from_item(tables.UNCAT,item("SK12D07VG3",""))
        tables.save(root,tables.UNCAT,[a,a,b])
        assert all(x["blocked"] and not x["sub"] for x in cm.pending(root))
