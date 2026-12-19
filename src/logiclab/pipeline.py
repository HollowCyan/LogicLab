"""无 GUI 的验证与报告流水线。

输入可以是**规格**（真值表：input_names / output_names / rows），也可以是
**网表**（gates / wires，即 .logiclab 的电路数据）。流程：生成/接收电路 ->
纯 ctypes 调用 C++ 内核逐行仿真 -> 与真值表比对 -> 统计门数/连线数/关键路径 ->
写出 Markdown 与自包含 HTML 报告。

约束：本模块只依赖标准库与 core_protocols/synthesis/selfcheck，绝不导入
PySide6 或任何 ui.* 模块，因此可在无 GUI 环境（CI、--selftest）运行。
失败一律转成 PipelineReport(ok=False, errors=[...])，不向调用方抛异常。
"""
from __future__ import annotations

import csv
import html as _html
import io
import itertools
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .core_protocols import SIG_TEXT, SIG_X, GateType
from .synthesis import build_circuit, minimize

__all__ = [
    "MAX_INPUTS",
    "SEQUENTIAL_TYPES",
    "PipelineReport",
    "run_pipeline",
    "parse_spec_csv_text",
    "parse_spec_csv",
    "spec_to_csv",
    "load_project_file",
    "validate_netlist",
    "evaluate_netlist",
    "derive_behavior",
    "critical_path_netlist",
    "verify_equivalence",
]

#: 真值表/穷举校验支持的输入数上限（2**8 = 256 行）。
MAX_INPUTS = 8

G_IN = int(GateType.G_IN)
G_OUT = int(GateType.G_OUT)
G_PROBE = int(GateType.G_PROBE)
G_C0 = int(GateType.G_C0)
G_C1 = int(GateType.G_C1)

#: 时序元件（流水线只校验组合电路）。
SEQUENTIAL_TYPES = frozenset(
    {
        int(GateType.G_DFF),
        int(GateType.G_CLOCK),
        int(GateType.G_SR),
        int(GateType.G_JK),
        int(GateType.G_COUNTER),
        int(GateType.G_SHIFTER),
        int(GateType.G_REGFILE),
    }
)
SEQUENTIAL_TEXT = {
    int(GateType.G_DFF): "D 触发器",
    int(GateType.G_CLOCK): "时钟",
    int(GateType.G_SR): "SR 锁存器",
    int(GateType.G_JK): "JK 触发器",
    int(GateType.G_COUNTER): "计数器",
    int(GateType.G_SHIFTER): "移位器",
    int(GateType.G_REGFILE): "寄存器堆",
}

#: 各元件默认输入引脚数，与 ui/items.py 的 GATE_INPUTS 保持一致；
#: 这里复制一份纯整数表，避免导入 Qt 依赖。
GATE_INPUTS = {
    int(GateType.G_AND): 2,
    int(GateType.G_OR): 2,
    int(GateType.G_NOT): 1,
    int(GateType.G_NAND): 2,
    int(GateType.G_NOR): 2,
    int(GateType.G_XOR): 2,
    int(GateType.G_XNOR): 2,
    G_IN: 0,
    G_OUT: 1,
    G_C0: 0,
    G_C1: 0,
    int(GateType.G_DFF): 2,
    int(GateType.G_CLOCK): 0,
    int(GateType.G_BUF): 1,
    int(GateType.G_PROBE): 1,
    int(GateType.G_TRI): 2,
    int(GateType.G_MUX): 3,
    int(GateType.G_SR): 2,
    int(GateType.G_JK): 3,
    int(GateType.G_SEG7): 4,
}


# --------------------------------------------------------------------------- #
# 报告数据结构
# --------------------------------------------------------------------------- #
@dataclass
class PipelineReport:
    """流水线结果。ok 为真表示无错误且逐行比对全部一致。"""

    ok: bool
    markdown: str = ""
    html_path: str | None = None
    stats: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "markdown": self.markdown,
            "html_path": self.html_path,
            "stats": dict(self.stats),
            "errors": list(self.errors),
        }


# --------------------------------------------------------------------------- #
# 取值 / 规格归一化
# --------------------------------------------------------------------------- #
def normalize_cell(value: Any) -> str:
    """把 0/1/X 各种写法归一化为 "0"/"1"/"X"；非法值抛中文 ValueError。"""
    if value is None:
        return "X"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        if value in (0, 1):
            return str(int(value))
        if value == 2:
            return "X"
        raise ValueError(f"非法真值表取值：{value!r}（只允许 0/1/X）")
    if isinstance(value, str):
        text = value.strip().upper()
        if text in ("0", "FALSE", "L"):
            return "0"
        if text in ("1", "TRUE", "H"):
            return "1"
        if text in ("X", "-", "?", "DC", "DONTCARE", "DON'T CARE", "无关项"):
            return "X"
        raise ValueError(f"非法真值表取值：{value!r}（只允许 0/1/X）")
    raise ValueError(f"非法真值表取值：{value!r}（只允许 0/1/X）")


def _normalize_spec(source: dict[str, Any]):
    """校验规格 dict，返回 (输入名, 输出名, [(输入值, 输出值)])。"""
    input_names = [str(name).strip() for name in source.get("input_names") or []]
    output_names = [str(name).strip() for name in source.get("output_names") or []]
    rows = source.get("rows") or []
    if not input_names:
        raise ValueError("规格缺少输入名（input_names 不能为空）")
    if not output_names:
        raise ValueError("规格缺少输出名（output_names 不能为空）")
    if any(not name for name in input_names + output_names):
        raise ValueError("输入/输出名不能为空字符串")
    if len(set(input_names)) != len(input_names):
        raise ValueError("输入名必须唯一")
    if len(set(output_names)) != len(output_names):
        raise ValueError("输出名必须唯一")
    if not rows:
        raise ValueError("真值表为空：rows 不能为空")
    n = len(input_names)
    m = len(output_names)
    expected = 1 << n
    if len(rows) != expected:
        raise ValueError(f"{n} 个输入需要 {expected} 行真值表，实际给了 {len(rows)} 行")
    normalized = []
    seen = set()
    for index, row in enumerate(rows, start=1):
        if isinstance(row, (list, tuple)) and len(row) == 2 and isinstance(row[0], (list, tuple)):
            ins, outs = list(row[0]), list(row[1])
        else:
            flat = list(row)
            if len(flat) != n + m:
                raise ValueError(
                    f"第 {index} 行有 {len(flat)} 个取值，应为 {n + m} 个（{n} 输入 + {m} 输出）"
                )
            ins, outs = flat[:n], flat[n:]
        if len(ins) != n:
            raise ValueError(f"第 {index} 行输入个数为 {len(ins)}，应为 {n}")
        if len(outs) != m:
            raise ValueError(f"第 {index} 行输出个数为 {len(outs)}，应为 {m}")
        ins_n = [normalize_cell(v) for v in ins]
        if "X" in ins_n:
            raise ValueError(f"第 {index} 行输入列不能是无关项 X；无关项只能出现在输出列")
        key = tuple(ins_n)
        if key in seen:
            raise ValueError(f"第 {index} 行与前面的输入组合重复")
        seen.add(key)
        normalized.append((ins_n, [normalize_cell(v) for v in outs]))
    return input_names, output_names, normalized


def _spec_from_netlist(gates, wires) -> dict[str, Any]:
    """从网表数据反推规格（输入/输出名 + 真值表）。"""
    n_in = len(_input_indices(gates))
    combos = list(itertools.product(("0", "1"), repeat=n_in))
    rows = evaluate_netlist(gates, wires, combos)
    return {
        "input_names": _input_names(gates),
        "output_names": _output_names(gates),
        "rows": [([*combo], list(row)) for combo, row in zip(combos, rows)],
    }


def _input_names(gates) -> list[str]:
    names: list[str] = []
    for index, gi in enumerate(_input_indices(gates), start=1):
        label = gates[gi].get("label")
        names.append(str(label) if label else f"In{index}")
    return names


def _output_names(gates) -> list[str]:
    names: list[str] = []
    for index, gi in enumerate(_output_indices(gates), start=1):
        label = gates[gi].get("label")
        names.append(str(label) if label else f"Out{index}")
    return names


def _input_indices(gates) -> list[int]:
    return _sorted_ports(gates, lambda gtype: gtype == G_IN)


def _output_indices(gates) -> list[int]:
    return _sorted_ports(gates, lambda gtype: gtype in (G_OUT, G_PROBE))


def _sorted_ports(gates, predicate) -> list[int]:
    picked: list[int] = []
    for index, gate in enumerate(gates):
        try:
            gtype = int(gate.get("type", -1))
        except (TypeError, ValueError):
            continue
        if predicate(gtype):
            picked.append(index)
    picked.sort(key=lambda i: (_gate_y(gates[i]), _gate_x(gates[i]), i))
    return picked


def _gate_x(gate) -> float:
    try:
        return float(gate.get("x", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _gate_y(gate) -> float:
    try:
        return float(gate.get("y", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _gate_n_inputs(gate) -> int:
    custom = gate.get("n_inputs")
    if custom is not None:
        try:
            return max(0, int(custom))
        except (TypeError, ValueError):
            pass
    try:
        return int(GATE_INPUTS.get(int(gate.get("type", -1)), 0))
    except (TypeError, ValueError):
        return 0


# --------------------------------------------------------------------------- #
# 网表校验与纯 ctypes 仿真
# --------------------------------------------------------------------------- #
def validate_netlist(data: Any) -> dict[str, Any]:
    """校验并返回 {gates, wires}；结构错误抛中文 ValueError。"""
    if isinstance(data, (str, bytes)):
        raise ValueError("网表必须是已解析的 dict，不接受字符串")
    if not isinstance(data, dict):
        raise ValueError("电路数据格式错误：根节点不是对象")
    gates = data.get("gates")
    wires = data.get("wires")
    if not isinstance(gates, list):
        raise ValueError("电路数据格式错误：缺少 gates 列表")
    if not isinstance(wires, list):
        raise ValueError("电路数据格式错误：缺少 wires 列表")
    if not gates:
        raise ValueError("电路是空的：没有任何元件")
    clean_gates: list[dict[str, Any]] = []
    for index, gate in enumerate(gates, start=1):
        if not isinstance(gate, dict):
            raise ValueError(f"第 {index} 个元件不是对象")
        if "type" not in gate:
            raise ValueError(f"第 {index} 个元件缺少 type 字段")
        try:
            gtype = int(gate["type"])
        except (TypeError, ValueError):
            raise ValueError(f"第 {index} 个元件的 type 不是整数：{gate['type']!r}") from None
        if not 0 <= gtype <= 26:
            raise ValueError(f"第 {index} 个元件的类型 {gtype} 超出支持范围（0..26）")
        item = dict(gate)
        item["type"] = gtype
        clean_gates.append(item)
    clean_wires: list[dict[str, Any]] = []
    for index, wire in enumerate(wires, start=1):
        if not isinstance(wire, dict):
            raise ValueError(f"第 {index} 条连线不是对象")
        for key in ("src", "dst"):
            if key not in wire:
                raise ValueError(f"第 {index} 条连线缺少 {key} 字段")
            try:
                value = int(wire[key])
            except (TypeError, ValueError):
                raise ValueError(f"第 {index} 条连线的 {key} 不是整数") from None
            if not 0 <= value < len(clean_gates):
                raise ValueError(
                    f"第 {index} 条连线的 {key}={value} 超出元件范围（0..{len(clean_gates) - 1}）"
                )
        item = dict(wire)
        item["src"] = int(wire["src"])
        item["dst"] = int(wire["dst"])
        item.setdefault("src_pin", 0)
        item.setdefault("dst_pin", 0)
        clean_wires.append(item)
    return {"gates": clean_gates, "wires": clean_wires}


def _sequential_names(gates) -> list[str]:
    found: list[str] = []
    for gate in gates:
        try:
            gtype = int(gate.get("type", -1))
        except (TypeError, ValueError):
            continue
        if gtype in SEQUENTIAL_TYPES:
            found.append(SEQUENTIAL_TEXT.get(gtype, f"类型 {gtype}"))
    return sorted(set(found))


def _load_core():
    """延迟导入 ctypes 内核封装（selfcheck._Core，同样无 Qt 依赖）。"""
    from .selfcheck import _Core, resolve_core_dll

    path = resolve_core_dll()
    if not path:
        raise RuntimeError("未找到 C++ 内核 logiclab_core.dll，请先运行 build.bat 构建内核")
    return _Core(path)


def evaluate_netlist(gates, wires, combos) -> list[list[str]]:
    """用纯 ctypes 内核逐行仿真，返回每行的输出取值（"0"/"1"/"X"/"Z"）。

    信号模型与 ui/sim_bridge.py 一致：每个元件一个输出信号（信号 id 即元件
    下标），未连线输入分配独立的 X 信号。
    """
    gates = list(gates)
    wires = list(wires)
    seq = _sequential_names(gates)
    if seq:
        raise ValueError(
            "仅支持组合电路：检测到时序元件（"
            + "、".join(seq)
            + "）。请移除触发器/时钟/锁存器等再试。"
        )
    input_ids = _input_indices(gates)
    output_ids = _output_indices(gates)
    if not input_ids:
        raise ValueError("电路没有输入元件，无法生成真值表")
    if not output_ids:
        raise ValueError("电路没有输出元件（输出/探针），无法比对真值表")

    core = _load_core()
    glib = core.lib
    n_gates = len(gates)
    incoming: dict[tuple[int, int], int] = {}
    for wire in wires:
        src = int(wire["src"])
        dst = int(wire["dst"])
        if not (0 <= src < n_gates and 0 <= dst < n_gates):
            continue
        incoming[(dst, int(wire.get("dst_pin", 0) or 0))] = src

    signal_count = n_gates
    extra_x: list[int] = []
    x_map: dict[tuple[int, int], int] = {}
    for gate_id, gate in enumerate(gates):
        for pin in range(_gate_n_inputs(gate)):
            if (gate_id, pin) not in incoming:
                x_map[(gate_id, pin)] = signal_count
                extra_x.append(signal_count)
                signal_count += 1

    handle = core.new(n_gates, signal_count)
    try:
        for gate_id, gate in enumerate(gates):
            inputs = [
                incoming[(gate_id, pin)]
                if (gate_id, pin) in incoming
                else x_map[(gate_id, pin)]
                for pin in range(_gate_n_inputs(gate))
            ]
            core.gate(handle, gate_id, int(gate["type"]), inputs, gate_id)
        for signal_id in extra_x:
            glib.ll_set_signal(handle, signal_id, SIG_X)
        for gate_id, gate in enumerate(gates):
            gtype = int(gate["type"])
            if gtype == G_IN:
                glib.ll_set_signal(
                    handle, gate_id, 1 if str(gate.get("value", "0")).strip() == "1" else 0
                )
            elif gtype == G_C0:
                glib.ll_set_signal(handle, gate_id, 0)
            elif gtype == G_C1:
                glib.ll_set_signal(handle, gate_id, 1)
        if glib.ll_compile(handle) != 0:
            raise ValueError(f"内核编译失败：{core.error(handle)}")
        rows: list[list[str]] = []
        for combo in combos:
            for gate_id, value in zip(input_ids, combo):
                glib.ll_set_signal(handle, gate_id, 1 if normalize_cell(value) == "1" else 0)
            if glib.ll_evaluate(handle) != 0:
                raise ValueError(f"内核求值失败：{core.error(handle)}")
            rows.append([SIG_TEXT.get(core.read(handle, gate_id), "X") for gate_id in output_ids])
        return rows
    finally:
        glib.ll_destroy(handle)


def derive_behavior(gates, wires, max_inputs: int = MAX_INPUTS) -> dict[str, Any]:
    """穷举仿真现有网表，返回可直接交给 synthesis.minimize 的规格。"""
    input_ids = _input_indices(gates)
    if len(input_ids) > max_inputs:
        raise ValueError(
            f"输入元件有 {len(input_ids)} 个，超过上限 {max_inputs}"
            f"（最多 {1 << max_inputs} 行）。请减少输入或拆分电路。"
        )
    return _spec_from_netlist(gates, wires)


# --------------------------------------------------------------------------- #
# 关键路径（dict 网表版；vcd_export 的实现依赖 Qt 线对象，无法复用）
# --------------------------------------------------------------------------- #
def critical_path_netlist(gates, wires) -> tuple[int, list[str]]:
    """返回 (关键路径门数, 路径上的元件名列表)。存在环路时抛中文 ValueError。"""
    from collections import deque

    gates = list(gates)
    n = len(gates)
    adj: dict[int, list[int]] = {i: [] for i in range(n)}
    in_deg = [0] * n
    for wire in wires:
        src = int(wire["src"])
        dst = int(wire["dst"])
        if 0 <= src < n and 0 <= dst < n:
            adj[src].append(dst)
            in_deg[dst] += 1
    queue = deque(i for i in range(n) if in_deg[i] == 0)
    topo: list[int] = []
    remaining = list(in_deg)
    while queue:
        node = queue.popleft()
        topo.append(node)
        for nxt in adj[node]:
            remaining[nxt] -= 1
            if remaining[nxt] == 0:
                queue.append(nxt)
    if len(topo) != n:
        raise ValueError("网表中检测到环路，无法计算关键路径")
    dist = [0] * n
    parent = [-1] * n
    for node in topo:
        for nxt in adj[node]:
            if dist[node] + 1 > dist[nxt]:
                dist[nxt] = dist[node] + 1
                parent[nxt] = node
    if not n:
        return 0, []
    end = max(range(n), key=lambda i: dist[i])
    path: list[str] = []
    cursor = end
    while cursor != -1:
        gate = gates[cursor]
        path.append(str(gate.get("label") or _default_gate_label(gate, cursor)))
        cursor = parent[cursor]
    path.reverse()
    return dist[end] + 1, path


def _default_gate_label(gate, index: int) -> str:
    text = {
        G_IN: "IN",
        G_OUT: "OUT",
        G_PROBE: "PROBE",
        int(GateType.G_AND): "AND",
        int(GateType.G_OR): "OR",
        int(GateType.G_NOT): "NOT",
        int(GateType.G_NAND): "NAND",
        int(GateType.G_NOR): "NOR",
        int(GateType.G_XOR): "XOR",
        int(GateType.G_XNOR): "XNOR",
        int(GateType.G_BUF): "BUF",
        G_C0: "0",
        G_C1: "1",
    }.get(int(gate.get("type", -1)), "GATE")
    return f"{text}#{index}"


# --------------------------------------------------------------------------- #
# 比对 / 等效性
# --------------------------------------------------------------------------- #
def _compare(input_names, output_names, expected_rows, actual_rows):
    """逐行比对，返回 (证据行, 比对行数, 无关项行数, 不一致行数)。"""
    evidence: list[dict[str, str]] = []
    checked = 0
    dont_care = 0
    mismatches = 0
    for index, ((ins, outs), actual) in enumerate(zip(expected_rows, actual_rows), start=1):
        expected_text = "".join(str(v) for v in outs)
        actual_text = "".join(str(v) for v in actual)
        has_dc = any(str(v).upper() == "X" for v in outs)
        if has_dc:
            status = "SKIP"
            dont_care += 1
        elif expected_text == actual_text:
            status = "PASS"
            checked += 1
        else:
            status = "FAIL"
            checked += 1
            mismatches += 1
        evidence.append(
            {
                "row": str(index),
                "inputs": "".join(str(v) for v in ins),
                "expected": expected_text,
                "actual": actual_text,
                "status": status,
            }
        )
    return evidence, checked, dont_care, mismatches


def verify_equivalence(gates, wires):
    """对网表做「仿真取行为 -> 化简 -> 重建 -> 逐行比对」的等价性自检。"""
    lines: list[str] = []
    stats: dict[str, Any] = {}
    try:
        validated = validate_netlist({"gates": list(gates), "wires": list(wires)})
    except ValueError as exc:
        return False, [f"电路数据无效：{exc}"], stats
    gates_c = validated["gates"]
    wires_c = validated["wires"]
    seq = _sequential_names(gates_c)
    if seq:
        return False, ["仅支持组合电路：检测到时序元件（" + "、".join(seq) + "）"], stats
    try:
        spec = derive_behavior(gates_c, wires_c)
        input_names = spec["input_names"]
        output_names = spec["output_names"]
        expected = spec["rows"]
        functions = minimize(input_names, output_names, expected)
        rebuilt_gates, rebuilt_wires = build_circuit(functions, input_names, output_names)
        actual = evaluate_netlist(rebuilt_gates, rebuilt_wires, [ins for ins, _ in expected])
        evidence, checked, dont_care, mismatches = _compare(
            input_names, output_names, expected, actual
        )
        depth, _path = critical_path_netlist(rebuilt_gates, rebuilt_wires)
        stats.update(
            {
                "source_gates": len(gates_c),
                "source_wires": len(wires_c),
                "inputs": len(input_names),
                "outputs": len(output_names),
                "gates": len(rebuilt_gates),
                "wires": len(rebuilt_wires),
                "critical_path": depth,
                "rows_checked": checked,
                "dont_care_rows": dont_care,
                "mismatches": mismatches,
                "expressions": [f"{fn.name} = {fn.expression}" for fn in functions],
            }
        )
        if mismatches:
            for row in [item for item in evidence if item["status"] == "FAIL"][:5]:
                lines.append(
                    f"第 {row['row']} 行不一致：输入 {row['inputs']} "
                    f"期望 {row['expected']} 实际 {row['actual']}"
                )
            lines.append(f"等价性失败：{mismatches}/{checked} 行不一致")
            return False, lines, stats
        lines.append(f"等价性通过：{checked} 行一致（无关项 {dont_care} 行）")
        lines.append("化简结果：" + "；".join(stats["expressions"]))
        return True, lines, stats
    except (ValueError, RuntimeError) as exc:
        return False, [str(exc)], stats


# --------------------------------------------------------------------------- #
# CSV 规格读写
# --------------------------------------------------------------------------- #
_DIRECTIVE = re.compile(r"^\s*#\s*(输入|inputs?|输出|outputs?)\s*[:：]\s*(.+)$", re.IGNORECASE)


def parse_spec_csv_text(text: str) -> dict[str, Any]:
    """解析 CSV 规格文本，返回 {input_names, output_names, rows}。

    支持两种写法：

    1. 首行指令 "# 输入: A, B" + "# 输出: S, C"（推荐，导出即此格式）；
    2. 只有表头时，按数据行数推断输入数（必须是 2 的幂，<=256），其余列为输出。
    """
    if text.startswith("\ufeff"):
        text = text[1:]
    input_names: list[str] | None = None
    output_names: list[str] | None = None
    body: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            match = _DIRECTIVE.match(line)
            if match:
                names = [
                    part.strip()
                    for part in re.split(r"[,，;；\s]+", match.group(2))
                    if part.strip()
                ]
                if match.group(1).lower() in ("输入", "input", "inputs"):
                    input_names = names
                else:
                    output_names = names
            continue
        body.append(raw_line)
    if not body:
        raise ValueError("CSV 规格为空：至少需要一行列名和若干行取值")
    reader = list(csv.reader(io.StringIO("\n".join(body))))
    header = [cell.strip() for cell in reader[0]]
    if any(not cell for cell in header):
        raise ValueError("CSV 第 1 行（列名）存在空列")
    data_rows = reader[1:]
    if not data_rows:
        raise ValueError("CSV 只有列名没有数据行")
    if input_names is None or output_names is None:
        total_columns = len(header)
        inferred = None
        for bits in range(0, MAX_INPUTS + 1):
            if (1 << bits) == len(data_rows):
                inferred = bits
                break
        if inferred is None or inferred == 0:
            raise ValueError(
                f"无法确定输入/输出列：数据行数 {len(data_rows)} 不是 2 的幂（1..256）。"
                "请在首行加指令，例如「# 输入: A,B」和「# 输出: S,C」。"
            )
        if inferred > total_columns - 1:
            raise ValueError(
                f"数据行数推断出 {inferred} 个输入，但 CSV 只有 {total_columns} 列，缺少输出列"
            )
        input_names = header[:inferred]
        output_names = header[inferred:]
    if len(input_names) + len(output_names) != len(header):
        raise ValueError(
            f"输入 {len(input_names)} 列 + 输出 {len(output_names)} 列 = "
            f"{len(input_names) + len(output_names)} 列，与表头 {len(header)} 列不一致"
        )
    if not input_names:
        raise ValueError("CSV 规格缺少输入列")
    if not output_names:
        raise ValueError("CSV 规格缺少输出列")
    rows: list[list[str]] = []
    for row_index, cells in enumerate(data_rows, start=2):
        cells = [cell.strip() for cell in cells]
        if len(cells) != len(header):
            raise ValueError(
                f"CSV 第 {row_index} 行有 {len(cells)} 个取值，表头有 {len(header)} 列"
            )
        normalized: list[str] = []
        for column, cell in enumerate(cells, start=1):
            try:
                normalized.append(normalize_cell(cell))
            except ValueError as exc:
                raise ValueError(f"CSV 第 {row_index} 行第 {column} 列：{exc}") from None
        if any(value == "X" for value in normalized[: len(input_names)]):
            raise ValueError(f"CSV 第 {row_index} 行的输入列不能是无关项 X")
        rows.append(normalized)
    return {"input_names": input_names, "output_names": output_names, "rows": rows}


def parse_spec_csv(path) -> dict[str, Any]:
    """读取 CSV 规格文件（UTF-8 / UTF-8-BOM 均可）。"""
    target = Path(path)
    try:
        text = target.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ValueError(f"找不到规格文件：{target}") from None
    except UnicodeDecodeError:
        raise ValueError(f"规格文件不是 UTF-8 文本：{target}") from None
    except OSError as exc:
        raise ValueError(f"无法读取规格文件 {target}：{exc}") from None
    spec = parse_spec_csv_text(text)
    try:
        _normalize_spec(spec)
    except ValueError as exc:
        raise ValueError(f"规格文件 {target.name} 内容无效：{exc}") from None
    return spec


def spec_to_csv(input_names, output_names, rows) -> str:
    """把规格导出成 CSV 文本（首行写入输入/输出指令，便于再次导入）。"""
    buffer = io.StringIO()
    buffer.write("# 输入: " + ", ".join(str(name) for name in input_names) + "\n")
    buffer.write("# 输出: " + ", ".join(str(name) for name in output_names) + "\n")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([*[str(name) for name in input_names], *[str(name) for name in output_names]])
    for row in rows:
        if isinstance(row, (list, tuple)) and len(row) == 2 and isinstance(row[0], (list, tuple)):
            writer.writerow([*[str(v) for v in row[0]], *[str(v) for v in row[1]]])
        else:
            writer.writerow([str(v) for v in row])
    return buffer.getvalue().rstrip("\n")


def load_project_file(path) -> dict[str, Any]:
    """读取 .logiclab 电路文件，返回校验后的 {gates, wires, version}。"""
    target = Path(path)
    if not target.is_file():
        raise ValueError(f"找不到电路文件：{target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError:
        raise ValueError(f"电路文件不是 UTF-8 文本：{target}") from None
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"电路文件不是合法的 JSON（第 {exc.lineno} 行第 {exc.colno} 列）：{target}"
        ) from None
    except OSError as exc:
        raise ValueError(f"无法读取电路文件 {target}：{exc}") from None
    if not isinstance(data, dict):
        raise ValueError(f"电路文件格式错误：{target} 的根节点不是对象")
    version = data.get("version")
    if version not in (1, 2):
        raise ValueError(f"不支持的电路文件版本：{version!r}（支持 1、2）")
    validated = validate_netlist(data)
    validated["version"] = version
    return validated


# --------------------------------------------------------------------------- #
# Markdown / HTML 渲染
# --------------------------------------------------------------------------- #
def _slug(title: str) -> str:
    slug = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "-", str(title)).strip("-")
    return slug[:60] or "logiclab"


_MD_STATS = (
    ("inputs", "输入数"),
    ("outputs", "输出数"),
    ("gates", "门数"),
    ("wires", "连线数"),
    ("critical_path", "关键路径（门）"),
    ("rows_total", "真值表行数"),
    ("rows_checked", "比对行数"),
    ("dont_care_rows", "无关项行数"),
    ("mismatches", "不一致行数"),
    ("elapsed_ms", "耗时（ms）"),
)


def _render_markdown(title, ok, stats, errors, expressions, evidence, source_kind, core_version) -> str:
    badge = "PASS" if ok else "FAIL"
    lines = [f"# {title}", "", f"**结论：{badge}**", "", "| 项目 | 数值 |", "| --- | --- |"]
    lines.append(f"| 来源 | {source_kind} |")
    lines.append(f"| 内核版本 | {core_version or '未知'} |")
    for key, label in _MD_STATS:
        if key in stats:
            lines.append(f"| {label} | {stats[key]} |")
    if expressions:
        lines.extend(["", "## 最简表达式", ""])
        for expr in expressions:
            lines.append(f"- {expr}")
    if evidence:
        lines.extend(
            ["", "## 证据（逐行比对）", "", "| # | 输入 | 期望 | 实际 | 结果 |",
             "| --- | --- | --- | --- | --- |"]
        )
        for row in evidence:
            lines.append(
                f"| {row['row']} | {row['inputs']} | {row['expected']} "
                f"| {row['actual']} | {row['status']} |"
            )
    if errors:
        lines.extend(["", "## 错误", ""])
        for message in errors:
            lines.append(f"- {message}")
    lines.append("")
    return "\n".join(lines)


_HTML_STYLE = """
body{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;margin:0;padding:24px;background:#f6f7f9;color:#1f2328}
h1{font-size:22px;margin:0 0 12px}h2{font-size:16px;margin:24px 0 8px}
.wrap{max-width:980px;margin:0 auto;background:#fff;border:1px solid #d8dde3;border-radius:10px;padding:24px}
.badge{display:inline-block;padding:4px 12px;border-radius:999px;font-weight:700;color:#fff;letter-spacing:.04em}
.badge.pass{background:#1a7f37}.badge.fail{background:#cf222e}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:8px}
th,td{border:1px solid #d8dde3;padding:6px 8px;text-align:left}
th{background:#eef1f4;font-weight:600}
tr.pass td.status{color:#1a7f37;font-weight:700}tr.fail td.status{color:#cf222e;font-weight:700}
tr.skip td.status{color:#9a6700;font-weight:700}
code{font-family:Consolas,"Courier New",monospace;background:#f0f2f4;padding:1px 4px;border-radius:4px}
ul.errors li{color:#cf222e}
.meta{color:#57606a;font-size:12px;margin-top:20px}
"""


def _esc(value: Any) -> str:
    return _html.escape("" if value is None else str(value))


def _render_html(title, ok, stats, errors, expressions, evidence, source_kind, core_version) -> str:
    badge_class = "pass" if ok else "fail"
    badge_text = "PASS" if ok else "FAIL"
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN"><head><meta charset="utf-8">',
        f"<title>{_esc(title)}</title>",
        f"<style>{_HTML_STYLE}</style>",
        "</head><body><div class=\"wrap\">",
        f"<h1>{_esc(title)}</h1>",
        f'<span class="badge {badge_class}">{badge_text}</span>',
        "<h2>概览</h2><table><tr><th>项目</th><th>数值</th></tr>",
        f"<tr><td>来源</td><td>{_esc(source_kind)}</td></tr>",
        f"<tr><td>内核版本</td><td>{_esc(core_version or '未知')}</td></tr>",
    ]
    for key, label in _MD_STATS:
        if key in stats:
            parts.append(f"<tr><td>{_esc(label)}</td><td>{_esc(stats[key])}</td></tr>")
    parts.append("</table>")
    if expressions:
        parts.append("<h2>最简表达式</h2><ul>")
        for expr in expressions:
            parts.append(f"<li><code>{_esc(expr)}</code></li>")
        parts.append("</ul>")
    if evidence:
        parts.append(
            "<h2>证据（逐行比对）</h2><table>"
            "<tr><th>#</th><th>输入</th><th>期望</th><th>实际</th><th>结果</th></tr>"
        )
        for row in evidence:
            css = {"PASS": "pass", "FAIL": "fail"}.get(row["status"], "skip")
            parts.append(
                f'<tr class="{css}"><td>{_esc(row["row"])}</td><td>{_esc(row["inputs"])}</td>'
                f'<td>{_esc(row["expected"])}</td><td>{_esc(row["actual"])}</td>'
                f'<td class="status">{_esc(row["status"])}</td></tr>'
            )
        parts.append("</table>")
    if errors:
        parts.append('<h2>错误</h2><ul class="errors">')
        for message in errors:
            parts.append(f"<li>{_esc(message)}</li>")
        parts.append("</ul>")
    parts.append('<div class="meta">由 LogicLab 报告流水线自动生成（无 GUI / 纯 ctypes 内核）。</div>')
    parts.append("</div></body></html>")
    return "\n".join(parts)


def _write_report(out_dir: Path, title: str, markdown: str, html_text: str) -> str | None:
    """写出 Markdown/HTML，返回 HTML 绝对路径；写失败抛中文 ValueError。"""
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"无法创建输出目录 {out_dir}：{exc}") from None
    stem = _slug(title)
    md_path = out_dir / f"{stem}-report.md"
    html_path = out_dir / f"{stem}-report.html"
    try:
        md_path.write_text(markdown, encoding="utf-8", newline="\n")
        html_path.write_text(html_text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise ValueError(f"报告写入失败（{out_dir}）：{exc}") from None
    return str(html_path.resolve())


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def _resolve_source(source: Any):
    """归一化 source，返回 (来源类型, 规格, stats, gates, wires)。"""
    if not isinstance(source, dict):
        raise ValueError("source 既不是规格（input_names/output_names/rows）也不是网表（gates/wires）")
    if source.get("input_names") is not None and source.get("rows") is not None:
        input_names, output_names, rows = _normalize_spec(source)
        functions = minimize(input_names, output_names, rows)
        gates, wires = build_circuit(functions, input_names, output_names)
        spec = {"input_names": input_names, "output_names": output_names, "rows": rows}
        stats = {
            "source_kind": "规格真值表",
            "source_gates": len(gates),
            "source_wires": len(wires),
            "expressions": [f"{fn.name} = {fn.expression}" for fn in functions],
        }
        return "spec", spec, stats, gates, wires
    if source.get("gates") is not None:
        validated = validate_netlist(source)
        gates_in = validated["gates"]
        wires_in = validated["wires"]
        seq = _sequential_names(gates_in)
        if seq:
            raise ValueError(
                "仅支持组合电路：检测到时序元件（"
                + "、".join(seq)
                + "）。请移除触发器/时钟/锁存器等再试。"
            )
        derived = derive_behavior(gates_in, wires_in)
        input_names = derived["input_names"]
        output_names = derived["output_names"]
        rows = derived["rows"]
        functions = minimize(input_names, output_names, rows)
        gates, wires = build_circuit(functions, input_names, output_names)
        spec = {"input_names": input_names, "output_names": output_names, "rows": rows}
        stats = {
            "source_kind": "网表",
            "source_gates": len(gates_in),
            "source_wires": len(wires_in),
            "expressions": [f"{fn.name} = {fn.expression}" for fn in functions],
        }
        return "netlist", spec, stats, gates, wires
    raise ValueError("source 既不是规格（input_names/output_names/rows）也不是网表（gates/wires）")


def _core_version() -> str:
    try:
        from .selfcheck import _Core, resolve_core_dll

        path = resolve_core_dll()
        if not path:
            return ""
        return _Core(path).version() or ""
    except Exception:  # noqa: BLE001 - 版本信息拿不到不影响报告
        return ""


def run_pipeline(source: Any, out_dir: Any, title: str = "LogicLab 流水线报告") -> PipelineReport:
    """运行「电路 -> 仿真 -> 比对 -> 报告」全流程，失败也不抛异常。"""
    started = time.perf_counter()
    markdown = ""
    html_text = ""
    stats: dict[str, Any] = {}
    errors: list[str] = []
    evidence: list[dict[str, str]] = []
    expressions: list[str] = []
    source_kind = "未知"
    core_version = ""
    ok = False
    try:
        _kind, spec, stats, gates, wires = _resolve_source(source)
        source_kind = stats.get("source_kind", "未知")
        input_names = spec["input_names"]
        output_names = spec["output_names"]
        expected_rows = spec["rows"]
        expressions = list(stats.get("expressions") or [])
        core_version = _core_version()
        if len(input_names) > MAX_INPUTS:
            raise ValueError(f"输入数 {len(input_names)} 超过上限 {MAX_INPUTS}，无法穷举仿真比对")
        combos = [tuple(ins) for ins, _outs in expected_rows]
        actual_rows = evaluate_netlist(gates, wires, combos)
        evidence, checked, dont_care, mismatches = _compare(
            input_names, output_names, expected_rows, actual_rows
        )
        depth, path = critical_path_netlist(gates, wires)
        stats.update(
            {
                "inputs": len(input_names),
                "outputs": len(output_names),
                "gates": len(gates),
                "wires": len(wires),
                "critical_path": depth,
                "critical_path_gates": path,
                "rows_total": len(expected_rows),
                "rows_checked": checked,
                "dont_care_rows": dont_care,
                "mismatches": mismatches,
                "core_version": core_version,
            }
        )
        ok = mismatches == 0
        if mismatches:
            for row in [item for item in evidence if item["status"] == "FAIL"][:5]:
                errors.append(
                    f"第 {row['row']} 行不一致：输入 {row['inputs']} "
                    f"期望 {row['expected']} 实际 {row['actual']}"
                )
            errors.append(f"共 {mismatches}/{checked} 行与真值表不一致")
    except (ValueError, RuntimeError) as exc:
        errors.append(str(exc))
    except Exception as exc:  # noqa: BLE001 - 流水线必须兜底
        errors.append(f"流水线内部错误：{type(exc).__name__}: {exc}")
    stats["elapsed_ms"] = round((time.perf_counter() - started) * 1000.0, 2)
    stats.setdefault("source_kind", source_kind)
    ok = ok and not errors
    try:
        markdown = _render_markdown(
            title, ok, stats, errors, expressions, evidence, source_kind, core_version
        )
        html_text = _render_html(
            title, ok, stats, errors, expressions, evidence, source_kind, core_version
        )
    except Exception as exc:  # noqa: BLE001
        markdown = f"# {title}\n\n**结论：FAIL**\n\n报告渲染失败：{type(exc).__name__}: {exc}\n"
        html_text = (
            '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
            f"<title>{_esc(title)}</title></head><body><h1>{_esc(title)}</h1>"
            f"<p>报告渲染失败：{_esc(type(exc).__name__)}: {_esc(exc)}</p></body></html>"
        )
        errors.append(f"报告渲染失败：{type(exc).__name__}: {exc}")
        ok = False
    html_path: str | None = None
    try:
        html_path = _write_report(Path(out_dir), title, markdown, html_text)
    except ValueError as exc:
        errors.append(str(exc))
        ok = False
    if not ok and not errors:
        errors.append("流水线未通过：未知原因")
    stats["ok"] = ok
    return PipelineReport(
        ok=bool(ok),
        markdown=markdown,
        html_path=html_path,
        stats=stats,
        errors=errors,
    )
