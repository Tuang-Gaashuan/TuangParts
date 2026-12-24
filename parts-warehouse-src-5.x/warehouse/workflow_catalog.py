"""显式按完整型号查立创商品编码。只查公开商品资料，实购核价由 workflow_quotes 负责。"""
from datetime import datetime
import json
import math
import os
from pathlib import PureWindowsPath
import subprocess
import threading
import time

from warehouse import checkout, studio_install

_LOCK = threading.Lock()
_NEXT_SEARCH = 0.0
_SOURCE = "立创商城型号检索"
_FAILED = "型号查询未返回可核对的商品资料，请稍后重试或手动输入 C 编码"
_STOPPED = "商城已暂停型号查询，请稍后再试"


def _home(base):
    if base is None:
        base = os.environ.get("PARTS_STUDIO_HOME")
    if base is None:
        base = next((p for p in studio_install.installed() if studio_install.valid(p)), None)
    if base:
        home = studio_install.checked(base)
        if (home / "cli.mjs").is_file():
            return home
    raise ValueError("当前 PartsStudio 不支持按型号联网查询，请更新软件或手动输入 C 编码")


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _parse(data, model):
    rows = data.get("rows")
    if (data.get("schema") != "domestic-live-quote-v1" or data.get("mode") != "prices_only"
            or data.get("currency") != "CNY" or not isinstance(rows, list) or len(rows) != 1
            or not isinstance(rows[0], dict)):
        return [], _FAILED
    row = rows[0]
    status = row.get("status")
    if _text(row.get("model")).upper() != model.upper():
        return [], _FAILED
    if status == "not_found":
        return [], "本次未精确命中该型号，请核对后缀或手动输入 C 编码"
    # CLI 对同型号多商品返回退出码 2，候选的共同型号只标在父行。
    if status == "conflict":
        candidates = row.get("candidates")
        if not isinstance(candidates, list):
            return [], _FAILED
    elif status in ("prices_only", "no_price"):
        candidates = [row]
    else:
        return [], _FAILED
    found = {}
    conflicts = set()
    for item in candidates:
        if not isinstance(item, dict) or item.get("error"):
            continue
        code = _text(item.get("code")).upper()
        mpn = _text(item.get("model", row["model"]))
        if not checkout.CODE.fullmatch(code) or mpn.upper() != model.upper():
            continue
        candidate = dict(code=code, model=mpn, brand=_text(item.get("brand")),
                         package=_text(item.get("package")), source=_SOURCE)
        if code in found and found[code] != candidate:
            conflicts.add(code)
        found[code] = candidate
    result = [item for code, item in found.items() if code not in conflicts]
    if not result:
        return [], _FAILED
    if status == "conflict" or conflicts:
        return result, "同型号可能对应多个商品，请逐项核对品牌、封装和 C 编码"
    return result, ""


def _retry_seconds(data):
    try:
        until = datetime.fromisoformat(str(data.get("retryAt")).replace("Z", "+00:00"))
        return max(120, math.ceil(until.timestamp() - time.time()))
    except (ValueError, OverflowError, OSError):
        return 120


def lookup(model: str, *, base=None) -> tuple[list[dict], str]:
    """一次只发送一个完整型号，不接受额外 CLI 选项、工程路径或账号参数。"""
    global _NEXT_SEARCH
    if (not isinstance(model, str) or not model.isprintable() or not 1 <= len(model.strip()) <= 128
            or model.strip().startswith(("-", "/", ".")) or "\\" in model or "://" in model
            or PureWindowsPath(model.strip()).drive):
        return [], "请输入一个完整的器件型号（最多 128 个字符）"
    model = model.strip()
    try:
        home = _home(base)
    except (ValueError, OSError) as exc:
        return [], str(exc) if isinstance(exc, ValueError) else "无法读取 PartsStudio 安装目录"
    # 每次命令均为独立进程，因此在宿主内延续公开检索的 5 秒间隔和停查时间。
    with _LOCK:
        delay = _NEXT_SEARCH - time.monotonic()
        if delay > 5:
            return [], f"{_STOPPED}（约 {math.ceil(delay)} 秒后）"
        if delay > 0:
            time.sleep(delay)
        _NEXT_SEARCH = time.monotonic() + 5
        try:
            result = subprocess.run(
                [str(home / "runtime/node.exe"), str(home / "cli.mjs"), "quote", "--model", model,
                 "--prices-only", "--json"], cwd=home, timeout=25, capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = json.loads(result.stdout)
        except subprocess.TimeoutExpired:
            return [], "型号查询超时，请稍后重试"
        except (OSError, ValueError, RecursionError):
            return [], _FAILED
        if not isinstance(data, dict):
            return [], _FAILED
        rows = data.get("rows")
        blocked = isinstance(rows, list) and any(
            isinstance(r, dict) and r.get("status") in ("blocked", "skipped") for r in rows)
        if data.get("stopReason") or blocked:
            delay = _retry_seconds(data)
            _NEXT_SEARCH = time.monotonic() + delay
            return [], f"{_STOPPED}（约 {delay} 秒后）"
        if result.returncode not in (0, 2):
            return [], _FAILED
        return _parse(data, model)
