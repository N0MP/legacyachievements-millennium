// LegacyAchievements 32-bit WINMM bridge for Tomb Raider: Anniversary (8000).
// Reads live game state only; does not modify game code or save files.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstdio>
#include <cstdarg>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
#include <cwchar>
#include "tra_live_core.h"
#include "tra_winmm_exports.h"

extern "C" {
__attribute__((used)) const char LegacyAchievementsMarker[] = "LegacyAchievements:tra_winmm_bridge:v1";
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
    "_TraProxyCommon:\n"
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
    std::wstring path = g_dir + L"\\tra_bridge.log";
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
           nt.FileHeader.TimeDateStamp == tra::kTimestamp && nt.OptionalHeader.SizeOfImage == tra::kImageSize;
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

static const char* Bool(bool v) { return v ? "true" : "false"; }

static uint32_t LoadPrevious() {
    std::wstring path = g_dir + L"\\tra_bridge_unlocks.txt";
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
            if (line != "LegacyAchievements tra 8000 v1") return 0;
            first = false;
        } else {
            for (int i = 0; i < tra::kCount; ++i)
                if (line == tra::kSlugs[i]) mask |= 1u << i;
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

struct Diagnostics {
    uint32_t deaths = 0;
    uint32_t superActions = 0;
    bool wasDead = false;
    bool wasSuper = false;
    // Latch short loads so the watcher cannot miss them between polls.
    uint32_t loads = 0;
    bool interrupted = false;
    uint32_t challenges[tra::kCount] = {};
};

static bool Publish(const char* status, const tra::Groups& g, const tra::State& st, uint32_t unlocked,
                    unsigned long long session, const Diagnostics& d) {
    std::string list;
    for (int i = 0; i < tra::kCount; ++i) {
        if (unlocked & (1u << i)) {
            if (!list.empty()) list += ",";
            list += std::string("\"") + tra::kSlugs[i] + "\"";
        }
    }
    std::string s = "{\"appid\":8000,\"bridge\":\"tra_winmm_bridge\",\"version\":1";
    s += ",\"pid\":" + std::to_string(GetCurrentProcessId());
    s += ",\"session\":" + std::to_string(session);
    s += ",\"updated_at_ms\":" + std::to_string(UnixMs());
    s += ",\"status\":\"" + std::string(status) + "\"";
    s += std::string(",\"hooks\":{\"profile\":") + Bool(g.profile) + ",\"weapons\":" + Bool(g.weapons) +
         ",\"diagnostics\":" + Bool(g.diagnostics) +
         ",\"challenges\":" + Bool(g.challenges && g.diagnostics) + "}";
    s += ",\"unlocked\":[" + list + "]";
    s += ",\"profile_hex\":";
    if (st.profileValid) {
        static const char hex[] = "0123456789abcdef";
        s += '"';
        for (uint8_t c : st.profile) { s += hex[c >> 4]; s += hex[c & 15]; }
        s += '"';
    } else s += "null";
    if (st.weaponsValid) {
        s += std::string(",\"weapons\":{\"has_magnums\":") + Bool(st.magnums) +
             ",\"has_uzis\":" + Bool(st.uzis) + ",\"has_shotgun\":" + Bool(st.shotgun) + "}";
    } else s += ",\"weapons\":null";
    s += ",\"diagnostics\":{\"region\":" + (st.regionValid ? std::to_string(st.region) : "null");
    s += ",\"area\":\"" + Escape(st.area) + "\"";
    s += ",\"dead\":" + std::string(st.deathValid ? Bool(st.dead) : "null");
    s += ",\"super_action\":" + std::string(st.superActionValid ? Bool(st.superAction) : "null");
    s += ",\"observed_deaths\":" + std::to_string(d.deaths);
    s += ",\"observed_super_actions\":" + std::to_string(d.superActions);
    s += ",\"level\":" + (st.challengeValid ? std::to_string(st.level) : std::string("null"));
    s += ",\"player_area\":\"" + Escape(st.playerArea) + "\"";
    s += ",\"restoring\":" + std::string(st.challengeValid ? Bool(st.restoring) : "null");
    s += ",\"time_trial\":" + std::string(st.challengeValid ? Bool(st.timeTrial) : "null");
    s += ",\"menu\":" + std::string(Bool(st.menu));
    s += ",\"load_count\":" + std::to_string(d.loads);
    s += "},\"challenge_counts\":{";
    for (int i = 16; i < tra::kCount; ++i) {
        if (i > 16) s += ",";
        s += std::string("\"") + tra::kSlugs[i] + "\":" + std::to_string(d.challenges[i]);
    }
    s += "}}\n";
    return AtomicWrite(L"tra_live_state.json", s);
}

static std::string ChangeKey(const tra::State& s) {
    // Only achievement-relevant fields trigger an immediate write.
    std::string k;
    k += char(s.profileValid);
    k += char(s.weaponsValid);
    k += std::to_string(s.unlocked);
    if (s.profileValid) {
        k += char(s.profile[0] & 0x40);
        k.append(reinterpret_cast<const char*>(s.profile + 0x20), 4);
        k += char(s.profile[0x347]);
        for (int i = 0; i < 20; ++i)
            k.append(reinterpret_cast<const char*>(s.profile + 0x164 + i * 0x18), 8);
    }
    k += char(s.magnums); k += char(s.uzis); k += char(s.shotgun);
    k += std::to_string(s.region);
    k += s.area;
    k += char(s.dead); k += char(s.superAction);
    k += std::to_string(s.level);
    k += s.playerArea;
    k += char(s.restoring); k += char(s.timeTrial); k += char(s.menu);
    return k;
}

static DWORD WINAPI Worker(LPVOID) {
    wchar_t local[MAX_PATH] = {};
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", local, MAX_PATH);
    if (!n || n >= MAX_PATH) return 0;
    g_dir = std::wstring(local) + L"\\LegacyAchievements";
    CreateDirectoryW(g_dir.c_str(), nullptr);

    FILETIME created{}, exited{}, kernel{}, user{};
    GetProcessTimes(GetCurrentProcess(), &created, &exited, &kernel, &user);
    unsigned long long session = (static_cast<unsigned long long>(created.dwHighDateTime) << 32) | created.dwLowDateTime;

    uintptr_t base = reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr));
    tra::Reader read = [](uint32_t addr, void* out, size_t size) { return Read(addr, out, size); };
    uint32_t unlocked = LoadPrevious(), persisted = unlocked;
    tra::State st{};
    tra::Groups g{};
    Diagnostics d{};
    tra::ChallengeTracker challenges;
    Log("Bridge started; base=0x%08X.", unsigned(base));
    Publish("starting", g, st, unlocked, session, d);

    if (base != 0x00400000 || !CheckPE(base)) {
        Log("Unsupported executable; live tracking disabled.");
        Publish("disabled", g, st, unlocked, session, d);
        return 0;
    }

    // tra.exe is packed. Wait for startup to restore the original code.
    DWORD start = GetTickCount();
    bool ready = false;
    while (!g_stop) {
        bool p = tra::GroupMatches(read, uint32_t(base), "profile");
        bool w = tra::GroupMatches(read, uint32_t(base), "weapons");
        bool q = tra::GroupMatches(read, uint32_t(base), "diagnostics");
        if (p && w && q) { ready = true; break; }
        DWORD elapsed = GetTickCount() - start;
        if ((p || w || q) && elapsed > 15000) { ready = true; break; }
        if (elapsed > 120000) break;
        Sleep(100);
    }
    if (g_stop) return 0;
    if (!ready) {
        Log("Signature mismatch after waiting for startup; live tracking disabled.");
        Publish("disabled", g, st, unlocked, session, d);
        return 0;
    }

    std::vector<uint8_t> image(tra::kScanSize, 0);
    for (uint32_t off = 0; off < tra::kScanSize; off += 0x1000) {
        size_t size = std::min<size_t>(0x1000, tra::kScanSize - off);
        Read(base + tra::kScanRva + off, image.data() + off, size);
    }
    g = tra::Verify(read, uint32_t(base), image, [](const TraSignature& s, bool ok) {
        Log("%s %s at RVA 0x%08X.", ok ? "Verified" : "Mismatch", s.name, unsigned(s.rva));
    });
    std::vector<uint8_t>().swap(image);
    if (!g.profile && !g.weapons) {
        Log("No verified achievement tracking group; live tracking disabled.");
        g = tra::Groups{};
        Publish("disabled", g, st, unlocked, session, d);
        return 0;
    }
    Log("Live tracking active: profile=%d weapons=%d diagnostics=%d challenges=%d.", int(g.profile), int(g.weapons), int(g.diagnostics), int(g.challenges));

    bool dirty = true, writeError = false;
    DWORD lastWrite = 0, lastVerify = GetTickCount();
    std::string previous;
    while (!g_stop) {
        DWORD now = GetTickCount();
        if (now - lastVerify >= 1000) {
            lastVerify = now;
            bool* flags[] = {&g.profile, &g.weapons, &g.diagnostics, &g.challenges};
            const char* names[] = {"profile", "weapons", "diagnostics", "challenges"};
            for (int i = 0; i < 4; ++i) {
                if (*flags[i] && !tra::GroupMatches(read, uint32_t(base), names[i])) {
                    *flags[i] = false;
                    dirty = true;
                    Log("Signature changed; disabled %s tracking.", names[i]);
                }
            }
            if (!g.profile && !g.weapons) {
                g = tra::Groups{};
                Publish("disabled", g, tra::State{}, unlocked, session, d);
                return 0;
            }
        }

        st = tra::ReadState(read, uint32_t(base), g);
        if (st.deathValid) {
            if (st.dead && !d.wasDead) {
                ++d.deaths;
                Log("Observed player death; region=%d area=%s.", st.region, st.area);
            }
            d.wasDead = st.dead;
        }
        if (st.superActionValid) {
            if (st.superAction && !d.wasSuper) ++d.superActions;
            d.wasSuper = st.superAction;
        }
        bool interrupted = st.restoring || st.menu || (st.deathValid && st.dead) ||
                           (st.challengeValid && st.mainState == 9);
        if (interrupted != d.interrupted) {
            // Count both the beginning and the end: restored inventory can
            // become visible only after the restore flag has cleared.
            ++d.loads;
            d.interrupted = interrupted;
            dirty = true;
        }
        if (g.challenges && g.diagnostics) {
            uint32_t completed = challenges.Update(st);
            for (int i = 16; i < tra::kCount; ++i) {
                if (completed & (1u << i)) {
                    ++d.challenges[i];
                    dirty = true;
                }
            }
            st.unlocked |= completed;
        } else {
            challenges = tra::ChallengeTracker{};
        }
        uint32_t fresh = st.unlocked & ~unlocked;
        for (int i = 0; i < tra::kCount; ++i)
            if (fresh & (1u << i)) Log("Unlocked %s.", tra::kSlugs[i]);
        unlocked |= fresh;

        if (unlocked != persisted) {
            std::string data = "LegacyAchievements tra 8000 v1\n";
            for (int i = 0; i < tra::kCount; ++i)
                if (unlocked & (1u << i)) data += std::string(tra::kSlugs[i]) + "\n";
            if (AtomicWrite(L"tra_bridge_unlocks.txt", data)) persisted = unlocked;
        }
        std::string key = ChangeKey(st);
        if (key != previous) dirty = true;
        previous.swap(key);
        if (dirty || now - lastWrite >= 2000) {
            bool ok = Publish("active", g, st, unlocked, session, d);
            if (!ok && !writeError) Log("Could not write live state; retrying.");
            writeError = !ok;
            dirty = !ok;
            lastWrite = now;
        }
        Sleep(20);
    }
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
        if (_wcsicmp(name, L"tra.exe") != 0) return TRUE;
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
