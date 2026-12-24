"""从 PyInstaller 目录版构建原位升级安装程序。只收集明确列出的发布文件。"""
from pathlib import Path
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT))
from warehouse.app_version import VERSION
from warehouse.updater import _check_setup

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--dist",type=Path,default=ROOT/"dist"/"TuangParts")
    parser.add_argument("--test-output",type=Path,help="仅测试用，独立安装标识，不写快捷方式和卸载信息")
    args=parser.parse_args()
    candidates=[os.environ.get("ISCC",""),os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
                r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"]
    iscc=next((Path(p) for p in candidates if p and Path(p).is_file()),None)
    if not iscc:
        raise SystemExit("未找到 Inno Setup 6，请用 ISCC 指定编译器位置")
    dist=args.dist.resolve()
    # 查料入口有独立的协议版本。其余三个程序的 Windows 数字版本应与发布版本一致。
    for name in ("TuangParts.exe","启动好友服务.exe","TuangParts-MCP-Worker.exe"):
        try:
            _check_setup(dist/name,VERSION)
        except ValueError as exc:
            raise SystemExit(f"{name} 的数字版本应为 {VERSION}.0，请检查 installer/version.txt 并重新构建") from exc
    with tempfile.TemporaryDirectory(prefix="setup-",dir=HERE) as tmp:
        stage=Path(tmp)
        for f in ["TuangParts.exe","启动好友服务.exe","TuangParts-MCP.exe","TuangParts-MCP-Worker.exe"]:
            shutil.copyfile(dist/f,stage/f)
        shutil.copytree(dist/"_internal",stage/"_internal")
        suggestion=dist/"friends-site.txt"
        if suggestion.exists():
            from warehouse.device import suggested_site
            site=suggested_site(dist)
            if not site:
                raise SystemExit("好友版预填地址无效，请只提供 HTTPS 根地址")
            (stage/"friends-site.txt").write_text(site+"\n",encoding="utf8")
        extension = stage / "cart-extension"
        extension.mkdir()
        for name in ("manifest.json", "popup.html", "popup.css", "popup.js", "reader.js", "wallet.js"):
            src = dist / "cart-extension" / name
            if not src.is_file() or src.read_bytes() != (ROOT / "cart-extension" / name).read_bytes():
                raise SystemExit(f"购物车扩展缺失或与源码不一致，请重新构建目录版：{name}")
            shutil.copyfile(src, extension / name)
        for f in ["使用说明.html","快速开始.txt","开源许可说明.txt","LICENSE-4.0.2"]:
            if (dist/f).is_file():
                shutil.copyfile(dist/f,stage/f)
        if (dist/"示例").is_dir():
            shutil.copytree(dist/"示例",stage/"示例")
        csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        helper = stage / "LegacyMcp.exe"
        subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
                        "/out:" + str(helper), str(HERE/"LegacyMcp.cs")], check=True)
        flags = []
        output = HERE/"out"/f"TuangParts-{VERSION}-Setup.exe"
        if args.test_output:
            args.test_output.mkdir(parents=True, exist_ok=True)
            output = args.test_output.resolve() / "upgrade-qa.exe"
            flags = ["/DUpgradeTest", f"/O{output.parent}", "/Fupgrade-qa"]
        subprocess.run([str(iscc),"/Q",*flags,f"/DVERSION={VERSION}",f"/DStage={stage}",str(HERE/"TuangParts.iss")],
                       cwd=HERE,check=True)
    _check_setup(output,VERSION)
    print("安装包",output)

if __name__=="__main__":
    main()
