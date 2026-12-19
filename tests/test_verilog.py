"""Verilog 导出测试：module 头、端口、真实连线（防「连线全 1'b0」回归）。

export_verilog 接受 duck-typed 电路对象（all_gates/all_wires），
因此这里用轻量 stub，不启动 Qt。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

verilog_io = pytest.importorskip("logiclab.verilog_io", reason="src/logiclab/verilog_io.py 不可用")
GateType = pytest.importorskip("logiclab.core_protocols", reason="缺少 core_protocols").GateType


class _Pin:
    def __init__(self, gate: _Gate | None = None) -> None:
        self.gate = gate
        self.connections: list[_Wire] = []


class _Wire:
    def __init__(self, src_pin: _Pin) -> None:
        self.src_pin = src_pin


class _Gate:
    def __init__(self, gate_type: int, in_count: int = 0, out_count: int = 1) -> None:
        self.gate_type = gate_type
        self.in_pins = [_Pin(self) for _ in range(in_count)]
        self.out_pins = [_Pin(self) for _ in range(out_count)]


class _Circuit:
    def __init__(self, gates: list[_Gate]) -> None:
        self._gates = gates

    def all_gates(self) -> list[_Gate]:
        return self._gates

    def all_wires(self) -> list[_Wire]:
        return []


def _connect(dst: _Pin, src: _Pin) -> None:
    dst.connections.append(_Wire(src))


def _export(tmp_path: Path, gates: list[_Gate]) -> str:
    out = tmp_path / "circuit.v"
    verilog_io.export_verilog(_Circuit(gates), str(out))
    assert out.is_file(), "export_verilog 未生成文件"
    return out.read_text(encoding="utf-8")


def test_export_and_gate(tmp_path: Path) -> None:
    in0 = _Gate(int(GateType.G_IN), 0, 1)
    in1 = _Gate(int(GateType.G_IN), 0, 1)
    and_g = _Gate(int(GateType.G_AND), 2, 1)
    out0 = _Gate(int(GateType.G_OUT), 1, 0)
    _connect(and_g.in_pins[0], in0.out_pins[0])
    _connect(and_g.in_pins[1], in1.out_pins[0])
    _connect(out0.in_pins[0], and_g.out_pins[0])

    text = _export(tmp_path, [in0, in1, and_g, out0])

    assert "module logiclab_circuit (" in text, "缺少 module 头"
    assert "endmodule" in text, "缺少 endmodule"
    # 端口声明
    assert "input in0;" in text and "input in1;" in text, "缺少输入端口声明"
    assert "output out0;" in text, "缺少输出端口声明"
    assert "  in0," in text, "端口列表中缺少 in0"
    # 内部线与真实门实例
    assert "wire w0;" in text, "缺少内部 wire 声明"
    assert "and g0 (w0, in0, in1);" in text, f"AND 实例连线不正确：\n{text}"
    # 门实例本身不得出现悬空常数
    assert "and g0 (1'b0" not in text, f"AND 实例输入出现悬空常数：\n{text}"


def test_export_not_gate(tmp_path: Path) -> None:
    in0 = _Gate(int(GateType.G_IN), 0, 1)
    not_g = _Gate(int(GateType.G_NOT), 1, 1)
    out0 = _Gate(int(GateType.G_OUT), 1, 0)
    _connect(not_g.in_pins[0], in0.out_pins[0])
    _connect(out0.in_pins[0], not_g.out_pins[0])

    text = _export(tmp_path, [in0, not_g, out0])

    assert "not g0 (w0, in0);" in text, f"NOT 实例连线不正确：\n{text}"


def test_internal_wire_assignment_resolves(tmp_path: Path) -> None:
    """输出端口连到内部门时应引用 w 号，而不是悬空 1'b0。"""
    in0 = _Gate(int(GateType.G_IN), 0, 1)
    in1 = _Gate(int(GateType.G_IN), 0, 1)
    and_g = _Gate(int(GateType.G_AND), 2, 1)
    out0 = _Gate(int(GateType.G_OUT), 1, 0)
    _connect(and_g.in_pins[0], in0.out_pins[0])
    _connect(and_g.in_pins[1], in1.out_pins[0])
    _connect(out0.in_pins[0], and_g.out_pins[0])
    text = _export(tmp_path, [in0, in1, and_g, out0])
    assert "assign out0 = w0;" in text, f"输出未连到内部信号：\n{text}"


def test_export_has_no_qt_dependency(tmp_path: Path) -> None:
    """导出应能在无界面环境下完成（不得隐式创建 QApplication）。"""
    in0 = _Gate(int(GateType.G_IN), 0, 1)
    out0 = _Gate(int(GateType.G_OUT), 1, 0)
    _connect(out0.in_pins[0], in0.out_pins[0])
    text = _export(tmp_path, [in0, out0])
    assert "assign out0 = in0;" in text, f"直连导出应指向输入端口：\n{text}"
