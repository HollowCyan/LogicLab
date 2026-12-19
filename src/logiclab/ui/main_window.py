import os

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QFont, QKeySequence, QUndoStack
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSpinBox,
    QStackedWidget,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ..i18n import language_from_settings, set_language, tr
from ..version import APP_NAME, HOMEPAGE, __version__
from . import analysis, examples, project
from .about import show_about, show_donate
from .canvas import Canvas
from .commands import (
    AddGateCommand,
    ChangeValueCommand,
    DeleteSelectionCommand,
    SetInputCountCommand,
)
from .help_dialogs import show_diagnostics, show_feedback, show_shortcuts
from .items import (
    G_AND,
    G_BUF,
    G_C0,
    G_C1,
    G_CLOCK,
    G_DFF,
    G_IN,
    G_JK,
    G_MUX,
    G_NAND,
    G_NOR,
    G_NOT,
    G_OR,
    G_OUT,
    G_PROBE,
    G_SEG7,
    G_SR,
    G_TRI,
    G_XNOR,
    G_XOR,
    GATE_LABELS,
    VARIADIC,
    GateItem,
    set_theme,
)
from .settings import KEY_GEOMETRY, KEY_STATE, get_settings
from .settings_dialog import (
    SettingsDialog,
    get_clock,
    get_grid,
    get_show_welcome,
    get_snap,
    set_grid,
    set_show_welcome,
    set_snap,
)
from .sim_bridge import SIG_TEXT, SimBridge, SimulationSession
from .theme import apply_app_theme
from .waveform import WaveformDialog
from .welcome import WelcomePage

DEFAULT_GEOMETRY = (1280, 800)


# 元件栏分组
PALETTE_GROUPS = [
    ("输入/输出", [G_IN, G_OUT, G_PROBE, G_BUF]),
    ("逻辑门", [G_AND, G_OR, G_NOT, G_NAND, G_NOR, G_XOR, G_XNOR]),
    ("常量/时序", [G_C0, G_C1, G_DFF, G_CLOCK, G_SR, G_JK]),
    ("功能块", [G_TRI, G_MUX, G_SEG7]),
]

HINT = ("双击左侧元件放置；拖动输出引脚到输入引脚连线；"
        "双击输入切换 0/1；Delete 删除；Ctrl+滚轮 缩放；"
        "Ctrl+Z/Y 撤销重做；Ctrl+C/V 复制粘贴。")


class MainWindow(QMainWindow):
    def __init__(self, initial_file=None, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.settings = get_settings()
        self._load_language()
        self._i18n_actions = []
        self._i18n_menus = []
        self._sel_count = 0
        self._zoom_pct = 100.0
        self.current_file = None
        self._clipboard = []
        self._clipboard_wires = []
        self._running = False
        self._welcome_ready = False
        self._restore_window_state()

        # 撤销栈
        self.undo_stack = QUndoStack(self)

        # ---- 画布 ----
        self.canvas = Canvas()
        self.canvas.wire_created.connect(self._on_wire_created)
        self.canvas.status_changed.connect(self._on_status)
        self.canvas.mouse_moved.connect(self._on_mouse)
        self.canvas.zoom_changed.connect(self._on_zoom)
        self.canvas.selection_changed.connect(self._on_selection)
        self.canvas.scene_modified.connect(self._update_stats)
        self.canvas.context_menu_requested.connect(self._on_context_menu)

        # ---- 左侧元件栏（分组）----
        self.palette = QListWidget()
        self.palette.setFixedWidth(160)
        for group_name, gts in PALETTE_GROUPS:
            header = QListWidgetItem(f"— {group_name} —")
            header.setFlags(Qt.NoItemFlags)
            self.palette.addItem(header)
            for gt in gts:
                item = QListWidgetItem("  " + GATE_LABELS.get(gt, "?"))
                item.setData(Qt.UserRole, gt)
                self.palette.addItem(item)
        self.palette.itemDoubleClicked.connect(self._add_gate)

        # ---- 布局（编辑器与欢迎页互斥展示）----
        self.editor = QWidget()
        layout = QHBoxLayout(self.editor)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.palette)
        layout.addWidget(self.canvas)

        self.welcome = self._make_welcome_page()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.editor)
        self.stack.addWidget(self.welcome)
        self.stack.setCurrentWidget(self.editor)
        self.setCentralWidget(self.stack)

        # ---- 菜单 ----
        self._build_menus()

        # ---- 工具栏 ----
        self._build_toolbar()

        # ---- 状态栏 ----
        self._build_statusbar()

        # ---- 属性面板（右侧 dock）----
        self._build_property_dock()

        # ---- 仿真内核 ----
        self.session = None
        try:
            self.sim = SimBridge()
            self.session = SimulationSession(self.sim)
            self.canvas.set_sim_callback(self._resim)
        except OSError as e:
            self.sim = None
            QMessageBox.warning(self, tr("加载内核失败"),
                                f"无法加载 logiclab_core.dll：\n{e}")

        # ---- 连续时钟定时器 ----
        self.clock_timer = QTimer(self)
        self.clock_timer.setInterval(300)
        self.clock_timer.timeout.connect(self._clock_step)
        self._apply_clock_hz(self.settings.clock_hz)

        # ---- 波形记录 ----
        self.waveform_dialog = WaveformDialog(self)
        self.wave_tracks = {}
        self.wave_history = []

        self._update_title()
        self._update_stats()
        self.canvas.selection_changed.connect(self._refresh_property_panel)

        # ---- 网格 / 吸附初始状态 + 最近文件 + 欢迎页 ----
        self.canvas.set_grid_visible(get_grid(self.settings))
        self.canvas.set_snap_to_grid(get_snap(self.settings))
        self._sync_view_actions()
        self._rebuild_recent_menu()
        self.welcome.refresh_examples()
        self.welcome.refresh_tutorials()
        self.welcome.set_recent(self._recent_files())
        QTimer.singleShot(250, self._maybe_show_welcome)
        if initial_file:
            QTimer.singleShot(0, lambda: self.open_path(initial_file))

    # ============ 构建 UI ============
    def _build_menus(self):
        mb = self.menuBar()

        m_file = self._add_menu(mb, "文件")
        self._add_action(m_file, "新建", self._new_project, QKeySequence.New)
        self._add_action(m_file, "打开...", self._open_project, QKeySequence.Open)
        self.menu_recent = self._add_menu(m_file, "最近文件")
        m_file.addSeparator()
        self._add_action(m_file, "保存", self._save_project, QKeySequence.Save)
        self._add_action(m_file, "另存为...", self._save_project_as, QKeySequence.SaveAs)
        m_file.addSeparator()
        self._add_action(m_file, "退出", self.close)

        m_edit = self._add_menu(mb, "编辑")
        undo_act = self.undo_stack.createUndoAction(self, "撤销")
        undo_act.setShortcut(QKeySequence.Undo)
        redo_act = self.undo_stack.createRedoAction(self, "重做")
        redo_act.setShortcut(QKeySequence.Redo)
        m_edit.addAction(undo_act)
        m_edit.addAction(redo_act)
        m_edit.addSeparator()
        self._add_action(m_edit, "复制", self._copy, QKeySequence.Copy)
        self._add_action(m_edit, "粘贴", self._paste, QKeySequence.Paste)
        self._add_action(m_edit, "再制", self._duplicate, "Ctrl+D")
        self._add_action(m_edit, "全选", self._select_all, QKeySequence.SelectAll)
        m_edit.addSeparator()
        self._add_action(m_edit, "删除选中", self._delete_selected, QKeySequence.Delete)

        m_view = self._add_menu(mb, "视图")
        self._add_action(m_view, "适应窗口", self._fit_view, "Ctrl+Shift+F")
        self._add_action(m_view, "复位缩放", self._reset_zoom, "Ctrl+0")
        m_view.addSeparator()
        self.act_grid = self._add_action(m_view, "显示网格", self._toggle_grid, "Ctrl+G")
        self.act_grid.setCheckable(True)
        self.act_snap = self._add_action(m_view, "吸附网格", self._toggle_snap, "Ctrl+Shift+G")
        self.act_snap.setCheckable(True)
        m_view.addSeparator()
        self._add_action(m_view, "浅色主题", lambda: self._set_theme("light"))
        self._add_action(m_view, "深色主题", lambda: self._set_theme("dark"))
        m_view.addSeparator()
        self._add_action(m_view, "恢复窗口几何", self._reset_window_geometry)
        self._add_action(m_view, "设置...", self._open_settings, "Ctrl+,")

        m_sim = self._add_menu(mb, "仿真")
        self._add_action(m_sim, "运行一次", lambda: self._simulate(1), "F5")
        self._add_action(m_sim, "走一拍", lambda: self._simulate(1, tick=True), "F6")
        self._add_action(m_sim, "开始/暂停时钟", self._toggle_clock, "F7")
        self._add_action(m_sim, "复位", self._reset_sim)

        m_tools = self._add_menu(mb, "工具")
        self._add_action(m_tools, "波形查看器", self._show_waveform)
        self._add_action(m_tools, "清空波形记录", self._clear_wave)
        m_tools.addSeparator()
        self._add_action(m_tools, "真值表 / 逻辑表达式...", self._show_truth_table)
        self._add_action(m_tools, "导出 VCD 波形", self._export_vcd)
        self._add_action(m_tools, "时序分析报告", self._show_timing)
        self._add_action(m_tools, "电路复杂度分析", self._analyze_circuit)
        m_tools.addSeparator()
        self._add_action(m_tools, "一键验证闭环（规格→证明）...", self._run_pipeline)

        # 假功能「导出 FPGA 约束」已整项删除（连同 fpga_export import）。
        m_verify = self._add_menu(mb, "验证")
        self._add_action(m_verify, "等价性检查...", self._check_equivalence)
        self._add_action(m_verify, "导出 Verilog", self._export_verilog)

        m_teach = self._add_menu(mb, "教学")
        try:
            from ..tutorial import list_tutorials
            tutorial_names = list(list_tutorials())
        except Exception:
            tutorial_names = []
        if tutorial_names:
            for name in tutorial_names:
                self._add_action(m_teach, name,
                                 lambda checked=False, n=name: self._load_tutorial(n))
        else:
            self._add_action(m_teach, "教程库尚未就绪", lambda: None).setEnabled(False)

        m_ex = self._add_menu(mb, "示例")
        self._build_example_menu(m_ex)

        m_help = self._add_menu(mb, "帮助")
        self._add_action(m_help, "欢迎页", self._show_welcome)
        self._add_action(m_help, "快捷键", self._show_shortcuts, "F1")
        self._add_action(m_help, "示例自检", self._run_example_selfcheck)
        self._add_action(m_help, "诊断信息", self._show_diagnostics)
        self._add_action(m_help, tr("检查更新"), self._check_updates)
        m_help.addSeparator()
        self._add_action(m_help, "关于 LogicLab", self._show_about_dialog)
        self._add_action(m_help, "打赏支持", lambda: show_donate(self))
        self._add_action(m_help, "反馈邮件", self._show_feedback)

    def _add_action(self, menu, text, slot, shortcut=None):
        act = QAction(tr(text), self)
        if not hasattr(self, "_i18n_actions"):
            self._i18n_actions = []
        self._i18n_actions.append((act, text))
        if shortcut:
            act.setShortcut(shortcut)
        act.triggered.connect(slot)
        menu.addAction(act)
        return act

    def _add_menu(self, menubar, text):
        menu = menubar.addMenu(tr(text))
        if not hasattr(self, "_i18n_menus"):
            self._i18n_menus = []
        self._i18n_menus.append((menu, text))
        return menu

    def _build_toolbar(self):
        tb = QToolBar(tr("主工具栏"))
        self._i18n_toolbar = tb
        tb.setObjectName("mainToolBar")
        tb.setMovable(False)
        self._tb_action(tb, "▶ 运行", lambda: self._simulate(1))
        self._tb_action(tb, "⏭ 一拍", lambda: self._simulate(1, tick=True))
        self.act_clock = QAction(tr("⏱ 时钟"), self)
        self._i18n_actions.append((self.act_clock, "⏱ 时钟"))
        self.act_clock.setCheckable(True)
        self.act_clock.triggered.connect(self._toggle_clock)
        tb.addAction(self.act_clock)
        tb.addSeparator()
        self._tb_action(tb, "↺ 复位", self._reset_sim)
        self._tb_action(tb, "🗑 清空", self._clear)
        self.addToolBar(tb)

    def _reset_zoom(self):
        self.canvas.resetTransform()
        self._on_zoom(100.0)

    def _fit_view(self):
        items_rect = self.canvas.scene().itemsBoundingRect()
        if items_rect.isEmpty():
            return
        items_rect.adjust(-60, -60, 60, 60)
        self.canvas.fitInView(items_rect, Qt.KeepAspectRatio)
        self._on_zoom(self.canvas.transform().m11() * 100.0)

    def _tb_action(self, tb, text, slot):
        act = QAction(tr(text), self)
        self._i18n_actions.append((act, text))
        act.triggered.connect(slot)
        tb.addAction(act)

    def _build_statusbar(self):
        self.lbl_hint = QLabel(tr(HINT))
        self.lbl_stats = QLabel(tr("门: {g}  线: {w}").format(g=0, w=0))
        self.lbl_sel = QLabel(tr("选中: {n}").format(n=0))
        self.lbl_zoom = QLabel(tr("缩放: {pct}%").format(pct=100))
        self.lbl_mouse = QLabel("x: 0  y: 0")
        sb = self.statusBar()
        sb.addWidget(self.lbl_hint, 1)
        sb.addPermanentWidget(self.lbl_stats)
        sb.addPermanentWidget(self.lbl_sel)
        sb.addPermanentWidget(self.lbl_zoom)
        sb.addPermanentWidget(self.lbl_mouse)

    def _build_property_dock(self):
        self.dock = QDockWidget("属性", self)
        self.dock.setObjectName("propertyDock")
        self.dock.setAllowedAreas(Qt.RightDockWidgetArea | Qt.LeftDockWidgetArea)
        w = QWidget()
        form = QFormLayout(w)

        self.prop_label = QLineEdit()
        self.prop_label.editingFinished.connect(self._apply_label)
        form.addRow("标签", self.prop_label)

        self.prop_inputs = QSpinBox()
        self.prop_inputs.setRange(2, 8)
        self.prop_inputs.valueChanged.connect(self._apply_input_count)
        form.addRow("输入数", self.prop_inputs)

        self.prop_value = QComboBox()
        self.prop_value.addItems(["0", "1"])
        self.prop_value.currentTextChanged.connect(self._apply_value)
        form.addRow("输入值", self.prop_value)

        self.prop_info = QLabel("-")
        self.prop_info.setWordWrap(True)
        form.addRow("信息", self.prop_info)

        self.dock.setWidget(w)
        self.addDockWidget(Qt.RightDockWidgetArea, self.dock)

    # ============ 状态栏回调 ============
    def _on_mouse(self, x, y):
        self.lbl_mouse.setText(f"x: {int(x)}  y: {int(y)}")

    def _on_zoom(self, pct):
        self._zoom_pct = float(pct)
        self.lbl_zoom.setText(tr("缩放: {pct}%").format(pct=int(pct)))

    def _on_selection(self, n):
        self._sel_count = int(n)
        self.lbl_sel.setText(tr("选中: {n}").format(n=int(n)))

    def _on_status(self, msg):
        if msg:
            self.lbl_hint.setText(msg)

    def _update_stats(self):
        g = len(self.canvas.all_gates())
        w = len(self.canvas.all_wires())
        self.lbl_stats.setText(tr("门: {g}  线: {w}").format(g=g, w=w))

    def _update_title(self):
        name = os.path.basename(self.current_file) if self.current_file else tr("未命名")
        self.setWindowTitle(f"{APP_NAME} {__version__} — {name}")

    # ============ 放置元件 ============
    def _add_gate(self, item):
        gt = item.data(Qt.UserRole)
        if gt is None:
            return
        center = self.canvas.mapToScene(self.canvas.viewport().rect().center())
        n = len(self.canvas.scene().items())
        offset = (n % 8) * 12
        gate = GateItem(gt, center.x() - 40 + offset, center.y() - 25 + offset)
        self.undo_stack.push(AddGateCommand(self.canvas, gate))
        self.lbl_hint.setText(f"已放置：{GATE_LABELS.get(gt, '?')}")
        self._update_stats()
        self.canvas.schedule_sim()

    def _on_wire_created(self):
        self.lbl_hint.setText("已连线。")
        self._update_stats()

    # ============ 仿真 ============
    def _resim(self):
        if self.session is None:
            return
        gates = self.canvas.all_gates()
        wires = self.canvas.all_wires()
        if not gates:
            return
        try:
            self.session.rebuild(gates, wires)
            gate_out, wire_sig = self.session.evaluate()
        except Exception as e:
            self.lbl_hint.setText(f"仿真错误：{e}")
            return
        self._apply_sim_result(gates, gate_out, wire_sig)

    def _apply_sim_result(self, gates, gate_out, wire_sig):
        gi = {g: i for i, g in enumerate(gates)}
        in_sig = getattr(self.session, "in_sig", {})
        for g in gates:
            v = gate_out.get(gi[g], 2)
            g.set_output_value(v)
            for pin_i, pin in enumerate(g.in_pins):
                pin.set_signal(in_sig.get((g, pin_i), 2))
            if g.gate_type == G_SEG7:
                g.value_text = str(g._seg7_value())
            elif g.gate_type != G_IN:
                g.value_text = SIG_TEXT.get(v, "?")
            g.update()
        for w, v in wire_sig.items():
            w.set_signal(v)

    def _simulate(self, tick_count, tick=False):
        if self.session is None:
            QMessageBox.warning(self, tr("无法仿真"), "内核未加载。")
            return
        gates = self.canvas.all_gates()
        wires = self.canvas.all_wires()
        if not gates:
            self.lbl_hint.setText("画布上没有元件。")
            return
        try:
            if tick:
                # 走一拍：在已有会话上累积，若未建立则先建
                if not getattr(self.session, "_built", False):
                    self.session.rebuild(gates, wires)
                gate_out, wire_sig = self.session.tick(tick_count)
            else:
                # 运行一次：重建并从当前输入重新求值
                self.session.rebuild(gates, wires)
                gate_out, wire_sig = self.session.evaluate()
        except Exception as e:
            QMessageBox.warning(self, tr("仿真失败"), str(e))
            return
        self._apply_sim_result(gates, gate_out, wire_sig)
        self._record_wave(gates, gate_out)
        self.lbl_hint.setText(f"仿真完成（{tick_count} 拍）。")

    def _clock_step(self):
        if self.session is None:
            return
        gates = self.canvas.all_gates()
        if not gates:
            return
        try:
            gate_out, wire_sig = self.session.tick(1)
        except Exception as e:
            self.clock_timer.stop()
            self.act_clock.setChecked(False)
            self.lbl_hint.setText(f"仿真错误：{e}")
            return
        self._apply_sim_result(gates, gate_out, wire_sig)
        self._record_wave(gates, gate_out)

    def _toggle_clock(self, checked=None):
        if self.session is None:
            return
        if self.clock_timer.isActive():
            self.clock_timer.stop()
            self.act_clock.setChecked(False)
            self.lbl_hint.setText("时钟已暂停。")
        else:
            # 先重建会话
            gates = self.canvas.all_gates()
            wires = self.canvas.all_wires()
            if not gates:
                return
            self.session.rebuild(gates, wires)
            self.clock_timer.start()
            self.act_clock.setChecked(True)
            self.lbl_hint.setText("时钟运行中...")

    def _reset_sim(self):
        self.clock_timer.stop()
        self.act_clock.setChecked(False)
        if self.session:
            self.session.destroy()
        self._resim()
        self.lbl_hint.setText("已复位。")

    # ============ 波形 ============
    def _record_wave(self, gates, gate_out):
        gi = {g: i for i, g in enumerate(gates)}
        for g in gates:
            if g.gate_type in (G_OUT, G_PROBE, G_CLOCK, G_DFF, G_JK, G_SR):
                key = id(g)
                if key not in self.wave_tracks:
                    name = g.label_override or GATE_LABELS.get(g.gate_type, "?")
                    self.wave_tracks[key] = (g, name, [])
                self.wave_tracks[key][2].append(gate_out.get(gi[g], 2))
        # 限制长度
        for key, (g, name, vals) in list(self.wave_tracks.items()):
            if len(vals) > 500:
                del vals[:-500]

    def _show_waveform(self):
        tracks = []
        for key, (g, name, vals) in self.wave_tracks.items():
            tracks.append((name, list(vals)))
        self.waveform_dialog.show_tracks(tracks)
        self.waveform_dialog.raise_()

    def _clear_wave(self):
        self.wave_tracks.clear()
        self.lbl_hint.setText("波形记录已清空。")

    # ============ 真值表 / 逻辑表达式 ============
    def _show_truth_table(self):
        """优先用 TruthTableDialog（T2 交付项）；缺失时回退旧 CSV 视图。"""
        try:
            from .truth_table import TruthTableDialog
        except ImportError:
            TruthTableDialog = None
        if TruthTableDialog is not None:
            try:
                TruthTableDialog(self, self.canvas).exec()
            except Exception as exc:
                QMessageBox.warning(self, tr("真值表 / 逻辑表达式"), f"打开失败：{exc}")
            return
        self._show_truth_table_legacy()

    def _show_truth_table_legacy(self):
        try:
            from .truth_table import generate_truth_table, truth_table_to_csv
        except ImportError:
            self._feature_not_ready("真值表 / 逻辑表达式", "ui.truth_table")
            return
        gates = self.canvas.all_gates()
        wires = self.canvas.all_wires()
        try:
            ins, outs, rows = generate_truth_table(gates, wires)
        except Exception as e:
            QMessageBox.warning(self, tr("真值表"), str(e))
            return
        if not outs:
            QMessageBox.warning(self, tr("真值表"), "没有输出门（输出/探针）。")
            return
        csv = truth_table_to_csv(ins, outs, rows)

        dlg = QDialog(self)
        dlg.setWindowTitle("真值表")
        dlg.resize(600, 500)
        lay = QVBoxLayout(dlg)
        te = QTextEdit()
        te.setReadOnly(True)
        te.setFont(QFont("Consolas"))
        te.setPlainText(csv)
        lay.addWidget(te)
        btns = QDialogButtonBox()
        save_btn = btns.addButton("导出 CSV", QDialogButtonBox.ActionRole)
        close_btn = btns.addButton(QDialogButtonBox.Close)

        def do_save():
            path, _ = QFileDialog.getSaveFileName(
                dlg, "导出真值表", "truth_table.csv", "CSV (*.csv)")
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(csv)

        save_btn.clicked.connect(do_save)
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(btns)
        dlg.exec()

    # ============ 编辑操作 ============
    # ============ 右键菜单 ============
    def _on_context_menu(self, global_pos):
        """元件右键：复制 / 再制 / 删除 / 属性；空白处：粘贴 / 全选 / 适应窗口。"""
        pos = self.canvas.mapFromGlobal(global_pos)
        item = self.canvas.itemAt(pos)
        if not isinstance(item, GateItem):
            item = None
        if item is not None and not item.isSelected():
            self.canvas.scene().clearSelection()
            item.setSelected(True)
        menu = QMenu(self)
        if item is not None:
            menu.addAction(tr("复制"), self._copy)
            menu.addAction(tr("再制"), self._duplicate)
            menu.addAction(tr("删除"), self._delete_selected)
            menu.addSeparator()
            menu.addAction(tr("属性"), self._focus_properties)
        else:
            menu.addAction(tr("粘贴"), self._paste)
            menu.addAction(tr("全选"), self._select_all)
            menu.addSeparator()
            menu.addAction(tr("适应窗口"), self._fit_view)
        menu.exec(global_pos)

    def _focus_properties(self):
        self.dock.show()
        self.dock.raise_()
        self.prop_label.setFocus()

    def _delete_selected(self):
        selected = list(self.canvas.scene().selectedItems())
        if not selected:
            return
        cmd = DeleteSelectionCommand(self.canvas, selected)
        self.undo_stack.push(cmd)
        self._update_stats()
        self.canvas.schedule_sim()

    def _select_all(self):
        for it in self.canvas.scene().items():
            if isinstance(it, GateItem):
                it.setSelected(True)

    def _copy(self):
        self._clipboard = []
        gi = {}
        gates = [it for it in self.canvas.scene().selectedItems()
                 if isinstance(it, GateItem)]
        if not gates:
            return
        for idx, g in enumerate(gates):
            gi[g] = idx
            self._clipboard.append({
                "type": g.gate_type,
                "dx": g.pos().x(),
                "dy": g.pos().y(),
                "value": g.value_text,
                "n_inputs": g.custom_inputs,
                "label": g.label_override,
            })
        # 选中门之间的线
        wires = []
        for w in self.canvas.all_wires():
            if w.src_pin.gate in gi and w.dst_pin.gate in gi:
                wires.append({
                    "src": gi[w.src_pin.gate],
                    "src_pin": w.src_pin.index,
                    "dst": gi[w.dst_pin.gate],
                    "dst_pin": w.dst_pin.index,
                })
        self._clipboard_wires = wires
        self.lbl_hint.setText(f"已复制 {len(gates)} 个元件")

    def _paste(self):
        if not self._clipboard:
            return
        self._insert_clipboard(self._clipboard, getattr(self, "_clipboard_wires", []),
                               dx=30, dy=30)

    def _duplicate(self):
        self._copy()
        self._paste()

    def _insert_clipboard(self, data, wires, dx=30, dy=30):
        new_gates = []
        for gd in data:
            gate = GateItem(gd["type"], gd["dx"] + dx, gd["dy"] + dy,
                            n_inputs=gd.get("n_inputs"))
            gate.value_text = gd.get("value", "")
            gate.label_override = gd.get("label")
            self.canvas.scene().addItem(gate)
            new_gates.append(gate)
        for wd in wires:
            if wd["src"] >= len(new_gates) or wd["dst"] >= len(new_gates):
                continue
            sg = new_gates[wd["src"]]
            dg = new_gates[wd["dst"]]
            if wd["src_pin"] < len(sg.out_pins) and wd["dst_pin"] < len(dg.in_pins):
                self.canvas._create_wire(sg.out_pins[wd["src_pin"]],
                                         dg.in_pins[wd["dst_pin"]])
        self._update_stats()
        self.canvas.schedule_sim()

    # ============ 属性面板 ============
    def _refresh_property_panel(self):
        sel = [it for it in self.canvas.scene().selectedItems()
               if isinstance(it, GateItem)]
        if len(sel) != 1:
            self.prop_label.setEnabled(False)
            self.prop_inputs.setEnabled(False)
            self.prop_value.setEnabled(False)
            self.prop_info.setText("选中单个元件以编辑属性")
            return
        g = sel[0]
        self._current_prop_gate = g
        self.prop_label.setEnabled(True)
        self.prop_label.setText(g.label_override or "")
        self.prop_inputs.setEnabled(g.gate_type in VARIADIC)
        self.prop_inputs.blockSignals(True)
        self.prop_inputs.setValue(g._n_inputs() or 2)
        self.prop_inputs.blockSignals(False)
        self.prop_value.setEnabled(g.gate_type == G_IN)
        self.prop_value.blockSignals(True)
        self.prop_value.setCurrentText(g.value_text or "0")
        self.prop_value.blockSignals(False)
        self.prop_info.setText(
            f"类型：{GATE_LABELS.get(g.gate_type, '?')}\n"
            f"位置：({g.pos().x():.0f}, {g.pos().y():.0f})")

    def _apply_label(self):
        g = getattr(self, "_current_prop_gate", None)
        if g is None:
            return
        g.label_override = self.prop_label.text() or None
        g.update()

    def _apply_input_count(self, n):
        g = getattr(self, "_current_prop_gate", None)
        if g is None or g.gate_type not in VARIADIC:
            return
        old = g._n_inputs()
        if old == n:
            return
        self.undo_stack.push(SetInputCountCommand(g, old, n))
        self.canvas.schedule_sim()

    def _apply_value(self, text):
        g = getattr(self, "_current_prop_gate", None)
        if g is None or g.gate_type != G_IN:
            return
        if g.value_text == text:
            return
        self.undo_stack.push(ChangeValueCommand(g, g.value_text, text))
        self._resim()

    # ============ 清空 ============
    def _clear(self):
        self._reset_sim()
        self.canvas.clear_all()
        self.wave_tracks.clear()
        self.lbl_hint.setText("已清空。")
        self._update_stats()

    # ============ 主题 ============
    def _set_theme(self, name):
        name = "dark" if name == "dark" else "light"
        set_theme(name)
        try:
            apply_app_theme(name)
            self.canvas.refresh_theme()
            if getattr(self, "welcome", None) is not None:
                self.welcome.refresh_theme()
            for wire in self.canvas.all_wires():
                wire._apply_pen()
            self.settings.theme = name
        except Exception as exc:
            self.lbl_hint.setText(f"主题切换失败：{exc}")
            return
        self.lbl_hint.setText(f"主题：{'浅色' if name == 'light' else '深色'}")

    # ============ 新增工具方法 ============
    def _export_vcd(self):
        from PySide6.QtWidgets import QFileDialog

        from ..vcd_export import export_vcd
        path, _ = QFileDialog.getSaveFileName(self, "导出 VCD 波形", "waveform.vcd", "VCD (*.vcd)")
        if not path:
            return
        # 收集波形轨道
        tracks = {}
        for key, (g, name, vals) in self.wave_tracks.items():
            tracks[name] = list(vals)
        if not tracks:
            self.lbl_hint.setText("无波形数据可导出。")
            return
        try:
            export_vcd(path, tracks)
            self.lbl_hint.setText(f"已导出 VCD：{os.path.basename(path)}")
        except Exception as e:
            QMessageBox.warning(self, tr("导出失败"), str(e))

    def _show_timing(self):
        from ..vcd_export import timing_report
        gates = self.canvas.all_gates()
        wires = self.canvas.all_wires()
        report = timing_report(gates, wires)
        dlg = QDialog(self)
        dlg.setWindowTitle("时序分析")
        dlg.resize(500, 400)
        lay = QVBoxLayout(dlg)
        te = QTextEdit()
        te.setReadOnly(True)
        te.setFont(QFont("Consolas"))
        te.setPlainText(report)
        lay.addWidget(te)
        btns = QDialogButtonBox()
        close_btn = btns.addButton(QDialogButtonBox.Close)
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(btns)
        dlg.exec()

    def _analyze_circuit(self):
        """调用 ui.analysis 的真实指标分析（不依赖 ai / plugin 模块）。"""
        gates = self.canvas.all_gates()
        wires = self.canvas.all_wires()
        try:
            analysis.show_circuit_analysis(self, gates, wires)
        except Exception as exc:
            QMessageBox.warning(self, tr("电路复杂度分析"), f"分析失败：{exc}")

    def _check_equivalence(self):
        from PySide6.QtWidgets import QFileDialog

        from ..formal_verify import EquivalenceChecker
        path, _ = QFileDialog.getOpenFileName(self, "选择对比电路", "", "LogicLab (*.logiclab)")
        if not path:
            return
        try:
            # Load comparison circuit into temp canvas
            from . import project
            tmp_canvas = Canvas()
            project.load_from_file(path, tmp_canvas)
            checker = EquivalenceChecker()
            result = checker.check(self.canvas, tmp_canvas)
            if result.passed:
                QMessageBox.information(self, "等价性检查", f"✅ {result.message}")
            else:
                msg = f"❌ {result.message}"
                if result.counterexample:
                    msg += f"\n\n反例: {result.counterexample}"
                QMessageBox.warning(self, "等价性检查", msg)
        except Exception as e:
            QMessageBox.warning(self, tr("检查失败"), str(e))

    def _export_verilog(self):
        from PySide6.QtWidgets import QFileDialog

        from ..verilog_io import export_verilog
        path, _ = QFileDialog.getSaveFileName(self, "导出 Verilog", "circuit.v", "Verilog (*.v)")
        if not path:
            return
        try:
            export_verilog(self.canvas, path)
            self.lbl_hint.setText(f"已导出 Verilog：{os.path.basename(path)}")
        except Exception as e:
            QMessageBox.warning(self, tr("导出失败"), str(e))

    def _load_tutorial(self, name):
        try:
            from ..tutorial import get_tutorial
        except ImportError:
            self._feature_not_ready("教程", "logiclab.tutorial")
            return
        t = get_tutorial(name)
        if t is None:
            return
        # Show tutorial info dialog
        lines = [f"=== {t.name} ===", t.description, f"难度: {t.difficulty}", "",
                 f"共 {len(t.steps)} 个步骤:"]
        for i, step in enumerate(t.steps):
            lines.append(f"  {i+1}. {step.title}")
            if step.quiz:
                lines.append(f"     测验: {step.quiz.get('question', '')}")
        QMessageBox.information(self, tr("教程"), "\n".join(lines))
        self._show_editor()
        self.lbl_hint.setText(f"教程：{t.name}")

    # ============ 文件 ============
    def _new_project(self):
        self._reset_sim()
        self.canvas.clear_all()
        self.current_file = None
        self.undo_stack.clear()
        self.wave_tracks.clear()
        self._show_editor()
        self._update_title()
        self._update_stats()
        self.lbl_hint.setText("新建电路。")

    def _open_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "打开电路", "", "LogicLab 电路 (*.logiclab);;所有文件 (*)")
        if not path:
            return
        self.open_path(path)

    def open_path(self, path):
        """打开 .logiclab 文件：对话框 / 最近文件 / 拖放 / 命令行共用。"""
        if not path:
            return False
        try:
            project.load_from_file(str(path), self.canvas)
        except Exception as exc:
            QMessageBox.warning(self, tr("打开失败"), str(exc))
            return False
        self.current_file = str(path)
        self.undo_stack.clear()
        self.wave_tracks.clear()
        try:
            self.settings.add_recent(self.current_file)
        except Exception:
            pass
        self._rebuild_recent_menu()
        self.welcome.set_recent(self._recent_files())
        self._show_editor()
        self._update_title()
        self._update_stats()
        self._fit_view()
        self.lbl_hint.setText(f"已打开：{os.path.basename(self.current_file)}")
        return True

    def _save_project(self):
        if self.current_file:
            try:
                project.save_to_file(self.current_file, self.canvas)
            except Exception as e:
                QMessageBox.warning(self, tr("保存失败"), str(e))
                return
            self.lbl_hint.setText(f"已保存：{os.path.basename(self.current_file)}")
        else:
            self._save_project_as()

    def _save_project_as(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "保存电路", "未命名.logiclab",
            "LogicLab 电路 (*.logiclab);;所有文件 (*)")
        if not path:
            return
        if not path.lower().endswith(".logiclab"):
            path += ".logiclab"
        try:
            project.save_to_file(path, self.canvas)
        except Exception as e:
            QMessageBox.warning(self, tr("保存失败"), str(e))
            return
        self.current_file = path
        try:
            self.settings.add_recent(path)
        except Exception:
            pass
        self._rebuild_recent_menu()
        self.welcome.set_recent(self._recent_files())
        self._update_title()
        self.lbl_hint.setText(f"已保存：{os.path.basename(path)}")

    # ============ 示例 ============
    def _load_example(self, name):
        fn = examples.EXAMPLES.get(name)
        if not fn:
            return
        self._reset_sim()
        self.canvas.clear_all()
        self.wave_tracks.clear()
        gates_data, wires_data = fn()
        gate_items = []
        for gd in gates_data:
            gate = GateItem(gd["type"], gd["x"], gd["y"],
                            n_inputs=gd.get("n_inputs"))
            gate.value_text = gd.get("value", "")
            self.canvas.scene().addItem(gate)
            gate_items.append(gate)
        for wd in wires_data:
            si, sp, di, dp = wd["src"], wd["src_pin"], wd["dst"], wd["dst_pin"]
            if si >= len(gate_items) or di >= len(gate_items):
                continue
            sg = gate_items[si]
            dg = gate_items[di]
            if sp < len(sg.out_pins) and dp < len(dg.in_pins):
                self.canvas._create_wire(sg.out_pins[sp], dg.in_pins[dp])
        self.undo_stack.clear()
        self._show_editor()
        self._update_stats()
        self._fit_view()
        self.canvas.schedule_sim()
        self.lbl_hint.setText(f"已加载示例：{name}")

    # ============ 欢迎页 / 最近文件 ============
    def _show_editor(self):
        stack = getattr(self, "stack", None)
        if stack is not None:
            stack.setCurrentWidget(self.editor)

    def _show_welcome(self):
        welcome = getattr(self, "welcome", None)
        if welcome is None:
            return
        welcome.set_recent(self._recent_files())
        welcome.refresh_examples()
        welcome.refresh_tutorials()
        welcome.set_show_welcome(self._show_welcome_enabled())
        welcome.refresh_theme()
        self.stack.setCurrentWidget(welcome)

    def _recent_files(self):
        try:
            return [f for f in self.settings.recent_files if f]
        except Exception:
            return []

    def _show_welcome_enabled(self):
        return get_show_welcome(self.settings)

    def _set_show_welcome(self, enabled):
        set_show_welcome(self.settings, enabled)
        self.lbl_hint.setText(tr("启动时显示欢迎页") if enabled
                              else tr("启动时不再显示欢迎页"))

    def _maybe_show_welcome(self):
        if self.current_file or self.canvas.all_gates():
            return
        if not self._show_welcome_enabled():
            return
        self._show_welcome()

    def _rebuild_recent_menu(self):
        menu = getattr(self, "menu_recent", None)
        if menu is None:
            return
        menu.clear()
        files = self._recent_files()
        if not files:
            act = menu.addAction(tr("（暂无最近文件）"))
            act.setEnabled(False)
            return
        for path in files:
            act = menu.addAction(os.path.basename(path))
            act.setToolTip(path)
            act.triggered.connect(lambda checked=False, p=path: self.open_path(p))
        menu.addSeparator()
        menu.addAction(tr("清除最近文件列表")).triggered.connect(self._clear_recent)

    def _clear_recent(self):
        try:
            self.settings.recent_files = []
        except Exception:
            pass
        self._rebuild_recent_menu()
        if getattr(self, "welcome", None) is not None:
            self.welcome.set_recent([])
        self.lbl_hint.setText("已清除最近文件列表。")

    # ============ 视图：网格 / 吸附 / 窗口几何 ============
    def _toggle_grid(self, checked=False):
        checked = bool(checked)
        self.canvas.set_grid_visible(checked)
        set_grid(self.settings, checked)
        self.lbl_hint.setText(tr("显示网格") if checked else tr("隐藏网格"))

    def _toggle_snap(self, checked=False):
        checked = bool(checked)
        self.canvas.set_snap_to_grid(checked)
        set_snap(self.settings, checked)
        self.lbl_hint.setText(tr("吸附网格") if checked else tr("不吸附网格"))

    def _sync_view_actions(self):
        for name, value in (("act_grid", self.canvas.grid_visible()),
                            ("act_snap", self.canvas.snap_to_grid)):
            act = getattr(self, name, None)
            if act is not None:
                act.blockSignals(True)
                act.setChecked(bool(value))
                act.blockSignals(False)

    def _restore_window_state(self):
        self.resize(*DEFAULT_GEOMETRY)
        try:
            geometry = self.settings.geometry
            state = self.settings.window_state
        except Exception:
            return
        try:
            if geometry:
                self.restoreGeometry(geometry)
            if state:
                self.restoreState(state)
        except Exception:
            pass

    def _reset_window_geometry(self):
        try:
            self.settings.remove(KEY_GEOMETRY)
            self.settings.remove(KEY_STATE)
            self.settings.sync()
        except Exception:
            pass
        self.resize(*DEFAULT_GEOMETRY)
        screen = self.screen()
        if screen is not None:
            available = screen.availableGeometry()
            self.move(available.center() - self.rect().center())
        self.lbl_hint.setText("已恢复默认窗口几何。")

    def closeEvent(self, event):
        try:
            self.settings.geometry = self.saveGeometry()
            self.settings.window_state = self.saveState()
            self.settings.sync()
        except Exception:
            pass
        try:
            self.clock_timer.stop()
            if self.session is not None:
                self.session.destroy()
        except Exception:
            pass
        super().closeEvent(event)

    # ============ 拖放打开 ============
    @staticmethod
    def _dropped_paths(event):
        mime = event.mimeData()
        if mime is None or not mime.hasUrls():
            return []
        paths = []
        for url in mime.urls():
            if url.isLocalFile():
                paths.append(url.toLocalFile())
        return paths

    def dragEnterEvent(self, event):
        if any(str(p).lower().endswith(".logiclab") for p in self._dropped_paths(event)):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        for path in self._dropped_paths(event):
            if str(path).lower().endswith(".logiclab"):
                self.open_path(path)
                event.acceptProposedAction()
                return
        event.ignore()

    # ============ 帮助菜单 ============
    def _show_shortcuts(self):
        show_shortcuts(self)

    def _show_diagnostics(self):
        show_diagnostics(self)

    def _show_feedback(self):
        show_feedback(self)

    def _show_about_dialog(self):
        show_about(self)

    def _check_updates(self):
        QMessageBox.information(
            self, tr("检查更新"),
            f"当前版本：{APP_NAME} {__version__}\n\n"
            "本版本不联网检查更新。\n"
            f"请访问项目主页手动查看最新版本：\n{HOMEPAGE}")

    def _feature_not_ready(self, feature, module):
        QMessageBox.information(
            self, tr("功能未就绪"),
            f"「{feature}」依赖的模块 {module} 尚未就绪，\n"
            "请使用包含该模块的版本后重试。")

    def _build_example_menu(self, menu):
        try:
            from .examples import EXAMPLES
            names = list(EXAMPLES.keys())
        except Exception:
            names = []
        if not names:
            self._add_action(menu, "示例库尚未就绪", lambda: None).setEnabled(False)
            return
        for name in names:
            self._add_action(menu, name,
                             lambda checked=False, n=name: self._load_example(n))
        menu.addSeparator()
        self._add_action(menu, "示例自检", self._run_example_selfcheck)

    def _run_example_selfcheck(self):
        try:
            from .examples import self_check_example
        except ImportError:
            self._feature_not_ready("示例自检", "ui.examples.self_check_example")
            return
        try:
            from .examples import EXAMPLES
            names = list(EXAMPLES.keys())
        except Exception:
            names = []
        if not names:
            QMessageBox.information(self, tr("示例自检"), "示例库为空。")
            return
        failed = []
        for name in names:
            try:
                ok, detail = self_check_example(name)
            except Exception as exc:
                ok, detail = False, f"{type(exc).__name__}: {exc}"
            if not ok:
                failed.append(f"· {name}：{detail}")
        if failed:
            QMessageBox.warning(self, tr("示例自检"),
                                f"{len(failed)}/{len(names)} 个示例未通过：\n\n"
                                + "\n".join(failed[:10]))
        else:
            QMessageBox.information(self, tr("示例自检"), f"全部 {len(names)} 个示例通过。")

    def _run_pipeline(self):
        """一键验证闭环；pipeline 未交付时给出「功能未就绪」，不崩溃。"""
        try:
            from ..pipeline import run_pipeline
        except ImportError:
            self._feature_not_ready("一键验证闭环（规格→证明）", "logiclab.pipeline")
            return
        out_dir = QFileDialog.getExistingDirectory(self, "选择报告输出目录", "")
        if not out_dir:
            return
        gates = self.canvas.all_gates()
        wires = self.canvas.all_wires()
        if not gates:
            QMessageBox.information(self, tr("一键验证闭环"), "画布为空，请先搭建电路。")
            return
        try:
            try:
                result = run_pipeline(gates, wires, out_dir)
            except TypeError:
                result = run_pipeline(gates, wires, output_dir=out_dir)
        except Exception as exc:
            QMessageBox.warning(self, tr("一键验证闭环"), f"运行失败：{exc}")
            return
        report = getattr(result, "report_path", None) or getattr(result, "path", None)
        if not isinstance(report, str):
            report = result if isinstance(result, str) else None
        if report:
            box = QMessageBox(self)
            box.setWindowTitle(tr("一键验证闭环"))
            box.setIcon(QMessageBox.Information)
            box.setText("验证闭环已完成。")
            box.setInformativeText(f"报告路径：\n{report}")
            open_btn = box.addButton("打开报告", QMessageBox.AcceptRole)
            box.addButton("关闭", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is open_btn:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(report)))
        else:
            QMessageBox.information(self, tr("一键验证闭环"),
                                    "验证闭环已完成。\n\n" + str(result))

    # ============ 语言 / 设置 ============
    def _load_language(self):
        try:
            set_language(language_from_settings(self.settings))
        except Exception:
            pass

    def _make_welcome_page(self):
        return WelcomePage(
            parent=self,
            on_new=self._new_project,
            on_open=self._open_project,
            on_open_recent=self.open_path,
            on_example=self._load_example,
            on_tutorial=self._load_tutorial,
            on_donate=lambda: show_donate(self),
            on_show_again=self._set_show_welcome,
        )

    def _rebuild_welcome_page(self):
        current = getattr(self, "welcome", None)
        if current is None or not hasattr(self, "stack"):
            return
        index = self.stack.indexOf(current)
        page = self._make_welcome_page()
        page.set_recent(self._recent_files())
        page.refresh_examples()
        page.refresh_tutorials()
        page.set_show_welcome(self._show_welcome_enabled())
        page.refresh_theme()
        self.stack.insertWidget(index if index >= 0 else 1, page)
        self.stack.removeWidget(current)
        current.deleteLater()
        self.welcome = page

    def _retranslate_ui(self):
        """语言切换后刷新菜单 / 工具栏 / 状态栏 / 标题 / 欢迎页（不重建菜单）。"""
        for menu, text in getattr(self, "_i18n_menus", []):
            menu.setTitle(tr(text))
            menu.menuAction().setText(tr(text))
        for action, text in getattr(self, "_i18n_actions", []):
            action.setText(tr(text))
        toolbar = getattr(self, "_i18n_toolbar", None)
        if toolbar is not None:
            toolbar.setWindowTitle(tr("主工具栏"))
        self._rebuild_recent_menu()
        self._update_title()
        self._update_stats()
        self._on_selection(getattr(self, "_sel_count", 0))
        self._on_zoom(getattr(self, "_zoom_pct", 100.0))
        self.lbl_hint.setText(tr(HINT))
        self._rebuild_welcome_page()

    def _apply_clock_hz(self, hz):
        try:
            hz = int(hz)
        except (TypeError, ValueError):
            return
        hz = max(1, min(50, hz))
        self.clock_timer.setInterval(max(20, int(1000 / hz)))
        try:
            self.settings.clock_hz = hz
        except Exception:
            pass

    def _open_settings(self):
        dialog = SettingsDialog(self, self.settings)
        accepted = dialog.exec() == QDialog.Accepted
        if accepted:
            self._apply_settings_from_store()
        self._retranslate_ui()

    def _apply_settings_from_store(self):
        theme = "light"
        try:
            raw = str(self.settings.value("ui/theme", "light") or "light")
            theme = "dark" if raw.lower() == "dark" else "light"
        except Exception:
            pass
        try:
            set_theme(theme)
            apply_app_theme(theme)
        except Exception:
            pass
        try:
            self.canvas.refresh_theme()
            for wire in self.canvas.all_wires():
                wire._apply_pen()
        except Exception:
            pass
        self.canvas.set_grid_visible(get_grid(self.settings))
        self.canvas.set_snap_to_grid(get_snap(self.settings))
        self._sync_view_actions()
        self._apply_clock_hz(get_clock(self.settings))
        if getattr(self, "welcome", None) is not None:
            self.welcome.set_show_welcome(get_show_welcome(self.settings))


