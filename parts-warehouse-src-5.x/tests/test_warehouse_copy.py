"""仓库迁移只使用临时文件、测试账号和进程内共享站。"""
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from _helper import TempData, item
from test_friends import Client, bridge
from test_join import SITE
from api import social
from community.hub import Hub
from warehouse import workspace

LOCAL = "data/local-account"
GUEST = "data/guest"
LOGIN = dict(preview=True, handle="olduser", password="Test-olduser-51")


@contextmanager
def accounts():
    with TempData() as folder:
        remote = Hub(Path(folder) / "test-remote")
        api = bridge(folder)
        old = Client(api, "olduser")
        original = social._run

        def run(session, action, payload):
            if session["url"]:
                assert session["url"] == SITE and payload.get("password") != LOGIN["password"]
                return remote.run(action, payload, session.get("token", ""))
            return original(session, action, payload)

        with patch.object(social, "_run", run):
            yield api, old, Client(api, "peer", SITE)


def test_copy_verified_local_to_personal_and_keep_original():
    with accounts() as (api, old, peer):
        assert peer.user["server"] == SITE and not old.user["server"]
        old.seed(9)
        old.call("items/add", dict(sub="未分类", item=item("待识别", "")))
        bom = dict(name="样板", copies=1, items=[dict(item=item("10k", 3), selected={})])
        bom["id"] = old.call("boms/save", bom)["id"]
        digest = old.call("boms/plan", bom)["digest"]
        old.call("boms/action", dict(bom, digest=digest, action="reserve"))
        root = Path(old.call("data/stat")["data_dir"])
        state = workspace.read(root)
        workspace.save(root, dict(state, cart=[item("购物车", 2)], arrivals={"line": 8}))
        files = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        old_hub = Hub(root.parents[1] / ".friends")
        with closing(old_hub.connect()) as db:
            count = db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            preview = peer.call(LOCAL, LOGIN)
            assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == count
        assert LOGIN["password"] not in str(preview) and "token" not in preview
        assert preview["source"] == dict(handle="olduser", kinds=1, uncat=1, bom_lists=1, holds=1, shares=0)
        assert preview["target"] == dict(handle="peer", server=SITE, kinds=0, uncat=0, bom_lists=0)
        assert preview["changes"] == [] and peer.stock() == 0
        assert peer.call("data/stat")["ledger"] == 0
        result = peer.call(LOCAL, dict(digest=preview["digest"]))
        assert result.get("record") and peer.stock() == 9
        stats = peer.call("data/stat")
        assert (stats["uncat"], stats["bom_lists"], stats["ledger"]) == (1, 1, 1)
        assert not workspace.read(stats["data_dir"])
        assert all(p.read_bytes() == data for p, data in files.items())
        assert Client(api, "olduser", login=True).stock() == 9
        assert Client(api).stock() == 0
        peer.call(LOCAL, LOGIN, bad=True)
        peer.call("ledger/undo", dict(id=result["record"]["id"]))
        after = peer.call("data/stat")
        assert (after["kinds"], after["uncat"], after["bom_lists"]) == (0, 0, 0)
        assert old.stock() == 9 and after["has_activity"]
        peer.call(LOCAL, LOGIN, bad=True)


def test_copy_requires_authenticated_local_source_and_remote_target():
    with accounts() as (api, old, peer):
        old.seed(3)
        Client(api).call(LOCAL, LOGIN, bad=True)
        old.call(LOCAL, LOGIN, bad=True)
        peer.call(LOCAL, dict(LOGIN, password="wrong-password"), bad=True)
        peer.call(LOCAL, dict(profile="olduser", root="unused"), bad=True)
        peer.act("local_set", passphrase="demo-key-123")
        offline = Client(api)
        pid = offline.act("local_list")["profiles"][0]["id"]
        opened = offline.act("local_open", id=pid, passphrase="demo-key-123")
        offline.session = opened["session"]
        assert opened["user"]["server"] == SITE and opened["user"]["offline"]
        offline.call(LOCAL, LOGIN, bad=True)
        assert peer.stock() == 0 and old.stock() == 3


def test_copy_confirmation_is_single_use_and_session_bound():
    with accounts() as (api, old, peer):
        old.seed(7)
        another = Client(api, "other", SITE)
        confirmation = dict(digest=peer.call(LOCAL, LOGIN)["digest"])
        another.call(LOCAL, confirmation, bad=True)
        peer.call(GUEST, confirmation, bad=True)
        peer.call(LOCAL, confirmation, bad=True)
        confirmation = dict(digest=peer.call(LOCAL, LOGIN)["digest"])
        with patch("api.warehouse_copy.time.monotonic", return_value=10**12):
            peer.call(LOCAL, confirmation, bad=True)
        assert another.stock() == peer.stock() == 0


def test_copy_rechecks_both_warehouses_at_confirmation():
    with accounts() as (_, old, peer):
        old.seed(5)
        first = peer.call(LOCAL, LOGIN)
        old.seed(2)
        assert "变动" in peer.call(LOCAL, dict(digest=first["digest"]), bad=True)["error"]
        assert peer.stock() == 0
        second = peer.call(LOCAL, LOGIN)
        peer.seed(4)
        assert "空账号仓库" in peer.call(LOCAL, dict(digest=second["digest"]), bad=True)["error"]
        assert old.stock() == 7 and peer.stock() == 4


def test_guest_copy_retains_preview_and_target_isolation():
    with TempData() as d:
        api = bridge(d)
        guest, a, b = Client(api), Client(api, "alice"), Client(api, "bob")
        guest.seed(6)
        report = a.call(GUEST, dict(preview=True))
        assert not report["guest_held"] and not report["source"]["handle"]
        b.call(GUEST, dict(digest=report["digest"]), bad=True)
        a.call(GUEST, dict(digest=report["digest"]))
        assert a.stock() == guest.stock() == 6 and b.stock() == 0


def test_copy_stops_for_pending_projects_or_cart_even_without_stock():
    with accounts() as (_, old, peer):
        old.seed(5)
        dest = peer.call("data/stat")["data_dir"]
        for key in ("remaining", "projectCredits", "cart", "staples"):
            workspace.save(dest, {key: {"existing": 1}})
            assert peer.call("data/stat")["has_activity"]
            assert "空账号仓库" in peer.call(LOCAL, LOGIN, bad=True)["error"]
            assert workspace.read(dest) == {key: {"existing": 1}}
