"""站主配对与本机登录。绑定 Windows 用户、安装目录、仓库、HTTPS 服务和账号。"""
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from warehouse.sharing import _protect
from warehouse.transaction import replace

def _key(folder):
    return hashlib.sha256(os.path.normcase(str(Path(folder).resolve())).encode()).hexdigest()[:24]

def device_path(app):
    return Path(os.environ["LOCALAPPDATA"])/"TuangParts"/"devices"/(_key(app)+".bin")

def suggested_site(app):
    """好友版只携带公开根地址。它只能预填输入框，不能建立配对或自动登录。"""
    path = Path(app)/"friends-site.txt"
    try:
        if not path.is_file() or path.stat().st_size > 512:
            return ""
        addr = path.read_text("utf-8-sig").strip()
        if any(c.isspace() or ord(c)<32 or c in "\\?#@" for c in addr):
            return ""
        url = urlsplit(addr)
        if (url.scheme!="https" or not url.hostname or url.path not in ("","/") or
                url.port==0 or url.netloc.endswith(":") or not url.hostname.isascii()):
            return ""
        return "https://"+url.netloc.lower()
    except (OSError,ValueError):
        return ""

def site(app, root):
    if os.name!="nt" or not os.environ.get("LOCALAPPDATA"):
        return {}
    path=device_path(app)
    if not path.is_file():
        return {}
    try:
        d=json.loads(_protect(path.read_bytes(),True))
        addr=urlsplit(d["url"])
        if addr.scheme!="https" or not addr.hostname or not d["instance"]:
            return {}
        if d.get("root",_key(Path(app)/"data"))!=_key(root):
            return {}
        return d
    except (ValueError,TypeError,OSError,KeyError):
        return {}

def pair(app,root,config,uid,remember=None):
    record=dict(url=config["url"],instance=config["instance"],uid=uid,root=_key(root))
    if remember:
        record["remember"]=remember
    replace(device_path(app),_protect(json.dumps(record).encode()))

def matches(config,url,instance,uid):
    return bool(config and uid and config["url"]==url and config["instance"]==instance and config.get("uid")==uid)


def can_remember():
    return os.name == "nt" and bool(os.environ.get("LOCALAPPDATA"))


def login_path(app, root):
    # 好友登录独立存储。绝不能把好友变成机器配对的站主，也不能让 MCP 使用好友的身份。
    return device_path(app).parent / (_key(app) + "-" + _key(root) + ".login")


def remembered(app, root):
    if not can_remember():
        return None
    cfg = site(app, root)
    if cfg.get("uid") and cfg.get("remember"):
        # 兼容 5.2.3 以及站主单独授权的 MCP 只读接口。
        record = dict(url=cfg["url"], instance=cfg["instance"], uid=cfg["uid"],
                      primary=True, remember=cfg["remember"])
    else:
        try:
            record = json.loads(_protect(login_path(app, root).read_bytes(), True))
            if (not isinstance(record, dict) or record.get("primary") is not False or
                    record.get("app") != _key(app) or record.get("root") != _key(root)):
                return None
        except (ValueError, TypeError, OSError):
            return None
    ticket = record.get("remember")
    if (not all(isinstance(record.get(k), str) and record[k] for k in ("url", "uid", "instance")) or
            not record["url"].startswith("https://") or not isinstance(ticket, dict) or
            not isinstance(ticket.get("token"), str) or not ticket["token"] or
            type(ticket.get("expires")) not in (int, float)):
        return None
    return record


def save_login(app, root, record):
    """只在成功验证身份后替换自动登录账号。调用者持有本机事务锁。"""
    if not can_remember():
        raise ValueError("这台设备无法安全保存登录状态")
    cfg = site(app, root)
    path = login_path(app, root)
    if record["primary"]:
        if not matches(cfg, record["url"], record["instance"], record["uid"]):
            raise ValueError("本机账号设置已更新，请重新登录")
        path.unlink(missing_ok=True)
        pair(app, root, cfg, cfg["uid"], record["remember"])
    else:
        item = dict(record, app=_key(app), root=_key(root))
        replace(path, _protect(json.dumps(item).encode()))
        if cfg.get("remember"):
            pair(app, root, cfg, cfg["uid"])


def forget_login(app, root, expected):
    """只清除这次会话，较早的请求完成时不能清掉另一个窗口的新登录。"""
    if not expected or remembered(app, root) != expected:
        return False
    if expected["primary"]:
        pair(app, root, expected, expected["uid"])
    else:
        login_path(app, root).unlink(missing_ok=True)
    return True
