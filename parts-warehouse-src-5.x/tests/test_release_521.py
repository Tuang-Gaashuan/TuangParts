"""5.2.1 交付路径与库存编码一致性。只对隔离仓库操作。"""
from pathlib import Path
from unittest.mock import patch
import json
import shutil

from _helper import ROOT, TempData, item
from test_api import Api, R
from warehouse import assistant_data, planning


def test_explicit_code_preserved_if_description_contains_package_or_model_fragment():
    from warehouse import parse,withdraw_match
    for code,desc in [("C123","电容 C123"),("C0603","C0603 25V"),("C12345","X-C12345-K")]:
        raw=("商品名称,商品型号,立创商城编号,商品分类,购买数量\n"+desc+",A12,"+code+",贴片电容,2\n").encode("utf-8-sig")
        entry=parse.parse_excel(raw,"样例.csv",None)["items"][0]
        assert withdraw_match.item_code({"name":entry["name"],"spec":entry["spec"]})==code, entry


def test_code_consistent_for_restock_project_and_assistant():
    cases = [
        ("R1", "C0603", ""), ("R2", "C1206 1% C12345", "C12345"),
        ("R3", "C12345 C67890", ""), ("R4", "ABC-C12345-K", ""),
        ("R5", "立创编号：Ｃ１２３", "C123"), ("R6", "Ｃ１２０６", "")
    ]
    with TempData() as root:
        api = Api(root)
        for name, spec, code in cases:
            mat = item(name, 2, spec=spec)
            api.must(api.post("/api/items/add", {"sub": R, "item": mat}))
            assert assistant_data.item_fields(mat)["code"] == code
            r = planning.plan(root, dict(items=[dict(item={**mat, "qty": "100"})]))
            assert r["results"][0]["supplierCode"] == code
        expected = {n: c for n, _, c in cases}
        for url in ("/api/shelf", "/api/lowstock", "/api/shelf?kind=low"):
            rows = api.must(api.get(url))["items"]
            assert {i["name"]: i["code"] for i in rows} == expected
        assert assistant_data.item_fields({"code": "ｃ１２３", "spec": "C0603"})["code"] == "C123"


def test_extension_directory_desktop_button_and_assets():
    with TempData() as root:
        api = Api(root)
        url, command = "/api/market/desktop", {"action": "cart-extension"}
        folder = Path(api.app_dir) / "cart-extension"
        with patch("os.startfile", create=True) as launch:
            api.bad(api.post(url, command), "未找到扩展")
            launch.assert_not_called()
            shutil.copytree(Path(ROOT) / "cart-extension", folder)
            manifest = json.loads((folder / "manifest.json").read_text("utf8"))
            assert manifest["permissions"] == ["downloads"]
            assert manifest["content_scripts"][0]["matches"] == ["https://cart.szlcsc.com/cart/display.html*"]
            for name in [manifest["action"]["default_popup"], "popup.js", "popup.css",
                         *manifest["content_scripts"][0]["js"]]:
                assert (folder / name).stat().st_size > 0
            api.must(api.post(url, command))
            launch.assert_called_once_with(folder)
