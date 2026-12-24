# -*- coding: utf-8 -*-
"""淘宝采购桥接：调用本机 taobao-native CLI（淘宝桌面版）。

为什么走 CLI：桌面客户端的搜索/加购只在客户端里生效，网页版没有登录态。
这里只做「打开搜索页 + 读回结果」，**不在应用里自动下单/加购**——
加购涉及 SKU 尺寸/耐压/精度等必须人确认的规格，交给客户端里点。

CLI 约定（本次实测版本）：
  taobao-native --request req.json -o result.json
  req.json = {"tool": "...", "arguments": {...}}
  result.json = {"result": {...}}
参数用文件传递，绕开 Windows .cmd 对中文/JSON 引号的破坏。
"""
from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any


# ── 隐藏子进程窗口 ──────────────────────────────────────────────────────
# 本程序是 GUI 子系统（无控制台）。在这种进程里启动控制台程序（.cmd / tasklist / git），
# Windows 会为子进程新建一个控制台窗口 → 用户看到"跳出一大堆终端"。
# 解决：统一带 CREATE_NO_WINDOW + STARTF_USESHOWWINDOW/SW_HIDE。
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _hidden() -> dict:
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE
    return {"creationflags": _NO_WINDOW, "startupinfo": si}

CLI_NAME = "taobao-native"
SOURCE_APP = "TuangParts"


def cli_path() -> str:
    """定位 CLI：优先 install-location.txt，其次 PATH。"""
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        loc_file = os.path.join(appdata, "taobao", "install-location.txt")
        if os.path.isfile(loc_file):
            try:
                loc = open(loc_file, encoding="utf-8").read().strip()
            except OSError:
                loc = ""
            if loc:
                for name in (f"{CLI_NAME}.cmd", CLI_NAME):
                    cand = os.path.join(loc, "bin", name)
                    if os.path.isfile(cand):
                        return cand
    return shutil.which(CLI_NAME) or ""


def status() -> dict:
    path = cli_path()
    running = False
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq 淘宝桌面版.exe", "/NH"],
            capture_output=True, timeout=6, **_hidden(),
        ).stdout or b""
        # 中文 Windows 下 tasklist 输出是 GBK；只看有没有 ".exe" 行，规避编码差异
        running = b".exe" in out.lower()
    except Exception:  # noqa: BLE001
        pass
    return {"ok": bool(path), "path": path, "clientRunning": running}


def _run(tool: str, arguments: dict, timeout: float = 40) -> dict:
    """调用一次 CLI；返回 {"ok":..., "result": {...}} 或错误。"""
    cli = cli_path()
    if not cli:
        return {"ok": False, "error": "未检测到淘宝桌面版 CLI（taobao-native）"}
    arguments = dict(arguments)
    arguments.setdefault("sourceApp", SOURCE_APP)
    tmpdir = tempfile.mkdtemp(prefix="tuangparts-taobao-")
    req_path = os.path.join(tmpdir, "req.json")
    out_path = os.path.join(tmpdir, "result.json")
    try:
        with open(req_path, "w", encoding="utf-8") as f:
            json.dump({"tool": tool, "arguments": arguments}, f, ensure_ascii=False)
        cmd = [cli, "--request", req_path, "-o", out_path]
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout,
                              encoding="utf-8", errors="ignore", **_hidden())
        payload: Any = None
        if os.path.isfile(out_path):
            try:
                payload = json.load(open(out_path, encoding="utf-8"))
            except Exception:  # noqa: BLE001
                payload = None
        # stdout 兜底：CLI 有时直接返回单行 JSON
        if payload is None and (proc.stdout or "").strip():
            try:
                payload = json.loads(proc.stdout.strip().splitlines()[-1])
            except Exception:  # noqa: BLE001
                payload = None
        if payload is None:
            err = (proc.stderr or proc.stdout or "").strip()[:300]
            return {"ok": False, "error": err or "CLI 没有返回结果"}
        return {"ok": True, "result": payload.get("result", payload)}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "调用淘宝客户端超时（可能未登录或页面未响应）"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def search_url(keyword: str) -> str:
    from urllib.parse import quote

    return "https://s.taobao.com/search?q=" + quote(keyword or "")


def open_search(keyword: str) -> dict:
    """在淘宝桌面版里打开搜索页。"""
    res = _run("navigate_to_url", {"url": search_url(keyword)})
    if not res.get("ok"):
        return res
    return {"ok": True, "url": search_url(keyword)}


# ── 把 read_page_content 的纯文本粗略结构化成候选 ─────────────────────────
BADGES = {
    "高级", "搜索", "搜同款", "所有宝贝", "天猫", "淘宝", "店铺", "企业购", "综合", "销量", "价格",
    "筛选", "包邮", "退货宝", "技术文档", "官方立减", "限时", "补贴", "首单价", "直降", "明日达",
    "公益宝贝", "对公支付", "淘金币抵钱", "行家选", "工厂优选", "7+天内退货", "先采后付", "不看预售",
    "可开发票", "先鉴后发", "48小时内发", "24小时内发", "双11开门红8.5折起", "官方立减15%",
}
SALES_RE = re.compile(r"^(\d[\d,]*\+?)\s*人(?:付款|购买)")
PRICE_NUM_RE = re.compile(r"^\d+(?:\.\d+)?$")
LOC_RE = re.compile(r"^[\u4e00-\u9fa5]{2,4}$")
SHOP_RE = re.compile(r"(旗舰店|专营店|企业店|专卖店|官方店|自营店|公司|科技|电子|光电|商城|商行|经营部|店)$")
BADGE_WORDS = ("入选", "热销", "我买过的宝贝", "直降", "补贴", "首单价", "限时", "开门红", "折起", "榜单")


def parse_candidates(text: str, limit: int = 8) -> list[dict]:
    """从搜索结果文本里抽 标题 / 价格 / 销量 / 店铺。

    页面文本是「标题 → 若干徽标 → ¥ → 整数 → .小数 → 销量 → 省市 → 店铺」的重复结构，
    没有 DOM 可用，只能按行推断：价格上方窗口里最长的、不像徽标/地名/店铺名的那一行 = 标题。
    """
    lines = [ln.strip() for ln in (text or "").split("\n")]
    out: list[dict] = []
    seen: set[str] = set()
    i, n = 0, len(lines)
    while i < n and len(out) < limit:
        if lines[i] != "¥":
            i += 1
            continue
        # 价格：¥ / 1 / .5
        parts, j = [], i + 1
        while j < n and len(parts) < 3 and (PRICE_NUM_RE.match(lines[j]) or lines[j].startswith(".")):
            parts.append(lines[j])
            j += 1
        price = "".join(parts)

        # 标题：价格上方 12 行里最长的"干净"行
        window = lines[max(0, i - 12):i]
        cands = []
        for ln in window:
            if len(ln) < 8 or ln in BADGES:
                continue
            if any(b in ln for b in BADGE_WORDS):
                continue
            if SALES_RE.match(ln) or PRICE_NUM_RE.match(ln) or LOC_RE.match(ln) or SHOP_RE.search(ln):
                continue
            cands.append(ln)
        title = max(cands, key=len) if cands else ""

        # 销量 + 店铺：价格下方 10 行内
        sales, shop = "", ""
        for k in range(j, min(j + 10, n)):
            ln = lines[k]
            if not sales:
                m = SALES_RE.match(ln)
                if m:
                    sales = m.group(1)
                    continue
            if not shop and SHOP_RE.search(ln) and len(ln) >= 3:
                shop = ln
                break

        if title and price and title not in seen:
            seen.add(title)
            out.append({"title": title, "price": price, "sales": "" if sales == "0" else sales, "shop": shop})
        i = j
    return out


def search(keyword: str, settle: float = 1.6) -> dict:
    """打开搜索页并读回候选。"""
    opened = open_search(keyword)
    if not opened.get("ok"):
        return opened
    if settle:
        time.sleep(settle)
    page = _run("read_page_content", {"maxLength": 4000})
    if not page.get("ok"):
        # 打开成功但读不到内容：仍算部分成功，让用户直接在客户端里看
        return {"ok": True, "url": opened["url"], "items": [], "note": page.get("error", "已打开客户端，但读取结果失败")}
    content = (page.get("result") or {}).get("content", "")
    items = parse_candidates(content)
    return {"ok": True, "url": opened["url"], "items": items, "text": content[:2000]}

# ── 订单读取 ────────────────────────────────────────────────────────────
ORDER_SPLIT_RE = re.compile(r"订单(?:编)?号\s*[:：]\s*(\d{6,})")
DATE_ONLY_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
# 一件宝贝的价格块：￥实付单价[￥原价]x数量。数量只认紧跟在价格后的 x —— 标题里的
# X28S、M3x8、10x10cm 之类不会再被当成数量。数字串可能和下一件的标题粘连（x328步进…），
# 由 _resolve_qtys 用「实付款」反推切分。
ITEM_PRICE_RE = re.compile(r"[￥¥]\s*(\d+(?:\.\d+)?)(?:\s*[￥¥]\s*\d+(?:\.\d+)?)?\s*[xX×]\s*(\d{1,12})(?!\d)")
PAID_RE = re.compile(r"实付款\s*[:：]?\s*[￥¥]\s*(\d+(?:\.\d+)?)")
# 数量串后面紧跟这些词（或段尾），说明数字已经结束，不存在粘连
QTY_END_RE = re.compile(r"^(?:$|实付款|退款|运输中|待取件|已签收|待发货|待收货|派送中|已发货|预计|交易|申请|加入购物车|评价)")
# 每件包含的数量：(5条) 【250颗】 （10个） 3支装 …；只在恰好一个明确数值时才采用
PACK_RE = re.compile(
    r"[(（【\[]\s*(\d+)\s*(?:条|个|只|颗|片|根|粒|支|pcs|PCS)\s*装?\s*[)）】\]]"
    r"|(\d+)\s*(?:条|个|只|颗|片|根|粒|支|pcs|PCS)装"
)
REFUND_ITEM_RE = re.compile(r"退款成功|退款中|已退款|退款完成|退货中|部分退款|退货成功")
STATUS_WORDS = (
    "卖家已发货", "买家已付款", "交易成功", "待发货", "待付款", "待收货", "待评价",
    "已签收", "运输中", "交易关闭", "交易取消", "退款成功", "退款中", "等待买家付款",
)
# 不影响入库的状态：关闭/取消/退款/未付款
CLOSED_WORDS = ("交易关闭", "交易取消", "已关闭", "已取消")
REFUND_WORDS = ("退款成功", "退款完成", "退款中", "已退款", "退货中", "部分退款", "退货成功")
UNPAID_WORDS = ("等待买家付款", "待付款", "等待付款", "未付款", "未支付", "待支付")
RECEIVED = ("已签收", "交易成功", "待评价", "已收货", "交易完成", "已完成")


def order_state(status: str) -> str:
    """把淘宝的中文状态归成四类：closed / refund / unpaid / active。"""
    text = status or ""
    if any(w in text for w in CLOSED_WORDS):
        return "closed"
    if any(w in text for w in REFUND_WORDS):
        return "refund"
    if any(w in text for w in UNPAID_WORDS):
        return "unpaid"
    return "active"
NOISE_RE = re.compile(
    r"(旺旺在线|订单详情|订单操作|采购订单|企业购|买家已付款|卖家已发货|交易成功|"
    r"交易关闭|交易取消|退款成功|退款中|退款关闭|已退款|等待买家付款|"
    r"待发货|待付款|待收货|待评价|"
    r"退款|退换|加入购物车|申请开票|申请售后|部分发货|查看物流|延长收货|确认收货|再买一单|实付款|待取件|已签收|"
    r"运输中|订单号|取件码|自动确认|还剩\d+天|\d{4}-\d{2}-\d{2})"
)


def pack_size(title: str) -> int:
    """标题/SKU 里写明的每件数量（"(5条)" → 5）；没有或有多个不同数值时返回 1。"""
    vals = {int(a or b) for a, b in PACK_RE.findall(title or "") if len(a or b) <= 6}
    vals.discard(0)
    return vals.pop() if len(vals) == 1 and max(vals) <= 100000 else 1


def _resolve_qtys(tokens: list[tuple[float, str, bool]], paid: float | None) -> list[int]:
    """tokens: (单价, 数字串, 是否可能粘连)。粘连的数字串取哪段前缀作数量，
    选使 Σ单价×数量 最接近实付款的组合（实付款含运费/优惠，取最接近而不是相等）。"""
    options = []
    for _price, digits, glued in tokens:
        if glued and len(digits) > 1:
            options.append([int(digits[:k]) for k in range(1, len(digits) + 1)])
        else:
            options.append([int(digits)])
    if paid is None or all(len(o) == 1 for o in options):
        # 无实付款可参照：粘连时取一位数（淘宝绝大多数单件数量是个位数）
        return [o[0] for o in options]
    best, best_err = None, None
    for combo in itertools.islice(itertools.product(*options), 4096):
        err = abs(sum(t[0] * q for t, q in zip(tokens, combo)) - paid)
        if best_err is None or err < best_err:
            best, best_err = combo, err
    return list(best)


def _clean_title(chunk: str, shop: str) -> str:
    head = re.sub(r"¥\d+(?:\.\d+)?", "\n", chunk)  # 退款金额（半角 ¥）
    head = NOISE_RE.sub("\n", head)
    cands = [c.strip() for c in head.split("\n")]
    cands = [c for c in cands if len(c) >= 2 and c != shop and not c.startswith(shop + "旺旺")]
    return max(cands, key=len) if cands else ""


def parse_orders(text: str, limit: int | None = None) -> list[dict]:
    """从「已买到的宝贝」页面文本里抽商品（一笔订单可能有多件宝贝，每件一条）。

    实测页面文本是**扁平的**：一笔订单挤在一行里，形如
      2026-10-16订单号: 9000000000000000001样例书店旺旺在线订单详情卖家已发货<标题>退款加入购物车￥14.60x1待取件…实付款￥14.60
    多件宝贝时依次是 <标题1>…￥单价x数量<标题2>…￥单价x数量…实付款￥合计。
    所以按「订单号」切段，段内按价格块切件。limit 按订单数计。

    返回的 qty 是**入库数量** = 购买件数 buy_qty × 每件数量 pack（标题里写明 "(5条)" 之类时）。
    """
    if not text:
        return []
    parts = ORDER_SPLIT_RE.split(re.sub(r"\s+", " ", text))
    # parts = [前置文本, id1, 段1, id2, 段2, ...]
    out, seen = [], set()
    for i in range(1, len(parts) - 1, 2):
        order_id = parts[i].strip()
        seg = parts[i + 1].strip()
        prev = parts[i - 1]
        if order_id in seen:
            continue
        m = DATE_ONLY_RE.findall(prev)
        date = m[-1] if m else ""
        shop_m = re.match(r"^(.{1,40}?)(?:旺旺在线|订单详情|买家已付款|卖家已发货|交易成功|交易关闭)", seg)
        shop = shop_m.group(1).strip() if shop_m else ""
        status = next((w for w in CLOSED_WORDS + UNPAID_WORDS + STATUS_WORDS + RECEIVED if w in seg), "")
        paid_m = PAID_RE.search(seg)
        paid = float(paid_m.group(1)) if paid_m else None
        body = seg[:paid_m.start()] if paid_m else seg

        matches = list(ITEM_PRICE_RE.finditer(body))
        tokens = [(float(mm.group(1)), mm.group(2), not body[mm.end():].startswith(" ") and not QTY_END_RE.match(body[mm.end():]))
                  for mm in matches]
        qtys = _resolve_qtys(tokens, paid)
        items, cursor = [], 0
        for mm, (_p, digits, _g), q in zip(matches, tokens, qtys):
            chunk = body[cursor:mm.start()]
            cursor = mm.end() - (len(digits) - len(str(q)))  # 没用掉的数字属于下一件的标题
            title = _clean_title(chunk, shop)
            if not title:
                continue
            refund = REFUND_ITEM_RE.search(seg if len(matches) == 1 else chunk)
            item_status = refund.group(0) if refund else status
            pack = pack_size(title)
            items.append({
                "date": date, "orderId": order_id, "lineNo": len(items), "shop": shop,
                "title": title, "price": mm.group(1),
                "buy_qty": q, "pack": pack, "qty": str(q * pack),
                "needsQtyReview": (_g and len(digits) > 1) or q * pack > 9999,
                "status": item_status, "state": order_state(item_status),
            })
        if not items:
            continue
        seen.add(order_id)
        out.extend(items)
        if limit and len(seen) >= limit:
            break
    return out


def read_orders(max_len: int = 36000, settle: float = 2.0, attempts: int = 3) -> dict:
    """打开「已买到的宝贝」并读回订单条目（页面是异步渲染的，失败会重试 + 滚动）。"""
    nav = _run("navigate", {"page": "order"})
    if not nav.get("ok"):
        return nav
    content, items = "", []
    truncated = False
    for attempt in range(attempts):
        time.sleep(settle + attempt * 0.8)
        page = _run("read_page_content", {"maxLength": max_len})
        if page.get("ok"):
            content = (page.get("result") or {}).get("content", "") or content
            items = parse_orders(content)
            if items:
                truncated = len(content) >= max_len
                # 首次抓到订单且文本接近上限时，向下滚动补充读取一次并去重合并
                if len(content) >= int(max_len * 0.9):
                    _run("scroll_page", {"deltaY": 1200})
                    time.sleep(0.8)
                    more = _run("read_page_content", {"maxLength": max_len})
                    if more.get("ok"):
                        more_content = (more.get("result") or {}).get("content", "") or ""
                        if more_content:
                            truncated = truncated or len(more_content) >= max_len
                            seen = {(it.get("orderId"), it.get("lineNo"), it.get("title")) for it in items}
                            for extra in parse_orders(more_content):
                                key = (extra.get("orderId"), extra.get("lineNo"), extra.get("title"))
                                if key not in seen:
                                    seen.add(key)
                                    items.append(extra)
                            if len(more_content) > len(content):
                                content = more_content
                break
        if attempt == 0:
            _run("scroll_page", {"deltaY": 600})
    note = ""
    if not items:
        if any(w in content for w in ("扫码登录", "密码登录", "请登录")):
            note = "淘宝桌面版尚未登录，请先登录后打开「已买到的宝贝」"
        else:
            note = "没有读到商品。请在淘宝桌面版登录并打开「已买到的宝贝」，也可粘贴订单或导入表格。"
    elif truncated:
        note = "仅读取到当前已加载的部分记录，较早订单可分批粘贴或导入表格。"
    return {"ok": True, "items": items, "count": len(items),
            "chars": len(content), "note": note}
