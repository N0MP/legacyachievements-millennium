#pragma once
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <functional>
#include <string>
#include <vector>
#include "tra_signatures.h"

namespace tra {
constexpr uint32_t kTimestamp = 0x463F522D;
constexpr uint32_t kImageSize = 0x85F000;
constexpr uint32_t kScanRva = 0x1000;
constexpr uint32_t kScanSize = 0x85A000;

constexpr uint32_t kProfileRoot = 0x8923C4 - 0x400000;
constexpr uint32_t kProfile = 0x89540C - 0x400000;
constexpr uint32_t kSaveRoot = 0x88F370 - 0x400000;
constexpr uint32_t kSave = 0x895404 - 0x400000;
constexpr uint32_t kPlayerInstance = 0x83833C - 0x400000;
constexpr uint32_t kPlayerData = 0x86C90C - 0x400000;
constexpr uint32_t kAreaName = 0x8383FC - 0x400000;
constexpr uint32_t kSuperAction = 0x83848B - 0x400000;
constexpr uint32_t kDeathRoot = 0x86CD28 - 0x400000;

using Reader = std::function<bool(uint32_t, void*, size_t)>;

static const char* const kSlugs[] = {
    "croft_manor", "weapon_master_iii", "weapon_master_i", "weapon_master_ii",
    "peruvian_tomb_raider", "greek_tomb_raider", "egyptian_tomb_raider", "lost_island_tomb_raider",
    "easy_game", "medium_game", "hard_game",
    "croft_manor_speed_run", "peruvian_speed_run", "greek_speed_run", "egyptian_speed_run", "lost_island_speed_run",
    "iron_raider_peru", "iron_raider_greece", "iron_raider_egypt", "iron_raider_lost_island", "slayer_ii", "slayer_iii", "slayer_iv", "central_shaft_survivor"
};
constexpr int kCount = 24;

struct Groups {
    bool profile = false;
    bool weapons = false;
    bool diagnostics = false;
    bool challenges = false;
};

inline uint32_t U32(const uint8_t* p) {
    uint32_t v;
    std::memcpy(&v, p, 4);
    return v;
}
inline uint16_t U16(const uint8_t* p) {
    uint16_t v;
    std::memcpy(&v, p, 2);
    return v;
}

inline bool Match(const Reader& read, uint32_t base, const TraSignature& s) {
    uint8_t buf[256];
    return s.size <= sizeof(buf) && read(base + s.rva, buf, s.size) && std::memcmp(buf, s.bytes, s.size) == 0;
}

inline bool GroupMatches(const Reader& read, uint32_t base, const char* group) {
    for (const auto& s : kTraSignatures)
        if (std::strcmp(s.group, group) == 0 && !Match(read, base, s)) return false;
    return true;
}

inline size_t CountMatches(const std::vector<uint8_t>& image, const TraSignature& s, size_t* first) {
    size_t count = 0;
    auto it = image.begin();
    while (it != image.end()) {
        it = std::search(it, image.end(), s.bytes, s.bytes + s.size);
        if (it == image.end()) break;
        if (!count && first) *first = size_t(it - image.begin());
        ++count;
        ++it;
    }
    return count;
}

inline Groups Verify(const Reader& read, uint32_t base, const std::vector<uint8_t>& image,
                     const std::function<void(const TraSignature&, bool)>& report = {}) {
    Groups g{true, true, true, true};
    for (const auto& s : kTraSignatures) {
        size_t first = 0;
        bool ok = Match(read, base, s) && CountMatches(image, s, &first) == 1 && first + kScanRva == s.rva;
        if (report) report(s, ok);
        if (!ok) {
            if (!std::strcmp(s.group, "profile")) g.profile = false;
            else if (!std::strcmp(s.group, "weapons")) g.weapons = false;
            else if (!std::strcmp(s.group, "challenges")) g.challenges = false;
            else g.diagnostics = false;
        }
    }
    return g;
}

inline bool Ptr(const Reader& read, uint32_t addr, uint32_t& out) {
    out = 0;
    return addr >= 0x10000 && read(addr, &out, 4) && out >= 0x10000 && out < 0xFFFF0000u;
}

struct State {
    bool profileValid = false;
    bool weaponsValid = false;
    uint8_t profile[0x34C] = {};
    bool magnums = false, uzis = false, shotgun = false;
    bool regionValid = false;
    int region = -1;
    char area[21] = {};
    bool deathValid = false, dead = false;
    bool superActionValid = false, superAction = false;
    uint32_t unlocked = 0;
    bool challengeValid = false;
    bool timeTrial = false;
    bool restoring = false;
    bool menu = false;
    uint8_t saveFlags = 0;
    int challengeRegion = -1;
    int level = -1;
    int mainState = 0;
    char playerArea[21] = {};
};

inline void ReadChallenge(const Reader& read, uint32_t base, const Groups& g, State& s);
inline bool SameChallenge(const State& a, const State& b);

inline uint32_t EvaluateProfile(const uint8_t* p) {
    if (U16(p + 2) != 0x0C29) return 0;
    uint32_t difficulty = U32(p + 0x20);
    auto e = [&](int i) { return p + 0x164 + i * 0x18; };
    uint32_t out = 0;
    auto set = [&](int i, bool v) { if (v) out |= 1u << i; };
    set(0, e(0)[3] || e(5)[3]);

    // Profile entries: 0..4 chapter summaries; 5..19 individual levels.
    static const int first[5] = {5, 6, 10, 14, 17};
    static const int last[5] = {5, 9, 13, 16, 19};
    static const int artifacts[5] = {0, 8, 10, 9, 9};
    for (int c = 0; c < 5; ++c) {
        int a = 0, r = 0;
        bool tt = true;
        for (int i = first[c]; i <= last[c]; ++i) {
            a += e(i)[1];
            r += e(i)[2];
            tt = tt && U32(e(i) + 4) != 0;
        }
        a = std::max(a, int(e(c)[1]));
        r = std::max(r, int(e(c)[2]));
        if (c > 0) set(3 + c, a >= artifacts[c] && r >= 2);
        set(11 + c, U32(e(c) + 4) != 0 || tt);
    }
    bool done = (p[0] & 0x40) || p[0x347] || e(4)[3] || e(19)[3];
    if (done && difficulty <= 2) {
        set(8, true);
        set(9, difficulty >= 1);
        set(10, difficulty >= 2);
    }
    return out;
}

inline bool ValidProfile(const uint8_t* p) {
    return U16(p + 2) == 0x0C29 && U32(p + 0x20) <= 2;
}

#include "tra_challenges.h"

inline State ReadOnce(const Reader& read, uint32_t base, const Groups& g) {
    State s{};
    if (g.profile) {
        uint32_t p = 0, root = 0;
        if (Ptr(read, base + kProfile, p) && Ptr(read, base + kProfileRoot, root) && p == root &&
            read(p, s.profile, sizeof(s.profile)) && ValidProfile(s.profile)) {
            s.profileValid = true;
            s.unlocked = EvaluateProfile(s.profile);
        } else {
            std::memset(s.profile, 0, sizeof(s.profile));
        }
    }

    uint32_t save = 0, saveRoot = 0, sentinel = 0;
    bool saveValid = (g.weapons || g.diagnostics) &&
        Ptr(read, base + kSave, save) && Ptr(read, base + kSaveRoot, saveRoot) && save == saveRoot &&
        read(save + 0x17BFC, &sentinel, 4) && sentinel == 0xDEADBEEFu;

    if (g.weapons && saveValid) {
        uint32_t inst = 0, data = 0, owner = 0;
        if (Ptr(read, base + kPlayerInstance, inst) && Ptr(read, base + kPlayerData, data) &&
            read(inst + 0x23C, &owner, 4) && owner >= 0x10000 && owner + 0x70 == data) {
            uint32_t mag = 0, uzi = 0, shot = 0;
            if (read(data + 0x3F4, &mag, 4) && read(data + 0x3FC, &uzi, 4) && read(data + 0x40C, &shot, 4)) {
                s.weaponsValid = true;
                s.magnums = mag != 0;
                s.uzis = uzi != 0;
                s.shotgun = shot != 0;
                if (s.shotgun) s.unlocked |= 1u << 1;
                if (s.magnums) s.unlocked |= 1u << 2;
                if (s.uzis) s.unlocked |= 1u << 3;
            }
        }
    }

    if (g.diagnostics) {
        int16_t region = 0;
        if (saveValid && read(save + 0x0A, &region, 2)) {
            s.regionValid = true;
            s.region = region;
        }
        char area[20] = {};
        if (read(base + kAreaName, area, sizeof(area))) {
            for (int i = 0; i < 20 && area[i]; ++i) {
                unsigned char c = static_cast<unsigned char>(area[i]);
                if (c < 0x20 || c > 0x7e) break;
                s.area[i] = char(c);
            }
        }
        uint8_t super = 0;
        if (read(base + kSuperAction, &super, 1)) {
            s.superActionValid = true;
            s.superAction = super != 0;
        }
        uint32_t a = 0, b = 0, c = 0, d = 0, state = 0;
        if (Ptr(read, base + kDeathRoot, a) && Ptr(read, a + 4, b) && Ptr(read, b, c) &&
            Ptr(read, c + 0x10, d) && read(d + 4, &state, 4)) {
            s.deathValid = true;
            s.dead = state == 0x10;
        }
    }
    ReadChallenge(read, base, g, s);
    return s;
}

inline State ReadState(const Reader& read, uint32_t base, const Groups& g) {
    State a{}, b{};
    for (int attempt = 0; attempt < 3; ++attempt) {
        a = ReadOnce(read, base, g);
        b = ReadOnce(read, base, g);
        bool profileSame = a.profileValid == b.profileValid && a.weaponsValid == b.weaponsValid &&
            a.unlocked == b.unlocked && std::memcmp(a.profile, b.profile, sizeof(a.profile)) == 0;
        bool challengeSame = SameChallenge(a, b);
        if (profileSame && (challengeSame || attempt == 2)) {
            if (!challengeSame) {
                b.challengeValid = false;
                if ((a.deathValid && a.dead) || (b.deathValid && b.dead)) {
                    b.deathValid = true;
                    b.dead = true;
                }
                b.restoring = a.restoring || b.restoring;
            }
            return b;
        }
    }
    // Do not publish a torn profile or weapon state.
    b.profileValid = false;
    b.weaponsValid = false;
    b.unlocked = 0;
    b.magnums = b.uzis = b.shotgun = false;
    std::memset(b.profile, 0, sizeof(b.profile));
    if (!SameChallenge(a, b)) {
        // Preserve an observed death or restore, but never advance a challenge
        // from an inconsistent snapshot.
        b.challengeValid = false;
        if ((a.deathValid && a.dead) || (b.deathValid && b.dead)) {
            b.deathValid = true;
            b.dead = true;
        }
        b.restoring = a.restoring || b.restoring;
    }
    return b;
}
}  // namespace tra
