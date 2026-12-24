"""由项目根目录的 PyInstaller spec 执行。依赖安装见 README。"""
import shutil
import os
import subprocess
from importlib.util import find_spec
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata

wanted = ["ch_ppocr_mobile_v2.0_cls_mobile.onnx","PP-OCRv6_det_small.onnx","PP-OCRv6_rec_small.onnx"]
models = Path(find_spec("rapidocr").origin).parent / "models"
if not all((models / m).is_file() for m in wanted):
    raise RuntimeError("请在打包环境中运行 python -c \"from rapidocr import RapidOCR; RapidOCR()\" 准备离线模型")
datas = [(str(ROOT / "web" / f), "web") for f in ("index.html", "friends.html")]
datas += [(str(ROOT / "cart-extension" / "wallet.js"), "cart-extension")]
datas += [(str(ROOT / "LICENSE-4.0.2"), "licenses")]
for mod in ("rapidocr", "webview"):
    datas.extend(collect_data_files(mod))
for dist in ("rapidocr","onnxruntime","pywebview","colorlog","omegaconf","uvicorn","cryptography","numpy","opencv-python-headless"):
    datas.extend(copy_metadata(dist))
hidden = [
    "webview.platforms.edgechromium", "webview.platforms.winforms", "clr", "clr_loader", "pythonnet",
    "uvicorn.loops.asyncio", "uvicorn.protocols.http.h11_impl", "uvicorn.lifespan.off",
    "uvicorn.middleware.wsgi", "uvicorn.logging", "waitress", "cryptography", "xlrd",
    "cv2", "onnxruntime", "rapidocr", "PIL.Image", "PIL.JpegImagePlugin", "PIL.PngImagePlugin",
    "shapely", "pyclipper", "werkzeug.serving",
]
a = Analysis([str(ROOT / "app.py")], pathex=[str(ROOT)],
    binaries=collect_dynamic_libs("onnxruntime"), datas=datas,
    hiddenimports=hidden, hookspath=[],runtime_hooks=[],
    excludes=["tkinter","matplotlib","pandas","torch","paddle","tensorflow","scipy","onnx","PyQt5","PyQt6","PySide6","pytest","IPython"],
    noarchive=False)
pyz = PYZ(a.pure)
options = dict(name="TuangParts",debug=False,bootloader_ignore_signals=False,strip=False,upx=False,
               console=False,icon=str(ROOT / "installer" / "app.ico"),version=str(ROOT / "installer" / "version.txt"))
if ONEFILE:
    exe = EXE(pyz,a.scripts,a.binaries,a.datas,[],**options)
else:
    exe = EXE(pyz,a.scripts,[],exclude_binaries=True,**options)
    mcp = EXE(pyz,a.scripts,[],exclude_binaries=True,**{**options,"console":True,"name":"TuangParts-MCP-Worker"})
    coll = COLLECT(exe,mcp,a.binaries,a.datas,strip=False,upx=False,name="TuangParts")
    path = Path(DISTPATH) / "TuangParts"
    shutil.copyfile(path/"TuangParts.exe",path/"启动好友服务.exe")
    # The tiny stdio relay has its own stable file version across application updates.
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(csc), "/nologo", "/optimize+", "/codepage:65001", "/platform:x64",
                    "/out:" + str(path / "TuangParts-MCP.exe"), str(ROOT / "installer/McpRelay.cs")], check=True)
    # 浏览器加载的是独立的未压缩扩展，路径与桌面端「打开扩展目录」一致。
    extension = path / "cart-extension"
    extension.mkdir(exist_ok=True)
    for name in ("manifest.json", "popup.html", "popup.css", "popup.js", "reader.js", "wallet.js"):
        shutil.copyfile(ROOT / "cart-extension" / name, extension / name)
