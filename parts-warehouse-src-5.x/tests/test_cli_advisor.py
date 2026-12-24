"""CLI 结构化复核引擎测试：CLI 发现、Schema 校验、本地编码核验、防幻觉拦截与 HTTP 端点。"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from _helper import ROOT
from server import create_app
from warehouse import cli_advisor as adv, llm, priced_batch, studio, workflow_quotes, workspace


def _sample_advice(**override):
    base = {
        "summary": "发现 1 项整盘 MOS 需找散买替代，1 张券有 9 折掉券风险。",
        "blockerFixes": [
            {
                "fromCode": "C77239", "fromModel": "CSD18563Q5A", "issueKind": "reel_moq",
                "action": "replace", "suggestedCode": "C123456", "suggestedModel": "TESTMOS-60V",
                "suggestedBrand": "HXY", "reason": "同封装 60V 散买", "risk": "medium", "caution": "核对 Rds(on)",
            },
            {
                "fromCode": "C840100", "fromModel": "CSD18543Q3A", "issueKind": "reel_moq",
                "action": "replace", "suggestedCode": "C654321", "suggestedModel": "REALMOS-60V",
                "suggestedBrand": "BrandX", "reason": "误配测试", "risk": "high", "caution": "人工复核",
            },
            {
                "fromCode": "C19268036", "fromModel": "MR30PW", "issueKind": "unverified",
                "action": "external_buy", "suggestedCode": "C777777", "suggestedModel": "MR30PW",
                "suggestedBrand": "AMASS", "reason": "未收录待联网核实", "risk": "low", "caution": "确认正反插",
            },
            {
                "fromCode": "", "fromModel": "A771MS107M1JLAS018", "issueKind": "no_code",
                "action": "lookup_code", "suggestedCode": "", "suggestedModel": "A771MS107M1JLAS018",
                "suggestedBrand": "KEMET", "reason": "缺立创编码", "risk": "medium", "caution": "核对尺寸",
            },
        ],
        "couponActions": [
            {"couponId": "67678", "brand": "HKT(合科泰)", "action": "check_discount90", "reason": "9折易跌破门槛"},
            {"couponId": "67206", "brand": "XUNPU(讯普)", "action": "exclude_topup", "reason": "多买50件仅省0.38元"},
        ],
        "nextSteps": ["核实 C777777 实价", "导入立创后用采购表复核 9 折"],
    }
    base.update(override)
    return base


def test_detect_clis_and_schema_validation():
    with patch("shutil.which", side_effect=lambda name: f"C:/bin/{name}" if name in ("codex.cmd", "claude.cmd", "opencode.cmd") else None):
        clis = {c["id"]: c for c in adv.detect_clis({"ai": {"api_key": "sk-test", "base_url": "https://example.com/v1", "model": "demo-m"}})}
    assert len(clis) == 5
    assert clis["claude"]["available"] and clis["claude"]["supportsSchema"] and clis["claude"]["kind"] == "cli"
    assert clis["codex"]["available"] and clis["codex"]["supportsSchema"]
    assert clis["opencode"]["available"] and not clis["opencode"]["supportsSchema"]
    assert not clis["gemini"]["available"]
    assert clis["builtin_api"]["available"] and clis["builtin_api"]["kind"] == "api"
    assert clis["builtin_api"]["defaultModel"] == "demo-m"

    with patch("shutil.which", return_value=None):
        unconf = {c["id"]: c for c in adv.detect_clis({})}
    assert not unconf["builtin_api"]["available"]

    clean = adv._validate_advice(_sample_advice(couponActions=[
        {"couponId": "67678", "brand": "HKT(合科泰)", "action": "check_wallet", "reason": "公开券未确认已领"},
    ]))
    assert len(clean["blockerFixes"]) == 4 and clean["couponActions"][0]["action"] == "check_wallet"
    assert adv._extract_json("```json\n" + json.dumps({"summary": "ok"}) + "\n```")["summary"] == "ok"

    for bad in ("not json", "", '{"summary": ""}'):
        try:
            obj = adv._extract_json(bad)
            adv._validate_advice(obj)
            raise AssertionError(f"Expected error for {bad!r}")
        except ValueError:
            pass

    # Invalid suggestedCode format gets cleared rather than kept
    fixed = adv._validate_advice(_sample_advice(blockerFixes=[{
        "fromCode": "C1", "fromModel": "M1", "issueKind": "other", "action": "replace",
        "suggestedCode": "BADCODE", "suggestedModel": "M2", "suggestedBrand": "B",
        "reason": "r", "risk": "low", "caution": "c",
    }]))
    assert fixed["blockerFixes"][0]["suggestedCode"] == ""


def test_resolve_exec_prefix_unwraps_windows_shims():
    with TemporaryDirectory() as d:
        dp = Path(d)
        exe = dp / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        cmd_exe = dp / "claude.cmd"
        cmd_exe.write_text('"%dp0%\\node_modules\\@anthropic-ai\\claude-code\\bin\\claude.exe" %*\n', encoding="utf-8")

        js = dp / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        js.parent.mkdir(parents=True)
        js.write_text("", encoding="utf-8")
        node_exe = dp / "node.exe"
        node_exe.write_bytes(b"")
        cmd_js = dp / "codex.cmd"
        cmd_js.write_text('"%_prog%" "%dp0%\\node_modules\\@openai\\codex\\bin\\codex.js" %*\n', encoding="utf-8")

        with patch("warehouse.cli_advisor.os.name", "nt"):
            assert adv._resolve_exec_prefix(str(cmd_exe)) == [str(exe.resolve())]
            assert adv._resolve_exec_prefix(str(cmd_js)) == [str(node_exe), str(js.resolve())]
            assert adv._resolve_exec_prefix(str(dp / "missing.cmd")) == [str(dp / "missing.cmd")]


def test_verify_advice_checks_catalog_cache_mismatch_and_unverified():
    with TemporaryDirectory() as d:
        root = Path(d)
        cart = [
            {"code": "C77239", "name": "CSD18563Q5A", "qty": 24},
            {"code": "C840100", "name": "CSD18543Q3A", "qty": 2},
            {"code": "C19268036", "name": "MR30PW", "qty": 4},
            {"code": "", "name": "A771MS107M1JLAS018", "qty": 8},
        ]
        # C123456 in 24h cache (valid, matching model)
        # C654321 in 24h cache (WRONG model -> must be blocked!)
        cached = {
            "C123456": {
                "code": "C123456", "model": "TESTMOS-60V-HXY", "brand": "HXY", "package": "DFN5x6",
                "currency": "CNY", "status": "quoted", "pricingBasis": "minimum",
                "requestedQuantity": 24, "actualQuantity": 25, "minimumQuantity": 5, "quantityMultiple": 5,
                "stock": 500, "unitPrice": 1.2, "estimatedUnitPrice": 1.2,
                "amountCents": 3000, "estimatedAmountCents": 3000,
                "discountConditions": {"plus": False, "student": False, "promotion": False},
            },
            "C654321": {
                "code": "C654321", "model": "TOTALLY-DIFFERENT-IC", "brand": "Other", "package": "SOIC-8",
                "currency": "CNY", "status": "quoted", "pricingBasis": "minimum",
                "requestedQuantity": 2, "actualQuantity": 2, "minimumQuantity": 1, "quantityMultiple": 1,
                "stock": 100, "unitPrice": 2.0, "estimatedUnitPrice": 2.0,
                "amountCents": 400, "estimatedAmountCents": 400,
                "discountConditions": {"plus": False, "student": False, "promotion": False},
            },
        }
        now = time.time()
        workflow_quotes._write("mock-studio", root / ".market", cached, now)
        wf_payload = {
            "plans": {
                "balanced": {
                    "topups": [{"couponId": "67206"}],
                    "batches": [{"coupons": [{"id": "67678", "discountRisk10": True}]}],
                }
            }
        }
        with patch.object(studio, "identity", return_value="mock-studio"), \
                patch.object(studio, "call", return_value={"parts": []}):
            res = adv._verify_advice(root, root, cart, wf_payload, _sample_advice())

        by_from = {f["fromModel"]: f for f in res["blockerFixes"]}
        ok_fix = by_from["CSD18563Q5A"]
        assert ok_fix["cartLine"] == 1 and ok_fix["fromQty"] == 24
        assert ok_fix["verification"]["status"] == "verified_cache"
        assert ok_fix["verification"]["canApply"] is True
        assert ok_fix["verification"]["actualQty"] == 25 and ok_fix["verification"]["amountCents"] == 3000

        bad_fix = by_from["CSD18543Q3A"]
        assert bad_fix["verification"]["status"] == "model_mismatch"
        assert bad_fix["verification"]["canApply"] is False

        unk_fix = by_from["MR30PW"]
        assert unk_fix["verification"]["status"] == "unverified_code"
        assert unk_fix["verification"]["canLiveVerify"] is True and unk_fix["verification"]["canApply"] is False

        no_code = by_from["A771MS107M1JLAS018"]
        assert no_code["verification"]["status"] == "no_code" and no_code["verification"]["canApply"] is False

        c_by_id = {c["couponId"]: c for c in res["couponActions"]}
        assert c_by_id["67678"]["isDiscountRisk10"] is True
        assert c_by_id["67206"]["canExcludeTopup"] is True


def test_cli_advisor_http_endpoints_and_mock_runners():
    def fake_run(cmd, **kw):
        exe = os.path.basename(cmd[0]).lower()
        if "codex" in exe:
            out_idx = cmd.index("-o") + 1
            Path(cmd[out_idx]).write_text(json.dumps(_sample_advice(), ensure_ascii=False), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        if "claude" in exe:
            out = json.dumps({"structured_output": _sample_advice()}, ensure_ascii=False).encode("utf-8")
            return subprocess.CompletedProcess(cmd, 0, out, b"")
        if "gemini" in exe:
            out = json.dumps({"response": json.dumps(_sample_advice(), ensure_ascii=False)}, ensure_ascii=False).encode("utf-8")
            return subprocess.CompletedProcess(cmd, 0, out, b"")
        if "opencode" in exe:
            ev = json.dumps({"type": "text", "part": {"text": json.dumps(_sample_advice(), ensure_ascii=False)}}, ensure_ascii=False)
            return subprocess.CompletedProcess(cmd, 0, (ev + "\n").encode("utf-8"), b"")
        raise AssertionError(cmd)

    with TemporaryDirectory() as d, patch.dict(os.environ, {"TUANGPARTS_DATA_DIR": d}):
        workspace.save(d, {"cart": [{"code": "C77239", "name": "CSD18563Q5A", "qty": 24}], "cart_version": 3})
        app = create_app(Path(d), Path(ROOT) / "web").test_client()
        with patch("shutil.which", side_effect=lambda name: f"C:/bin/{name}" if name.endswith(".cmd") else None), \
                patch("subprocess.run", side_effect=fake_run), \
                patch("warehouse.cli_advisor.llm.ai_config", return_value={"api_key": "k", "base_url": "https://x/v1", "model": "m"}), \
                patch("warehouse.cli_advisor.llm.Client.chat", return_value=json.dumps(_sample_advice(), ensure_ascii=False)), \
                patch.object(studio, "home", return_value=Path(d)), \
                patch.object(studio, "identity", return_value="mock-studio"), \
                patch.object(studio, "call", return_value={"parts": []}):
            clis = app.get("/api/workflow/clis").get_json()
            assert clis["ok"] and len(clis["clis"]) == 5
            # Empty cli auto-selects first available engine (claude, NOT hardcoded codex)
            auto_r = app.post("/api/workflow/cli-review", json={"cli": "", "focus": "auto"}).get_json()
            assert auto_r["ok"] and auto_r["review"]["cli"] == "claude"
            for cid in ("claude", "codex", "gemini", "opencode", "builtin_api"):
                r = app.post("/api/workflow/cli-review", json={"cli": cid, "focus": "MOS"}).get_json()
                assert r["ok"], (cid, r)
                assert r["review"]["cli"] == cid and r["review"]["cartVersion"] == 3
                assert len(r["review"]["blockerFixes"]) == 4
            # OpenCode provider/model#variant format must be accepted
            r_var = app.post("/api/workflow/cli-review", json={"cli": "opencode", "model": "openai/gpt-5#high"}).get_json()
            assert r_var["ok"] and r_var["review"]["model"] == "openai/gpt-5#high"
            assert not app.post("/api/workflow/cli-review", json={"cli": "unknown"}).get_json()["ok"]
            assert not app.post("/api/workflow/cli-review", json={"cli": "codex", "model": "bad model;rm"}).get_json()["ok"]
            assert not app.post("/api/workflow/cli-verify-code", json={"code": "INVALID", "qty": 1}).get_json()["ok"]


def test_gemini_skip_trust_opencode_flags_and_error_extraction():
    seen_cmds = {}

    def fake_run(cmd, **kw):
        exe = os.path.basename(cmd[0]).lower()
        seen_cmds[exe] = cmd
        if "gemini" in exe:
            out = json.dumps({"response": json.dumps(_sample_advice(), ensure_ascii=False)}, ensure_ascii=False).encode("utf-8")
            return subprocess.CompletedProcess(cmd, 0, out, b"")
        if "opencode" in exe:
            ev = json.dumps({"type": "text", "part": {"text": json.dumps(_sample_advice(), ensure_ascii=False)}}, ensure_ascii=False)
            return subprocess.CompletedProcess(cmd, 0, (ev + "\n").encode("utf-8"), b"")
        raise AssertionError(cmd)

    with patch("subprocess.run", side_effect=fake_run):
        adv._invoke_cli("gemini", "C:/bin/gemini.exe", "p")
        adv._invoke_cli("opencode", "C:/bin/opencode.exe", "p")
    assert "--skip-trust" in seen_cmds["gemini.exe"]
    assert "--approval-mode" in seen_cmds["gemini.exe"] and "plan" in seen_cmds["gemini.exe"]
    assert "--standalone" in seen_cmds["opencode.exe"]
    assert "--archived" in seen_cmds["opencode.exe"]

    # OpenCode stdout JSON error event (non-zero exit, empty stderr)
    oc_err_json = json.dumps({
        "type": "error",
        "error": {"type": "provider.no-route", "message": "Model unavailable: invalid/model"},
    })
    with patch("subprocess.run", return_value=subprocess.CompletedProcess(["opencode"], 1, oc_err_json.encode("utf-8"), b"")):
        try:
            adv._invoke_cli("opencode", "C:/bin/opencode.exe", "p")
            raise AssertionError("Expected ValueError for OpenCode error")
        except ValueError as exc:
            assert "Model unavailable: invalid/model" in str(exc)

    # _extract_opencode_json raises directly on type == "error"
    try:
        adv._extract_opencode_json(oc_err_json + "\n")
        raise AssertionError("Expected ValueError from _extract_opencode_json")
    except ValueError as exc:
        assert "Model unavailable: invalid/model" in str(exc)

    # Claude is_error=True
    claude_err = json.dumps({"is_error": True, "result": "credit balance too low"}).encode("utf-8")
    with patch("subprocess.run", return_value=subprocess.CompletedProcess(["claude"], 0, claude_err, b"")):
        try:
            adv._invoke_cli("claude", "C:/bin/claude.exe", "p")
            raise AssertionError("Expected ValueError for Claude is_error")
        except ValueError as exc:
            assert "credit balance too low" in str(exc)

    # Claude / Codex / Gemini non-zero exit with empty stderr falls back to stdout
    for cid in ("claude", "codex", "gemini"):
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([cid], 2, b"auth token expired", b"")):
            try:
                adv._invoke_cli(cid, f"C:/bin/{cid}.exe", "p")
                raise AssertionError(f"Expected ValueError for {cid}")
            except ValueError as exc:
                assert "auth token expired" in str(exc)


def test_verify_suggested_code_local_first_force_live_and_qty_zero():
    with TemporaryDirectory() as d, patch.dict(os.environ, {"TUANGPARTS_DATA_DIR": d}):
        root = Path(d)
        catalog_part = {
            "code": "C11001", "model": "LOCAL-PART-100", "brand": "FOJAN", "package": "0603",
            "minBuy": 5, "quantityMultiple": 5, "stock": 500,
            "tiers": [{"ladder": 1, "priceAfterDiscount": 0.1}],
        }
        live_part = {
            "code": "C11001", "model": "LOCAL-PART-100", "brand": "FOJAN", "package": "0603",
            "currency": "CNY", "status": "quoted", "pricingBasis": "minimum",
            "requestedQuantity": 12, "actualQuantity": 15, "minimumQuantity": 5, "quantityMultiple": 5,
            "stock": 300, "unitPrice": 0.2, "estimatedUnitPrice": 0.2,
            "amountCents": 300, "estimatedAmountCents": 300,
            "discountConditions": {"plus": False, "student": False, "promotion": False},
        }
        bom_qtys = []

        def fake_details(codes):
            return {"C11001": dict(catalog_part)} if "C11001" in codes else {}

        def fake_bom_prices(rows, parts):
            bom_qtys.extend((r["code"], r["qty"]) for r in rows)
            return parts

        def fake_fetch(provider, items, **kw):
            assert kw.get("force") is True
            return {"C11001": dict(live_part)}, ""

        app = create_app(root, Path(ROOT) / "web").test_client()
        with patch.object(studio, "home", return_value=root), \
                patch.object(studio, "identity", return_value="mock-studio"), \
                patch("warehouse.cli_advisor.PartsStudioProvider.details", side_effect=fake_details), \
                patch("warehouse.cli_advisor.PartsStudioProvider.bom_prices", side_effect=fake_bom_prices), \
                patch("warehouse.cli_advisor.workflow_quotes.fetch", side_effect=fake_fetch) as m_fetch:
            # 1) Default (forceLive=False) hits local catalog without calling live fetch
            r_local = app.post("/api/workflow/cli-verify-code", json={
                "code": "C11001", "qty": 12, "suggestedModel": "LOCAL-PART-100",
            }).get_json()
            assert r_local["ok"]
            assert r_local["verification"]["status"] == "verified_catalog"
            assert r_local["verification"]["canApply"] is True
            assert m_fetch.call_count == 0
            assert bom_qtys == [("C11001", 12)]

            # 2) Uncatalogued + forceLive=False returns unverified_code without calling live fetch
            r_miss = app.post("/api/workflow/cli-verify-code", json={
                "code": "C999999", "qty": 5, "suggestedModel": "MISSING",
            }).get_json()
            assert r_miss["ok"]
            assert r_miss["verification"]["status"] == "unverified_code"
            assert r_miss["verification"]["canLiveVerify"] is True
            assert r_miss["verification"]["canApply"] is False
            assert m_fetch.call_count == 0

            # 3) forceLive=True calls workflow_quotes.fetch even when local catalog exists
            r_live = app.post("/api/workflow/cli-verify-code", json={
                "code": "C11001", "qty": 12, "suggestedModel": "LOCAL-PART-100", "forceLive": True,
            }).get_json()
            assert r_live["ok"]
            assert r_live["verification"]["status"] == "verified_cache"
            assert r_live["verification"]["amountCents"] == 300
            assert m_fetch.call_count == 1

            # 4) qty=0 must be rejected instead of coerced to 1
            r_zero = app.post("/api/workflow/cli-verify-code", json={
                "code": "C11001", "qty": 0, "suggestedModel": "LOCAL-PART-100",
            }).get_json()
            assert not r_zero["ok"]


def test_verify_advice_real_qty_and_cache_not_found_fallback():
    with TemporaryDirectory() as d:
        root = Path(d)
        cart = [
            {"code": "C100", "name": "OLD-A", "qty": 10},
            {"code": "C200", "name": "OLD-B", "qty": 30},
        ]
        # Stale not_found cache entry should fall back to local catalog
        workflow_quotes._write("mock-studio", root / ".market", {
            "C55555": {
                "code": "C55555", "currency": "CNY", "status": "not_found",
            }
        }, time.time())
        cat_part = {
            "code": "C55555", "model": "GOOD-SUB-55", "brand": "HXY", "package": "SOP-8",
            "minBuy": 5, "quantityMultiple": 5, "stock": 200,
            "tiers": [{"ladder": 1, "priceAfterDiscount": 0.5}],
        }
        seen_bom_rows = []

        def fake_bom_prices(rows, parts):
            seen_bom_rows.extend(rows)
            return parts

        advice = _sample_advice(blockerFixes=[
            {
                "fromCode": "C100", "fromModel": "OLD-A", "issueKind": "reel_moq",
                "action": "replace", "suggestedCode": "C55555", "suggestedModel": "GOOD-SUB-55",
                "suggestedBrand": "HXY", "reason": "r1", "risk": "low", "caution": "",
            },
            {
                "fromCode": "C200", "fromModel": "OLD-B", "issueKind": "reel_moq",
                "action": "replace", "suggestedCode": "C55555", "suggestedModel": "GOOD-SUB-55",
                "suggestedBrand": "HXY", "reason": "r2", "risk": "low", "caution": "",
            },
        ])
        wf_payload = {"plans": {"balanced": {"topups": [], "batches": []}}}
        with patch.object(studio, "identity", return_value="mock-studio"), \
                patch("warehouse.cli_advisor.PartsStudioProvider.details", return_value={"C55555": cat_part}), \
                patch("warehouse.cli_advisor.PartsStudioProvider.bom_prices", side_effect=fake_bom_prices):
            res = adv._verify_advice(root, root, cart, wf_payload, advice)
        assert seen_bom_rows == [{"code": "C55555", "qty": 30}]
        assert all(f["verification"]["status"] == "verified_catalog" for f in res["blockerFixes"])
        assert all(f["verification"]["canApply"] is True for f in res["blockerFixes"])


def test_build_context_applied_coupon_stats_stale_and_warning():
    with TemporaryDirectory() as d:
        root = Path(d)
        wf_fake = {
            "staleCoupons": True,
            "liveWarning": "商城接口超时",
            "lookupCount": 2, "matchedCount": 2, "offlineCount": 2,
            "liveCount": 0, "cachedCount": 0, "uncataloguedCount": 0,
            "external": [], "alerts": [],
            "plans": {"balanced": {
                "lineCount": 1, "goodsCents": 1000, "discountCents": 200, "payCents": 800,
                "couponCount": 1, "batchCount": 1, "substitutions": [], "topups": [],
                "batches": [{"coupons": [{"id": "1", "brand": "FOJAN", "thresholdCents": 1000, "faceCents": 200, "marginCents": 0, "discountRisk10": False, "mark": "held"}]}],
            }},
        }
        with patch.object(studio, "identity", return_value="mock-studio"), \
                patch("warehouse.cli_advisor.bom_workflow._build_workflow_result", return_value=(wf_fake, None)), \
                patch("warehouse.cli_advisor.assistant_data.summary", return_value={"kinds": 1, "available": 1, "reserved": 0, "low": 0}):
            _, context, _ = adv._build_context(root, root, [{"code": "C1", "name": "R", "qty": 1}])
        assert "appliedCouponStats" in context and "walletStats" not in context
        assert context["appliedCouponStats"] == {"heldCount": 1, "publicTrialCount": 0}
        assert context["staleCoupons"] is True
        assert context["liveWarning"] == "商城接口超时"


def test_llm_non_2xx_extracts_json_error_message():
    cfg = {"api_key": "k", "base_url": "https://example.com/v1", "model": "m"}
    req = httpx.Request("POST", "https://example.com/v1/chat/completions")
    for status, body, expected in [
        (404, {"error": {"message": "model 'foo' not found"}}, "model 'foo' not found"),
        (401, {"error": "invalid api key"}, "invalid api key"),
        (429, {"message": "rate limit exceeded"}, "rate limit exceeded"),
    ]:
        resp = httpx.Response(status, json=body, request=req)
        with patch("warehouse.llm.httpx.post", return_value=resp):
            try:
                llm.Client(cfg).chat("hi")
                raise AssertionError(f"Expected RuntimeError for {status}")
            except RuntimeError as exc:
                assert f"HTTP {status}" in str(exc) and expected in str(exc)


def test_priced_batch_excluded_uses_error_code():
    with TemporaryDirectory() as d:
        root = Path(d)
        cart = [
            {"code": "C11001", "qty": 1},
            {"code": "C88001", "qty": 5},
        ]
        part_ok = {
            "code": "C11001", "model": "EX-1", "brand": "B", "package": "0603",
            "minBuy": 1, "quantityMultiple": 1, "stock": 100,
            "tiers": [{"ladder": 1, "priceAfterDiscount": 1.0}],
        }
        with patch.object(studio, "_details", return_value={"C11001": part_ok}):
            _, excluded, _ = priced_batch._check_groups(root, cart)
        assert len(excluded) == 1
        assert excluded[0]["errorCode"] == "uncatalogued"
        # _excluded_exportable checks errorCode, NOT Chinese error text
        assert priced_batch._excluded_exportable([{"code": "C88002", "qty": 3, "error": "任意本地化文案", "errorCode": "uncatalogued"}]) == [("C88002", 3)]
        assert priced_batch._excluded_exportable([{"code": "C88003", "qty": 3, "error": "未在已挂载商品库匹配"}]) == []
