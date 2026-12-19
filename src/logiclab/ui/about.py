"""「关于 LogicLab」与「打赏支持」对话框。

约定：
- 仅依赖 PySide6 + 标准库；
- 图片一律通过 `version.asset_path` 定位，缺失时降级为文字 + 邮箱，绝不抛异常。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
)

from ..i18n import tr
from ..version import APP_NAME, HOMEPAGE, LICENSE, __version__, asset_path

AUTHOR_EMAIL = "fly_space_why@163.com"
MAILTO = "mailto:" + AUTHOR_EMAIL

DONATE_TITLE = "推荐使用微信支付"
DONATE_SUB = "感谢支持 LogicLab 的持续开发"
DONATE_CAPTION = "微信支付 · 王浩宇(**香)"
DONATE_TIP = "扫码即可打赏，金额随意；感谢支持 LogicLab 的持续开发。"
QR_IMAGE = "donate/wechat-qr.png"
PAY_IMAGE = "donate/wechat-pay.png"


def load_pixmap(name: str) -> QPixmap:
    """按 assets 相对路径取 QPixmap；取不到时返回空 QPixmap（不抛异常）。"""
    try:
        path = asset_path(name)
        if path is None:
            return QPixmap()
        return QPixmap(str(path))
    except Exception:
        return QPixmap()


def _scaled_width(pm: QPixmap, width: int) -> QPixmap:
    if pm.isNull():
        return pm
    return pm.scaledToWidth(max(1, min(width, max(1, pm.width()))), Qt.SmoothTransformation)


class AboutDialog(QDialog):
    """关于框：logo / 版本 / MIT / 作者邮箱 / 第三方致谢 / 打赏入口。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("关于") + " " + APP_NAME)
        self.resize(480, 600)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        logo = load_pixmap("logiclab.png")
        if not logo.isNull():
            lbl_logo = QLabel()
            lbl_logo.setPixmap(_scaled_width(logo, 96))
            lbl_logo.setAlignment(Qt.AlignHCenter)
            lay.addWidget(lbl_logo)

        lbl_title = QLabel("<h2 style='margin:0'>" + APP_NAME + "</h2>")
        lbl_title.setAlignment(Qt.AlignHCenter)
        lay.addWidget(lbl_title)

        lbl_ver = QLabel(tr("版本 {v}　·　许可 {lic}").format(v=__version__, lic=LICENSE))
        lbl_ver.setAlignment(Qt.AlignHCenter)
        lay.addWidget(lbl_ver)

        info = QLabel(
            tr("作者邮箱：")
            + '<a href="' + MAILTO + '">' + AUTHOR_EMAIL + "</a><br>"
            + tr("项目主页：")
            + '<a href="' + HOMEPAGE + '">' + HOMEPAGE + "</a><br>"
            + tr("许可协议：可自由用于教学与商业项目，保留版权声明")
        )
        info.setOpenExternalLinks(True)
        info.setWordWrap(True)
        info.setTextInteractionFlags(Qt.TextBrowserInteraction)
        lay.addWidget(info)

        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setFrameShadow(QFrame.Sunken)
        lay.addWidget(sep)

        ack = QLabel(self._acknowledgements())
        ack.setWordWrap(True)
        ack.setTextFormat(Qt.RichText)
        lay.addWidget(ack)

        qr = load_pixmap(QR_IMAGE)
        don = QHBoxLayout()
        if not qr.isNull():
            lbl_qr = QLabel()
            lbl_qr.setPixmap(_scaled_width(qr, 96))
            lbl_qr.setAlignment(Qt.AlignCenter)
            don.addWidget(lbl_qr)
        tip = QLabel(tr(DONATE_TITLE) + "<br>" + tr(DONATE_SUB))
        tip.setWordWrap(True)
        don.addWidget(tip, 1)
        lay.addLayout(don)
        lay.addStretch(1)

        btns = QHBoxLayout()
        self.btn_donate = QPushButton(tr("打赏支持"))
        self.btn_copy = QPushButton(tr("复制诊断信息"))
        self.btn_close = QPushButton(tr("关闭"))
        self.btn_close.setDefault(True)
        btns.addWidget(self.btn_donate)
        btns.addWidget(self.btn_copy)
        btns.addStretch(1)
        btns.addWidget(self.btn_close)
        lay.addLayout(btns)

        self.btn_donate.clicked.connect(lambda: show_donate(self))
        self.btn_copy.clicked.connect(self._copy_diagnostics)
        self.btn_close.clicked.connect(self.accept)

    @staticmethod
    def _acknowledgements() -> str:
        pyside = qt = dll = ""
        try:
            from PySide6 import __version__ as _pv
            pyside = _pv
        except Exception:
            pass
        try:
            from PySide6.QtCore import qVersion
            qt = qVersion()
        except Exception:
            pass
        try:
            from ..selfcheck import resolve_core_dll
            dll = resolve_core_dll() or ""
        except Exception:
            dll = ""
        lines = [
            "<b>" + tr("第三方致谢") + "</b>",
            tr("· PySide6 {p} / Qt {q}：图形界面框架（LGPL v3）").format(p=pyside, q=qt),
            tr("· C++ 仿真内核 logiclab_core（自研，C ABI 动态库）"),
        ]
        if dll:
            lines.append(tr("内核路径：{path}").format(path=dll))
        return "<br>".join(lines)

    def _copy_diagnostics(self):
        try:
            from .help_dialogs import diagnostics_text
            text = diagnostics_text(run_selftest=False)
        except Exception as exc:  # pragma: no cover - 兜底
            text = tr("诊断信息生成失败：") + repr(exc)
        try:
            QGuiApplication.clipboard().setText(text)
            self.btn_copy.setText(tr("已复制 ✓"))
        except Exception:
            self.btn_copy.setText(tr("复制失败"))


class DonateDialog(QDialog):
    """打赏窗口：可缩放，图片按宽度自适应；图片缺失时降级为文字 + 邮箱。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("打赏支持 LogicLab"))
        self.setMinimumSize(360, 520)
        self.resize(420, 640)
        self._source = load_pixmap(QR_IMAGE)
        if self._source.isNull():
            self._source = load_pixmap(PAY_IMAGE)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        head = QLabel(tr(DONATE_TITLE))
        font = head.font()
        font.setPointSize(font.pointSize() + 4)
        font.setBold(True)
        head.setFont(font)
        head.setAlignment(Qt.AlignHCenter)
        lay.addWidget(head)

        sub = QLabel(tr(DONATE_SUB))
        sub.setAlignment(Qt.AlignHCenter)
        lay.addWidget(sub)

        self._area = QScrollArea()
        self._area.setWidgetResizable(True)
        self._area.setFrameShape(QFrame.NoFrame)
        self._label = QLabel()
        self._label.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self._label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._label.setOpenExternalLinks(True)
        self._label.setWordWrap(True)
        self._area.setWidget(self._label)
        lay.addWidget(self._area, 1)

        if self._source.isNull():
            self._label.setText(
                "<p>" + tr("打赏图片未随安装包提供（assets/donate/wechat-qr.png 缺失）。") + "</p>"
                + "<p>" + tr("可通过邮件联系作者：")
                + '<a href="' + MAILTO + '">' + AUTHOR_EMAIL + "</a></p>"
            )

        self.lbl_caption = QLabel(tr(DONATE_CAPTION))
        self.lbl_caption.setAlignment(Qt.AlignHCenter)
        caption_font = self.lbl_caption.font()
        caption_font.setBold(True)
        self.lbl_caption.setFont(caption_font)
        lay.addWidget(self.lbl_caption)

        self.lbl_tip = QLabel(tr(DONATE_TIP))
        self.lbl_tip.setAlignment(Qt.AlignHCenter)
        self.lbl_tip.setWordWrap(True)
        lay.addWidget(self.lbl_tip)

        btns = QHBoxLayout()
        self.btn_close = QPushButton(tr("关闭"))
        self.btn_close.setDefault(True)
        btns.addStretch(1)
        btns.addWidget(self.btn_close)
        lay.addLayout(btns)
        self.btn_close.clicked.connect(self.accept)

    def _update_image(self):
        if self._source.isNull():
            return
        viewport = self._area.viewport().size()
        avail_w = max(160, viewport.width() - 10)
        avail_h = max(160, viewport.height() - 10)
        target_w = min(avail_w, self._source.width())
        target_h = min(avail_h, self._source.height())
        self._label.setPixmap(self._source.scaled(
            target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def showEvent(self, event):
        self._update_image()
        super().showEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_image()


def build_about_dialog(parent=None) -> AboutDialog:
    """构造「关于」对话框但不进入事件循环（供截图 / 测试复用）。"""
    return AboutDialog(parent)


def build_donate_dialog(parent=None) -> DonateDialog:
    """构造「打赏」对话框但不进入事件循环（供截图 / 测试复用）。"""
    return DonateDialog(parent)


def _run_dialog(dialog):
    # 先 open() 让对话框真正可见（截图工具会临时替换 exec），再进入模态循环
    try:
        dialog.open()
    except Exception:
        pass
    dialog.exec()


def show_about(parent=None) -> None:
    """显示「关于 LogicLab」（模态）。"""
    _run_dialog(build_about_dialog(parent))


def show_donate(parent=None) -> None:
    """显示「打赏支持」（模态）。"""
    _run_dialog(build_donate_dialog(parent))
