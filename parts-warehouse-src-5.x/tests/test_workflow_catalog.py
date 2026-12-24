"""公开型号检索只模拟官方 CLI 回包，测试时不访问网络或真实工作台。"""
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from _helper import TempData
from warehouse import workflow_catalog as catalog


def _response(row, rc=0, **kwargs):
    data = dict(schema="domestic-live-quote-v1", mode="prices_only", currency="CNY",
                rows=[row], stopReason=None, ok=rc == 0)
    data.update(kwargs)
    return subprocess.CompletedProcess([], rc, json.dumps(data).encode())


def _studio(root):
    base = Path(root)
    for name in ["runtime/node.exe", "launcher.mjs", "cli.mjs", catalog.studio_install.CALL]:
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    return base


def test_model_lookup_is_explicit_reads_one_model_and_returns_no_price_or_account_fields():
    row = dict(model="A771MS107M1JLAS018", code="C19862644", brand="KEMET(基美)",
               package="SMD,D10xL12.2mm", status="prices_only", tiers=[dict(start=1, unitPrice=13.08)])
    with TempData() as d, patch.object(catalog, "_NEXT_SEARCH", 0), \
            patch.object(subprocess, "run", return_value=_response(row)) as run:
        base = _studio(d)
        got, warning = catalog.lookup("  a771ms107m1jlas018  ", base=base)
        assert not warning and got == [dict(code="C19862644", model=row["model"], brand=row["brand"],
                                            package=row["package"], source="立创商城型号检索")]
        assert run.call_count == 1
        assert run.call_args.args[0] == [
            str(base / "runtime/node.exe"), str(base / "cli.mjs"), "quote", "--model",
            "a771ms107m1jlas018", "--prices-only", "--json"]
        assert not run.call_args.kwargs.get("shell") and run.call_args.kwargs["cwd"] == base


def test_model_lookup_conflict_keeps_distinct_makers_dedupes_and_checks_exact_suffix():
    model = "SN74LVC1G17DBVR"
    a = dict(code="C7836", brand="TI", package="SOT-23-5")
    b = dict(a, code="C19829662", brand="TECH PUBLIC")
    row = dict(model=model, status="conflict", candidates=[
        a, b, dict(a, code="c7836"), dict(a, code="C10000", model=model+"A"),
        dict(a, code="C20000", model=None), dict(a, code="X1234"),
        dict(a, code="C30000"), dict(b, code="C30000"), {}, None])
    with TempData() as d, patch.object(catalog, "_NEXT_SEARCH", 0), \
            patch.object(subprocess, "run", return_value=_response(row, rc=2)):
        got, warning = catalog.lookup(model, base=_studio(d))
        assert "品牌" in warning and [(p["code"], p["brand"]) for p in got] == [
            ("C7836", "TI"), ("C19829662", "TECH PUBLIC")]
        assert all(p["model"] == model for p in got)


def test_model_lookup_distinguishes_no_match_from_bad_data_failure_and_timeout():
    model = "X069-9616TSWIG02-H14"
    row = dict(model=model, status="prices_only", code="C18723014")
    replies = [
        _response(dict(model=model, status="not_found"), 2),
        _response(dict(row, status="search_error"), 2),
        _response(dict(row, model=model+"A")),
        _response(row, schema="other"), _response(row, rows=[row, row]), _response(row, rc=1),
        subprocess.CompletedProcess([], 0, b"broken"),
        subprocess.TimeoutExpired("quote", timeout=25)]
    with TempData() as d, patch.object(catalog, "_NEXT_SEARCH", 0), \
            patch.object(catalog.time, "sleep"), patch.object(subprocess, "run", side_effect=replies) as run:
        base = _studio(d)
        results = [catalog.lookup(model, base=base) for _ in replies]
        assert all(not got and warning for got, warning in results)
        assert "未精确命中" in results[0][1] and "超时" in results[-1][1]
        assert all("未精确命中" not in warn for _, warn in results[1:])
        assert run.call_count == len(replies)


def test_model_lookup_keeps_official_cooldown_and_never_retries_blocked_results():
    row = dict(model="DRV8323SRTAR", code="C701784", status="prices_only")
    stop = _response(row, stopReason="限流", retryAt="2026-01-01T00:05:00.000Z")
    with TempData() as d, patch.object(catalog, "_NEXT_SEARCH", 0), \
            patch.object(catalog.time, "time", return_value=1767225600), \
            patch.object(catalog.time, "monotonic", return_value=1000), \
            patch.object(catalog.time, "sleep") as sleep, \
            patch.object(subprocess, "run", side_effect=[_response(row), stop]) as run:
        base = _studio(d)
        assert catalog.lookup(row["model"], base=base)[0]
        for _ in range(2):
            got, warning = catalog.lookup(row["model"], base=base)
            assert not got and "暂停" in warning and "300" in warning
        sleep.assert_called_once_with(5)
        assert run.call_count == 2


def test_model_lookup_does_not_fallback_when_home_missing_or_query_invalid():
    with TempData() as d, patch.object(catalog.studio_install, "installed") as installed, \
            patch.object(subprocess, "run") as run:
        for invalid in (None, "", "    ", "--file", "a\nb", "C:\\private.xlsx", "x"*129, ["IC"]):
            got, warning = catalog.lookup(invalid, base=d)
            assert not got and "完整" in warning
        assert catalog.lookup("DRV8323SRTAR")[1]
        assert catalog.lookup("DRV8323SRTAR", base=d)[1]
        installed.assert_not_called()
        run.assert_not_called()
