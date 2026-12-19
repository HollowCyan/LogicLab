# -*- mode: python ; coding: utf-8 -*-
"""LogicLab 4.1.0 PyInstaller 打包配置（Windows / Linux / macOS，onedir 免安装形态）。

用法：python -m PyInstaller --noconfirm --clean LogicLab.spec
产物：dist/LogicLab/（Windows 下为 dist\\LogicLab\\LogicLab.exe）

内核动态库文件名按平台自动推导（logiclab_core.dll / .dylib / .so），
不再硬编码 Windows 的 build/logiclab_core.dll。
"""
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve()  # PyInstaller 注入的仓库根目录


def _core_name():
    """与 src/logiclab/ui/sim_bridge.py::_platform_name 保持一致。"""
    if sys.platform == "win32":
        return "logiclab_core.dll"
    if sys.platform == "darwin":
        return "logiclab_core.dylib"
    return "logiclab_core.so"


CORE_NAME = _core_name()


def _find_core():
    """依次在包内 _bin/ 与 build/（含多配置子目录）中定位内核。"""
    candidates = [
        ROOT / "src" / "logiclab" / "_bin" / CORE_NAME,
        ROOT / "build" / CORE_NAME,
        ROOT / "build" / "Release" / CORE_NAME,
        ROOT / "build" / "RelWithDebInfo" / CORE_NAME,
        ROOT / "build" / "Debug" / CORE_NAME,
        ROOT / "build" / "MinSizeRel" / CORE_NAME,
    ]
    if sys.platform != "win32":
        candidates += [
            ROOT / "build" / ("lib" + CORE_NAME),
            ROOT / "build" / "Release" / ("lib" + CORE_NAME),
        ]
    for path in candidates:
        if path.is_file():
            return path
    raise SystemExit(
        "找不到 C++ 内核动态库 " + CORE_NAME + "，请先运行：\n"
        "  python tools/build_core.py        （或 build.bat / ./build.sh）"
    )


CORE = _find_core()

# 资源：图标、打赏二维码、screenshots 等逐个带入（跳过含头像的打赏码原图备份）
_ASSETS = ROOT / "assets"
_asset_datas = []
for _p in sorted(_ASSETS.rglob("*")):
    if not _p.is_file() or _p.name.endswith("-original.png"):
        continue
    _rel = _p.relative_to(_ASSETS)
    _dest = "assets" if str(_rel.parent) == "." else str(Path("assets") / _rel.parent)
    _asset_datas.append((str(_p), _dest))

datas = [
    # 仿真内核（放在产物根目录，sim_bridge 会在 exe 目录 / _internal 下查找）
    (str(CORE), "."),
    *_asset_datas,
    # 文档
    (str(ROOT / "README.md"), "."),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "CHANGELOG.md"), "."),
]
_PKG_ASSETS = ROOT / "src" / "logiclab" / "assets"
if _PKG_ASSETS.is_dir():
    datas.append((str(_PKG_ASSETS), "logiclab/assets"))

a = Analysis(
    [str(ROOT / "run_logiclab.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "numpy",
        "pandas",
        "matplotlib",
        "IPython",
        "pytest",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtMultimedia",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuick3D",
        "PySide6.Qt3DCore",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

_exe_kwargs = {}
if sys.platform == "win32":
    # Windows 版本资源与 .ico 仅 Windows 适用
    _ico = ROOT / "assets" / "logiclab.ico"
    if _ico.is_file():
        _exe_kwargs["icon"] = str(_ico)
    _ver = ROOT / "assets" / "version_info.txt"
    if _ver.is_file():
        _exe_kwargs["version"] = str(_ver)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LogicLab",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    **_exe_kwargs,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LogicLab",
)
