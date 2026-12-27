// Freestanding entry points for executing the portable decoder under Unicorn.
#include "tru_live_core.h"

extern "C" {
void* memset(void* dst, int c, size_t n) {
    volatile unsigned char* p = static_cast<volatile unsigned char*>(dst);
    for (size_t i = 0; i < n; ++i) p[i] = static_cast<unsigned char>(c);
    return dst;
}
void* memcpy(void* dst, const void* src, size_t n) {
    volatile unsigned char* p = static_cast<volatile unsigned char*>(dst);
    const volatile unsigned char* q = static_cast<const volatile unsigned char*>(src);
    for (size_t i = 0; i < n; ++i) p[i] = q[i];
    return dst;
}
int memcmp(const void* a, const void* b, size_t n) {
    const volatile unsigned char* p = static_cast<const volatile unsigned char*>(a);
    const volatile unsigned char* q = static_cast<const volatile unsigned char*>(b);
    for (size_t i = 0; i < n; ++i)
        if (p[i] != q[i]) return int(p[i]) - int(q[i]);
    return 0;
}
void* memchr(const void* s, int c, size_t n) {
    const volatile unsigned char* p = static_cast<const volatile unsigned char*>(s);
    for (size_t i = 0; i < n; ++i)
        if (p[i] == static_cast<unsigned char>(c)) return const_cast<unsigned char*>(p + i);
    return nullptr;
}

// Input/output buffer shared with the emulator.
unsigned char tru_test_buffer[1024];

void tru_test_decode() {
    tru::Snapshot s{};
    memcpy(&s, tru_test_buffer, sizeof(s));
    tru::State st{};
    uint32_t result[5] = {};
    if (tru::DecodeSnapshot(s, st)) {
        result[0] = 1;
        result[1] = st.unlocked;
        result[2] = st.treasures;
        result[3] = st.relics;
        result[4] = unsigned(st.hardest);
    }
    memcpy(tru_test_buffer + 768, result, sizeof(result));
}

void tru_test_scan() {
    unsigned char data[] = {1, 2, 3, 4, 1, 2, 3};
    unsigned char pat[] = {1, 2, 3};
    size_t first = 99;
    unsigned char ok = 1;
    if (tru::CountMatches(data, 4, pat, 3, &first) != 1 || first != 0) ok = 0;
    if (tru::CountMatches(data, sizeof(data), pat, 3) != 2) ok = 0;
    pat[0] = 9;
    if (tru::CountMatches(data, sizeof(data), pat, 3) != 0) ok = 0;
    tru_test_buffer[768] = ok;
}
}
