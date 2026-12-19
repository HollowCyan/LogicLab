from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QCursor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem

# ---- 元件类型常量（与内核一致）----
G_AND, G_OR, G_NOT, G_NAND, G_NOR, G_XOR, G_XNOR = 0, 1, 2, 3, 4, 5, 6
G_IN, G_OUT, G_C0, G_C1 = 7, 8, 9, 10
G_DFF, G_CLOCK = 11, 12
G_BUF, G_PROBE = 13, 14
G_TRI, G_MUX, G_SR, G_JK, G_SEG7 = 15, 16, 17, 18, 19

GATE_LABELS = {
    G_AND: "与", G_OR: "或", G_NOT: "非", G_NAND: "与非",
    G_NOR: "或非", G_XOR: "异或", G_XNOR: "同或",
    G_IN: "输入", G_OUT: "输出", G_C0: "常量0", G_C1: "常量1",
    G_DFF: "触发器", G_CLOCK: "时钟",
    G_BUF: "缓冲", G_PROBE: "探针",
    G_TRI: "三态", G_MUX: "选择器", G_SR: "SR锁存", G_JK: "JK触发",
    G_SEG7: "数码管",
}

# 默认输入引脚数
GATE_INPUTS = {
    G_AND: 2, G_OR: 2, G_NOT: 1, G_NAND: 2, G_NOR: 2,
    G_XOR: 2, G_XNOR: 2,
    G_IN: 0, G_OUT: 1, G_C0: 0, G_C1: 0,
    G_DFF: 2, G_CLOCK: 0,
    G_BUF: 1, G_PROBE: 1,
    G_TRI: 2, G_MUX: 3, G_SR: 2, G_JK: 3, G_SEG7: 4,
}

# 支持动态输入数的门（属性面板可增减）
VARIADIC = {G_AND, G_OR, G_NAND, G_NOR, G_XOR, G_XNOR}

PIN_R = 5
PIN_HIT_R = 10

# ---- 主题 ----
THEMES = {
    "light": {
        "gate_fill": QColor(238, 242, 248),
        "gate_border": QColor(60, 70, 90),
        "gate_text": QColor(30, 40, 60),
        "value": QColor(200, 30, 40),
        "pin": QColor(90, 100, 120),
        "pin_border": QColor(30, 40, 60),
        "pin_hover": QColor(255, 170, 0),
        "sig0": QColor(40, 90, 200),
        "sig1": QColor(210, 50, 50),
        "sigx": QColor(150, 150, 150),
        "sigz": QColor(150, 90, 200),
        "wire": QColor(70, 80, 100),
        "canvas": QColor(248, 249, 251),
        "grid": QColor(225, 228, 233),
    },
    "dark": {
        "gate_fill": QColor(45, 50, 60),
        "gate_border": QColor(150, 170, 200),
        "gate_text": QColor(220, 230, 245),
        "value": QColor(255, 120, 120),
        "pin": QColor(130, 150, 180),
        "pin_border": QColor(200, 210, 230),
        "pin_hover": QColor(255, 190, 60),
        "sig0": QColor(90, 150, 255),
        "sig1": QColor(255, 90, 90),
        "sigx": QColor(160, 160, 160),
        "sigz": QColor(190, 130, 255),
        "wire": QColor(160, 175, 200),
        "canvas": QColor(30, 33, 40),
        "grid": QColor(48, 52, 62),
    },
}

_current_theme = "light"


def set_theme(name):
    global _current_theme
    if name in THEMES:
        _current_theme = name


def get_theme():
    return THEMES[_current_theme]


def sig_color(value):
    t = get_theme()
    return {0: t["sig0"], 1: t["sig1"], 2: t["sigx"], 3: t["sigz"]}.get(value, t["sigx"])


class PinItem(QGraphicsEllipseItem):
    def __init__(self, gate, index, is_output):
        super().__init__(-PIN_R, -PIN_R, PIN_R * 2, PIN_R * 2, gate)
        self.gate = gate
        self.index = index
        self.is_output = is_output
        self.setZValue(2)
        self.setAcceptHoverEvents(True)
        self.setAcceptedMouseButtons(Qt.LeftButton)
        self.connections = []
        self.sig_value = 2  # X
        self._refresh()

    def _refresh(self):
        t = get_theme()
        if getattr(self, "_hover", False):
            self.setBrush(QBrush(t["pin_hover"]))
        else:
            self.setBrush(QBrush(t["pin"]))
        self.setPen(QPen(t["pin_border"], 1))

    def refresh_theme(self):
        """主题切换后刷新引脚配色。"""
        self._refresh()
        self.update()

    def set_signal(self, v):
        self.sig_value = v
        self._refresh()

    def shape(self):
        path = QPainterPath()
        path.addEllipse(QPointF(0, 0), PIN_HIT_R, PIN_HIT_R)
        return path

    def center_scene(self):
        return self.mapToScene(QPointF(0, 0))

    def hoverEnterEvent(self, event):
        self._hover = True
        self._refresh()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event):
        self._hover = False
        self._refresh()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event):
        if self.is_output and event.button() == Qt.LeftButton:
            canvas = self.scene().views()[0]
            canvas.begin_wire(self)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        canvas = self.scene().views()[0]
        if getattr(canvas, "_src_pin", None) is not None:
            canvas.update_temp_wire(QCursor.pos())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        canvas = self.scene().views()[0]
        if getattr(canvas, "_src_pin", None) is not None:
            canvas.finish_wire(QCursor.pos())
            event.accept()
            return
        super().mouseReleaseEvent(event)


class GateItem(QGraphicsItem):
    W = 80
    H = 50

    def __init__(self, gate_type, x=0.0, y=0.0, n_inputs=None):
        super().__init__()
        self.gate_type = gate_type
        self.setPos(x, y)
        self.setFlag(QGraphicsItem.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)

        self.custom_inputs = n_inputs  # 可变输入数
        self.in_pins = []
        self.out_pins = []
        self.value_text = ""
        self.out_value = 2  # X
        self.label_override = None

        self._rebuild_pins()

    def _n_inputs(self):
        if self.custom_inputs is not None:
            return self.custom_inputs
        return 0 if self.gate_type == G_IN else GATE_INPUTS.get(self.gate_type, 0)

    def _rebuild_pins(self):
        # 移除旧引脚
        for pin in self.in_pins + self.out_pins:
            if pin.scene():
                pin.scene().removeItem(pin)
        self.in_pins = []
        self.out_pins = []

        n_in = self._n_inputs()
        if self.gate_type == G_SEG7:
            self.W = 70
            self.H = 120
        else:
            self.W = 80
            if n_in > 4:
                self.H = 24 + n_in * 14
            else:
                self.H = 50

        for i in range(n_in):
            self.in_pins.append(PinItem(self, i, False))

        if self.gate_type not in (G_OUT, G_PROBE, G_SEG7):
            self.out_pins.append(PinItem(self, 0, True))

        self.prepareGeometryChange()
        self._layout_pins()
        self.update()

    def set_input_count(self, n):
        if self.gate_type not in VARIADIC:
            return
        n = max(2, min(8, n))
        self.custom_inputs = n
        self._rebuild_pins()

    def _layout_pins(self):
        n_in = len(self.in_pins)
        for i, pin in enumerate(self.in_pins):
            y = self.H * (i + 1) / (n_in + 1)
            pin.setPos(0, y)
        for pin in self.out_pins:
            pin.setPos(self.W, self.H / 2)

    def boundingRect(self):
        extra = 6
        return QRectF(-extra, -extra, self.W + extra * 2, self.H + extra * 2)

    def _gate_path(self, rect):
        """返回标准门形状的 QPainterPath（ANSI 风格）。"""
        w, h = rect.width(), rect.height()
        gt = self.gate_type
        p = QPainterPath()
        if gt in (G_IN, G_OUT, G_PROBE, G_BUF, G_C0, G_C1):
            p.addRoundedRect(rect, 6, 6)
        elif gt in (G_AND, G_NAND):
            p.moveTo(0, 0)
            p.lineTo(w * 0.5, 0)
            p.arcTo(QRectF(w * 0.5, 0, w * 0.5, h), 90, -180)
            p.lineTo(0, h)
            p.closeSubpath()
        elif gt in (G_OR, G_NOR, G_XOR, G_XNOR):
            # 盾形
            p.moveTo(0, 0)
            p.quadTo(w * 0.35, 0, w * 0.72, h / 2)
            p.quadTo(w * 0.35, h, 0, h)
            p.quadTo(w * 0.18, h / 2, 0, 0)
            p.closeSubpath()
        elif gt == G_NOT:
            p.moveTo(0, 0)
            p.lineTo(w * 0.7, h / 2)
            p.lineTo(0, h)
            p.closeSubpath()
        elif gt == G_CLOCK:
            p.addEllipse(QRectF(6, 6, w - 12, h - 12))
        elif gt == G_DFF:
            p.addRect(rect)
        elif gt == G_TRI:
            # 缓冲三角
            p.moveTo(0, 0)
            p.lineTo(w * 0.75, h / 2)
            p.lineTo(0, h)
            p.closeSubpath()
        elif gt == G_MUX:
            # 梯形
            p.moveTo(0, 0)
            p.lineTo(w * 0.2, h * 0.25)
            p.lineTo(w * 0.2, h * 0.75)
            p.lineTo(0, h)
            p.lineTo(w, h)
            p.lineTo(w, 0)
            p.closeSubpath()
        elif gt in (G_SR, G_JK) or gt == G_SEG7:
            p.addRoundedRect(rect, 4, 4)
        else:
            p.addRoundedRect(rect, 6, 6)
        return p

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = get_theme()
        rect = QRectF(0, 0, self.W, self.H)

        # 反相圈（NAND/NOR/XNOR/NOT）
        need_bubble = self.gate_type in (G_NAND, G_NOR, G_XNOR, G_NOT)
        body = QRectF(rect)
        if need_bubble:
            body.setWidth(rect.width() - 10)

        path = self._gate_path(body)
        if self.isSelected():
            pen = QPen(QColor(255, 140, 0), 2.5)
        else:
            pen = QPen(t["gate_border"], 1.6)
        painter.setPen(pen)
        painter.setBrush(QBrush(t["gate_fill"]))
        painter.drawPath(path)

        if need_bubble:
            r = 5
            cx = body.width() + r
            cy = rect.height() / 2
            painter.setBrush(QBrush(t["gate_fill"]))
            painter.setPen(QPen(t["gate_border"], 1.6))
            painter.drawEllipse(QPointF(cx, cy), r, r)

        # 文本标签（数码管不画）
        if self.gate_type != G_SEG7:
            painter.setPen(QPen(t["gate_text"]))
            painter.setFont(QFont("Microsoft YaHei", 9))
            label = self.label_override or GATE_LABELS.get(self.gate_type, "?")
            painter.drawText(body.adjusted(4, 0, -4, 0), Qt.AlignCenter, label)

        # 时钟/常量特殊标记
        if self.gate_type == G_CLOCK:
            painter.setFont(QFont("Consolas", 7))
            painter.drawText(rect, Qt.AlignCenter, "CLK")
        elif self.gate_type == G_C0:
            painter.setFont(QFont("Consolas", 10))
            painter.drawText(rect, Qt.AlignCenter, "0")
        elif self.gate_type == G_C1:
            painter.setFont(QFont("Consolas", 10))
            painter.drawText(rect, Qt.AlignCenter, "1")

        # 值显示
        if self.value_text:
            painter.setFont(QFont("Consolas", 8))
            painter.setPen(QPen(t["value"]))
            painter.drawText(rect.adjusted(0, self.H - 14, 0, 0),
                             Qt.AlignCenter, self.value_text)

        # 数码管绘制
        if self.gate_type == G_SEG7:
            self._draw_seg7(painter, rect, t)
            return

    def _seg7_value(self):
        # 由 4 个输入引脚电平合成 BCD（in0 为最低位）
        bits = []
        for pin in self.in_pins:
            v = pin.sig_value
            bits.append(1 if v == 1 else 0)
        while len(bits) < 4:
            bits.append(0)
        val = sum(b << i for i, b in enumerate(bits[:4]))
        return val & 0xF

    def _draw_seg7(self, painter, rect, t):
        val = self._seg7_value()
        segs = {
            0: "abcdef", 1: "bc", 2: "abged", 3: "abgcd", 4: "fgbc",
            5: "afgcd", 6: "afgedc", 7: "abc", 8: "abcdefg", 9: "abcdfg",
        }
        on = set(segs.get(val, ""))
        pad = 8
        gx = rect.x() + pad
        gy = rect.y() + pad
        gw = rect.width() - pad * 2
        gh = rect.height() - pad * 2
        sw = max(4, int(min(gw, gh) * 0.10))   # 笔画宽度
        gap = 2
        half = gh / 2
        seg_rects = {
            "a": QRectF(gx + sw, gy, gw - 2 * sw, sw),
            "b": QRectF(gx + gw - sw, gy + sw + gap, sw, half - sw - 2 * gap),
            "c": QRectF(gx + gw - sw, gy + half + gap, sw, half - sw - 2 * gap),
            "d": QRectF(gx + sw, gy + gh - sw, gw - 2 * sw, sw),
            "e": QRectF(gx, gy + half + gap, sw, half - sw - 2 * gap),
            "f": QRectF(gx, gy + sw + gap, sw, half - sw - 2 * gap),
            "g": QRectF(gx + sw, gy + half - sw / 2, gw - 2 * sw, sw),
        }
        for name, r in seg_rects.items():
            col = QColor(255, 70, 70) if name in on else QColor(70, 55, 55)
            painter.fillRect(r, col)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            for pin in self.in_pins + self.out_pins:
                for wire in pin.connections:
                    wire.update_path()
        elif change == QGraphicsItem.ItemSelectedHasChanged:
            self.update()
        return super().itemChange(change, value)

    def toggle_input(self):
        if self.gate_type != G_IN:
            return
        self.value_text = "1" if self.value_text != "1" else "0"
        self.update()
        if self.scene():
            for v in self.scene().views():
                if hasattr(v, "schedule_sim"):
                    v.schedule_sim()

    def set_output_value(self, v):
        self.out_value = v
        for pin in self.out_pins:
            pin.set_signal(v)
        self.update()

    def refresh_theme(self):
        """主题切换后刷新门体与引脚配色。"""
        for pin in self.in_pins + self.out_pins:
            pin.refresh_theme()
        self.update()

    def to_dict(self):
        return {
            "type": self.gate_type,
            "x": self.pos().x(),
            "y": self.pos().y(),
            "value": self.value_text,
            "n_inputs": self.custom_inputs,
            "label": self.label_override,
        }
