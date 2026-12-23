from pathlib import Path
from importlib.metadata import distributions
import sys,shutil,hashlib,argparse
base=Path(__file__).resolve().parents[1]
src=base
opts=argparse.ArgumentParser()
opts.add_argument("--dist",type=Path,default=base/"dist"/"TuangParts")
opts.add_argument("--extras",type=Path,default=base)
args=opts.parse_args()
extras=args.extras.resolve()
release=args.dist.resolve()
assert {p.name for p in release.iterdir()}<={"TuangParts.exe","TuangParts-MCP.exe","TuangParts-MCP-Worker.exe","启动好友服务.exe","_internal","使用说明.html","快速开始.txt","开源许可说明.txt","LICENSE-4.0.2","示例","cart-extension"}
assert (release/"_internal"/"web"/"index.html").read_bytes()==(src/"web"/"index.html").read_bytes()
assert (release/"_internal"/"web"/"friends.html").read_bytes()==(src/"web"/"friends.html").read_bytes()
assert not any(release.rglob("*.sqlite"))
shutil.copyfile(extras/"使用说明.html",release/"使用说明.html")
shutil.copyfile(src/"LICENSE-4.0.2",release/"LICENSE-4.0.2")
(release/"快速开始.txt").write_text((extras/"快速开始.txt").read_text("utf8"),encoding="utf-8-sig")
shutil.copytree(extras/"示例",release/"示例",dirs_exist_ok=True)
licenses=release/"_internal"/"licenses"
licenses.mkdir(exist_ok=True)
lib=Path(sys.base_prefix)
if (lib/"LICENSE.txt").exists():shutil.copyfile(lib/"LICENSE.txt",licenses/"CPython-LICENSE.txt")
shutil.copyfile(src/"frontend/node_modules/vue/LICENSE",licenses/"Vue-LICENSE.txt")
for pack in distributions():
    name=pack.metadata["Name"]
    if name.lower() in {"pip","pyinstaller-hooks-contrib","altgraph","pefile"}:continue
    for f in pack.files or []:
        fname=Path(f).name
        if not fname.lower().startswith(("license","licence","notice","copyright","copying")):continue
        if not (".dist-info/" in str(f) or len(Path(f).parts)==2):continue
        path=Path(f.locate())
        if not path.is_file() or path.suffix in (".py",".pyc",".c"):continue
        target=licenses/name
        target.mkdir(exist_ok=True)
        dst=target/fname
        if dst.exists() and dst.read_bytes()!=path.read_bytes():dst=target/(hashlib.sha256(str(f).encode()).hexdigest()[:7]+"-"+fname)
        shutil.copyfile(path,dst)
notes="""TuangParts 5.2.9 协作版
5.0.0 起的开发工作由 n0nazur4 贡献，复用 TuangParts 4.0.2 中的标签识别等逻辑。
4.0.2 附带的 MIT 许可和作者署名保存在 LICENSE-4.0.2。
正式版以 https://github.com/Tuang-Gaashuan/TuangParts/releases 为准。原项目、各依赖、模组和识别模型的权利与许可分别归原作者。
随包许可材料保存在 _internal/licenses 及各组件自身的目录中。
前端使用 Vue 3，后端基于 Python 3.12，使用 Flask、openpyxl、pywebview 等。
OCR 使用 RapidOCR、ONNX Runtime 与随包的文本检测、方向分类和文字识别模型。
PartsStudio 通过用户自行安装的程序连接，当前发行包不包含 PartsStudio、其采购数据或访问配置。
WebView2 由 Windows 环境提供。

构建环境的 Python 版本清单
"""
notes+=(src/"requirements-lock.txt").read_text("utf8")
(release/"开源许可说明.txt").write_text(notes,encoding="utf-8-sig")
print("license files",len(list(licenses.rglob("*"))),"files",len([p for p in release.rglob("*") if p.is_file()]))
