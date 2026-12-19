"""帮助类对话框：快捷键说明、诊断信息、反馈邮件。"""
from __future__ import annotations

import platform
import sys

from PySide6.QtCore import Qt, qVersion
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..i18n import tr
from ..version import APP_NAME, HOMEPAGE, __version__

AUTHOR_EMAIL = "fly_space_why@163.com"
MAILTO = "mailto:" + AUTHOR_EMAIL

# 与 README「快捷键」章节严格一致
SHORTCUT_TABLE = [
    ("运行一次 / 走一拍 / 开始暂停时钟", "F5 / F6 / F7"),
    ("新建 / 打开 / 保存 / 另存为", "Ctrl+N / Ctrl+O / Ctrl+S / Ctrl+Shift+S"),
    ("撤销 / 重做", "Ctrl+Z / Ctrl+Y"),
    ("复制 / 粘贴 / 再制 / 全选 / 删除", "Ctrl+C / Ctrl+V / Ctrl+D / Ctrl+A / Delete"),
    ("放大 / 缩小 / 100% / 适应窗口", "Ctrl+= / Ctrl+- / Ctrl+0 / Ctrl+Shift+F"),
    ("显示网格 / 吸附网格", "Ctrl+G / Ctrl+Shift+G"),
    ("快捷键说明 / 关于", "F1 / —"),
]


def shortcuts():
    """返回 [(操作, 快捷键), ...]。"""
    return list(SHORTCUT_TABLE)


def diagnostics_text(run_selftest=True) -> str:
    """拼装诊断信息；任何子项失败都只记录一行，不抛异常。"""
    lines = [APP_NAME + " " + __version__, "=" * 40]
    lines.append(tr("Python:") + " " + platform.python_version() + "  (" + sys.executable + ")")
    try:
        from PySide6 import __version__ as pyside_ver
        lines.append(tr("Qt:") + " " + qVersion() + "  PySide6: " + pyside_ver)
    except Exception as exc:
        lines.append("Qt/PySide6: 读取失败 " + repr(exc))
    lines.append(tr("平台:") + " " + platform.platform())
    try:
        from .settings import data_dir
        lines.append(tr("数据目录:") + " " + str(data_dir()))
    except Exception as exc:
        lines.append("数据目录: 读取失败 " + repr(exc))
    try:
        from ..selfcheck import resolve_core_dll
        kernel = resolve_core_dll()
        lines.append(tr("C++ 内核:") + " " + (kernel or tr("未找到")))
    except Exception as exc:
        lines.append("C++ 内核: 读取失败 " + repr(exc))
    lines.append(tr("项目主页:") + " " + HOMEPAGE)
    lines.append(tr("作者邮箱:") + " " + AUTHOR_EMAIL)
    if run_selftest:
        lines.append("")
        try:
            from ..selfcheck import run_selftest
            ok, text = run_selftest(include_examples=True)
            lines.append(tr("=== 自检结果：{status} ===").format(status=tr("通过") if ok else tr("失败")))
            lines.append(text)
        except Exception as exc:
            lines.append(tr("=== 自检异常 ==="))
            lines.append(repr(exc))
    return "\n".join(lines)


def _copy_to_clipboard(text: str) -> bool:
    try:
        QGuiApplication.clipboard().setText(text)
        return True
    except Exception:
        return False


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("快捷键说明"))
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        table = QTableWidget(len(SHORTCUT_TABLE), 2)
        table.setHorizontalHeaderLabels([tr("操作"), tr("快捷键")])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        for row, (op, key) in enumerate(SHORTCUT_TABLE):
            table.setItem(row, 0, QTableWidgetItem(tr(op)))
            table.setItem(row, 1, QTableWidgetItem(key))
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        lay.addWidget(table)
        btns = QHBoxLayout()
        self.btn_close = QPushButton(tr("关闭"))
        self.btn_close.setDefault(True)
        btns.addStretch(1)
        btns.addWidget(self.btn_close)
        lay.addLayout(btns)
        self.btn_close.clicked.connect(self.accept)


class DiagnosticsDialog(QDialog):
    """诊断信息窗口；text 为空时现场运行自检。"""

    def __init__(self, parent=None, text=None):
        super().__init__(parent)
        self.setWindowTitle(tr("诊断信息"))
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        tip = QLabel(tr("自检覆盖内核加载、组合/时序逻辑、批量信号、示例与版本一致性。"))
        tip.setWordWrap(True)
        lay.addWidget(tip)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.view.setFont(QFont("Consolas"))
        lay.addWidget(self.view, 1)
        btns = QHBoxLayout()
        self.btn_copy = QPushButton(tr("复制"))
        self.btn_rerun = QPushButton(tr("重新运行自检"))
        self.btn_close = QPushButton(tr("关闭"))
        btns.addWidget(self.btn_copy)
        btns.addWidget(self.btn_rerun)
        btns.addStretch(1)
        btns.addWidget(self.btn_close)
        lay.addLayout(btns)
        self.btn_copy.clicked.connect(self._copy)
        self.btn_rerun.clicked.connect(self._rerun)
        self.btn_close.clicked.connect(self.accept)
        self._text = text if text is not None else self._safe_text()

    def _safe_text(self) -> str:
        try:
            return diagnostics_text(run_selftest=True)
        except Exception as exc:
            return "诊断信息生成失败：" + repr(exc)

    def text(self) -> str:
        return self._text

    def _copy(self):
        if _copy_to_clipboard(self._text):
            self.btn_copy.setText(tr("已复制 ✓"))
        else:
            self.btn_copy.setText(tr("复制失败"))

    def _rerun(self):
        self._text = self._safe_text()
        self.view.setPlainText(self._text)

    def showEvent(self, event):
        self.view.setPlainText(self._text)
        super().showEvent(event)


class FeedbackDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("反馈邮件"))
        self.resize(480, 260)
        lay = QVBoxLayout(self)
        title = QLabel("<b>" + tr("反馈与建议") + "</b>")
        lay.addWidget(title)
        body = QLabel(
            "邮箱：<a href=\"" + MAILTO + "\">" + AUTHOR_EMAIL + "</a><br><br>"
            "图形界面内无法直接发送邮件：请点击「复制邮箱」，"
            "在您的邮件客户端中粘贴地址后发送。<br>"
            "反馈时建议一并附上「帮助 → 诊断信息」中的内容。"
        )
        body.setOpenExternalLinks(True)
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextBrowserInteraction)
        lay.addWidget(body)
        lay.addStretch(1)
        btns = QHBoxLayout()
        self.btn_copy = QPushButton(tr("复制邮箱"))
        self.btn_copy.clicked.connect(self._copy)
        self.btn_close = QPushButton(tr("关闭"))
        self.btn_close.setDefault(True)
        btns.addWidget(self.btn_copy)
        btns.addStretch(1)
        btns.addWidget(self.btn_close)
        lay.addLayout(btns)
        self.btn_close.clicked.connect(self.accept)

    def _copy(self):
        if _copy_to_clipboard(AUTHOR_EMAIL):
            self.btn_copy.setText("已复制 ✓")


def show_shortcuts(parent=None) -> None:
    ShortcutsDialog(parent).exec()


def show_diagnostics(parent=None) -> None:
    DiagnosticsDialog(parent).exec()


def show_feedback(parent=None) -> None:
    FeedbackDialog(parent).exec()
