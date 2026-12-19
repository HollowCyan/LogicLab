"""电路复杂度分析：真实指标（门数 / 连线数 / 关键路径 / 高扇出 / 未连接）。

刻意不依赖任何 ai / plugin 模块；时序指标复用 vcd_export 的实现。
"""
from __future__ import annotations

from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from .items import G_C0, G_C1, G_CLOCK, G_IN, GATE_LABELS

HIGH_FANOUT = 3
SOURCE_TYPES = (G_IN, G_C0, G_C1, G_CLOCK)


def _gate_name(gate, index=None) -> str:
    label = getattr(gate, "label_override", None)
    if label:
        return str(label)
    gate_type = getattr(gate, "gate_type", None)
    base = GATE_LABELS.get(gate_type, "元件")
    pos = getattr(gate, "pos", None)
    if callable(pos):
        try:
            point = pos()
            return f"{base}@({point.x():.0f},{point.y():.0f})"
        except Exception:
            pass
    if index is not None:
        return f"{base}#{index}"
    return base


def _connected(pin) -> bool:
    return bool(getattr(pin, "connections", None))


def _fanout(gates, wires) -> dict:
    counts = {id(g): 0 for g in gates}
    for wire in wires:
        src_pin = getattr(wire, "src_pin", None)
        src_gate = getattr(src_pin, "gate", None)
        if src_gate is not None and id(src_gate) in counts:
            counts[id(src_gate)] += 1
    return counts


def build_analysis(gates, wires) -> str:
    """返回纯文本分析报告（不依赖 Qt，便于测试）。"""
    gates = list(gates or [])
    wires = list(wires or [])
    if not gates:
        return "画布为空：请先放置元件或打开示例，再运行电路复杂度分析。"

    lines = ["=== 电路复杂度分析 ===",
             f"元件(门)数：{len(gates)}",
             f"连线数：{len(wires)}"]

    dist = {}
    for gate in gates:
        gate_type = getattr(gate, "gate_type", None)
        dist[gate_type] = dist.get(gate_type, 0) + 1
    ordered = sorted(dist.items(), key=lambda kv: (-kv[1], str(kv[0])))
    lines.append("类型分布：" + "、".join(
        f"{GATE_LABELS.get(t, '?')}×{n}" for t, n in ordered))

    lines.append("")
    try:
        from ..vcd_export import compute_critical_path, timing_report
        length, path = compute_critical_path(gates, wires)
        lines.append(f"最大级数（关键路径）：{length} 级")
        if path:
            lines.append("关键路径：" + " → ".join(str(p) for p in path))
        lines.append("")
        lines.append("--- 时序分析报告 ---")
        lines.append(timing_report(gates, wires))
    except Exception as exc:
        lines.append("最大级数（关键路径）：无法计算（时序分析模块不可用）")
        lines.append(f"　原因：{exc!r}")

    lines.append("")
    counts = _fanout(gates, wires)
    high = [(g, counts.get(id(g), 0)) for g in gates if counts.get(id(g), 0) >= HIGH_FANOUT]
    high.sort(key=lambda item: -item[1])
    if high:
        lines.append(f"高扇出门（扇出 ≥ {HIGH_FANOUT}）：")
        for gate, count in high:
            lines.append(f"  • {_gate_name(gate)} → 扇出 {count}")
    else:
        max_fanout = max(counts.values(), default=0)
        lines.append(f"高扇出门：无（最大扇出 {max_fanout}）")

    orphan = []
    dangling = []
    for gate in gates:
        in_pins = list(getattr(gate, "in_pins", []) or [])
        out_pins = list(getattr(gate, "out_pins", []) or [])
        pins = in_pins + out_pins
        if pins and not any(_connected(p) for p in pins):
            orphan.append(gate)
            continue
        if getattr(gate, "gate_type", None) in SOURCE_TYPES:
            continue
        free = [i for i, pin in enumerate(in_pins) if not _connected(pin)]
        if free:
            dangling.append((gate, free))

    lines.append("")
    if orphan:
        lines.append(f"未连接元件（{len(orphan)}）：")
        for gate in orphan:
            lines.append(f"  • {_gate_name(gate)}")
    else:
        lines.append("未连接元件：无")
    if dangling:
        lines.append(f"存在悬空输入的门（{len(dangling)}）：")
        for gate, free in dangling:
            pins = "、".join(f"In{i}" for i in free)
            lines.append(f"  • {_gate_name(gate)} → 未连接引脚 {pins}")
    else:
        lines.append("悬空输入：无")

    return "\n".join(lines)


class CircuitAnalysisDialog(QDialog):
    def __init__(self, parent=None, text=""):
        super().__init__(parent)
        self.setWindowTitle("电路复杂度分析")
        self.resize(640, 520)
        lay = QVBoxLayout(self)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.view.setFont(QFont("Consolas"))
        self.view.setPlainText(text)
        lay.addWidget(self.view, 1)
        btns = QHBoxLayout()
        self.btn_copy = QPushButton("复制")
        self.btn_close = QPushButton("关闭")
        self.btn_close.setDefault(True)
        btns.addWidget(self.btn_copy)
        btns.addStretch(1)
        btns.addWidget(self.btn_close)
        lay.addLayout(btns)
        self.btn_copy.clicked.connect(self._copy)
        self.btn_close.clicked.connect(self.accept)

    def _copy(self):
        try:
            QGuiApplication.clipboard().setText(self.view.toPlainText())
            self.btn_copy.setText("已复制 ✓")
        except Exception:
            self.btn_copy.setText("复制失败")


def show_circuit_analysis(parent, gates, wires) -> None:
    """显示电路复杂度分析对话框（模态）。"""
    text = build_analysis(gates, wires)
    CircuitAnalysisDialog(parent, text).exec()
