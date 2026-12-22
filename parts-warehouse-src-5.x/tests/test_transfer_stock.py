"""交接成功返回时，其他好友看到的可用库存必须已扣减。"""
from unittest.mock import patch
from _helper import TempData
from test_grants import people, folder, ordinary, allow, borrow
from test_live_stock import permission, take
from api import social
from warehouse import workspace, restore


def test_box_moves_quantity_atomically_even_when_ack_was_lost():
    with TempData() as root:
        a, b, _ = people(root)
        key = a.seed(12)
        permission(a, b)
        before = ordinary(b)[0]
        real = social._run
        def lost(s, action, payload):
            result = real(s, action, payload)
            if action == "publish":
                raise social.Unavailable("模拟响应丢失")
            return result
        with patch.object(social, "_run", lost):
            assert a.act("publish", sub="贴片电阻", key=key, qty=9)["pending"]
        values = {r.get("kind", "box"): r["available"] for r in b.act("overview")["offers"]}
        assert values == {"box": 9, "stock": 3}, values
        b.act("pickup", bad=True, **take(before, 7))
        oid = next(iter(workspace.read(folder(root, a))["outbox"]))
        a.act("retry", id=oid)
        assert ordinary(b)[0]["available"] == a.stock() == 3
        b.act("pickup", **take(before, 3))
        assert not ordinary(b)
        assert a.act("overview")["stockChanged"] == 1 and a.stock() == 0


def test_earlier_cloud_pickup_wins_without_duplicating_local_inventory():
    with TempData() as root:
        a, b, _ = people(root)
        key = a.seed(12)
        permission(a, b)
        b.act("pickup", **take(ordinary(b)[0], 7))
        result = a.act("publish", sub="贴片电阻", key=key, qty=9)
        assert "已撤回" in result["message"]
        assert a.stock() == 12
        assert not workspace.read(folder(root, a)).get("shares")
        assert a.act("overview")["stockChanged"] == 1 and a.stock() == 5
        offers = b.act("overview")["offers"]
        assert len(offers) == 1 and offers[0]["kind"] == "stock" and offers[0]["available"] == 5


def test_direct_request_and_pickup_share_one_available_count():
    with TempData() as root:
        a, b, c = people(root)
        a.seed(12)
        permission(a, b)
        allow(a, c, 2)
        before = ordinary(b)[0]
        order = borrow(a, c, 10)
        preview = a.act("direct_preview", id=order)
        a.act("direct", id=order, digest=preview["digest"])
        assert ordinary(b)[0]["available"] == 2
        b.act("pickup", bad=True, **take(before, 3))
        b.act("pickup", **take(before, 2))
        assert not ordinary(b)
        a.act("overview")
        assert a.stock() == 0


def test_presence_only_does_not_send_exact_remaining_quantity():
    with TempData() as root:
        a, b, _ = people(root)
        key = a.seed(10)
        allow(a, b, 2)
        real = social._run
        flags = []
        def record(s, action, payload):
            if action == "publish":
                flags.append(payload["stockChange"]["remaining"])
            return real(s, action, payload)
        with patch.object(social, "_run", record):
            a.act("publish", sub="贴片电阻", key=key, qty=3)
            assert "available" not in ordinary(b)[0]
            a.act("publish", sub="贴片电阻", key=key, qty=7)
        assert flags[0] is True and flags[1] is False
        assert not ordinary(b)


def test_pause_cannot_erase_unacknowledged_pickups():
    with TempData() as root:
        a,b,_=people(root)
        key=a.seed(12)
        permission(a,b)
        b.act("pickup",**take(ordinary(b)[0],7))
        a.act("pause")
        result=a.act("publish",sub="贴片电阻",key=key,qty=9)
        assert "已撤回" in result["message"] and a.stock()==12
        assert not workspace.read(folder(root,a)).get("shares")
        assert a.act("overview")["stockChanged"]==1 and a.stock()==5
        a.act("publish",sub="贴片电阻",key=key,qty=5)
        assert a.stock()==0


def test_older_point_cannot_restore_delivered_stock_and_preclear_still_works():
    with TempData() as root:
        a,b,_=people(root)
        a.seed(12)
        permission(a,b)
        old=a.call("data/point",{})["name"]
        b.act("pickup",**take(ordinary(b)[0],7))
        a.act("overview")
        assert a.stock()==5
        assert "交接记录" in a.call("data/restore",dict(name=old),bad=True)["error"]
        a.call("data/clear",dict(scope="all"))
        assert a.stock()==0
        assert "交接记录" in a.call("data/restore",dict(name=old),bad=True)["error"]
        name=restore.points(folder(root,a))[0]["name"]
        view=a.call("data/restore",dict(name=name))
        a.call("data/restore",dict(name=name,digest=view["digest"]))
        a.act("overview")
        assert ordinary(b)[0]["available"]==a.stock()==5


def test_completed_box_also_protects_against_stale_restore():
    with TempData() as root:
        a,b,_=people(root)
        key=a.seed(12)
        permission(a,b,1)
        old=a.call("data/point",{})["name"]
        a.act("publish",sub="贴片电阻",key=key,qty=6)
        box=b.act("overview")["offers"][0]
        b.act("pickup",**take(box,6))
        a.act("overview")
        assert not workspace.read(folder(root,a)).get("shares")
        assert "交接记录" in a.call("data/restore",dict(name=old),bad=True)["error"]
        assert a.stock()==6
