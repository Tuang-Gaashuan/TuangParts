"""只汇总「我的优惠券」中稳定显示的页面。无网络、账户或持久化操作。"""
from __future__ import annotations

import json
from warehouse import coupon_wallet as wallet

PAGE_LIMIT = 100
PAGE_WAIT = 14
TOTAL_WAIT = 240


class WalletScan:
    def __init__(self):
        self.pages = self.skipped = self.last_page = self.total_pages = 0
        self.rows = {}
        self.other = {}
        self.seen = set()
        self.captured = None
        self.next_stamp = None
        self.begin_page()

    def begin_page(self):
        self.candidate = None
        self.since = 0

    def result(self, reason=""):
        scan = dict(pages=self.pages, partial=bool(reason), skipped=self.skipped, reason=reason)
        if self.other:
            scan["other"] = dict(self.other)
        if self.total_pages:
            scan["totalPages"] = self.total_pages
        if not self.rows:
            return dict(empty=True, scan=scan)
        snapshot = dict(format=wallet.FORMAT, source=wallet.WALLET, capturedAt=self.captured,
                        rows=list(self.rows.values()))
        return dict(snapshot=wallet.validate(snapshot), scan=scan)

    def observe(self, data, now):
        """至少两次相同读数。空提示多等一会儿，避免把异步初始状态当成空券包。"""
        if not isinstance(data, dict) or data.get("state") not in ("ready", "empty", "waiting"):
            raise ValueError("无法识别当前页面")
        state = data["state"]
        if state == "waiting":
            self.begin_page()
            return
        if state == "empty":
            key = ("empty",)
        else:
            page, skipped, stamp, nav = (data.get(k) for k in ("page", "skipped", "stamp", "next"))
            total = data.get("totalPages", 0)
            other = data.get("other", {})
            if (type(skipped) is not int or not 0 <= skipped <= 10000
                    or type(page) is not int or not 0 <= page <= 9999
                    or type(total) is not int or not 0 <= total <= 9999
                    or type(stamp) is not int or not 0 <= stamp < 2**32
                    or nav not in ("more", "end", "uncertain")
                    or not isinstance(other, dict) or set(other)-{"shipping", "industrial", "product"}
                    or any(type(n) is not int or not 0 < n <= 10000 for n in other.values())):
                raise ValueError("无法识别分页")
            snapshot = data.get("snapshot")
            if snapshot is not None:
                if wallet.validate(snapshot)["source"] != wallet.WALLET:
                    raise ValueError("不是个人券包")
                rows = snapshot["rows"]
            elif skipped or other:
                rows = []
            else:
                raise ValueError("未确认券包为空")
            # 不依赖网页给出的页码或摘要去重。状态不同的同一券保留给 preview 判断冲突。
            cards = tuple(sorted((c["name"], c["amount"], c["threshold"], c["status"]) for c in rows))
            key = (cards, skipped, page, nav, stamp, other, total)
        if key != self.candidate:
            self.candidate, self.since = key, now
            return
        if now-self.since < (1.8 if state == "empty" else 0.8):
            return
        if state == "empty":
            if self.pages:
                return self.result("翻页后内容为空，请在商城核对剩余券面。")
            self.pages = 1
            return self.result()

        if (cards and cards in self.seen) or (page and self.last_page and page == self.last_page):
            # 翻页控件可能比券列表先更新，先让异步刷新完成。
            if now-self.since < 4:
                return
            return self.result("下一页仍显示重复内容，已停止翻页。")
        if page and page != (self.last_page+1 if self.last_page else self.pages+1):
            return self.result("页码不连续，请重新打开「我的优惠券」。")
        if total and self.total_pages and total != self.total_pages:
            return self.result("券包页数发生变化，请重新同步。")
        self.total_pages = total or self.total_pages
        if not cards and not page and self.pages:
            return self.result("无法核实下一页，请在商城检查剩余券面。")
        combined = dict(self.rows)
        combined.update({(r["name"], r["amount"], r["threshold"], r["status"]): r for r in rows})
        if len(combined) > wallet.LIMIT:
            return self.result(f"超过 {wallet.LIMIT} 条，请用扩展分批读取。")
        self.rows = combined
        if snapshot:
            self.captured = min(self.captured or snapshot["capturedAt"], snapshot["capturedAt"])
        self.pages += 1
        self.seen.add(cards)
        self.skipped += skipped
        for name, n in other.items():
            self.other[name] = self.other.get(name, 0)+n
        self.last_page = page
        if nav == "end":
            if self.total_pages and self.pages != self.total_pages:
                return self.result("官网仍有其他页，未能继续翻页。")
            return self.result()
        if nav != "more":
            return self.result("未能确认下一页按钮，请在商城核对是否还有其他券。")
        if self.pages >= PAGE_LIMIT:
            return self.result(f"已读取 {PAGE_LIMIT} 页，其余券请用扩展分批核对。")
        self.next_stamp = stamp
        self.begin_page()


def decode(raw):
    """WebView2 外层 JSON 字符串包裹内层结果，保留毫秒时间戳的整数精度。"""
    if not isinstance(raw, str) or len(raw) > wallet.MAX_BYTES * 3:
        raise ValueError("券面数据过大")
    body = json.loads(raw)
    if not isinstance(body, str) or len(body.encode("utf-8")) > wallet.MAX_BYTES:
        raise ValueError("券面读取中断")
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("券面无法识别")
    return data
