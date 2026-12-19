"""电路文件读写（JSON），带原子保存与 .bak 备份。"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .items import G_IN, GateItem

FILE_VERSION = 2


def serialize_canvas(canvas) -> dict[str, Any]:
    """把画布上的电路序列化为可 JSON 化的 dict。"""
    gates = canvas.all_gates()
    wires = canvas.all_wires()

    gate_id = {g: i for i, g in enumerate(gates)}

    gate_list = []
    for g in gates:
        gate_list.append({
            "id": gate_id[g],
            "type": g.gate_type,
            "x": g.pos().x(),
            "y": g.pos().y(),
            "value": g.value_text if g.gate_type == G_IN else "",
            "n_inputs": g.custom_inputs,
            "label": g.label_override,
        })

    wire_list = []
    for w in wires:
        sg = w.src_pin.gate
        dg = w.dst_pin.gate
        if sg not in gate_id or dg not in gate_id:
            continue
        wire_list.append({
            "src": gate_id[sg],
            "src_pin": w.src_pin.index,
            "dst": gate_id[dg],
            "dst_pin": w.dst_pin.index,
        })

    return {
        "version": FILE_VERSION,
        "gates": gate_list,
        "wires": wire_list,
    }


def atomic_write_json(path: str | os.PathLike, data: dict[str, Any],
                      backup: bool = True) -> Path:
    """原子写 JSON 文件：临时文件 + fsync + os.replace。

    ``backup=True`` 时，若目标文件已存在，先把旧文件复制为 ``<name>.bak``。
    """
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    text = json.dumps(data, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if backup and target.is_file():
            try:
                shutil.copy2(target, target.with_name(target.name + ".bak"))
            except OSError:
                # 备份失败不阻断主保存
                pass
        os.replace(tmp_path, target)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def save_to_file(path: str | os.PathLike, canvas, backup: bool = True) -> Path:
    """把画布上的电路存成 JSON 文件（原子写入 + .bak 备份）。"""
    return atomic_write_json(path, serialize_canvas(canvas), backup=backup)


def _validate(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("电路文件格式错误：根节点不是对象")
    version = data.get("version", 0)
    if version not in (1, FILE_VERSION):
        raise ValueError(f"不支持的文件版本：{version}")
    if not isinstance(data.get("gates", []), list):
        raise ValueError("电路文件格式错误：gates 不是列表")
    return data


def load_data(data: dict[str, Any], canvas) -> None:
    """把已解析的电路数据放到画布上。先清空画布。"""
    data = _validate(data)

    canvas.clear_all()

    id_to_gate = {}
    for gd in data.get("gates", []):
        gid = gd["id"]
        gtype = gd["type"]
        x = gd["x"]
        y = gd["y"]
        n_inputs = gd.get("n_inputs", None)
        gate = GateItem(gtype, x, y, n_inputs=n_inputs)
        canvas.scene().addItem(gate)
        if gtype == G_IN:
            gate.value_text = gd.get("value", "0") or "0"
        gate.label_override = gd.get("label", None)
        gate.update()
        id_to_gate[gid] = gate

    for wd in data.get("wires", []):
        sg = id_to_gate.get(wd["src"])
        dg = id_to_gate.get(wd["dst"])
        if sg is None or dg is None:
            continue
        sp = wd["src_pin"]
        dp = wd["dst_pin"]
        if sp >= len(sg.out_pins) or dp >= len(dg.in_pins):
            continue
        src_pin = sg.out_pins[sp]
        dst_pin = dg.in_pins[dp]
        canvas._create_wire(src_pin, dst_pin)

    canvas.schedule_sim()


def load_from_file(path: str | os.PathLike, canvas) -> None:
    """从 JSON 文件读电路，放到画布上。先清空画布。"""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    load_data(data, canvas)
