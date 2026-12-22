"""发布前隔离自检。使用临时目录和测试客户端，不监听端口，不读正式配置。"""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import secrets
from uuid import uuid4

import waitress
from community import enrollment, grants
from community.public import public_app


def main():
    origin = "https://friends.example.test"
    with TemporaryDirectory() as folder:
        key = secrets.token_urlsafe(32)
        app = public_app(Path(folder), origin, enrollment.fingerprint(key))
        client = app.test_client()
        def post(action, token="", **body):
            headers = {"Authorization":"Bearer " + token} if token else {}
            with client.post("/v1/"+action, base_url=origin, headers=headers, json=body) as response:
                data = response.get_json()
                assert response.status_code==200 and data["ok"], action
                return data
        with client.get("/", base_url=origin) as page:
            assert page.status_code==200
            assets = re.findall(r'"/assets/[^"]+"',page.get_data(as_text=True))
            assert len(assets)>=2
            for asset in assets:
                with client.get(asset.strip('"'),base_url=origin) as response:
                    assert response.status_code==200
        info = client.get("/v1/service",base_url=origin).get_json()
        assert info["setup"] and info["shareModes"] and info["liveStock"] and info["version"]=="5.2.4"
        source = uuid4().hex
        part = dict(id=grants.signature([source,"10kΩ","","0603",""]),name="10kΩ",package="0603",available=12,sub="贴片电阻")
        staged = post("paired_stock",key,enabled=True,instance=info["instance"],origin=source,items=[part])
        assert staged["quantity"]==12
        def register(handle, invite):
            return post("register",handle=handle,password=secrets.token_urlsafe(20),invite=invite)
        secret=secrets.token_urlsafe(20)
        owner = post("register",handle="testhost",password=secret,invite=key)
        headers={"X-TP-Portal":"1","Origin":origin}
        web=client.post("/v1/web/login",base_url=origin,headers=headers,
             json={"handle":"testhost","password":secret,"remember_device":True}).get_json()
        assert web["ok"] and web["remembered"] and "token" not in web
        account=client.post("/v1/web/identity",base_url=origin,headers=headers,json={}).get_json()
        assert account["user"]["id"]==owner["user"]["id"]
        headers["X-TP-View"]=web["view"]
        assert client.post("/v1/web/logout",base_url=origin,headers=headers,json={}).get_json()["ok"]
        assert client.post("/v1/web/identity",base_url=origin,headers=headers,json={}).get_json()["user"] is None
        token = owner["token"]
        viewer = register("testviewer",post("invite_create",token)["invite"])
        uid = viewer["user"]["id"]
        post("accept",token,id=uid)
        assert not post("overview",viewer["token"])["offers"]
        mine = post("my_stock",token)
        assert mine["quantity"]==12
        post("grant",token,id=uid,level=3,pickup=True,origin=source,items=[part],previous=mine["catalog"]["signature"])
        assert info["categorizedStock"] and info["rememberDevice"]
        authorized=post("overview",viewer["token"],stockTags={})
        assert authorized["offers"][0]["sub"]=="贴片电阻"
        tags={owner["user"]["id"]:authorized["friends"][0]["stockTag"]}
        unchanged=post("overview",viewer["token"],stockTags=tags)
        assert unchanged["friends"][0]["reuseStock"] and not unchanged["offers"]
        assert len(post("overview",viewer["token"])["offers"])==1
        request = dict(id=part["id"],owner=owner["user"]["id"],kind="stock",qty=7,requestId=uuid4().hex)
        first = post("pickup",viewer["token"],**request)
        assert first["state"]=="completed" and post("pickup",viewer["token"],**request)["replayed"]
        assert post("my_stock",token)["quantity"]==5
        assert post("overview",viewer["token"],stockTags=tags)["offers"][0]["available"]==5
        post("sync_ack",token,origin=source,ids=[first["id"]])
        assert not post("overview",token)["pickupSync"]
        with closing(app.extensions["friend_hub"].connect()) as db:
            assert db.execute("PRAGMA quick_check").fetchone()[0]=="ok"
    print("PASS 5.2.4 isolated portal, pairing, category, conditional read, old client, opt-in, pickup, replay and sync")


if __name__=="__main__":
    main()
