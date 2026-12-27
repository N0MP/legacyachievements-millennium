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
constexpr int kCount = 24;
constexpr int kChallengeBase = 16;
constexpr int kChallengeCount = 8;

static const char* const kSlugs[kCount] = {
    "prologue", "mediterranean-sea-expedition", "coastal-thailand-expedition",
    "croft-manor-expedition", "southern-mexico-expedition", "jan-mayen-island-expedition",
    "andaman-sea-expedition", "arctic-sea-expedition", "master-survivalist",
    "treasure-collector", "skilled-treasure-collector", "dedicated-treasure-collector",
    "master-treasure-collector", "relic-collector", "dedicated-relic-collector",
    "master-relic-collector",
    "climber", "master-climber",
    "weapons-expert", "weapons-master",
    "grenadier", "master-grenadier",
    "roadkiller", "master-roadkiller"
};

struct Signature { const char* name; uint32_t rva; const char* bytes; bool code; };
// Runtime bytes verified 1x unique against unpacked Steam v1.1 tru.exe.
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

// Optional climbing challenge hooks. A mismatch disables only climbing challenges.
static const Signature kChallengeSignatures[] = {
    {"chimney_jump", 0x35e350, "51568b74240c8d44240750689503000068950300008bcec644241300e8df5b02008bc8e8a8680200807c24070074078386ec040000015e59c3", true},
    {"chimney_reset", 0x35e390, "8b442404c780ec04000000000000c3", true},
    {"chimney_limit", 0x3660d0, "518b44240c8b4c24083908538b580857c644240b00750b8b50043b910c050000742f8b1594f0e7008b52500fb692430800003991ec04000089088b890c050000", true},
    {"chimney_dispatch", 0x385aa2, "6a01568bcfe854ebffff85c0740653ffd083c404", true},
    {"chimney_action_table", 0x4b16ac, "9503000050e3750050e3750090e37500", false},
};

// Optional combat challenge hooks (Adrenaline Headshots, Grenade Multi-Kills, Motorcycle Roadkills).
// Verified 1x unique in unpacked Steam v1.1 tru.exe:
// - check_and_kill_enemy (0x620380): universal enemy alive->dead transition gate
// - death_cause_mapper (0x613b40): maps is_adrenaline_headshot->3, damage_type 4->7 (explosion), 0xE->5 (vehicle)
// - placed_shot_success (0x6e6ca0): unique callee on locked-on Adrenaline Headshot execution
static const Signature kCombatSignatures[] = {
    {"check_and_kill_enemy", 0x220380, "568b7424088b86d002000085c00f84a30000008b088b89ec02000085c90f84930000008b510cd1eaf6d2f6c2010f8483", true},
    {"death_cause_mapper", 0x213b40, "807c2408007406b803000000c3568b7424088b86d002000085c074088b008b80", true},
    {"placed_shot_success", 0x2e6ca0, "566a0b8bf1e8c66e09006a01e81f6d09006a01e8886d090083c40ce8b06d0900668166403fff5e", true},
};

constexpr uint32_t kPlayerRva = 0xa7f094;
constexpr uint32_t kMainStateRva = 0xa7ed60;
constexpr uint32_t kLoadingRva = 0xa7ee48;

constexpr uint32_t kDamageExplosion = 4;
constexpr uint32_t kDamageExplosionAlt = 13;
constexpr uint32_t kDamageVehicle = 14;  // 0xE -> EnemyDeathCause 5 ('vehicle death')
constexpr uint32_t kExplosionBurstWindowMs = 250;
constexpr uint32_t kEnemyDedupWindowMs = 2000;

// Returns the new challenge bits only when the game itself incremented Lara's
// consecutive wall-jump counter during this call.
constexpr uint32_t ClimbEvents(uint32_t before, uint32_t after, bool activePlayer) {
    if (!activePlayer || before >= 5 || after != before + 1) return 0;
    uint32_t out = 0;
    if (after >= 2) out |= 1u << 16;
    if (after >= 4) out |= 1u << 17;
    return out;
}

struct CombatTracker {
    uint32_t headshotKills = 0;
    uint32_t roadkillKills = 0;
    uint32_t maxGrenadeMultikill = 0;

    uint32_t burstStartMs = 0;
    uint32_t burstCount = 0;
    uintptr_t burstEnemies[16] = {};

    uintptr_t recentEnemies[32] = {};
    uint32_t recentTimes[32] = {};
    uint32_t recentWrite = 0;

    constexpr bool IsRecentDuplicate(uintptr_t enemy, uint32_t nowMs) const {
        for (int i = 0; i < 32; ++i) {
            if (recentEnemies[i] == enemy && (nowMs - recentTimes[i]) <= kEnemyDedupWindowMs) {
                return true;
            }
        }
        return false;
    }

    constexpr void RememberKill(uintptr_t enemy, uint32_t nowMs) {
        recentEnemies[recentWrite & 31] = enemy;
        recentTimes[recentWrite & 31] = nowMs;
        ++recentWrite;
    }

    constexpr uint32_t OnEnemyKilled(uintptr_t enemy, uint32_t damageType, bool isAdrenalineHeadshot,
                           uint32_t nowMs, bool activePlayer) {
        if (!activePlayer || enemy < 0x10000) return 0;
        if (IsRecentDuplicate(enemy, nowMs)) return 0;
        RememberKill(enemy, nowMs);

        uint32_t out = 0;
        if (isAdrenalineHeadshot) {
            ++headshotKills;
            if (headshotKills >= 1) out |= 1u << 18;   // weapons-expert
            if (headshotKills >= 10) out |= 1u << 19;  // weapons-master
        }
        if (damageType == kDamageExplosion || damageType == kDamageExplosionAlt) {
            if (burstCount == 0 || (nowMs - burstStartMs) > kExplosionBurstWindowMs) {
                burstStartMs = nowMs;
                burstCount = 0;
            }
            bool inBurst = false;
            for (uint32_t i = 0; i < burstCount && i < 16; ++i) {
                if (burstEnemies[i] == enemy) {
                    inBurst = true;
                    break;
                }
            }
            if (!inBurst && burstCount < 16) {
                burstEnemies[burstCount++] = enemy;
                if (burstCount > maxGrenadeMultikill) maxGrenadeMultikill = burstCount;
            }
            if (burstCount >= 2) out |= 1u << 20;  // grenadier
            if (burstCount >= 3) out |= 1u << 21;  // master-grenadier
        }
        if (damageType == kDamageVehicle) {
            ++roadkillKills;
            if (roadkillKills >= 1) out |= 1u << 22;  // roadkiller
            if (roadkillKills >= 5) out |= 1u << 23;  // master-roadkiller
        }
        return out;
    }
};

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
