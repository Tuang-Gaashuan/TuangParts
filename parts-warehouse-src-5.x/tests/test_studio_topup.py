# -*- coding: utf-8 -*-
"""PartsStudio 原生凑券预览（preview_bom_topup）集成与降级测试。"""
from unittest.mock import patch

from _helper import TempData
from test_api import Api
from warehouse import deals, studio

BIND = {"projectId": "proj-1", "projectVersion": 1}
REVIEW_OK = {
    "lines": [],
    "distinct": 1,
    "digest": "digest-ok",
    "changes": {"C12345": 10},
    "covered": 1,
    "missingCodes": [],
    "blocked": False,
}


def _make_fake_call(calls, *, topup_mode="ok"):
    def fake_call(base, tool_name, **payload):
        calls.append((tool_name, payload))
        if tool_name == "create_project":
            return {"project": {"id": "proj-1", "name": "测试配单", "version": 1}}
        if tool_name == "open_task":
            return {"taskId": "task-1"}
        if tool_name == "close_task":
            return {"status": "ok"}
        if tool_name == "get_project":
            return {
                "status": "ok",
                "result": {
                    "binding": BIND,
                    "project": {"batches": [{"id": "batch-1"}]},
                },
            }
        if tool_name == "preview_edit":
            return {"status": "ok", "result": {"previewId": "prev-base"}}
        if tool_name == "preview_bom_topup":
            if topup_mode == "error":
                raise ValueError("tool not supported")
            if topup_mode == "no_preview":
                return {
                    "status": "ok",
                    "result": {
                        "report": {"ok": False},
                        "preview": None,
                        "previewIssues": [{"message": "无可用满减组合"}],
                    },
                }
            return {
                "status": "ok",
                "result": {
                    "report": {"ok": True},
                    "preview": {"previewId": "prev-topup", "proposalId": "prev-topup"},
                    "previewIssues": [],
                },
            }
        if tool_name == "get_shopping_list":
            return {"status": "ok", "result": {"items": [], "batches": []}}
        if tool_name == "stage_proposal":
            return {"status": "ok", "result": {"status": "staged"}}
        raise AssertionError(f"unexpected tool: {tool_name}")

    return fake_call


def _payload():
    return {
        "name": "测试配单",
        "request_id": "req-1234567890abcdef",
        "digest": "digest-ok",
        "items": [{"code": "C12345", "qty": 10}],
    }


def test_studio_topup_applied():
    calls = []
    with (
        patch.object(studio, "review", return_value=REVIEW_OK),
        patch.object(studio, "call", side_effect=_make_fake_call(calls, topup_mode="ok")),
    ):
        res = studio.transfer(
            "D:/fake/PartsStudio",
            _payload(),
            True,
            coupon_ids=["123456", "789012"],
            auto_topup=True,
        )
    assert res["topupApplied"] is True
    assert res["topupNote"]
    assert res["preview"] == "prev-topup"
    topup_call = next(p for name, p in calls if name == "preview_bom_topup")
    assert topup_call["input"]["previewId"] == "prev-base"
    assert topup_call["input"]["batchId"] is None
    assert topup_call["input"]["options"] == {
        "couponIds": ["123456", "789012"],
        "maxExtraCents": None,
    }
    list_call = next(p for name, p in calls if name == "get_shopping_list")
    stage_call = next(p for name, p in calls if name == "stage_proposal")
    assert list_call["input"]["previewId"] == "prev-topup"
    assert stage_call["input"]["previewId"] == "prev-topup"


def test_studio_topup_graceful_degrade():
    for mode in ("error", "no_preview"):
        calls = []
        with (
            patch.object(studio, "review", return_value=REVIEW_OK),
            patch.object(studio, "call", side_effect=_make_fake_call(calls, topup_mode=mode)),
        ):
            res = studio.transfer(
                "D:/fake/PartsStudio",
                _payload(),
                True,
                coupon_ids=["123456"],
                auto_topup=True,
            )
        assert res["topupApplied"] is False
        assert res["topupNote"]
        assert res["preview"] == "prev-base"
        stage_call = next(p for name, p in calls if name == "stage_proposal")
        assert stage_call["input"]["previewId"] == "prev-base"


def test_studio_topup_disabled_keeps_original():
    calls = []
    with (
        patch.object(studio, "review", return_value=REVIEW_OK),
        patch.object(studio, "call", side_effect=_make_fake_call(calls, topup_mode="ok")),
    ):
        res = studio.transfer("D:/fake/PartsStudio", _payload(), True)
    assert res["topupApplied"] is False
    assert res["topupNote"] == ""
    assert res["preview"] == "prev-base"
    assert all(name != "preview_bom_topup" for name, _ in calls)


def test_studio_stage_api_auto_topup_filters_held_coupons():
    fake_snap = {"coupons": [], "fetchedAt": "", "stale": False, "error": "", "time": "2026-12-23T12:00:00+08:00"}
    fake_ctx = [
        {"id": "111", "eligible": True, "blocked": "", "mark": "held"},
        {"id": "222", "eligible": True, "blocked": "", "mark": "public"},
        {"id": "333", "eligible": True, "blocked": "限工业品", "mark": "held"},
        {"id": "444", "eligible": False, "blocked": "", "mark": "held"},
        {"id": "111", "eligible": True, "blocked": "", "mark": "held"},
    ]
    with TempData() as d:
        a = Api(d)
        with (
            patch.object(studio, "home", return_value="D:/fake/PartsStudio"),
            patch.object(deals, "snapshot", return_value=fake_snap),
            patch.object(deals, "context", return_value=fake_ctx),
            patch.object(studio, "transfer", return_value={"project": "p1", "topupApplied": True, "topupNote": "ok"}) as tr,
        ):
            r = a.must(a.post("/api/studio/stage", {"autoTopup": True, "items": []}))
            assert r["topupApplied"] is True
            assert tr.call_args.kwargs == {"coupon_ids": ["111"], "auto_topup": True}

        # 无有效已领券时仍正常执行并给出友好提示
        with (
            patch.object(studio, "home", return_value="D:/fake/PartsStudio"),
            patch.object(deals, "snapshot", return_value=fake_snap),
            patch.object(deals, "context", return_value=[{"id": "222", "eligible": True, "blocked": "", "mark": "public"}]),
            patch.object(studio, "transfer", return_value={"project": "p1", "topupApplied": False, "topupNote": ""}) as tr,
        ):
            r2 = a.must(a.post("/api/studio/stage", {"autoTopup": True, "items": []}))
            assert tr.call_args.kwargs == {"coupon_ids": [], "auto_topup": True}
            assert "暂无有效已领券" in r2["topupNote"]
