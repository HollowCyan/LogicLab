"""C++ 内核 ABI 测试：ctypes 直连 build/logiclab_core.dll。

覆盖：与/或/非/与非/或非/异或/同或、4 值 X 传播、三态 Z、DFF tick、
CLOCK 翻转、DFF 反馈、组合环检测。

内核缺失时整体 skip（先 `cmake --build build` 生成 build/logiclab_core.dll）。
ABI 以 core/logiclab_core.h 为准：ll_tick(Circuit*, int32_t count)。
"""
from __future__ import annotations

import ctypes
import os
import re
from ctypes import POINTER, c_char_p, c_int32, c_uint8, c_void_p
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# core/logiclab_core.h 中的 GateType
G_AND, G_OR, G_NOT, G_NAND, G_NOR, G_XOR, G_XNOR = 0, 1, 2, 3, 4, 5, 6
G_IN, G_OUT, G_C0, G_C1 = 7, 8, 9, 10
G_DFF, G_CLOCK = 11, 12
G_TRI = 15

# core/logiclab_core.h 中的 SignalValue
SIG_0, SIG_1, SIG_X, SIG_Z = 0, 1, 2, 3

KERNEL_CANDIDATES = (
    ROOT / "build" / "logiclab_core.dll",
    ROOT / "build" / "Release" / "logiclab_core.dll",
    ROOT / "build" / "liblogiclab_core.so",
    ROOT / "build" / "liblogiclab_core.dylib",
)


def _kernel_path() -> Path | None:
    env = os.environ.get("LOGICLAB_CORE")
    if env and Path(env).is_file():
        return Path(env)
    for cand in KERNEL_CANDIDATES:
        if cand.is_file():
            return cand
    return None


@pytest.fixture(scope="session")
def lib() -> ctypes.CDLL:
    """加载内核并声明全部 ABI（argtypes/restype 必须与头文件一致）。"""
    path = _kernel_path()
    if path is None:
        pytest.skip("未找到内核动态库，请先构建：cmake -S . -B build && cmake --build build")
    try:
        k = ctypes.CDLL(str(path))
    except OSError as exc:  # pragma: no cover - 依赖本机构建产物
        pytest.skip(f"内核动态库加载失败（{path}）：{exc}")

    k.ll_create.restype = c_void_p
    k.ll_create.argtypes = []
    k.ll_destroy.restype = None
    k.ll_destroy.argtypes = [c_void_p]
    k.ll_alloc.restype = c_int32
    k.ll_alloc.argtypes = [c_void_p, c_int32, c_int32]
    k.ll_set_gate.restype = c_int32
    k.ll_set_gate.argtypes = [c_void_p, c_int32, c_uint8, POINTER(c_int32), c_uint8, c_int32]
    k.ll_compile.restype = c_int32
    k.ll_compile.argtypes = [c_void_p]
    k.ll_set_signal.restype = c_int32
    k.ll_set_signal.argtypes = [c_void_p, c_int32, c_uint8]
    k.ll_evaluate.restype = c_int32
    k.ll_evaluate.argtypes = [c_void_p]
    k.ll_tick.restype = c_int32
    k.ll_tick.argtypes = [c_void_p, c_int32]  # 注意第二个参数：拍数
    k.ll_get_signal.restype = c_int32
    k.ll_get_signal.argtypes = [c_void_p, c_int32, POINTER(c_uint8)]
    k.ll_last_error.restype = c_char_p
    k.ll_last_error.argtypes = [c_void_p]
    k.ll_version.restype = c_char_p
    k.ll_version.argtypes = []
    return k


class Core:
    """极薄封装：一个实例 = 一个内核电路。"""

    def __init__(self, lib: ctypes.CDLL, gates: int, signals: int) -> None:
        self._lib = lib
        self._c = lib.ll_create()
        assert self._c, "ll_create 返回空指针"
        rc = lib.ll_alloc(self._c, gates, signals)
        assert rc == 0, f"ll_alloc 失败: {self.error}"

    def close(self) -> None:
        if self._c:
            self._lib.ll_destroy(self._c)
            self._c = None

    def __enter__(self) -> Core:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def error(self) -> str:
        raw = self._lib.ll_last_error(self._c)
        return raw.decode("utf-8", "replace") if raw else ""

    def gate(self, gate_id: int, gtype: int, inputs: list[int], out_sig: int) -> None:
        arr = (c_int32 * max(len(inputs), 1))(*inputs) if inputs else (c_int32 * 1)()
        rc = self._lib.ll_set_gate(self._c, gate_id, gtype, arr, len(inputs), out_sig)
        assert rc == 0, f"ll_set_gate(gate={gate_id}, type={gtype}) 失败: {self.error}"

    def compile(self) -> int:
        return int(self._lib.ll_compile(self._c))

    def set(self, sig: int, value: int) -> None:
        rc = self._lib.ll_set_signal(self._c, sig, value)
        assert rc == 0, f"ll_set_signal(sig={sig}) 失败: {self.error}"

    def evaluate(self) -> None:
        assert int(self._lib.ll_evaluate(self._c)) == 0, f"ll_evaluate 失败: {self.error}"

    def tick(self, count: int = 1) -> None:
        assert int(self._lib.ll_tick(self._c, count)) == 0, f"ll_tick 失败: {self.error}"

    def read(self, sig: int) -> int:
        out = c_uint8()
        rc = self._lib.ll_get_signal(self._c, sig, ctypes.byref(out))
        assert rc == 0, f"ll_get_signal(sig={sig}) 失败: {self.error}"
        return int(out.value)


BINARY_GATES = {
    "AND": (G_AND, lambda a, b: a & b),
    "OR": (G_OR, lambda a, b: a | b),
    "NAND": (G_NAND, lambda a, b: 0 if (a & b) else 1),
    "NOR": (G_NOR, lambda a, b: 0 if (a | b) else 1),
    "XOR": (G_XOR, lambda a, b: a ^ b),
    "XNOR": (G_XNOR, lambda a, b: 1 - (a ^ b)),
}


def _binary_core(lib: ctypes.CDLL, gtype: int) -> Core:
    c = Core(lib, 3, 3)
    c.gate(0, G_IN, [], 0)
    c.gate(1, G_IN, [], 1)
    c.gate(2, gtype, [0, 1], 2)
    assert c.compile() == 0, f"组合电路编译失败: {c.error}"
    return c


@pytest.mark.parametrize("name", sorted(BINARY_GATES))
def test_binary_gate_truth_table(lib: ctypes.CDLL, name: str) -> None:
    gtype, fn = BINARY_GATES[name]
    with _binary_core(lib, gtype) as c:
        for a in (0, 1):
            for b in (0, 1):
                c.set(0, a)
                c.set(1, b)
                c.evaluate()
                assert c.read(2) == fn(a, b), f"{name}({a},{b}) 期望 {fn(a, b)}"


def test_not_gate(lib: ctypes.CDLL) -> None:
    with Core(lib, 2, 2) as c:
        c.gate(0, G_IN, [], 0)
        c.gate(1, G_NOT, [0], 1)
        assert c.compile() == 0, c.error
        for a in (0, 1):
            c.set(0, a)
            c.evaluate()
            assert c.read(1) == 1 - a, f"NOT({a}) 期望 {1 - a}"


def test_multilevel_and_or(lib: ctypes.CDLL) -> None:
    """(A AND B) OR C 三级组合。"""
    with Core(lib, 5, 5) as c:
        for i in range(3):
            c.gate(i, G_IN, [], i)
        c.gate(3, G_AND, [0, 1], 3)
        c.gate(4, G_OR, [3, 2], 4)
        assert c.compile() == 0, c.error
        expected = {(0, 0, 0): 0, (1, 1, 0): 1, (1, 1, 1): 1, (0, 1, 0): 0, (0, 0, 1): 1}
        for (a, b, cc), want in expected.items():
            c.set(0, a)
            c.set(1, b)
            c.set(2, cc)
            c.evaluate()
            assert c.read(4) == want, f"({a},{b},{cc}) 期望 {want}"


@pytest.mark.parametrize(
    ("gtype", "a", "b", "want"),
    [
        (G_AND, SIG_0, SIG_X, SIG_0),   # 0 AND X = 0
        (G_AND, SIG_1, SIG_X, SIG_X),   # 1 AND X = X
        (G_OR, SIG_0, SIG_X, SIG_X),    # 0 OR  X = X
        (G_OR, SIG_1, SIG_X, SIG_1),    # 1 OR  X = 1
        (G_XOR, SIG_1, SIG_X, SIG_X),   # 1 XOR X = X
        (G_AND, SIG_X, SIG_X, SIG_X),
        (G_OR, SIG_X, SIG_X, SIG_X),
    ],
)
def test_four_value_x_propagation(lib: ctypes.CDLL, gtype: int, a: int, b: int, want: int) -> None:
    with _binary_core(lib, gtype) as c:
        c.set(0, a)
        c.set(1, b)
        c.evaluate()
        assert c.read(2) == want


def test_not_of_x(lib: ctypes.CDLL) -> None:
    with Core(lib, 2, 2) as c:
        c.gate(0, G_IN, [], 0)
        c.gate(1, G_NOT, [0], 1)
        assert c.compile() == 0, c.error
        c.set(0, SIG_X)
        c.evaluate()
        assert c.read(1) == SIG_X


def test_constants(lib: ctypes.CDLL) -> None:
    with Core(lib, 3, 3) as c:
        c.gate(0, G_C1, [], 0)
        c.gate(1, G_C0, [], 1)
        c.gate(2, G_NOT, [0], 2)
        assert c.compile() == 0, c.error
        c.evaluate()
        assert c.read(0) == SIG_1, "常数 1 门应输出 1"
        assert c.read(1) == SIG_0, "常数 0 门应输出 0"
        assert c.read(2) == SIG_0, "NOT(1) 应为 0"


@pytest.mark.parametrize(("en", "want"), [(SIG_1, SIG_1), (SIG_0, SIG_Z)])
def test_tristate_z(lib: ctypes.CDLL, en: int, want: int) -> None:
    """三态门：en=1 直通，en=0 输出高阻 Z。"""
    with Core(lib, 3, 3) as c:
        c.gate(0, G_IN, [], 0)          # 数据
        c.gate(1, G_IN, [], 1)          # 使能
        c.gate(2, G_TRI, [0, 1], 2)
        assert c.compile() == 0, c.error
        c.set(0, SIG_1)
        c.set(1, en)
        c.evaluate()
        assert c.read(2) == want


def test_dff_samples_on_tick(lib: ctypes.CDLL) -> None:
    with Core(lib, 3, 3) as c:
        c.gate(0, G_IN, [], 0)          # D
        c.gate(1, G_CLOCK, [], 1)       # CLK
        c.gate(2, G_DFF, [0, 1], 2)     # Q
        assert c.compile() == 0, c.error
        c.set(0, SIG_1)
        c.tick(4)
        assert c.read(2) == SIG_1, "D=1 采样后 Q 应为 1"
        c.set(0, SIG_0)
        c.tick(4)
        assert c.read(2) == SIG_0, "D=0 采样后 Q 应为 0"


def test_clock_toggles(lib: ctypes.CDLL) -> None:
    with Core(lib, 1, 1) as c:
        c.gate(0, G_CLOCK, [], 0)
        assert c.compile() == 0, c.error
        v0 = c.read(0)
        c.tick(1)
        v1 = c.read(0)
        c.tick(1)
        v2 = c.read(0)
        assert v0 != v1, "CLOCK 应随时钟拍翻转"
        assert v0 == v2, "CLOCK 两拍后应回到原电平"


def test_dff_feedback_does_not_count_as_comb_loop(lib: ctypes.CDLL) -> None:
    """DFF 反馈（计数器/LFSR 式）必须允许编译，且多拍后输出有变化。"""
    with Core(lib, 3, 3) as c:
        c.gate(0, G_CLOCK, [], 0)
        c.gate(1, G_DFF, [2, 0], 1)     # D = NOT(Q)
        c.gate(2, G_NOT, [1], 2)
        assert c.compile() == 0, f"时序反馈不应被判为组合环: {c.error}"
        c.set(1, SIG_0)
        c.set(2, SIG_1)
        seen = set()
        for _ in range(6):
            c.tick(1)
            seen.add(c.read(1))
        assert len(seen) >= 2, f"DFF 反馈应产生翻转，实际 {seen}"


def test_combinational_loop_is_rejected(lib: ctypes.CDLL) -> None:
    with Core(lib, 2, 2) as c:
        c.gate(0, G_NOT, [1], 0)
        c.gate(1, G_NOT, [0], 1)
        rc = c.compile()
        assert rc == -1, f"组合环应使 ll_compile 返回 -1，实际 {rc}"
        assert c.error, "组合环应给出错误信息"


def test_kernel_version_string(lib: ctypes.CDLL) -> None:
    raw = lib.ll_version()
    assert raw, "ll_version() 不应为空"
    text = raw.decode("utf-8", "replace")
    assert re.search(r"\d+\.\d+", text), f"ll_version() 应含版本号，实际 {text!r}"
