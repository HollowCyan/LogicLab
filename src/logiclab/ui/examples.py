"""示例电路库：19 个可自检示例（12 个组合 + 7 个时序）。

gates_data: list[dict]  {`type`, `x`, `y`, `value`?, `n_inputs`?, `label`?}
wires_data: list[dict]  {`src`, `src_pin`, `dst`, `dst_pin`}（以门下标索引）

`EXAMPLES`：中文名 -> 零参函数 -> (gates_data, wires_data)
`self_check_example(name)`：纯 ctypes 驱动 C++ 内核仿真，不依赖 Qt，逐行/逐拍比对 golden。
"""
from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..core_protocols import SIG_Z, GateType
from ..synthesis import build_circuit, minimize

G_AND = int(GateType.G_AND)
G_OR = int(GateType.G_OR)
G_NOT = int(GateType.G_NOT)
G_XOR = int(GateType.G_XOR)
G_IN = int(GateType.G_IN)
G_OUT = int(GateType.G_OUT)
G_DFF = int(GateType.G_DFF)
G_CLOCK = int(GateType.G_CLOCK)
G_TRI = int(GateType.G_TRI)
G_SEG7 = int(GateType.G_SEG7)

# 内核 ll_tick(c, 2) 恰好是一个完整时钟周期（一次采样）
TICKS_PER_SAMPLE = 2

# --------------------------------------------------------------------------- #
# 真值表 / tick 序列规格（自检的唯一 golden 来源）
# --------------------------------------------------------------------------- #
_SPECS: dict[str, dict[str, Any]] = {}


def _spec(name: str, kind: str, inputs: list[str], outputs: list[str],
          rows: list[tuple[list[int], list[str]]] | None = None,
          steps: list[dict[str, Any]] | None = None) -> None:
    _SPECS[name] = {
        "kind": kind,
        "inputs": list(inputs),
        "outputs": list(outputs),
        "rows": rows,
        "steps": steps,
    }


def _enum_rows(input_names: list[str], out_fns: list[Callable[[list[int]], str]],
               patterns: range | None = None) -> list[tuple[list[int], list[str]]]:
    """按输入位数枚举全部行，out_fns 每项返回 "0"/"1"/"X"。"""
    n = len(input_names)
    rows: list[tuple[list[int], list[str]]] = []
    for minterm in patterns if patterns is not None else range(1 << n):
        bits = [(minterm >> i) & 1 for i in range(n)]
        rows.append((bits, [fn(bits) for fn in out_fns]))
    return rows


def _b(bits: list[int], index: int) -> int:
    return int(bits[index])


# ---- 组合类规格（12 项）----
_spec("半加器", "table", ["A", "B"], ["S", "C"], rows=_enum_rows(
    ["A", "B"],
    [lambda b: str(_b(b, 0) ^ _b(b, 1)),
     lambda b: str(_b(b, 0) & _b(b, 1))],
))

_spec("全加器", "table", ["A", "B", "Cin"], ["S", "Cout"], rows=_enum_rows(
    ["A", "B", "Cin"],
    [lambda b: str(_b(b, 0) ^ _b(b, 1) ^ _b(b, 2)),
     lambda b: str(int(_b(b, 0) & _b(b, 1) or _b(b, 0) & _b(b, 2) or _b(b, 1) & _b(b, 2)))],
))

_spec("2 选 1", "table", ["A", "B", "S"], ["Y"], rows=_enum_rows(
    ["A", "B", "S"],
    [lambda b: str(_b(b, 1) if _b(b, 2) else _b(b, 0))],
))

_spec("4 选 1", "table", ["D0", "D1", "D2", "D3", "S1", "S0"], ["Y"], rows=_enum_rows(
    ["D0", "D1", "D2", "D3", "S1", "S0"],
    [lambda b: str(b[2 * _b(b, 4) + _b(b, 5)])],
))

_spec("2-4 译码器", "table", ["A1", "A0", "EN"], ["Y0", "Y1", "Y2", "Y3"], rows=_enum_rows(
    ["A1", "A0", "EN"],
    [lambda b, i=i: str(1 if _b(b, 2) and (2 * _b(b, 0) + _b(b, 1)) == i else 0)
     for i in range(4)],
))

_spec("1 位比较器", "table", ["A", "B"], ["EQ", "GT", "LT"], rows=_enum_rows(
    ["A", "B"],
    [lambda b: str(1 if _b(b, 0) == _b(b, 1) else 0),
     lambda b: str(1 if _b(b, 0) > _b(b, 1) else 0),
     lambda b: str(1 if _b(b, 0) < _b(b, 1) else 0)],
))

_spec("奇偶校验", "table", ["D0", "D1", "D2", "D3"], ["P"], rows=_enum_rows(
    ["D0", "D1", "D2", "D3"],
    [lambda b: str(_b(b, 0) ^ _b(b, 1) ^ _b(b, 2) ^ _b(b, 3))],
))

_spec("多数表决", "table", ["A", "B", "C"], ["Y"], rows=_enum_rows(
    ["A", "B", "C"],
    [lambda b: str(1 if _b(b, 0) + _b(b, 1) + _b(b, 2) >= 2 else 0)],
))


def _priority_encoder(bits: list[int]) -> tuple[int, int]:
    if bits[3]:
        return 1, 3
    if bits[2]:
        return 1, 2
    if bits[1]:
        return 1, 1
    if bits[0]:
        return 1, 0
    return 0, 0


_spec("优先编码器 4→2", "table", ["I0", "I1", "I2", "I3"], ["V", "Y1", "Y0"],
      rows=_enum_rows(
          ["I0", "I1", "I2", "I3"],
          [lambda b: str(_priority_encoder(b)[0]),
           lambda b: str((_priority_encoder(b)[1] >> 1) & 1),
           lambda b: str(_priority_encoder(b)[1] & 1)],
      ))


def _alu(bits: list[int]) -> tuple[int, int]:
    a, b, op = bits[0], bits[1], 2 * bits[2] + bits[3]
    if op == 0:
        return a & b, 0
    if op == 1:
        return a | b, 0
    if op == 2:
        return a ^ b, 0
    return a ^ b, a & b


_spec("1 位 ALU", "table", ["A", "B", "OP1", "OP0"], ["F", "Cout"], rows=_enum_rows(
    ["A", "B", "OP1", "OP0"],
    [lambda b: str(_alu(b)[0]),
     lambda b: str(_alu(b)[1])],
))

# 三态总线：真值表（Z = 高阻），网表手写（build_circuit 不生成三态门）
_spec("三态总线", "table", ["DATA", "EN"], ["BUS"], rows=[
    ([0, 0], ["Z"]), ([1, 0], ["Z"]), ([0, 1], ["0"]), ([1, 1], ["1"]),
])

_SEG7_PATTERNS = {
    0: "abcdef", 1: "bc", 2: "abged", 3: "abgcd", 4: "fgbc",
    5: "afgcd", 6: "afgedc", 7: "abc", 8: "abcdefg", 9: "abcdfg",
}


def _seg7_rows() -> list[tuple[list[int], list[str]]]:
    rows: list[tuple[list[int], list[str]]] = []
    for value in range(16):
        bits = [(value >> 3) & 1, (value >> 2) & 1, (value >> 1) & 1, value & 1]
        if value >= 10:  # BCD 之外的 6 个输入组合视为无关项
            rows.append((bits, ["X"] * 7))
            continue
        on = _SEG7_PATTERNS[value]
        rows.append((bits, ["1" if seg in on else "0" for seg in "abcdefg"]))
    return rows


_spec("七段译码", "table", ["B3", "B2", "B1", "B0"], list("abcdefg"), rows=_seg7_rows())


# --------------------------------------------------------------------------- #
# 网表小工具
# --------------------------------------------------------------------------- #
class _Net:
    """顺序拼装手写网表，用字符串 key 引用门。"""

    def __init__(self) -> None:
        self.gates: list[dict[str, Any]] = []
        self.wires: list[dict[str, int]] = []
        self._ids: dict[str, int] = {}

    def gate(self, key: str, gate_type: int, x: float = 0, y: float = 0,
             label: str | None = None, value: str | None = None,
             n_inputs: int | None = None) -> str:
        data: dict[str, Any] = {"type": int(gate_type), "x": float(x), "y": float(y)}
        if label is not None:
            data["label"] = label
        if value is not None:
            data["value"] = str(value)
        if n_inputs is not None:
            data["n_inputs"] = int(n_inputs)
        self.gates.append(data)
        self._ids[key] = len(self.gates) - 1
        return key

    def wire(self, src: str, dst: str, dst_pin: int = 0, src_pin: int = 0) -> None:
        self.wires.append({
            "src": self._ids[src],
            "src_pin": int(src_pin),
            "dst": self._ids[dst],
            "dst_pin": int(dst_pin),
        })

    def done(self) -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
        return self.gates, self.wires


# ---- 时序类网表（7 项，均为 G_CLOCK 驱动的同步电路）----
def _build_dff_sample() -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
    net = _Net()
    net.gate("clk", G_CLOCK, 40, 40)
    net.gate("D", G_IN, 40, 140, label="D", value="0")
    net.gate("dff", G_DFF, 220, 80)
    net.gate("Q", G_OUT, 400, 80, label="Q")
    net.wire("D", "dff", 0)
    net.wire("clk", "dff", 1)
    net.wire("dff", "Q", 0)
    return net.done()


def _build_t_flipflop() -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
    net = _Net()
    net.gate("clk", G_CLOCK, 40, 40)
    net.gate("dff", G_DFF, 220, 80)
    net.gate("not", G_NOT, 120, 200)
    net.gate("Q", G_OUT, 400, 80, label="Q")
    net.wire("dff", "not", 0)
    net.wire("not", "dff", 0)
    net.wire("clk", "dff", 1)
    net.wire("dff", "Q", 0)
    return net.done()


def _add_counter(net: _Net, prefix: str = "c") -> list[str]:
    """4 位同步二进制计数器：D0=~Q0，D1=Q1^Q0，D2=Q2^(Q1&Q0)，D3=Q3^(Q2&Q1&Q0)。"""
    net.gate("clk", G_CLOCK, 40, 40)
    qs = [f"{prefix}q{i}" for i in range(4)]
    for i, key in enumerate(qs):
        net.gate(key, G_DFF, 200 + i * 80, 100)
    net.gate("not_q0", G_NOT, 120, 240)
    net.gate("xor1", G_XOR, 320, 280)
    net.gate("and10", G_AND, 260, 340)
    net.gate("and210", G_AND, 400, 340)
    net.gate("xor2", G_XOR, 480, 280)
    net.gate("xor3", G_XOR, 620, 240)
    net.wire(qs[0], "not_q0", 0)
    net.wire("not_q0", qs[0], 0)
    net.wire(qs[1], "xor1", 0)
    net.wire(qs[0], "xor1", 1)
    net.wire("xor1", qs[1], 0)
    net.wire(qs[1], "and10", 0)
    net.wire(qs[0], "and10", 1)
    net.wire("and10", "and210", 0)
    net.wire(qs[2], "and210", 1)
    net.wire(qs[2], "xor2", 0)
    net.wire("and10", "xor2", 1)
    net.wire("xor2", qs[2], 0)
    net.wire(qs[3], "xor3", 0)
    net.wire("and210", "xor3", 1)
    net.wire("xor3", qs[3], 0)
    for key in qs:
        net.wire("clk", key, 1)
    return qs


def _build_counter() -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
    net = _Net()
    qs = _add_counter(net)
    for i, key in enumerate(qs):
        net.gate(f"out{i}", G_OUT, 780, 100 + i * 60, label=f"Q{i}")
        net.wire(key, f"out{i}", 0)
    return net.done()


def _build_shift_register() -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
    net = _Net()
    net.gate("clk", G_CLOCK, 40, 40)
    net.gate("DIN", G_IN, 40, 160, label="DIN", value="0")
    for i in range(4):
        net.gate(f"q{i}", G_DFF, 200 + i * 90, 100)
    net.wire("DIN", "q0", 0)
    net.wire("q0", "q1", 0)
    net.wire("q1", "q2", 0)
    net.wire("q2", "q3", 0)
    for i in range(4):
        net.wire("clk", f"q{i}", 1)
        net.gate(f"out{i}", G_OUT, 780, 100 + i * 60, label=f"Q{i}")
        net.wire(f"q{i}", f"out{i}", 0)
    return net.done()


def _build_sequence_detector() -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
    net = _Net()
    net.gate("clk", G_CLOCK, 40, 40)
    net.gate("DIN", G_IN, 40, 160, label="DIN", value="0")
    net.gate("s0", G_DFF, 240, 100)
    net.gate("s1", G_DFF, 240, 200)
    net.gate("det", G_DFF, 240, 300)
    net.gate("not_d", G_NOT, 120, 160)
    net.gate("not_s0", G_NOT, 120, 260)
    net.gate("xor_s", G_XOR, 360, 260)
    net.gate("xnor_s", G_NOT, 460, 260)
    net.gate("nd_s1", G_AND, 360, 360)
    net.gate("nd_s1_ns0", G_AND, 520, 360)
    net.gate("a0", G_AND, 600, 100)
    net.gate("a1", G_AND, 600, 200)
    net.gate("or_s0", G_OR, 700, 120)
    net.gate("or_s1", G_OR, 700, 220)
    net.gate("det_d", G_AND, 380, 440, n_inputs=3)
    net.gate("DET", G_OUT, 840, 300, label="DET")
    net.wire("DIN", "not_d", 0)
    net.wire("s0", "not_s0", 0)
    net.wire("s0", "xor_s", 0)
    net.wire("s1", "xor_s", 1)
    net.wire("xor_s", "xnor_s", 0)
    net.wire("not_d", "nd_s1", 0)
    net.wire("s1", "nd_s1", 1)
    net.wire("nd_s1", "nd_s1_ns0", 0)
    net.wire("not_s0", "nd_s1_ns0", 1)
    net.wire("DIN", "a0", 0)
    net.wire("xnor_s", "a0", 1)
    net.wire("DIN", "a1", 0)
    net.wire("xor_s", "a1", 1)
    net.wire("a0", "or_s0", 0)
    net.wire("nd_s1_ns0", "or_s0", 1)
    net.wire("a1", "or_s1", 0)
    net.wire("nd_s1_ns0", "or_s1", 1)
    net.wire("or_s0", "s0", 0)
    net.wire("or_s1", "s1", 0)
    net.wire("s1", "det_d", 0)
    net.wire("s0", "det_d", 1)
    net.wire("DIN", "det_d", 2)
    net.wire("det", "DET", 0)
    for key in ("s0", "s1", "det"):
        net.wire("clk", key, 1)
    net.wire("det_d", "det", 0)
    return net.done()


def _build_traffic_light() -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
    net = _Net()
    net.gate("clk", G_CLOCK, 40, 40)
    net.gate("RST", G_IN, 40, 160, label="RST", value="0")
    net.gate("s0", G_DFF, 220, 100)
    net.gate("s1", G_DFF, 220, 200)
    net.gate("not_rst", G_NOT, 120, 160)
    net.gate("not_s0", G_NOT, 120, 280)
    net.gate("not_s1", G_NOT, 120, 360)
    net.gate("xor_s", G_XOR, 360, 260)
    net.gate("and0", G_AND, 420, 100)
    net.gate("and1", G_AND, 420, 200)
    net.gate("ns_g", G_AND, 560, 60)
    net.gate("ns_y", G_AND, 560, 140)
    net.gate("ew_g", G_AND, 560, 220)
    net.gate("ew_y", G_AND, 560, 300)
    net.wire("RST", "not_rst", 0)
    net.wire("s0", "not_s0", 0)
    net.wire("s1", "not_s1", 0)
    net.wire("s0", "xor_s", 0)
    net.wire("s1", "xor_s", 1)
    net.wire("not_rst", "and0", 0)
    net.wire("not_s0", "and0", 1)
    net.wire("not_rst", "and1", 0)
    net.wire("xor_s", "and1", 1)
    net.wire("and0", "s0", 0)
    net.wire("and1", "s1", 0)
    net.wire("not_s1", "ns_g", 0)
    net.wire("not_s0", "ns_g", 1)
    net.wire("not_s1", "ns_y", 0)
    net.wire("s0", "ns_y", 1)
    net.wire("s1", "ew_g", 0)
    net.wire("not_s0", "ew_g", 1)
    net.wire("s1", "ew_y", 0)
    net.wire("s0", "ew_y", 1)
    for key, label in (("ns_g", "NS_G"), ("ns_y", "NS_Y"), ("ew_g", "EW_G"), ("ew_y", "EW_Y")):
        net.gate(f"out_{key}", G_OUT, 700, 60 + 80 * (("ns_g", "ns_y", "ew_g", "ew_y").index(key)), label=label)
        net.wire(key, f"out_{key}", 0)
    net.wire("clk", "s0", 1)
    net.wire("clk", "s1", 1)
    return net.done()


def _build_counter_seg7() -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
    net = _Net()
    qs = _add_counter(net)
    net.gate("seg", G_SEG7, 520, 420, label="数码管")
    for i, key in enumerate(qs):
        net.wire(key, "seg", i)
        net.gate(f"out{i}", G_OUT, 780, 100 + i * 60, label=f"Q{i}")
        net.wire(key, f"out{i}", 0)
    return net.done()


def _build_tristate() -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
    net = _Net()
    net.gate("DATA", G_IN, 40, 80, label="DATA", value="0")
    net.gate("EN", G_IN, 40, 180, label="EN", value="0")
    net.gate("tri", G_TRI, 220, 120)
    net.gate("BUS", G_OUT, 400, 120, label="BUS")
    net.wire("DATA", "tri", 0)
    net.wire("EN", "tri", 1)
    net.wire("tri", "BUS", 0)
    return net.done()


# ---- 时序类 tick 序列 ---- #
def _q_bits(value: int) -> dict[str, str]:
    return {f"Q{i}": str((value >> i) & 1) for i in range(4)}


_DFF_SAMPLE_STEPS: list[dict[str, Any]] = [
    {"ticks": 0, "in": {"D": 0}, "out": {"Q": "0"}},
    {"ticks": 1, "in": {"D": 1}, "out": {"Q": "1"}},
    {"ticks": 1, "in": {"D": 1}, "out": {"Q": "1"}},
    {"ticks": 1, "in": {"D": 0}, "out": {"Q": "0"}},
    {"ticks": 1, "in": {"D": 1}, "out": {"Q": "1"}},
    {"ticks": 1, "in": {"D": 0}, "out": {"Q": "0"}},
    {"ticks": 1, "in": {"D": 0}, "out": {"Q": "0"}},
]

_T_FLIPFLOP_STEPS: list[dict[str, Any]] = (
    [{"ticks": 0, "in": {}, "out": {"Q": "0"}}]
    + [{"ticks": 1, "in": {}, "out": {"Q": "1" if i % 2 == 0 else "0"}} for i in range(6)]
)

_COUNTER_STEPS: list[dict[str, Any]] = (
    [{"ticks": 0, "in": {}, "out": _q_bits(0)}]
    + [{"ticks": 1, "in": {}, "out": _q_bits(count & 0xF)} for count in range(1, 18)]
)

_SHIFT_SERIAL = (1, 0, 1, 1, 0, 0)
_SHIFT_STEPS: list[dict[str, Any]] = [
    {"ticks": 0, "in": {"DIN": 0}, "out": _q_bits(0)},
]
for _i, _din in enumerate(_SHIFT_SERIAL, start=1):
    # 第 i 拍后：Qj = 第 (i-j) 个串行输入（不足则 0）
    _out: dict[str, str] = {}
    for _j in range(4):
        _k = _i - 1 - _j
        _out[f"Q{_j}"] = str(_SHIFT_SERIAL[_k]) if _k >= 0 else "0"
    _SHIFT_STEPS.append({"ticks": 1, "in": {"DIN": _din}, "out": _out})

_DETECTOR_STEPS: list[dict[str, Any]] = [
    {"ticks": 0, "in": {"DIN": 0}, "out": {"DET": "0"}},
    {"ticks": 1, "in": {"DIN": 1}, "out": {"DET": "0"}},
    {"ticks": 1, "in": {"DIN": 1}, "out": {"DET": "0"}},
    {"ticks": 1, "in": {"DIN": 0}, "out": {"DET": "0"}},
    {"ticks": 1, "in": {"DIN": 1}, "out": {"DET": "1"}},
    {"ticks": 1, "in": {"DIN": 0}, "out": {"DET": "0"}},
    {"ticks": 1, "in": {"DIN": 1}, "out": {"DET": "0"}},
    {"ticks": 1, "in": {"DIN": 1}, "out": {"DET": "0"}},
    {"ticks": 1, "in": {"DIN": 0}, "out": {"DET": "0"}},
    {"ticks": 1, "in": {"DIN": 1}, "out": {"DET": "1"}},
]

_TRAFFIC_STEPS: list[dict[str, Any]] = [
    {"ticks": 0, "in": {"RST": 1}, "out": {"NS_G": "1", "NS_Y": "0", "EW_G": "0", "EW_Y": "0"}},
    {"ticks": 1, "in": {"RST": 1}, "out": {"NS_G": "1", "NS_Y": "0", "EW_G": "0", "EW_Y": "0"}},
    {"ticks": 1, "in": {"RST": 0}, "out": {"NS_G": "0", "NS_Y": "1", "EW_G": "0", "EW_Y": "0"}},
    {"ticks": 1, "in": {"RST": 0}, "out": {"NS_G": "0", "NS_Y": "0", "EW_G": "1", "EW_Y": "0"}},
    {"ticks": 1, "in": {"RST": 0}, "out": {"NS_G": "0", "NS_Y": "0", "EW_G": "0", "EW_Y": "1"}},
    {"ticks": 1, "in": {"RST": 0}, "out": {"NS_G": "1", "NS_Y": "0", "EW_G": "0", "EW_Y": "0"}},
]

_spec("DFF 采样", "seq", ["D"], ["Q"], steps=_DFF_SAMPLE_STEPS)
_spec("T 触发器 2 分频", "seq", [], ["Q"], steps=_T_FLIPFLOP_STEPS)
_spec("4 位计数器", "seq", [], ["Q0", "Q1", "Q2", "Q3"], steps=_COUNTER_STEPS)
_spec("4 位移位寄存器", "seq", ["DIN"], ["Q0", "Q1", "Q2", "Q3"], steps=_SHIFT_STEPS)
_spec("1101 序列检测", "seq", ["DIN"], ["DET"], steps=_DETECTOR_STEPS)
_spec("交通灯 FSM", "seq", ["RST"], ["NS_G", "NS_Y", "EW_G", "EW_Y"], steps=_TRAFFIC_STEPS)
_spec("4 位计数+七段显示", "seq", [], ["Q0", "Q1", "Q2", "Q3"], steps=_COUNTER_STEPS)

_SEQ_BUILDERS: dict[str, Callable[[], tuple[list[dict[str, Any]], list[dict[str, int]]]]] = {
    "DFF 采样": _build_dff_sample,
    "T 触发器 2 分频": _build_t_flipflop,
    "4 位计数器": _build_counter,
    "4 位移位寄存器": _build_shift_register,
    "1101 序列检测": _build_sequence_detector,
    "交通灯 FSM": _build_traffic_light,
    "4 位计数+七段显示": _build_counter_seg7,
}

_COMB_BUILDERS: dict[str, Callable[[], tuple[list[dict[str, Any]], list[dict[str, int]]]]] = {
    "三态总线": _build_tristate,
}


def _build_comb(name: str) -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
    spec = _SPECS[name]
    functions = minimize(spec["inputs"], spec["outputs"], spec["rows"])
    gates, wires = build_circuit(functions, spec["inputs"], spec["outputs"])
    for gate in gates:
        gate["type"] = int(gate["type"])
    return gates, wires


_ORDER: list[str] = [
    "半加器", "全加器", "2 选 1", "4 选 1", "2-4 译码器", "1 位比较器",
    "奇偶校验", "多数表决", "优先编码器 4→2", "1 位 ALU", "三态总线", "七段译码",
    "DFF 采样", "T 触发器 2 分频", "4 位计数器", "4 位移位寄存器",
    "1101 序列检测", "交通灯 FSM", "4 位计数+七段显示",
]


def _example(name: str) -> Callable[[], tuple[list[dict[str, Any]], list[dict[str, int]]]]:
    def build() -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
        if name in _COMB_BUILDERS:
            return _COMB_BUILDERS[name]()
        if _SPECS[name]["kind"] == "table":
            return _build_comb(name)
        return _SEQ_BUILDERS[name]()

    build.__doc__ = f"示例：{name}"
    return build


EXAMPLES: dict[str, Callable[[], tuple[list[dict[str, Any]], list[dict[str, int]]]]] = {
    name: _example(name) for name in _ORDER
}

# 兼容旧调用点
half_adder = EXAMPLES["半加器"]
full_adder = EXAMPLES["全加器"]


# --------------------------------------------------------------------------- #
# 自检：纯 ctypes 驱动 C++ 内核（不导入 Qt）
# --------------------------------------------------------------------------- #
_DLL_FILENAME = "logiclab_core.dll"
_LIB: ctypes.CDLL | None = None


def _core_path() -> Path:
    """定位内核动态库：环境变量 > 打包环境（_MEIPASS/exe/_internal）> 源码 build/。"""
    override = os.environ.get("LOGICLAB_CORE_DLL")
    if override:
        return Path(override)
    name = _DLL_FILENAME
    if sys.platform == "darwin":
        name = "logiclab_core.dylib"
    elif sys.platform != "win32":
        name = "logiclab_core.so"
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
        candidates += [meipass / name, exe_dir / name, exe_dir / "_internal" / name]
    candidates.append(Path(__file__).resolve().parents[3] / "build" / name)
    for cand in candidates:
        if cand.is_file():
            return cand
    return candidates[-1]


def _load_lib() -> ctypes.CDLL:
    global _LIB
    if _LIB is not None:
        return _LIB
    path = _core_path()
    if not path.is_file():
        raise FileNotFoundError(f"找不到 C++ 内核：{path}")
    lib = ctypes.CDLL(str(path))
    lib.ll_create.restype = ctypes.c_void_p
    lib.ll_destroy.argtypes = [ctypes.c_void_p]
    lib.ll_alloc.argtypes = [ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32]
    lib.ll_alloc.restype = ctypes.c_int
    lib.ll_set_gate.argtypes = [ctypes.c_void_p, ctypes.c_int32, ctypes.c_uint8,
                                ctypes.POINTER(ctypes.c_int32), ctypes.c_uint8,
                                ctypes.c_int32]
    lib.ll_set_gate.restype = ctypes.c_int
    lib.ll_compile.argtypes = [ctypes.c_void_p]
    lib.ll_compile.restype = ctypes.c_int
    lib.ll_set_signal.argtypes = [ctypes.c_void_p, ctypes.c_int32, ctypes.c_uint8]
    lib.ll_set_signal.restype = ctypes.c_int
    lib.ll_evaluate.argtypes = [ctypes.c_void_p]
    lib.ll_evaluate.restype = ctypes.c_int
    lib.ll_tick.argtypes = [ctypes.c_void_p, ctypes.c_int32]
    lib.ll_tick.restype = ctypes.c_int
    lib.ll_get_signal.argtypes = [ctypes.c_void_p, ctypes.c_int32,
                                  ctypes.POINTER(ctypes.c_uint8)]
    lib.ll_get_signal.restype = ctypes.c_int
    lib.ll_last_error.argtypes = [ctypes.c_void_p]
    lib.ll_last_error.restype = ctypes.c_char_p
    _LIB = lib
    return lib


class _Simulation:
    """把网表装载进内核，供 self_check_example 逐行/逐拍求值。"""

    def __init__(self, gates: list[dict[str, Any]], wires: list[dict[str, Any]]) -> None:
        self.lib = _load_lib()
        self._handle: Any = None
        self._pins: list[dict[int, int]] = [{} for _ in gates]
        for wire in wires:
            dst = int(wire["dst"])
            pin = int(wire["dst_pin"])
            self._pins[dst][pin] = int(wire["src"])
        self._inputs: dict[str, int] = {}
        self._outputs: dict[str, int] = {}
        for index, gate in enumerate(gates):
            gate_type = int(gate["type"])
            label = str(gate.get("label") or "")
            pins = self._pins[index]
            if pins and sorted(pins) != list(range(len(pins))):
                raise ValueError(f"第 {index} 个元件引脚编号不连续")
            if gate_type == G_IN:
                self._inputs[label] = index
            elif gate_type == G_OUT:
                self._outputs[label] = pins[0] if pins else index
        handle = self.lib.ll_create()
        if not handle:
            raise RuntimeError("内核 ll_create 失败")
        self._handle = handle
        self._build(gates)

    def _last_error(self) -> str:
        raw = self.lib.ll_last_error(self._handle)
        return "未知错误" if not raw else raw.decode("utf-8", "replace")

    def _build(self, gates: list[dict[str, Any]]) -> None:
        lib = self.lib
        if lib.ll_alloc(self._handle, len(gates), len(gates)) != 0:
            raise RuntimeError(f"内核 ll_alloc 失败：{self._last_error()}")
        for index, gate in enumerate(gates):
            pins = self._pins[index]
            inputs = [pins[pin] for pin in sorted(pins)]
            array = (ctypes.c_int32 * len(inputs))(*inputs) if inputs else (ctypes.c_int32 * 1)()
            rc = lib.ll_set_gate(self._handle, index, int(gate["type"]), array,
                                 len(inputs), index)
            if rc != 0:
                raise RuntimeError(f"第 {index} 个元件装载失败：{self._last_error()}")
        if lib.ll_compile(self._handle) != 0:
            raise RuntimeError(f"内核编译失败：{self._last_error()}")

    def close(self) -> None:
        if self._handle:
            self.lib.ll_destroy(self._handle)
            self._handle = None

    def set_inputs(self, values: dict[str, int]) -> None:
        for label, value in values.items():
            if label not in self._inputs:
                raise KeyError(f"示例缺少输入 {label}")
            if self.lib.ll_set_signal(self._handle, self._inputs[label],
                                      int(value)) != 0:
                raise RuntimeError(f"设置输入 {label} 失败：{self._last_error()}")

    def evaluate(self) -> None:
        if self.lib.ll_evaluate(self._handle) != 0:
            raise RuntimeError(f"内核求值失败：{self._last_error()}")

    def tick(self) -> None:
        if self.lib.ll_tick(self._handle, TICKS_PER_SAMPLE) != 0:
            raise RuntimeError(f"内核 tick 失败：{self._last_error()}")

    def read_outputs(self) -> dict[str, int]:
        values: dict[str, int] = {}
        for label, signal in self._outputs.items():
            buffer = ctypes.c_uint8()
            if self.lib.ll_get_signal(self._handle, signal,
                                      ctypes.byref(buffer)) != 0:
                raise RuntimeError(f"读取输出 {label} 失败：{self._last_error()}")
            values[label] = int(buffer.value)
        return values


def _fmt_value(value: Any) -> str:
    if isinstance(value, str):
        text = value.strip().upper()
        return "Z" if text == "Z" else text
    return "Z" if int(value) == SIG_Z else str(int(value))


def _fmt_pairs(pairs: dict[str, Any] | list[tuple[str, Any]]) -> str:
    items = pairs.items() if isinstance(pairs, dict) else pairs
    return ",".join(f"{name}={_fmt_value(value)}" for name, value in items)


def _check_table(spec: dict[str, Any], sim: _Simulation) -> tuple[bool, str]:
    checked = 0
    for index, (inputs, outputs) in enumerate(spec["rows"]):
        text_outputs = [str(value).strip().upper() for value in outputs]
        if "X" in text_outputs:
            continue
        sim.set_inputs({name: int(inputs[position])
                        for position, name in enumerate(spec["inputs"])})
        sim.evaluate()
        actual = sim.read_outputs()
        for position, name in enumerate(spec["outputs"]):
            expected = SIG_Z if text_outputs[position] == "Z" else int(text_outputs[position])
            if actual[name] != expected:
                return False, (
                    f"第 {index + 1} 行 ({_fmt_pairs(list(zip(spec['inputs'], inputs)))}): "
                    f"期望 {name}={_fmt_value(text_outputs[position])}, "
                    f"实得 {_fmt_value(actual[name])}"
                )
        checked += 1
    return True, f"真值表 {checked} 行全部通过"


def _check_steps(spec: dict[str, Any], sim: _Simulation) -> tuple[bool, str]:
    for index, step in enumerate(spec["steps"]):
        inputs = {name: int(value) for name, value in step.get("in", {}).items()}
        sim.set_inputs(inputs)
        sim.evaluate()
        for _ in range(int(step.get("ticks", 0))):
            sim.tick()
        sim.evaluate()
        actual = sim.read_outputs()
        for name, expected in step["out"].items():
            expected_value = SIG_Z if str(expected).strip().upper() == "Z" else int(expected)
            if actual[name] != expected_value:
                where = _fmt_pairs(inputs) if inputs else "无输入"
                return False, (
                    f"第 {index} 拍 ({where}): 期望 {name}={_fmt_value(expected)}, "
                    f"实得 {_fmt_value(actual[name])}"
                )
    return True, f"tick 序列 {len(spec['steps'])} 拍全部通过"


def self_check_example(name: str) -> tuple[bool, str]:
    """用 C++ 内核仿真指定示例，返回 (是否通过, 中文说明)。"""
    if name not in EXAMPLES:
        return False, f"未知示例：{name}"
    spec = _SPECS[name]
    sim: _Simulation | None = None
    try:
        gates, wires = EXAMPLES[name]()
        sim = _Simulation(gates, wires)
        if spec["kind"] == "table":
            return _check_table(spec, sim)
        return _check_steps(spec, sim)
    except Exception as exc:  # 自检失败需返回原因而不是抛出
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        if sim is not None:
            sim.close()
