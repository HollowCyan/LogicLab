"""欢迎页：品牌头部 + 三块卡片（最近打开 / 示例电路 / 教程）+ 底部操作行。

设计约束：
- 只通过构造时注入的回调与 MainWindow 交互，页面内部不直接操作画布；
- 数据自动加载（可在被独立构造时也显示内容），MainWindow 打开时再刷新一次；
- 颜色全部取自 QPalette，浅色 / 深色主题下都可读。
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QFont, QPalette, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..version import APP_NAME, APP_TAGLINE, __version__, asset_path

MAX_RECENT_SHOWN = 8

EXAMPLE_DESCRIPTIONS = {
    "半加器": "异或求和 + 与门进位",
    "全加器": "两个半加器 + 或门进位",
    "2 选 1": "单比特二选一",
    "4 选 1": "四选一多路选择器",
    "2-4 译码器": "两位输入译出四路",
    "1 位比较器": "比较两个 1 位大小",
    "奇偶校验": "异或链求奇偶位",
    "多数表决": "三人表决多数通过",
    "优先编码器 4→2": "最高位优先编码",
    "1 位 ALU": "加减与或一体化",
    "三态总线": "高阻态与总线共享",
    "七段译码": "BCD 驱动七段数码管",
    "DFF 采样": "时钟沿采样 D 输入",
    "T 触发器 2 分频": "输出频率减半",
    "4 位计数器": "每个时钟周期加一",
    "4 位移位寄存器": "串入并出移位",
    "1101 序列检测": "状态机识别 1101",
    "交通灯 FSM": "红绿黄灯状态循环",
    "4 位计数+七段显示": "计数并驱动数码管",
}


def _mix(color_a: QColor, color_b: QColor, ratio: float) -> QColor:
    ratio = max(0.0, min(1.0, float(ratio)))
    return QColor(
        int(color_a.red() * (1 - ratio) + color_b.red() * ratio),
        int(color_a.green() * (1 - ratio) + color_b.green() * ratio),
        int(color_a.blue() * (1 - ratio) + color_b.blue() * ratio),
    )


def _load_logo(height: int = 56) -> QLabel:
    label = QLabel()
    label.setFixedHeight(height)
    try:
        path = asset_path("logiclab.png")
        if path is not None:
            pixmap = QPixmap(str(path))
            if not pixmap.isNull():
                label.setPixmap(pixmap.scaledToHeight(height, Qt.SmoothTransformation))
                return label
    except Exception:
        pass
    label.setText(APP_NAME)
    font = label.font()
    font.setPointSize(font.pointSize() + 10)
    font.setBold(True)
    label.setFont(font)
    return label


class _CardRow(QWidget):
    """卡片里的一行：名称 + 一句话说明（用于示例 / 教程列表）。"""

    def __init__(self, name: str, description: str, parent=None):
        super().__init__(parent)
        self.setObjectName("cardRow")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        # 行背景必须透明：深色主题的应用级 QSS 会给所有 QWidget 上底色
        self.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 5, 10, 5)
        layout.setSpacing(1)

        self.lbl_name = QLabel(str(name))
        self.lbl_name.setObjectName("rowName")
        name_font = self.lbl_name.font()
        name_font.setBold(True)
        self.lbl_name.setFont(name_font)
        layout.addWidget(self.lbl_name)

        self._desc_text = str(description or "")
        self.lbl_desc = QLabel(self._desc_text)
        self.lbl_desc.setObjectName("rowDesc")
        self.lbl_desc.setWordWrap(False)
        self.lbl_desc.setMinimumHeight(16)
        self.lbl_desc.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.lbl_desc)

    def sizeHint(self):
        base = super().sizeHint()
        return QSize(0, max(40, base.height()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        metrics = self.lbl_desc.fontMetrics()
        available = max(24, self.lbl_desc.width())
        self.lbl_desc.setText(
            metrics.elidedText(self._desc_text, Qt.ElideRight, available))


class WelcomePage(QWidget):
    """回调注入式欢迎页。回调均为可选，缺失时对应入口置灰。"""

    def __init__(self, parent=None, *, on_new=None, on_open=None, on_open_recent=None,
                 on_example=None, on_tutorial=None, on_donate=None,
                 on_show_again=None):
        super().__init__(parent)
        self.setObjectName("welcomeRoot")
        self._on_new = on_new
        self._on_open = on_open
        self._on_open_recent = on_open_recent
        self._on_example = on_example
        self._on_tutorial = on_tutorial
        self._on_donate = on_donate
        self._on_show_again = on_show_again
        self._build()
        self._apply_theme()
        self.refresh_examples()
        self.refresh_tutorials()
        self._load_recent_from_settings()

    # ---------------- 构建 ----------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 20, 26, 18)
        root.setSpacing(14)

        # ---- 品牌头部 ----
        header = QHBoxLayout()
        header.setSpacing(16)
        header.addWidget(_load_logo(54))

        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.lbl_title = QLabel(tr("欢迎使用 " + APP_NAME))
        self.lbl_title.setObjectName("welcomeTitle")
        title_font = self.lbl_title.font()
        title_font.setPointSize(title_font.pointSize() + 9)
        title_font.setBold(True)
        self.lbl_title.setFont(title_font)
        titles.addWidget(self.lbl_title)

        self.lbl_sub = QLabel(tr(APP_TAGLINE) + "　·　" + tr("版本") + " " + __version__)
        self.lbl_sub.setObjectName("welcomeSub")
        sub_font = self.lbl_sub.font()
        sub_font.setPointSize(sub_font.pointSize() + 1)
        self.lbl_sub.setFont(sub_font)
        titles.addWidget(self.lbl_sub)
        header.addLayout(titles, 1)

        self.btn_new = QPushButton(tr("新建电路"))
        self.btn_new.setObjectName("primaryBtn")
        self.btn_open = QPushButton(tr("打开电路…"))
        self.btn_open.setObjectName("ghostBtn")
        for btn in (self.btn_new, self.btn_open):
            btn.setMinimumHeight(36)
            btn.setMinimumWidth(118)
            header.addWidget(btn)
        root.addLayout(header)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        root.addWidget(line)

        # ---- 三块卡片 ----
        cards = QHBoxLayout()
        cards.setSpacing(14)

        # 最近打开
        self.card_recent = QFrame()
        self.card_recent.setObjectName("card")
        recent_lay = QVBoxLayout(self.card_recent)
        recent_lay.setContentsMargins(14, 12, 14, 12)
        recent_lay.setSpacing(8)
        recent_lay.addWidget(self._card_title(tr("最近打开")))
        self._recent_stack = QStackedWidget()
        self._recent_empty = self._empty_state(
            tr("尚无最近文件"), tr("打开或新建电路后会显示在这里"))
        self.list_recent = QListWidget()
        self.list_recent.setObjectName("cardList")
        self.list_recent.setFrameShape(QFrame.NoFrame)
        self.list_recent.setAlternatingRowColors(False)
        self.list_recent.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_recent.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.list_recent.itemDoubleClicked.connect(self._recent_activated)
        self.list_recent.itemActivated.connect(self._recent_activated)
        self.list_recent.setCursor(Qt.PointingHandCursor)
        self._recent_stack.addWidget(self._recent_empty)
        self._recent_stack.addWidget(self.list_recent)
        recent_lay.addWidget(self._recent_stack, 1)
        cards.addWidget(self.card_recent, 3)

        # 示例电路
        self.card_examples = QFrame()
        self.card_examples.setObjectName("card")
        ex_lay = QVBoxLayout(self.card_examples)
        ex_lay.setContentsMargins(14, 12, 14, 12)
        ex_lay.setSpacing(8)
        self.lbl_examples_title = self._card_title(tr("示例电路"))
        ex_lay.addWidget(self.lbl_examples_title)
        self.list_examples = QListWidget()
        self.list_examples.setObjectName("cardList")
        self.list_examples.setFrameShape(QFrame.NoFrame)
        self.list_examples.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_examples.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.list_examples.itemClicked.connect(self._example_activated)
        self.list_examples.setCursor(Qt.PointingHandCursor)
        ex_lay.addWidget(self.list_examples, 1)
        cards.addWidget(self.card_examples, 4)

        # 教程
        self.card_tutorials = QFrame()
        self.card_tutorials.setObjectName("card")
        tut_lay = QVBoxLayout(self.card_tutorials)
        tut_lay.setContentsMargins(14, 12, 14, 12)
        tut_lay.setSpacing(8)
        self.lbl_tutorials_title = self._card_title(tr("教程"))
        tut_lay.addWidget(self.lbl_tutorials_title)
        self._tutorial_stack = QStackedWidget()
        self._tutorial_empty = self._empty_state(
            tr("教程库尚未就绪"), tr("升级到完整版本后会显示教程大纲"))
        self.list_tutorials = QListWidget()
        self.list_tutorials.setObjectName("cardList")
        self.list_tutorials.setFrameShape(QFrame.NoFrame)
        self.list_tutorials.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_tutorials.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.list_tutorials.itemClicked.connect(self._tutorial_activated)
        self.list_tutorials.setCursor(Qt.PointingHandCursor)
        self._tutorial_stack.addWidget(self._tutorial_empty)
        self._tutorial_stack.addWidget(self.list_tutorials)
        tut_lay.addWidget(self._tutorial_stack, 1)
        cards.addWidget(self.card_tutorials, 3)

        root.addLayout(cards, 1)

        # ---- 底部操作行 ----
        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        self.btn_donate = QPushButton(tr("打赏支持"))
        self.btn_donate.setObjectName("ghostBtn")
        self.btn_donate.setMinimumHeight(32)
        bottom.addWidget(self.btn_donate)

        self.lbl_feedback = QLabel(tr("反馈邮箱：") + "<a href=\"mailto:fly_space_why@163.com\">fly_space_why@163.com</a>")
        self.lbl_feedback.setObjectName("welcomeSub")
        self.lbl_feedback.setOpenExternalLinks(True)
        self.lbl_feedback.setTextInteractionFlags(Qt.TextBrowserInteraction)
        bottom.addWidget(self.lbl_feedback)
        bottom.addStretch(1)

        self.chk_no_show = QCheckBox(tr("不再显示欢迎页"))
        bottom.addWidget(self.chk_no_show)
        root.addLayout(bottom)

        # ---- 信号 ----
        self.btn_new.clicked.connect(lambda: self._call(self._on_new))
        self.btn_open.clicked.connect(lambda: self._call(self._on_open))
        self.btn_donate.clicked.connect(lambda: self._call(self._on_donate))
        self.chk_no_show.toggled.connect(self._no_show_toggled)

        if self._on_new is None:
            self.btn_new.setEnabled(False)
        if self._on_open is None:
            self.btn_open.setEnabled(False)
        if self._on_donate is None:
            self.btn_donate.setEnabled(False)

    @staticmethod
    def _empty_state(title: str, hint: str) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        layout.addStretch(1)
        lbl_title = QLabel(title)
        lbl_title.setObjectName("emptyTitle")
        lbl_title.setAlignment(Qt.AlignHCenter)
        lbl_title.setWordWrap(True)
        layout.addWidget(lbl_title)
        lbl_hint = QLabel(hint)
        lbl_hint.setObjectName("emptyHint")
        lbl_hint.setAlignment(Qt.AlignHCenter)
        lbl_hint.setWordWrap(True)
        layout.addWidget(lbl_hint)
        layout.addStretch(1)
        return holder

    @staticmethod
    def _card_title(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("cardTitle")
        return label

    # ---------------- 主题 ----------------
    def _apply_theme(self):
        palette = self.palette()
        window = palette.color(QPalette.Window)
        text = palette.color(QPalette.Text)
        mid = palette.color(QPalette.Mid)
        highlight = palette.color(QPalette.Highlight)
        hl_text = palette.color(QPalette.HighlightedText)
        light_theme = window.lightness() > 140
        if light_theme:
            card = QColor("#ffffff")
            border = _mix(mid, QColor(0, 0, 0), 0.18)
        else:
            card = _mix(window, QColor(255, 255, 255), 0.07)
            border = _mix(window, QColor(255, 255, 255), 0.18)
        muted = _mix(text, card, 0.42)
        hover = _mix(card, highlight, 0.14)
        hl_hover = _mix(highlight, text, 0.18)
        self.setStyleSheet("""
            QWidget#welcomeRoot { background: %(window)s; }
            QLabel#welcomeTitle { color: %(text)s; }
            QLabel#welcomeSub { color: %(muted)s; }
            QLabel#emptyHint { color: %(muted)s; }
            QFrame#card { background: %(base)s; border: 1px solid %(border)s;
                          border-radius: 10px; }
            QLabel#cardTitle { color: %(text)s; font-weight: 600; font-size: 11pt;
                               padding-bottom: 2px; }
            QLabel#rowName { color: %(text)s; font-weight: 600; }
            QLabel#rowDesc { color: %(muted)s; }
            QListWidget#cardList { background: transparent; border: none; outline: 0; }
            #cardRow { background: transparent; }
            QListWidget#cardList::item { border-radius: 6px; margin: 1px 0; }
            QListWidget#cardList::item:hover { background: %(hover)s; }
            QListWidget#cardList::item:selected { background: %(highlight)s;
                                                 color: %(hlt)s; }
            QLabel#emptyTitle { color: %(text)s; font-weight: 600; font-size: 10pt; }
            QListWidget#cardList QScrollBar:vertical { background: transparent;
                                                      width: 8px; margin: 2px; }
            QListWidget#cardList QScrollBar::handle:vertical {
                background: %(border)s; border-radius: 4px; min-height: 28px; }
            QListWidget#cardList QScrollBar::handle:vertical:hover {
                background: %(highlight)s; }
            QListWidget#cardList QScrollBar::add-line:vertical,
            QListWidget#cardList QScrollBar::sub-line:vertical { height: 0; }
            QListWidget#cardList QScrollBar::add-page:vertical,
            QListWidget#cardList QScrollBar::sub-page:vertical { background: none; }
            QPushButton#primaryBtn { background: %(highlight)s; color: %(hlt)s;
                                     border: none; border-radius: 6px;
                                     padding: 7px 18px; font-weight: 600; }
            QPushButton#primaryBtn:hover { background: %(hlhover)s; }
            QPushButton#primaryBtn:pressed { background: %(text)s; color: %(base)s; }
            QPushButton#ghostBtn { background: %(base)s; color: %(text)s;
                                   border: 1px solid %(border)s; border-radius: 6px;
                                   padding: 6px 16px; }
            QPushButton#ghostBtn:hover { background: %(hover)s; border-color: %(highlight)s; }
        """ % {
            "window": window.name(), "base": card.name(), "text": text.name(),
            "muted": muted.name(), "border": border.name(), "hover": hover.name(),
            "highlight": highlight.name(), "hlt": hl_text.name(),
            "hlhover": hl_hover.name(),
        })

    def showEvent(self, event):
        self._apply_theme()
        if self.list_examples.count() == 0:
            self.refresh_examples()
        if self.list_tutorials.count() == 0:
            self.refresh_tutorials()
        super().showEvent(event)

    def refresh_theme(self) -> None:
        """主题切换后由 MainWindow 调用；不改 QPalette，只重算 QSS 颜色。"""
        self._apply_theme()

    # ---------------- 回调工具 ----------------
    def _call(self, callback, *args):
        if callable(callback):
            callback(*args)

    def _no_show_toggled(self, checked):
        if callable(self._on_show_again):
            self._on_show_again(not checked)

    def _recent_activated(self, item):
        if item is None:
            return
        path = item.data(Qt.UserRole)
        if path:
            self._call(self._on_open_recent, str(path))

    def _example_activated(self, item):
        if item is None:
            return
        name = item.data(Qt.UserRole)
        if name:
            self._call(self._on_example, str(name))

    def _tutorial_activated(self, item):
        if item is None:
            return
        name = item.data(Qt.UserRole)
        if name:
            self._call(self._on_tutorial, str(name))

    # ---------------- 数据填充 ----------------
    def _load_recent_from_settings(self):
        if self.list_recent.count():
            return
        try:
            from .settings import get_settings
            files = [f for f in get_settings().recent_files if f]
        except Exception:
            files = []
        self.set_recent(files)

    def set_recent(self, paths) -> None:
        self.list_recent.clear()
        items = [str(p) for p in (paths or []) if str(p)][:MAX_RECENT_SHOWN]
        for path in items:
            name = path.replace("\\", "/").rsplit("/", 1)[-1] or path
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
            item.setSizeHint(QSize(0, 30))
            item.setFont(QFont(self.font().family(), self.font().pointSize()))
            self.list_recent.addItem(item)
        self._recent_stack.setCurrentWidget(
            self.list_recent if items else self._recent_empty)

    def refresh_examples(self) -> None:
        self.list_examples.clear()
        try:
            from .examples import EXAMPLES
            names = list(EXAMPLES.keys())
        except Exception:
            names = []
        for name in names:
            description = tr(EXAMPLE_DESCRIPTIONS.get(str(name), tr("点击加载并仿真")))
            row = _CardRow(str(name), description)
            item = QListWidgetItem()
            item.setData(Qt.UserRole, str(name))
            item.setToolTip(str(name) + "：" + description)
            item.setSizeHint(QSize(0, 38))
            self.list_examples.addItem(item)
            self.list_examples.setItemWidget(item, row)
        if hasattr(self, "lbl_examples_title"):
            self.lbl_examples_title.setText(
                tr("示例电路（{n}）").format(n=len(names)) if names
                else tr("示例电路"))
        self.card_examples.setToolTip("双击示例即可载入画布" if names else "示例库尚未就绪")

    def refresh_tutorials(self) -> None:
        self.list_tutorials.clear()
        try:
            from ..tutorial import get_tutorial, list_tutorials
            names = list(list_tutorials())
        except Exception:
            names = []
            get_tutorial = None
        for name in names:
            description = ""
            if get_tutorial is not None:
                try:
                    tutorial = get_tutorial(str(name))
                    description = getattr(tutorial, "description", "") or ""
                except Exception:
                    description = ""
            row = _CardRow(str(name), description or tr("点击查看教程大纲"))
            item = QListWidgetItem()
            item.setData(Qt.UserRole, str(name))
            item.setToolTip(str(name) + (("：" + description) if description else ""))
            item.setSizeHint(QSize(0, 42))
            self.list_tutorials.addItem(item)
            self.list_tutorials.setItemWidget(item, row)
        self._tutorial_stack.setCurrentWidget(
            self.list_tutorials if names else self._tutorial_empty)
        if hasattr(self, "lbl_tutorials_title"):
            self.lbl_tutorials_title.setText(
                tr("教程（{n}）").format(n=len(names)) if names else tr("教程"))

    def set_show_welcome(self, enabled: bool) -> None:
        self.chk_no_show.blockSignals(True)
        self.chk_no_show.setChecked(not bool(enabled))
        self.chk_no_show.blockSignals(False)
