"""购物车扩展的本机交换格式。固定下载文件，按整批校验，不访问浏览器配置。"""
import json
import os
from pathlib import Path
import time

from warehouse import checkout

CART_URL = "https://cart.szlcsc.com/cart/display.html"
MAX_BYTES = 64 * 1024
MAX_AGE = 10 * 60 * 1000
FIELDS = {"format", "source", "capturedAt", "selectedCount", "subtotalCents", "rows"}
ROW_FIELDS = {"code", "qty", "amountCents"}
INVALID = "无法识别购物车文件，请在立创购物车重新点击 TuangParts 扩展"


def _unique(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError(INVALID)
    return values


def parse(raw, *, now_ms=None):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError(INVALID)
    try:
        snapshot = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError(INVALID) from None
    if (not isinstance(snapshot, dict) or set(snapshot) != FIELDS
            or snapshot["format"] != "tuangparts-cart-v1" or snapshot["source"] != CART_URL
            or any(type(snapshot[k]) is not int for k in ("capturedAt", "selectedCount", "subtotalCents"))):
        raise ValueError(INVALID)
    age = (time.time_ns() // 1_000_000 if now_ms is None else now_ms) - snapshot["capturedAt"]
    if age < -5000 or age > MAX_AGE:
        raise ValueError("购物车数据超过 10 分钟或时钟异常，请在商城重新点击扩展")
    rows = snapshot["rows"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= checkout.LIMIT or len(rows) != snapshot["selectedCount"]:
        raise ValueError("已选商品种数不符，请分批勾选 1 至 100 种现货商品")
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != ROW_FIELDS
                or not isinstance(row["code"], str) or not checkout.CODE.fullmatch(row["code"])
                or type(row["qty"]) is not int or not 1 <= row["qty"] <= 10_000_000
                or type(row["amountCents"]) is not int or not 1 <= row["amountCents"] <= 1_000_000_000):
            raise ValueError(INVALID)
        if row["code"] in seen:
            raise ValueError(f'{row["code"]} 重复，请在商城只勾选其中一行')
        seen.add(row["code"])
    if sum(row["amountCents"] for row in rows) != snapshot["subtotalCents"]:
        raise ValueError("折后商品金额与结算栏不符，请等购物车算完折扣后重试")
    return snapshot


def _downloads():
    if os.name == "nt":
        import winreg
        try:
            key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                raw, _ = winreg.QueryValueEx(handle, "{374DE290-123F-4565-9164-39C4925E467B}")
            folder = Path(os.path.expandvars(raw))
            if folder.is_absolute():
                return folder
        except (OSError, TypeError):
            pass
    return Path.home() / "Downloads"


def latest():
    try:
        downloads = _downloads().resolve()
        path = downloads / "TuangParts" / "cart-v1.json"
        if not path.is_file():
            raise ValueError("未找到购物车文件。请在商城点击扩展，下载目录不同可点「选择文件」")
        if path.resolve() != path:
            raise ValueError("下载位置已重定向，请点「选择文件」打开购物车文件")
        with path.open("rb") as handle:
            return parse(handle.read(MAX_BYTES + 1))
    except (OSError, RuntimeError):
        raise ValueError("暂时无法读取购物车，请等待下载完成或点「选择文件」") from None
