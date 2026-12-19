"""生成 README 用真实截图，并做「全菜单非阻塞冒烟」自检。

用法：
  $env:PYTHONPATH='src'; $env:QT_QPA_PLATFORM='offscreen'
  python tools/shots.py            # 出图到 assets/screenshots/
  python tools/shots.py --smoke    # 遍历全部菜单动作（patch 对话框）只做冒烟
"""
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
# 注意：不要强制 offscreen，否则 Qt 找不到字体，中文全是方框。

from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox  # noqa: E402

SHOT_DIR = ROOT / "assets" / "screenshots"
SHOT_DIR.mkdir(parents=True, exist_ok=True)

# 阻止一切阻塞式交互
QDialog.exec = lambda self: 0
QDialog.show = lambda self: None
QMessageBox.information = staticmethod(lambda *a, **k: 0)
QMessageBox.warning = staticmethod(lambda *a, **k: 0)
QMessageBox.critical = staticmethod(lambda *a, **k: 0)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))


def make_window(theme="light"):
    from logiclab.ui.main_window import MainWindow
    from logiclab.ui.theme import apply_app_theme
    apply_app_theme(theme)
    w = MainWindow()
    w.resize(1440, 900)
    return w


def load_example(w, name):
    fn = getattr(w, "_load_example", None)
    if fn is None:
        return False
    try:
        fn(name)
        return True
    except Exception:
        return False


def grab(w, name):
    app = QApplication.instance()
    w.show()
    app.processEvents()
    for _ in range(3):
        app.processEvents()
    pix = w.grab()
    path = SHOT_DIR / name
    pix.save(str(path), "PNG")
    print("shot", path.name, pix.width(), "x", pix.height())




def capture_dialog(w, builder, name, size=(900, 640)):
    """构造一个对话框并截图（不进入 exec 事件循环）。"""
    app = QApplication.instance()
    dlg = builder(w)
    dlg.resize(*size)
    dlg.show()
    app.processEvents()
    pix = dlg.grab()
    pix.save(str(SHOT_DIR / name), "PNG")
    dlg.hide()
    print("shot", name, pix.width(), "x", pix.height())


def smoke():
    app = QApplication(sys.argv)
    problems = []
    hook_problems = []

    def _hook(tp, value, tb):
        hook_problems.append(f"{tp.__name__}: {value}")

    old_hook = sys.excepthook
    sys.excepthook = _hook
    try:
        w = make_window()
    finally:
        sys.excepthook = old_hook
    sys.excepthook = _hook
    n = 0
    for menu_action in list(w.menuBar().actions()):
        menu = menu_action.menu()
        if menu is None:
            continue
        for act in menu.actions():
            if act.isSeparator() or act.menu() is not None:
                continue
            n += 1
            try:
                act.trigger()
                app.processEvents()
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{menu_action.text()}/{act.text()}: {type(exc).__name__}: {exc}")
    sys.excepthook = old_hook
    allp = problems + hook_problems
    print(f"triggered {n} actions, problems: {len(allp)}")
    for p in allp:
        print("  !", p)
    return 1 if allp else 0


def screenshots():
    app = QApplication(sys.argv)
    # 1) 浅色：全加器
    w = make_window("light")
    load_example(w, "全加器")
    grab(w, "screenshot-light.png")
    # 2) 深色：4 位计数器
    w2 = make_window("dark")
    load_example(w2, "4 位计数器")
    grab(w2, "screenshot-dark.png")
    # 3) 浅色：七段译码
    w3 = make_window("light")
    load_example(w3, "七段译码")
    grab(w3, "screenshot-example.png")
    # 4) 波形窗口
    try:
        from logiclab.ui.waveform import WaveformDialog
        w4 = make_window("light")
        load_example(w4, "4 位计数器")
        dlg = WaveformDialog(w4)
        dlg.resize(760, 420)
        dlg.show()
        app.processEvents()
        pix = dlg.grab()
        pix.save(str(SHOT_DIR / "screenshot-waveform.png"), "PNG")
        print("shot screenshot-waveform.png", pix.width(), "x", pix.height())
    except Exception:
        traceback.print_exc()
    # 5) 关于对话框（含打赏码入口）
    try:
        from PySide6.QtWidgets import QDialog as _QD

        from logiclab.ui import about as about_mod
        app_ = QApplication.instance()

        def _grab_about():
            dlg = app_.activeModalWidget() or app_.activeWindow()
            app_.processEvents()
            dlg.resize(700, 560)
            app_.processEvents()
            dlg.grab().save(str(SHOT_DIR / "screenshot-about.png"), "PNG")
            print("shot screenshot-about.png")
            return 0

        _QD.exec = lambda self: _grab_about()
        try:
            about_mod.show_about(w3)
        finally:
            _QD.exec = lambda self: 0
    except Exception:
        traceback.print_exc()
    # 6) 欢迎页
    try:
        from logiclab.ui.welcome import WelcomePage
        page = WelcomePage(w3, on_new=lambda: None, on_open=lambda: None,
                           on_open_recent=lambda p: None, on_example=lambda n: None,
                           on_tutorial=lambda n: None, on_donate=lambda: None,
                           on_show_again=lambda v: None)
        page.resize(980, 620)
        page.show()
        app.processEvents()
        page.grab().save(str(SHOT_DIR / "screenshot-welcome.png"), "PNG")
        print("shot screenshot-welcome.png")
    except Exception:
        traceback.print_exc()
    # 7) 真值表 / 一键验证闭环对话框
    try:
        from logiclab.ui.truth_table import TruthTableDialog
        w5 = make_window("light")
        load_example(w5, "全加器")
        capture_dialog(w5, lambda p: TruthTableDialog(p, p.canvas), "screenshot-truth-table.png", (1000, 680))
    except Exception:
        traceback.print_exc()
    return 0


if __name__ == "__main__":
    if "--smoke" in sys.argv:
        raise SystemExit(smoke())
    raise SystemExit(screenshots())
