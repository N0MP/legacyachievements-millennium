// LegacyAchievements 32-bit WINMM bridge for Tomb Raider: Underworld (8140).
// Reads live game state only; does not modify game code or save files.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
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
    HANDLE h = CreateFileW(tmp.c_str(), GENERIC_WRITE, FILE_SHARE_READ, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    DWORD written = 0;
    bool ok = WriteFile(h, data.data(), DWORD(data.size()), &written, nullptr) && written == data.size();
    CloseHandle(h);
    if (ok) ok = MoveFileExW(tmp.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) != 0;
    if (!ok) DeleteFileW(tmp.c_str());
    return ok;
}

static bool Publish(const char* status, bool valid, const tru::State& st, uint32_t unlocked, unsigned long long session) {
    std::string list;
    for (int i = 0; i < tru::kCount; ++i) {
        if (unlocked & (1u << i)) {
            if (!list.empty()) list += ",";
            list += "\"";
            list += tru::kSlugs[i];
            list += "\"";
        }
    }
    std::string s = "{\"appid\":8140,\"bridge\":\"tru_winmm_bridge\",\"version\":1";
    s += ",\"pid\":" + std::to_string(GetCurrentProcessId());
    s += ",\"session\":" + std::to_string(session);
    s += ",\"updated_at_ms\":" + std::to_string(UnixMs());
    s += ",\"status\":\"" + std::string(status) + "\"";
    s += ",\"unlocked\":[" + list + "]";
    if (valid) {
        s += ",\"state\":{\"level\":\"" + Escape(st.level) + "\"";
        s += ",\"progress_mask\":" + std::to_string(st.mask);
        s += ",\"progress_mask_hi\":" + std::to_string(st.maskHi);
        s += ",\"treasures_total\":" + std::to_string(st.treasures);
        s += ",\"treasures_regions\":" + Array(st.treasureRegions, 7);
        s += ",\"relics_total\":" + std::to_string(st.relics);
        s += ",\"relics_regions\":" + Array(st.relicRegions, 7);
        s += ",\"difficulty_sliders\":" + Array(st.difficulty, 6);
        s += ",\"difficulty_assists\":" + std::to_string(st.assists);
        s += std::string(",\"is_hardest_settings\":") + (st.hardest ? "true" : "false") + "}";
    } else {
        s += ",\"state\":null";
    }
    s += "}\n";
    return AtomicWrite(L"tru_live_state.json", s);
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
