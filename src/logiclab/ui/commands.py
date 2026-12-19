"""基于 QUndoStack 的编辑命令。"""
from __future__ import annotations

from PySide6.QtCore import QPointF
from PySide6.QtGui import QUndoCommand


def _as_pos(value):
    if isinstance(value, QPointF):
        return QPointF(value)
    if isinstance(value, (tuple, list)) and len(value) == 2:
        return QPointF(float(value[0]), float(value[1]))
    return value


class AddGateCommand(QUndoCommand):
    def __init__(self, canvas, gate, text="放置元件"):
        super().__init__(text)
        self.canvas = canvas
        self.gate = gate

    def redo(self):
        if self.gate.scene() is not self.canvas.scene():
            self.canvas.scene().addItem(self.gate)
        self.canvas.scene_modified.emit()
        self.canvas.schedule_sim()

    def undo(self):
        # 删除相连的线
        for pin in self.gate.in_pins + self.gate.out_pins:
            for w in list(pin.connections):
                w.detach()
                if w.scene():
                    self.canvas.scene().removeItem(w)
        if self.gate.scene():
            self.canvas.scene().removeItem(self.gate)
        self.canvas.scene_modified.emit()
        self.canvas.schedule_sim()


class DeleteSelectionCommand(QUndoCommand):
    """删除选中对象（门+线），可撤销。"""

    def __init__(self, canvas, selected, text="删除"):
        super().__init__(text)
        self.canvas = canvas
        self.selected = list(selected)
        # 记录被删的线（门相连的线 + 选中的线）
        self.wires = set()
        for it in self.selected:
            from .items import GateItem
            from .wire import WireItem
            if isinstance(it, GateItem):
                for pin in it.in_pins + it.out_pins:
                    for w in pin.connections:
                        self.wires.add(w)
            elif isinstance(it, WireItem):
                self.wires.add(it)
        # 记录每条线的端点（用于重建）
        self.wire_data = []
        for w in self.wires:
            self.wire_data.append((w.src_pin, w.dst_pin))

    def redo(self):
        for w in self.wires:
            w.detach()
            if w.scene():
                self.canvas.scene().removeItem(w)
        for it in self.selected:
            from .items import GateItem
            if isinstance(it, GateItem) and it.scene():
                self.canvas.scene().removeItem(it)
        self.canvas.scene_modified.emit()
        self.canvas.schedule_sim()

    def undo(self):
        from .items import GateItem
        for it in self.selected:
            if isinstance(it, GateItem) and not it.scene():
                self.canvas.scene().addItem(it)
        from .wire import WireItem
        for src, dst in self.wire_data:
            # 避免重复
            if src.connections and dst.connections:
                exists = any(w in src.connections and w in dst.connections
                             for w in src.connections)
                if exists:
                    continue
            w = WireItem(src, dst)
            self.canvas.scene().addItem(w)
        self.canvas.scene_modified.emit()
        self.canvas.schedule_sim()


class WireCommand(QUndoCommand):
    """创建一条连线（可撤销，并恢复被替换的原连线）。"""

    def __init__(self, canvas, src_pin, dst_pin, text="连线"):
        super().__init__(text)
        self.canvas = canvas
        self.src_pin = src_pin
        self.dst_pin = dst_pin
        self.replaced = dst_pin.connections[0] if dst_pin.connections else None
        self.wire = None

    def _add_wire(self):
        from .wire import WireItem
        self.wire = WireItem(self.src_pin, self.dst_pin)
        self.canvas.scene().addItem(self.wire)
        self.canvas.scene_modified.emit()
        self.canvas.schedule_sim()

    def _remove_wire(self, wire):
        if wire is None:
            return
        wire.detach()
        if wire.scene():
            self.canvas.scene().removeItem(wire)

    def redo(self):
        # 输入引脚只允许一条线：替换时先移除旧线
        if self.replaced is not None:
            self._remove_wire(self.replaced)
        self._add_wire()

    def undo(self):
        self._remove_wire(self.wire)
        self.wire = None
        if self.replaced is not None:
            from .wire import WireItem
            self.replaced = WireItem(self.replaced.src_pin, self.replaced.dst_pin)
            self.canvas.scene().addItem(self.replaced)
        self.canvas.scene_modified.emit()
        self.canvas.schedule_sim()


class MoveCommand(QUndoCommand):
    """移动一个或多个元件（多选拖动时只产生一个撤销步骤）。"""

    def __init__(self, moves, text="移动"):
        super().__init__(text)
        self.moves = self._normalize(moves)

    @staticmethod
    def _normalize(moves):
        # 兼容旧的单门调用：MoveCommand(gate, old, new)
        if (isinstance(moves, (tuple, list)) and len(moves) == 3
                and hasattr(moves[0], "setPos")
                and not isinstance(moves[0], (tuple, list))):
            return [(moves[0], _as_pos(moves[1]), _as_pos(moves[2]))]
        result = []
        for move in moves or []:
            if len(move) == 3:
                item, old, new = move
                result.append((item, _as_pos(old), _as_pos(new)))
            elif len(move) == 2:
                item, delta = move
                old = item.pos()
                result.append((item, old, old + _as_pos(delta)))
        return result

    def redo(self):
        for item, _old, new in self.moves:
            item.setPos(new)

    def undo(self):
        for item, old, _new in self.moves:
            item.setPos(old)


class ChangeValueCommand(QUndoCommand):
    def __init__(self, gate, old_val, new_val, text="修改值"):
        super().__init__(text)
        self.gate = gate
        self.old_val = old_val
        self.new_val = new_val

    def _apply(self, value):
        self.gate.value_text = value
        self.gate.update()
        if self.gate.scene():
            for v in self.gate.scene().views():
                if hasattr(v, "schedule_sim"):
                    v.schedule_sim()

    def redo(self):
        self._apply(self.new_val)

    def undo(self):
        self._apply(self.old_val)


class ChangeLabelCommand(QUndoCommand):
    """修改元件标签。"""

    def __init__(self, gate, old_label, new_label, text="修改标签"):
        super().__init__(text)
        self.gate = gate
        self.old_label = old_label or None
        self.new_label = new_label or None

    def _apply(self, label):
        self.gate.label_override = label
        self.gate.update()

    def redo(self):
        self._apply(self.new_label)

    def undo(self):
        self._apply(self.old_label)


class SetInputCountCommand(QUndoCommand):
    def __init__(self, gate, old_n, new_n, text="修改输入数"):
        super().__init__(text)
        self.gate = gate
        self.old_n = old_n
        self.new_n = new_n

    def _apply(self, n):
        self.gate.set_input_count(n)
        if self.gate.scene():
            for v in self.gate.scene().views():
                if hasattr(v, "schedule_sim"):
                    v.schedule_sim()

    def redo(self):
        self._apply(self.new_n)

    def undo(self):
        self._apply(self.old_n)
