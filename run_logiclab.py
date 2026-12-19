# -*- coding: utf-8 -*-
"""LogicLab 进程入口（源码运行与 PyInstaller 打包共用）。

包内 logiclab/__main__.py 走 python -m logiclab（相对导入）；
本文件是脚本式入口，供 PyInstaller 与双击运行使用，避免
"attempted relative import with no known parent package"。
"""
import os
import sys

if __package__ in (None, ""):
    _here = os.path.dirname(os.path.abspath(__file__))
    _src = os.path.join(_here, "src")
    if os.path.isdir(_src) and _src not in sys.path:
        sys.path.insert(0, _src)

from logiclab.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
