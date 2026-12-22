"""桌面端社交接口。个人 Excel 不会传给好友服务。"""
from pathlib import Path
import hashlib
import json
from werkzeug.security import check_password_hash, generate_password_hash
import httpx
import re
import secrets
import ssl
import threading
import time
import uuid
from urllib.parse import urlsplit

from flask import Blueprint, current_app, request, g
from api import body, ctx, ok, fail
from community.hub import Hub, num
from warehouse import sharing, tables, workspace, device, live_stock, transaction, shared_view
from warehouse.inventory import Op, OpError
from warehouse.util import identity

bp=Blueprint("social",__name__)
_paired_lock=threading.Lock()


def session_lock(s):
    return s.setdefault("_gate", threading.RLock())


def check_active(s):
    key = request.headers.get("X-TP-Session", "")
    if (current_app.extensions.get("social_sessions", {}).get(key) is not s or
            s["expires"] <= time.time()):
        raise ValueError("账户已过期，请重新登录")


def _dispose(s):
    if s:
        s.pop("_view", None)
        client = s.pop("_client", None)
        if client:
            client.close()


class Unavailable(ValueError):
    """服务暂时离线，不影响读取已打开的本机仓库。"""



def _url(raw):
    u=urlsplit(str(raw).strip())
    if not raw:
        return "", True
    if u.username or u.password or u.query or u.path not in ("", "/") or not u.hostname:
        raise ValueError("请填写服务根地址")
    local=u.hostname in ("localhost","127.0.0.1","::1")
    if u.scheme!="https" and not (local and u.scheme=="http"):
        raise ValueError("跨设备连接必须使用 HTTPS 地址")
    verify=True
    if u.fragment:
        if u.scheme!="https" or not re.fullmatch("[a-fA-F0-9]{64}",u.fragment):
            raise ValueError("请完整粘贴含证书指纹的邀请地址")
        try:
            pem=ssl.get_server_certificate((u.hostname,u.port or 443),timeout=5)
        except OSError as e:
            raise Unavailable("无法连接好友服务，请检查地址和服务状态") from e
        fp=hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
        if not secrets.compare_digest(fp,u.fragment.lower()):
            raise ValueError("证书与邀请不符，请向服务创建者重新核对")
        verify=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        verify.load_verify_locations(cadata=pem)
    return f"{u.scheme}://{u.netloc}", verify


def _run(session, action, payload):
    if not session["url"]:
        return Hub(session["hub"]).run(action,payload,session.get("token",""))
    headers={}
    if session.get("token"):
        headers["Authorization"]="Bearer "+session["token"]
    try:
        # 每个已经登录的会话独享连接池和证书信任。不在连接池上设置身份头，不重放写请求。
        client=session.get("_client")
        if client is None:
            client=httpx.Client(verify=session["verify"],trust_env=False,follow_redirects=False,
                                limits=httpx.Limits(max_connections=4,max_keepalive_connections=2,keepalive_expiry=35))
            if session.get("uid"):
                session["_client"]=client
        try:
            timeout=5 if action in ("identity","overview","paired_status","logout") else 20
            r=client.post(session["url"]+"/v1/"+action,json=payload,headers=headers,timeout=timeout)
            if r.status_code in (408,425,429) or r.status_code>=500:
                raise Unavailable("共享站暂时繁忙，请稍后重试")
            result=r.json()
            if not isinstance(result,dict):
                raise Unavailable("共享站暂时未响应")
        finally:
            if not session.get("uid"):
                client.close()
    except (httpx.HTTPError,ValueError) as e:
        raise Unavailable("好友服务暂不可用，请核对地址、证书与网络后刷新") from e
    if not result.get("ok"):
        raise ValueError(str(result.get("error") or "连接失败")[:180])
    return {k:v for k,v in result.items() if k!="ok"}


def _trusted_device():
    # 桌面桥或本机备用界面。同一站点的 JSON 表单才能使用保存到本机的登录。
    if not device.can_remember():
        return False
    if request.environ.get("tuangparts.desktop") is True:
        return True
    host = "127.0.0.1:" + str(request.environ.get("SERVER_PORT", ""))
    return (request.remote_addr == "127.0.0.1" and request.host == host and
            request.headers.get("Origin") == "http://" + host and request.is_json)


def _saved_endpoint(saved):
    url = saved["url"]
    pin = saved.get("pin")
    return url + ("#" + pin if pin else "")


def _revoke_saved(saved):
    if not saved:
        return
    try:
        url, verify = _url(_saved_endpoint(saved))
        _run(dict(url=url,verify=verify,token=saved["remember"]["token"]),"logout",{})
    except (ValueError,OSError):
        pass


def _resume_identity(saved, session):
    app = current_app.config["APP_DIR"]
    root = g.base_root
    ticket = saved["remember"]
    session["token"] = ticket["token"]
    try:
        result = _run(session,"identity",{})
    except ValueError as e:
        # 只在服务明确判定会话过期时解绑。断网、限流和服务重启都保留本地登录。
        if str(e) == "登录已过期，请重新登录":
            with transaction.local(root):
                device.forget_login(app, root, saved)
        raise
    if (result.get("instance") != saved["instance"] or
            (result.get("user") or {}).get("id") != saved["uid"]):
        raise ValueError("服务与本机账号不匹配，请重新登录")
    result["token"] = ticket["token"]
    return result


def profile_id(instance, url, uid):
    """不同局域网地址连到同一服务时，始终打开同一账号仓库。"""
    return hashlib.sha256(((instance or url or "local")+"/"+uid).encode()).hexdigest()[:40]


def _local_key(root,pid):
    if not re.fullmatch("[a-f0-9]{40}",pid):
        raise ValueError("请选择本机离线仓库")
    return Path(root)/".accounts"/pid/".local-access.json"


def _available(root):
    result=[]
    for f in (Path(root)/".accounts").glob("*/.local-access.json"):
        if not re.fullmatch("[a-f0-9]{40}",f.parent.name):
            continue
        try:
            d=json.loads(f.read_text("utf8"))
            result.append(dict(id=f.parent.name,handle=d["user"]["handle"],server=d["server"]))
        except (ValueError,KeyError,TypeError,OSError):
            continue
    return result


def _offline_login(root,pid,password):
    path=_local_key(root,pid)
    if not path.is_file() or not 8<=len(password)<=128:
        raise ValueError("请选择已启用的仓库，输入 8 到 128 位离线口令")
    d=json.loads(path.read_text("utf8"))
    if not check_password_hash(d["password"],password):
        raise ValueError("本机离线口令错误")
    user=dict(d["user"],offline=True,remote=True,server=d["server"])
    if user.get("primary") and not device.matches(device.site(current_app.config["APP_DIR"],root),d["server"],d.get("instance"),user["id"]):
        raise ValueError("请使用原登录目录和服务打开主仓库")
    key=secrets.token_urlsafe(32)
    sessions=current_app.extensions.setdefault("social_sessions",{})
    sessions[key]=dict(profile=pid,uid=user["id"],user=user,root=root,url=d["server"],
                       instance=d.get("instance",""),offline=d["generation"],expires=time.time()+43180)
    return ok(session=key,user=user)


def profile(root):
    g.base_root=root
    sessions=current_app.extensions.setdefault("social_sessions",{})
    key=request.headers.get("X-TP-Session","")
    if not key:
        return root
    s=sessions.get(key)
    if not s or time.time()>s["expires"] or s["root"]!=root:
        _dispose(sessions.pop(key,None))
        raise ValueError("账户已过期，请重新登录")
    if s.get("offline"):
        keyfile=_local_key(root,s["profile"])
        if not keyfile.exists() or json.loads(keyfile.read_text("utf8")).get("generation")!=s["offline"]:
            _dispose(sessions.pop(key,None))
            raise ValueError("账户已过期，请重新登录")
    g.social=s
    if s["user"].get("primary"):
        return root
    return str(Path(root)/".accounts"/s["profile"])


def _pending(local):
    return [dict(id=oid,kind=kind,name=local["shares"][oid]["public"]["name"],
                 qty=local["shares"][oid]["public"]["qty"])
            for oid,kind in local.get("outbox",{}).items()]


def _settle_completed(d, local, result, uid):
    """已交接的物料在转入时已扣除，只清理全部交付的本地记录。保留待同步事务。"""
    shares=local.get("shares",{})
    if not shares or result.get("offline"):
        return
    sent={}
    for row in result["loans"]:
        if row["owner"]==uid and row["state"]=="completed" and row.get("mode")=="share":
            oid=row["offer"]
            sent[oid]=sent.get(oid,0)+row["qty"]
    finished=[oid for oid,qty in sent.items() if oid in shares and oid not in local.get("outbox",{})
              and qty==shares[oid]["public"]["qty"]]
    if finished:
        for oid in finished:
            del shares[oid]
        workspace.save(d,local)


def _save_view(d,s,data):
    # 未变化的离线许可定期续期。撤权、可见字段和数量变化时立即替换副本。
    key=sharing.signature([
        [[f.get(k) for k in ("id","state","display","handle","received")] for f in data["friends"]],
        [[o.get(k) for k in ("id","owner","available","sub","kind",*sharing.FIELDS)] for o in data["offers"]]
    ])
    last,stamp=s.get("_saved",("",0))
    if key==last and 0<=time.time()-stamp<60 and (Path(d)/sharing.CACHE).exists():
        return
    try:
        sharing.remember(d,s["uid"],data)
        s["_saved"]=(key,time.time())
    except OSError:
        data["warning"]="本机无法更新好友离线副本，请检查数据目录权限"


def _overview(d, s, force=False, sync=True, cached=False):
    previous=shared_view.current(s)
    data=None
    if not s.get("offline") and not cached:
        try:
            data=_run(s,"overview",{"stockTags":{} if force else shared_view.tags(s)})
            shared_view.expand(data,previous)
        except Unavailable as e:
            offline=str(e)
        except ValueError:
            s.pop("_view",None)
            s.pop("_saved",None)
            with transaction.local(d):
                sharing.discard(d)
            raise
    else:
        offline="正在连接共享站，先显示本机副本" if cached else "当前使用本机离线口令，重新登录好友服务后可处理共享申请"
    check_active(s)
    ack,source,snap=[], "", None
    with transaction.local(d):
        if data is None:
            data=dict(sharing.recall(d,s["uid"]),offline=offline)
        else:
            events=data.pop("pickupSync",[])
            blocked=set()
            if sync and events:
                ack,issues,changed,blocked=live_stock.reconcile(d,events)
                data.update(stockChanged=changed,syncIssues=issues)
                source=sharing.origin(d)
            _save_view(d,s,data)
        meta=data.pop("catalog",None)
        if meta:
            same=meta["origin"]==sharing.origin(d)
            if same and sync:
                try:
                    candidate,skipped=sharing.catalog(d,meta["level"],meta["signature"])
                    if not data.get("categorizedStock"):
                        for row in candidate["items"]:
                            row.pop("sub",None)
                    if blocked:
                        candidate["items"]=[r for r in candidate["items"] if r["id"] not in blocked]
                    if force or sharing.signature(candidate["items"])!=meta["signature"] or time.time()-meta["stamp"]>=60:
                        snap=candidate
                    if skipped:
                        data["warning"]=f"{skipped} 行名称缺失或字段过长，未包含在共享库存中"
                except (ValueError,OSError) as e:
                    data["warning"]="我的库存暂未更新。"+str(e)
        if sync:
            local=workspace.read(d)
            _settle_completed(d,local,data,s["uid"])
            data["pending"]=_pending(local)
            for x in data["offers"]:
                x["local"]=x["id"] in local.get("shares",{})
        prepared=shared_view.prepare(d,s,data)
    view=shared_view.project(*prepared)
    check_active(s)
    s["_view"]=view
    data.update(shared_view.summary(view))
    # 对账及待发送的快照已在同一个仓库事务中确定。回执和上传使用原版本号防止覆盖新领用。
    try:
        for i in range(0,len(ack),500):
            _run(s,"sync_ack",dict(ids=ack[i:i+500],origin=source))
    except (ValueError,OSError):
        data["warning"]="本机已登记领用，服务器回执待重试。下次刷新不会重复扣减。"
    if meta:
        if snap is not None:
            try:
                meta=_run(s,"snapshot",snap)["catalog"]
            except (ValueError,OSError) as e:
                data["warning"]="我的库存暂未更新。"+str(e)
        data["catalog"]=dict(stamp=meta["stamp"],level=meta["level"],local=same,private=meta.get("private",False),
                             revision=meta["signature"])
    return data


def _grant(d, s, b):
    viewer=b.get("id","")
    level=b.get("level")
    if type(level) is not int or level not in range(4):
        raise ValueError("请选择权限")
    data=_run(s,"overview",{})
    f=next((f for f in data["friends"] if f["id"]==viewer and f["state"]=="friends"),None)
    if not f or f["given"]["rev"]!=b.get("rev",""):
        raise ValueError("好友权限已改变，请刷新后再试")
    if b.get("pickup") and "pickup" not in f["given"]:
        raise ValueError("请升级好友服务后再开放直接领用")
    payload=dict(id=viewer,level=level,cache=b.get("cache",False),rev=f["given"]["rev"],pickup=b.get("pickup",False))
    if level>=2 and level>f["given"]["level"]:
        meta=data.get("catalog") or {}
        target=max(level,meta.get("level",0))
        snap,_=sharing.catalog(d,target,meta.get("signature",""))
        if meta and snap["origin"]!=meta["origin"]:
            raise ValueError("请在最初共享库存的设备上扩大权限")
        # 确认时核对预览，避免将其他窗口刚新增的物料意外纳入首次授权。
        view=b.get("preview")
        if view and view!=sharing.signature(sharing.catalog(d,level)[0]["items"]):
            raise ValueError("可共享库存已变化，请重新查看后再授权")
        payload.update(snap)
    result=_run(s,"grant",payload)
    return ok(grant=result["grant"])


def _match_friends(d, s, needs, local_only=False, combined=False):
    """仅向服务拉取可见物料。私有项目内容只在当前设备做比较。"""
    from warehouse.lookup import candidates
    from warehouse.planning import _split
    from warehouse.withdraw_match import offer_fit
    if not isinstance(needs,list) or not 1<=len(needs)<=3000:
        raise ValueError("请选择 1 到 3000 行需要查找的物料")
    view = shared_view.current(s) if local_only else None
    if local_only:
        offers = (view["rows"] if combined else view["offers"]) if view else []
        shared = dict(offers=offers, offline="离线副本" if view and view["offline"] else "",
                      expires=view["until"] if view and view["offline"] else 0,
                      saved=view["saved"] if view else 0)
    else:
        shared = _overview(d,s,sync=False)
    choices = [x for x in shared["offers"] if x["owner"]!=s["uid"] and x.get("available",1)>0]
    owners = {(x["owner"], x["id"]):x for x in choices}
    rows,report=[],[]
    for need,matched in zip(needs,candidates(choices,needs)):
        options=[]
        review=0
        ask=[]
        for x in matched:
            rank=offer_fit(need,x)["rank"]
            if rank==1:
                review+=1
            if rank!=0:
                continue
            if "available" not in x:
                ask.append(dict(owner=x["display"],handle=x["handle"]))
                continue
            options.append(dict(subcat="好友",key=[x["owner"],x["id"]],qty=x["available"],name=x["name"],location=x["display"]))
        options.sort(key=lambda x:(owners[tuple(x["key"])].get("kind")=="stock",-x["qty"],x["key"]))
        rows.append(dict(unit=num(need.get("qty")),eligible=options))
        report.append(dict(review=review,ask=ask))
    for entry,alloc in zip(report,_split(rows,1)):
        entry.update(available=alloc["allocated"],missing=alloc["missing"],offers=[
            dict(owner=p["location"],handle=owners[tuple(p["key"])]["handle"],qty=p["qty"],
                 stock=owners[tuple(p["key"])].get("kind")=="stock") for p in alloc["picks"]])
        if local_only and combined and len(alloc["picks"])==1:
            entry["item"]=owners[tuple(alloc["picks"][0]["key"])]
    return ok(results=report,matched=sum(bool(r["available"] or r["ask"]) for r in report),
              covered=sum(r["missing"]==0 for r in report),offline=shared.get("offline",""),
              expires=shared.get("expires",0),saved=shared.get("saved",0))


def _restore(d,data,oid,reason,remaining=None):
    record=data["shares"][oid]
    op=Op(d,"入库",reason,"friends")
    op.flags["locked"]=True
    rows=record.get("rows") or [record]
    if remaining is not None and remaining!=record["public"]["qty"]:
        # 只有按单一库位转入的共享箱允许部分取回。定向共享只会整批完成或整批取消。
        if record.get("rows") or not 0<remaining<record["public"]["qty"]:
            raise ValueError("共享箱数量与本地不符，已暂停")
        rows=[dict(record,item=dict(record["item"],qty=str(remaining)))]
    # 先放回有明确位置的行，空库位不会被误作缺失信息补到新库位。
    for pick in sorted(rows,key=lambda x:not x["item"].get("location")):
        op.add(pick["sub"],pick["item"])
    data["outbox"].pop(oid)
    data["shares"].pop(oid)
    op.state=data
    op.commit()


def _direct(d,s,b,preview=False):
    source=sharing.origin(d)
    lid=b.get("id")
    mode=b.get("mode","loan")
    detail=_run(s,"direct_detail",dict(id=lid,origin=source,mode=mode))
    if mode!=detail.get("mode","loan"):
        raise ValueError("请重新核对共享方式")
    oid=detail["offer"]
    op=Op(d,"出库",("直接共享给 @" if mode=="share" else "临时借给 @")+detail["handle"],"friends")
    data=op.aux()
    if oid in data.get("shares",{}):
        raise ValueError("请先处理该物料的待同步操作")
    rows,digest=sharing.pick(d,source,detail)
    if preview:
        return ok(digest=digest,mode=mode,picks=[dict(sub=x["sub"],location=x["item"].get("location",""),qty=x["qty"]) for x in rows])
    if b.get("digest")!=digest:
        raise ValueError("取料库位已变化，请重新核对")
    for pick in rows:
        op.adjust(pick["sub"],pick["key"],-pick["qty"])
    public={k:detail[k] for k in (*sharing.FIELDS,"qty")}
    receipt=dict(id=lid,offer=oid,origin=source,commitment=uuid.uuid4().hex,mode=mode)
    data.setdefault("shares",{})[oid]=dict(rows=rows,public=public,receipt=receipt)
    data.setdefault("outbox",{})[oid]="direct"
    op.flags["locked"]=True
    op.commit()
    return oid


def _sync(d,s,oid):
    data=workspace.read(d)
    job=data.get("outbox",{}).get(oid)
    if not job:
        raise ValueError("未找到本地事务")
    record=data["shares"][oid]
    if job in ("publish","direct"):
        payload=dict(record["public"] if job=="publish" else record["receipt"])
        if sharing.origin(d):
            meta=_run(s,"overview",{}).get("catalog")
            change=live_stock.transfer_limit(d,record["public"],meta)
            if change:
                payload["stockChange"]=change
        result=_run(s,job,payload)
        if result.get("accepted") is False and result.get("stockChanged"):
            _restore(d,data,oid,"好友已先领用，撤回本次转出")
            return "另一笔领用先到，本次转出已撤回。请刷新库存再试。"
        if job=="direct":
            if result.get("accepted") is False:
                _restore(d,data,oid,"申请已取消，放回原库位")
                return "申请已失效，物料已放回原库位"
            if result.get("accepted") is not True:
                raise ValueError("尚未确认对方的申请状态")
        data["outbox"].pop(oid)
        workspace.save(d,data)
    elif job=="withdraw":
        r=_run(s,"withdraw",{"id":oid,"partial":True})
        qty,sent=r.get("qty"),r.get("shared",0)
        if (r.get("id")!=oid or type(qty) is not int or type(sent) is not int or min(qty,sent)<0
                or qty+sent!=record["public"]["qty"]):
            raise ValueError("共享箱数量与本地不符，已暂停")
        if not qty:
            del data["outbox"][oid],data["shares"][oid]
            workspace.save(d,data)
            return "这批物料已全部共享，未增加库存"
        _restore(d,data,oid,"从共享箱取回剩余物料",qty)
        return f"已放回原库位 {qty} 件"
    else:
        raise ValueError("未识别的待同步操作")
    return "共享箱已同步" if job!="direct" else "已同意共享，请与好友交接"


def _paired_sync(root,conf,b):
    # 服务器慢或离线时不阻塞搜索和出入库，仅生成本地清单时持有仓库锁。
    paired=dict(url=conf["url"],verify=True,token=conf["key"])
    ident=dict(instance=conf["instance"])
    with _paired_lock:
        status=_run(paired,"paired_status",ident)
        meta=status.get("catalog")
        skipped=0
        if b.get("enabled") is False:
            status=_run(paired,"paired_stock",dict(ident,enabled=False))
        elif meta or b.get("enabled") is True:
            with transaction.writer(root):
                snap,skipped=live_stock.own_snapshot(root,meta)
            if not meta or meta["signature"]!=sharing.signature(snap["items"]):
                status=_run(paired,"paired_stock",dict(snap,**ident))
    return ok(enabled=bool(status["catalog"]),stamp=(status["catalog"] or {}).get("stamp"),
              count=status["count"],quantity=status["quantity"],skipped=skipped)


@bp.post("/api/social/<action>")
def handle(action):
    b=body()
    sessions=current_app.extensions.setdefault("social_sessions",{})
    app=current_app.config["APP_DIR"]
    if action=="device":
        conf=device.site(app,g.base_root)
        trusted=_trusted_device()
        saved=device.remembered(app,g.base_root) if trusted else None
        return ok(server=conf.get("url",""),setup=bool(conf.get("key")),primary=bool(conf.get("uid")),
                  saved=bool(saved),savedPrimary=bool(saved and saved["primary"]),canRemember=trusted,
                  suggested="" if conf else device.suggested_site(app))
    if action=="paired_sync":
        if request.environ.get("tuangparts.desktop") is not True or g.get("social"):
            return fail("仅支持已配对的原电脑")
        conf=device.site(current_app.config["APP_DIR"],g.base_root)
        if not conf.get("key") or conf.get("uid"):
            return fail("请先登录站主账号")
        return _paired_sync(g.base_root,conf,b)
    if action in ("local_list","local_open"):
        if g.get("social"):
            return fail("请先退出当前账号")
        if action=="local_list":
            return ok(profiles=_available(g.base_root))
        return _offline_login(g.base_root,str(b.get("id","")),str(b.get("passphrase","")))
    if action=="forget":
        if not _trusted_device():
            return fail("请通过本机工作台管理登录状态")
        saved=device.remembered(app,g.base_root)
        if device.forget_login(app,g.base_root,saved):
            _revoke_saved(saved)
        return ok()
    if action in ("login","register","resume"):
        old=g.get("social")
        switching=(old and not old.get("url") and not old.get("offline") and
                   action in ("login","register") and b.get("switchFromLocal") is True and
                   not b.get("enroll"))
        if old and not switching:
            return fail("请先退出当前账号")
        if b.get("switchFromLocal") and not switching:
            return fail("请从当前本机账号重新打开连接窗口")
        cfg=device.site(app,g.base_root)
        trusted=_trusted_device()
        previous=device.remembered(app,g.base_root) if trusted else None
        resume=action=="resume"
        if resume and not previous:
            return fail("本机没有保持登录的账号")
        endpoint=_saved_endpoint(previous) if resume else str(b.get("server") or "").strip()
        url,verify=_url(endpoint)
        if not url and (switching or b.get("requireRemote") is True or b.get("invite")):
            return fail("请填写共享站地址或粘贴完整的邀请链接")
        s=dict(url=url,verify=verify,hub=str(Path(g.base_root)/".friends"),root=g.base_root)
        payload={k:b.get(k) or "" for k in ("handle","display","password","invite")}
        enroll=b.get("enroll") is True
        if enroll:
            if (not cfg.get("key") or cfg["url"]!=url or verify is not True or
                action!="register" or not url.startswith("https://")):
                return fail("请回到配对的原电脑和服务开通站主账号")
            payload["invite"]=cfg["key"]
        remember=bool(trusted and url.startswith("https://") and (resume or b.get("remember") is True))
        if resume:
            result=_resume_identity(previous,s)
        else:
            if remember:
                payload["remember_device"]=True
            result=_run(s,action,payload)
        is_admin=result["user"].get("admin") is True
        result["user"]={k:result["user"][k] for k in ("id","handle","display","code")}
        uid=result["user"]["id"]
        if not re.fullmatch("[a-f0-9]{32}",uid):
            raise ValueError("服务未返回有效账号")
        instance=result.get("instance","")
        if cfg and url==cfg["url"]:
            if instance!=cfg["instance"] or verify is not True:
                return fail("好友服务身份与本机配对记录不一致")
            if is_admin and cfg.get("key") and (enroll or action=="login"):
                device.pair(current_app.config["APP_DIR"],g.base_root,cfg,uid)
                cfg=device.site(current_app.config["APP_DIR"],g.base_root)
        primary=is_admin and device.matches(cfg,url,instance,uid)
        if resume:
            if primary != previous["primary"] or device.remembered(app,g.base_root)!=previous:
                return fail("本机账号设置已更新，请重新登录")
        else:
            # 不支持长期会话的旧服务仍能正常登录，不能把它的普通会话当成 30 天授权。
            remember=bool(remember and instance and result.get("expires") and
                          (result.get("remembered") is True or
                           (primary and result["expires"] > time.time()+86400)))
            if remember:
                saved=dict(url=url,instance=instance,uid=uid,primary=primary,
                           remember=dict(token=result["token"],expires=result["expires"]))
                if verify is not True:
                    saved["pin"]=urlsplit(endpoint).fragment
                try:
                    device.save_login(app,g.base_root,saved)
                except OSError:
                    # 已经注册或登录成功。设备上不能保存时不重发注册，不在磁盘上明文回退。
                    remember=False
                    if previous:
                        device.forget_login(app,g.base_root,previous)
            elif previous and url:
                device.forget_login(app,g.base_root,previous)
            if previous and url and previous["remember"]["token"]!=result["token"]:
                _revoke_saved(previous)
        result["user"].update(primary=primary,admin=is_admin,remote=bool(url),remembered=remember)
        s["instance"]=instance
        key=secrets.token_urlsafe(32)
        end=float(result.get("expires") or (time.time()+43200)) if remember else time.time()+43200
        s.update(token=result["token"],user=result["user"],expires=min(end-20,time.time()+30*86400),
                 profile=profile_id(instance,url,uid),uid=uid)
        sessions[key]=s
        if switching:
            # 保留当前档案直到远端登录成功。两个仓库独立，绝不在切换时搬移库存。
            sessions.pop(request.headers.get("X-TP-Session",""),None)
            try:
                _run(old,"logout",{})
            except (ValueError,OSError):
                pass
            _dispose(old)
        return ok(session=key,user=dict(result["user"],server=url),invited=result.get("invited") is True)
    s=g.get("social")
    if not s:
        return fail("请先登录好友账号")
    if action=="logout":
        sessions.pop(request.headers.get("X-TP-Session",""),None)
        if s.get("offline"):
            saved=device.remembered(app,g.base_root)
            if (saved and saved["uid"]==s["uid"] and saved["url"]==s["url"] and
                    saved["instance"]==s.get("instance") and device.forget_login(app,g.base_root,saved)):
                _revoke_saved(saved)
            _dispose(s)
            return ok()
        if s["user"].get("remembered"):
            saved=device.remembered(app,g.base_root)
            if saved and saved["remember"]["token"]==s.get("token"):
                device.forget_login(app,g.base_root,saved)
        try:
            _run(s,"logout",{})
        except ValueError:
            pass
        finally:
            _dispose(s)
        return ok()
    d=ctx().data_dir
    if s.get("offline") and action not in ("overview","cached","match","match_local"):
        return fail("离线仓库仅支持查看授权副本，请登录好友服务后再申请共享")
    if action in ("local_status","local_set","local_disable"):
        if not s.get("url"):
            return fail("仅连接好友服务的账号需要设置离线口令")
        path=_local_key(s["root"],s["profile"])
        if action=="local_set":
            from warehouse.transaction import replace
            phrase=str(b.get("passphrase",""))
            if not 8<=len(phrase)<=128:
                return fail("离线口令应有 8 到 128 位")
            data=dict(user=s["user"],server=s["url"],instance=s.get("instance",""),generation=uuid.uuid4().hex,
                      password=generate_password_hash(phrase,method="scrypt"))
            replace(path,json.dumps(data,ensure_ascii=False).encode())
        elif action=="local_disable":
            path.unlink(missing_ok=True)
        return ok(enabled=path.is_file())
    if action in ("overview","cached"):
        result=_overview(d,s,bool(b.get("force")),cached=action=="cached")
        from warehouse.withdraw_match import offer_fit
        for x in result["offers"]:
            if isinstance(b.get("need"),dict) and b["need"].get("name"):
                x["fit"]=offer_fit(b["need"],x)
            else:
                x.pop("fit",None)
        return ok(**result,server=s["url"])
    if action=="my_stock":
        return ok(**_run(s,action,{}))
    if action=="private_stock":
        if type(b.get("enabled")) is not bool:
            return fail("请选择是否开启私有云库存")
        meta=_run(s,"overview",{}).get("catalog")
        if meta and meta["origin"]!=sharing.origin(d):
            return fail("请在原仓库调整同步设置")
        payload,skipped=live_stock.own_snapshot(d,meta) if b["enabled"] else (dict(enabled=False),0)
        return ok(**_run(s,action,payload),skipped=skipped)
    if action=="pickup":
        payload={k:b.get(k) for k in ("kind","id","owner","qty","note","requestId")}
        payload["mode"]=b.get("mode","share")
        if (s.get("_view") or {}).get("offline"):
            return fail("当前显示离线副本，请联网刷新后再领用")
        from warehouse import project_credit
        entry = project_credit.prepare(d, s, b["projectBinding"], payload) if b.get("projectBinding") else None
        result=_run(s,action,payload)
        if entry:
            try:
                result["credited"] = project_credit.record(d, result, entry)
            except (OSError, ValueError):
                result["credited"] = False
            if not result["credited"]:
                result["message"] = "好友端已登记，本机未抵扣项目。请核对共享记录，勿重复领用。"
        s.pop("_view",None)
        s.pop("_saved",None)
        sharing.discard(d)
        return ok(**result)
    if action=="read_pickups":
        return ok(**_run(s,action,dict(ids=b.get("ids"))))
    if action=="notify_pickups" and request.environ.get("tuangparts.desktop") is True:
        from warehouse.desktop_alert import deliver
        return ok(delivered=deliver("好友有新的领用记录，点击查看共享明细。",friends=True))
    if action in ("invite_create","invite_list","invite_revoke"):
        if not s["user"].get("admin") or not s["url"]:
            return fail("仅站主可以创建注册邀请")
        return ok(**_run(s,action,{"id":b.get("id","")}))
    if action in ("match","match_local"):
        return _match_friends(d,s,b.get("needs"),action=="match_local",b.get("combined") is True)
    if action=="grant_preview":
        level=b.get("level")
        if level not in (2,3):
            raise ValueError("请先选择普通库存的权限")
        snap,skipped=sharing.catalog(d,level)
        return ok(items=snap["items"],skipped=skipped,preview=sharing.signature(snap["items"]))
    if action=="grant":
        return _grant(d,s,b)
    if action=="pause":
        return ok(**_run(s,"pause",{}))
    if action=="apply":
        payload={k:b.get(k) for k in ("kind","id","owner","qty","note")}
        payload["mode"]=b.get("mode","share")
        return ok(**_run(s,"apply",payload))
    if action=="inquire":
        return ok(**_run(s,action,{k:b[k] for k in ("id","owner","qty","note","mode") if k in b}))
    if action=="direct_preview":
        return _direct(d,s,b,True)
    if action=="publish":
        op=Op(d,"出库","转入好友共享箱","friends")
        sub,key,qty=b.get("sub",""),b.get("key",[]),num(b.get("qty"))
        if sub==tables.UNCAT:
            raise OpError("请先归类物料")
        i=op._need(sub,key)
        row=op.rows(sub)[i]
        if list(identity(row))!=key:
            raise OpError("库位发生变化，请刷新")
        item=tables.item_from_row(sub,row)
        item["qty"]=str(qty)
        oid=uuid.uuid4().hex
        public=dict(id=oid,qty=qty,**{k:item[k] for k in ("name","brand","package","spec")})
        data=op.aux()
        data.setdefault("shares",{})[oid]=dict(sub=sub,item=item,public=public)
        data.setdefault("outbox",{})[oid]="publish"
        op.flags["locked"]=True
        op.adjust(sub,key,-qty)
        op.commit()
    elif action=="direct":
        oid=_direct(d,s,b)
    elif action=="withdraw":
        oid=b.get("id")
        data=workspace.read(d)
        if oid not in data.get("shares",{}) or oid in data.get("outbox",{}):
            raise OpError("请从原仓库取回，或先完成待同步操作")
        current=next((x for x in _run(s,"overview",{})["offers"] if x["id"]==oid and x["owner"]==s["uid"]),None)
        if not current or current["available"]!=current.get("remaining",current["total"]):
            raise OpError("尚有未完成的共享申请，暂时不能取回")
        data.setdefault("outbox",{})[oid]="withdraw"
        workspace.save(d,data)
    elif action=="retry":
        oid=b.get("id")
        if oid not in workspace.read(d).get("outbox",{}):
            return fail("该操作已同步或不属于此仓库，请刷新")
    elif action in ("add","accept","remove","request","approve","reject","cancel","receive","return","confirm","not_yet"):
        result=_run(s,action,{k:b[k] for k in ("id","code","qty","note","mode") if k in b})
        if action=="remove":
            s.pop("_view",None)
            s.pop("_saved",None)
            sharing.discard(d)
        return ok(**result)
    else:
        return fail("操作不存在")
    try:
        message=_sync(d,s,oid)
    except (ValueError,OSError,OpError) as e:
        return ok(pending=True,message=f"操作已保存在本机，请勿重复提交。请在待同步中重试。{e}")
    return ok(message=message)
