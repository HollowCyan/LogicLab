"""LogicLab 版本信息的唯一来源（single source of truth）。

其他位置（pyproject.toml / CMakeLists.txt / LogicLab.spec / README）必须与本文件一致，
tests/test_version.py 会做一致性校验。
"""
from __future__ import annotations

import sys
from pathlib import Path

APP_NAME = "LogicLab"
APP_DISPLAY_NAME = "LogicLab"
APP_TAGLINE = "可视化数字逻辑仿真与教学平台"
__version__ = "4.1.0"
VERSION_TUPLE = tuple(int(p) for p in __version__.split("."))
AUTHOR = "LogicLab Team"
LICENSE = "MIT"
HOMEPAGE = "https://github.com/HollowCyan/LogicLab"


def version_string() -> str:
    """返回用于窗口标题 / About / 诊断的版本串。"""
    return f"{APP_NAME} {__version__}"


def _bundle_roots() -> list[Path]:
    here = Path(__file__).resolve().parent
    roots = [here]
    if getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS", here))
        roots.insert(0, meipass)
        roots.insert(1, Path(sys.executable).resolve().parent)
    roots.append(here.parents[1])  # 源码仓库根目录（src/logiclab -> 仓库根）
    return roots


def asset_path(name: str) -> Path | None:
    """在源码树 / PyInstaller 包 / 安装包内定位 assets 文件。"""
    for root in _bundle_roots():
        candidate = root / "assets" / name
        if candidate.is_file():
            return candidate
        candidate = root / "logiclab" / "assets" / name
        if candidate.is_file():
            return candidate
    return None
