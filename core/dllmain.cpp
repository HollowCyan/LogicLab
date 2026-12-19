// dllmain.cpp - LogicLab simulation core v4
//
// 设计要点：
//   * 拓扑 O(V+E)：compile 时建立 signal -> 源门 / signal -> 目标门 两个索引；
//   * 进入时序门的边不建（允许 DFF 反馈），只有真正的组合环才报错；
//   * tick 顺序：prev 快照 -> 时钟翻转 -> 组合求值 -> 时序采样 -> 提交 ->
//     从受影响的拓扑位次起重算组合；
//   * 时序边沿检测使用「时钟输入信号」的 prev/cur，而不是 Q 的旧值；
//   * ll_snapshot 一次拷贝所有信号，桥接层约定 out_sig == gate_index。
#include "logiclab_core.h"

#include <climits>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <new>
#include <string>
#include <vector>

namespace {

constexpr const char* kCoreVersion = "4.1.0";
constexpr int kMaxInputs = 64;

inline bool is_x(uint8_t v) { return v == SIG_X || v == SIG_Z; }

inline bool is_sequential_type(uint8_t t) {
    return t == G_DFF || t == G_SR || t == G_JK ||
           t == G_COUNTER || t == G_SHIFTER || t == G_REGFILE;
}

// 返回时钟输入在 gate_inputs 中的下标，无时钟语义返回 -1。
// DFF / JK 的 CLK 是最后一个输入；COUNTER / SHIFTER 沿用旧接口布局。
inline int clock_index(uint8_t t, uint8_t n) {
    if (t == G_DFF || t == G_JK) return n >= 2 ? (int)n - 1 : -1;
    if (t == G_COUNTER) return n >= 1 ? 0 : -1;
    if (t == G_SHIFTER) return n >= 2 ? 1 : -1;
    return -1;
}

// ---- 组合门求值（无状态） --------------------------------------------------
static uint8_t gate_eval(uint8_t type, const uint8_t* in, uint8_t n) {
    switch (type) {
    case G_C0: return SIG_0;
    case G_C1: return SIG_1;
    case G_IN:
    case G_OUT:
    case G_BUF:
    case G_PROBE:
        return n ? in[0] : (uint8_t)SIG_X;
    case G_TRI:
        if (n < 2) return SIG_Z;
        if (in[1] == SIG_0) return SIG_Z;
        if (is_x(in[1])) return SIG_X;
        return in[0];
    case G_NOT:
        if (n < 1 || is_x(in[0])) return SIG_X;
        return in[0] ? SIG_0 : SIG_1;
    case G_AND: {
        if (n == 0) return SIG_X;
        for (uint8_t i = 0; i < n; ++i) {
            if (in[i] == SIG_0) return SIG_0;
            if (is_x(in[i])) {
                for (uint8_t j = (uint8_t)(i + 1); j < n; ++j)
                    if (in[j] == SIG_0) return SIG_0;
                return SIG_X;
            }
        }
        return SIG_1;
    }
    case G_OR: {
        if (n == 0) return SIG_X;
        for (uint8_t i = 0; i < n; ++i) {
            if (in[i] == SIG_1) return SIG_1;
            if (is_x(in[i])) {
                for (uint8_t j = (uint8_t)(i + 1); j < n; ++j)
                    if (in[j] == SIG_1) return SIG_1;
                return SIG_X;
            }
        }
        return SIG_0;
    }
    case G_NAND: {
        uint8_t a = gate_eval(G_AND, in, n);
        return (a == SIG_X) ? SIG_X : (a ? SIG_0 : SIG_1);
    }
    case G_NOR: {
        uint8_t o = gate_eval(G_OR, in, n);
        return (o == SIG_X) ? SIG_X : (o ? SIG_0 : SIG_1);
    }
    case G_XOR: {
        if (n == 0) return SIG_X;
        bool has_x = false;
        uint8_t ones = 0;
        for (uint8_t i = 0; i < n; ++i) {
            if (is_x(in[i])) has_x = true;
            else if (in[i] == SIG_1) ++ones;
        }
        if (has_x) return SIG_X;
        return (ones & 1) ? SIG_1 : SIG_0;
    }
    case G_XNOR: {
        uint8_t x = gate_eval(G_XOR, in, n);
        return (x == SIG_X) ? SIG_X : (x ? SIG_0 : SIG_1);
    }
    case G_MUX:
        if (n < 3) return SIG_X;
        if (is_x(in[2])) return SIG_X;
        return in[2] ? in[1] : in[0];
    case G_SEG7:
        return SIG_X;
    // ---- Extended modules: 保留旧版简化语义，避免示例库回归 ----
    case G_ALU: {
        if (n < 9) return SIG_X;
        uint8_t a = in[0], b = in[4], op = in[8];
        if (is_x(a) || is_x(b) || is_x(op)) return SIG_X;
        if (op == SIG_0) return (a | b) & 1 ? SIG_1 : SIG_0;  // OR
        return (a & b) ? SIG_1 : SIG_0;                       // AND default
    }
    case G_DECODER:
        if (n < 2) return SIG_X;
        if (is_x(in[0]) || is_x(in[1])) return SIG_X;
        return SIG_1;
    default:
        return SIG_X;
    }
}

// ---- 时序门次态 ------------------------------------------------------------
// clk_prev / clk_cur 是「时钟输入信号」上一拍与本拍的电平。
static uint8_t seq_eval(uint8_t type, const uint8_t* in, uint8_t n, uint8_t q,
                        uint8_t clk_prev, uint8_t clk_cur) {
    const bool rising = (clk_prev != SIG_1 && clk_cur == SIG_1);
    switch (type) {
    case G_DFF:
        if (n < 2) return q;
        return rising ? in[0] : q;
    case G_SR:
        if (n < 2) return q;
        if (is_x(in[0]) || is_x(in[1])) return SIG_X;
        if (in[0] == SIG_1 && in[1] == SIG_1) return SIG_X;
        if (in[0] == SIG_1) return SIG_1;
        if (in[1] == SIG_1) return SIG_0;
        return q;
    case G_JK:
        if (n < 3) return q;
        if (rising) {
            if (is_x(in[0]) || is_x(in[1])) return SIG_X;
            if (in[0] == SIG_1 && in[1] == SIG_0) return SIG_1;
            if (in[0] == SIG_0 && in[1] == SIG_1) return SIG_0;
            if (in[0] == SIG_1 && in[1] == SIG_1)
                return q == SIG_1 ? SIG_0 : SIG_1;
        }
        return q;
    case G_COUNTER:
        if (n < 1) return q;
        return rising ? (uint8_t)(q == SIG_1 ? SIG_0 : SIG_1) : q;
    case G_SHIFTER:
        if (n < 2) return q;
        return rising ? in[0] : q;
    default:
        return q;
    }
}

}  // namespace

struct Circuit {
    // 门描述
    std::vector<uint8_t> gate_type;
    std::vector<uint8_t> gate_valid;
    std::vector<uint8_t> is_seq;
    std::vector<std::vector<int32_t>> gate_inputs;
    std::vector<int32_t> gate_out_sig;

    // 信号
    std::vector<uint8_t> sig_value;
    std::vector<uint8_t> prev_value;
    std::vector<uint8_t> next_value;

    // 编译后索引
    std::vector<int32_t> sig_src;                 // signal -> 源门（-1 表示无）
    std::vector<std::vector<int32_t>> sig_dests;  // signal -> 读它的门
    std::vector<int32_t> topo_order;
    std::vector<int32_t> topo_pos;
    std::vector<int32_t> seq_gates;
    std::vector<int32_t> clock_gates;
    std::vector<uint8_t> in_buf;                  // 求值暂存（kMaxInputs）

    bool compiled = false;
    std::string err;
    std::mutex mtx;
};

namespace {

inline int32_t signal_count_of(const Circuit* c) {
    return (int32_t)c->sig_value.size();
}

inline bool valid_signal(const Circuit* c, int32_t sid) {
    return sid >= 0 && sid < signal_count_of(c);
}

inline uint8_t read_input(const Circuit* c, int32_t sid) {
    return valid_signal(c, sid) ? c->sig_value[sid] : (uint8_t)SIG_X;
}

// 求值单个组合门（G_IN / G_CLOCK 作为源跳过）。
static void eval_gate(Circuit* c, int32_t g) {
    const uint8_t type = c->gate_type[g];
    const int32_t os = c->gate_out_sig[g];
    uint8_t out = SIG_X;

    switch (type) {
    case G_IN:
    case G_CLOCK:
        return;  // 由外部 / tick 驱动
    case G_C0:
        out = SIG_0;
        break;
    case G_C1:
        out = SIG_1;
        break;
    default: {
        const std::vector<int32_t>& ins = c->gate_inputs[g];
        const uint8_t n = (uint8_t)ins.size();
        for (uint8_t i = 0; i < n; ++i) c->in_buf[i] = read_input(c, ins[i]);
        out = gate_eval(type, c->in_buf.data(), n);
        break;
    }
    }
    if (valid_signal(c, os)) c->sig_value[os] = out;
}

// 从拓扑位置 from 起组合求值（from 之前的门输入没有变化）。
static void eval_comb_from(Circuit* c, size_t from) {
    const size_t total = c->topo_order.size();
    if (from >= total) return;
    for (size_t i = from; i < total; ++i) {
        const int32_t g = c->topo_order[i];
        if (!c->is_seq[g]) eval_gate(c, g);
    }
}

}  // namespace

extern "C" {

Circuit* ll_create() {
    return new (std::nothrow) Circuit();
}

void ll_destroy(Circuit* c) {
    delete c;
}

int ll_alloc(Circuit* c, int32_t gate_count, int32_t signal_count) {
    if (!c || gate_count < 0 || signal_count < 0) return -1;
    std::lock_guard<std::mutex> lk(c->mtx);
    c->gate_type.assign((size_t)gate_count, 0);
    c->gate_valid.assign((size_t)gate_count, 0);
    c->is_seq.assign((size_t)gate_count, 0);
    c->gate_inputs.assign((size_t)gate_count, std::vector<int32_t>());
    c->gate_out_sig.assign((size_t)gate_count, -1);

    c->sig_value.assign((size_t)signal_count, SIG_X);
    c->prev_value.assign((size_t)signal_count, SIG_X);
    c->next_value.assign((size_t)signal_count, SIG_X);

    c->sig_src.clear();
    c->sig_dests.clear();
    c->topo_order.clear();
    c->topo_pos.clear();
    c->seq_gates.clear();
    c->clock_gates.clear();
    c->compiled = false;
    c->err.clear();
    return 0;
}

int ll_set_gate(Circuit* c, int32_t gate_id, uint8_t type,
                const int32_t* input_signals, uint8_t input_count,
                int32_t output_signal) {
    if (!c) return -1;
    std::lock_guard<std::mutex> lk(c->mtx);
    if (gate_id < 0 || gate_id >= (int32_t)c->gate_type.size()) {
        c->err = "gate_id out of range";
        return -1;
    }
    if (input_count > kMaxInputs) {
        c->err = "input_count exceeds limit";
        return -1;
    }
    if (input_count > 0 && !input_signals) {
        c->err = "input_signals is null";
        return -1;
    }
    if (!valid_signal(c, output_signal)) {
        c->err = "output_signal out of range";
        return -1;
    }

    c->gate_type[gate_id] = type;
    c->gate_valid[gate_id] = 1;
    c->is_seq[gate_id] = is_sequential_type(type) ? 1 : 0;
    c->gate_out_sig[gate_id] = output_signal;

    std::vector<int32_t>& ins = c->gate_inputs[gate_id];
    if (input_count == 0) {
        ins.clear();
    } else {
        ins.assign(input_signals, input_signals + input_count);
    }

    c->compiled = false;
    c->err.clear();
    return 0;
}

int ll_compile(Circuit* c) {
    if (!c) return -1;
    std::lock_guard<std::mutex> lk(c->mtx);
    const int32_t n = (int32_t)c->gate_type.size();
    const int32_t ns = signal_count_of(c);

    c->sig_src.assign((size_t)ns, -1);
    c->sig_dests.assign((size_t)ns, std::vector<int32_t>());
    c->topo_order.clear();
    c->topo_pos.assign((size_t)n, -1);
    c->seq_gates.clear();
    c->clock_gates.clear();
    c->in_buf.assign(kMaxInputs, SIG_X);
    c->compiled = false;

    int32_t valid_count = 0;
    for (int32_t g = 0; g < n; ++g) {
        if (!c->gate_valid[g]) continue;
        ++valid_count;
        if (c->is_seq[g]) c->seq_gates.push_back(g);
        if (c->gate_type[g] == G_CLOCK) c->clock_gates.push_back(g);
        const int32_t os = c->gate_out_sig[g];
        if (valid_signal(c, os)) c->sig_src[os] = g;
    }

    // 建图：进入时序门的边不建（允许 DFF 反馈），其余进入拓扑。
    std::vector<int32_t> in_deg((size_t)n, 0);
    std::vector<std::vector<int32_t>> adj((size_t)n);
    for (int32_t g = 0; g < n; ++g) {
        if (!c->gate_valid[g]) continue;
        for (int32_t sid : c->gate_inputs[g]) {
            if (!valid_signal(c, sid)) continue;
            const int32_t src = c->sig_src[sid];
            if (src < 0) continue;  // 外部驱动 / 未连接
            c->sig_dests[sid].push_back(g);
            if (c->is_seq[g]) continue;  // 边进入时序门 -> 忽略
            if (src == g) {              // 组合自环
                adj[g].push_back(g);
                ++in_deg[g];
                continue;
            }
            adj[src].push_back(g);
            ++in_deg[g];
        }
    }

    // Kahn 拓扑排序；完整性按有效门数判断。
    std::vector<int32_t> stack;
    stack.reserve((size_t)valid_count);
    for (int32_t g = 0; g < n; ++g)
        if (c->gate_valid[g] && in_deg[g] == 0) stack.push_back(g);

    std::vector<int32_t> order;
    order.reserve((size_t)valid_count);
    while (!stack.empty()) {
        const int32_t g = stack.back();
        stack.pop_back();
        order.push_back(g);
        for (int32_t dst : adj[g]) {
            if (--in_deg[dst] == 0) stack.push_back(dst);
        }
    }

    if ((int32_t)order.size() != valid_count) {
        c->err = "combinational loop detected";
        c->topo_order.clear();
        c->compiled = false;
        return -1;
    }

    c->topo_order = std::move(order);
    for (int32_t i = 0; i < (int32_t)c->topo_order.size(); ++i)
        c->topo_pos[c->topo_order[i]] = i;

    // 上电初值：时钟 0，时序 Q=0。
    for (int32_t g : c->clock_gates) {
        const int32_t os = c->gate_out_sig[g];
        if (valid_signal(c, os)) c->sig_value[os] = SIG_0;
    }
    for (int32_t g : c->seq_gates) {
        const int32_t os = c->gate_out_sig[g];
        if (valid_signal(c, os)) c->sig_value[os] = SIG_0;
    }

    c->compiled = true;
    c->err.clear();
    return 0;
}

int ll_set_signal(Circuit* c, int32_t signal_id, uint8_t value) {
    if (!c) return -1;
    std::lock_guard<std::mutex> lk(c->mtx);
    if (!valid_signal(c, signal_id)) {
        c->err = "signal_id out of range";
        return -1;
    }
    if (value > SIG_Z) {
        c->err = "invalid signal value";
        return -1;
    }
    c->sig_value[signal_id] = value;
    return 0;
}

int ll_set_input_batch(Circuit* c, const int32_t* signal_ids,
                       const uint8_t* values, int32_t count) {
    if (!c || !signal_ids || !values || count < 0) return -1;
    std::lock_guard<std::mutex> lk(c->mtx);
    const int32_t ns = signal_count_of(c);
    for (int32_t i = 0; i < count; ++i) {
        const int32_t sid = signal_ids[i];
        if (sid < 0 || sid >= ns) {
            c->err = "signal_id out of range";
            return -1;
        }
        if (values[i] > SIG_Z) {
            c->err = "invalid signal value";
            return -1;
        }
    }
    for (int32_t i = 0; i < count; ++i) c->sig_value[signal_ids[i]] = values[i];
    return 0;
}

int ll_evaluate(Circuit* c) {
    if (!c) return -1;
    std::lock_guard<std::mutex> lk(c->mtx);
    if (!c->compiled) {
        c->err = "circuit not compiled";
        return -1;
    }
    eval_comb_from(c, 0);
    return 0;
}

int ll_tick(Circuit* c, int32_t count) {
    if (!c) return -1;
    std::lock_guard<std::mutex> lk(c->mtx);
    if (!c->compiled) {
        c->err = "circuit not compiled";
        return -1;
    }
    if (count < 1) count = 1;

    const int32_t ns = signal_count_of(c);
    if ((int32_t)c->prev_value.size() != ns) c->prev_value.assign((size_t)ns, SIG_X);
    if ((int32_t)c->next_value.size() != ns) c->next_value.assign((size_t)ns, SIG_X);

    for (int32_t t = 0; t < count; ++t) {
        // 1) 上一拍快照
        c->prev_value = c->sig_value;

        // 2) 所有时钟同一拍翻转（多时钟同步）
        for (int32_t g : c->clock_gates) {
            const int32_t os = c->gate_out_sig[g];
            if (valid_signal(c, os))
                c->sig_value[os] = (c->sig_value[os] == SIG_1) ? SIG_0 : SIG_1;
        }

        // 3) 组合求值
        eval_comb_from(c, 0);

        // 4) 时序采样（全部用本拍时钟翻转后的输入，统一计算次态）
        int32_t min_affected_pos = INT_MAX;
        for (int32_t g : c->seq_gates) {
            const int32_t os = c->gate_out_sig[g];
            if (!valid_signal(c, os)) continue;

            const std::vector<int32_t>& ins = c->gate_inputs[g];
            const uint8_t cnt = (uint8_t)ins.size();
            for (uint8_t i = 0; i < cnt; ++i) c->in_buf[i] = read_input(c, ins[i]);

            const int clk_i = clock_index(c->gate_type[g], cnt);
            uint8_t clk_prev = SIG_X;
            uint8_t clk_cur = SIG_X;
            if (clk_i >= 0 && clk_i < (int)cnt) {
                const int32_t clk_sid = ins[(size_t)clk_i];
                clk_cur = c->in_buf[clk_i];
                clk_prev = valid_signal(c, clk_sid) ? c->prev_value[clk_sid] : (uint8_t)SIG_X;
            }

            const uint8_t q = c->sig_value[os];
            const uint8_t nq =
                seq_eval(c->gate_type[g], c->in_buf.data(), cnt, q, clk_prev, clk_cur);
            c->next_value[os] = nq;

            if (nq != q) {
                for (int32_t dst : c->sig_dests[os]) {
                    if (dst < 0 || c->is_seq[dst]) continue;
                    const int32_t p = c->topo_pos[dst];
                    if (p >= 0 && p < min_affected_pos) min_affected_pos = p;
                }
            }
        }

        // 5) 提交次态
        for (int32_t g : c->seq_gates) {
            const int32_t os = c->gate_out_sig[g];
            if (valid_signal(c, os)) c->sig_value[os] = c->next_value[os];
        }

        // 6) 从受影响的拓扑位次起重算组合
        if (min_affected_pos != INT_MAX)
            eval_comb_from(c, (size_t)min_affected_pos);
    }
    return 0;
}

int ll_reset(Circuit* c) {
    if (!c) return -1;
    std::lock_guard<std::mutex> lk(c->mtx);
    for (uint8_t& v : c->sig_value) v = SIG_X;
    for (uint8_t& v : c->prev_value) v = SIG_X;
    for (uint8_t& v : c->next_value) v = SIG_X;
    for (int32_t g : c->clock_gates) {
        const int32_t os = c->gate_out_sig[g];
        if (valid_signal(c, os)) c->sig_value[os] = SIG_0;
    }
    for (int32_t g : c->seq_gates) {
        const int32_t os = c->gate_out_sig[g];
        if (valid_signal(c, os)) c->sig_value[os] = SIG_0;
    }
    c->err.clear();
    return 0;
}

int ll_get_signal(Circuit* c, int32_t signal_id, uint8_t* out) {
    if (!c || !out) return -1;
    std::lock_guard<std::mutex> lk(c->mtx);
    if (!valid_signal(c, signal_id)) {
        c->err = "signal_id out of range";
        return -1;
    }
    *out = c->sig_value[signal_id];
    return 0;
}

int ll_get_gate_out(Circuit* c, int32_t gate_id, uint8_t* out) {
    if (!c || !out) return -1;
    std::lock_guard<std::mutex> lk(c->mtx);
    if (gate_id < 0 || gate_id >= (int32_t)c->gate_out_sig.size()) {
        c->err = "gate_id out of range";
        return -1;
    }
    const int32_t os = c->gate_out_sig[gate_id];
    if (!valid_signal(c, os)) {
        c->err = "gate has no output signal";
        return -1;
    }
    *out = c->sig_value[os];
    return 0;
}

int32_t ll_snapshot(Circuit* c, uint8_t* out, int32_t cap) {
    if (!c || !out || cap <= 0) return 0;
    std::lock_guard<std::mutex> lk(c->mtx);
    const int32_t n = signal_count_of(c);
    const int32_t copied = (cap < n) ? cap : n;
    if (copied > 0) std::memcpy(out, c->sig_value.data(), (size_t)copied);
    return copied;
}

int32_t ll_signal_count(Circuit* c) {
    if (!c) return 0;
    std::lock_guard<std::mutex> lk(c->mtx);
    return signal_count_of(c);
}

const char* ll_last_error(Circuit* c) {
    if (!c) return "null circuit";
    return c->err.c_str();
}

const char* ll_version() {
    return kCoreVersion;
}

}  // extern "C"
