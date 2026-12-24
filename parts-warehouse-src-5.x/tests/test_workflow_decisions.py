"""回归补码确认、阶梯核价、品牌消歧与显式凑单。只用临时数据。"""
from copy import deepcopy
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import json
import time

from _helper import TempData
from test_bom_workflow import _coupon
from test_workflow_coupons import audited, line
from test_workflow_coverage import quote
from warehouse import bom_workflow as wf, studio, workflow_catalog, workflow_matching as match
from warehouse import workflow_quotes as pricing
from warehouse.workflow_ports import PartsStudioProvider


def test_mpn_search_sends_complete_filter_envelope_and_does_not_cache_errors():
    with TempData() as root, patch.object(studio, "call", side_effect=[
        ValueError("暂不可用"), {"parts": []}
    ]) as rpc:
        provider = PartsStudioProvider(root)
        provider.catalog_key = str(root)
        provider.search("A771MS107M1JLAS018", {})
        assert provider.search_error
        provider.search("A771MS107M1JLAS018", {})
        provider.search("A771MS107M1JLAS018", {})
        assert rpc.call_count == 2
        assert rpc.call_args.kwargs["filters"] == dict.fromkeys(
            "category brandIds packages values tolerancePct minVoltage inStock excludeCodes".split())


def test_code_confirmation_binds_line_and_model_without_overwriting_an_existing_code():
    rows = [dict(code="", qty=4, name="DRV8323SRTAR"), dict(code="C1133", qty=3, name="DRV2")]
    original = deepcopy(rows)
    choice = dict(line=1, model="DRV8323SRTAR", code="c1234")
    selected, accepted, excluded = match.selections(rows, dict(
        codeChoices=json.dumps([choice]), excludeSubstitutions=["c1133", "C1133"]))
    assert rows == original and excluded == ["C1133"]
    assert accepted == [dict(choice, code="C1234")]
    assert selected[0] == dict(rows[0], code="C1234", confirmedModel=choice["model"])
    assert "DRV1" in match.check_model(selected[0], quote("C1234"))
    for bad in ([dict(choice, line=0)], [dict(choice, line=True)], [choice, choice],
                [dict(choice, model="DRV3")], [dict(choice, line=2, model="DRV2")],
                [dict(choice, line=3)], [dict(choice, code="12")], "object"):
        with TestCase().assertRaises(ValueError):
            match.selections(rows, {"codeChoices": bad})
    with TestCase().assertRaises(ValueError):
        match.selections([dict(rows[0], confirmedModel="DRV3")], {"codeChoices": [choice]})
    merged, _ = wf._merge_cart([selected[0], dict(code="C1234", name="DRV8323RS", qty=1)])
    assert "DRV8323RS" in match.check_model(merged[0], dict(model="DRV8323SRTAR"))


def test_multiple_same_model_matches_return_only_exact_rechecked_codes_and_scoped_fields():
    entries = [quote("C1200", brand="Brand A", detail={"url": "extra"}, extraField="not for UI"),
               quote("C1201", brand="Brand B"), quote("C1202", model="DRV11")]
    hits = [dict(code=x["code"], model="DRV1") for x in entries]
    with TempData() as root, patch.object(studio, "identity", return_value="test-studio"), \
            patch.object(studio, "search", return_value=[]), \
            patch.object(workflow_catalog, "lookup", return_value=(hits, "多个商品")), \
            patch.object(PartsStudioProvider, "live_quotes", return_value=({p["code"]:p for p in entries}, "")) as rpc:
        provider = PartsStudioProvider(root)
        payload = dict(quoteSource=pricing.source_key(root, provider.identity()), model="DRV1", qty=4)
        with TestCase().assertRaises(ValueError):
            match.lookup(root, provider, dict(payload, quoteSource="other"))
        found = match.lookup(root, provider, payload)
        assert [x["code"] for x in found["suggestions"]] == ["C1200", "C1201"]
        assert not match.lookup(root, provider, dict(payload, code="C1202"))["suggestions"]
        matches = match.match_cached(root, root, "drv1", {"name":"DRV1", "qty":20})
        assert len(matches) == 2
        for part in matches:
            assert not part["inCatalog"] and part["source"] == "live" and part["quotedAt"]
            assert part["unit"] == 0.42 and part["fit"]["planned"] == 20
            assert not {"extraField", "detail", "warnings", "requestedQuantity", "amountCents", "_quoteTime"} & part.keys()
        assert not match.match_cached(root, root, "DRV", {})
        assert rpc.call_count == 1


def test_refresh_failure_preserves_only_unexpired_cache_and_never_restamps_it():
    with TempData() as root, patch.object(studio, "identity", return_value="s"):
        provider = PartsStudioProvider(root)
        now = time.time()
        path = Path(root) / ".market"
        assert pricing._write("s", path, {"C1234":quote("C1234")}, now-50)
        request = dict(items=[dict(code="C1234", qty=4)], quoteSource=pricing.source_key(root,"s"))
        with patch.object(provider,"live_quotes",return_value=({}, "限流")) as rpc:
            assert pricing.batch(root, provider, request)["cached"] == 1
            refreshed = pricing.batch(root, provider, dict(request, force=True))
            assert refreshed["returned"] == 0 and refreshed["stop"] and "限流" in refreshed["warning"]
            assert rpc.call_count == 1
            assert pricing.read("s", path)["C1234"]["_quoteTime"] == now-50
            with patch.object(time, "time", return_value=now+pricing.TTL):
                assert not pricing.read("s", path)
                assert pricing.batch(root, provider, request)["returned"] == 0
                assert rpc.call_count == 2


def test_ambiguous_ladders_and_changed_quantity_do_not_bypass_subtotal_checks():
    sample = quote("C1111")
    low, high = sample["tiers"]
    assert pricing.verified_line(sample, 18)["amountCents"] == 840
    assert pricing.verified_line(dict(sample, tiers=[high, low]), 18)["amountCents"] == 840
    for change in (dict(tiers=[low, low, high]), dict(tiers=[dict(low, end=20), high]),
                   dict(tiers=[low, dict(high, start=25)]), dict(tiers=[low, dict(high, unitPrice="NaN")]),
                   dict(tiers=[low, dict(high, unitPrice=False)]), dict(actualQuantity=False),
                   dict(tiers=None), dict(amountCents=499), dict(minimumQuantity=None)):
        assert pricing.verified_line(dict(sample, **change), 18)["kind"] == "unverified", change
    for invalid in (None, 0, -1, True, 10_000_001):
        assert pricing.verified_line(sample, invalid)["kind"] == "quote_error"
    conditional = dict(sample, estimatedAmountCents=100, discountConditions=dict(student=True),
                       tiers=[dict(t,estimatedUnitPrice=0.10) for t in sample["tiers"]])
    assert pricing.verified_line(conditional,4)["amountCents"] == 500


def test_coupon_brand_alias_requires_unique_brand_id_and_exact_scope():
    coupons = [_coupon(1001, "ABC(甲)", 44, 800, 500), _coupon(1002, "ABC(乙)", 55, 800, 600)]
    def calc(rows):
        return wf.build_plans(audited(rows), [], coupons, allow_topup=False)["conservative"]
    assert calc([line("C1222","ABC")])["couponCount"] == 0
    assert calc([dict(line("C1222","ABC"), brandId="44")])["discountCents"] == 500
    assert calc([dict(line("C1222","ABC"), brandId="66")])["couponCount"] == 0
    rows = [dict(line("C1222","ABC",qty=5),brandId="44"),dict(line("C1223","ABC",qty=5),brandId="55")]
    assert calc(rows)["couponCount"] == 0
    assert calc([line("C1222","ABC(甲)")])["discountCents"] == 500


def test_topup_needs_explicit_consent_and_counts_only_incremental_saving():
    rows = [line("C5500",qty=8,stock=40)]
    low = _coupon(1011, "FOJAN(富捷)", 10, 800, 100)
    high = _coupon(1012, "FOJAN(富捷)", 10, 1000, 500)
    with TempData() as root, patch.object(wf.TuangPartsHost, "read_coupons", return_value=([low,high],False)), \
            patch.object(wf,"audit",return_value=audited(rows)), patch.object(wf,"find_substitutes",return_value=[]):
        def calc(**args):
            payload, _ = wf._build_workflow_result(root,"mock",[],include_public=True,fetch_live=False,
                include_student=False, include_newcomer=False,base=Path(root),selections=args)
            return payload["plans"]["conservative"],payload["digest"]
        plain, before = calc()
        assert plain["payCents"] == 700 and plain["couponCount"] == 1 and not plain["topups"]
        trial, after = calc(allowTopup="1")
        topup, = trial["topups"]
        assert before != after and topup["netSaveCents"] == 100 == plain["payCents"]-trial["payCents"]
        assert topup["extraCostCents"] == 300 and topup["lines"][0]["extraQty"] == 3
        summary = wf._summary_text(trial, [], [])
        assert "起购和倍数取整增加 0 件，凑单增加 3 件" in summary
        assert "多买 ¥3.00，用券后预计净省 ¥1.00" in summary
        excluded, digest = calc(allowTopup=True, excludeTopupCoupons='["01012"]')
        assert digest not in (before, after) and not excluded["qtyUpdates"] and excluded["payCents"] == 700
        with TestCase().assertRaises(ValueError):
            calc(allowTopup=True,excludeTopupCoupons=["oops"])


def test_merged_substitute_shortage_falls_back_to_originals():
    originals = [line("C7100","Alpha",qty=6), line("C7101","Beta",qty=6)]
    target = dict(line("C7200","Gamma",qty=6,stock=10), amountCents=60, unitCny=0.1,
                  tiers=[dict(ladder=1,priceAfterDiscount="0.1")])
    subs = [dict(fromCode=r["code"], fromModel=r["model"], fromBrand=r["brand"], fromCents=600,
                 reason="同型号", risk="safe", line=target) for r in originals]
    result = wf.build_plans(audited(originals), subs, [])["balanced"]
    assert not result["substitutions"] and result["payCents"] == 1200
    assert {r["code"] for b in result["batches"] for r in b["lines"]} == {"C7100","C7101"}


def test_new_choices_cannot_remove_a_cheaper_original_combo_or_revive_a_pending_code():
    rows = [line("C7100", "Original"), line("C7101", "Original")]
    coupons = [_coupon(1100, "Original", 12, 2000, 800)]
    subs = []
    for i, row in enumerate(rows):
        candidate = dict(line(f"C720{i}", "Alternate"), amountCents=900, unitCny=0.90,
                         tiers=[dict(ladder=1, priceAfterDiscount="0.90")])
        subs.append(dict(fromCode=row["code"], fromModel=row["model"], fromBrand=row["brand"],
                         fromCents=1000, reason="同规格", risk="safe", line=candidate))
    # 两行一起保留可用原品牌的券。逐行比较时每一行的候选都更便宜。
    plans = wf.build_plans(audited(rows), subs, coupons)
    assert all(not plan["substitutions"] and plan["payCents"] == 1200 for plan in plans.values())
    data = dict(audited(rows), external=[dict(code="C7201",kind="mismatch")])
    result = wf.build_plans(data, subs, [])["balanced"]
    assert [s["toCode"] for s in result["substitutions"]] == ["C7200"]


def test_same_footprint_candidates_also_cover_catalog_and_out_of_stock_originals():
    from test_bom_workflow import _part
    target = _part("C7111","Brand","R-0603","0603","贴片电阻","厚膜电阻 10kΩ ±1% 100mW",
                   0.01,value="10kΩ",tolerance="±1%")
    original = dict(target, code="C7100", inCatalog=True, requested=4, actual=10, amountCents=100)
    empty = dict(target, code="C7101", kind="short_stock", qty=2, stock=0)
    with patch.object(PartsStudioProvider,"search",return_value=[target]):
        options = wf.find_substitutes(Path("."), [original], [empty], [])
    assert [(s["fromCode"], s["resolvesAlert"]) for s in options] == [("C7100",False), ("C7101",True)]
    assert wf._norm_pkg_family("0603x4") != wf._norm_pkg_family("0603")
    assert wf._norm_pkg_family("DFN-6") != wf._norm_pkg_family("DFN-8")
