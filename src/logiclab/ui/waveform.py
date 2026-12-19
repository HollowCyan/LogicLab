"""波形记录与绘制。"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget


class WaveformWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.tracks = []  # list of (name, [values 0..3])
        self.setMinimumHeight(200)

    def set_tracks(self, tracks):
        self.tracks = tracks
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), QColor(250, 250, 252))
        if not self.tracks:
            p.setPen(QColor(120, 120, 120))
            p.drawText(self.rect(), Qt.AlignCenter, "无波形数据，先运行若干拍")
            return

        left = 120
        top = 20
        row_h = 40
        n = max(len(vals) for _, vals in self.tracks)
        if n == 0:
            return
        w = self.width() - left - 20
        step = w / max(1, n)

        p.setFont(QFont("Microsoft YaHei", 8))
        colors = {0: QColor(60, 120, 220), 1: QColor(220, 60, 60),
                  2: QColor(150, 150, 150), 3: QColor(150, 90, 200)}
        for ti, (name, vals) in enumerate(self.tracks):
            y0 = top + ti * row_h
            y_hi = y0 + 6
            y_lo = y0 + row_h - 10
            p.setPen(QPen(QColor(40, 40, 40)))
            p.drawText(QRectF(0, y0, left - 8, row_h),
                       Qt.AlignVCenter | Qt.AlignRight, name)
            for i, v in enumerate(vals):
                x = left + i * step
                col = colors.get(v, QColor(150, 150, 150))
                yy = y_hi if v == 1 else (y_lo if v == 0 else (y_hi + y_lo) / 2)
                if v in (2, 3):
                    p.setPen(QPen(col, 1, Qt.DashLine))
                else:
                    p.setPen(QPen(col, 2))
                p.drawLine(QPointF(x, yy), QPointF(x + step, yy))
                if i > 0:
                    pv = vals[i - 1]
                    py = y_hi if pv == 1 else (y_lo if pv == 0 else (y_hi + y_lo) / 2)
                    if pv != v:
                        p.drawLine(QPointF(x, py), QPointF(x, yy))
        p.setPen(QPen(QColor(180, 180, 180), 1))
        for i in range(n + 1):
            x = left + i * step
            p.drawLine(QPointF(x, top - 5),
                       QPointF(x, top + len(self.tracks) * row_h))


class WaveformDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("波形查看器")
        self.resize(900, 500)
        lay = QVBoxLayout(self)
        self.widget = WaveformWidget()
        lay.addWidget(self.widget)

    def show_tracks(self, tracks):
        self.widget.set_tracks(tracks)
        self.show()
