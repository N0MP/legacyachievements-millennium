// Freestanding harness executing the actual Anniversary bridge core under Unicorn.
#include "tra_live_core.h"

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
void* memmove(void* dst, const void* src, size_t n) {
    volatile unsigned char* p = static_cast<volatile unsigned char*>(dst);
    const volatile unsigned char* q = static_cast<const volatile unsigned char*>(src);
    if (p < q) { for (size_t i = 0; i < n; ++i) p[i] = q[i]; }
    else { for (size_t i = n; i > 0; --i) p[i-1] = q[i-1]; }
    return dst;
}
int memcmp(const void* a, const void* b, size_t n) {
    const volatile unsigned char* p = static_cast<const volatile unsigned char*>(a);
    const volatile unsigned char* q = static_cast<const volatile unsigned char*>(b);
    for (size_t i = 0; i < n; ++i)
        if (p[i] != q[i]) return int(p[i]) - int(q[i]);
    return 0;
}
size_t strlen(const char* s) { size_t n = 0; while (s[n]) ++n; return n; }
int strcmp(const char* a, const char* b) {
    while (*a && *a == *b) { ++a; ++b; }
    return (unsigned char)*a - (unsigned char)*b;
}
void* memchr(const void* s, int c, size_t n) {
    const volatile unsigned char* p = static_cast<const volatile unsigned char*>(s);
    for (size_t i = 0; i < n; ++i)
        if (p[i] == static_cast<unsigned char>(c)) return const_cast<unsigned char*>(p + i);
    return nullptr;
}

static unsigned char heap[1 << 20];
static size_t heapUsed = 0;
void* malloc(size_t n) {
    n = (n + 15) & ~size_t(15);
    if (heapUsed + n > sizeof(heap)) return nullptr;
    void* p = heap + heapUsed;
    heapUsed += n;
    return p;
}
void free(void*) {}
void abort() { for (;;) {} }

// 0..3 region, 4..7 level, 8..27 player area, 28..47 global area,
// 48 dead, 49 death valid, 50 restoring, 51 time trial, 52 save flags,
// 53 save valid, 54 main state, 55 challenges enabled, 56 use memory reader,
// 57 sentinel valid, 58 root matches, 59 player present.
unsigned char tra_test_buffer[256];
uint32_t tra_test_output[8];

static unsigned char game[0x860000];
static unsigned char save[0x17C00];
static unsigned char inst[0x300];
static unsigned char chain[4][0x20];
constexpr uint32_t base = 0x00400000;
constexpr uint32_t saveAddr = 0x20000000;
constexpr uint32_t instAddr = 0x21000000;
constexpr uint32_t chainAddr = 0x22000000;

static void put32(unsigned char* p, uint32_t v) { memcpy(p, &v, 4); }

static bool readMem(uint32_t addr, void* out, size_t n) {
    auto copy = [&](uint32_t start, unsigned char* data, size_t size) {
        if (addr >= start && addr - start <= size && n <= size - (addr - start)) {
            memcpy(out, data + (addr - start), n);
            return true;
        }
        return false;
    };
    if (copy(base, game, sizeof(game)) || copy(saveAddr, save, sizeof(save)) ||
        copy(instAddr, inst, sizeof(inst))) return true;
    for (int i = 0; i < 4; ++i)
        if (copy(chainAddr + uint32_t(i)*0x100, chain[i], sizeof(chain[i]))) return true;
    return false;
}

static tra::ChallengeTracker* tracker = nullptr;

void tra_test_reset() {
    if (tracker) tracker->~ChallengeTracker();
    heapUsed = 0;
    tracker = new tra::ChallengeTracker();
}

void tra_test_step() {
    if (!tracker) tra_test_reset();
    unsigned char* b = tra_test_buffer;
    int32_t region, level;
    memcpy(&region, b, 4);
    memcpy(&level, b + 4, 4);
    tra::State s{};
    tra::Groups g{false, false, true, b[55] != 0};

    if (b[56]) {
        put32(game + tra::kSave, saveAddr);
        put32(game + tra::kSaveRoot, b[58] ? saveAddr : saveAddr + 4);
        put32(save + 0x17BFC, b[57] ? 0xDEADBEEFu : 0);
        memset(save, 0, 0x20);
        save[0] = b[52];
        save[2] = 0x29; save[3] = 0x0C;
        save[9] = b[51];
        int16_t r = int16_t(region), l = int16_t(level);
        memcpy(save + 0x0A, &r, 2);
        memcpy(save + 0x0C, &l, 2);
        put32(game + (0x8383F4 - base), b[50] ? 0x200000u : 0);
        put32(game + (0x838838 - base), b[54]);
        memcpy(game + tra::kAreaName, b + 28, 20);
        put32(game + tra::kPlayerInstance, b[59] ? instAddr : 0);
        int16_t unit = 7;
        memcpy(inst + 0xB2, &unit, 2);
        unsigned char* entry = game + (0x8AE378 - base) + 2 * 0x5C;
        memset(entry, 0, 0x20);
        put32(entry, 7);
        entry[4] = 2;
        memcpy(entry + 0x0C, b + 8, 20);

        put32(game + tra::kDeathRoot, chainAddr);
        put32(chain[0] + 4, chainAddr + 0x100);
        put32(chain[1], chainAddr + 0x200);
        put32(chain[2] + 0x10, b[49] ? chainAddr + 0x300 : 0);
        put32(chain[3] + 4, b[48] ? 0x10 : 0);
        if (!b[53]) put32(save + 0x17BFC, 0);
        s = tra::ReadState(readMem, base, g);
    } else {
        s.challengeValid = b[53] != 0;
        s.challengeRegion = s.region = region;
        s.level = level;
        tra::CopyName(s.playerArea, reinterpret_cast<char*>(b + 8), 20);
        tra::CopyName(s.area, reinterpret_cast<char*>(b + 28), 20);
        s.dead = b[48] != 0;
        s.deathValid = b[49] != 0;
        s.restoring = b[50] != 0;
        s.timeTrial = b[51] != 0;
        s.saveFlags = b[52];
        s.mainState = b[54];
        s.menu = s.mainState == 6 || tra::IsMenuArea(s.area) || tra::IsMenuArea(s.playerArea);
    }
    uint32_t out = (g.challenges && g.diagnostics) ? tracker->Update(s) : 0;
    tra_test_output[0] = out;
    tra_test_output[1] = tracker->iron;
    tra_test_output[2] = tracker->dead;
    tra_test_output[3] = s.challengeValid;
    tra_test_output[4] = uint32_t(s.level);
    memcpy(tra_test_output + 5, s.playerArea, 12);
}

void tra_test_verify() {
    // Verify signatures against an image supplied by the test at 0x50000000.
    tra::Reader read = [](uint32_t addr, void* out, size_t n) {
        if (addr < 0x50000000u || addr - 0x50000000u + n > 0x860000u) return false;
        memcpy(out, reinterpret_cast<const void*>(addr), n);
        return true;
    };
    uint32_t ok = 0, total = 0;
    for (const auto& s : kTraSignatures) {
        ++total;
        if (tra::Match(read, 0x50000000u, s)) ++ok;
    }
    tra_test_output[0] = ok;
    tra_test_output[1] = total;
}
}

void* operator new(size_t n) { return malloc(n); }
void* operator new[](size_t n) { return malloc(n); }
void operator delete(void* p) noexcept { free(p); }
void operator delete[](void* p) noexcept { free(p); }
void operator delete(void* p, size_t) noexcept { free(p); }
void operator delete[](void* p, size_t) noexcept { free(p); }
