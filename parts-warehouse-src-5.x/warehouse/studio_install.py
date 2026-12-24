"""定位 PartsStudio。仅读取安装信息和公开发布清单，不迁移或打开项目数据库。"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import threading

LAUNCH_LOCK = threading.Lock()
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{8DD8DA5F-89C2-4D11-8195-F34CC158ECF6}_is1"
CALL = "skills/parts-workbench-shopping/scripts/call.mjs"


def installed():
    if os.name != "nt":
        return
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, UNINSTALL) as handle:
                value = winreg.QueryValueEx(handle, "InstallLocation")[0]
            if isinstance(value, str) and Path(value).is_absolute():
                yield Path(value)
        except OSError:
            pass
    if os.getenv("LOCALAPPDATA"):
        yield Path(os.environ["LOCALAPPDATA"]) / "Programs" / "PartsStudio"


def valid(base):
    return all((base / f).is_file() for f in ("launcher.mjs", "runtime/node.exe", CALL))


def setup(base):
    # 与工作台随附 client.mjs 的数据目录选择一致。
    return (base / "runtime/update-public.pem").is_file()


def release_info(base):
    base = Path(base)
    info = dict(version="", date="", revision="", build=None, catalogVersion="", packageId="",
                kind="desktop" if setup(base) else "portable")
    try:
        manifest = base / "发布清单.json"
        if manifest.stat().st_size > 256 * 1024:
            return info
        doc = json.loads(manifest.read_text("utf-8-sig"))
        if isinstance(doc, dict):
            for key, source, pattern in (("version", "version", r"[0-9][0-9a-zA-Z.+-]{0,48}"),
                                         ("date", "releaseDate", r"\d{4}-\d{2}-\d{2}"),
                                         ("revision", "revision", r"[a-zA-Z0-9_.-]{1,80}"),
                                         ("packageId", "catalogPackageId", r"[a-f0-9]{64}"),
                                         ("catalogVersion", "catalogVersion", r"[0-9][\d.]{0,30}")):
                value = doc.get(source)
                if isinstance(value, str) and re.fullmatch(pattern, value):
                    info[key] = value
            if type(doc.get("setupBuild")) is int and 1 <= doc["setupBuild"] <= 99999:
                info["build"] = doc["setupBuild"]
    except (OSError, ValueError, TypeError, RecursionError):
        pass
    return info


def catalog_matches(release, revision):
    expected = release["revision"]
    if not expected or not revision or revision == expected:
        return True
    # 安装版挂载的商品库在 revision 后附加商品包 ID 的前 12 位。
    package = release.get("packageId")
    return bool(package and revision == expected + "-" + package[:12])


def data_dir(base):
    if setup(base):
        if not os.environ.get("LOCALAPPDATA"):
            raise ValueError("无法定位当前 Windows 用户的 PartsStudio 数据目录")
        return Path(os.environ["LOCALAPPDATA"]) / "PartsStudio" / "data"
    return base / "data"


def identity(base):
    base = Path(base).resolve()
    # 绑定安装、数据目录与发布版本，防止换目录后继续提交旧的配单/收货单。
    raw = [os.path.normcase(str(base)), os.path.normcase(str(data_dir(base))), release_info(base)]
    return hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()


def _path(raw):
    value = str(raw or "").strip().strip('"')
    if not value:
        return None
    try:
        base = Path(value)
        if base.name.lower() == "partsstudio.exe":
            base = base.parent
        if not base.is_absolute():
            raise ValueError("请选择完整的 PartsStudio 软件目录")
        return base.resolve()
    except (OSError, RuntimeError):
        raise ValueError("无法访问这个 PartsStudio 目录") from None


def checked(raw):
    base = _path(raw)
    if not base or not valid(base):
        raise ValueError("未找到 PartsStudio 随包接口，请选择含 launcher.mjs 的软件目录")
    return base


def discover(c):
    config = c.settings.get("studio_dir") or ""
    env = os.getenv("PARTS_STUDIO_HOME")
    candidates = {}

    def add(raw, source, desktop=False):
        try:
            base = _path(raw)
            if not base or not valid(base) or base in candidates:
                return
            if desktop and (not setup(base) or not (base / "PartsStudio.exe").is_file()):
                return
            candidates[base] = dict(home=str(base), source=source, release=release_info(base),
                                    dataDir=str(data_dir(base)))
        except (ValueError, OSError):
            return

    add(env, "environment")
    # 显式空环境变量供独立测试禁用系统探测，避免连到正在使用的真实项目。
    if env != "":
        for base in installed():
            add(base, "installed", desktop=True)
    hint = Path(c.app_dir) / "parts-studio.txt"
    try:
        if hint.stat().st_size < 4096:
            add(hint.read_text(encoding="utf-8-sig").strip(), "hint")
    except (OSError, ValueError):
        pass
    auto = next(iter(candidates.values()), None)
    add(config, "custom")
    current = auto
    problem = ""
    # 手选目录或环境变量丢失时不隐式切换项目库。
    if config or env:
        try:
            selected = checked(config or env)
            current = candidates.get(selected)
        except ValueError as e:
            current, problem = None, str(e)
    if not current and not problem:
        problem = "未发现 PartsStudio，请在设置中选择软件目录"
    return dict(current=current, automatic=auto, candidates=list(candidates.values()), problem=problem)


def home(c):
    # 不必为每次采购查询扫描其他安装。
    path = c.settings.get("studio_dir") or os.getenv("PARTS_STUDIO_HOME")
    if path:
        return checked(path)
    result = discover(c)
    if not result["current"]:
        raise ValueError(result["problem"])
    return Path(result["current"]["home"])


def start(base):
    """官方启动器负责复用已有实例和数据初始化。只按需启动，不弹浏览器。"""
    with LAUNCH_LOCK:
        try:
            result = subprocess.run([str(base/"runtime/node.exe"), str(base/"launcher.mjs"), "--no-browser"],
                                    cwd=base, timeout=105, capture_output=True,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as e:
            raise ValueError("启动超时，首次准备商品库可能较慢，请稍后重试") from e
        except OSError as e:
            raise ValueError("无法启动 PartsStudio，请检查安装目录") from e
        if result.returncode:
            raise ValueError("PartsStudio 启动失败，请检查安装目录或端口，亦可从桌面打开再连接")
