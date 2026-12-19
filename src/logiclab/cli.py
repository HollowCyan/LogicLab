"""LogicLab 无 GUI 命令行入口。

用法::

    python -m logiclab                  启动图形界面
    python -m logiclab --version        打印版本
    python -m logiclab --selftest       运行自检（文本报告，退出码 0/1）
    python -m logiclab --check FILE     加载 .logiclab 做等价性自检
    python -m logiclab --report SPEC.csv --out DIR   从 CSV 规格生成报告
    python -m logiclab --smoke          无 GUI 冒烟测试

本模块不导入 PySide6；只有 main([])（无参数）时才延迟导入
logiclab.app.main 启动 GUI，因此 --selftest/--report 等路径不会加载 Qt UI 模块。
所有输出为 UTF-8，失败返回退出码 1。
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from .version import version_string

__all__ = ["main", "USAGE"]

USAGE = """LogicLab 命令行工具（无 GUI）
用法：
  python -m logiclab                              启动图形界面
  python -m logiclab --version                    打印版本
  python -m logiclab --selftest                   运行自检（文本报告，退出码 0/1）
  python -m logiclab --check FILE                 加载 .logiclab 电路做等价性自检
  python -m logiclab --report SPEC.csv --out DIR  从 CSV 真值表规格生成报告
  python -m logiclab --smoke                      无 GUI 冒烟测试
  python -m logiclab --help                       显示本帮助

CSV 规格格式（UTF-8）：
  # 输入: A, B
  # 输出: S, C
  A,B,S,C
  0,0,0,0
  0,1,1,0
  1,0,1,0
  1,1,0,1
  输出列可以用 X 表示无关项；没有指令行时按数据行数推断输入数（须为 2 的幂）。
"""


def _configure_utf8() -> None:
    """尽量把标准输出/错误切到 UTF-8，避免中文在管道里乱码。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError, AttributeError):
            pass


def _split_options(argv: list[str]) -> dict:
    """手写参数解析：返回 flags/options/unknown。

    手写是为了完全掌控中文报错与退出码（argparse 会直接 SystemExit(2)）。
    """
    flags: list[str] = []
    options: dict = {}
    unknown: list[str] = []
    value_options = {"--check", "--report", "--out"}
    index = 0
    while index < len(argv):
        token = argv[index]
        if token in value_options:
            if index + 1 >= len(argv):
                unknown.append(f"{token} 缺少参数值")
                index += 1
                continue
            options[token] = argv[index + 1]
            index += 2
            continue
        matched = False
        for name in value_options:
            prefix = name + "="
            if token.startswith(prefix):
                options[name] = token[len(prefix):]
                matched = True
                break
        if matched:
            index += 1
            continue
        if token.startswith("-"):
            flags.append(token)
        else:
            unknown.append(token)
        index += 1
    return {"flags": flags, "options": options, "unknown": unknown}


def _print_kv(stats: dict) -> None:
    labels = (
        ("inputs", "输入数"),
        ("outputs", "输出数"),
        ("gates", "门数"),
        ("wires", "连线数"),
        ("critical_path", "关键路径（门）"),
        ("rows_total", "真值表行数"),
        ("rows_checked", "比对行数"),
        ("dont_care_rows", "无关项行数"),
        ("mismatches", "不一致行数"),
        ("elapsed_ms", "耗时（ms）"),
    )
    for key, label in labels:
        if key in stats:
            print(f"  {label}: {stats[key]}")


def _run_gui() -> int:
    """无参数：延迟导入 GUI 主程序，避免命令行路径加载 Qt。"""
    try:
        from .app import main as gui_main
    except Exception as exc:  # noqa: BLE001
        print(f"无法启动图形界面：{type(exc).__name__}: {exc}")
        print("请确认已安装 PySide6，或改用 --selftest / --report 等无 GUI 命令。")
        return 1
    result = gui_main()
    return 0 if not isinstance(result, int) else int(result)


def _cmd_version() -> int:
    print(version_string())
    return 0


def _cmd_selftest() -> int:
    from .selfcheck import run_selftest

    ok, report = run_selftest()
    print(report)
    return 0 if ok else 1


def _cmd_check(path: str) -> int:
    from .pipeline import load_project_file, verify_equivalence

    print(f"== 等价性自检：{path} ==")
    try:
        data = load_project_file(path)
    except ValueError as exc:
        print(f"无法读取电路文件：{exc}")
        print("请确认这是 LogicLab 保存的 .logiclab 文件（JSON，含 gates/wires）。")
        return 1
    ok, lines, stats = verify_equivalence(data["gates"], data["wires"])
    for line in lines:
        print(f"  {line}")
    if stats:
        _print_kv(stats)
    print("结论: " + ("PASS（电路与化简重建结果行为一致）" if ok else "FAIL（见上面的说明）"))
    return 0 if ok else 1


def _cmd_report(spec_path: str, out_dir: str) -> int:
    from .pipeline import parse_spec_csv, run_pipeline

    print(f"== 报告流水线：{spec_path} -> {out_dir} ==")
    try:
        spec = parse_spec_csv(spec_path)
    except ValueError as exc:
        print(f"规格文件读取失败：{exc}")
        print("期望 CSV：首行「# 输入: A,B」与「# 输出: S,C」，随后是列名行和 0/1/X 取值行。")
        return 1
    title = f"{Path(spec_path).stem} 验证报告"
    report = run_pipeline(spec, out_dir, title=title)
    for expression in report.stats.get("expressions") or []:
        print(f"  表达式: {expression}")
    _print_kv(report.stats)
    if report.html_path:
        print(f"  HTML 报告: {report.html_path}")
        print(f"  Markdown 报告: {Path(report.html_path).with_suffix('.md')}")
    for message in report.errors:
        print(f"  错误: {message}")
    print("结论: " + ("PASS 全部一致" if report.ok else "FAIL 存在错误或不一致"))
    return 0 if report.ok else 1


def _cmd_smoke() -> int:
    import json

    from .pipeline import run_pipeline, verify_equivalence
    from .synthesis import build_circuit, minimize

    failures: list[str] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        if condition:
            print(f"  [PASS] {name}" + (f"  {detail}" if detail else ""))
        else:
            print(f"  [FAIL] {name}" + (f"  {detail}" if detail else ""))
            failures.append(name)

    print("== 无 GUI 冒烟测试 ==")
    check("--version", _cmd_version() == 0)
    work = Path(tempfile.mkdtemp(prefix="logiclab-smoke-"))
    print(f"  临时目录: {work}")

    spec = {
        "input_names": ["A", "B"],
        "output_names": ["S", "C"],
        "rows": [[0, 0, 0, 0], [0, 1, 1, 0], [1, 0, 1, 0], [1, 1, 0, 1]],
    }
    report = run_pipeline(spec, work / "spec", title="半加器冒烟")
    html_ok = bool(report.html_path) and Path(report.html_path).is_file()
    md_ok = "PASS" in report.markdown and "半加器" in report.markdown
    check("规格 -> 电路 -> 比对", report.ok, f"ok={report.ok} 错误={report.errors}")
    check("HTML 报告落盘", html_ok, str(report.html_path))
    check("Markdown 含 PASS 徽章", md_ok)
    check(
        "统计含门数/关键路径",
        "gates" in report.stats and "critical_path" in report.stats,
        f"gates={report.stats.get('gates')} 关键路径={report.stats.get('critical_path')}",
    )

    pair_rows = [([row[0], row[1]], [row[2], row[3]]) for row in spec["rows"]]
    functions = minimize(["A", "B"], ["S", "C"], pair_rows)
    gates, wires = build_circuit(functions, ["A", "B"], ["S", "C"])
    netlist_report = run_pipeline({"gates": gates, "wires": wires}, work / "netlist", title="网表冒烟")
    check("网表输入模式", netlist_report.ok, f"ok={netlist_report.ok} 错误={netlist_report.errors}")

    eq_ok, eq_lines, _stats = verify_equivalence(gates, wires)
    check("等价性自检", eq_ok, "；".join(eq_lines[:1]))

    circuit_file = work / "half_adder.logiclab"
    circuit_file.write_text(
        json.dumps({"version": 2, "gates": gates, "wires": wires}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    check("--check 往返", _cmd_check(str(circuit_file)) == 0)
    bad_file = work / "bad.logiclab"
    bad_file.write_text("{ not json", encoding="utf-8")
    check("--check 坏文件给人话错误", _cmd_check(str(bad_file)) == 1)

    if failures:
        print(f"结论: {len(failures)} 项失败")
        return 1
    print("结论: 冒烟全部通过")
    return 0


def main(argv: list[str] | None = None) -> int:
    """命令行入口。返回进程退出码（0 成功 / 1 失败）。"""
    _configure_utf8()
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return _run_gui()
    parsed = _split_options(args)
    flags = parsed["flags"]
    options = parsed["options"]
    unknown = parsed["unknown"]

    if unknown:
        print("未知参数：" + "、".join(str(item) for item in unknown))
        print(USAGE)
        return 1
    if "--help" in flags or "-h" in flags:
        print(USAGE)
        return 0
    if "--version" in flags:
        return _cmd_version()
    if "--selftest" in flags:
        return _cmd_selftest()
    if "--smoke" in flags:
        return _cmd_smoke()
    if "--check" in options:
        return _cmd_check(options["--check"])
    if "--report" in options:
        if "--out" not in options:
            print("缺少 --out 参数：--report 必须同时指定输出目录，例如 --out reports")
            print(USAGE)
            return 1
        return _cmd_report(options["--report"], options["--out"])
    if "--out" in options:
        print("--out 只能与 --report 一起使用，例如：--report 规格.csv --out reports")
        return 1
    print("没有可执行的命令：" + "、".join(flags))
    print(USAGE)
    return 1
