"""LogicLab 无界面自检。

用途：
- ``python -m logiclab --selftest``（CI / 发行前闸门，退出码 0/1）
- 帮助 → 诊断对话框里的“运行自检”

自检直接走 C ABI（ctypes），不依赖 Qt 控件；示例自检与导出检查在 Qt 可用时追加。
"""
from __future__ import annotations

import contextlib
import ctypes
import io
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from ctypes import POINTER, byref, c_char_p, c_int32, c_uint8
from dataclasses import dataclass
from pathlib import Path

from .version import APP_NAME, __version__

SIG_0, SIG_1, SIG_X, SIG_Z = 0, 1, 2, 3

G_AND, G_OR, G_NOT, G_NAND, G_NOR, G_XOR, G_XNOR = 0, 1, 2, 3, 4, 5, 6
G_IN, G_OUT, G_C0, G_C1, G_DFF, G_CLOCK = 7, 8, 9, 10, 11, 12
G_BUF, G_PROBE, G_TRI, G_MUX, G_SR, G_JK, G_SEG7 = 13, 14, 15, 16, 17, 18, 19

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""
    elapsed_ms: float = 0.0
    #: True 表示该检查项依赖的模块尚未实现（如 content 队友的示例自检），
    #: 记为「未实现」，不判为失败，但会让结论显示为未完成。
    skipped: bool = False


# --------------------------------------------------------------------------- #
# 内核加载
# --------------------------------------------------------------------------- #
def resolve_core_dll() -> str | None:
    """与 sim_bridge 保持一致的 DLL 搜索顺序。"""
    env = os.environ.get("LOGICLAB_CORE")
    candidates = []
    if env:
        candidates.append(env)
    here = Path(__file__).resolve().parent
    for _name in ("logiclab_core.dll", "logiclab_core.dylib", "logiclab_core.so"):
        candidates.append(str(here / "_bin" / _name))
        candidates.append(str(here / _name))
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
        for _name in ("logiclab_core.dll", "logiclab_core.dylib", "logiclab_core.so"):
            candidates += [
                str(meipass / _name),
                str(exe_dir / _name),
                str(exe_dir / "_internal" / _name),
            ]
    else:
        for _name in ("logiclab_core.dll", "logiclab_core.dylib", "logiclab_core.so"):
            candidates.append(str(ROOT / "build" / _name))
        candidates += [
            str(ROOT / "build" / "liblogiclab_core.so"),
            str(ROOT / "build" / "liblogiclab_core.dylib"),
        ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    return None


class _Core:
    """最小 C ABI 封装，供自检使用。"""

    def __init__(self, dll_path: str):
        self.dll_path = dll_path
        self.lib = ctypes.CDLL(dll_path)
        self._declare()

    def _declare(self) -> None:
        l = self.lib
        l.ll_create.restype = ctypes.c_void_p
        l.ll_destroy.argtypes = [ctypes.c_void_p]
        l.ll_alloc.argtypes = [ctypes.c_void_p, c_int32, c_int32]
        l.ll_alloc.restype = ctypes.c_int
        l.ll_set_gate.argtypes = [
            ctypes.c_void_p, c_int32, c_uint8, POINTER(c_int32), c_uint8, c_int32,
        ]
        l.ll_set_gate.restype = ctypes.c_int
        l.ll_compile.argtypes = [ctypes.c_void_p]
        l.ll_compile.restype = ctypes.c_int
        l.ll_set_signal.argtypes = [ctypes.c_void_p, c_int32, c_uint8]
        l.ll_set_signal.restype = ctypes.c_int
        l.ll_set_input_batch.argtypes = [
            ctypes.c_void_p, POINTER(c_int32), POINTER(c_uint8), c_int32,
        ]
        l.ll_set_input_batch.restype = ctypes.c_int
        l.ll_evaluate.argtypes = [ctypes.c_void_p]
        l.ll_evaluate.restype = ctypes.c_int
        l.ll_tick.argtypes = [ctypes.c_void_p, c_int32]
        l.ll_tick.restype = ctypes.c_int
        l.ll_reset.argtypes = [ctypes.c_void_p]
        l.ll_reset.restype = ctypes.c_int
        l.ll_get_signal.argtypes = [ctypes.c_void_p, c_int32, POINTER(c_uint8)]
        l.ll_get_signal.restype = ctypes.c_int
        l.ll_get_gate_out.argtypes = [ctypes.c_void_p, c_int32, POINTER(c_uint8)]
        l.ll_get_gate_out.restype = ctypes.c_int
        l.ll_signal_count.argtypes = [ctypes.c_void_p]
        l.ll_signal_count.restype = c_int32
        l.ll_snapshot.argtypes = [ctypes.c_void_p, POINTER(c_uint8), c_int32]
        l.ll_snapshot.restype = c_int32
        l.ll_last_error.argtypes = [ctypes.c_void_p]
        l.ll_last_error.restype = c_char_p
        if hasattr(l, "ll_version"):
            l.ll_version.restype = c_char_p

    # ---- 便捷封装 ----
    def new(self, n_gates: int, n_signals: int):
        c = self.lib.ll_create()
        if self.lib.ll_alloc(c, n_gates, n_signals) != 0:
            self.lib.ll_destroy(c)
            raise RuntimeError("ll_alloc failed")
        return c

    def gate(self, c, gid: int, gtype: int, inputs: list[int], out_sig: int) -> None:
        arr = (c_int32 * len(inputs))(*inputs) if inputs else (c_int32 * 1)()
        rc = self.lib.ll_set_gate(c, gid, gtype, arr, len(inputs), out_sig)
        if rc != 0:
            raise RuntimeError(self.error(c))

    def error(self, c) -> str:
        try:
            return (self.lib.ll_last_error(c) or b"").decode("utf-8", "ignore")
        except Exception:
            return "unknown kernel error"

    def read(self, c, signal_id: int) -> int:
        v = c_uint8()
        self.lib.ll_get_signal(c, signal_id, byref(v))
        return int(v.value)

    def snapshot(self, c) -> list[int]:
        n = int(self.lib.ll_signal_count(c))
        buf = (c_uint8 * max(1, n))()
        copied = int(self.lib.ll_snapshot(c, buf, n))
        return [int(buf[i]) for i in range(copied)]

    def version(self) -> str:
        fn = getattr(self.lib, "ll_version", None)
        if fn is None:
            return ""
        raw = fn()
        return raw.decode("utf-8", "ignore") if raw else ""


# --------------------------------------------------------------------------- #
# 单项检查
# --------------------------------------------------------------------------- #
def _check_version_consistency(core_version: str = "") -> CheckResult:
    problems: list[str] = []
    try:
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'^\s*version\s*=\s*"([^"]+)"', pyproject, re.MULTILINE)
        if m and m.group(1) != __version__:
            problems.append(f"pyproject={m.group(1)}")
    except FileNotFoundError:
        if not getattr(sys, "frozen", False):
            problems.append("pyproject.toml 缺失")
    try:
        cmake = (ROOT / "CMakeLists.txt").read_text(encoding="utf-8")
        m = re.search(r"project\s*\([^)]*VERSION\s+([0-9.]+)", cmake)
        if m and m.group(1) != __version__:
            problems.append(f"CMake={m.group(1)}")
    except FileNotFoundError:
        if not getattr(sys, "frozen", False):
            problems.append("CMakeLists.txt 缺失")
    if core_version and core_version != __version__:
        problems.append(f"内核={core_version}")
    if problems:
        return CheckResult("版本一致性", False, ", ".join(problems))
    return CheckResult("版本一致性", True, f"{APP_NAME} {__version__}")


def _check_core_load() -> tuple[CheckResult, _Core | None]:
    path = resolve_core_dll()
    if not path:
        return CheckResult("内核加载", False, "未找到 logiclab_core.dll，请先运行 build.bat / tools/build_release.ps1"), None
    try:
        core = _Core(path)
    except OSError as exc:
        return CheckResult("内核加载", False, f"{path} 加载失败: {exc}"), None
    ver = core.version()
    if not ver:
        return CheckResult(
            "内核加载", False,
            f"{path} 已加载，但缺少 ll_version（旧版内核），请重建",
        ), core
    return CheckResult("内核加载", True, f"{path} (v{ver})"), core


def _check_comb_logic(core: _Core) -> CheckResult:
    try:
        c = core.new(1 + 1 + 6, 1 + 1 + 6)
        try:
            core.gate(c, 0, G_IN, [], 0)
            core.gate(c, 1, G_IN, [], 1)
            types = [G_AND, G_OR, G_NAND, G_NOR, G_XOR, G_XNOR]
            for i, gt in enumerate(types):
                core.gate(c, 2 + i, gt, [0, 1], 2 + i)
            if core.lib.ll_compile(c) != 0:
                return CheckResult("组合逻辑", False, core.error(c))
            expect = {
                G_AND: lambda a, b: a & b,
                G_OR: lambda a, b: a | b,
                G_NAND: lambda a, b: 0 if (a & b) else 1,
                G_NOR: lambda a, b: 0 if (a | b) else 1,
                G_XOR: lambda a, b: a ^ b,
                G_XNOR: lambda a, b: 1 - (a ^ b),
            }
            checked = 0
            for a in (0, 1):
                for b in (0, 1):
                    core.lib.ll_set_signal(c, 0, a)
                    core.lib.ll_set_signal(c, 1, b)
                    core.lib.ll_evaluate(c)
                    for i, gt in enumerate(types):
                        got = core.read(c, 2 + i)
                        want = expect[gt](a, b)
                        if got != want:
                            return CheckResult(
                                "组合逻辑", False,
                                f"门类型{gt} 输入({a},{b}) 得到{got} 期望{want}",
                            )
                        checked += 1
            return CheckResult("组合逻辑", True, f"{checked} 组真值表断言通过")
        finally:
            core.lib.ll_destroy(c)
    except Exception as exc:  # noqa: BLE001 - 自检需兜底
        return CheckResult("组合逻辑", False, f"{type(exc).__name__}: {exc}")


def _check_sequential(core: _Core) -> CheckResult:
    try:
        # clock(0) -> DFF(1) 的 CLK；NOT(2) 输入取 DFF 输出，形成翻转
        c = core.new(3, 3)
        try:
            core.gate(c, 0, G_CLOCK, [], 0)
            core.gate(c, 1, G_DFF, [2, 0], 1)
            core.gate(c, 2, G_NOT, [1], 2)
            if core.lib.ll_compile(c) != 0:
                return CheckResult("时序仿真", False, core.error(c))
            seq = []
            for _ in range(4):
                core.lib.ll_tick(c, 1)
                seq.append(core.read(c, 1))
            if len(set(seq)) < 2:
                return CheckResult("时序仿真", False, f"DFF 翻转失效: {seq}")
            if any(v in (SIG_X, SIG_Z) for v in seq):
                return CheckResult("时序仿真", False, f"DFF 输出含 X/Z: {seq}")
            # 多拍 tick 与单拍累加应一致
            c2 = core.new(3, 3)
            try:
                core.gate(c2, 0, G_CLOCK, [], 0)
                core.gate(c2, 1, G_DFF, [2, 0], 1)
                core.gate(c2, 2, G_NOT, [1], 2)
                core.lib.ll_compile(c2)
                core.lib.ll_tick(c2, 4)
                if core.read(c2, 1) != seq[-1]:
                    return CheckResult("时序仿真", False, "ll_tick(count) 与逐拍结果不一致")
            finally:
                core.lib.ll_destroy(c2)
            return CheckResult("时序仿真", True, f"翻转序列 {seq}")
        finally:
            core.lib.ll_destroy(c)
    except Exception as exc:  # noqa: BLE001
        return CheckResult("时序仿真", False, f"{type(exc).__name__}: {exc}")


def _check_bulk_io(core: _Core) -> CheckResult:
    try:
        c = core.new(3, 3)
        try:
            core.gate(c, 0, G_IN, [], 0)
            core.gate(c, 1, G_IN, [], 1)
            core.gate(c, 2, G_AND, [0, 1], 2)
            core.lib.ll_compile(c)
            ids = (c_int32 * 2)(0, 1)
            vals = (c_uint8 * 2)(1, 1)
            if core.lib.ll_set_input_batch(c, ids, vals, 2) != 0:
                return CheckResult("批量信号", False, "ll_set_input_batch 失败")
            core.lib.ll_evaluate(c)
            snap = core.snapshot(c)
            if not snap:
                return CheckResult("批量信号", False, "ll_snapshot 返回空")
            if len(snap) < 3 or snap[2] != 1:
                return CheckResult("批量信号", False, f"快照={snap}")
            if core.read(c, 2) != 1:
                return CheckResult("批量信号", False, "单点读取与快照不一致")
            return CheckResult("批量信号", True, f"snapshot={snap}")
        finally:
            core.lib.ll_destroy(c)
    except Exception as exc:  # noqa: BLE001
        return CheckResult("批量信号", False, f"{type(exc).__name__}: {exc}")


def _check_tristate(core: _Core) -> CheckResult:
    try:
        c = core.new(3, 3)
        try:
            core.gate(c, 0, G_IN, [], 0)
            core.gate(c, 1, G_IN, [], 1)
            core.gate(c, 2, G_TRI, [0, 1], 2)
            core.lib.ll_compile(c)
            core.lib.ll_set_signal(c, 0, SIG_1)
            core.lib.ll_set_signal(c, 1, SIG_0)
            core.lib.ll_evaluate(c)
            off = core.read(c, 2)
            core.lib.ll_set_signal(c, 1, SIG_1)
            core.lib.ll_evaluate(c)
            on = core.read(c, 2)
            if off != SIG_Z or on != SIG_1:
                return CheckResult("三态逻辑", False, f"en=0→{off}, en=1→{on}")
            return CheckResult("三态逻辑", True, "Z 与直通均正确")
        finally:
            core.lib.ll_destroy(c)
    except Exception as exc:  # noqa: BLE001
        return CheckResult("三态逻辑", False, f"{type(exc).__name__}: {exc}")


# --------------------------------------------------------------------------- #
# 子进程探针：让 --selftest 主进程保持「零 Qt UI 模块」
# --------------------------------------------------------------------------- #
_IMPORT_MODULES = [
    "logiclab.ui.main_window",
    "logiclab.ui.examples",
    "logiclab.ui.truth_table",
    "logiclab.verilog_io",
    "logiclab.vcd_export",
    "logiclab.formal_verify",
    "logiclab.synthesis",
    "logiclab.pipeline",
    "logiclab.cli",
]

_NOGUI_MODULES = [
    "logiclab.core_protocols",
    "logiclab.synthesis",
    "logiclab.selfcheck",
    "logiclab.pipeline",
    "logiclab.cli",
]


def _child_env() -> dict:
    env = dict(os.environ)
    src = str(ROOT / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = src if not existing else (src + os.pathsep + existing)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def _child_probe(func_name: str) -> dict | None:
    """在子进程里调用 selfcheck 的探针函数，返回其 JSON 结果；失败返回 None。"""
    if getattr(sys, "frozen", False):
        return None
    code = (
        "import sys\n"
        "from logiclab.selfcheck import " + func_name + "\n"
        "sys.stdout.write('##RESULT##' + " + func_name + "())\n"
    )
    try:
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            env=_child_env(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    for line in (completed.stdout or "").splitlines():
        if line.startswith("##RESULT##"):
            try:
                return json.loads(line[len("##RESULT##"):])
            except json.JSONDecodeError:
                return None
    return None


def _probe_imports() -> str:
    """子进程探针：导入全部关键模块，返回缺失清单（JSON）。"""
    missing: list[str] = []
    for name in _IMPORT_MODULES:
        try:
            __import__(name)
        except Exception as exc:  # noqa: BLE001
            missing.append(f"{name}: {type(exc).__name__}: {exc}")
    return json.dumps({"count": len(_IMPORT_MODULES), "missing": missing}, ensure_ascii=False)


def _probe_nogui() -> str:
    """子进程探针：验证无 GUI 模块链不会加载 PySide6。"""
    loaded: list[str] = []
    for name in _NOGUI_MODULES:
        __import__(name)
        loaded.append(name)
    qt_loaded = sorted(name for name in sys.modules if name.split(".")[0] == "PySide6")
    return json.dumps({"loaded": loaded, "qt": qt_loaded}, ensure_ascii=False)


def _probe_examples() -> str:
    """子进程探针：调用 ui.examples.self_check_example（容错各种返回契约）。"""
    try:
        from .ui import examples as ex
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"state": "error", "detail": f"示例模块不可用: {exc}"}, ensure_ascii=False)
    checker = getattr(ex, "self_check_example", None)
    if checker is None:
        return json.dumps(
            {"state": "missing", "detail": "ui.examples.self_check_example 未实现"},
            ensure_ascii=False,
        )
    names = list(getattr(ex, "EXAMPLES", {}).keys())
    if not names:
        return json.dumps({"state": "empty", "detail": "示例库为空"}, ensure_ascii=False)
    failed: list[str] = []
    done = 0
    for name in names:
        try:
            ok, detail = _interpret_example_result(checker, name)
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        if ok:
            done += 1
        else:
            failed.append(f"{name}: {detail}")
    return json.dumps(
        {"state": "ok", "total": len(names), "passed": done, "failed": failed},
        ensure_ascii=False,
    )


def _interpret_example_result(checker, name: str):
    """把 self_check_example 的各种返回形态归一化为 (ok, detail)。"""
    try:
        result = checker(name)
    except TypeError:
        # 也可能是无参实现：一次跑全部示例
        result = checker()
        return _interpret_aggregate(result)
    if isinstance(result, bool):
        return result, ""
    if isinstance(result, str):
        return True, result
    if isinstance(result, (tuple, list)) and len(result) >= 2:
        return bool(result[0]), str(result[1])
    if isinstance(result, dict):
        return bool(result.get("ok")), str(result.get("detail", "") or result.get("error", ""))
    if result is None:
        return True, ""
    return _interpret_aggregate(result)


def _interpret_aggregate(result):
    if isinstance(result, bool):
        return result, ""
    if isinstance(result, (tuple, list)) and len(result) >= 2 and isinstance(result[0], bool):
        return bool(result[0]), str(result[1])
    return True, str(result)


def _check_imports() -> CheckResult:
    """模块导入检查（在子进程里做，主进程不加载 Qt UI）。"""
    data = _child_probe("_probe_imports")
    if data is None:
        missing: list[str] = []
        for name in _IMPORT_MODULES:
            try:
                __import__(name)
            except Exception as exc:  # noqa: BLE001
                missing.append(f"{name}: {type(exc).__name__}: {exc}")
        if missing:
            return CheckResult("模块导入", False, "; ".join(missing))
        return CheckResult("模块导入", True, f"{len(_IMPORT_MODULES)} 个模块可导入")
    missing = data.get("missing") or []
    if missing:
        return CheckResult("模块导入", False, "; ".join(missing))
    return CheckResult("模块导入", True, f"{data.get('count', len(_IMPORT_MODULES))} 个模块可导入")


def _check_nogui() -> CheckResult:
    """无 GUI 导入检查：pipeline/cli 链不得加载 PySide6。"""
    data = _child_probe("_probe_nogui")
    if data is None and getattr(sys, "frozen", False):
        return CheckResult(
            "无 GUI 导入", True, "打包环境跳过（子进程探针不可用；开发环境已覆盖）", skipped=True
        )
    if data is None:
        loaded: list[str] = []
        for name in _NOGUI_MODULES:
            __import__(name)
            loaded.append(name)
        qt_loaded = sorted(name for name in sys.modules if name.split(".")[0] == "PySide6")
        if qt_loaded:
            return CheckResult(
                "无 GUI 导入", False, "无 GUI 模块链意外加载了 " + "、".join(qt_loaded[:3])
            )
        return CheckResult("无 GUI 导入", True, f"{len(loaded)} 个模块未加载 PySide6")
    qt_loaded = data.get("qt") or []
    if qt_loaded:
        return CheckResult(
            "无 GUI 导入", False, "无 GUI 模块链意外加载了 " + "、".join(qt_loaded[:3])
        )
    return CheckResult(
        "无 GUI 导入", True, f"{len(data.get('loaded') or [])} 个模块未加载 PySide6"
    )


def _check_examples() -> CheckResult:
    """示例全量自检（依赖 content 队友提供的 self_check_example）。"""
    data = _child_probe("_probe_examples")
    if data is None:
        return _check_examples_inline()
    state = data.get("state")
    if state == "missing":
        return CheckResult(
            "示例自检",
            False,
            "未实现（ui.examples.self_check_example 未就绪，已跳过）",
            skipped=True,
        )
    if state == "empty":
        return CheckResult(
            "示例自检", False, "未实现（示例库为空，已跳过）", skipped=True
        )
    if state == "error":
        return CheckResult("示例自检", False, f"示例模块不可用: {data.get('detail', '')}")
    failed = data.get("failed") or []
    total = int(data.get("total") or 0)
    if failed:
        return CheckResult(
            "示例自检", False, f"{len(failed)}/{total} 失败: " + "; ".join(failed[:4])
        )
    return CheckResult("示例自检", True, f"{total} 个示例全部通过")


def _check_examples_inline() -> CheckResult:
    """冻结包/子进程不可用时退化为进程内检查。"""
    try:
        from .ui import examples as ex
    except Exception as exc:  # noqa: BLE001
        return CheckResult("示例自检", False, f"示例模块不可用: {exc}")
    checker = getattr(ex, "self_check_example", None)
    if checker is None:
        return CheckResult(
            "示例自检",
            False,
            "未实现（ui.examples.self_check_example 未就绪，已跳过）",
            skipped=True,
        )
    names = list(getattr(ex, "EXAMPLES", {}).keys())
    if not names:
        return CheckResult("示例自检", False, "未实现（示例库为空，已跳过）", skipped=True)
    failed: list[str] = []
    for name in names:
        try:
            ok, detail = _interpret_example_result(checker, name)
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        if not ok:
            failed.append(f"{name}: {detail}")
    if failed:
        return CheckResult(
            "示例自检", False, f"{len(failed)}/{len(names)} 失败: " + "; ".join(failed[:4])
        )
    return CheckResult("示例自检", True, f"{len(names)} 个示例全部通过")


# --------------------------------------------------------------------------- #
# 引擎接线相关检查（化简 / 网表 / 仿真 / 报告 / CLI / 导出）
# --------------------------------------------------------------------------- #
_HALF_ADDER_SPEC = {
    "input_names": ["A", "B"],
    "output_names": ["S", "C"],
    "rows": [
        (["0", "0"], ["0", "0"]),
        (["0", "1"], ["1", "0"]),
        (["1", "0"], ["1", "0"]),
        (["1", "1"], ["0", "1"]),
    ],
}


def _half_adder_circuit():
    from .synthesis import build_circuit, minimize

    functions = minimize(["A", "B"], ["S", "C"], _HALF_ADDER_SPEC["rows"])
    return functions, build_circuit(functions, ["A", "B"], ["S", "C"])


def _check_minimize() -> CheckResult:
    try:
        functions, _circuit = _half_adder_circuit()
        expressions = {fn.name: fn.expression for fn in functions}
        kinds = {fn.name: fn.kind for fn in functions}
        if "S" not in expressions or "C" not in expressions:
            return CheckResult("化简引擎", False, f"输出名异常: {sorted(expressions)}")
        if "&" not in expressions["C"]:
            return CheckResult("化简引擎", False, f"进位表达式不是与项: {expressions['C']}")
        if kinds["S"] not in ("xor", "sop"):
            return CheckResult("化简引擎", False, f"半加和 kind 异常: {kinds['S']}")
        return CheckResult(
            "化简引擎", True, f"S = {expressions['S']}; C = {expressions['C']}"
        )
    except Exception as exc:  # noqa: BLE001
        return CheckResult("化简引擎", False, f"{type(exc).__name__}: {exc}")


def _check_build_circuit() -> CheckResult:
    try:
        _functions, (gates, wires) = _half_adder_circuit()
        if not gates or not wires:
            return CheckResult("网表构建", False, f"gates={len(gates)} wires={len(wires)}")
        if gates[0].get("type") != G_IN:
            return CheckResult("网表构建", False, "第一个元件不是输入门")
        out_gates = [gate for gate in gates if gate.get("type") == G_OUT]
        if len(out_gates) != 2:
            return CheckResult("网表构建", False, f"输出门个数 {len(out_gates)}，应为 2")
        for wire in wires:
            for key in ("src", "src_pin", "dst", "dst_pin"):
                if key not in wire:
                    return CheckResult("网表构建", False, f"连线缺少字段 {key}")
        return CheckResult("网表构建", True, f"{len(gates)} 门 / {len(wires)} 线")
    except Exception as exc:  # noqa: BLE001
        return CheckResult("网表构建", False, f"{type(exc).__name__}: {exc}")


def _check_simulate_compare() -> CheckResult:
    try:
        from .pipeline import evaluate_netlist

        _functions, (gates, wires) = _half_adder_circuit()
        combos = [tuple(ins) for ins, _outs in _HALF_ADDER_SPEC["rows"]]
        actual = evaluate_netlist(gates, wires, combos)
        expected = ["".join(outs) for _ins, outs in _HALF_ADDER_SPEC["rows"]]
        got = ["".join(row) for row in actual]
        if got != expected:
            return CheckResult("仿真比对", False, f"期望 {expected} 得到 {got}")
        return CheckResult("仿真比对", True, f"{len(got)} 行纯 ctypes 仿真结果一致")
    except Exception as exc:  # noqa: BLE001
        return CheckResult("仿真比对", False, f"{type(exc).__name__}: {exc}")


def _check_truth_table_enum() -> CheckResult:
    try:
        from .pipeline import derive_behavior

        _functions, (gates, wires) = _half_adder_circuit()
        spec = derive_behavior(gates, wires)
        rows = spec["rows"]
        if len(rows) != 4:
            return CheckResult("真值表枚举", False, f"行数 {len(rows)}，应为 4")
        for ins, outs in rows:
            if any(value == "X" for value in outs):
                return CheckResult("真值表枚举", False, f"输出出现 X：{ins} -> {outs}")
        return CheckResult(
            "真值表枚举", True, f"{len(rows)} 行，输出名 {spec['output_names']}"
        )
    except Exception as exc:  # noqa: BLE001
        return CheckResult("真值表枚举", False, f"{type(exc).__name__}: {exc}")


def _check_critical_path() -> CheckResult:
    try:
        from .pipeline import critical_path_netlist

        _functions, (gates, wires) = _half_adder_circuit()
        depth, path = critical_path_netlist(gates, wires)
        if depth < 2:
            return CheckResult("关键路径", False, f"半加器关键路径只有 {depth} 门")
        if not path:
            return CheckResult("关键路径", False, "关键路径为空")
        return CheckResult("关键路径", True, f"{depth} 门：{' -> '.join(path[:5])}")
    except Exception as exc:  # noqa: BLE001
        return CheckResult("关键路径", False, f"{type(exc).__name__}: {exc}")


def _check_report_pipeline() -> CheckResult:
    try:
        from .pipeline import run_pipeline

        with tempfile.TemporaryDirectory(prefix="logiclab-selftest-") as tmp:
            report = run_pipeline(_HALF_ADDER_SPEC, tmp, title="自检报告")
            if not report.ok:
                return CheckResult("报告流水线", False, "; ".join(report.errors[:2]))
            if not report.html_path or not Path(report.html_path).is_file():
                return CheckResult("报告流水线", False, "HTML 报告未生成")
            html_text = Path(report.html_path).read_text(encoding="utf-8")
            if "PASS" not in html_text and "pass" not in html_text:
                return CheckResult("报告流水线", False, "HTML 缺少 PASS 徽章")
            if "PASS" not in report.markdown:
                return CheckResult("报告流水线", False, "Markdown 缺少 PASS 结论")
            return CheckResult(
                "报告流水线",
                True,
                f"{Path(report.html_path).name}，{report.stats.get('rows_checked')} 行比对一致",
            )
    except Exception as exc:  # noqa: BLE001
        return CheckResult("报告流水线", False, f"{type(exc).__name__}: {exc}")


def _capture(function) -> tuple[int, str]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
        code = function()
    return int(code), buffer.getvalue()


def _check_cli_version() -> CheckResult:
    try:
        from .cli import main as cli_main

        code, output = _capture(lambda: cli_main(["--version"]))
        if code != 0:
            return CheckResult("CLI 版本", False, f"退出码 {code}")
        if "LogicLab" not in output or __version__ not in output:
            return CheckResult("CLI 版本", False, f"输出异常: {output.strip()[:80]}")
        return CheckResult("CLI 版本", True, output.strip())
    except Exception as exc:  # noqa: BLE001
        return CheckResult("CLI 版本", False, f"{type(exc).__name__}: {exc}")


def _check_cli_smoke() -> CheckResult:
    try:
        from .cli import main as cli_main

        code, output = _capture(lambda: cli_main(["--smoke"]))
        if code != 0:
            tail = " | ".join(output.strip().splitlines()[-2:])
            return CheckResult("CLI 冒烟", False, f"退出码 {code}: {tail}")
        if "冒烟全部通过" not in output:
            return CheckResult("CLI 冒烟", False, "输出缺少通过结论")
        return CheckResult("CLI 冒烟", True, "无 GUI 冒烟全部通过")
    except Exception as exc:  # noqa: BLE001
        return CheckResult("CLI 冒烟", False, f"{type(exc).__name__}: {exc}")


def _check_vcd_export() -> CheckResult:
    try:
        from .vcd_export import export_vcd

        with tempfile.TemporaryDirectory(prefix="logiclab-vcd-") as tmp:
            target = Path(tmp) / "selftest.vcd"
            export_vcd(str(target), {"A": [0, 1, 0, 1], "B": [1, 0, 1, 0]})
            if not target.is_file() or target.stat().st_size <= 0:
                return CheckResult("VCD 导出", False, "文件未生成或为空")
            text = target.read_text(encoding="utf-8", errors="replace")
            if "$enddefinitions" not in text:
                return CheckResult("VCD 导出", False, "VCD 缺少 $enddefinitions")
            return CheckResult("VCD 导出", True, f"{target.stat().st_size} 字节")
    except Exception as exc:  # noqa: BLE001
        return CheckResult("VCD 导出", False, f"{type(exc).__name__}: {exc}")


def _check_project_format() -> CheckResult:
    try:
        from .pipeline import load_project_file, validate_netlist

        _functions, (gates, wires) = _half_adder_circuit()
        with tempfile.TemporaryDirectory(prefix="logiclab-proj-") as tmp:
            target = Path(tmp) / "selftest.logiclab"
            target.write_text(
                json.dumps(
                    {"version": 2, "gates": gates, "wires": wires}, ensure_ascii=False
                ),
                encoding="utf-8",
            )
            data = load_project_file(target)
            if len(data["gates"]) != len(gates) or len(data["wires"]) != len(wires):
                return CheckResult("电路文件格式", False, "读回的元件/连线数量不一致")
            try:
                validate_netlist({"gates": [{"x": 1}], "wires": []})
            except ValueError:
                pass
            else:
                return CheckResult("电路文件格式", False, "非法网表未被拒绝")
        return CheckResult("电路文件格式", True, f"{len(gates)} 门 / {len(wires)} 线往返一致")
    except Exception as exc:  # noqa: BLE001
        return CheckResult("电路文件格式", False, f"{type(exc).__name__}: {exc}")


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def run_selftest(include_examples: bool = True) -> tuple[bool, str]:
    """运行全部自检，返回 (是否全部通过, 报告文本)。"""
    started = time.perf_counter()
    results: list[CheckResult] = []

    def run(name: str, fn: Callable[[], CheckResult]) -> None:
        t0 = time.perf_counter()
        try:
            res = fn()
        except Exception as exc:  # noqa: BLE001
            res = CheckResult(name, False, f"{type(exc).__name__}: {exc}")
        res.elapsed_ms = (time.perf_counter() - t0) * 1000.0
        results.append(res)

    load_res, core = _check_core_load()
    results.append(load_res)
    core_version = core.version() if core else ""
    results.append(_check_version_consistency(core_version))
    if core is not None:
        run("组合逻辑", lambda: _check_comb_logic(core))
        run("时序仿真", lambda: _check_sequential(core))
        run("三态逻辑", lambda: _check_tristate(core))
        run("批量信号", lambda: _check_bulk_io(core))
    run("模块导入", _check_imports)
    run("化简引擎", _check_minimize)
    run("网表构建", _check_build_circuit)
    run("仿真比对", _check_simulate_compare)
    run("真值表枚举", _check_truth_table_enum)
    run("关键路径", _check_critical_path)
    run("报告流水线", _check_report_pipeline)
    run("CLI 版本", _check_cli_version)
    run("CLI 冒烟", _check_cli_smoke)
    run("VCD 导出", _check_vcd_export)
    run("电路文件格式", _check_project_format)
    run("无 GUI 导入", _check_nogui)
    if include_examples:
        run("示例自检", _check_examples)

    total = len(results)
    passed = [r for r in results if r.ok]
    failed = [r for r in results if not r.ok and not r.skipped]
    skipped = [r for r in results if r.skipped]
    ok = not failed
    lines = [
        f"LogicLab 自检报告  v{__version__}",
        f"平台: {platform.platform()}  Python {platform.python_version()}",
        f"内核版本: {core_version or '未加载'}",
        f"耗时: {(time.perf_counter() - started) * 1000:.0f} ms",
        "-" * 60,
    ]
    for r in results:
        mark = "SKIP" if r.skipped else ("PASS" if r.ok else "FAIL")
        lines.append(f"[{mark}] {r.name} ({r.elapsed_ms:.1f} ms)  {r.detail}")
    lines.append("-" * 60)
    if failed:
        lines.append(
            f"结论: {len(passed)}/{total} 通过，失败: " + "、".join(r.name for r in failed)
        )
    elif skipped:
        lines.append(
            f"结论: {len(passed)}/{total} 通过（未实现: "
            + "、".join(r.name for r in skipped)
            + "）"
        )
    else:
        lines.append(f"结论: {total}/{total} 通过")
    return ok, "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """命令行入口：python -m logiclab.selfcheck"""
    ok, report = run_selftest()
    print(report)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
