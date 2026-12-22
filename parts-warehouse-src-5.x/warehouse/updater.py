"""从指定仓库下载完整发布包。仅显式确认后启动安装向导，不强退、替换单个文件或修改库存。"""
from __future__ import annotations

import ctypes
import hashlib
import http.client
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
import zipfile

from warehouse import app_version as version

UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F2C9B1E-3D4A-4E8B-9C21-7A5D0E4B8F13}_is1"
HOSTS = {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com",
         "github-releases.githubusercontent.com"}
_LOCK = threading.Lock()
_TASK = threading.Lock()
_CANCEL = threading.Event()
_progress = {}
_ready = None
_wizard = None


def installed(app_dir):
    if os.name != "nt":
        return False
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, UNINSTALL) as key:
                location = winreg.QueryValueEx(key, "InstallLocation")[0]
            if location and Path(location).resolve() == app_dir and any(app_dir.glob("unins*.exe")):
                return True
        except (OSError, TypeError, ValueError):
            pass
    return False


def info(app_dir):
    app_dir = Path(app_dir).resolve()
    frozen = bool(getattr(sys, "frozen", False))
    exe = Path(sys.executable).resolve() if frozen else None
    mode = "source"
    if frozen:
        mode = "installed" if exe == app_dir/"TuangParts.exe" and installed(app_dir) else "portable"
    return dict(frozen=frozen, mode=mode, exe=str(exe or ""), dir=str(app_dir), dataDir=str(app_dir/"data"),
                folder_build=bool(frozen and (app_dir/"_internal").is_dir()), repository=version.REPOSITORY,
                release_url=version.RELEASE_PAGE)


def _trusted(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in HOSTS:
        raise ValueError("下载地址不属于 GitHub 发布服务")


class _GitHubRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _trusted(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(asset):
    _trusted(asset["url"])
    req = Request(asset["url"], headers={"User-Agent":version.AGENT, "Accept":"application/octet-stream"})
    return build_opener(_GitHubRedirects()).open(req, timeout=30)


def _expected(asset, assets):
    if asset["sha256"]:
        return asset["sha256"]
    sums = next((x for x in assets if x["name"]=="SHA256SUMS.txt"), None)
    if not sums or sums["size"] > 128*1024:
        raise ValueError("发布者未提供 SHA-256 校验值，请到发布页核对")
    with _open(sums) as res:
        raw = res.read(sums["size"] + 1)
    if len(raw) != sums["size"] or sums["sha256"] and hashlib.sha256(raw).hexdigest() != sums["sha256"]:
        raise ValueError("校验清单下载不完整或内容已变化")
    pattern = r"([a-fA-F0-9]{64})[ \t]+\*?" + re.escape(asset["name"])
    matches = [match[1].lower() for line in raw.decode("utf-8-sig", errors="replace").splitlines()
               if (match := re.fullmatch(pattern, line.strip()))]
    if len(matches) != 1:
        raise ValueError("校验清单中找不到唯一对应的安装包")
    return matches[0]


def _check_setup(path, release):
    """用 Windows 版本资源核对数字版本，拒绝被误传的旧安装包。"""
    dll = ctypes.WinDLL("version", use_last_error=True)
    buf = ctypes.create_unicode_buffer(str(path))
    size = dll.GetFileVersionInfoSizeW(buf, None)
    if not 0 < size <= 2**20:
        raise ValueError("无法识别安装包版本，请到发布页核对")
    blob = ctypes.create_string_buffer(size)
    ptr, length = ctypes.c_void_p(), ctypes.c_uint()
    if not dll.GetFileVersionInfoW(buf, 0, size, blob) or not dll.VerQueryValueW(
            blob, ctypes.c_wchar_p("\\"), ctypes.byref(ptr), ctypes.byref(length)) or length.value < 52:
        raise ValueError("安装包缺少有效版本信息")
    info = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint32))
    actual = (info[2] >> 16, info[2] & 65535, info[3] >> 16, info[3] & 65535)
    if info[0] != 0xFEEF04BD or actual != (*version._version_tuple(release), 0):
        raise ValueError("安装包版本与发布标签不符，已停止更新")


def _verify(path, mode, release, sha):
    if not path.is_file() or path.is_symlink():
        raise ValueError("找不到已下载的更新包，请重新下载")
    with path.open("rb") as f:
        if hashlib.file_digest(f,"sha256").hexdigest() != sha:
            raise ValueError("更新包 SHA-256 不匹配，已停止更新")
    if mode == "installed":
        _check_setup(path, release)
    else:
        try:
            with zipfile.ZipFile(path) as archive:
                if not {"TuangParts/TuangParts.exe","TuangParts/_internal/web/index.html"} <= set(archive.namelist()):
                    raise ValueError("便携包缺少程序文件")
        except zipfile.BadZipFile as e:
            raise ValueError("便携包无法读取") from e


def progress():
    with _LOCK:
        return dict(_progress)


def cancel():
    with _LOCK:
        if _progress.get("active"):
            _CANCEL.set()


def fetch(app_dir, release):
    global _ready
    mode = info(app_dir)["mode"]
    if mode == "source":
        raise ValueError("源码模式请到发布页获取新版本")
    if not _TASK.acquire(blocking=False):
        raise ValueError("另一个更新任务正在进行")
    temporary = None
    try:
        with _LOCK:
            _ready = None
            _CANCEL.clear()
            _progress.update(active=True, done=0, total=0)
        # 只接收要更新的版本号。下载地址、附件名与校验值重新取自固定仓库。
        latest = version.check_latest_release()
        if not latest["has_update"] or latest["latest_version"] != release:
            raise ValueError("可用版本已变化，请重新检查更新")
        suffix = "Setup.exe" if mode == "installed" else "Portable.zip"
        name = f"TuangParts-{release}-{suffix}"
        asset = next((a for a in latest["assets"] if a["name"] == name), None)
        if not asset:
            raise ValueError("暂时没有适用的完整更新包，请打开发布页")
        sha = _expected(asset, latest["assets"])
        folder = Path(os.getenv("LOCALAPPDATA") or tempfile.gettempdir()) / "TuangParts" / "updates" / release
        folder.mkdir(parents=True, exist_ok=True)
        target = folder/name
        total = asset["size"]
        with _LOCK:
            _progress.update(total=total)
        if _CANCEL.is_set():
            raise ValueError("已取消下载")
        with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as out:
            temporary = Path(out.name)
            with _open(asset) as response:
                while data := response.read(256*1024):
                    if _CANCEL.is_set():
                        raise ValueError("已取消下载")
                    if out.tell() + len(data) > total:
                        raise ValueError("下载大小不符，已停止更新")
                    out.write(data)
                    with _LOCK:
                        _progress.update(done=out.tell())
            if out.tell() != total:
                raise ValueError("下载不完整，请重新下载")
        _verify(temporary,mode,release,sha)
        if _CANCEL.is_set():
            raise ValueError("已取消下载")
        os.replace(temporary, target)
        temporary = None
        with _LOCK:
            _ready = (Path(app_dir).resolve(),mode,release,target,sha)
        return dict(name=name, mode=mode, version=release, sha256=sha, path=str(target))
    except (http.client.HTTPException, OSError) as e:
        raise ValueError("更新包下载失败，请检查网络和磁盘空间后重试") from e
    finally:
        with _LOCK:
            _progress.update(active=False)
        _TASK.release()
        if temporary:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def apply(app_dir, release):
    global _wizard
    if not _TASK.acquire(blocking=False):
        raise ValueError("更新任务正在进行，请稍后重试")
    try:
        mode = info(app_dir)["mode"]
        if not _ready or _ready[:3] != (Path(app_dir).resolve(),mode,release):
            raise ValueError("请先下载并校验适用的更新包")
        path, sha = _ready[3:]
        _verify(path,mode,release,sha)
        if mode == "portable":
            os.startfile(str(path.parent))
            return "folder"
        if _wizard is not None and _wizard.poll() is None:
            raise ValueError("安装向导已经打开")
        _wizard = subprocess.Popen([str(path), "/DIR="+str(app_dir)], cwd=str(path.parent), close_fds=True)
        return "wizard"
    except OSError as e:
        raise ValueError("无法打开更新包，请重新下载或到发布页获取") from e
    finally:
        _TASK.release()
