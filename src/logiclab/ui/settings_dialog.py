"""设置对话框：外观 / 语言 / 画布 / 启动。

读写统一走 settings.py 的通用 value/set_value：
- ui/theme  ui/language  canvas/grid  canvas/snap  sim/clock_hz  ui/show_welcome
其中网格/吸附同时写 canvas/* 与旧键 ui/grid、ui/snap 保持兼容。
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ..i18n import DEFAULT_LANG, LANGS, language_from_settings, save_language, set_language, tr
from .settings import get_settings

KEY_THEME = "ui/theme"
KEY_GRID = "ui/grid"
KEY_GRID_ALIAS = "canvas/grid"
KEY_SNAP = "ui/snap"
KEY_SNAP_ALIAS = "canvas/snap"
KEY_CLOCK = "sim/clock_hz"
KEY_SHOW_WELCOME = "ui/show_welcome"

DEFAULT_THEME = "light"
DEFAULT_CLOCK = 5
MIN_CLOCK = 1
MAX_CLOCK = 50


def _as_bool(value, default=True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return default


def _write(settings, key, value) -> None:
    try:
        settings.set_value(key, value)
    except Exception:
        pass


def _read_bool(settings, keys, default=True) -> bool:
    for key in keys:
        try:
            if settings.contains(key):
                return _as_bool(settings.value(key), default)
        except Exception:
            continue
    return default


def get_grid(settings) -> bool:
    return _read_bool(settings, (KEY_GRID, KEY_GRID_ALIAS), True)


def set_grid(settings, enabled: bool) -> None:
    _write(settings, KEY_GRID, bool(enabled))
    _write(settings, KEY_GRID_ALIAS, bool(enabled))


def get_snap(settings) -> bool:
    return _read_bool(settings, (KEY_SNAP, KEY_SNAP_ALIAS), True)


def set_snap(settings, enabled: bool) -> None:
    _write(settings, KEY_SNAP, bool(enabled))
    _write(settings, KEY_SNAP_ALIAS, bool(enabled))


def get_clock(settings) -> int:
    try:
        value = int(settings.value(KEY_CLOCK, DEFAULT_CLOCK))
    except Exception:
        value = DEFAULT_CLOCK
    return max(MIN_CLOCK, min(MAX_CLOCK, value))


def set_clock(settings, hz: int) -> None:
    _write(settings, KEY_CLOCK, max(MIN_CLOCK, min(MAX_CLOCK, int(hz))))


def get_show_welcome(settings) -> bool:
    return _read_bool(settings, (KEY_SHOW_WELCOME,), True)


def set_show_welcome(settings, enabled: bool) -> None:
    _write(settings, KEY_SHOW_WELCOME, bool(enabled))


def get_theme(settings) -> str:
    try:
        return "dark" if str(settings.value(KEY_THEME, DEFAULT_THEME)).lower() == "dark" else "light"
    except Exception:
        return DEFAULT_THEME


class SettingsDialog(QDialog):
    """设置入口；确定立即生效并落盘，取消全部回滚。"""

    def __init__(self, parent=None, settings=None):
        super().__init__(parent)
        self.settings = settings if settings is not None else get_settings()
        self._initial_language = language_from_settings(self.settings)
        self._build()
        self._load()
        self._retranslate()

    # ---------------- 构建 ----------------
    def _build(self):
        self.setMinimumWidth(480)
        root = QVBoxLayout(self)
        root.setSpacing(10)

        self.box_appearance = QGroupBox()
        appearance = QFormLayout(self.box_appearance)
        self.lbl_theme = QLabel()
        self.cmb_theme = QComboBox()
        self.cmb_theme.addItem("", "light")
        self.cmb_theme.addItem("", "dark")
        appearance.addRow(self.lbl_theme, self.cmb_theme)
        root.addWidget(self.box_appearance)

        self.box_language = QGroupBox()
        language = QFormLayout(self.box_language)
        self.lbl_language = QLabel()
        self.cmb_language = QComboBox()
        for code, name in LANGS.items():
            self.cmb_language.addItem(name, code)
        language.addRow(self.lbl_language, self.cmb_language)
        self.lbl_lang_note = QLabel()
        self.lbl_lang_note.setWordWrap(True)
        language.addRow(self.lbl_lang_note)
        self.lbl_lang_note2 = QLabel()
        self.lbl_lang_note2.setWordWrap(True)
        language.addRow(self.lbl_lang_note2)
        root.addWidget(self.box_language)

        self.box_canvas = QGroupBox()
        canvas = QFormLayout(self.box_canvas)
        self.chk_grid = QCheckBox()
        self.chk_snap = QCheckBox()
        canvas.addRow(self.chk_grid)
        canvas.addRow(self.chk_snap)
        self.lbl_clock = QLabel()
        self.spin_clock = QSpinBox()
        self.spin_clock.setRange(MIN_CLOCK, MAX_CLOCK)
        canvas.addRow(self.lbl_clock, self.spin_clock)
        root.addWidget(self.box_canvas)

        self.box_startup = QGroupBox()
        startup = QFormLayout(self.box_startup)
        self.chk_welcome = QCheckBox()
        startup.addRow(self.chk_welcome)
        root.addWidget(self.box_startup)

        buttons = QHBoxLayout()
        self.btn_defaults = QPushButton()
        self.btn_cancel = QPushButton()
        self.btn_ok = QPushButton()
        self.btn_ok.setDefault(True)
        buttons.addWidget(self.btn_defaults)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_cancel)
        buttons.addWidget(self.btn_ok)
        root.addLayout(buttons)

        self.cmb_language.currentIndexChanged.connect(self._preview_language)
        self.btn_defaults.clicked.connect(self._restore_defaults)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok.clicked.connect(self._accept)

    # ---------------- 载入 / 文字 ----------------
    def _load(self):
        theme = get_theme(self.settings)
        self.cmb_theme.setCurrentIndex(1 if theme == "dark" else 0)
        index = self.cmb_language.findData(self._initial_language)
        self.cmb_language.blockSignals(True)
        self.cmb_language.setCurrentIndex(index if index >= 0 else 0)
        self.cmb_language.blockSignals(False)
        self.chk_grid.setChecked(get_grid(self.settings))
        self.chk_snap.setChecked(get_snap(self.settings))
        self.spin_clock.setValue(get_clock(self.settings))
        self.chk_welcome.setChecked(get_show_welcome(self.settings))

    def _retranslate(self):
        self.setWindowTitle(tr("设置"))
        self.box_appearance.setTitle(tr("外观"))
        self.lbl_theme.setText(tr("主题"))
        self.cmb_theme.setItemText(0, tr("浅色"))
        self.cmb_theme.setItemText(1, tr("深色"))
        self.box_language.setTitle(tr("语言"))
        self.lbl_language.setText(tr("界面语言"))
        self.lbl_lang_note.setText(tr("切换语言后菜单立即更新，无需重启。"))
        self.lbl_lang_note2.setText(tr("示例名称与画布上的元件标签保留中文。"))
        self.box_canvas.setTitle(tr("画布"))
        self.chk_grid.setText(tr("显示网格"))
        self.chk_snap.setText(tr("吸附网格"))
        self.lbl_clock.setText(tr("时钟频率"))
        self.spin_clock.setSuffix(" " + tr("Hz"))
        self.box_startup.setTitle(tr("启动"))
        self.chk_welcome.setText(tr("显示欢迎页"))
        self.btn_defaults.setText(tr("恢复默认"))
        self.btn_cancel.setText(tr("取消"))
        self.btn_ok.setText(tr("确定"))

    # ---------------- 交互 ----------------
    def _preview_language(self, _index=None):
        code = self.cmb_language.currentData() or DEFAULT_LANG
        set_language(code)
        self._retranslate()

    def _restore_defaults(self):
        self.cmb_theme.setCurrentIndex(0)
        index = self.cmb_language.findData(DEFAULT_LANG)
        if index >= 0:
            self.cmb_language.setCurrentIndex(index)
        self.chk_grid.setChecked(True)
        self.chk_snap.setChecked(True)
        self.spin_clock.setValue(DEFAULT_CLOCK)
        self.chk_welcome.setChecked(True)
        set_language(DEFAULT_LANG)
        self._retranslate()

    def _accept(self):
        theme = self.cmb_theme.currentData() or DEFAULT_THEME
        _write(self.settings, KEY_THEME, "dark" if theme == "dark" else "light")
        save_language(self.settings, self.cmb_language.currentData() or DEFAULT_LANG)
        set_grid(self.settings, self.chk_grid.isChecked())
        set_snap(self.settings, self.chk_snap.isChecked())
        set_clock(self.settings, self.spin_clock.value())
        set_show_welcome(self.settings, self.chk_welcome.isChecked())
        try:
            self.settings.sync()
        except Exception:
            pass
        try:
            from .items import set_theme
            from .theme import apply_app_theme
            set_theme(theme)
            apply_app_theme(theme)
        except Exception:
            pass
        self.accept()

    def reject(self):
        set_language(self._initial_language)
        super().reject()

    def values(self) -> dict:
        return {
            "theme": self.cmb_theme.currentData() or DEFAULT_THEME,
            "language": self.cmb_language.currentData() or DEFAULT_LANG,
            "grid": self.chk_grid.isChecked(),
            "snap": self.chk_snap.isChecked(),
            "clock_hz": self.spin_clock.value(),
            "show_welcome": self.chk_welcome.isChecked(),
        }
