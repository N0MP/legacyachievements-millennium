#pragma once
#include <cstdint>
#include <cstddef>
#include <cstring>

namespace tru {
constexpr uint32_t kTimestamp = 0x4947e5d6;
constexpr uint32_t kImageSize = 0x00e8a000;
constexpr uint32_t kTextRva = 0x1000;
constexpr uint32_t kTextSize = 0x43cc5f;
constexpr uint32_t kGameBlockRva = 0x859264;
constexpr uint32_t kLiveArenaRva = 0x859258;
constexpr uint32_t kStatsOffset = 0x3ee10;
constexpr size_t kStatsSize = 0x1a4;
constexpr int kCount = 16;

static const char* const kSlugs[kCount] = {
    "prologue", "mediterranean-sea-expedition", "coastal-thailand-expedition",
    "croft-manor-expedition", "southern-mexico-expedition", "jan-mayen-island-expedition",
    "andaman-sea-expedition", "arctic-sea-expedition", "master-survivalist",
    "treasure-collector", "skilled-treasure-collector", "dedicated-treasure-collector",
    "master-treasure-collector", "relic-collector", "dedicated-relic-collector",
    "master-relic-collector"
};

struct Signature { const char* name; uint32_t rva; const char* bytes; bool code; };
// Runtime bytes published by TRU modding projects for Steam v1.1.
// The supplied on-disk .text section is wrapped by Steam.
static const Signature kSignatures[] = {
    {"game_block_placement", 0x1d41df, "a16492c5008b88900000008b90140100000fb780f4010000", true},
    {"reward_pickup", 0x1db6c1, "8b0d6492c50083c40c85948190ed03000f85a301000009948190ed0300", true},
    {"reward_kind", 0x1db730, "8b0e8b156492c500c1e104", true},
    {"difficulty", 0x2e7710, "a16492c5008b8098ef0300c3", true},
    {"achievement_vtable", 0x4620ec, "80bb7a00", false},
};

inline uint32_t U32(const unsigned char* p) {
    return uint32_t(p[0]) | (uint32_t(p[1]) << 8) | (uint32_t(p[2]) << 16) | (uint32_t(p[3]) << 24);
}
inline unsigned Hex(char c) { return c <= '9' ? unsigned(c - '0') : unsigned(c - 'a' + 10); }
inline size_t Decode(const char* s, unsigned char* out, size_t cap) {
    size_t n = 0;
    while (s[0] && s[1] && n < cap) {
        out[n++] = static_cast<unsigned char>((Hex(s[0]) << 4) | Hex(s[1]));
        s += 2;
    }
    return n;
}
inline size_t CountMatches(const unsigned char* data, size_t size, const unsigned char* pat, size_t n, size_t* first = nullptr) {
    size_t count = 0;
    if (!n || size < n) return 0;
    const unsigned char* p = data;
    const unsigned char* end = data + size - n + 1;
    while (p < end) {
        const void* hit = std::memchr(p, pat[0], size_t(end - p));
        if (!hit) break;
        p = static_cast<const unsigned char*>(hit);
        if (std::memcmp(p, pat, n) == 0) {
            if (!count && first) *first = size_t(p - data);
            if (++count > 1) break;
        }
        ++p;
    }
    return count;
}

struct Snapshot {
    unsigned char head[0x90];
    uint32_t dlc;
    unsigned char stats[kStatsSize];
};
struct State {
    char level[129];
    uint32_t mask, maskHi;
    uint32_t treasures, relics;
    uint32_t treasureRegions[7], relicRegions[7];
    uint32_t difficulty[6], assists;
    bool hardest;
    uint32_t unlocked;
};

inline bool DecodeSnapshot(const Snapshot& s, State& out) {
    if (U32(s.head) != 0x01040a06u) return false;
    if ((unsigned(s.head[10]) | (unsigned(s.head[11]) << 8)) != 0x0c2cu) return false;
    if (s.dlc != 0) return false;
    State st{};
    size_t i = 0;
    for (; i < 128 && s.head[0x10 + i]; ++i) {
        unsigned char c = s.head[0x10 + i];
        if (c < 0x20 || c > 0x7e) return false;
        st.level[i] = char(c);
    }
    st.level[i] = 0;
    auto at = [&](uint32_t off) -> uint32_t { return U32(s.stats + (off - kStatsOffset)); };
    st.mask = at(0x3ee10);
    st.maskHi = at(0x3ee14);
    st.treasures = at(0x3eed0);
    st.relics = at(0x3ef10);
    if (st.treasures > 179 || st.relics > 6) return false;
    uint32_t ts = 0, rs = 0;
    for (uint32_t j = 0; j < 7; ++j) {
        st.treasureRegions[j] = at(0x3eed4 + 4 * j);
        st.relicRegions[j] = at(0x3ef14 + 4 * j);
        if (st.treasureRegions[j] > 179 || st.relicRegions[j] > 6) return false;
        ts += st.treasureRegions[j];
        rs += st.relicRegions[j];
    }
    if (ts != st.treasures || rs != st.relics) return false;
    if (at(0x3ef0c) != st.treasures || at(0x3ef4c) != st.relics) return false;
    st.hardest = true;
    for (uint32_t j = 0; j < 6; ++j) {
        st.difficulty[j] = at(0x3ef98 + 4 * j);
        if (st.difficulty[j] != 2) st.hardest = false;
    }
    st.assists = at(0x3efb0);
    st.hardest = st.hardest && st.assists == 0;
    static const int bits[8] = {4, 3, 5, 6, 7, 8, 9, 10};
    for (int j = 0; j < 8; ++j)
        if (st.mask & (1u << bits[j])) st.unlocked |= 1u << j;
    auto set = [&](int j, bool v) { if (v) st.unlocked |= 1u << j; };
    set(8, (st.mask & (1u << 11)) || ((st.mask & (1u << 10)) && st.hardest));
    set(9, st.treasures >= 10);
    set(10, st.treasures >= 50);
    set(11, st.treasures >= 100);
    set(12, st.treasures >= 179);
    set(13, st.relics >= 1);
    set(14, st.relics >= 3);
    set(15, st.relics >= 6);
    out = st;
    return true;
}
}  // namespace tru
