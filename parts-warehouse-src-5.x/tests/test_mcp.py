from _helper import ROOT, item
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs

from bridge import Bridge
from server import create_app
from warehouse import codex_link as link, mcp_service as mcp, inventory, settings, assistant_data as data

def fake_env(root):
    return patch.dict(os.environ,dict(LOCALAPPDATA=str(root/"system"),CODEX_HOME=str(root/"codex"),TUANGPARTS_DATA_DIR=""))

def ask(app,name,**args):
    return mcp.dispatch(app,{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":name,"arguments":args}})["result"]

def test_mcp_grant_bound_to_root_and_redaction():
    with TemporaryDirectory() as d, fake_env(Path(d)):
        app=Path(d)/"device"
        root=str(app/"data")
        inventory.intake(root,[item("10kΩ",100,"sample",spec="C78664 ±1%",location="B-77",note="private note",sub="贴片电阻")])
        assert ask(app,"inventory_summary")["isError"]
        link.grant(app,True,locations=False)
        assert ask(app,"inventory_summary")["structuredContent"]["quantity"]==100
        result=ask(app,"search_inventory",q="10kΩ 0603")
        assert result["structuredContent"]["available"]==100
        text=json.dumps(result)
        assert "B-77" not in text and "private note" not in text
        assert ask(app,"search_inventory",q="B-77")["structuredContent"]["total"]==0
        assert ask(app,"search_friends",q="10k")["isError"]
        assert ask(app,"search_inventory",q="10k",limit=41)["isError"]
        assert ask(app,"write_inventory")["isError"]
        a=ask(app,"check_requirements",items=[dict(name="10kΩ",qty=70,package="0603")]*2)["structuredContent"]
        assert a["shortage"]==40 and "picks" not in a["lines"][0]
        link.grant(app,True,locations=True)
        assert ask(app,"search_inventory",q="B-77")["structuredContent"]["items"][0]["location"]=="B-77"
        settings.save_settings(str(app),{"data_dir":str(app/"different")})
        assert ask(app,"inventory_summary")["isError"]
        settings.save_settings(str(app),{"data_dir":""})
        link.grant(app,False)
        assert ask(app,"inventory_summary")["isError"]


def test_alternatives_require_review_deduct_assigned_parts():
    with TemporaryDirectory() as root:
        inventory.intake(root,[item("10kΩ",100,"A",spec="±1%",sub="贴片电阻"),
                               item("10kΩ",200,"B","0402",spec="±1%",sub="贴片电阻"),
                               item("10kΩ",300,"C",spec="±5%",sub="贴片电阻")])
        rows=[{"item":item("10kΩ",70,"A",spec="±1%")},{"item":item("10kΩ",60,"B",spec="±1%")}]
        p=data.plan_result(root,dict(items=rows))
        assert p["shortage"]==60
        alt=p["lines"][1]["alternatives"]
        assert len(alt)==1 and alt[0]["available"]==30 and alt[0]["brand"]=="A"
        assert "location" not in alt[0]


def test_stdio_versions_schema_and_errors():
    assert mcp.dispatch(".",{"jsonrpc":"2.0","method":"notifications/initialized"}) is None
    for version in mcp.PROTOCOLS:
        r=mcp.dispatch(".",dict(jsonrpc="2.0",method="initialize",id=0,params={"protocolVersion":version}))
        assert r["result"]["protocolVersion"]==version
    listed=mcp.dispatch(".",dict(jsonrpc="2.0",method="tools/list",id=2))["result"]["tools"]
    assert len(listed)==len(set(t["name"] for t in listed))==13
    assert all(t["annotations"]["readOnlyHint"] and not t["annotations"]["destructiveHint"] for t in listed)
    for values in ([],[dict(name="X",qty=-1)],[dict(name="X",qty=True)],[dict(name="X",qty=3,tag="unexpected")]):
        assert ask(".","check_requirements",items=values)["isError"]
    for key,prompt in link.PROMPTS.items():
        url=urlsplit(link.link(key))
        assert url.scheme=="codex" and url.netloc=="new" and parse_qs(url.query)=={"prompt":[prompt]}


def test_only_desktop_can_connect_and_other_configuration_preserved():
    with TemporaryDirectory() as d, fake_env(Path(d)):
        app=Path(d)/"device"
        root=app/"data"
        root.mkdir(parents=True)
        old=b'# user settings\r\n[mcp_servers.other]\r\ncommand = "existing"\r\n'
        p=link.config_path()
        p.parent.mkdir(parents=True)
        p.write_bytes(old)
        flask=create_app(app,Path(ROOT)/"web")
        route="/api/market/desktop"
        fields=dict(action="configure",enabled=True,locations=False)
        assert not flask.test_client().post(route,json=fields).get_json()["ok"]
        assert p.read_bytes()==old and not link.permission(app)
        bridge=Bridge(flask,lambda:root)
        assert bridge.request("POST",route,fields)["ok"]
        new=p.read_bytes()
        assert new.startswith(old) and b"[mcp_servers.tuangparts]" in new
        assert not link.status(app)["locations"]
        assert link.configure(app,True)["configured"] and new==p.read_bytes()
        assert link.configure(app,False)["allowed"] is False
        p.write_bytes(old+b'[mcp_servers.tuangparts]\ncommand="another-app"\n')
        try:
            link.configure(app,True)
            raise AssertionError("Unexpected replacement")
        except ValueError:
            assert b'another-app' in p.read_bytes() and not link.permission(app)


def test_workflow_plan_and_procurement_brief_reuse_cache():
    from warehouse import deals, studio, workflow_quotes, workspace
    with TemporaryDirectory() as d, fake_env(Path(d)):
        app = Path(d) / "device"
        root = str(app / "data")
        Path(root).mkdir(parents=True)
        workspace.save(root, {"cart": [{"code": "C701784", "name": "DRV8323SRTAR", "qty": 4}]})
        link.grant(app, True, locations=False)
        cached_row = {
            "code": "C701784", "model": "DRV8323SRTAR", "brand": "TI(德州仪器)", "package": "WQFN-40",
            "currency": "CNY", "status": "quoted", "pricingBasis": "minimum",
            "requestedQuantity": 4, "actualQuantity": 4, "minimumQuantity": 1, "quantityMultiple": 1,
            "stock": 10, "unitPrice": 32.17, "estimatedUnitPrice": 32.17,
            "amountCents": 12868, "estimatedAmountCents": 12868,
            "discountConditions": {"plus": False, "student": False, "promotion": False},
        }
        workflow_quotes._write("mock-studio", Path(root) / ".market", {"C701784": cached_row}, 9999999999)
        snap = {"stale": False, "time": "2026-12-23T12:00:00+08:00", "fetchedAt": "2026-12-23T12:00:00+08:00",
                "error": None, "coupons": []}
        import time as _t
        with patch.object(_t, "time", return_value=9999999999 + 10), \
                patch.object(studio, "home", return_value=Path(d)), \
                patch.object(studio, "identity", return_value="mock-studio"), \
                patch.object(studio, "call", return_value={"parts": []}) as rpc, \
                patch.object(deals, "snapshot", return_value=snap):
            wp = ask(app, "workflow_plan", includePublic=True, allowTopup=False, plan="balanced")
            assert not wp["isError"], wp
            sc = wp["structuredContent"]
            assert sc["coverage"]["liveCount"] == 1 and sc["coverage"]["cachedCount"] == 1
            assert sc["selected"]["payCents"] == 12868
            brief = ask(app, "procurement_brief")
            assert not brief["isError"], brief
            wf_brief = brief["structuredContent"]["workflow"]
            assert wf_brief["coverage"]["liveCount"] == 1
            assert wf_brief["trialPreview"]["trialOnly"] is True
            # No live network calls permitted
            assert all(c.args[1] != "get_live_component_quotes" for c in rpc.call_args_list)
        assert ask(app, "workflow_plan", plan="invalid")["isError"]
