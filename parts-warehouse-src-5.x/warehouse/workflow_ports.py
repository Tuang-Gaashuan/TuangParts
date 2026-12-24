"""工作流与宿主（TuangParts）/ 目录源（PartsStudio）之间的显式接口契约与适配器。

边界约定：
- CatalogProvider：商品目录、实时报价与多批暂存能力，可独立替换 PartsStudio 或其他数据源；
- TuangPartsHost：仓库清单、券快照、分类匹配、独立待收货单存储（.market/workflow_orders.json）与库存入库桥；
- SCHEMA_VERSION：对外 JSON 协议版本，便于前端与工作流独立演进。
"""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
import json
from pathlib import Path
import threading
import time
from typing import Protocol, runtime_checkable

from warehouse import brands, category_match, deals, estimate, priced_batch, studio, studio_install, tables, transaction, workspace, workflow_quotes
from warehouse.inventory import Op

SCHEMA_VERSION = "workflow.v1"
ORDERS_FILE = Path(transaction.WORKFLOW_ORDERS).name
_SEARCH_LOCK = threading.Lock()
_SEARCH_CACHE = OrderedDict()
_SEARCH_TTL = 180
_SEARCH_LIMIT = 256


def order_state(data: dict, *, legacy=False) -> dict:
    """旧版只读兼容。拒绝把坏文件或未来版本当作空仓库覆盖。"""
    if not isinstance(data, dict):
        raise ValueError("待收货单文件格式有误，已保留原文件")
    if legacy:
        orders = data.get("workflow_orders", [])
        requests = data.get("workflow_received_requests", {})
    else:
        if data.get("schema") != SCHEMA_VERSION:
            raise ValueError("不支持此待收货单版本，请检查软件版本或恢复备份")
        orders = data.get("orders")
        requests = data.get("received_requests")
    if not isinstance(orders, list) or not isinstance(requests, dict):
        raise ValueError("待收货单或收货凭证不完整，已保留原文件")
    seen = set()
    for order in orders:
        oid = order.get("id") if isinstance(order, dict) else None
        if not isinstance(oid, str) or not oid or oid in seen:
            raise ValueError("待收货单编号缺失或重复，请核对备份")
        seen.add(oid)
        items = order.get("items")
        if not isinstance(items, list) or not items:
            raise ValueError("待收货单明细缺失，请核对备份")
        ids = set()
        for item in items:
            iid = item.get("id") if isinstance(item, dict) else None
            if not isinstance(iid, str) or not iid or iid in ids:
                raise ValueError("待收货单明细编号缺失或重复，请核对备份")
            ids.add(iid)
            planned, received = item.get("planned"), item.get("received", 0)
            if type(planned) is not int or planned < 1 or type(received) is not int or received < 0:
                raise ValueError("待收货单数量无效，请核对备份")
    return {"orders": orders, "received_requests": requests}


def decode_orders(raw: bytes) -> dict:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except ValueError as exc:
        raise ValueError("无法读取待收货单，请检查文件或恢复备份。原文件已保留") from exc
    return order_state(data)


def _order_bytes(state: dict) -> bytes:
    payload = {"schema": SCHEMA_VERSION, **state}
    order_state(payload)
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


@runtime_checkable
class CatalogProvider(Protocol):
    """可插拔的商品目录与配单工作台接口。"""

    def identity(self) -> str: ...
    def capabilities(self) -> dict: ...
    def details(self, codes: list[str]) -> dict[str, dict]: ...
    def bom_prices(self, rows: list[dict], parts: dict[str, dict]) -> dict[str, dict]: ...
    def search(self, query: str, filters: dict, limit: int = 20) -> list[dict]: ...
    def live_quotes(self, items: list[dict]) -> tuple[dict[str, dict], str]: ...
    def stage_batches(self, payload: dict) -> dict: ...


class PartsStudioProvider:
    """PartsStudio 本机 CLI 适配器。升级 PartsStudio 时通常只需修改本类。"""

    def __init__(self, base: str | Path):
        self.base = Path(base)
        # 仅复用有明确安装来源的公开目录检索，不缓存购物清单、资格或成交金额。
        self.catalog_key = self.identity() if studio_install.valid(self.base) else ""
        self.search_error = ""

    def identity(self) -> str:
        return studio.identity(self.base)

    def capabilities(self) -> dict:
        try:
            cap = studio.call(self.base, "get_capabilities")
            return {
                "provider": "partsstudio",
                "connected": True,
                "identity": self.identity(),
                "liveQuote": bool(cap.get("livePrices") or cap.get("liveQuote")),
                "multiBatchStage": bool(cap.get("proposals", True)),
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "provider": "partsstudio",
                "connected": False,
                "identity": "",
                "liveQuote": False,
                "multiBatchStage": False,
                "error": str(exc)[:160],
            }

    def details(self, codes: list[str]) -> dict[str, dict]:
        if not codes:
            return {}
        return studio._details(self.base, codes)

    def bom_prices(self, rows: list[dict], parts: dict[str, dict]) -> dict[str, dict]:
        if not rows:
            return parts
        result = dict(parts)
        for i in range(0, len(rows), 100):
            batch = rows[i:i+100]
            subset = {r["code"]: parts[r["code"]] for r in batch if r["code"] in parts}
            try:
                result.update(estimate.bom_prices(self.base, batch, subset))
            except (ValueError, OSError, KeyError, TypeError):
                # 品牌库详情价与 BOM 折后价可能不同，估算失败时不能退回原价凑券。
                for code, part in subset.items():
                    if (part.get("dataSource") or {}).get("kind") == "brand":
                        result[code] = dict(part, bomProblem="工作台未返回本档 BOM 报价，可联网核实")
        return result

    def search(self, query: str, filters: dict, limit: int = 20) -> list[dict]:
        # 工作台把未设置的检索条件表示为 null。仅查型号时传 {} 会被新版接口拒绝。
        filters = dict.fromkeys("category brandIds packages values tolerancePct minVoltage inStock excludeCodes".split()) | filters
        key = (self.catalog_key, query.strip(), json.dumps(filters, sort_keys=True), limit)
        if self.catalog_key:
            with _SEARCH_LOCK:
                item = _SEARCH_CACHE.get(key)
                if item and 0 <= time.monotonic() - item[0] < _SEARCH_TTL:
                    _SEARCH_CACHE.move_to_end(key)
                    return deepcopy(item[1])
        try:
            res = studio.call(self.base, "search_components", query=query, filters=filters, cursor=None, limit=limit)
            if not isinstance(res.get("parts"), list):
                raise ValueError("工作台未返回目录检索结果")
            codes = list(dict.fromkeys(str(p["code"]).strip().upper()
                                       for p in res["parts"] if isinstance(p, dict) and p.get("code")))
            det = self.details(codes) if codes else {}
        except (ValueError, OSError, KeyError, TypeError):
            self.search_error = "部分本地候选检索失败，可稍后重新分析"
            return []
        rows = [det[c] for c in codes if c in det]
        if self.catalog_key and len(rows) == len(codes):
            with _SEARCH_LOCK:
                _SEARCH_CACHE[key] = (time.monotonic(), deepcopy(rows))
                _SEARCH_CACHE.move_to_end(key)
                while len(_SEARCH_CACHE) > _SEARCH_LIMIT:
                    _SEARCH_CACHE.popitem(last=False)
        return rows

    def live_quotes(self, items: list[dict]) -> tuple[dict[str, dict], str]:
        results: dict[str, dict] = {}
        warnings: list[str] = []
        size = workflow_quotes.BATCH
        for i in range(0, len(items), size):
            batch = items[i:i + size]
            requested = {item["code"] for item in batch}
            try:
                res = studio.call(self.base, "get_live_component_quotes", items=batch)
                if res.get("currency", "CNY") != "CNY" or res.get("mode", "verified_quantity") != "verified_quantity":
                    raise ValueError("工作台未返回可核对实购量的人民币报价")
                seen = set()
                for row in res.get("rows") or []:
                    if not isinstance(row, dict):
                        continue
                    code = str(row.get("code") or "").strip().upper()
                    if code not in requested:
                        continue
                    if code in seen:
                        results.pop(code, None)
                        continue
                    seen.add(code)
                    results[code] = dict(row, code=code)
                if res.get("stopReason"):
                    warnings.append(f"实时报价提前停止：{res['stopReason']}")
                    break
                if not requested.issubset(results):
                    warnings.append("本批报价返回不完整或有重复编码，已保留可核对的结果")
                    break
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"第 {i // size + 1} 批实时报价失败：{str(exc)[:100]}")
                break
        return results, "；".join(warnings)

    def stage_batches(self, payload: dict) -> dict:
        return studio.stage_batches(self.base, payload)


class TuangPartsHost:
    """TuangParts 宿主适配器：隔离上游 workspace.json，独立保存待收货单。"""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def cache_dir(self) -> Path:
        return self.root / ".market"

    def export_root(self) -> Path:
        return self.root / "采购清单"

    def orders_path(self) -> Path:
        path = self.root / transaction.WORKFLOW_ORDERS
        if path.resolve() != path or path.is_symlink():
            raise ValueError("待收货单必须保存在本仓库内，请核对文件路径")
        return path

    def read_cart(self, version) -> list[dict]:
        return priced_batch._cart(self.root, version)

    @staticmethod
    def read_bom(raw: bytes, filename: str) -> dict:
        """与核料出库共用选表、位号、采购追溯与不贴装规则。"""
        from warehouse import bom_import, parse
        info = {}
        try:
            rows = parse._read_excel_rows(raw, filename, bom_info=info)
        except UnicodeDecodeError as exc:
            raise ValueError("无法识别 CSV/TSV 编码，请另存为 UTF-8") from exc
        board = bom_import.parse(rows, info.get("sheet", ""), for_pricing=True)
        if not board or not board["items"]:
            raise ValueError("BOM 中未解析到有效物料行，请确认包含立创编码或型号，以及数量或位号")
        return board

    def read_coupons(self) -> tuple[list[dict], bool]:
        snap = deals.snapshot(self.root)
        if snap.get("stale"):
            return [], True
        coupons = deals.context(snap, deals.prefs(self.root), [])
        return coupons, False

    def load_orders(self) -> dict:
        path = self.orders_path()
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            # 只有第一次写操作才迁移。新文件即使为空也优先，防止已移除旧单重现。
            return order_state(workspace.read(self.root), legacy=True)
        except OSError as exc:
            raise ValueError("暂时无法读取待收货单，请检查文件后重试") from exc
        return decode_orders(raw)

    def save_orders(self, state: dict) -> None:
        transaction.replace(self.orders_path(), _order_bytes(state))

    def adjust_receipt(self, op: Op, receipt: dict, direction: int) -> None:
        """账本撤回或取消撤回时只改对应实收量。已移除的单据不重建。"""
        state = self.load_orders()
        order = next((o for o in state["orders"] if o["id"] == receipt["orderId"]), None)
        if not order:
            return
        items = {item["id"]: item for item in order["items"]}
        for iid, qty in receipt["quantities"].items():
            item = items.get(iid)
            if not item or type(qty) is not int or qty < 1 or item.get("received", 0) + direction * qty < 0:
                raise ValueError("待收货单的实收记录已变化，请核对后再撤回")
            item["received"] = item.get("received", 0) + direction * qty
        op.files[self.orders_path()] = _order_bytes(state)
        op.flags["workflowReceipt"] = receipt

    def enrich_categories(self, items: list[dict]) -> None:
        category_match.enrich(items, self.root)

    def normalize_sub(self, sub: str) -> str:
        sub = str(sub or "").strip()
        return sub if tables.exists_sub(sub) else tables.UNCAT

    def commit_receipt(self, reason: str, lines: list[dict], meta: dict, *, state: dict) -> dict:
        op = Op(self.root, "入库", reason, "workflow")
        for line in lines:
            sub = self.normalize_sub(line.get("sub") or "")
            op.add(sub, {
                "name": line["name"],
                "qty": line["qty"],
                "brand": line.get("brand") or "",
                "package": line.get("package") or "",
                "location": line.get("location") or "",
                "spec": line.get("spec") or "",
                "note": line.get("note") or "",
            })
        op.flags.update(meta)
        # 收货凭证、订单数量、库存和账本必须共用同一恢复日志。
        op.files[self.orders_path()] = _order_bytes(state)
        record = op.commit()
        brands.invalidate(str(self.root))
        return record
