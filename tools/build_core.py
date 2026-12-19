#!/usr/bin/env python3
"""LogicLab 跨平台 C++ 仿真内核构建脚本（仅依赖 Python 标准库）。

用法：
    python tools/build_core.py                 # 构建内核并复制到 src/logiclab/_bin/
    python tools/build_core.py --check         # 只检测平台与工具链（不构建）
    python tools/build_core.py --clean         # 清理 build/ 与 src/logiclab/_bin/
    python tools/build_core.py --jobs 8        # 指定并行编译任务数

策略：
    1. 优先使用 cmake（已安装即用）配置 build/ 并编译；
    2. cmake 缺失或构建失败时回退到 g++ / clang++ 直接编译 core/dllmain.cpp；
    3. 成功后把动态库复制到 src/logiclab/_bin/ 下的规范文件名：
       Windows -> logiclab_core.dll, macOS -> logiclab_core.dylib, Linux -> logiclab_core.so
    版本由 core/dllmain.cpp 的 kCoreVersion 与 src/logiclab/ui/sim_bridge.py 的
    EXPECTED_CORE_VERSION 保持一致。
"""
from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE_DIR = ROOT / "core"
BUILD_DIR = ROOT / "build"
PKG_BIN = ROOT / "src" / "logiclab" / "_bin"
SOURCE = CORE_DIR / "dllmain.cpp"


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def _utf8_streams() -> None:
    """Windows 旧控制台默认 GBK，尽量把输出切成 UTF-8 以免中文乱码。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - 老 Python / 被重定向时忽略
            pass


def core_name() -> str:
    """当前平台规范的内核动态库文件名（与 sim_bridge._platform_name 一致）。"""
    if sys.platform == "win32":
        return "logiclab_core.dll"
    if sys.platform == "darwin":
        return "logiclab_core.dylib"
    return "logiclab_core.so"


def _candidate_names() -> list[str]:
    """同时接受带 lib 前缀的产物名（不同生成器 / 手工编译的历史产物）。"""
    name = core_name()
    names = [name]
    if not sys.platform == "win32":
        names.append("lib" + name)
    return names


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _run(cmd: list[str], quiet: bool = False, env: dict | None = None) -> int:
    if not quiet:
        print("  $ " + " ".join(cmd))
    try:
        proc = subprocess.run(cmd, cwd=str(ROOT), env=env)
    except FileNotFoundError as exc:
        print(f"  [错误] 命令不存在：{cmd[0]} ({exc})")
        return 127
    return proc.returncode


# --------------------------------------------------------------------------- #
# 工具链探测
# --------------------------------------------------------------------------- #
def find_cmake() -> str | None:
    exe = shutil.which("cmake")
    if exe:
        return exe
    if sys.platform == "win32":
        for cand in (
            r"C:\Program Files\CMake\bin\cmake.exe",
            r"C:\Program Files (x86)\CMake\bin\cmake.exe",
        ):
            if Path(cand).is_file():
                return cand
    return None


def tool_version(cmd: list[str]) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except Exception:  # noqa: BLE001
        return ""
    text = (out.stdout or "") + (out.stderr or "")
    return text.strip().splitlines()[0].strip() if text.strip() else ""


def find_compilers() -> list[tuple[str, str]]:
    """返回 [(名称, 可执行文件路径)]，按优先级排序。"""
    found: list[tuple[str, str]] = []
    names = ["g++", "clang++", "c++"]
    if sys.platform == "win32":
        names = ["g++", "clang++"]
    for name in names:
        exe = shutil.which(name)
        if exe:
            found.append((name, exe))
    if sys.platform == "win32":
        for cand in (r"C:\mingw64\bin\g++.exe", r"C:\msys64\mingw64\bin\g++.exe"):
            if Path(cand).is_file() and all(Path(p).resolve() != Path(cand).resolve() for _, p in found):
                found.append(("g++(mingw64)", cand))
    if not found and shutil.which("cl"):
        found.append(("cl(MSVC)", shutil.which("cl") or "cl"))
    return found


def find_mingw_make() -> str | None:
    for name in ("mingw32-make", "make", "ninja"):
        exe = shutil.which(name)
        if exe:
            return exe
    for cand in (Path(r"C:\mingw64\bin\mingw32-make.exe"), Path(r"C:\msys64\mingw64\bin\mingw32-make.exe")):
        if cand.is_file():
            return str(cand)
    return None


def _mingw_bin_dir() -> Path | None:
    """返回 MinGW 的 bin 目录（用于给 cmake 生成器补 PATH）。"""
    for _, exe in find_compilers():
        p = Path(exe)
        if p.name.lower().startswith("g++") and p.is_file():
            return p.parent
    cand = Path(r"C:\mingw64\bin")
    return cand if cand.is_dir() else None


def _cmake_generator() -> list[str]:
    """选择 cmake 生成器参数。

    Windows 上没有 MSVC（无 cl.exe）而装了 MinGW 时，cmake 的默认生成器
    （NMake Makefiles / Visual Studio）会配置失败，这里主动改用 MinGW Makefiles。
    """
    if sys.platform != "win32":
        return []
    if shutil.which("cl"):
        return []
    if _mingw_bin_dir() is not None and find_mingw_make():
        return ["-G", "MinGW Makefiles"]
    return []


def _cmake_env(generator: list[str]) -> dict | None:
    """MinGW 生成器需要 mingw32-make，若不在 PATH 则临时补上 MinGW 的 bin。"""
    if not generator:
        return None
    mingw = _mingw_bin_dir()
    if mingw is None:
        return None
    env = dict(os.environ)
    path = env.get("PATH", "")
    if str(mingw).lower() not in path.lower():
        env["PATH"] = str(mingw) + os.pathsep + path
    return env


def _cache_generator() -> str | None:
    cache = BUILD_DIR / "CMakeCache.txt"
    if not cache.is_file():
        return None
    try:
        for line in cache.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("CMAKE_GENERATOR:INTERNAL="):
                return line.split("=", 1)[1].strip()
    except OSError:
        return None
    return None


def core_version(path: Path) -> str | None:
    """加载动态库并读取 ll_version()，失败返回 None。"""
    try:
        lib = ctypes.CDLL(str(path))
    except OSError:
        return None
    try:
        lib.ll_version.restype = ctypes.c_char_p
        value = lib.ll_version()
    except Exception:  # noqa: BLE001
        return None
    if not value:
        return None
    return value.decode("utf-8", "replace")


def locate_built_core(min_mtime: float | None = None) -> Path | None:
    """在 build/ 及其多配置子目录里找最新产物。"""
    candidates: list[Path] = []
    for sub in ("", "Release", "RelWithDebInfo", "Debug", "MinSizeRel"):
        base = BUILD_DIR / sub if sub else BUILD_DIR
        for name in _candidate_names():
            p = base / name
            if p.is_file():
                candidates.append(p)
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    best = candidates[0]
    if min_mtime is not None and best.stat().st_mtime + 1e-3 < min_mtime:
        return None
    return best


# --------------------------------------------------------------------------- #
# --check
# --------------------------------------------------------------------------- #
def do_check() -> int:
    print(f"LogicLab 内核构建检查（平台 {sys.platform} / {os.name}）")
    print(f"  仓库根: {ROOT}")
    print(f"  内核文件名: {core_name()}")
    print(f"  源码: {_rel(SOURCE)}  {'存在' if SOURCE.is_file() else '缺失!'}")

    cmake = find_cmake()
    compilers = find_compilers()
    if cmake:
        print(f"  cmake: {cmake}  [{tool_version([cmake, '--version'])}]  -> 主路径")
    else:
        print("  cmake: 未找到（将直接使用编译器回退路径）")

    if compilers:
        for name, exe in compilers:
            compiler_cmd = [exe, "--version"] if "cl" not in name else [exe]
            print(f"  编译器: {name} -> {exe}  [{tool_version(compiler_cmd)}]")
    else:
        print("  编译器: 未找到 g++/clang++（Windows 请确认 C:\\mingw64\\bin 在 PATH 或已安装 MinGW）")

    proc = "cmake" if cmake else ("编译器 " + compilers[0][0] if compilers else "无")
    print(f"  构建路径: {proc}")
    print(f"  构建目录: {_rel(BUILD_DIR)}")
    print(f"  产物目标: {_rel(BUILD_DIR / core_name())}")
    installed = PKG_BIN / core_name()
    if installed.is_file():
        import datetime
        mtime = datetime.datetime.fromtimestamp(installed.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        ver = core_version(installed) or "未知"
        print(f"  包内已存在: {_rel(installed)} ({installed.stat().st_size} 字节, {mtime}, 内核版本 {ver})")
    else:
        print(f"  包内已存在: 否（{_rel(PKG_BIN / core_name())} 尚未生成）")

    if not SOURCE.is_file():
        print("结论: 失败 —— 缺少 core/dllmain.cpp")
        return 1
    if not cmake and not compilers:
        print("结论: 失败 —— 未找到 cmake，也没有可用的 g++/clang++")
        return 1
    print("结论: 工具链可用（可运行 python tools/build_core.py 构建）")
    return 0


# --------------------------------------------------------------------------- #
# 构建
# --------------------------------------------------------------------------- #
def _configure(cmake: str, generator: list[str]) -> float:
    """执行 cmake 配置，返回开始时间戳（用于过滤旧产物）。"""
    import time as _time
    configure = [
        cmake, "-S", str(ROOT), "-B", str(BUILD_DIR),
        "-DCMAKE_BUILD_TYPE=Release",
        "-DLOGICLAB_BUILD_TESTS=OFF",
        "-DLOGICLAB_BUILD_PYTHON=OFF",
    ] + generator
    started = _time.time()
    ok = _run(configure, env=_cmake_env(generator)) == 0
    return started if ok else -1.0


def _reset_cache() -> None:
    for stale in ("CMakeCache.txt", "CMakeFiles"):
        path = BUILD_DIR / stale
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        elif path.is_file():
            try:
                path.unlink()
            except OSError:
                pass


def build_with_cmake(cmake: str, jobs: int) -> Path | None:
    generator = _cmake_generator()
    if generator:
        print("[提示] 未检测到 MSVC，使用 cmake 生成器：" + " ".join(generator))

    # build/ 若由别的生成器配置过，先清缓存，避免 "generator does not match" 报错
    existing = _cache_generator()
    if existing and existing not in ("", None):
        wanted = generator[1] if generator else existing
        if existing != wanted:
            print(f"  [提示] build/ 先前由 '{existing}' 配置，清理缓存后重新配置")
            _reset_cache()

    print("[1/2] cmake 配置 build/ ...")
    started = _configure(cmake, generator)
    if started < 0 and sys.platform == "win32" and not generator:
        # 默认生成器失败：改试 MinGW Makefiles
        print("  [提示] 默认生成器不可用，改用 MinGW Makefiles 重试 ...")
        _reset_cache()
        started = _configure(cmake, ["-G", "MinGW Makefiles"])
        if started >= 0:
            generator = ["-G", "MinGW Makefiles"]
    if started < 0:
        return None

    print("[2/2] 编译内核 ...")
    build = [cmake, "--build", str(BUILD_DIR), "--config", "Release", "--parallel", str(jobs)]
    if _run(build, env=_cmake_env(generator)) != 0:
        return None
    # 增量构建（无文件需要重新编译）时产物 mtime 可能早于本次配置，放宽 mtime 过滤
    artifact = locate_built_core(min_mtime=started - 5)
    if artifact is None:
        artifact = locate_built_core()
    return artifact


def build_with_compiler(jobs: int) -> Path | None:
    compilers = find_compilers()
    if not compilers:
        print("  [错误] 没有可用的 g++/clang++，无法回退构建")
        return None
    name, cxx = compilers[0]
    if "cl" in name:
        print("  [错误] 回退路径仅支持 g++/clang++（请安装 MinGW 或 CMake）")
        return None
    out = BUILD_DIR / core_name()
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [cxx, "-std=c++17", "-shared", "-O2", "-DLOGICLAB_CORE_EXPORTS",
           "-o", str(out), str(SOURCE), "-I", str(CORE_DIR)]
    if sys.platform == "win32":
        cmd += ["-static", "-static-libgcc", "-static-libstdc++"]
    else:
        cmd.append("-fPIC")
    print(f"  使用 {name} 直接编译 core/dllmain.cpp -> {_rel(out)}")
    if _run(cmd) != 0:
        return None
    return out if out.is_file() else None


def _copy_with_retry(src: Path, dst: Path, attempts: int = 8) -> None:
    """复制产物；Windows 上目标 DLL 可能被占用，短暂重试后再报错。"""
    import time as _time
    last: Exception | None = None
    for i in range(attempts):
        try:
            tmp = dst.with_name(dst.name + ".tmp")
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            return
        except (PermissionError, OSError) as exc:
            last = exc
            _time.sleep(0.5)
    raise SystemExit(
        f"[错误] 无法写入 {_rel(dst)}：文件被占用（{last}）\n"
        "       请关闭正在运行的 LogicLab、停止并行的 pytest / 自检进程后重试。"
    )


def do_build(jobs: int) -> int:
    if not SOURCE.is_file():
        print(f"[错误] 找不到内核源码：{_rel(SOURCE)}")
        return 1
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    PKG_BIN.mkdir(parents=True, exist_ok=True)
    old_version = None
    old_core = PKG_BIN / core_name()
    if old_core.is_file():
        old_version = core_version(old_core)

    artifact: Path | None = None
    cmake = find_cmake()
    if cmake:
        print(f"使用 cmake 构建（{cmake}），并行任务 {jobs}")
        artifact = build_with_cmake(cmake, jobs)
        if artifact is None:
            print("[警告] cmake 构建失败，回退到 g++/clang++ 直接编译 ...")
            artifact = build_with_compiler(jobs)
    else:
        print("未找到 cmake，直接使用 g++/clang++ 编译")
        artifact = build_with_compiler(jobs)

    if artifact is None or not artifact.is_file():
        print("[错误] 内核构建失败：未生成动态库")
        print("       请在 Windows 下确认 C:\\mingw64\\bin 在 PATH，或安装 CMake。")
        return 1

    # 统一落位：build/<规范名>
    target = BUILD_DIR / core_name()
    if artifact.resolve() != target.resolve():
        shutil.copy2(artifact, target)

    installed = PKG_BIN / core_name()
    copied = True
    try:
        _copy_with_retry(target, installed, attempts=6)
    except SystemExit:
        new_ver = core_version(target)
        old_ver = core_version(installed) if installed.is_file() else None
        if installed.is_file() and old_ver and new_ver and old_ver == new_ver:
            copied = False
            print(f"[警告] {_rel(installed)} 正被其它进程占用，无法覆盖；"
                  f"现有副本 ll_version()={old_ver} 与新构建一致，跳过复制")
        else:
            raise
    print(f"[OK] 内核产物: {_rel(target)} ({target.stat().st_size} 字节)")
    if copied:
        print(f"[OK] 已复制到: {_rel(installed)}")
    else:
        print(f"[OK] 包内内核: {_rel(installed)}（本次未覆盖，版本一致）")

    version = core_version(installed)
    if version:
        print(f"[OK] ll_version() = {version}")
        if old_version and old_version != version:
            print(f"     （覆盖了旧内核 {old_version}）")
        expected = _expected_core_version()
        if expected and expected != version:
            print(f"[警告] 内核版本 {version} 与 sim_bridge.EXPECTED_CORE_VERSION={expected} 不一致")
    else:
        print("[警告] 无法加载内核读取 ll_version()，请检查运行库依赖")
    return 0


def _expected_core_version() -> str | None:
    bridge = ROOT / "src" / "logiclab" / "ui" / "sim_bridge.py"
    try:
        text = bridge.read_text(encoding="utf-8")
    except OSError:
        return None
    import re
    m = re.search(r'EXPECTED_CORE_VERSION\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else None


def do_clean() -> int:
    for path in (BUILD_DIR, PKG_BIN):
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
            print(f"[OK] 已删除 {_rel(path)}")
        else:
            print(f"[跳过] {_rel(path)} 不存在")
    return 0


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    _utf8_streams()
    parser = argparse.ArgumentParser(
        prog="build_core.py",
        description="LogicLab 跨平台 C++ 内核构建脚本",
    )
    parser.add_argument("--check", action="store_true", help="只检测平台与工具链，不构建")
    parser.add_argument("--clean", action="store_true", help="删除 build/ 与 src/logiclab/_bin/")
    parser.add_argument("--jobs", "-j", type=int, default=0, help="并行编译任务数（默认 CPU 核数）")
    args = parser.parse_args(argv)

    jobs = args.jobs if args.jobs and args.jobs > 0 else (os.cpu_count() or 1)
    if args.clean:
        return do_clean()
    if args.check:
        return do_check()
    return do_build(jobs)


if __name__ == "__main__":
    sys.exit(main())
