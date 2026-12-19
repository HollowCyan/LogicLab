// logiclab_core.h - LogicLab simulation core C ABI (core v4)
//
// 纯 C ABI：Python(ctypes) / C++ 自检 / 第三方工具共用。
// 约定：
//   * 桥接层令 out_sig == gate_index，因此 ll_snapshot 的下标即 gate_index；
//   * G_IN / G_CLOCK 由外部或内核驱动，组合求值不会覆盖其电平；
//   * 未连接的输入信号为 SIG_X，三态为 SIG_Z；
//   * ll_version() 返回与 Python 包一致的版本串。
#pragma once

#include <cstdint>

#ifdef _WIN32
#  ifdef LOGICLAB_CORE_EXPORTS
#    define LL_API __declspec(dllexport)
#  else
#    define LL_API __declspec(dllimport)
#  endif
#else
#  define LL_API __attribute__((visibility("default")))
#endif

extern "C" {

enum SignalValue : uint8_t {
    SIG_0 = 0, SIG_1 = 1, SIG_X = 2, SIG_Z = 3,
};

enum GateType : uint8_t {
    G_AND = 0, G_OR = 1, G_NOT = 2, G_NAND = 3,
    G_NOR = 4, G_XOR = 5, G_XNOR = 6,
    G_IN = 7, G_OUT = 8, G_C0 = 9, G_C1 = 10,
    G_DFF = 11, G_CLOCK = 12,
    G_BUF = 13, G_PROBE = 14,
    G_TRI = 15, G_MUX = 16, G_SR = 17, G_JK = 18, G_SEG7 = 19,
    // Extended modules (kept for compatibility with the example library)
    G_RAM4 = 20, G_COUNTER = 21, G_SHIFTER = 22, G_ALU = 23,
    G_REGFILE = 24, G_DECODER = 25, G_ENCODER = 26,
};

// Opaque handle
typedef struct Circuit Circuit;

// ---- Lifecycle -------------------------------------------------------------
LL_API Circuit* ll_create();
LL_API void ll_destroy(Circuit* c);

// ---- Construction ----------------------------------------------------------
LL_API int ll_alloc(Circuit* c, int32_t gate_count, int32_t signal_count);
LL_API int ll_set_gate(Circuit* c, int32_t gate_id, uint8_t type,
                       const int32_t* input_signals, uint8_t input_count,
                       int32_t output_signal);
LL_API int ll_compile(Circuit* c);

// ---- Simulation ------------------------------------------------------------
LL_API int ll_set_signal(Circuit* c, int32_t signal_id, uint8_t value);
LL_API int ll_set_input_batch(Circuit* c, const int32_t* signal_ids,
                              const uint8_t* values, int32_t count);
LL_API int ll_evaluate(Circuit* c);
// count 拍：每拍 时钟翻转 -> 组合求值 -> 时序采样 -> 提交 -> 受影响组合重算。
LL_API int ll_tick(Circuit* c, int32_t count);
// 回到上电状态：信号全 X，G_CLOCK=0，时序 Q=0。
LL_API int ll_reset(Circuit* c);

// ---- Readback --------------------------------------------------------------
LL_API int ll_get_signal(Circuit* c, int32_t signal_id, uint8_t* out);
LL_API int ll_get_gate_out(Circuit* c, int32_t gate_id, uint8_t* out);
// 一次拷贝 min(cap, signal_count) 个信号值，返回实际拷贝数。
LL_API int32_t ll_snapshot(Circuit* c, uint8_t* out, int32_t cap);
LL_API int32_t ll_signal_count(Circuit* c);

// ---- Diagnostics -----------------------------------------------------------
LL_API const char* ll_last_error(Circuit* c);
LL_API const char* ll_version();

} // extern "C"
