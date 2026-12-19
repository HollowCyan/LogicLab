"""LogicLab 应用入口：命令行分流、Qt 初始化、全局异常处理。

约定：
- 含 --version/--selftest/--check/--report/--smoke 时**绝不创建 QApplication**；
- logiclab.cli 尚未交付时回退到内置实现（版本 / 自检），其余标志返回退出码 2；
- 未捕获异常写入 %APPDATA%/LogicLab/logs/logiclab.log 并尽量弹友好错误框。
"""
from __future__ import annotations

import ctypes
import datetime
import sys
import traceback

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from .ui.settings import get_settings, logs_dir
from .version import APP_NAME, __version__, asset_path, version_string

CLI_FLAGS = ("--version", "--selftest", "--check", "--report", "--smoke")
APP_USER_MODEL_ID = "LogicLab.LogicLab." + __version__


def _flag_of(argv):
    """返回命中的 CLI 标志（去掉 =value 部分），没有则返回空串。"""
    for arg in argv:
        head = str(arg).split("=", 1)[0]
        if head in CLI_FLAGS:
            return head
    return ""


def _fallback_cli(argv) -> int:
    """logiclab.cli 缺失时的最小实现：版本 / 自检，绝不开 GUI。"""
    flag = _flag_of(argv)
    if flag == "--version":
        print(version_string())
        return 0
    if flag == "--selftest":
        try:
            from .selfcheck import run_selftest
            ok, text = run_selftest(include_examples=True)
        except Exception as exc:  # pragma: no cover - 兜底
            print("自检无法运行：" + repr(exc), file=sys.stderr)
            return 1
        print(text)
        print("自检结果：" + ("通过" if ok else "失败"))
        return 0 if ok else 1
    print(flag + " 需要 logiclab.cli 模块（尚未就绪）。", file=sys.stderr)
    return 2


def _dispatch_cli(argv):
    """命中 CLI 标志时返回退出码，否则返回 None（继续启动 GUI）。"""
    if not _flag_of(argv):
        return None
    try:
        from .cli import main as cli_main
    except ImportError:
        return _fallback_cli(argv)
    try:
        return int(cli_main(argv) or 0)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return int(code) if isinstance(code, int) else 2


def _install_excepthook():
    state = {"busy": False}
    log_file = None
    try:
        directory = logs_dir()
        directory.mkdir(parents=True, exist_ok=True)
        log_file = directory / "logiclab.log"
    except OSError:
        log_file = None

    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if log_file is not None:
            try:
                with open(log_file, "a", encoding="utf-8") as handle:
                    handle.write(f"\n[{stamp}] {APP_NAME} {__version__}\n{text}\n")
            except OSError:
                pass
        if state["busy"]:
            sys.__excepthook__(exc_type, exc, tb)
            return
        if QApplication.instance() is None:
            print(text, file=sys.stderr)
            return
        state["busy"] = True
        try:
            where = f"\n\n详细日志：{log_file}" if log_file else ""
            QMessageBox.critical(
                None, "LogicLab 发生错误",
                f"程序遇到未处理的错误，已记录日志。\n\n"
                f"{exc_type.__name__}: {exc}{where}")
        finally:
            state["busy"] = False

    sys.excepthook = hook


def _setup_windows_app_id():
    """让任务栏使用独立图标/分组（Windows 专用）。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            ctypes.c_wchar_p(APP_USER_MODEL_ID))
    except Exception:
        pass


def _app_icon():
    for name in ("logiclab.ico", "logiclab.png"):
        path = asset_path(name)
        if path is None:
            continue
        icon = QIcon(str(path))
        if not icon.isNull():
            return icon
    return QIcon()


def _initial_file(argv):
    for arg in argv[1:]:
        text = str(arg)
        if not text.startswith("-") and text.lower().endswith(".logiclab"):
            return text
    return None


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    _install_excepthook()

    code = _dispatch_cli(argv[1:])
    if code is not None:
        raise SystemExit(code)

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    _setup_windows_app_id()

    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    try:
        from .i18n import language_from_settings, set_language
        set_language(language_from_settings(get_settings()))
    except Exception:
        pass
    icon = _app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    settings = get_settings()
    try:
        from .ui.items import set_theme
        set_theme(settings.theme)
    except Exception:
        pass
    try:
        from .ui.theme import apply_app_theme
        apply_app_theme(settings.theme)
    except Exception:
        pass

    from .ui.main_window import MainWindow
    window = MainWindow(initial_file=_initial_file(argv))
    window.show()
    return app.exec()
