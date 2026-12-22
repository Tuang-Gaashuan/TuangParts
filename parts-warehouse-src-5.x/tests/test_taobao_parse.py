# -*- coding: utf-8 -*-
"""淘宝订单解析回归测试（样本取自真实「已买到的宝贝」页面文本，使用虚拟订单号，不含物流或地址信息）。

用法: python tests/test_taobao_parse.py
"""
import _helper  # noqa: F401  项目根进 sys.path
from warehouse.taobao import pack_size, parse_orders

PAGE = (
    "我的淘宝所有订单 订单信息商品金额实付款订单操作\n"
    # 1) 标题里有 X28S：旧版会把数量识别成 28；两件宝贝，数量 x3 和下一件标题 "28步进" 粘连成 x328
    "2026-10-04订单号: 9000000000000000001电机样例店旺旺在线订单详情交易成功采购订单"
    "张大头 28/35/42/57/86步进伺服电机马达小车固定支架L型加厚卧式 28电机支架 铸铁材质 3mm厚[（带4个螺丝）]"
    "加入购物车再买一单￥2.84￥3.58x328步进闭环电机驱动模块3d打印机控制器A4988替换TMC2209超静音 X28S_V2.0 "
    "28mm长电机套餐（PLC）加入购物车再买一单￥83.36￥105.58x1实付款￥99.05含运费（顺丰）:￥7.18加入购物车\n"
    # 2) 同一订单两件，各 x10
    "2026-10-07订单号: 9000000000000000004接插件样例店旺旺在线订单详情交易成功采购订单"
    "PH2.0mm/XH2.54mm单头/双头同向/反向彩色端子电池电源连接线现货 8P;双头反向;200mm;XH2.54mm加入购物车申请售后再买一单￥0.96x10"
    "PH2.0mm/XH2.54mm单头/双头同向/反向彩色端子电池电源连接线现货 8P;双头同向;200mm;XH2.54mm加入购物车申请售后再买一单￥0.96x10"
    "实付款￥22.70\n"
    # 3) 每件 5 条，买 3 件 → 入库 15
    "2026-10-07订单号: 9000000000000000002线材样例店旺旺在线订单详情交易成功采购订单"
    "XH2.54双头单头蓝白排线2/3/4/5/6/8/10/12P电子连接线20/30/40cm 8P公双头20cm（5条）加入购物车申请售后"
    "￥7.26￥8.31x3实付款￥21.77再买一单加入购物车评价查看物流申请开票\n"
    # 4) 交易关闭
    "2026-10-05订单号: 9000000000000000003五金样例店旺旺在线订单详情交易关闭采购订单"
    "12.9级/304不锈钢 内六角螺栓螺母垫片套装 内六角杯头盒装螺丝 5号盒装-12.9黑色内六角M3【250颗】"
    "加入购物车￥19.02￥23.41x1实付款￥19.02再买一单加入购物车\n"
)


def test_taobao_parse() -> None:
    items = parse_orders(PAGE)
    got = [(it["orderId"][-6:], it["buy_qty"], it["pack"], it["qty"], it["state"], it["title"][:8]) for it in items]
    for g in got:
        print(g)
    assert len(items) == 6, len(items)
    assert len(set(it["orderId"] for it in items))==4
    a, b = items[0], items[1]
    assert (a["buy_qty"], a["price"], a["title"].startswith("张大头")) == (3, "2.84", True), a
    assert (b["buy_qty"], b["title"].startswith("28步进")) == (1, True), b
    assert [it["qty"] for it in items[2:4]] == ["10", "10"]
    assert "申请售后" not in items[2]["title"]
    assert (items[4]["buy_qty"], items[4]["pack"], items[4]["qty"]) == (3, 5, "15")
    assert (items[5]["qty"], items[5]["state"]) == ("250", "closed")
    # 每件数量：多个不同数值不乘；"带4个螺丝" 不是包装数
    assert pack_size("1550只黑色盒装+460只白色盒装") == 1
    assert pack_size("铸铁材质 3mm厚[（带4个螺丝）]") == 1
    assert pack_size("10cc【3支装】") == 3
    print(f"{len(items)} 件，全部通过")


if __name__ == "__main__":
    test_taobao_parse()
