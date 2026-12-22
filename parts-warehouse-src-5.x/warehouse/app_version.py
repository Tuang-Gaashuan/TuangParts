"""TuangParts 自己的公开 GitHub 发行频道。只识别稳定版与正式发布附件。"""
from __future__ import annotations

import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

VERSION = "5.2.9"
REPOSITORY = "n0nazur4/TuangParts"
RELEASE_PAGE = f"https://github.com/{REPOSITORY}/releases"
RELEASES_URL = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=30"
AGENT = "TuangParts-update-check"
MAX_PACKAGE = 1024 ** 3
DIGEST = re.compile(r"[a-fA-F0-9]{64}")


def _version_tuple(value: str) -> tuple[int, ...]:
    match = re.fullmatch(r"v?(\d{1,5}\.\d{1,5}\.\d{1,5})", value or "")
    if not match:
        raise ValueError("版本标签格式无效")
    return tuple(int(part) for part in match[1].split("."))


def _assets(release, tag):
    version = tag.removeprefix("v")
    expected = {f"TuangParts-{version}-Setup.exe", f"TuangParts-{version}-Portable.zip", "SHA256SUMS.txt"}
    assets = []
    for item in release.get("assets") or []:
        if not isinstance(item, dict) or item.get("state", "uploaded") != "uploaded":
            continue
        name, size = item.get("name"), item.get("size")
        if not isinstance(name, str) or name not in expected or type(size) is not int or not 0 < size <= MAX_PACKAGE:
            continue
        url = f"{RELEASE_PAGE}/download/{tag}/{name}"
        if item.get("browser_download_url") != url:
            continue
        digest = str(item.get("digest") or "")
        if digest and not re.fullmatch("sha256:" + DIGEST.pattern, digest):
            continue
        if any(x["name"] == name for x in assets):
            raise ValueError("发行版包含同名附件，请到发布页核对")
        assets.append(dict(name=name, size=size, url=url, sha256=digest.removeprefix("sha256:").lower()))
    return assets


def describe(releases):
    if not isinstance(releases, list):
        raise ValueError("GitHub 返回了无法识别的版本列表")
    stable = []
    for r in releases:
        if not isinstance(r, dict) or r.get("draft") or r.get("prerelease"):
            continue
        try:
            parts = _version_tuple(r.get("tag_name"))
        except (ValueError, TypeError):
            continue
        if parts[0] >= 5:
            stable.append((parts,r))
    base = dict(current_version=VERSION, latest_version="", has_update=False, is_newer_than_release=False,
                published_at="", release_url=RELEASE_PAGE, release_notes="", assets=[], repository=REPOSITORY)
    if not stable:
        return dict(base, status="empty")
    latest, release = max(stable, key=lambda entry: entry[0])
    current = _version_tuple(VERSION)
    tag = release["tag_name"]
    base.update(latest_version=tag.removeprefix("v"), has_update=latest > current, is_newer_than_release=latest < current,
                status="available" if latest > current else "ahead" if latest < current else "current",
                release_url=f"{RELEASE_PAGE}/tag/{tag}", assets=_assets(release, tag),
                published_at=str(release.get("published_at") or "")[:32],
                release_notes=str(release.get("body") or "")[:5000].strip())
    return base


def check_latest_release(timeout: int = 12) -> dict:
    request = Request(RELEASES_URL, headers={"Accept":"application/vnd.github+json", "User-Agent":AGENT})
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(4 * 1024**2 + 1)
        if len(raw) > 4 * 1024**2:
            raise ValueError("GitHub 版本列表超出读取范围，请打开发布页查看")
        return describe(json.loads(raw))
    except HTTPError as e:
        if e.code in (403,429):
            raise ValueError("GitHub 暂时限制了检查频率，请稍后重试或打开发布页") from e
        raise ValueError(f"GitHub 暂不可用（HTTP {e.code}），请稍后重试") from e
    except (URLError, OSError) as e:
        raise ValueError("无法连接 GitHub，请检查网络后重试") from e
    except (json.JSONDecodeError, UnicodeError, RecursionError) as e:
        raise ValueError("GitHub 版本列表无法读取，请稍后重试") from e
