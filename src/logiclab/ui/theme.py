"""应用级主题：整窗 QPalette + QSS。"""
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


def apply_app_theme(name):
    app = QApplication.instance()
    if app is None:
        return
    if name == "dark":
        _apply_dark(app)
    else:
        _apply_light(app)


def _apply_dark(app):
    p = QPalette()
    bg = QColor(37, 40, 48)
    bg2 = QColor(45, 48, 58)
    text = QColor(220, 226, 236)
    disabled = QColor(130, 136, 148)
    highlight = QColor(70, 110, 180)
    p.setColor(QPalette.Window, bg)
    p.setColor(QPalette.WindowText, text)
    p.setColor(QPalette.Base, bg2)
    p.setColor(QPalette.AlternateBase, bg)
    p.setColor(QPalette.ToolTipBase, bg2)
    p.setColor(QPalette.ToolTipText, text)
    p.setColor(QPalette.Text, text)
    p.setColor(QPalette.Button, bg2)
    p.setColor(QPalette.ButtonText, text)
    p.setColor(QPalette.BrightText, QColor(255, 90, 90))
    p.setColor(QPalette.Highlight, highlight)
    p.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
    p.setColor(QPalette.Link, QColor(120, 170, 255))
    p.setColor(QPalette.Disabled, QPalette.Text, disabled)
    p.setColor(QPalette.Disabled, QPalette.ButtonText, disabled)
    p.setColor(QPalette.Disabled, QPalette.WindowText, disabled)
    app.setPalette(p)
    app.setStyleSheet(_DARK_QSS)


def _apply_light(app):
    app.setPalette(app.style().standardPalette())
    app.setStyleSheet("")


_DARK_QSS = """
QMainWindow, QWidget { background: #252830; color: #dce2ec; }
QMenuBar { background: #2d303a; color: #dce2ec; }
QMenuBar::item:selected { background: #3a3f4c; }
QMenu { background: #2d303a; color: #dce2ec; border: 1px solid #3a3f4c; }
QMenu::item:selected { background: #466eb4; }
QToolBar { background: #2d303a; border: none; spacing: 4px; }
QToolButton { color: #dce2ec; padding: 4px 8px; border-radius: 4px; }
QToolButton:hover { background: #3a3f4c; }
QToolButton:checked { background: #466eb4; }
QListWidget { background: #22252d; color: #dce2ec; border: none; }
QListWidget::item { padding: 3px 4px; }
QListWidget::item:selected { background: #466eb4; color: #fff; }
QDockWidget { color: #dce2ec; titlebar-close-icon: none; }
QDockWidget::title { background: #2d303a; padding: 4px; }
QLineEdit, QSpinBox, QComboBox {
    background: #2d303a; color: #dce2ec; border: 1px solid #3a3f4c;
    border-radius: 4px; padding: 2px 4px; selection-background-color: #466eb4;
}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled { color: #828894; }
QComboBox QAbstractItemView { background: #2d303a; color: #dce2ec; selection-background-color: #466eb4; }
QStatusBar { background: #2d303a; color: #a6adc8; }
QStatusBar QLabel { color: #a6adc8; padding: 0 6px; }
QScrollBar:vertical { background: #22252d; width: 12px; }
QScrollBar::handle:vertical { background: #3a3f4c; border-radius: 6px; min-height: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar:horizontal { background: #22252d; height: 12px; }
QScrollBar::handle:horizontal { background: #3a3f4c; border-radius: 6px; min-width: 24px; }
QMessageBox { background: #2d303a; }
QTextEdit { background: #22252d; color: #dce2ec; border: 1px solid #3a3f4c; }
QPushButton { background: #313244; color: #dce2ec; border: 1px solid #3a3f4c;
    border-radius: 5px; padding: 5px 14px; }
QPushButton:hover { background: #3a3f4c; }
QPushButton:pressed { background: #466eb4; }
QDialog { background: #252830; color: #dce2ec; }
QFormLayout QLabel { color: #cdd6f4; }
QGroupBox { border: 1px solid #3a3f4c; border-radius: 5px; margin-top: 12px; padding-top: 6px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; color: #cdd6f4; }
QCheckBox, QRadioButton { color: #dce2ec; }
QTabWidget::pane { border: 1px solid #3a3f4c; }
QTabBar::tab { background: #2d303a; color: #dce2ec; padding: 5px 12px; }
QTabBar::tab:selected { background: #466eb4; }
QTableWidget, QTableView, QTreeWidget, QListWidget, QListView {
    background: #22252d; color: #dce2ec; border: 1px solid #3a3f4c;
    alternate-background-color: #282c36;
}
QHeaderView::section { background: #2d303a; color: #dce2ec; border: 1px solid #3a3f4c; padding: 3px; }
QTextBrowser { background: #22252d; color: #dce2ec; border: 1px solid #3a3f4c; }
QDialogButtonBox QPushButton { min-width: 72px; }
QToolTip { background: #2d303a; color: #dce2ec; border: 1px solid #3a3f4c; }
QSlider::groove:horizontal { background: #3a3f4c; height: 4px; border-radius: 2px; }
QSlider::handle:horizontal { background: #466eb4; width: 12px; margin: -4px 0; border-radius: 6px; }
"""
