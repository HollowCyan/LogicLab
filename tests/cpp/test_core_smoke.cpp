// test_core_smoke.cpp - C ABI smoke test for the LogicLab simulation core.
// Builds a half adder through the public C ABI and checks 4-value semantics.
#include "logiclab_core.h"

#include <cstdio>
#include <cstring>

static int failures = 0;

#define CHECK(cond)                                                            \
    do {                                                                       \
        if (!(cond)) {                                                         \
            std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);       \
            ++failures;                                                        \
        }                                                                      \
    } while (0)

int main() {
    CHECK(std::strcmp(ll_version(), "4.1.0") == 0);

    Circuit* c = ll_create();
    CHECK(c != nullptr);
    if (!c) return 1;

    // gates: 0 = IN A, 1 = IN B, 2 = XOR(A,B) -> S, 3 = AND(A,B) -> C
    // signals: 0 = A, 1 = B, 2 = S, 3 = C
    CHECK(ll_alloc(c, 4, 4) == 0);
    const int32_t none[1] = {0};
    CHECK(ll_set_gate(c, 0, G_IN, none, 0, 0) == 0);
    CHECK(ll_set_gate(c, 1, G_IN, none, 0, 1) == 0);
    const int32_t xor_in[2] = {0, 1};
    CHECK(ll_set_gate(c, 2, G_XOR, xor_in, 2, 2) == 0);
    const int32_t and_in[2] = {0, 1};
    CHECK(ll_set_gate(c, 3, G_AND, and_in, 2, 3) == 0);
    CHECK(ll_compile(c) == 0);

    const int expected[4][2] = { {0, 0}, {1, 0}, {1, 0}, {0, 1} };
    for (int a = 0; a <= 1; ++a) {
        for (int b = 0; b <= 1; ++b) {
            CHECK(ll_set_signal(c, 0, (uint8_t)a) == 0);
            CHECK(ll_set_signal(c, 1, (uint8_t)b) == 0);
            CHECK(ll_evaluate(c) == 0);
            uint8_t s = 9, co = 9;
            CHECK(ll_get_signal(c, 2, &s) == 0);
            CHECK(ll_get_signal(c, 3, &co) == 0);
            CHECK(s == expected[a * 2 + b][0]);
            CHECK(co == expected[a * 2 + b][1]);
        }
    }

    // Unknown state X must propagate through combinational gates (A = X, B = 1).
    CHECK(ll_set_signal(c, 1, SIG_1) == 0);
    CHECK(ll_set_signal(c, 0, SIG_X) == 0);
    CHECK(ll_evaluate(c) == 0);
    uint8_t s = 9, co = 9;
    CHECK(ll_get_signal(c, 2, &s) == 0);
    CHECK(ll_get_signal(c, 3, &co) == 0);
    CHECK(s == SIG_X);
    CHECK(co == SIG_X);

    // Z (high impedance) is treated as unknown by plain gates as well.
    CHECK(ll_set_signal(c, 0, SIG_Z) == 0);
    CHECK(ll_evaluate(c) == 0);
    CHECK(ll_get_signal(c, 2, &s) == 0);
    CHECK(s == SIG_X || s == SIG_Z);

    ll_destroy(c);

    if (failures == 0) {
        std::printf("core_smoke: PASS\n");
        return 0;
    }
    std::printf("core_smoke: %d failure(s)\n", failures);
    return 1;
}
