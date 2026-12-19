"""真值表工具与编辑对话框。

两部分：

1. 真值表生成（旧接口，保持不变）：按端口位置枚举输入组合，一次建内核批量求值，
   generate_truth_table / truth_table_to_csv / SEQUENTIAL_TYPES 被 main_window 与
   tests/test_synthesis.py 直接依赖，签名与行为不得改变。
2. TruthTableDialog(parent, canvas)：读取当前画布真值表、编辑 0/1/X、CSV 导入导出、
   实时显示每个输出由 synthesis.minimize() 得到的最简 SOP 表达式，并把
   build_circuit() 的结果通过 QUndoCommand 写回画布（保留撤销栈）。

真值表最多支持 MAX_DIALOG_INPUTS(8) 个输入（256 行），超限给出明确提示而不是崩溃。
"""
from __future__ import annotations

import csv
import io
import itertools

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QUndoCommand
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core_protocols import SIG_TEXT
from ..pipeline import MAX_INPUTS, parse_spec_csv_text, spec_to_csv
from ..synthesis import build_circuit, minimize
from .items import G_CLOCK, G_DFF, G_IN, G_JK, G_OUT, G_PROBE, G_SR

#: 时序元件（含扩展时序模块），真值表只支持组合电路。
SEQUENTIAL_TYPES = frozenset(
    {int(G_DFF), int(G_CLOCK), int(G_SR), int(G_JK), 21, 22, 24}
)
SEQUENTIAL_TYPES_TEXT = {
    int(G_DFF): "D 触发器",
    int(G_CLOCK): "时钟",
    int(G_SR): "SR 锁存器",
    int(G_JK): "JK 触发器",
    21: "计数器",
    22: "移位器",
    24: "寄存器堆",
}

#: 对话框支持的输入数上限（超过则拒绝生成，256 行以上不适合表格编辑）。
MAX_DIALOG_INPUTS = MAX_INPUTS

_ALLOWED_CELLS = ("0", "1", "X")


# --------------------------------------------------------------------------- #
# 旧接口：真值表生成（保持不变）
# --------------------------------------------------------------------------- #
def _position(gate):
    """返回门的场景位置；兼容 GateItem 与测试替身。"""
    pos_fn = getattr(gate, "pos", None)
    if callable(pos_fn):
        point = pos_fn()
        return float(point.x()), float(point.y())
    return float(getattr(gate, "x", 0.0)), float(getattr(gate, "y", 0.0))


def _sort_ports(port_list):
    """按 (y, x, 原始索引) 稳定排序。"""
    indexed = list(enumerate(port_list))
    indexed.sort(key=lambda pair: (*_position(pair[1]), pair[0]))
    return [gate for _, gate in indexed]


def _check_combinational(gates):
    found = []
    for gate in gates:
        gate_type = int(getattr(gate, "gate_type", -1))
        if gate_type in SEQUENTIAL_TYPES:
            found.append(SEQUENTIAL_TYPES_TEXT.get(gate_type, f"类型 {gate_type}"))
    if found:
        names = "、".join(sorted(set(found)))
        raise ValueError(
            "真值表仅支持组合电路：检测到时序元件"
            f"（{names}）。请先移除时序元件（触发器/时钟/锁存器等）再生成真值表。"
        )


def _output_value(gate_out, gate_index, gate):
    return SIG_TEXT.get(gate_out.get(gate_index[gate], 2), "X")


def _evaluate_vectors(gates, wires, input_gates, output_gates, combos):
    """一次建内核，批量求值所有输入组合，返回 [ [输出字符串...], ... ]。"""
    from .sim_bridge import SimBridge

    sim = SimBridge()
    gate_index = {gate: i for i, gate in enumerate(gates)}
    vectors = [
        {gate: (1 if value == "1" else 0) for gate, value in zip(input_gates, combo)}
        for combo in combos
    ]

    run_vectors = getattr(sim, "run_vectors", None)
    if callable(run_vectors):
        results = run_vectors(gates, wires, vectors)
        if len(results) != len(vectors):
            raise RuntimeError(
                f"SimBridge.run_vectors 返回 {len(results)} 组结果，期望 {len(vectors)} 组"
            )
        return [
            [_output_value(result, gate_index, gate) for gate in output_gates]
            for result in results
        ]

    # 过渡路径：内核尚无 run_vectors 时，也只 build 一次，逐向量改写输入。
    build = getattr(sim, "build", None)
    if not callable(build):
        # 最后的兜底：旧接口逐行求值（较慢，但保证正确性）。
        rows = []
        for combo in combos:
            for gate, value in zip(input_gates, combo):
                gate.value_text = value
            gate_out, _wire_sig = sim.run_once(gates, wires)
            rows.append([_output_value(gate_out, gate_index, gate) for gate in output_gates])
        return rows

    handle, gate_index, _incoming = build(gates, wires)
    try:
        import ctypes

        rows = []
        for vector in vectors:
            for gate, value in vector.items():
                sim.lib.ll_set_signal(handle, gate_index[gate], value)
            sim.lib.ll_evaluate(handle)
            values = []
            for gate in output_gates:
                value = ctypes.c_uint8()
                sim.lib.ll_get_gate_out(handle, gate_index[gate], ctypes.byref(value))
                values.append(SIG_TEXT.get(value.value, "X"))
            rows.append(values)
        return rows
    finally:
        sim.lib.ll_destroy(handle)


def generate_truth_table(gates, wires, max_inputs=10):
    """返回 (input_gates, output_gates, rows)。

    * 端口按 (y, x) 排序；
    * rows 为 [(输入值列表, 输出值列表), ...]，值均为 "0"/"1"/"X"/"Z"；
    * 组合电路一次建内核批量求值；
    * 时序电路或输入数超过 max_inputs 时抛出带说明的 ValueError。
    """
    gates = list(gates)
    wires = list(wires)
    input_gates = _sort_ports(
        [gate for gate in gates if int(getattr(gate, "gate_type", -1)) == int(G_IN)]
    )
    output_gates = _sort_ports(
        [
            gate
            for gate in gates
            if int(getattr(gate, "gate_type", -1)) in (int(G_OUT), int(G_PROBE))
        ]
    )
    _check_combinational(gates)
    if not input_gates:
        raise ValueError("没有输入门")
    if len(input_gates) > max_inputs:
        raise ValueError(
            f"输入门太多（{len(input_gates)} 个），真值表最多支持 {max_inputs} 个输入"
            f"（即 {1 << max_inputs} 行）。请减少输入或拆分电路。"
        )

    combos = list(itertools.product(("0", "1"), repeat=len(input_gates)))
    saved = {gate: getattr(gate, "value_text", "") for gate in input_gates}
    try:
        values = _evaluate_vectors(gates, wires, input_gates, output_gates, combos)
    finally:
        for gate, value in saved.items():
            gate.value_text = value
    rows = [(list(combo), output) for combo, output in zip(combos, values)]
    return input_gates, output_gates, rows


def truth_table_to_csv(input_gates, output_gates, rows):
    """把真值表转成 CSV 文本（含表头转义，行尾使用换行符）。"""
    headers = []
    for index, gate in enumerate(input_gates):
        headers.append(getattr(gate, "label_override", None) or f"In{index + 1}")
    for index, gate in enumerate(output_gates):
        headers.append(getattr(gate, "label_override", None) or f"Out{index + 1}")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(headers)
    for ins, outs in rows:
        writer.writerow([str(value) for value in list(ins) + list(outs)])
    return buffer.getvalue().rstrip("\n")


# --------------------------------------------------------------------------- #
# 新增辅助函数（Qt 无关，对话框与命令行共用）
# --------------------------------------------------------------------------- #
def _names_from_ports(input_gates, output_gates):
    input_names = [
        getattr(gate, "label_override", None) or f"In{index + 1}"
        for index, gate in enumerate(input_gates)
    ]
    output_names = [
        getattr(gate, "label_override", None) or f"Out{index + 1}"
        for index, gate in enumerate(output_gates)
    ]
    return input_names, output_names


def minimal_expressions(input_names, output_names, rows):
    """对每个输出求最简表达式，返回 [{name, kind, expression, warnings}]。"""
    functions = minimize(list(input_names), list(output_names), list(rows))
    result = []
    for function in functions:
        result.append(
            {
                "name": function.name,
                "kind": function.kind,
                "expression": function.expression,
                "warnings": list(getattr(function, "warnings", []) or []),
            }
        )
    return result


def parse_truth_table_csv(text):
    """解析 CSV 真值表文本，返回 {input_names, output_names, rows}。"""
    return parse_spec_csv_text(text)


def validate_spec_rows(input_names, output_names, rows):
    """校验真值表是否覆盖全部 2^n 组合；不完整时抛中文 ValueError。"""
    n = len(input_names)
    expected = 1 << n
    if len(rows) != expected:
        raise ValueError(f"{n} 个输入需要 {expected} 行，实际 {len(rows)} 行")
    seen = set()
    for index, (ins, outs) in enumerate(rows, start=1):
        key = tuple(str(value) for value in ins)
        if len(key) != n:
            raise ValueError(f"第 {index} 行输入个数 {len(key)}，应为 {n}")
        if len(list(outs)) != len(output_names):
            raise ValueError(
                f"第 {index} 行输出个数 {len(list(outs))}，应为 {len(output_names)}"
            )
        if key in seen:
            raise ValueError(f"第 {index} 行输入组合与其他行重复")
        seen.add(key)
    if len(seen) != expected:
        raise ValueError(f"真值表不完整：{n} 个输入需要 {expected} 行不重复组合")


# --------------------------------------------------------------------------- #
# 撤销命令：整块电路替换
# --------------------------------------------------------------------------- #
class _ApplyCircuitCommand(QUndoCommand):
    """用 QUndoCommand 包住 project.load_data，撤销/重做都恢复整块电路。"""

    def __init__(self, canvas, new_data, old_data, text="生成最简电路"):
        super().__init__(text)
        self.canvas = canvas
        self.new_data = new_data
        self.old_data = old_data

    def _apply(self, data):
        from . import project

        canvas = self.canvas
        # load_data 内部通过 canvas._create_wire 建线，record 默认取 _undo_enabled；
        # 这里临时关闭撤销录制，等价于 record=False，避免撤销栈自嵌套。
        enabled = None
        setter = getattr(canvas, "set_undo_enabled", None)
        getter = getattr(canvas, "undo_enabled", None)
        if callable(setter) and callable(getter):
            enabled = bool(getter())
            setter(False)
        try:
            project.load_data(data, canvas)
        finally:
            if enabled is not None:
                setter(enabled)
        schedule = getattr(canvas, "schedule_sim", None)
        if callable(schedule):
            schedule()

    def redo(self):
        self._apply(self.new_data)

    def undo(self):
        self._apply(self.old_data)


def _canvas_ready(canvas):
    """判断画布对象是否提供读写电路所需的最小接口。"""
    if canvas is None:
        return False
    needed = ("all_gates", "all_wires", "clear_all", "scene")
    return all(callable(getattr(canvas, name, None)) for name in needed)


# --------------------------------------------------------------------------- #
# 真值表对话框
# --------------------------------------------------------------------------- #
class TruthTableDialog(QDialog):
    """真值表编辑对话框：读画布 / 编辑 0/1/X / CSV / 最简表达式 / 写回电路。

    典型接线（main_window）：TruthTableDialog(self, self.canvas).exec()。
    """

    def __init__(self, parent=None, canvas=None):
        super().__init__(parent)
        self.canvas = canvas
        self._input_names = []
        self._output_names = []
        self._updating = False
        self._error = ""
        self._load_error = ""
        self._expression_timer = QTimer(self)
        self._expression_timer.setSingleShot(True)
        self._expression_timer.setInterval(250)
        self._expression_timer.timeout.connect(self._refresh_expressions)

        self.setWindowTitle("真值表与最简表达式")
        self.resize(920, 620)
        self._build_ui()
        if _canvas_ready(canvas):
            self.reload_from_canvas()
        else:
            self._set_error(
                "未提供可用的画布：无法读取当前电路。"
                "可以点「导入 CSV…」手工载入真值表；生成电路需要主窗口画布。"
            )

    # ---- UI ----
    def _build_ui(self):
        outer = QVBoxLayout(self)

        self.info_label = QLabel("正在读取电路真值表…")
        self.info_label.setWordWrap(True)
        outer.addWidget(self.info_label)

        toolbar = QHBoxLayout()
        self.btn_reload = QPushButton("重新读取电路")
        self.btn_import = QPushButton("导入 CSV…")
        self.btn_export = QPushButton("导出 CSV…")
        self.btn_generate = QPushButton("生成最简电路")
        self.btn_reload.clicked.connect(self.reload_from_canvas)
        self.btn_import.clicked.connect(self.import_csv)
        self.btn_export.clicked.connect(self.export_csv)
        self.btn_generate.clicked.connect(self.generate_circuit)
        for button in (self.btn_reload, self.btn_import, self.btn_export, self.btn_generate):
            toolbar.addWidget(button)
        toolbar.addStretch(1)
        outer.addLayout(toolbar)

        body = QHBoxLayout()
        self.table = QTableWidget(0, 0, self)
        self.table.setEditTriggers(
            QAbstractItemView.DoubleClicked
            | QAbstractItemView.SelectedClicked
            | QAbstractItemView.EditKeyPressed
        )
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.itemChanged.connect(self._on_item_changed)
        body.addWidget(self.table, 3)

        right = QWidget(self)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        right_layout.addWidget(QLabel("每个输出的最简表达式："))
        self.expression_list = QListWidget(right)
        self.expression_list.setWordWrap(True)
        right_layout.addWidget(self.expression_list, 1)
        body.addWidget(right, 2)
        outer.addLayout(body, 1)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        outer.addWidget(self.status_label)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.accept)
        bottom.addWidget(self.btn_close)
        outer.addLayout(bottom)

    # ---- 读取画布 ----
    def reload_from_canvas(self):
        """从画布重新生成真值表；任何失败都转成界面提示，不抛异常。"""
        if not _canvas_ready(self.canvas):
            self._set_error(
                "当前没有可用的画布，无法读取电路。请先打开主窗口画布，或用「导入 CSV…」。"
            )
            return
        try:
            gates = list(self.canvas.all_gates())
            wires = list(self.canvas.all_wires())
        except Exception as exc:  # noqa: BLE001 - 画布异常不应让对话框崩溃
            self._set_error(f"读取画布失败：{type(exc).__name__}: {exc}")
            return
        try:
            input_gates, output_gates, rows = generate_truth_table(
                gates, wires, max_inputs=MAX_DIALOG_INPUTS
            )
        except ValueError as exc:
            self._set_error(str(exc))
            self._show_warning("无法生成真值表", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self._set_error(f"生成真值表失败：{type(exc).__name__}: {exc}")
            self._show_warning("生成真值表失败", f"{type(exc).__name__}: {exc}")
            return
        input_names, output_names = _names_from_ports(input_gates, output_gates)
        if not output_names:
            self._set_error("电路没有输出元件（输出/探针），无法显示真值表。请先放置输出元件。")
            return
        self._fill_table(input_names, output_names, rows)
        self._load_error = ""
        self._set_status(
            f"已读取电路：{len(input_names)} 个输入、{len(output_names)} 个输出，"
            f"共 {len(rows)} 行。输出列可改为 0/1/X，输入列按枚举自动填充。"
        )
        self._refresh_expressions()

    def _fill_table(self, input_names, output_names, rows):
        self._updating = True
        try:
            self._input_names = [str(name) for name in input_names]
            self._output_names = [str(name) for name in output_names]
            self.table.clear()
            self.table.setColumnCount(len(self._input_names) + len(self._output_names))
            self.table.setRowCount(len(rows))
            self.table.setHorizontalHeaderLabels([*self._input_names, *self._output_names])
            for column in range(len(self._input_names)):
                item = self.table.horizontalHeaderItem(column)
                if item is not None:
                    item.setToolTip("输入列：由枚举自动生成，不可编辑")
            for row_index, (ins, outs) in enumerate(rows):
                for column, value in enumerate(list(ins)):
                    self._set_cell(row_index, column, str(value), editable=False)
                for offset, value in enumerate(list(outs)):
                    self._set_cell(
                        row_index, len(self._input_names) + offset, str(value), editable=True
                    )
            header = self.table.horizontalHeader()
            header.setSectionResizeMode(QHeaderView.ResizeToContents)
            header.setStretchLastSection(True)
            self.btn_generate.setEnabled(True)
        finally:
            self._updating = False

    def _set_cell(self, row, column, text, editable):
        item = QTableWidgetItem(text)
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if editable:
            flags |= Qt.ItemIsEditable
        item.setFlags(flags)
        item.setTextAlignment(Qt.AlignCenter)
        self.table.setItem(row, column, item)

    def _on_item_changed(self, item):
        if self._updating:
            return
        column = item.column()
        if column < len(self._input_names):
            self._updating = True
            try:
                item.setText(self._expected_input(row=item.row(), column=column))
            finally:
                self._updating = False
            return
        text = (item.text() or "").strip().upper()
        if text not in _ALLOWED_CELLS:
            self._updating = True
            try:
                item.setText("X")
            finally:
                self._updating = False
            self._set_status("输出列只允许 0、1、X 三种取值，已改为 X。")
        elif text != item.text():
            self._updating = True
            try:
                item.setText(text)
            finally:
                self._updating = False
        self._expression_timer.start()

    def _expected_input(self, row, column):
        combos = list(itertools.product(("0", "1"), repeat=len(self._input_names)))
        if 0 <= row < len(combos) and 0 <= column < len(combos[row]):
            return combos[row][column]
        return "0"

    # ---- 收集/表达式 ----
    def _collect_spec(self):
        """从表格收集 (input_names, output_names, rows)；不完整时抛 ValueError。"""
        if not self._input_names or not self._output_names:
            raise ValueError("真值表尚未载入：请先读取电路或导入 CSV")
        expected = 1 << len(self._input_names)
        if self.table.rowCount() != expected:
            raise ValueError(
                f"{len(self._input_names)} 个输入需要 {expected} 行，"
                f"当前只有 {self.table.rowCount()} 行"
            )
        rows = []
        for row in range(self.table.rowCount()):
            ins = []
            outs = []
            for column in range(self.table.columnCount()):
                item = self.table.item(row, column)
                text = (item.text() if item is not None else "").strip().upper()
                if column < len(self._input_names):
                    ins.append(text or "0")
                else:
                    outs.append(text if text in _ALLOWED_CELLS else "X")
            rows.append((ins, outs))
        validate_spec_rows(self._input_names, self._output_names, rows)
        return list(self._input_names), list(self._output_names), rows

    def _refresh_expressions(self):
        self.expression_list.clear()
        try:
            input_names, output_names, rows = self._collect_spec()
            expressions = minimal_expressions(input_names, output_names, rows)
        except ValueError as exc:
            self.expression_list.addItem(f"（暂不可化简：{exc}）")
            return
        except Exception as exc:  # noqa: BLE001
            self.expression_list.addItem(f"（化简出错：{type(exc).__name__}: {exc}）")
            return
        for column, expression in enumerate(expressions):
            text = f"{expression['name']} = {expression['expression']}"
            kind = expression["kind"]
            if kind in ("xor", "xnor"):
                text += f"   [{kind.upper()}]"
            elif kind in ("const0", "const1"):
                text += "   [常量]"
            self.expression_list.addItem(text)
            item = self.table.horizontalHeaderItem(len(self._input_names) + column)
            if item is not None:
                item.setToolTip(f"最简表达式：{expression['expression']}")
            for warning in expression["warnings"]:
                self.expression_list.addItem(f"  ⚠ {warning}")

    # ---- CSV ----
    def import_csv(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, "导入真值表 CSV", "", "CSV 文件 (*.csv);;所有文件 (*)"
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8-sig") as handle:
                spec = parse_truth_table_csv(handle.read())
            input_names = [str(name) for name in spec["input_names"]]
            output_names = [str(name) for name in spec["output_names"]]
            raw_rows = spec["rows"]
            if len(input_names) > MAX_DIALOG_INPUTS:
                raise ValueError(
                    f"CSV 有 {len(input_names)} 个输入，超过上限 {MAX_DIALOG_INPUTS}"
                    f"（最多 {1 << MAX_DIALOG_INPUTS} 行）"
                )
            if not output_names:
                raise ValueError("CSV 没有输出列")
            expected = 1 << len(input_names)
            if len(raw_rows) != expected:
                raise ValueError(
                    f"{len(input_names)} 个输入需要 {expected} 行，CSV 只有 {len(raw_rows)} 行"
                )
            rows = []
            for row in raw_rows:
                flat = list(row)
                rows.append((flat[: len(input_names)], flat[len(input_names):]))
            validate_spec_rows(input_names, output_names, rows)
        except ValueError as exc:
            self._show_warning("CSV 导入失败", str(exc))
            self._set_status(f"CSV 导入失败：{exc}")
            return
        except OSError as exc:
            self._show_warning("CSV 导入失败", f"无法读取文件：{exc}")
            return
        self._fill_table(input_names, output_names, rows)
        self._set_status(f"已从 CSV 导入：{len(input_names)} 个输入、{len(output_names)} 个输出。")
        self._refresh_expressions()

    def export_csv(self):
        try:
            input_names, output_names, rows = self._collect_spec()
        except ValueError as exc:
            self._show_warning("CSV 导出失败", str(exc))
            return
        path, _filter = QFileDialog.getSaveFileName(
            self, "导出真值表 CSV", "truth_table.csv", "CSV 文件 (*.csv)"
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        text = spec_to_csv(input_names, output_names, rows)
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as handle:
                handle.write(text + "\n")
        except OSError as exc:
            self._show_warning("CSV 导出失败", f"无法写入文件：{exc}")
            return
        self._set_status(f"已导出 CSV：{path}")

    # ---- 生成电路 ----
    def generate_circuit(self):
        try:
            input_names, output_names, rows = self._collect_spec()
        except ValueError as exc:
            self._show_warning("无法生成最简电路", str(exc))
            return
        if len(input_names) > MAX_DIALOG_INPUTS:
            self._show_warning(
                "无法生成最简电路",
                f"输入数 {len(input_names)} 超过上限 {MAX_DIALOG_INPUTS}，请减少输入或拆分电路。",
            )
            return
        try:
            functions = minimize(input_names, output_names, rows)
            gates, wires = build_circuit(functions, input_names, output_names)
        except ValueError as exc:
            self._show_warning("无法生成最简电路", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self._show_warning("无法生成最简电路", f"{type(exc).__name__}: {exc}")
            return
        if not _canvas_ready(self.canvas):
            self._show_warning(
                "无法写回画布",
                "当前对话框没有连接画布：请从主窗口打开本对话框后再生成电路。",
            )
            return
        from . import project

        try:
            old_data = project.serialize_canvas(self.canvas)
        except Exception:  # noqa: BLE001 - 空画布可能序列化失败
            old_data = {"version": project.FILE_VERSION, "gates": [], "wires": []}
        # project.load_data 要求每个元件带 id，连线用门下标索引 src/dst。
        gates_with_id = [dict(gate, id=index) for index, gate in enumerate(gates)]
        new_data = {
            "version": project.FILE_VERSION,
            "gates": gates_with_id,
            "wires": wires,
        }
        command = _ApplyCircuitCommand(self.canvas, new_data, old_data, "生成最简电路")
        emit = getattr(self.canvas, "_emit_command", None)
        getter = getattr(self.canvas, "undo_enabled", None)
        if callable(emit) and callable(getter) and getter():
            emit(command)
            hint = "已生成最简电路并写入画布，可用「撤销」还原。"
        else:
            command.redo()
            hint = "已生成最简电路并写入画布（当前画布未启用撤销栈，无法撤销）。"
        self.reload_from_canvas()
        self._set_status(hint)

    # ---- 小工具 ----
    def _set_status(self, text):
        self.status_label.setText(text)

    def _set_error(self, text):
        self._error = text
        self.status_label.setText(text)
        self.btn_generate.setEnabled(False)
        self.expression_list.clear()
        self.expression_list.addItem("（没有可用的真值表）")

    def _show_warning(self, title, message):
        """非模态警告框：不阻塞调用方，无头环境下也不会卡住。"""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(title)
        box.setText(message)
        boxes = getattr(self, "_warn_boxes", None)
        if boxes is None:
            boxes = []
            self._warn_boxes = boxes
        boxes.append(box)

        def _drop(_code=-1, target=box):
            if target in boxes:
                boxes.remove(target)

        box.finished.connect(_drop)
        box.open()


__all__ = [
    "MAX_DIALOG_INPUTS",
    "SEQUENTIAL_TYPES",
    "SEQUENTIAL_TYPES_TEXT",
    "TruthTableDialog",
    "generate_truth_table",
    "minimal_expressions",
    "parse_truth_table_csv",
    "truth_table_to_csv",
    "validate_spec_rows",
]
