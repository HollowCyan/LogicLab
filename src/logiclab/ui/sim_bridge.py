"""LogicLab 仿真内核的 Python 桥。

设计约定
--------
* 桥接层为每个门分配一个输出信号，且约定 ``out_sig == gate_index``；
  未连接的输入引脚额外分配信号并置 ``SIG_X``。因此 ``ll_snapshot`` 的
  下标直接就是 gate_index，批量读回每帧只需 1 次 ctypes 调用。
* DLL 搜索顺序（平台后缀 .dll/.so/.dylib）：
  ``LOGICLAB_CORE`` 环境变量 -> 包内 ``src/logiclab/_bin/`` -> PyInstaller
  ``_MEIPASS`` / exe 目录 / exe/_internal -> 仓库 ``build/``（含 ``build/Release``）。
* 旧版内核（缺少 ``ll_version`` / ``ll_snapshot``）会给出“内核需重建”的可操作错误。
"""
import ctypes
import os
import sys
from ctypes import POINTER, c_char_p, c_int, c_int32, c_uint8

from .items import (
    G_C0,
    G_C1,
    G_IN,
    G_SEG7,
)

SIG_0, SIG_1, SIG_X, SIG_Z = 0, 1, 2, 3
SIG_TEXT = {0: "0", 1: "1", 2: "X", 3: "Z"}

#: 内核与 Python 包必须一致的版本串（与 src/logiclab/version.py 对齐）。
EXPECTED_CORE_VERSION = "4.1.0"
CORE_BASENAME = "logiclab_core"

#: 最近一次成功解析到的 DLL 路径（兼容旧代码对 ``sim_bridge.DLL_PATH`` 的读取）。
DLL_PATH = None


class CoreLoadError(OSError):
    """内核缺失 / 过旧 / 无法加载。继承 OSError 以兼容 UI 既有异常处理。"""


def _platform_name():
    if sys.platform == "win32":
        return CORE_BASENAME + ".dll"
    if sys.platform == "darwin":
        return CORE_BASENAME + ".dylib"
    return CORE_BASENAME + ".so"


def _candidate_paths():
    """按优先级返回所有可能的内核路径。"""
    name = _platform_name()
    here = os.path.dirname(os.path.abspath(__file__))       # src/logiclab/ui
    pkg = os.path.dirname(here)                             # src/logiclab
    candidates = []

    env = os.environ.get("LOGICLAB_CORE")
    if env:
        candidates.append(env)
        if os.path.isdir(env):
            candidates.append(os.path.join(env, name))

    candidates.append(os.path.join(pkg, "_bin", name))
    candidates.append(os.path.join(pkg, name))

    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        meipass = getattr(sys, "_MEIPASS", exe_dir)
        candidates += [
            os.path.join(meipass, name),
            os.path.join(exe_dir, name),
            os.path.join(exe_dir, "_internal", name),
        ]

    repo = os.path.abspath(os.path.join(here, "..", "..", ".."))
    build = os.path.join(repo, "build")
    candidates += [
        os.path.join(build, name),
        os.path.join(build, "Release", name),
        os.path.join(build, "RelWithDebInfo", name),
        os.path.join(build, "Debug", name),
        os.path.join(build, "liblogiclab_core.so"),
        os.path.join(build, "liblogiclab_core.dylib"),
    ]

    seen = set()
    ordered = []
    for path in candidates:
        path = os.path.abspath(path)
        if path not in seen:
            seen.add(path)
            ordered.append(path)
    return ordered


def resolve_core_library():
    """定位内核动态库；找不到时抛出可操作的 CoreLoadError。"""
    global DLL_PATH
    candidates = _candidate_paths()
    for path in candidates:
        if os.path.isfile(path):
            DLL_PATH = path
            return path
    tried = "\n".join("  - " + p for p in candidates)
    raise CoreLoadError(
        "找不到仿真内核 logiclab_core。已尝试以下路径：\n"
        f"{tried}\n"
        "请先构建内核：\n"
        "  Windows:  powershell -ExecutionPolicy Bypass -File tools\\build_core.ps1\n"
        "  MinGW:    C:\\mingw64\\bin\\g++.exe -std=c++17 -shared "
        "-DLOGICLAB_CORE_EXPORTS -o build/logiclab_core.dll core/dllmain.cpp "
        "-static -static-libgcc -static-libstdc++ -I core\n"
        "  Linux:    cmake -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build\n"
        "也可用环境变量 LOGICLAB_CORE 指定内核文件路径。"
    )


def _kernel_version(lib, path):
    """校验新内核 ABI 并返回版本串。"""
    version_fn = getattr(lib, "ll_version", None)
    snapshot_fn = getattr(lib, "ll_snapshot", None)
    if version_fn is None or snapshot_fn is None:
        raise CoreLoadError(
            f"内核 {path} 为旧版（缺少 ll_version/ll_snapshot，可能仍是 2026-10-18 的 "
            "13 导出旧 DLL），需重建。\n"
            "请运行：powershell -ExecutionPolicy Bypass -File tools\\build_core.ps1"
        )
    version_fn.restype = c_char_p
    version_fn.argtypes = []
    raw = version_fn()
    version = raw.decode("utf-8", "ignore") if raw else ""
    if not version:
        raise CoreLoadError(f"内核 {path} 的 ll_version 返回空，需重建。")
    if version != EXPECTED_CORE_VERSION:
        raise CoreLoadError(
            f"内核版本 {version} 与 Python 包内核期望 {EXPECTED_CORE_VERSION} 不一致，需重建："
            "powershell -ExecutionPolicy Bypass -File tools\\build_core.ps1"
        )
    return version


class SimBridge:
    """C 内核薄封装。所有方法均以 GateItem / WireItem 为输入。"""

    def __init__(self, dll_path=None):
        path = os.path.abspath(dll_path) if dll_path else resolve_core_library()
        try:
            self.lib = ctypes.CDLL(path)
        except OSError as exc:
            raise CoreLoadError(
                f"无法加载仿真内核 {path}: {exc}\n"
                "若为架构不匹配或缺少运行库，请用 tools\\build_core.ps1 重新构建。"
            ) from exc
        self.path = path
        self._declare()
        self.version = _kernel_version(self.lib, path)

    # ---- ctypes 声明 ----
    def _declare(self):
        l = self.lib
        l.ll_create.restype = ctypes.c_void_p
        l.ll_destroy.argtypes = [ctypes.c_void_p]

        l.ll_alloc.argtypes = [ctypes.c_void_p, c_int32, c_int32]
        l.ll_alloc.restype = c_int

        l.ll_set_gate.argtypes = [ctypes.c_void_p, c_int32, c_uint8,
                                  POINTER(c_int32), c_uint8, c_int32]
        l.ll_set_gate.restype = c_int

        l.ll_compile.argtypes = [ctypes.c_void_p]
        l.ll_compile.restype = c_int

        l.ll_set_signal.argtypes = [ctypes.c_void_p, c_int32, c_uint8]
        l.ll_set_signal.restype = c_int

        l.ll_set_input_batch.argtypes = [ctypes.c_void_p, POINTER(c_int32),
                                         POINTER(c_uint8), c_int32]
        l.ll_set_input_batch.restype = c_int

        l.ll_evaluate.argtypes = [ctypes.c_void_p]
        l.ll_evaluate.restype = c_int

        l.ll_tick.argtypes = [ctypes.c_void_p, c_int32]
        l.ll_tick.restype = c_int

        l.ll_reset.argtypes = [ctypes.c_void_p]
        l.ll_reset.restype = c_int

        l.ll_get_signal.argtypes = [ctypes.c_void_p, c_int32, POINTER(c_uint8)]
        l.ll_get_signal.restype = c_int

        l.ll_get_gate_out.argtypes = [ctypes.c_void_p, c_int32, POINTER(c_uint8)]
        l.ll_get_gate_out.restype = c_int

        l.ll_snapshot.argtypes = [ctypes.c_void_p, POINTER(c_uint8), c_int32]
        l.ll_snapshot.restype = c_int32

        l.ll_signal_count.argtypes = [ctypes.c_void_p]
        l.ll_signal_count.restype = c_int32

        l.ll_last_error.argtypes = [ctypes.c_void_p]
        l.ll_last_error.restype = c_char_p

        l.ll_version.argtypes = []
        l.ll_version.restype = c_char_p

    # ---- 错误辅助 ----
    def last_error(self, handle):
        try:
            raw = self.lib.ll_last_error(handle)
            return (raw or b"").decode("utf-8", "ignore")
        except Exception:
            return "unknown kernel error"

    # ---- 构建 ----
    def build(self, gates, wires):
        """编译电路，返回 (circuit_handle, gate_index, incoming)。

        ``gate_index``: GateItem -> 门下标（也等于其输出信号 id）。
        ``incoming``: (GateItem, 引脚下标) -> 源门下标。
        """
        n_gates = len(gates)
        gate_index = {g: i for i, g in enumerate(gates)}

        incoming = {}
        for w in wires:
            src_g = w.src_pin.gate
            dst_g = w.dst_pin.gate
            dst_i = w.dst_pin.index
            if src_g not in gate_index or dst_g not in gate_index:
                continue
            incoming[(dst_g, dst_i)] = gate_index[src_g]

        # 每个门一个输出信号 = gate_index；未连接输入分配独立 X 信号。
        signal_count = n_gates
        x_signal_map = {}
        extra_signals = []
        for g in gates:
            gi = gate_index[g]
            for pin_i in range(len(g.in_pins)):
                if (g, pin_i) not in incoming:
                    sid = signal_count
                    signal_count += 1
                    x_signal_map[(g, pin_i)] = sid
                    extra_signals.append(sid)

        c = self.lib.ll_create()
        if not c:
            raise CoreLoadError("ll_create 失败（内核内存不足）")
        if self.lib.ll_alloc(c, n_gates, signal_count) != 0:
            err = self.last_error(c)
            self.lib.ll_destroy(c)
            raise RuntimeError(f"ll_alloc 失败: {err}")

        for g in gates:
            gi = gate_index[g]
            in_signals = []
            for pin_i in range(len(g.in_pins)):
                if (g, pin_i) in incoming:
                    in_signals.append(incoming[(g, pin_i)])
                else:
                    in_signals.append(x_signal_map[(g, pin_i)])

            arr = (c_int32 * len(in_signals))(*in_signals) if in_signals else (c_int32 * 1)()
            rc = self.lib.ll_set_gate(c, gi, g.gate_type, arr, len(in_signals), gi)
            if rc != 0:
                err = self.last_error(c)
                self.lib.ll_destroy(c)
                raise RuntimeError(err)

        for sid in extra_signals:
            self.lib.ll_set_signal(c, sid, SIG_X)

        # 输入门 / 常量初值
        for g in gates:
            gi = gate_index[g]
            if g.gate_type == G_IN:
                self.lib.ll_set_signal(c, gi, 1 if g.value_text == "1" else 0)
            elif g.gate_type == G_C0:
                self.lib.ll_set_signal(c, gi, SIG_0)
            elif g.gate_type == G_C1:
                self.lib.ll_set_signal(c, gi, SIG_1)

        if self.lib.ll_compile(c) != 0:
            err = self.last_error(c)
            self.lib.ll_destroy(c)
            raise RuntimeError(err)

        self.lib.ll_evaluate(c)
        return c, gate_index, incoming

    # ---- 便捷入口（旧接口保留） ----
    def run(self, gates, wires, tick_count=1):
        """编译 + 跑 tick_count 拍，返回 {gate_index: 输出字符串}。"""
        if not gates:
            return {}
        c, gate_index, _incoming = self.build(gates, wires)
        try:
            self.lib.ll_tick(c, max(1, int(tick_count)))
            n = int(self.lib.ll_signal_count(c))
            buf = (c_uint8 * max(1, n))()
            copied = int(self.lib.ll_snapshot(c, buf, n))
            result = {}
            for g in gates:
                gi = gate_index[g]
                if g.gate_type == G_SEG7:
                    result[gi] = "?"
                    continue
                val = int(buf[gi]) if gi < copied else SIG_X
                result[gi] = SIG_TEXT.get(val, "?")
            return result
        finally:
            self.lib.ll_destroy(c)

    def run_once(self, gates, wires):
        """跑一次组合求值，返回 (gate_out_dict, wire_sig_dict)。"""
        if not gates:
            return {}, {}
        c, gate_index, _incoming = self.build(gates, wires)
        try:
            for g in gates:
                gi = gate_index[g]
                if g.gate_type == G_IN:
                    self.lib.ll_set_signal(c, gi, 1 if g.value_text == "1" else 0)
                elif g.gate_type == G_C0:
                    self.lib.ll_set_signal(c, gi, SIG_0)
                elif g.gate_type == G_C1:
                    self.lib.ll_set_signal(c, gi, SIG_1)
            self.lib.ll_evaluate(c)

            n = int(self.lib.ll_signal_count(c))
            buf = (c_uint8 * max(1, n))()
            copied = int(self.lib.ll_snapshot(c, buf, n))
            gate_out = {
                gate_index[g]: (int(buf[gate_index[g]]) if gate_index[g] < copied else SIG_X)
                for g in gates
            }
            wire_sig = {}
            for w in wires:
                sg = w.src_pin.gate
                wire_sig[w] = gate_out.get(gate_index[sg], SIG_X) if sg in gate_index else SIG_X
            return gate_out, wire_sig
        finally:
            self.lib.ll_destroy(c)

    def tick(self, gates, wires):
        """单次求值兼容入口（状态不保留；持久状态请用 SimulationSession）。"""
        return self.run_once(gates, wires)

    def run_vectors(self, gates, wires, vectors):
        """批量向量求值：建一次内核，每帧 set_input_batch + evaluate + snapshot。

        :param vectors: list[dict{GateItem: 0/1}]，只设置 dict 中出现的输入门。
        :return: list[dict[gate_index, int]]，每帧所有门的信号值（SIG_0..SIG_Z）。
        """
        if not gates:
            return []
        c, gate_index, _incoming = self.build(gates, wires)
        try:
            n = int(self.lib.ll_signal_count(c))
            buf = (c_uint8 * max(1, n))()
            gate_ids = list(gate_index.values())
            results = []
            for vector in vectors:
                ids = []
                vals = []
                for g, value in vector.items():
                    gi = gate_index.get(g)
                    if gi is None:
                        continue
                    iv = int(value)
                    if iv < 0 or iv > SIG_Z:
                        raise ValueError(f"无效的信号值 {value!r}，应为 0..3")
                    ids.append(gi)
                    vals.append(iv)
                if ids:
                    arr_ids = (c_int32 * len(ids))(*ids)
                    arr_vals = (c_uint8 * len(vals))(*vals)
                    if self.lib.ll_set_input_batch(c, arr_ids, arr_vals, len(ids)) != 0:
                        raise RuntimeError(self.last_error(c))
                if self.lib.ll_evaluate(c) != 0:
                    raise RuntimeError(self.last_error(c))
                copied = int(self.lib.ll_snapshot(c, buf, n))
                results.append({gi: (int(buf[gi]) if gi < copied else SIG_X) for gi in gate_ids})
            return results
        finally:
            self.lib.ll_destroy(c)


def _structure_fingerprint(gates, wires):
    """结构与对象身份指纹：结构不变时可复用已编译内核。"""
    gate_key = tuple(
        (id(g), int(g.gate_type), len(g.in_pins)) for g in gates
    )
    wire_key = tuple(
        (
            id(w),
            id(w.src_pin.gate),
            int(getattr(w.src_pin, "index", 0)),
            id(w.dst_pin.gate),
            int(getattr(w.dst_pin, "index", 0)),
        )
        for w in wires
    )
    return (gate_key, wire_key)


class SimulationSession:
    """持久化仿真会话：保持 DFF/JK 等状态，可多次 tick。"""

    def __init__(self, sim: SimBridge):
        self.sim = sim
        self.handle = None
        self.gates = None
        self.wires = None
        self.gate_index = None
        self.incoming = None
        self.in_sig = {}
        self._built = False
        self._fingerprint = None
        self._signal_count = 0
        self._snap_buf = None

    # ---- 生命周期 ----
    def rebuild(self, gates, wires):
        """销毁并按当前电路重建内核（时序状态重置）。"""
        self.destroy()
        self.gates = list(gates)
        self.wires = list(wires)
        self._fingerprint = _structure_fingerprint(self.gates, self.wires)
        if not self.gates:
            self._built = False
            return
        c, gate_index, incoming = self.sim.build(self.gates, self.wires)
        self.handle = c
        self.gate_index = gate_index
        self.incoming = incoming
        self._signal_count = int(self.sim.lib.ll_signal_count(c))
        self._snap_buf = (c_uint8 * max(1, self._signal_count))()
        self._built = True
        self._push_inputs()
        self.sim.lib.ll_evaluate(c)

    def ensure(self, gates, wires):
        """结构指纹不变则只重新求值（不重建、不丢时序状态），否则 rebuild。

        返回与 evaluate() 相同的 (gate_out, wire_sig)。
        """
        gates = list(gates)
        wires = list(wires)
        fingerprint = _structure_fingerprint(gates, wires)
        if self._built and self.handle and fingerprint == self._fingerprint:
            self.gates = gates
            self.wires = wires
            self._push_inputs()
            if self.sim.lib.ll_evaluate(self.handle) != 0:
                raise RuntimeError(self.sim.last_error(self.handle))
            return self._read()
        self.rebuild(gates, wires)
        return self._read()

    # ---- 输入 / 求值 ----
    def _push_inputs(self):
        if not self.handle:
            return
        lib = self.sim.lib
        for g in self.gates:
            gi = self.gate_index[g]
            if g.gate_type == G_IN:
                lib.ll_set_signal(self.handle, gi, 1 if g.value_text == "1" else 0)
            elif g.gate_type == G_C0:
                lib.ll_set_signal(self.handle, gi, SIG_0)
            elif g.gate_type == G_C1:
                lib.ll_set_signal(self.handle, gi, SIG_1)

    def evaluate(self):
        if not self.handle:
            return {}, {}
        self._push_inputs()
        if self.sim.lib.ll_evaluate(self.handle) != 0:
            raise RuntimeError(self.sim.last_error(self.handle))
        return self._read()

    def tick(self, count=1):
        if not self.handle:
            return {}, {}
        self._push_inputs()
        if self.sim.lib.ll_tick(self.handle, max(1, int(count))) != 0:
            raise RuntimeError(self.sim.last_error(self.handle))
        return self._read()

    # ---- 读回 ----
    def _read(self):
        lib = self.sim.lib
        if self._snap_buf is None:
            self._snap_buf = (c_uint8 * max(1, self._signal_count))()
        copied = int(lib.ll_snapshot(self.handle, self._snap_buf, self._signal_count))

        gate_out = {}
        for g in self.gates:
            gi = self.gate_index[g]
            gate_out[gi] = int(self._snap_buf[gi]) if gi < copied else SIG_X

        self.in_sig = {}
        for g in self.gates:
            for pin_i, _pin in enumerate(g.in_pins):
                key = (g, pin_i)
                if key in self.incoming:
                    self.in_sig[key] = gate_out.get(self.incoming[key], SIG_X)
                else:
                    self.in_sig[key] = SIG_X

        wire_sig = {}
        for w in self.wires:
            sg = w.src_pin.gate
            wire_sig[w] = gate_out.get(self.gate_index[sg], SIG_X) if sg in self.gate_index else SIG_X
        return gate_out, wire_sig

    def destroy(self):
        if self.handle:
            self.sim.lib.ll_destroy(self.handle)
            self.handle = None
        self._built = False
        self._fingerprint = None
        self._snap_buf = None
        self._signal_count = 0
        self.in_sig = {}
