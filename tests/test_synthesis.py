"""Quine–McCluskey 综合测试：化简正确性、常量/无关项、XOR 识别、内核往返。"""
from __future__ import annotations

import itertools
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from logiclab.synthesis import (  # noqa: E402
    ProductTerm,
    build_circuit,
    minimize,
)
from logiclab.ui.sim_bridge import CoreLoadError, resolve_core_library  # noqa: E402

try:  # 内核路径由 sim_bridge 统一解析（DLL_PATH 仅在成功后才会被赋值）
    DLL_PATH = resolve_core_library()
    KERNEL_AVAILABLE = True
except CoreLoadError:
    DLL_PATH = None
    KERNEL_AVAILABLE = False
requires_kernel = pytest.mark.skipif(
    not KERNEL_AVAILABLE, reason="仿真内核 DLL 未构建"
)

INPUT_NAMES = ["A", "B", "C", "D"]


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def _combos(n):
    return list(itertools.product(("0", "1"), repeat=n))


def _rows_from_outputs(n, outputs):
    """按最小项顺序 0..2^n-1 生成 rows（bit i = inputs[i]）。"""
    rows = []
    for m in range(1 << n):
        ins = [(m >> i) & 1 for i in range(n)]
        outs = [outputs[m]] if not isinstance(outputs[m], (list, tuple)) else list(outputs[m])
        rows.append((ins, outs))
    return rows


class _Pin:
    def __init__(self, gate, index):
        self.gate = gate
        self.index = index


class _Wire:
    def __init__(self, src_gate, dst_gate, src_pin=0, dst_pin=0):
        self.src_pin = _Pin(src_gate, src_pin)
        self.dst_pin = _Pin(dst_gate, dst_pin)


def _kernel_table(gates_data, wires_data):
    from logiclab.ui.items import GateItem
    from logiclab.ui.truth_table import generate_truth_table

    gates = []
    for gd in gates_data:
        gate = GateItem(gd["type"], gd["x"], gd["y"], n_inputs=gd.get("n_inputs"))
        gate.value_text = gd.get("value", "")
        gate.label_override = gd.get("label")
        gates.append(gate)
    wires = [
        _Wire(gates[wd["src"]], gates[wd["dst"]], wd["src_pin"], wd["dst_pin"])
        for wd in wires_data
    ]
    ins, outs, rows = generate_truth_table(gates, wires)
    return ins, outs, rows


def _assert_roundtrip(n, rows):
    names = INPUT_NAMES[:n]
    functions = minimize(names, ["Y"], rows)
    gates_data, wires_data = build_circuit(functions, names)
    _ins, _outs, table = _kernel_table(gates_data, wires_data)
    expected = {
        tuple(str(v) for v in ins): [int(v) for v in outs] for ins, outs in rows
    }
    assert len(table) == 1 << n
    for combo, out in table:
        assert "X" not in out, f"合成电路输出出现 X: {combo} -> {out}"
        assert [int(v) for v in out] == expected[tuple(combo)]


@requires_kernel
def test_random_truth_table_roundtrip(qapp):
    for n in range(1, 5):
        rng = random.Random(20261107 + n)
        for _ in range(6):
            rows = _rows_from_outputs(n, [rng.randint(0, 1) for _ in range(1 << n)])
            _assert_roundtrip(n, rows)


@requires_kernel
def test_random_two_output_roundtrip(qapp):
    rng = random.Random(97)
    rows = []
    for m in range(4):
        rows.append(
            (
                [(m >> i) & 1 for i in range(2)],
                [rng.randint(0, 1), rng.randint(0, 1)],
            )
        )
    functions = minimize(["A", "B"], ["S", "C"], rows)
    gates_data, wires_data = build_circuit(functions, ["A", "B"], ["S", "C"])
    _ins, outs, table = _kernel_table(gates_data, wires_data)
    assert [gate.label_override for gate in outs] == ["S", "C"]
    expected = {tuple(str(v) for v in ins): outs for ins, outs in rows}
    for combo, out in table:
        assert [int(v) for v in out] == expected[tuple(combo)]


def test_constant_zero_and_one():
    rows0 = _rows_from_outputs(2, [0, 0, 0, 0])
    fn0 = minimize(["A", "B"], ["Y"], rows0)[0]
    assert fn0.kind == "const0"
    assert fn0.expression == "0"
    assert fn0.terms == []
    gates0, _wires0 = build_circuit([fn0], ["A", "B"])
    types0 = [gate["type"] for gate in gates0]
    assert 8 in types0, f"缺少 G_OUT 输出门：{types0}"
    assert 9 in types0, f"缺少 G_C0 常数 0 门：{types0}"

    rows1 = _rows_from_outputs(2, [1, 1, 1, 1])
    fn1 = minimize(["A", "B"], ["Y"], rows1)[0]
    assert fn1.kind == "const1"
    assert fn1.expression == "1"
    gates1, _wires1 = build_circuit([fn1], ["A", "B"])
    assert any(gate["type"] == 10 for gate in gates1)  # G_C1


def test_dont_care_participates_in_minimization():
    # 00->0, 01->X, 10->X, 11->1：单位置与项即可覆盖 on-set，且不得覆盖 00。
    rows = [
        ([0, 0], [0]),
        ([0, 1], ["X"]),
        ([1, 0], ["X"]),
        ([1, 1], [1]),
    ]
    fn = minimize(["A", "B"], ["Y"], rows)[0]
    assert fn.kind == "sop"
    assert len(fn.terms) == 1
    term = fn.terms[0]
    assert term.literal_count == 1
    assert term.covers(3) is True
    assert term.covers(0) is False
    assert fn.expression in {"A", "B"}

    # 全 X 输出按常量 0 处理。
    all_x = _rows_from_outputs(2, ["X", "X", "X", "X"])
    fn_x = minimize(["A", "B"], ["Y"], all_x)[0]
    assert fn_x.kind == "const0"
    assert fn_x.expression == "0"


def test_xor_and_xnor_recognition(qapp):
    rows_xor = []
    rows_xnor = []
    for a in (0, 1):
        for b in (0, 1):
            rows_xor.append(([a, b], [a ^ b]))
            rows_xnor.append(([a, b], [1 - (a ^ b)]))
    fn_xor = minimize(["A", "B"], ["Sum"], rows_xor)[0]
    assert fn_xor.kind == "xor"
    assert fn_xor.expression == "A ^ B"
    assert {(t.bits, t.mask) for t in fn_xor.terms} == {(1, 3), (2, 3)}
    gates, _wires = build_circuit([fn_xor], ["A", "B"])
    assert any(gate["type"] == 5 for gate in gates)  # G_XOR

    fn_xnor = minimize(["A", "B"], ["Same"], rows_xnor)[0]
    assert fn_xnor.kind == "xnor"
    assert "^" in fn_xnor.expression
    gates_xnor, _ = build_circuit([fn_xnor], ["A", "B"])
    assert any(gate["type"] == 6 for gate in gates_xnor)  # G_XNOR


def test_half_adder_functions(qapp):
    rows = [
        ([0, 0], [0, 0]),
        ([0, 1], [1, 0]),
        ([1, 0], [1, 0]),
        ([1, 1], [0, 1]),
    ]
    functions = minimize(["A", "B"], ["Sum", "Carry"], rows)
    assert functions[0].kind == "xor"
    assert functions[1].expression == "A & B"
    gates, _wires = build_circuit(functions, ["A", "B"], ["Sum", "Carry"])
    types = [gate["type"] for gate in gates]
    assert types.count(5) == 1  # XOR
    assert types.count(0) == 1  # AND


def test_wide_input_fallback_canonical_sop():
    n = 9
    on_set = {m for m in range(1 << n) if m % 7 == 0}
    rows = [
        ([(m >> i) & 1 for i in range(n)], [1 if m in on_set else 0])
        for m in range(1 << n)
    ]
    fn = minimize([f"I{i}" for i in range(n)], ["Y"], rows)[0]
    assert fn.warnings, ">8 输入必须携带回退 warning"
    assert any("规范 SOP" in item for item in fn.warnings)
    assert len(fn.terms) == len(on_set)
    assert fn.kind == "sop"
    assert all(term.mask == (1 << n) - 1 for term in fn.terms)
    assert fn.terms[0].covers(min(on_set))


def test_deterministic_output():
    rng = random.Random(5)
    rows = _rows_from_outputs(4, [rng.randint(0, 1) for _ in range(16)])
    first = minimize(INPUT_NAMES[:4], ["Y"], rows)
    second = minimize(INPUT_NAMES[:4], ["Y"], rows)
    assert first == second


def test_build_circuit_data_shape():
    rows = [
        ([0, 0], [0]),
        ([0, 1], [1]),
        ([1, 0], [0]),
        ([1, 1], [1]),
    ]
    functions = minimize(["A", "B"], ["Y"], rows)
    gates, wires = build_circuit(functions, ["A", "B"])
    assert all(set(("type", "x", "y", "label")) <= set(gate) for gate in gates)
    assert all(0 <= gate["type"] <= 19 for gate in gates)
    for wire in wires:
        assert 0 <= wire["src"] < len(gates)
        assert 0 <= wire["dst"] < len(gates)
        assert wire["src_pin"] >= 0
        assert wire["dst_pin"] >= 0


def test_invalid_rows_raise_clear_errors():
    with pytest.raises(ValueError, match="行数|行|输入"):
        minimize(["A", "B"], ["Y"], [([0, 0], [0])])
    with pytest.raises(ValueError, match="重复"):
        minimize(
            ["A", "B"],
            ["Y"],
            [
                ([0, 0], [0]),
                ([0, 0], [1]),
                ([0, 1], [0]),
                ([1, 0], [0]),
                ([1, 1], [0]),
            ],
        )
def test_invalid_output_value_raises():
    """真值表取值只允许 0/1/X，其他值必须报错。"""
    with pytest.raises(ValueError, match="非法"):
        minimize(
            ["A", "B"],
            ["Y"],
            [
                ([0, 0], [0]),
                ([0, 1], [0]),
                ([1, 0], [0]),
                ([1, 1], [2]),
            ],
        )


def test_product_term_covers():
    term = ProductTerm(bits=0b01, mask=0b11)
    assert term.covers(0b01)
    assert not term.covers(0b10)
    assert ProductTerm(0, 0).covers(7)
