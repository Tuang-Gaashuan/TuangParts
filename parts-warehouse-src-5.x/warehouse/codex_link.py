"""只管理当前安装注册的只读 stdio 服务。开关与盘点在普通 Windows 用户权限下运行。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import tomllib
from urllib.parse import quote

from warehouse import settings
from warehouse.transaction import replace

_LOCK = threading.RLock()
PROMPTS = {
    "buy": "用 tuangparts 的 procurement_brief 和 workflow_plan 查我本机仓库（会复用 24h 已缓存的实时报价）。常规阻容/分立平替与算券已由本地 0-Token 引擎算好，请你重点帮我分析：被锁死的整盘/缺货/缺码项怎么找替代、哪些券有立创 9 折掉券风险、哪些凑单囤太多不划算。公开试算券不要当成已领，未核实的替代料不要自动选，只读不下单。",
    "stock":"用 tuangparts 的 inventory_summary 和 purchase_needs 盘点本机库存，讲清预留、可用、低库存和缺料。先查现有物料和可申请情况，再建议怎么买。只读，不修改数据。",
    "coupons":"用 tuangparts 的 coupon_opportunities 和 check_checkout 查我的已领券、快过期的券及匹配需求的公开券。按起购量、阶梯价、降价失券和运费门槛比较，增购后确实少花才建议凑单。不要领券、下单或修改任何数据。",
}


def _fingerprint(folder):
    return hashlib.sha256(os.path.normcase(str(Path(folder).resolve())).encode()).hexdigest()


def _grant(app):
    parent = Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")
    return parent/"TuangParts"/"integrations"/(_fingerprint(app)[:24]+".json")


def permission(app):
    p = _grant(app)
    try:
        d = json.loads(p.read_bytes())
        root = settings.resolve_data_dir(str(app))
        if d["root"] != _fingerprint(root) or not d.get("enabled"):
            return {}
        return d
    except (OSError,TypeError,ValueError,KeyError):
        return {}


def grant(app, enabled, locations=True, friends=False):
    p = _grant(app)
    if enabled:
        root = settings.resolve_data_dir(str(app))
        replace(p, json.dumps(dict(root=_fingerprint(root), enabled=True, locations=bool(locations),
                                   friends=bool(friends))).encode())
    else:
        p.unlink(missing_ok=True)


def command(app):
    if getattr(sys, "frozen", False):
        return [str((Path(app)/"TuangParts-MCP.exe").resolve()),"--mcp"]
    return [str(Path(sys.executable).resolve()), str((Path(app)/"app.py").resolve()),"--mcp"]


def config_path():
    return Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")/"config.toml"


def _config():
    p = config_path()
    raw = p.read_bytes() if p.exists() else b""
    try:
        entry = tomllib.loads(raw.decode("utf-8-sig")).get("mcp_servers",{}).get("tuangparts")
    except (ValueError, AttributeError) as e:
        raise ValueError("Codex 配置需要检查，未修改原文件") from e
    return raw, entry


def _same(entry, cmd):
    return bool(isinstance(entry,dict) and entry.get("command")==cmd[0] and entry.get("args",[])==cmd[1:])


def status(app):
    cmd = command(app)
    _, entry = _config()
    allow = permission(app)
    mine = _same(entry, cmd)
    return dict(installed=Path(cmd[0]).is_file(), configured=mine and entry.get("enabled",True) is True,
                conflict=entry is not None and not mine, allowed=bool(allow),
                locations=allow.get("locations",True), friends=allow.get("friends",False), command=cmd)


def configure(app, enabled, locations=True, friends=False):
    """只追加一份独立配置。不覆盖同名服务，不改已有服务器、模型和设置。"""
    with _LOCK:
        if not enabled:
            grant(app, False)
            return status(app)
        cmd = command(app)
        if not Path(cmd[0]).is_file():
            raise ValueError("请使用完整安装目录，缺少本机接口程序")
        raw, entry = _config()
        if entry is not None:
            if not _same(entry,cmd):
                raise ValueError("同名接口已指向另一目录，保留原配置")
            if not entry.get("enabled",True):
                raise ValueError("此接口已在 Codex 中停用，请到 MCP 设置启用")
        else:
            p=config_path()
            p.parent.mkdir(parents=True,exist_ok=True)
            cfg = ("\n[mcp_servers.tuangparts]\ncommand = "+json.dumps(cmd[0],ensure_ascii=False)
                   +"\nargs = "+json.dumps(cmd[1:],ensure_ascii=False)
                   +"\nstartup_timeout_sec = 20\ntool_timeout_sec = 90\n").encode()
            if not _same(tomllib.loads((raw+cfg).decode("utf-8-sig"))["mcp_servers"]["tuangparts"],cmd):
                raise ValueError("无法校验 MCP 设置")
            with p.open("a+b") as f:
                f.seek(0)
                if raw != f.read():
                    raise ValueError("Codex 配置刚刚发生变化，请重试")
                f.write(cfg)
                f.flush()
                os.fsync(f.fileno())
            if not _same(_config()[1],cmd):
                raise ValueError("未能确认 Codex 配置，请在 MCP 设置中查看")
        grant(app, True, locations, friends)
        return status(app)


def link(kind):
    if kind not in PROMPTS:
        raise ValueError("未知的提问类型")
    return "codex://new?prompt=" + quote(PROMPTS[kind],safe="")


def test(app):
    """完整验证本机 stdio 握手及真实盘点，不调用模型。"""
    if not permission(app):
        raise ValueError("请先允许本机库存查询")
    calls = [
        {"id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},
                                               "clientInfo":{"name":"TuangParts","version":"1"}}},
        {"method":"notifications/initialized"},
        {"id":2,"method":"tools/list"},
        {"id":3,"method":"tools/call","params":{"name":"inventory_summary","arguments":{}}},
    ]
    buf = b"".join(json.dumps({"jsonrpc":"2.0",**c}).encode()+b"\n" for c in calls)
    try:
        proc=subprocess.run(command(app), cwd=str(app), input=buf, capture_output=True, timeout=35,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        init, listing, check = [json.loads(x)["result"] for x in proc.stdout.splitlines() if x]
        if proc.returncode or init["serverInfo"]["name"]!="tuangparts" or check.get("isError"):
            raise ValueError()
        return dict(tools=len(listing["tools"]),summary=check["structuredContent"])
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        raise ValueError("本机接口未响应，检查程序目录、授权与数据路径后重试") from exc
