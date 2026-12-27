// LegacyAchievements 32-bit WINMM bridge for Tomb Raider: Underworld (8140).
// Observes live game state, wall-jump, and combat kill events; does not modify save files.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <cstdio>
#include <cstdarg>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
#include "tru_live_core.h"
#include "tru_winmm_exports.h"

extern "C" {
__attribute__((used)) const char LegacyAchievementsMarker[] = "LegacyAchievements:tru_winmm_bridge:v1";
}

static HMODULE g_self = nullptr;
static HMODULE g_real = nullptr;
static INIT_ONCE g_once = INIT_ONCE_STATIC_INIT;
static void* g_targets[kExportCount] = {};
static std::wstring g_dir;
static volatile LONG g_stop = 0;

static BOOL CALLBACK LoadReal(PINIT_ONCE, PVOID, PVOID*) {
    wchar_t path[MAX_PATH] = {};
    UINT n = GetSystemDirectoryW(path, MAX_PATH);
    if (!n || n >= MAX_PATH - 16) return TRUE;
    wcscat(path, L"\\winmm.dll");
    HMODULE h = LoadLibraryExW(path, nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (h && h != g_self) g_real = h;
    return TRUE;
}

extern "C" void* __cdecl ResolveProxy(int index) {
    DWORD error = GetLastError();
    void* result = nullptr;
    if (index >= 0 && index < kExportCount) {
        result = InterlockedCompareExchangePointer(&g_targets[index], nullptr, nullptr);
        if (!result) {
            InitOnceExecuteOnce(&g_once, LoadReal, nullptr, nullptr);
            if (g_real) {
                FARPROC p = GetProcAddress(g_real, kExports[index]);
                result = reinterpret_cast<void*>(p);
            }
            if (result) InterlockedExchangePointer(&g_targets[index], result);
        }
    }
    SetLastError(error);
    if (!result) RaiseFailFastException(nullptr, nullptr, 0);
    return result;
}

__asm__(
    ".text\n"
    "_TruProxyCommon:\n"
    " pushal\n"
    " pushfl\n"
    " pushl 36(%esp)\n"
    " call _ResolveProxy\n"
    " addl $4, %esp\n"
    " movl %eax, 36(%esp)\n"
    " popfl\n"
    " popal\n"
    " ret\n"
);

static bool Read(uintptr_t addr, void* out, size_t n) {
    if (addr < 0x10000 || n == 0 || addr + n < addr) return false;
    SIZE_T got = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(addr), out, n, &got) && got == n;
}

static unsigned long long UnixMs() {
    FILETIME ft;
    GetSystemTimeAsFileTime(&ft);
    ULARGE_INTEGER u;
    u.LowPart = ft.dwLowDateTime;
    u.HighPart = ft.dwHighDateTime;
    return (u.QuadPart - 116444736000000000ULL) / 10000ULL;
}

static void Log(const char* fmt, ...) {
    if (g_dir.empty()) return;
    std::wstring path = g_dir + L"\\tru_bridge.log";
    HANDLE h = CreateFileW(path.c_str(), FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return;
    char msg[1024], line[1200];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof(msg), fmt, ap);
    va_end(ap);
    SYSTEMTIME t;
    GetLocalTime(&t);
    int n = snprintf(line, sizeof(line), "%04u-%02u-%02u %02u:%02u:%02u.%03u %s\r\n",
                     t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond, t.wMilliseconds, msg);
    if (n > 0) {
        DWORD written = 0;
        WriteFile(h, line, DWORD(n < int(sizeof(line)) ? n : int(sizeof(line)) - 1), &written, nullptr);
    }
    CloseHandle(h);
}

static bool CheckPE(uintptr_t base) {
    IMAGE_DOS_HEADER dos{};
    if (!Read(base, &dos, sizeof(dos)) || dos.e_magic != IMAGE_DOS_SIGNATURE || dos.e_lfanew <= 0 || dos.e_lfanew > 0x1000)
        return false;
    IMAGE_NT_HEADERS32 nt{};
    if (!Read(base + uintptr_t(dos.e_lfanew), &nt, sizeof(nt))) return false;
    return nt.Signature == IMAGE_NT_SIGNATURE && nt.FileHeader.Machine == IMAGE_FILE_MACHINE_I386 &&
           nt.OptionalHeader.Magic == IMAGE_NT_OPTIONAL_HDR32_MAGIC &&
           nt.FileHeader.TimeDateStamp == tru::kTimestamp && nt.OptionalHeader.SizeOfImage == tru::kImageSize;
}

static bool LocalSignatures(uintptr_t base) {
    for (const auto& s : tru::kSignatures) {
        unsigned char want[128], got[128];
        size_t n = tru::Decode(s.bytes, want, sizeof(want));
        if (!Read(base + s.rva, got, n) || std::memcmp(want, got, n) != 0) return false;
    }
    return true;
}

static bool UniqueSignatures(uintptr_t base) {
    std::vector<unsigned char> text(tru::kTextSize);
    if (!Read(base + tru::kTextRva, text.data(), text.size())) {
        Log("Could not read game code; live tracking disabled.");
        return false;
    }
    for (const auto& s : tru::kSignatures) {
        if (!s.code) continue;
        unsigned char want[128];
        size_t n = tru::Decode(s.bytes, want, sizeof(want)), first = 0;
        size_t count = tru::CountMatches(text.data(), text.size(), want, n, &first);
        if (count != 1 || first + tru::kTextRva != s.rva) {
            Log("Signature %s mismatch (matches=%u); live tracking disabled.", s.name, unsigned(count));
            return false;
        }
        Log("Verified %s at RVA 0x%08X.", s.name, unsigned(s.rva));
    }
    return true;
}

static bool VerifySignatureGroup(uintptr_t base, const std::vector<unsigned char>& text,
                                 const tru::Signature* sigs, size_t count, const char* label) {
    for (size_t i = 0; i < count; ++i) {
        const auto& sig = sigs[i];
        unsigned char want[128], got[128];
        size_t n = tru::Decode(sig.bytes, want, sizeof(want)), first = 0;
        if (!Read(base + sig.rva, got, n) || std::memcmp(want, got, n) != 0) {
            Log("%s signature %s mismatch; hook disabled.", label, sig.name);
            return false;
        }
        if (sig.code && (tru::CountMatches(text.data(), text.size(), want, n, &first) != 1 ||
                         first + tru::kTextRva != sig.rva)) {
            Log("%s signature %s is not unique; hook disabled.", label, sig.name);
            return false;
        }
        Log("Verified %s at RVA 0x%08X.", sig.name, unsigned(sig.rva));
    }
    return true;
}

static bool ReadOnce(uintptr_t base, tru::Snapshot& s, uint32_t& block) {
    uint32_t arena = 0, sentinel = 0;
    if (!Read(base + tru::kGameBlockRva, &block, 4) || !Read(base + tru::kLiveArenaRva, &arena, 4)) return false;
    if (block < 0x10000 || arena < 0x10000 || (block & 3)) return false;
    if (!Read(uintptr_t(arena) + 0x140000, &sentinel, 4) || sentinel != 0xdeadbeefu) return false;
    std::memset(&s, 0, sizeof(s));
    return Read(block, s.head, sizeof(s.head)) &&
           Read(uintptr_t(block) + 0x1a4, &s.dlc, 4) &&
           Read(uintptr_t(block) + tru::kStatsOffset, s.stats, sizeof(s.stats));
}

static bool ReadState(uintptr_t base, tru::State& out) {
    tru::Snapshot a{}, b{};
    uint32_t pa = 0, pb = 0;
    if (!ReadOnce(base, a, pa) || !ReadOnce(base, b, pb) || pa != pb) return false;
    if (std::memcmp(&a, &b, sizeof(a)) != 0) return false;
    return tru::DecodeSnapshot(a, out);
}

static std::string Escape(const char* s) {
    std::string out;
    for (; *s; ++s) {
        unsigned char c = static_cast<unsigned char>(*s);
        if (c == '"' || c == '\\') { out += '\\'; out += char(c); }
        else if (c >= 0x20) out += char(c);
    }
    return out;
}

static std::string Array(const uint32_t* p, int n) {
    std::string s = "[";
    for (int i = 0; i < n; ++i) {
        if (i) s += ",";
        s += std::to_string(p[i]);
    }
    return s + "]";
}

static uint32_t LoadPrevious() {
    std::wstring path = g_dir + L"\\tru_bridge_unlocks.txt";
    HANDLE h = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return 0;
    char buf[4096] = {};
    DWORD n = 0;
    ReadFile(h, buf, sizeof(buf) - 1, &n, nullptr);
    CloseHandle(h);
    std::string data(buf, n);
    uint32_t mask = 0;
    size_t pos = 0;
    bool first = true;
    while (pos < data.size()) {
        size_t end = data.find('\n', pos);
        if (end == std::string::npos) end = data.size();
        std::string line = data.substr(pos, end - pos);
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (first) {
            if (line != "LegacyAchievements tru 8140 v1") return 0;
            first = false;
        } else {
            for (int i = 0; i < tru::kCount; ++i)
                if (line == tru::kSlugs[i]) mask |= 1u << i;
        }
        pos = end + 1;
    }
    return mask;
}

static bool AtomicWrite(const wchar_t* name, const std::string& data) {
    std::wstring path = g_dir + L"\\" + name;
    std::wstring tmp = path + L"." + std::to_wstring(GetCurrentProcessId()) + L".tmp";
    constexpr DWORD sharing = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE;
    HANDLE h = INVALID_HANDLE_VALUE;
    for (int attempt = 0; attempt < 5; ++attempt) {
        h = CreateFileW(tmp.c_str(), GENERIC_WRITE, sharing, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
        if (h != INVALID_HANDLE_VALUE) break;
        DWORD error = GetLastError();
        if (attempt == 4 || (error != ERROR_SHARING_VIOLATION && error != ERROR_ACCESS_DENIED &&
                             error != ERROR_LOCK_VIOLATION)) break;
        Sleep(2);
    }
    if (h == INVALID_HANDLE_VALUE) return false;
    DWORD written = 0;
    bool ok = WriteFile(h, data.data(), DWORD(data.size()), &written, nullptr) && written == data.size();
    CloseHandle(h);
    if (ok) {
        ok = false;
        for (int attempt = 0; attempt < 5; ++attempt) {
            if (MoveFileExW(tmp.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
                ok = true;
                break;
            }
            if (attempt < 4) Sleep(2);
        }
    }
    if (!ok) DeleteFileW(tmp.c_str());
    return ok;
}

static volatile LONG g_challengeCounts[tru::kChallengeCount] = {};
static volatile LONG g_lastClimb = 0;
static volatile LONG g_climbSequence = 0;
static volatile LONG g_combatSequence = 0;
static volatile LONG g_headshotKills = 0;
static volatile LONG g_roadkillKills = 0;
static volatile LONG g_maxGrenadeMultikill = 0;
static bool g_climbHooked = false;
static bool g_combatHooked = false;

static CRITICAL_SECTION g_combatLock;
static tru::CombatTracker g_combat;

typedef void(__cdecl* ClimbFn)(void*);
typedef uint8_t(__cdecl* CheckKillFn)(void*, void*, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t);
static ClimbFn g_originalClimb = nullptr;
static CheckKillFn g_originalCheckKill = nullptr;

static uint32_t Read32(uintptr_t addr, bool& ok) {
    uint32_t v = 0;
    if (!Read(addr, &v, sizeof(v))) ok = false;
    return v;
}

static bool IsActiveGameplay(uint32_t* outPlayer = nullptr) {
    bool ok = true;
    uint32_t player = Read32(0x400000 + tru::kPlayerRva, ok);
    uint32_t mainState = Read32(0x400000 + tru::kMainStateRva, ok);
    unsigned char loading = 1;
    if (!Read(0x400000 + tru::kLoadingRva, &loading, 1)) ok = false;
    if (outPlayer) *outPlayer = player;
    tru::State state{};
    return ok && player >= 0x10000 && mainState == 1 && loading == 0 && ReadState(0x400000, state);
}

static void __cdecl ClimbHook(void* agent) {
    uintptr_t a = reinterpret_cast<uintptr_t>(agent);
    bool beforeOk = true;
    uint32_t before = Read32(a + 0x4ec, beforeOk);
    g_originalClimb(agent);
    bool ok = beforeOk;
    uint32_t after = Read32(a + 0x4ec, ok);
    if (!ok || after == before) return;
    uint32_t owner = Read32(a + 8, ok);
    uint32_t player = 0;
    bool active = ok && IsActiveGameplay(&player) && owner >= 0x10000 && owner == player;
    if (active) {
        InterlockedExchange(&g_lastClimb, LONG(after));
        InterlockedIncrement(&g_climbSequence);
    }
    uint32_t events = tru::ClimbEvents(before, after, active);
    if (events & (1u << 16)) InterlockedIncrement(&g_challengeCounts[0]);
    if (events & (1u << 17)) InterlockedIncrement(&g_challengeCounts[1]);
}

static uint8_t __cdecl CombatKillHook(void* enemy, void* hitVec, uint32_t isHeavy,
                                      uint32_t damageType, uint32_t attackKind,
                                      uint32_t isAdrenalineHeadshot, uint32_t a7, uint32_t a8) {
    uint8_t died = g_originalCheckKill(enemy, hitVec, isHeavy, damageType, attackKind,
                                       isAdrenalineHeadshot, a7, a8);
    if (!died) return 0;
    bool active = IsActiveGameplay();
    if (!active) return died;

    uint32_t events = 0;
    EnterCriticalSection(&g_combatLock);
    events = g_combat.OnEnemyKilled(reinterpret_cast<uintptr_t>(enemy), damageType,
                                    isAdrenalineHeadshot != 0, GetTickCount(), true);
    LONG hs = LONG(g_combat.headshotKills);
    LONG rk = LONG(g_combat.roadkillKills);
    LONG gm = LONG(g_combat.maxGrenadeMultikill);
    LeaveCriticalSection(&g_combatLock);

    InterlockedExchange(&g_headshotKills, hs);
    InterlockedExchange(&g_roadkillKills, rk);
    InterlockedExchange(&g_maxGrenadeMultikill, gm);
    if (isAdrenalineHeadshot || damageType == tru::kDamageExplosion ||
        damageType == tru::kDamageExplosionAlt || damageType == tru::kDamageVehicle) {
        InterlockedIncrement(&g_combatSequence);
    }
    for (int i = 2; i < tru::kChallengeCount; ++i) {
        if (events & (1u << (tru::kChallengeBase + i))) {
            InterlockedIncrement(&g_challengeCounts[i]);
        }
    }
    return died;
}

static bool InstallDetour(uintptr_t targetAddr, size_t stolen, void* hookFn, void** outOrig) {
    if (stolen < 5 || stolen > 16) return false;
    auto* target = reinterpret_cast<unsigned char*>(targetAddr);
    auto* tramp = static_cast<unsigned char*>(VirtualAlloc(nullptr, 32, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE));
    if (!tramp) return false;
    std::memcpy(tramp, target, stolen);
    tramp[stolen] = 0xE9;
    int32_t back = int32_t(uintptr_t(target + stolen) - uintptr_t(tramp + stolen + 5));
    std::memcpy(tramp + stolen + 1, &back, 4);
    DWORD old = 0;
    if (!VirtualProtect(tramp, 32, PAGE_EXECUTE_READ, &old)) {
        VirtualFree(tramp, 0, MEM_RELEASE);
        return false;
    }
    FlushInstructionCache(GetCurrentProcess(), tramp, 32);
    *outOrig = reinterpret_cast<void*>(tramp);

    unsigned char patch[16] = {};
    patch[0] = 0xE9;
    int32_t rel = int32_t(reinterpret_cast<uintptr_t>(hookFn) - uintptr_t(target + 5));
    std::memcpy(patch + 1, &rel, 4);
    for (size_t i = 5; i < stolen; ++i) patch[i] = 0x90;

    for (int attempt = 0; attempt < 20; ++attempt) {
        HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
        if (snapshot == INVALID_HANDLE_VALUE) break;
        HANDLE threads[512];
        size_t count = 0;
        bool safe = true;
        THREADENTRY32 te{};
        te.dwSize = sizeof(te);
        DWORD pid = GetCurrentProcessId(), tid = GetCurrentThreadId();
        if (!Thread32First(snapshot, &te)) safe = false;
        else {
            do {
                if (te.th32OwnerProcessID != pid || te.th32ThreadID == tid) continue;
                if (count == 512) { safe = false; break; }
                HANDLE t = OpenThread(THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_QUERY_INFORMATION,
                                      FALSE, te.th32ThreadID);
                if (!t) { safe = false; break; }
                if (SuspendThread(t) == DWORD(-1)) { CloseHandle(t); safe = false; break; }
                threads[count++] = t;
                CONTEXT ctx{};
                ctx.ContextFlags = CONTEXT_CONTROL;
                if (!GetThreadContext(t, &ctx) ||
                    (ctx.Eip >= uintptr_t(target) && ctx.Eip < uintptr_t(target) + stolen)) {
                    safe = false;
                    break;
                }
            } while (Thread32Next(snapshot, &te));
        }
        CloseHandle(snapshot);

        bool patched = false;
        if (safe && VirtualProtect(target, stolen, PAGE_EXECUTE_READWRITE, &old)) {
            std::memcpy(target, patch, stolen);
            VirtualProtect(target, stolen, old, &old);
            FlushInstructionCache(GetCurrentProcess(), target, stolen);
            patched = true;
        }
        for (size_t i = 0; i < count; ++i) {
            ResumeThread(threads[i]);
            CloseHandle(threads[i]);
        }
        if (patched) return true;
        Sleep(10);
    }
    *outOrig = nullptr;
    VirtualFree(tramp, 0, MEM_RELEASE);
    return false;
}

static bool InstallClimbHook(uintptr_t base, const std::vector<unsigned char>& text) {
    if (!VerifySignatureGroup(base, text, tru::kChallengeSignatures,
                              sizeof(tru::kChallengeSignatures) / sizeof(tru::kChallengeSignatures[0]),
                              "Climbing"))
        return false;
    void* orig = nullptr;
    // 6 stolen bytes: 51 56 8b 74 24 0c (push ecx; push esi; mov esi, [esp+0xc])
    if (!InstallDetour(base + tru::kChallengeSignatures[0].rva, 6,
                       reinterpret_cast<void*>(&ClimbHook), &orig))
        return false;
    g_originalClimb = reinterpret_cast<ClimbFn>(orig);
    return true;
}

static bool InstallCombatHook(uintptr_t base, const std::vector<unsigned char>& text) {
    if (!VerifySignatureGroup(base, text, tru::kCombatSignatures,
                              sizeof(tru::kCombatSignatures) / sizeof(tru::kCombatSignatures[0]),
                              "Combat"))
        return false;
    void* orig = nullptr;
    // 5 stolen bytes: 56 8b 74 24 08 (push esi; mov esi, [esp+0x8])
    if (!InstallDetour(base + tru::kCombatSignatures[0].rva, 5,
                       reinterpret_cast<void*>(&CombatKillHook), &orig))
        return false;
    g_originalCheckKill = reinterpret_cast<CheckKillFn>(orig);
    return true;
}

static bool Publish(const char* status, bool valid, const tru::State& st, uint32_t unlocked, unsigned long long session) {
    std::string s = R"({"appid":8140,"bridge":"tru_winmm_bridge","version":1,"status":")";
    s += status;
    s += R"(","pid":)" + std::to_string(GetCurrentProcessId());
    s += R"(,"session":)" + std::to_string(session);
    s += R"(,"updated_at_ms":)" + std::to_string(UnixMs());
    s += R"(,"unlocked":[)";
    bool first = true;
    for (int i = 0; i < tru::kCount; ++i) {
        if (unlocked & (1u << i)) {
            if (!first) s += ",";
            s += '"'; s += tru::kSlugs[i]; s += '"';
            first = false;
        }
    }
    s += "]";
    if (valid) {
        s += R"(,"state":{"level":")" + Escape(st.level) + '"';
        s += R"(,"progress_mask":)" + std::to_string(st.mask);
        s += R"(,"progress_mask_hi":)" + std::to_string(st.maskHi);
        s += R"(,"treasures_total":)" + std::to_string(st.treasures);
        s += R"(,"relics_total":)" + std::to_string(st.relics);
        s += R"(,"treasures_by_region":)" + Array(st.treasureRegions, 7);
        s += R"(,"relics_by_region":)" + Array(st.relicRegions, 7);
        s += R"(,"difficulty_sliders":)" + Array(st.difficulty, 6);
        s += R"(,"difficulty_assists":)" + std::to_string(st.assists);
        s += std::string(R"(,"is_hardest_settings":)") + (st.hardest ? "true" : "false") + "}";
    } else {
        s += R"(,"state":null)";
    }
    s += std::string(R"(,"challenge_hooks":)") + ((g_climbHooked || g_combatHooked) ? "true" : "false");
    s += std::string(R"(,"climb_hook":)") + (g_climbHooked ? "true" : "false");
    s += std::string(R"(,"combat_hook":)") + (g_combatHooked ? "true" : "false");
    s += R"(,"challenge_counts":{)";
    for (int i = 0; i < tru::kChallengeCount; ++i) {
        if (i) s += ",";
        s += '"'; s += tru::kSlugs[tru::kChallengeBase + i]; s += R"(":)";
        s += std::to_string(InterlockedCompareExchange(&g_challengeCounts[i], 0, 0));
    }
    s += "}";
    s += R"(,"combat_stats":{"headshot_kills":)" + std::to_string(InterlockedCompareExchange(&g_headshotKills, 0, 0));
    s += R"(,"roadkill_kills":)" + std::to_string(InterlockedCompareExchange(&g_roadkillKills, 0, 0));
    s += R"(,"max_grenade_multikill":)" + std::to_string(InterlockedCompareExchange(&g_maxGrenadeMultikill, 0, 0)) + "}";
    s += "}\n";
    return AtomicWrite(L"tru_live_state.json", s);
}

static DWORD WINAPI Worker(LPVOID) {
    wchar_t local[MAX_PATH] = {};
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", local, MAX_PATH);
    if (!n || n >= MAX_PATH) return 0;
    g_dir = std::wstring(local) + L"\\LegacyAchievements";
    CreateDirectoryW(g_dir.c_str(), nullptr);

    InitializeCriticalSection(&g_combatLock);

    FILETIME created{}, exited{}, kernel{}, user{};
    GetProcessTimes(GetCurrentProcess(), &created, &exited, &kernel, &user);
    unsigned long long session = (static_cast<unsigned long long>(created.dwHighDateTime) << 32) | created.dwLowDateTime;

    uintptr_t base = reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr));
    uint32_t unlocked = LoadPrevious(), persisted = unlocked;
    tru::State st{};
    Log("Bridge started; base=0x%08X.", unsigned(base));
    Publish("starting", false, st, unlocked, session);

    if (base != 0x00400000 || !CheckPE(base)) {
        Log("Unsupported executable; live tracking disabled.");
        Publish("disabled", false, st, unlocked, session);
        return 0;
    }

    // Steam restores the executable's code at startup. Wait without changing it.
    DWORD start = GetTickCount();
    while (!g_stop && !LocalSignatures(base)) {
        if (GetTickCount() - start > 120000) {
            Log("Signature mismatch after waiting for startup; live tracking disabled.");
            Publish("disabled", false, st, unlocked, session);
            return 0;
        }
        Sleep(100);
    }
    if (g_stop) return 0;
    if (!UniqueSignatures(base)) {
        Publish("disabled", false, st, unlocked, session);
        return 0;
    }

    std::vector<unsigned char> text(tru::kTextSize);
    if (Read(base + tru::kTextRva, text.data(), text.size())) {
        g_climbHooked = InstallClimbHook(base, text);
        Log(g_climbHooked ? "Climbing hook installed." : "Climbing hook unavailable; existing tracking remains active.");
        g_combatHooked = InstallCombatHook(base, text);
        Log(g_combatHooked ? "Combat kill hook installed." : "Combat kill hook unavailable; existing tracking remains active.");
    }

    LONG seenChallenge[tru::kChallengeCount] = {};
    LONG seenClimbSeq = 0;
    LONG seenCombatSeq = 0;
    bool wasValid = false, dirty = true, writeError = false;
    DWORD lastWrite = 0;
    while (!g_stop) {
        tru::State cur{};
        bool valid = ReadState(base, cur);
        if (valid) {
            if (!wasValid || cur.mask != st.mask || cur.maskHi != st.maskHi ||
                cur.treasures != st.treasures || cur.relics != st.relics ||
                cur.assists != st.assists || std::strcmp(cur.level, st.level) != 0 ||
                std::memcmp(cur.difficulty, st.difficulty, sizeof(cur.difficulty)) != 0 ||
                std::memcmp(cur.treasureRegions, st.treasureRegions, sizeof(cur.treasureRegions)) != 0 ||
                std::memcmp(cur.relicRegions, st.relicRegions, sizeof(cur.relicRegions)) != 0)
                dirty = true;
            st = cur;
            uint32_t fresh = cur.unlocked & ~unlocked;
            for (int i = 0; i < tru::kCount; ++i)
                if (fresh & (1u << i)) Log("Unlocked %s.", tru::kSlugs[i]);
            unlocked |= fresh;
        } else if (wasValid) {
            dirty = true;
        }
        wasValid = valid;

        LONG cseq = InterlockedCompareExchange(&g_climbSequence, 0, 0);
        if (cseq != seenClimbSeq) {
            seenClimbSeq = cseq;
            Log("Wall jump count=%ld.", long(InterlockedCompareExchange(&g_lastClimb, 0, 0)));
        }
        LONG kseq = InterlockedCompareExchange(&g_combatSequence, 0, 0);
        if (kseq != seenCombatSeq) {
            seenCombatSeq = kseq;
            Log("Combat kill stats: headshots=%ld roadkills=%ld max_grenade_multikill=%ld.",
                long(InterlockedCompareExchange(&g_headshotKills, 0, 0)),
                long(InterlockedCompareExchange(&g_roadkillKills, 0, 0)),
                long(InterlockedCompareExchange(&g_maxGrenadeMultikill, 0, 0)));
            dirty = true;
        }
        for (int i = 0; i < tru::kChallengeCount; ++i) {
            LONG c = InterlockedCompareExchange(&g_challengeCounts[i], 0, 0);
            if (c != seenChallenge[i]) {
                seenChallenge[i] = c;
                uint32_t bit = 1u << (tru::kChallengeBase + i);
                if (!(unlocked & bit)) Log("Unlocked %s.", tru::kSlugs[tru::kChallengeBase + i]);
                unlocked |= bit;
                dirty = true;
            }
        }

        if (unlocked != persisted) {
            std::string data = "LegacyAchievements tru 8140 v1\n";
            for (int i = 0; i < tru::kCount; ++i)
                if (unlocked & (1u << i)) data += std::string(tru::kSlugs[i]) + "\n";
            if (AtomicWrite(L"tru_bridge_unlocks.txt", data)) persisted = unlocked;
        }
        DWORD now = GetTickCount();
        if (dirty || now - lastWrite >= 2000) {
            bool ok = Publish("active", valid, st, unlocked, session);
            if (!ok && !writeError) Log("Could not write live state; retrying.");
            writeError = !ok;
            dirty = !ok;
            lastWrite = now;
        }
        Sleep(20);
    }
    DeleteCriticalSection(&g_combatLock);
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_self = instance;
        DisableThreadLibraryCalls(instance);
        wchar_t exe[MAX_PATH] = {};
        DWORD n = GetModuleFileNameW(nullptr, exe, MAX_PATH);
        if (!n || n >= MAX_PATH) return TRUE;
        const wchar_t* name = wcsrchr(exe, L'\\');
        name = name ? name + 1 : exe;
        if (_wcsicmp(name, L"tru.exe") != 0) return TRUE;
        HMODULE pinned = nullptr;
        GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
                           reinterpret_cast<LPCWSTR>(&LegacyAchievementsMarker), &pinned);
        HANDLE t = CreateThread(nullptr, 0, Worker, nullptr, 0, nullptr);
        if (t) CloseHandle(t);
    } else if (reason == DLL_PROCESS_DETACH) {
        InterlockedExchange(&g_stop, 1);
    }
    return TRUE;
}
