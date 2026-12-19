"""应用设置：QSettings 封装。

所有持久化键集中在本模块：
- ``ui/theme``        : 主题（light / dark）
- ``ui/grid``         : 显示网格
- ``ui/snap``         : 吸附网格
- ``sim/clock_hz``    : 仿真时钟频率（Hz）
- ``files/recent``    : 最近打开文件（最多 10 个）
- ``window/geometry`` : 窗口几何
- ``window/state``    : 窗口停靠/工具栏状态

数据目录默认为 ``%APPDATA%/LogicLab``；设置 ``LOGICLAB_HOME`` 环境变量可覆盖。
测试可传 ``Settings(ini_path=...)`` 使用临时 ini 文件。
"""
from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QSettings

ORG_NAME = "LogicLab"
APP_NAME = "LogicLab"

KEY_THEME = "ui/theme"
KEY_GRID = "ui/grid"
KEY_SNAP = "ui/snap"
KEY_CLOCK_HZ = "sim/clock_hz"
KEY_RECENT = "files/recent"
KEY_GEOMETRY = "window/geometry"
KEY_STATE = "window/state"

MAX_RECENT = 10

DEFAULT_THEME = "light"
DEFAULT_CLOCK_HZ = 5
CLOCK_CHOICES = (1, 2, 5, 10)


def data_dir() -> Path:
    """返回 LogicLab 用户数据目录。"""
    env = os.environ.get("LOGICLAB_HOME")
    if env:
        return Path(env).expanduser()
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / APP_NAME
    return Path.home() / ".logiclab"


def recovery_dir() -> Path:
    return data_dir() / "recovery"


def logs_dir() -> Path:
    return data_dir() / "logs"


def default_ini_path() -> Path:
    return data_dir() / "logiclab.ini"


class Settings:
    """QSettings 的轻量封装，集中管理键名与默认值。"""

    def __init__(self, ini_path: str | Path | None = None):
        self.path = Path(ini_path) if ini_path is not None else default_ini_path()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self._qs = QSettings(str(self.path), QSettings.IniFormat)
        # 便于其它代码/测试识别来源（不参与持久化逻辑）
        self.org = ORG_NAME
        self.app = APP_NAME

    # ---- 通用读写 ----
    def value(self, key: str, default: Any = None) -> Any:
        return self._qs.value(key, default)

    def set_value(self, key: str, value: Any) -> None:
        self._qs.setValue(key, value)

    def remove(self, key: str) -> None:
        self._qs.remove(key)

    def contains(self, key: str) -> bool:
        return self._qs.contains(key)

    def sync(self) -> None:
        self._qs.sync()

    def clear(self) -> None:
        self._qs.clear()
        self._qs.sync()

    # ---- 主题 ----
    @property
    def theme(self) -> str:
        name = self.value(KEY_THEME, DEFAULT_THEME)
        return "dark" if str(name).lower() == "dark" else "light"

    @theme.setter
    def theme(self, name: str) -> None:
        self.set_value(KEY_THEME, "dark" if name == "dark" else "light")
        self.sync()

    # ---- 网格 ----
    @property
    def grid(self) -> bool:
        return _as_bool(self.value(KEY_GRID, True), True)

    @grid.setter
    def grid(self, enabled: bool) -> None:
        self.set_value(KEY_GRID, bool(enabled))
        self.sync()

    @property
    def snap(self) -> bool:
        return _as_bool(self.value(KEY_SNAP, True), True)

    @snap.setter
    def snap(self, enabled: bool) -> None:
        self.set_value(KEY_SNAP, bool(enabled))
        self.sync()

    # ---- 时钟频率 ----
    @property
    def clock_hz(self) -> int:
        try:
            hz = int(self.value(KEY_CLOCK_HZ, DEFAULT_CLOCK_HZ))
        except (TypeError, ValueError):
            hz = DEFAULT_CLOCK_HZ
        return hz if hz > 0 else DEFAULT_CLOCK_HZ

    @clock_hz.setter
    def clock_hz(self, hz: int) -> None:
        try:
            hz = int(hz)
        except (TypeError, ValueError):
            hz = DEFAULT_CLOCK_HZ
        self.set_value(KEY_CLOCK_HZ, hz if hz > 0 else DEFAULT_CLOCK_HZ)
        self.sync()

    # ---- 最近文件 ----
    @property
    def recent_files(self) -> list[str]:
        raw = self.value(KEY_RECENT, [])
        return _as_str_list(raw)[:MAX_RECENT]

    @recent_files.setter
    def recent_files(self, files: Iterable[str]) -> None:
        self.set_value(KEY_RECENT, _as_str_list(files)[:MAX_RECENT])
        self.sync()

    def add_recent(self, path: str) -> None:
        files = [f for f in self.recent_files if f != path]
        files.insert(0, str(path))
        self.recent_files = files

    def remove_recent(self, path: str) -> None:
        self.recent_files = [f for f in self.recent_files if f != path]

    # ---- 窗口几何/状态 ----
    @property
    def geometry(self) -> QByteArray:
        raw = self.value(KEY_GEOMETRY)
        return raw if isinstance(raw, QByteArray) else QByteArray()

    @geometry.setter
    def geometry(self, data: QByteArray) -> None:
        self.set_value(KEY_GEOMETRY, data)

    @property
    def window_state(self) -> QByteArray:
        raw = self.value(KEY_STATE)
        return raw if isinstance(raw, QByteArray) else QByteArray()

    @window_state.setter
    def window_state(self, data: QByteArray) -> None:
        self.set_value(KEY_STATE, data)


def _as_bool(value: Any, default: bool = False) -> bool:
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


def _as_str_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        return [str(x) for x in raw if str(x)]
    text = str(raw)
    if not text:
        return []
    return [part for part in text.split(",") if part]


def get_settings() -> Settings:
    """返回默认 Settings 实例（每次新建，避免跨测试污染）。"""
    return Settings()
