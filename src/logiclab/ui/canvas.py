from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsPathItem, QGraphicsScene, QGraphicsView

from .commands import (
    AddGateCommand,
    ChangeValueCommand,
    DeleteSelectionCommand,
    MoveCommand,
    WireCommand,
)
from .items import G_IN, GateItem, PinItem, get_theme
from .wire import WireItem

# 调色板拖拽使用的自定义 MIME 类型
GATE_MIME_TYPE = "application/x-logiclab-gate"


class _TempWire(QGraphicsPathItem):
    def __init__(self):
        super().__init__()
        pen = QPen(QColor(255, 140, 0), 2, Qt.DashLine)
        pen.setCapStyle(Qt.RoundCap)
        self.setPen(pen)
        self.setZValue(5)

    def set_points(self, p1, p2):
        path = QPainterPath(p1)
        dx = max(30.0, abs(p2.x() - p1.x()) * 0.5)
        path.cubicTo(QPointF(p1.x() + dx, p1.y()),
                     QPointF(p2.x() - dx, p2.y()),
                     p2)
        self.setPath(path)


class Canvas(QGraphicsView):
    wire_created = Signal()
    status_changed = Signal(str)
    mouse_moved = Signal(float, float)
    zoom_changed = Signal(float)
    selection_changed = Signal(int)
    scene_modified = Signal()          # 结构变化（供撤销/重做与重仿真）
    command_requested = Signal(object)  # 请求 MainWindow 把命令 push 到撤销栈
    context_menu_requested = Signal(object)  # 右键菜单（全局坐标）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene())
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.scene().setSceneRect(-2000, -2000, 4000, 4000)
        self.setAcceptDrops(True)

        self.grid_size = 20
        self.snap_to_grid = True
        self._draw_grid = True
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setMouseTracking(True)

        self._src_pin = None
        self._temp_wire = None
        self._sim_cb = None
        self._resim_timer = QTimer(self)
        self._resim_timer.setSingleShot(True)
        self._resim_timer.setInterval(60)
        self._resim_timer.timeout.connect(self._do_schedule_sim)

        # 是否把编辑操作包装成 QUndoCommand（由 MainWindow 打开）
        self._undo_enabled = False
        self._move_start = []

        self.scene().selectionChanged.connect(self._on_selection)

    # ---- 撤销集成 ----
    def set_undo_enabled(self, enabled):
        self._undo_enabled = bool(enabled)

    def undo_enabled(self):
        return self._undo_enabled

    def _emit_command(self, command):
        self.command_requested.emit(command)

    # ---- 主题 / 网格 ----
    def refresh_theme(self):
        self.setBackgroundBrush(get_theme()["canvas"])
        for it in self.scene().items():
            fn = getattr(it, "refresh_theme", None)
            if callable(fn):
                fn()
            else:
                fn = getattr(it, "_apply_pen", None)
                if callable(fn):
                    fn()
            it.update()
        self.viewport().update()

    def set_grid_visible(self, visible):
        self._draw_grid = bool(visible)
        self.viewport().update()

    def grid_visible(self):
        return self._draw_grid

    def set_snap_to_grid(self, enabled):
        self.snap_to_grid = bool(enabled)

    def set_sim_callback(self, cb):
        self._sim_cb = cb

    def schedule_sim(self):
        if self._sim_cb:
            self._resim_timer.start()

    def _do_schedule_sim(self):
        if self._sim_cb:
            self._sim_cb()

    def _on_selection(self):
        self.selection_changed.emit(len(self.scene().selectedItems()))

    def drawBackground(self, painter, rect):
        t = get_theme()
        painter.fillRect(rect, t["canvas"])
        if not self._draw_grid:
            return
        g = self.grid_size
        left = int(rect.left()) - (int(rect.left()) % g)
        top = int(rect.top()) - (int(rect.top()) % g)
        painter.setPen(QPen(t["grid"], 1))
        x = left
        while x < rect.right():
            painter.drawLine(int(x), int(rect.top()), int(x), int(rect.bottom()))
            x += g
        y = top
        while y < rect.bottom():
            painter.drawLine(int(rect.left()), int(y), int(rect.right()), int(y))
            y += g

    # ---- 视图缩放 ----
    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            self.zoom_by(factor)
            event.accept()
            return
        super().wheelEvent(event)

    def zoom_by(self, factor):
        self.scale(factor, factor)
        self.zoom_changed.emit(self.transform().m11() * 100.0)

    def zoom_in(self):
        self.zoom_by(1.2)

    def zoom_out(self):
        self.zoom_by(1 / 1.2)

    def zoom_reset(self):
        self.resetTransform()
        self.zoom_changed.emit(100.0)

    def fit_items(self, margin=60):
        rect = self.scene().itemsBoundingRect()
        if rect.isEmpty():
            return False
        rect.adjust(-margin, -margin, margin, margin)
        self.fitInView(rect, Qt.KeepAspectRatio)
        self.zoom_changed.emit(self.transform().m11() * 100.0)
        return True

    def mouseMoveEvent(self, event):
        if self._src_pin is not None:
            self.update_temp_wire(QCursor.pos())
            return
        p = self.mapToScene(event.pos())
        self.mouse_moved.emit(p.x(), p.y())
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Delete:
            self._delete_selected()
            event.accept()
            return
        if event.key() == Qt.Key_0 and (event.modifiers() & Qt.ControlModifier):
            self.zoom_reset()
            event.accept()
            return
        super().keyPressEvent(event)

    def _delete_selected(self):
        scene = self.scene()
        selected = list(scene.selectedItems())
        if not selected:
            return
        if self._undo_enabled:
            self._emit_command(DeleteSelectionCommand(self, selected))
            self.status_changed.emit(f"已删除 {len(selected)} 个对象")
            return
        to_remove_wires = set()
        for it in selected:
            if isinstance(it, GateItem):
                for pin in it.in_pins + it.out_pins:
                    for w in pin.connections:
                        to_remove_wires.add(w)
            elif isinstance(it, WireItem):
                to_remove_wires.add(it)
        for w in to_remove_wires:
            w.detach()
            if w.scene():
                scene.removeItem(w)
        for it in selected:
            if isinstance(it, GateItem) and it.scene():
                scene.removeItem(it)
        self.status_changed.emit(f"已删除 {len(selected)} 个对象")
        self.scene_modified.emit()
        self.schedule_sim()

    # ---- 连线 ----
    def begin_wire(self, src_pin):
        self._src_pin = src_pin
        self._temp_wire = _TempWire()
        self.scene().addItem(self._temp_wire)
        p1 = src_pin.center_scene()
        self._temp_wire.set_points(p1, p1)
        self.status_changed.emit("拖动到输入引脚上松手，完成连线")

    def update_temp_wire(self, screen_pos):
        if self._src_pin is None or self._temp_wire is None:
            return
        p1 = self._src_pin.center_scene()
        p2 = self.mapToScene(self.viewport().mapFromGlobal(screen_pos))
        self._temp_wire.set_points(p1, p2)

    def finish_wire(self, screen_pos):
        if self._src_pin is None:
            return
        view_pos = self.viewport().mapFromGlobal(screen_pos)
        item = self.itemAt(view_pos)

        if not (isinstance(item, PinItem) and (not item.is_output)):
            scene_pos = self.mapToScene(view_pos)
            nearest, nearest_d = None, 1e9
            for it in self.scene().items():
                if isinstance(it, PinItem) and (not it.is_output):
                    d = (it.center_scene() - scene_pos).manhattanLength()
                    if d < nearest_d:
                        nearest_d, nearest = d, it
            item = nearest if (nearest is not None and nearest_d < 25) else None

        if (isinstance(item, PinItem)
                and (not item.is_output)
                and item.gate is not self._src_pin.gate):
            self._create_wire(self._src_pin, item)
        self._end_wire()
        self.status_changed.emit("")

    def _end_wire(self):
        self._src_pin = None
        if self._temp_wire is not None:
            self.scene().removeItem(self._temp_wire)
            self._temp_wire = None

    def _create_wire(self, src, dst, record=None):
        """创建连线；``record=True`` 时通过撤销栈记录。"""
        if record is None:
            record = self._undo_enabled
        if record:
            self._emit_command(WireCommand(self, src, dst))
            return None
        if dst.connections:
            self._remove_wire(dst.connections[0])
        wire = WireItem(src, dst)
        self.scene().addItem(wire)
        self.wire_created.emit()
        self.scene_modified.emit()
        self.schedule_sim()
        return wire

    def _remove_wire(self, wire):
        wire.detach()
        if wire.scene():
            self.scene().removeItem(wire)

    def all_gates(self):
        return [it for it in self.scene().items() if isinstance(it, GateItem)]

    def all_wires(self):
        return [it for it in self.scene().items() if isinstance(it, WireItem)]

    def clear_all(self):
        self._end_wire()
        self.scene().clear()
        self.scene_modified.emit()

    # ---- 拖拽放置 ----
    def create_gate_at(self, gate_type, scene_pos, record=None):
        """在 scene_pos 中心创建门；默认按撤销开关记录。"""
        gate = GateItem(gate_type,
                        scene_pos.x() - GateItem.W / 2,
                        scene_pos.y() - GateItem.H / 2)
        if record is None:
            record = self._undo_enabled
        if record:
            self._emit_command(AddGateCommand(self, gate))
        else:
            self.scene().addItem(gate)
            self.scene_modified.emit()
            self.schedule_sim()
        return gate

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(GATE_MIME_TYPE):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(GATE_MIME_TYPE):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        md = event.mimeData()
        if not md.hasFormat(GATE_MIME_TYPE):
            super().dropEvent(event)
            return
        try:
            gate_type = int(bytes(md.data(GATE_MIME_TYPE)).decode("utf-8").strip())
        except (ValueError, UnicodeDecodeError):
            event.ignore()
            return
        pos = self.mapToScene(event.position().toPoint())
        self.create_gate_at(gate_type, pos)
        self.status_changed.emit("已放置元件")
        event.acceptProposedAction()

    # ---- 双击 / 拖动 ----
    def mouseDoubleClickEvent(self, event):
        item = self.itemAt(event.pos())
        if isinstance(item, GateItem) and item.gate_type == G_IN:
            old = item.value_text
            new = "1" if old != "1" else "0"
            if self._undo_enabled:
                self._emit_command(ChangeValueCommand(item, old, new))
            else:
                item.toggle_input()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        self.context_menu_requested.emit(event.globalPos())
        event.accept()

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton:
            self._move_start = [
                (it, QPointF(it.pos()))
                for it in self.scene().selectedItems()
                if isinstance(it, GateItem)
            ]

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        # 拖动结束对齐网格 + 撤销记录 + 重仿真
        if event.button() == Qt.LeftButton:
            moves = []
            for it, old in self._move_start:
                if not isinstance(it, GateItem) or not it.scene():
                    continue
                if self.snap_to_grid:
                    p = it.pos()
                    nx = round(p.x() / self.grid_size) * self.grid_size
                    ny = round(p.y() / self.grid_size) * self.grid_size
                    if nx != p.x() or ny != p.y():
                        it.setPos(nx, ny)
                new = it.pos()
                if (abs(new.x() - old.x()) > 1e-6
                        or abs(new.y() - old.y()) > 1e-6):
                    moves.append((it, old, QPointF(new)))
            self._move_start = []
            if moves:
                if self._undo_enabled:
                    self._emit_command(MoveCommand(moves))
                self.scene_modified.emit()
                self.schedule_sim()
