# -*- coding: utf-8 -*-
"""原地更新：让当前 exe 自己换掉自己（便携版）或调新安装包覆盖（安装版）。

Windows 上运行中的 exe 文件被锁，不能直接覆盖，所以做法是：
  1. 把动作写进一个临时 PowerShell 脚本；
  2. 用 `-WindowStyle Hidden` 起这个脚本（脱离当前进程）；
  3. 脚本等本进程退出 → 执行替换/安装 → 重新拉起程序；
  4. 本进程立刻退出（HTTP 响应已经写回前端）。

支持两种形态：
  · 便携单文件（onefile）：把新 exe 拷到旧位置，旧文件留一份 .old
  · 安装版（onedir）：静默运行新安装包（Inno Setup，`/VERYSILENT ... /DIR=<当前安装目录>`），再启动。
    4.0.2 之前的自制安装包不认这些参数，会弹出普通安装向导，手动点完即可。
"""
from __future__ import annotations

import os
import subprocess
import sys
import subprocess

from pathlib import Path


def info(app_dir: Path) -> dict:
    """当前运行形态与路径。"""
    app_dir = Path(app_dir)
    exe = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else None
    frozen = bool(getattr(sys, "frozen", False))
    internal = app_dir / "_internal"
    if not frozen:
        mode = "source"
    elif internal.is_dir():
        mode = "installed"      # onedir
    else:
        mode = "portable"       # onefile
    data = app_dir / "data"
    return {
        "frozen": frozen,
        "mode": mode,
        "exe": str(exe) if exe else "",
        "dir": str(app_dir),
        "dataDir": str(data),
    }


def _pe_ok(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"MZ"
    except OSError:
        return False


def _spawn_helper(bat: str) -> None:
    """把批处理写到临时目录并隐藏执行；`start` 负责拉起新实例（脱离本进程）。

    用 cmd 而不是 PowerShell：`start ""` 的分离语义更可靠，
    也不会因为 ExecutionPolicy/编码问题在中文路径上翻车。
    """
    import tempfile

    fd, path = tempfile.mkstemp(prefix="tuangparts-update-", suffix=".cmd")
    # cmd.exe 按 OEM 代码页（中文系统 = GBK）读批处理；UTF-8 写的中文路径会乱码、更新静默失败。
    # 路径里有 GBK 表示不了的字符时退回 UTF-8 + chcp 65001。
    bat = bat.replace("\r\n", "\n").replace("\n", "\r\n")  # 二进制写入，自己补 CRLF（cmd 遇到纯 LF 时 goto/标签会出错）
    try:
        data = bat.encode("oem")
    except (UnicodeEncodeError, LookupError):
        data = ("@chcp 65001>nul\r\n" + bat).encode("utf-8")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    subprocess.Popen(
        ["cmd.exe", "/c", path],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        startupinfo=si,
        close_fds=True,
        cwd=str(Path(path).parent),
    )


def _q(path: Path) -> str:
    return '"' + str(path) + '"'


def schedule_replace(target_exe: Path, new_exe: Path, pid: int) -> dict:
    """便携版：等本进程退出后，用新文件覆盖旧 exe 并重启。"""
    target_exe = Path(target_exe)
    new_exe = Path(new_exe)
    if not _pe_ok(new_exe):
        return {"ok": False, "error": "选中的文件不是可执行程序（.exe）"}
    if target_exe.resolve() == new_exe.resolve():
        return {"ok": False, "error": "新版文件和当前程序是同一个文件"}
    log = target_exe.parent / "logs" / "update.log"
    bat = f"""@echo off
setlocal
rem 等旧进程彻底退出（Windows 会锁住运行中的 exe）
:wait
tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul && (ping -n 2 127.0.0.1 >nul & goto wait)
ping -n 2 127.0.0.1 >nul
echo [%date% %time%] replace {target_exe} >> "{log}"
copy /y {_q(target_exe)} {_q(Path(str(target_exe) + '.old'))} >nul 2>&1
copy /y {_q(new_exe)} {_q(target_exe)} >nul 2>&1
echo done %date% %time% > {_q(Path(str(target_exe) + '.updated'))}
endlocal
"""
    _spawn_helper(bat)
    return {"ok": True, "mode": "replace", "target": str(target_exe)}


def schedule_setup(target_exe: Path, setup_exe: Path, install_dir: Path, pid: int) -> dict:
    """安装版：等本进程退出后，静默运行新安装包覆盖到当前目录，再启动。"""
    target_exe = Path(target_exe)
    setup_exe = Path(setup_exe)
    install_dir = Path(install_dir)
    if not _pe_ok(setup_exe):
        return {"ok": False, "error": "选中的文件不是可执行程序（.exe）"}
    if not (install_dir / "TuangParts.exe").exists():
        return {"ok": False, "error": "当前安装目录里找不到 TuangParts.exe"}
    bat = f"""@echo off
setlocal
:wait
tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul && (ping -n 2 127.0.0.1 >nul & goto wait)
ping -n 2 127.0.0.1 >nul
{_q(setup_exe)} /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /DIR={_q(install_dir)}
echo done %date% %time% > {_q(Path(str(target_exe) + '.updated'))}
start "" {_q(target_exe)}
endlocal
"""
    _spawn_helper(bat)
    return {"ok": True, "mode": "setup", "target": str(target_exe), "setup": str(setup_exe)}
