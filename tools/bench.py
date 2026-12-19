"""LogicLab 内核性能基准。

用法：
    set PYTHONPATH=src && python tools/bench.py
    python tools/bench.py --json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from ctypes import c_uint8
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from logiclab.selfcheck import (  # noqa: E402
    G_BUF,
    G_IN,
    G_OUT,
    _Core,
    resolve_core_dll,
)


def build_chain(core: _Core, n: int):
    """IN -> BUF * n -> OUT 链式电路（每门一个信号）。"""
    c = core.new(n + 2, n + 2)
    core.gate(c, 0, G_IN, [], 0)
    for i in range(1, n + 1):
        core.gate(c, i, G_BUF, [i - 1], i)
    core.gate(c, n + 1, G_OUT, [n], n + 1)
    core.lib.ll_set_signal(c, 0, 1)
    return c


def time_it(fn, repeat: int = 5) -> float:
    best = float("inf")
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best * 1000.0


def bench_size(core: _Core, n: int) -> dict:
    c = build_chain(core, n)
    try:
        compile_ms = time_it(lambda: core.lib.ll_compile(c), repeat=3)
        # 重新 compile 后才能 evaluate；evaluate 本身可重复
        core.lib.ll_compile(c)
        eval_ms = time_it(lambda: core.lib.ll_evaluate(c), repeat=10)
        tick_ms = time_it(lambda: core.lib.ll_tick(c, 1), repeat=10)
        snap_ms = time_it(lambda: core.snapshot(c), repeat=10)
        buf = (c_uint8 * (n + 2))()
        snap_raw_ms = time_it(lambda: core.lib.ll_snapshot(c, buf, n + 2), repeat=10)
        return {
            "gates": n + 2,
            "compile_ms": round(compile_ms, 3),
            "evaluate_ms": round(eval_ms, 3),
            "tick_ms": round(tick_ms, 3),
            "snapshot_py_ms": round(snap_ms, 3),
            "snapshot_c_ms": round(snap_raw_ms, 3),
        }
    finally:
        core.lib.ll_destroy(c)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--sizes", default="100,500,1000,2000,5000")
    args = parser.parse_args()

    dll = resolve_core_dll()
    if not dll:
        print("未找到 logiclab_core.dll，请先运行 build.bat / tools/build_release.ps1")
        return 2
    core = _Core(dll)
    print(f"内核: {dll}  version={core.version()}")
    print(f"Python: {sys.version.split()[0]}")
    if args.json:
        data = {"dll": dll, "version": core.version(), "rows": []}
        for n in [int(x) for x in args.sizes.split(",") if x.strip()]:
            data["rows"].append(bench_size(core, n))
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    header = f"{'gates':>7} {'compile(ms)':>12} {'evaluate(ms)':>13} {'tick(ms)':>10} {'snapPy(ms)':>11} {'snapC(ms)':>10}"
    print("-" * len(header))
    print(header)
    print("-" * len(header))
    for n in [int(x) for x in args.sizes.split(",") if x.strip()]:
        r = bench_size(core, n)
        print(
            f"{r['gates']:>7} {r['compile_ms']:>12.3f} {r['evaluate_ms']:>13.3f} "
            f"{r['tick_ms']:>10.3f} {r['snapshot_py_ms']:>11.3f} {r['snapshot_c_ms']:>10.3f}"
        )
    print("-" * len(header))
    return 0


if __name__ == "__main__":
    sys.exit(main())
