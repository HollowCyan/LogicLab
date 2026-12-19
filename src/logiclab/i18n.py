"""极简 i18n：中文为源语言，英文查词表，查不到原样返回（不抛异常）。

约定：
- 源字符串一律用中文写死在代码里，调用 `tr("中文")` 取当前语言文本；
- 语言代码见 `LANGS`，默认 `zh_CN`；
- 示例名 / 画布元件标签 / 教程内容刻意不翻译（设置里已注明）。
"""
from __future__ import annotations

LANGS = {"zh_CN": "简体中文", "en_US": "English"}
DEFAULT_LANG = "zh_CN"
KEY_LANGUAGE = "ui/language"

_current = DEFAULT_LANG


def _resolve(code) -> str:
    text = str(code or "").strip()
    for key in LANGS:
        if key.lower() == text.lower():
            return key
    return DEFAULT_LANG


def set_language(code) -> str:
    """切换界面语言，返回实际生效的语言代码。"""
    global _current
    _current = _resolve(code)
    return _current


def get_language() -> str:
    return _current


def tr(text) -> str:
    """返回当前语言下的文本；无译文时返回中文原文。"""
    if _current == DEFAULT_LANG:
        return text
    table = _EN if _current == "en_US" else None
    if not table:
        return text
    return table.get(str(text), text)


def language_from_settings(settings) -> str:
    """从 Settings 读 ui/language（任意异常都回退默认语言）。"""
    try:
        return _resolve(settings.value(KEY_LANGUAGE, DEFAULT_LANG))
    except Exception:
        return DEFAULT_LANG


def save_language(settings, code) -> str:
    """把语言写入 Settings 并立即生效。"""
    current = set_language(code)
    try:
        settings.set_value(KEY_LANGUAGE, current)
        settings.sync()
    except Exception:
        pass
    return current


_EN = {
    # ---------- 菜单栏 ----------
    "文件": "File",
    "编辑": "Edit",
    "视图": "View",
    "仿真": "Simulation",
    "工具": "Tools",
    "验证": "Verify",
    "教学": "Tutorials",
    "示例": "Examples",
    "帮助": "Help",
    # ---------- 文件 ----------
    "新建": "New",
    "打开...": "Open...",
    "最近文件": "Recent Files",
    "保存": "Save",
    "另存为...": "Save As...",
    "退出": "Quit",
    "（暂无最近文件）": "(No recent files)",
    "清除最近文件列表": "Clear Recent Files",
    # ---------- 编辑 ----------
    "撤销": "Undo",
    "重做": "Redo",
    "复制": "Copy",
    "粘贴": "Paste",
    "再制": "Duplicate",
    "全选": "Select All",
    "删除选中": "Delete Selection",
    # ---------- 视图 ----------
    "适应窗口": "Fit to Window",
    "复位缩放": "Reset Zoom",
    "显示网格": "Show Grid",
    "吸附网格": "Snap to Grid",
    "浅色主题": "Light Theme",
    "深色主题": "Dark Theme",
    "恢复窗口几何": "Reset Window Geometry",
    "设置...": "Settings...",
    # ---------- 仿真 ----------
    "运行一次": "Run Once",
    "走一拍": "Step",
    "开始/暂停时钟": "Start/Pause Clock",
    "复位": "Reset",
    # ---------- 工具 ----------
    "波形查看器": "Waveform Viewer",
    "清空波形记录": "Clear Waveform",
    "真值表 / 逻辑表达式...": "Truth Table / Logic Expression...",
    "导出 VCD 波形": "Export VCD",
    "时序分析报告": "Timing Report",
    "电路复杂度分析": "Circuit Complexity Analysis",
    "一键验证闭环（规格→证明）...": "One-click Verification (Spec to Proof)...",
    # ---------- 验证 ----------
    "等价性检查...": "Equivalence Check...",
    "导出 Verilog": "Export Verilog",
    # ---------- 教学 / 示例 ----------
    "教程库尚未就绪": "Tutorial library not ready",
    "示例库尚未就绪": "Example library not ready",
    "示例自检": "Self-check Examples",
    # ---------- 帮助 ----------
    "欢迎页": "Welcome Page",
    "快捷键": "Keyboard Shortcuts",
    "诊断信息": "Diagnostics",
    "检查更新": "Check for Updates",
    "关于 LogicLab": "About LogicLab",
    "打赏支持": "Donate",
    "反馈邮件": "Feedback Email",
    # ---------- 工具栏 / 状态栏 ----------
    "主工具栏": "Main Toolbar",
    "▶ 运行": "▶ Run",
    "⏭ 一拍": "⏭ Step",
    "⏱ 时钟": "⏱ Clock",
    "↺ 复位": "↺ Reset",
    "🗑 清空": "🗑 Clear",
    "双击左侧元件放置；拖动输出引脚到输入引脚连线；双击输入切换 0/1；Delete 删除；Ctrl+滚轮 缩放；Ctrl+Z/Y 撤销重做；Ctrl+C/V 复制粘贴。": "Double-click a part on the left to place it; drag an output pin to an input pin to wire; double-click an input to toggle 0/1; Delete to remove; Ctrl+wheel to zoom; Ctrl+Z/Y undo/redo; Ctrl+C/V copy/paste.",
    "门: {g}  线: {w}": "Gates: {g}  Wires: {w}",
    "选中: {n}": "Selected: {n}",
    "缩放: {pct}%": "Zoom: {pct}%",
    "未命名": "Untitled",
    "新建电路。": "New circuit.",
    "已保存：{name}": "Saved: {name}",
    "已打开：{name}": "Opened: {name}",
    "已加载示例：{name}": "Example loaded: {name}",
    "已清空。": "Cleared.",
    "已复位。": "Reset.",
    "时钟运行中...": "Clock running...",
    "时钟已暂停。": "Clock paused.",
    "已导出 VCD：{name}": "VCD exported: {name}",
    "已导出 Verilog：{name}": "Verilog exported: {name}",
    "隐藏网格": "Hide Grid",
    "不吸附网格": "No Snapping",
    "已恢复默认窗口几何。": "Window geometry reset.",
    "主题：浅色": "Theme: Light",
    "主题：深色": "Theme: Dark",
    "启动时显示欢迎页": "Welcome page enabled on startup",
    "启动时不再显示欢迎页": "Welcome page disabled on startup",
    "已清除最近文件列表。": "Recent files cleared.",
    "无波形数据可导出。": "No waveform data to export.",
    # ---------- 常用对话框标题 ----------
    "打开失败": "Open Failed",
    "保存失败": "Save Failed",
    "导出失败": "Export Failed",
    "加载内核失败": "Kernel Load Failed",
    "无法仿真": "Cannot Simulate",
    "仿真失败": "Simulation Failed",
    "真值表": "Truth Table",
    "真值表 / 逻辑表达式": "Truth Table / Logic Expression",
    "教程": "Tutorial",
    "功能未就绪": "Feature Not Ready",
    "一键验证闭环": "One-click Verification",
    "电路分析": "Circuit Analysis",
    "时序分析": "Timing Analysis",
    "检查失败": "Check Failed",
    "关于": "About",
    "打赏支持 LogicLab": "Support LogicLab",
    "快捷键说明": "Keyboard Shortcuts",
    "设置": "Settings",
    # ---------- 设置对话框 ----------
    "外观": "Appearance",
    "主题": "Theme",
    "浅色": "Light",
    "深色": "Dark",
    "语言": "Language",
    "界面语言": "Interface language",
    "切换语言后菜单立即更新，无需重启。": "Menus update immediately after switching, no restart needed.",
    "示例名称与画布上的元件标签保留中文。": "Example names and canvas part labels stay in Chinese.",
    "画布": "Canvas",
    "时钟频率": "Clock frequency",
    "启动": "Startup",
    "显示欢迎页": "Show welcome page",
    "确定": "OK",
    "取消": "Cancel",
    "恢复默认": "Restore Defaults",
    "Hz": "Hz",
    # ---------- 关于 / 打赏 ----------
    "版本 {v}　·　许可 {lic}": "Version {v}　·　License {lic}",
    "作者邮箱：": "Author email: ",
    "项目主页：": "Homepage: ",
    "许可协议：可自由用于教学与商业项目，保留版权声明": "License: free for teaching and commercial projects, keep the copyright notice",
    "第三方致谢": "Third-party credits",
    "· PySide6 {p} / Qt {q}：图形界面框架（LGPL v3）": "· PySide6 {p} / Qt {q}: GUI framework (LGPL v3)",
    "· C++ 仿真内核 logiclab_core（自研，C ABI 动态库）": "· C++ simulation kernel logiclab_core (in-house, C ABI shared library)",
    "内核路径：{path}": "Kernel path: {path}",
    "复制诊断信息": "Copy Diagnostics",
    "关闭": "Close",
    "已复制 ✓": "Copied ✓",
    "复制失败": "Copy failed",
    "推荐使用微信支付": "WeChat Pay recommended",
    "感谢支持 LogicLab 的持续开发": "Thanks for supporting LogicLab",
    "微信支付 · 王浩宇(**香)": "WeChat Pay · Wang Haoyu (**Xiang)",
    "扫码即可打赏，金额随意；感谢支持 LogicLab 的持续开发。": "Scan to donate, any amount; thanks for supporting LogicLab.",
    "打赏图片未随安装包提供（assets/donate/wechat-qr.png 缺失）。": "The donation image is missing (assets/donate/wechat-qr.png).",
    "可通过邮件联系作者：": "You can reach the author by email: ",
    # ---------- 帮助对话框 ----------
    "操作": "Action",
    "运行一次 / 走一拍 / 开始暂停时钟": "Run once / Step / Start-Pause clock",
    "新建 / 打开 / 保存 / 另存为": "New / Open / Save / Save As",
    "撤销 / 重做": "Undo / Redo",
    "复制 / 粘贴 / 再制 / 全选 / 删除": "Copy / Paste / Duplicate / Select All / Delete",
    "放大 / 缩小 / 100% / 适应窗口": "Zoom in / out / 100% / Fit to window",
    "显示网格 / 吸附网格": "Show grid / Snap to grid",
    "快捷键说明 / 关于": "Shortcuts / About",
    "自检覆盖内核加载、组合/时序逻辑、批量信号、示例与版本一致性。": "Self-check covers kernel loading, combinational/sequential logic, bulk signals, examples and version consistency.",
    "重新运行自检": "Re-run Self-check",
    "Python:": "Python:",
    "Qt:": "Qt:",
    "平台:": "Platform:",
    "数据目录:": "Data dir:",
    "C++ 内核:": "C++ kernel:",
    "项目主页:": "Homepage:",
    "作者邮箱:": "Author email:",
    "未找到": "not found",
    "通过": "passed",
    "失败": "failed",
    "=== 自检结果：{status} ===": "=== Self-check: {status} ===",
    "=== 自检异常 ===": "=== Self-check raised ===",
    "反馈与建议": "Feedback",
    "邮箱：": "Email: ",
    "图形界面内无法直接发送邮件：请点击「复制邮箱」，在您的邮件客户端中粘贴地址后发送。": "The GUI cannot send email directly: click \"Copy email\" and paste the address into your mail client.",
    "反馈时建议一并附上「帮助 → 诊断信息」中的内容。": "Please attach the content of Help -> Diagnostics when reporting.",
    "复制邮箱": "Copy Email",
    # ---------- 欢迎页 ----------
    "欢迎使用 LogicLab": "Welcome to LogicLab",
    "可视化数字逻辑仿真与教学平台": "Visual digital logic simulation and teaching platform",
    "新建电路": "New Circuit",
    "打开电路…": "Open Circuit…",
    "最近打开": "Recently Opened",
    "尚无最近文件": "No recent files yet",
    "打开或新建电路后会显示在这里": "Opened or created circuits will appear here",
    "示例电路（{n}）": "Examples ({n})",
    "示例电路": "Examples",
    "教程（{n}）": "Tutorials ({n})",
    "升级到完整版本后会显示教程大纲": "Tutorial outlines appear in the full version",
    "反馈邮箱：": "Feedback: ",
    "不再显示欢迎页": "Do not show this page again",
    "点击加载并仿真": "Click to load and simulate",
    "点击查看教程大纲": "Click to open the tutorial outline",
    "版本": "Version",
    "诊断信息生成失败：": "Failed to build diagnostics: ",
    "双击示例即可载入画布": "Double-click an example to load it",
    "打开报告": "Open Report",
    "验证闭环已完成。": "Verification loop completed.",
    # 19 个示例的一句话说明（示例名本身保留中文）
    "异或求和 + 与门进位": "XOR sum plus AND carry",
    "两个半加器 + 或门进位": "Two half adders plus OR carry",
    "单比特二选一": "Single-bit 2-to-1 select",
    "四选一多路选择器": "4-to-1 multiplexer",
    "两位输入译出四路": "Decode 2 inputs into 4 lines",
    "比较两个 1 位大小": "Compare two 1-bit values",
    "异或链求奇偶位": "XOR chain parity bit",
    "三人表决多数通过": "Majority vote of three inputs",
    "最高位优先编码": "Highest-priority encoding",
    "加减与或一体化": "Add/subtract and logic unit",
    "高阻态与总线共享": "High-Z tri-state bus sharing",
    "BCD 驱动七段数码管": "BCD to 7-segment display",
    "时钟沿采样 D 输入": "Sample D on the clock edge",
    "输出频率减半": "Output frequency divided by two",
    "每个时钟周期加一": "Increment once per clock",
    "串入并出移位": "Serial-in parallel-out shift",
    "状态机识别 1101": "FSM detects the 1101 sequence",
    "红绿黄灯状态循环": "Traffic light state cycle",
    "计数并驱动数码管": "Counter driving a 7-segment display",
}
