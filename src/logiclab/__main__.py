"""python -m logiclab 入口。

无参数时走 GUI（由 cli.main 延迟 import logiclab.app.main，保证
--selftest / --check / --report 等命令不会加载 Qt UI 模块）；
其余参数原样交给 cli.main，退出码约定 0 成功 / 1 失败。
"""
from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
