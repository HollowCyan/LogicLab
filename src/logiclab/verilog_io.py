"""Verilog import/export for LogicLab circuits."""
from __future__ import annotations

import re
from typing import Any

from .core_protocols import GateType

# Map LogicLab gate types to Verilog primitives
GATE_TO_VERILOG = {
    GateType.G_AND: "and",
    GateType.G_OR: "or",
    GateType.G_NOT: "not",
    GateType.G_NAND: "nand",
    GateType.G_NOR: "nor",
    GateType.G_XOR: "xor",
    GateType.G_XNOR: "xnor",
    GateType.G_BUF: "buf",
    GateType.G_DFF: "dff",
}


def export_verilog(circuit: Any, path: str) -> None:
    """Export a LogicLab circuit to a Verilog module."""
    gates = circuit.all_gates() if hasattr(circuit, "all_gates") else []
    wires = circuit.all_wires() if hasattr(circuit, "all_wires") else []

    lines = []
    lines.append("module logiclab_circuit (")
    # Collect ports
    inputs = [g for g in gates if g.gate_type == int(GateType.G_IN)]
    outputs = [g for g in gates if g.gate_type in (int(GateType.G_OUT), int(GateType.G_PROBE))]
    port_names = []
    for i, g in enumerate(inputs):
        port_names.append(f"  in{i}")
    for j, g in enumerate(outputs):
        port_names.append(f"  out{j}")
    lines.append(",\n".join(port_names))
    lines.append(");")
    lines.append("")

    for i in range(len(inputs)):
        lines.append(f"  input in{i};")
    for j in range(len(outputs)):
        lines.append(f"  output out{j};")
    lines.append("")

    # Internal wires
    internal = [g for g in gates if g.gate_type not in (int(GateType.G_IN), int(GateType.G_OUT), int(GateType.G_PROBE))]
    for i, g in enumerate(internal):
        lines.append(f"  wire w{i};")
    lines.append("")

    # Gate instances
    idx_map = {id(g): i for i, g in enumerate(internal)}
    for i, g in enumerate(internal):
        gt = GateType(g.gate_type)
        prim = GATE_TO_VERILOG.get(gt, "buf")
        in_pins = getattr(g, "in_pins", [])
        out_pins = getattr(g, "out_pins", [])
        # Find connected wires
        in_signals = []
        for pin in in_pins:
            conns = getattr(pin, "connections", [])
            if conns:
                w = conns[0]
                src = w.src_pin.gate
                if id(src) in idx_map:
                    in_signals.append(f"w{idx_map[id(src)]}")
                elif src in inputs:
                    in_signals.append(f"in{inputs.index(src)}")
                else:
                    in_signals.append("1'b0")
            else:
                in_signals.append("1'b0")
        out_sig = f"w{i}" if out_pins else "/* no output */"
        if prim == "not":
            in_sig = in_signals[0] if in_signals else "1'b0"
            lines.append(f"  not g{i} ({out_sig}, {in_sig});")
        elif prim in ("and", "or", "nand", "nor", "xor", "xnor"):
            lines.append(f"  {prim} g{i} ({out_sig}, {', '.join(in_signals)});")
        else:
            in_sig = in_signals[0] if in_signals else "1'b0"
            lines.append(f"  buf g{i} ({out_sig}, {in_sig});")

    # Connect outputs
    for j, g in enumerate(outputs):
        in_pins = getattr(g, "in_pins", [])
        if in_pins and in_pins[0].connections:
            w = in_pins[0].connections[0]
            src = w.src_pin.gate
            if id(src) in idx_map:
                lines.append(f"  assign out{j} = w{idx_map[id(src)]};")
            elif src in inputs:
                lines.append(f"  assign out{j} = in{inputs.index(src)};")
            else:
                lines.append(f"  assign out{j} = 1'b0;")
        else:
            lines.append(f"  assign out{j} = 1'b0;")

    lines.append("endmodule")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def import_verilog(path: str) -> dict[str, Any]:
    """Parse a simple Verilog module into a LogicLab circuit dict."""
    with open(path, encoding="utf-8") as f:
        text = f.read()

    # Extract module ports
    mod_match = re.search(r"module\s+(\w+)\s*\((.*?)\);", text, re.DOTALL)
    if not mod_match:
        raise ValueError("No module found")

    ports_str = mod_match.group(2)
    ports = [p.strip() for p in ports_str.split(",") if p.strip()]

    input_ports = re.findall(r"input\s+(\w+)", text)
    output_ports = re.findall(r"output\s+(\w+)", text)

    # Parse gate instances
    gates = []
    wires = []
    gate_map: dict[str, int] = {}

    for i, p in enumerate(input_ports):
        gates.append({"type": int(GateType.G_IN), "label": p, "x": 60, "y": 40 + i * 60})

    # Find primitive gate instances
    prim_pattern = re.compile(r"(and|or|not|nand|nor|xor|xnor|buf)\s+(\w+)\s*\(([^)]+)\);")
    for m in prim_pattern.finditer(text):
        prim = m.group(1)
        inst_name = m.group(2)
        args = [a.strip() for a in m.group(3).split(",")]
        gt_map = {"and": GateType.G_AND, "or": GateType.G_OR, "not": GateType.G_NOT,
                  "nand": GateType.G_NAND, "nor": GateType.G_NOR, "xor": GateType.G_XOR,
                  "xnor": GateType.G_XNOR, "buf": GateType.G_BUF}
        gt = gt_map.get(prim, GateType.G_BUF)
        n_in = len(args) - 1
        gate_idx = len(gates)
        gates.append({"type": int(gt), "label": inst_name, "x": 200 + gate_idx * 30,
                      "y": 80 + (gate_idx % 5) * 60, "n_inputs": max(2, n_in)})
        gate_map[inst_name] = gate_idx

    for j, p in enumerate(output_ports):
        gates.append({"type": int(GateType.G_OUT), "label": p, "x": 500, "y": 40 + j * 60})

    return {"version": 3, "gates": gates, "wires": wires, "metadata": {"source": "verilog"}}


# 4.1.0：已移除 plugin_system（占位功能），此处不再注册任何钩子。
