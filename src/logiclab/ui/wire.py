from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsPathItem

from .items import sig_color


class WireItem(QGraphicsPathItem):
    """一条连线：从一个输出引脚到一个输入引脚。"""

    def __init__(self, src_pin, dst_pin):
        super().__init__()
        self.src_pin = src_pin
        self.dst_pin = dst_pin
        self.setZValue(-1)
        self.sig_value = 2
        self.setFlag(QGraphicsPathItem.ItemIsSelectable, True)
        self.setAcceptHoverEvents(True)
        self._hover = False
        self._apply_pen()
        src_pin.connections.append(self)
        dst_pin.connections.append(self)
        self.update_path()

    def _apply_pen(self):
        if self.isSelected():
            col = QColor(255, 140, 0)
            w = 3
        elif self._hover:
            col = QColor(255, 190, 60)
            w = 2.5
        else:
            col = sig_color(self.sig_value)
            w = 2.2
        pen = QPen(col, w)
        pen.setCapStyle(Qt.RoundCap)
        self.setPen(pen)

    def set_signal(self, v):
        if self.sig_value != v:
            self.sig_value = v
            self._apply_pen()
            self.update()

    def update_path(self):
        p1 = self.src_pin.center_scene()
        p2 = self.dst_pin.center_scene()
        path = QPainterPath(p1)
        dx = max(30.0, abs(p2.x() - p1.x()) * 0.4)
        c1 = QPointF(p1.x() + dx, p1.y())
        c2 = QPointF(p2.x() - dx, p2.y())
        path.cubicTo(c1, c2, p2)
        self.setPath(path)

    def shape(self):
        # 放宽点击区域，便于选中
        from PySide6.QtGui import QPainterPathStroker
        st = QPainterPathStroker()
        st.setWidth(10)
        return st.createStroke(self.path())

    def hoverEnterEvent(self, event):
        self._hover = True
        self._apply_pen()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event):
        self._hover = False
        self._apply_pen()
        super().hoverLeaveEvent(event)

    def itemChange(self, change, value):
        if change == QGraphicsPathItem.ItemSelectedHasChanged:
            self._apply_pen()
        return super().itemChange(change, value)

    def detach(self):
        for pin in (self.src_pin, self.dst_pin):
            if self in pin.connections:
                pin.connections.remove(self)
