#pragma once
// Included by tra_live_core.h inside namespace tra.

inline int RegionOfLevel(int level) {
    if (level >= 1 && level <= 4) return 1;
    if (level >= 5 && level <= 8) return 2;
    if (level >= 9 && level <= 11) return 3;
    if (level >= 12 && level <= 14) return 4;
    return 0;
}
inline int FirstLevel(int region) {
    static const int v[] = {0, 1, 5, 9, 12};
    return region >= 1 && region <= 4 ? v[region] : -1;
}
inline int LastLevel(int region) {
    static const int v[] = {0, 4, 8, 11, 14};
    return region >= 1 && region <= 4 ? v[region] : -1;
}

inline void CopyName(char* out, const char* in, size_t n) {
    std::memset(out, 0, 21);
    for (size_t i = 0; i < n && i < 20 && in[i]; ++i) {
        unsigned char c = static_cast<unsigned char>(in[i]);
        if (c < 0x20 || c > 0x7e) break;
        out[i] = char(c);
    }
}

inline bool IsMenuArea(const char* a) {
    char b[21] = {};
    for (int i = 0; i < 20 && a[i]; ++i)
        b[i] = (a[i] >= 'A' && a[i] <= 'Z') ? char(a[i] - 'A' + 'a') : a[i];
    return !std::strcmp(b, "pu104") || !std::strcmp(b, "gr104") ||
           !std::strcmp(b, "eg104") || !std::strcmp(b, "lc104");
}

inline bool IsStartArea(int region, int level, const std::string& a) {
    if (RegionOfLevel(level) != region || level != FirstLevel(region)) return false;
    switch (region) {
        case 1: return a == "pu1";
        case 2: return a == "gr1" || a == "cn4";
        case 3: return a == "eg1" || a == "cn9";
        case 4: return a == "lc1" || a == "cn8";
    }
    return false;
}

inline void ReadChallenge(const Reader& read, uint32_t base, const Groups& g, State& s) {
    if (!g.challenges || !g.diagnostics) return;
    uint32_t save = 0, root = 0, sentinel = 0, stream = 0, main = 0;
    uint8_t h[0x20] = {};
    if (!read(base + (0x838838 - 0x400000), &main, 4)) return;
    s.mainState = int(main);
    s.menu = main == 6 || IsMenuArea(s.area);
    if (!Ptr(read, base + kSave, save) || !Ptr(read, base + kSaveRoot, root) || save != root ||
        !read(save + 0x17BFC, &sentinel, 4) || sentinel != 0xDEADBEEFu ||
        !read(save, h, sizeof(h)) || U16(h + 2) != 0x0C29 ||
        !read(base + (0x8383F4 - 0x400000), &stream, 4)) return;
    s.challengeValid = true;
    s.saveFlags = h[0];
    s.timeTrial = h[9] != 0;
    s.challengeRegion = int16_t(U16(h + 0x0A));
    s.level = int16_t(U16(h + 0x0C));
    s.restoring = (stream & 0x200000u) != 0;

    // Use only the unit Lara actually occupies. The global area name can refer
    // to a preloaded or previously loaded level during streaming.
    uint32_t inst = 0;
    int16_t unit = 0;
    if (Ptr(read, base + kPlayerInstance, inst) && read(inst + 0xB2, &unit, 2)) {
        for (uint32_t a = 0x8AE378; a < 0x8AE710; a += 0x5C) {
            uint8_t entry[0x20] = {};
            if (!read(base + (a - 0x400000), entry, sizeof(entry))) break;
            if (entry[4] == 2 && int32_t(U32(entry)) == int32_t(unit)) {
                CopyName(s.playerArea, reinterpret_cast<const char*>(entry + 0x0C), 20);
                break;
            }
        }
    }
    if (IsMenuArea(s.playerArea)) s.menu = true;
}

inline bool SameChallenge(const State& a, const State& b) {
    return a.challengeValid == b.challengeValid && a.menu == b.menu &&
           a.deathValid == b.deathValid && a.dead == b.dead &&
           a.saveFlags == b.saveFlags && a.timeTrial == b.timeTrial &&
           a.challengeRegion == b.challengeRegion && a.level == b.level &&
           a.restoring == b.restoring && a.mainState == b.mainState &&
           std::strcmp(a.playerArea, b.playerArea) == 0;
}

// Session-only tracking. Death, restoring a save, replays/time trials,
// returning to the main menu, or skipping levels ends the current attempt.
struct ChallengeTracker {
    bool have = false;
    bool dead = false;
    int region = -1, level = -1;
    std::string area;
    bool finished = false;
    bool pendingStart = false;
    int unknown = 0;

    bool iron = false;
    bool centaurPrep = false, centaur = false;
    bool natlaPrep = false, natla = false;
    bool torso = false;
    bool shaft = false;

    void ClearBosses() {
        centaurPrep = centaur = natlaPrep = natla = torso = shaft = false;
    }
    void Clear() {
        iron = false;
        pendingStart = false;
        ClearBosses();
    }
    void Reset() {
        Clear();
        have = false;
        region = level = -1;
        area.clear();
        finished = false;
        unknown = 0;
    }

    void BeginBossPreparation(int r, int l, const std::string& a) {
        if (r == 2 && l == 8 && (a == "gr18" || a == "gr27")) centaurPrep = true;
        if (r == 4 && l == 14 && a == "lc19") natlaPrep = true;
    }

    void Begin(const State& s) {
        Clear();
        have = true;
        region = s.challengeRegion;
        level = s.level;
        area = s.playerArea;
        finished = (s.saveFlags & 0x40) != 0;
        if (!finished) {
            iron = IsStartArea(region, level, area);
            BeginBossPreparation(region, level, area);
        }
    }

    uint32_t Update(const State& s) {
        uint32_t out = 0;
        if (s.deathValid && s.dead) {
            Reset();
            dead = true;
            return 0;
        }
        if (s.menu || s.mainState == 9) {
            Reset();
            dead = false;
            return 0;
        }
        if (!s.challengeValid && s.restoring) {
            Reset();
            dead = false;
            return 0;
        }
        if (!s.challengeValid) {
            // A short gap can occur while loading. A long gap could hide a death.
            if (++unknown >= 250) {
                bool wasDead = dead;
                Reset();
                dead = wasDead;
            }
            return 0;
        }
        if (s.restoring) {
            Reset();
            dead = false;
            return 0;
        }
        if (s.timeTrial) {
            bool wasDead = dead;
            Reset();
            dead = wasDead;
            return 0;
        }
        if (!s.deathValid) {
            if (++unknown >= 250) {
                bool wasDead = dead;
                Reset();
                dead = wasDead;
            }
            return 0;
        }
        unknown = 0;

        int r = s.challengeRegion, l = s.level;
        std::string a = s.playerArea;
        bool done = (s.saveFlags & 0x40) != 0;

        if (dead) {
            // If the restore flag was missed, only a fresh regional start or a
            // verified pre-boss area can begin a new attempt.
            bool prep = (r == 2 && l == 8 && (a == "gr18" || a == "gr27")) ||
                        (r == 4 && l == 14 && (a == "lc16" || a == "lc19")) ||
                        (r == 4 && l == 13 && a == "lc12");
            if (!done && (IsStartArea(r, l, a) || prep)) {
                dead = false;
                Begin(s);
            }
            return 0;
        }

        // Final completion is recorded in the current save, even if the profile
        // already records an earlier completion of the game.
        if (have && region == 4 && level == 14 && !finished && r == 4 && done &&
            (l == 14 || l == 15 || l == 16)) {
            if (iron) out |= 1u << 19;
            if (natla) out |= 1u << 22;
            Clear();
            region = r; level = l; area = a; finished = true;
            return out;
        }

        if (RegionOfLevel(l) == 0 || RegionOfLevel(l) != r) {
            // Region and level are updated separately during a normal transition.
            bool transition = have && region >= 1 && region <= 3 && level == LastLevel(region) &&
                ((r == region + 1 && (l == level || l == -1)) ||
                 (r == region && l == FirstLevel(region + 1)));
            if (transition) return 0;
            if (have && region == r && l == -1) return 0;
            Reset();
            return 0;
        }

        if (!have) {
            if (a.empty()) return 0;
            Begin(s);
            return 0;
        }

        if (r != region || l != level) {
            if (r == region + 1 && region >= 1 && region <= 3 &&
                level == LastLevel(region) && l == FirstLevel(r)) {
                if (iron) out |= 1u << (15 + region);
                if (region == 2 && centaur) out |= 1u << 20;
                std::string oldArea = area;
                Begin(s);
                // The player unit may lag behind the level counter during loading.
                if (!done && !iron && (a.empty() || a == oldArea)) {
                    pendingStart = true;
                    area.clear();
                }
            } else if (r == region && l == level + 1) {
                std::string oldArea = area;
                ClearBosses();
                pendingStart = false;
                region = r; level = l;
                if (!done) {
                    BeginBossPreparation(r, l, a);
                    // Final Conflict can switch levels as Lara enters the Torso arena.
                    if (r == 4 && l == 14 && oldArea == "lc16" && a == "lc17") torso = true;
                }
                area = a;
                finished = done;
            } else {
                Reset();
                if (!a.empty()) Begin(s);
                return 0;
            }
            return out;
        }

        if (finished && !done) {
            Reset();
            return 0;
        }
        if (done) {
            Clear();
            finished = true;
            return 0;
        }
        if (a.empty()) return 0;

        if (pendingStart) {
            pendingStart = false;
            iron = IsStartArea(r, l, a);
        }

        if (a != area) {
            if (r == 2 && l == 8) {
                if (a == "gr18" || a == "gr27") centaurPrep = true;
                if (centaurPrep && (a == "gr29" || a == "gr30")) centaur = true;
            }
            if (r == 4 && l == 14) {
                if (area == "lc16" && a == "lc17") torso = true;
                else if (torso && area == "lc17" && a == "lc18") {
                    out |= 1u << 21;
                    torso = false;
                } else if (a != "lc17") torso = false;

                if (a == "lc20") {
                    natla = natlaPrep && area == "lc19";
                    natlaPrep = false;
                } else if (a == "cn8" && natla) {
                    // Ending cinematic; wait for the game-completed flag.
                    natlaPrep = false;
                } else {
                    natla = false;
                    natlaPrep = a == "lc19";
                }
            }
            if (r == 4 && l == 13) {
                if (area == "lc12" && a == "lc13") shaft = true;
                else if (shaft && area == "lc13" && a == "lc14") {
                    out |= 1u << 23;
                    shaft = false;
                } else if (a != "lc13") shaft = false;
            }
            area = a;
        }
        return out;
    }
};
