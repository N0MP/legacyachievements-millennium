// LegacyAchievements 32-bit dinput8.dll proxy for Far Cry 2 (Steam 19900).
// Swaps one vtable pointer in Steam/Ubisoft v1.03 Dunia.dll. No code patching or trampolines.
//
// Build:
//   i686-w64-mingw32-g++ -shared -O2 -s -static -static-libgcc -static-libstdc++
//     -o extras/farcry2_dinput8_bridge.dll extras/farcry2_dinput8_bridge.cpp -Wl,--kill-at

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <unknwn.h>
#include <cstdio>
#include <cstring>
#include <cstdint>
#include <cwchar>

extern "C" {
__attribute__((used)) const char LegacyAchievementsMarker[] = "LegacyAchievements:farcry2_dinput8_bridge:v1";
}

typedef void(__thiscall* OriginalEvent)(void*, const void*);
static OriginalEvent g_original = nullptr;
static uintptr_t g_base = 0;
static CRITICAL_SECTION g_logLock;
static INIT_ONCE g_loadOnce = INIT_ONCE_STATIC_INIT;
static HMODULE g_real = nullptr;

static constexpr uint32_t TIMESTAMP = 0x4AAE9636;
static constexpr uint32_t IMAGE_SIZE = 27164672;
static constexpr uint32_t EVENT_TYPE = 0xC34373CF;
static constexpr uint32_t SAFEHOUSE_KEY = 0x3CAF1F05;
static constexpr uint32_t SAFEHOUSE_VTABLE = 0x10E29E68;
static constexpr uintptr_t PREFERRED = 0x10000000;

static bool ReadMem(uintptr_t addr, void* out, size_t n) {
    if (addr < 0x10000 || !out) return false;
    SIZE_T got = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(addr), out, n, &got) && got == n;
}

static uintptr_t At(uintptr_t preferred) { return g_base + (preferred - PREFERRED); }

static void ReadWorld(char out[32]) {
    out[0] = 0;
    uint32_t obj = 0, cap = 0, len = 0, ptr = 0;
    if (!ReadMem(At(0x116066A0), &obj, 4) || !obj) return;
    if (!ReadMem(obj + 0xDC, &cap, 4) || !ReadMem(obj + 0xD8, &len, 4)) return;
    if (len == 0 || len >= 32 || len > cap) return;
    ptr = obj + 0xC8;
    if (cap >= 16 && !ReadMem(obj + 0xC8, &ptr, 4)) return;
    char buf[32] = {};
    if (!ReadMem(ptr, buf, len)) return;
    for (uint32_t i = 0; i < len; ++i) {
        unsigned char c = static_cast<unsigned char>(buf[i]);
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-')) return;
    }
    std::memcpy(out, buf, len + 1);
}

static void WriteLine(const char* line, int len) {
    if (len <= 0) return;
    wchar_t dir[MAX_PATH] = {}, path[MAX_PATH] = {};
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", dir, MAX_PATH - 64);
    if (!n || n >= MAX_PATH - 64) return;
    std::swprintf(path, MAX_PATH, L"%ls\\LegacyAchievements", dir);
    CreateDirectoryW(path, nullptr);
    std::swprintf(path, MAX_PATH, L"%ls\\LegacyAchievements\\farcry2_19900_events.jsonl", dir);
    EnterCriticalSection(&g_logLock);
    HANDLE f = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (f != INVALID_HANDLE_VALUE) {
        DWORD written = 0;
        WriteFile(f, line, static_cast<DWORD>(len), &written, nullptr);
        CloseHandle(f);
    }
    LeaveCriticalSection(&g_logLock);
}

static void RecordEvent(const void* event) {
    uint32_t ev[5] = {};
    if (!ReadMem(reinterpret_cast<uintptr_t>(event), ev, sizeof(ev))) return;
    if (ev[0] != EVENT_TYPE || ev[1] > 11 || ev[3] > 16) return;
    char world[32];
    ReadWorld(world);
    char line[2048];
    int len = std::snprintf(line, sizeof(line), "{\"ev_id\":%lu,\"pid\":%lu,\"world\":\"%s\",\"params\":[",
                            static_cast<unsigned long>(ev[1]), static_cast<unsigned long>(GetCurrentProcessId()), world);
    uint32_t written = 0;
    for (uint32_t i = 0; i < ev[3]; ++i) {
        uint32_t p = 0, param[4] = {};
        if (!ReadMem(ev[2] + i * 4, &p, 4) || !ReadMem(p, param, 12)) return;
        if (param[1] == SAFEHOUSE_KEY && param[0] == At(SAFEHOUSE_VTABLE)) {
            if (!ReadMem(p + 12, &param[3], 4)) return;
            len += std::snprintf(line + len, sizeof(line) - len,
                                 "%s{\"key\":%lu,\"value\":%lu,\"value_hi\":%lu}", written ? "," : "",
                                 static_cast<unsigned long>(param[1]), static_cast<unsigned long>(param[2]),
                                 static_cast<unsigned long>(param[3]));
        } else {
            len += std::snprintf(line + len, sizeof(line) - len, "%s{\"key\":%lu,\"value\":%lu}",
                                 written ? "," : "", static_cast<unsigned long>(param[1]),
                                 static_cast<unsigned long>(param[2]));
        }
        ++written;
        if (len < 0 || len > static_cast<int>(sizeof(line)) - 160) return;
    }
    len += std::snprintf(line + len, sizeof(line) - len, "]}\n");
    WriteLine(line, len);
}

// The original method is thiscall (this in ECX, one stack argument, ret 4).
// This fastcall signature has the same ABI.
static void __fastcall HookedEvent(void* self, void*, const void* event) {
    DWORD err = GetLastError();
    RecordEvent(event);
    SetLastError(err);
    g_original(self, event);
}

static bool Match(uintptr_t va, const unsigned char* expected, size_t len) {
    unsigned char actual[32] = {};
    return len <= sizeof(actual) && ReadMem(At(va), actual, len) && std::memcmp(actual, expected, len) == 0;
}

static bool Install() {
    HMODULE mod = GetModuleHandleW(L"Dunia.dll");
    if (!mod) return false;
    g_base = reinterpret_cast<uintptr_t>(mod);
    IMAGE_DOS_HEADER dos = {};
    IMAGE_NT_HEADERS32 nt = {};
    if (!ReadMem(g_base, &dos, sizeof(dos)) || dos.e_magic != IMAGE_DOS_SIGNATURE) return false;
    if (dos.e_lfanew <= 0 || dos.e_lfanew > 0x1000) return false;
    if (!ReadMem(g_base + dos.e_lfanew, &nt, sizeof(nt)) || nt.Signature != IMAGE_NT_SIGNATURE) return false;
    if (nt.FileHeader.Machine != IMAGE_FILE_MACHINE_I386 || nt.FileHeader.TimeDateStamp != TIMESTAMP ||
        nt.OptionalHeader.SizeOfImage != IMAGE_SIZE) return false;
    // This build has no ASLR; its signatures contain absolute addresses.
    if (g_base != PREFERRED) return false;

    static const unsigned char stub[] = {0xc2,0x04,0x00,0xcc,0xcc,0xcc,0xcc,0xcc};
    static const unsigned char slotBytes[] = {0xa0,0xd3,0x03,0x10,0x00,0xd0,0x03,0x10};
    static const unsigned char send[] = {0x56,0x8b,0x74,0x24,0x08,0x56,0xe8,0xd5,0xec,0x8a,0xff,0x83,0xc4,0x04,0x83,0xf8,0x01,0x75,0x2f,0x50,0x56,0xe8,0x36,0xef};
    static const unsigned char buddy[] = {0x83,0xec,0x14,0x68,0x84,0x50,0xf9,0x10,0x8d,0x4c,0x24,0x04,0xe8,0xef,0xbe,0x00,0x00,0x8b,0x0d,0x68,0xe0,0xfd,0x10,0xc7};
    static const unsigned char script[] = {0x83,0xec,0x14,0x68,0x84,0x50,0xf9,0x10,0x8d,0x4c,0x24,0x04,0xe8,0x3f,0xb1,0x00,0x00,0x8b,0x44,0x24,0x18,0x50,0x68,0xd0};
    if (!Match(0x1003D3A0, stub, sizeof(stub)) || !Match(0x10E0F448, slotBytes, sizeof(slotBytes)) ||
        !Match(0x109FBCE0, send, sizeof(send)) || !Match(0x101E8330, buddy, sizeof(buddy)) ||
        !Match(0x101E90E0, script, sizeof(script))) return false;

    HMODULE pinned = nullptr;
    if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
                            reinterpret_cast<LPCWSTR>(&HookedEvent), &pinned)) return false;

    void** slot = reinterpret_cast<void**>(At(0x10E0F448));
    g_original = reinterpret_cast<OriginalEvent>(At(0x1003D3A0));
    DWORD old = 0;
    if (!VirtualProtect(slot, sizeof(void*), PAGE_READWRITE, &old)) return false;
    void* prev = InterlockedCompareExchangePointer(slot, reinterpret_cast<void*>(&HookedEvent),
                                                   reinterpret_cast<void*>(At(0x1003D3A0)));
    DWORD ignored = 0;
    VirtualProtect(slot, sizeof(void*), old, &ignored);
    if (prev != reinterpret_cast<void*>(At(0x1003D3A0))) return false;

    char line[160];
    int len = std::snprintf(line, sizeof(line), "{\"bridge\":\"start\",\"pid\":%lu}\n",
                            static_cast<unsigned long>(GetCurrentProcessId()));
    WriteLine(line, len);
    return true;
}

static DWORD WINAPI InstallThread(LPVOID) {
    wchar_t exe[MAX_PATH] = {};
    GetModuleFileNameW(nullptr, exe, MAX_PATH);
    const wchar_t* name = wcsrchr(exe, L'\\');
    name = name ? name + 1 : exe;
    if (_wcsicmp(name, L"FarCry2.exe") != 0) return 0;
    for (int i = 0; i < 600; ++i) {
        if (Install()) break;
        Sleep(100);
    }
    return 0;
}

static BOOL CALLBACK LoadReal(PINIT_ONCE, PVOID, PVOID*) {
    wchar_t win[MAX_PATH] = {}, path[MAX_PATH] = {};
    DWORD n = GetEnvironmentVariableW(L"SystemRoot", win, MAX_PATH - 32);
    if (!n || n >= MAX_PATH - 32) {
        n = GetWindowsDirectoryW(win, MAX_PATH - 32);
        if (!n || n >= MAX_PATH - 32) return TRUE;
    }
    std::swprintf(path, MAX_PATH, L"%ls\\SysWOW64\\dinput8.dll", win);
    g_real = LoadLibraryW(path);
    if (!g_real) {
        // Native 32-bit Windows has no SysWOW64 directory.
        std::swprintf(path, MAX_PATH, L"%ls\\System32\\dinput8.dll", win);
        g_real = LoadLibraryW(path);
    }
    return TRUE;
}

static FARPROC Real(const char* name) {
    InitOnceExecuteOnce(&g_loadOnce, LoadReal, nullptr, nullptr);
    return g_real ? GetProcAddress(g_real, name) : nullptr;
}

extern "C" __declspec(dllexport) HRESULT WINAPI DirectInput8Create(HINSTANCE h, DWORD v, REFIID iid, LPVOID* out, LPUNKNOWN outer) {
    typedef HRESULT(WINAPI* Fn)(HINSTANCE, DWORD, REFIID, LPVOID*, LPUNKNOWN);
    auto f = reinterpret_cast<Fn>(Real("DirectInput8Create"));
    return f ? f(h, v, iid, out, outer) : E_FAIL;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllCanUnloadNow() {
    return S_FALSE; // The vtable hook keeps this module loaded.
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllGetClassObject(REFCLSID c, REFIID i, LPVOID* out) {
    typedef HRESULT(WINAPI* Fn)(REFCLSID, REFIID, LPVOID*);
    auto f = reinterpret_cast<Fn>(Real("DllGetClassObject"));
    return f ? f(c, i, out) : E_FAIL;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllRegisterServer() {
    typedef HRESULT(WINAPI* Fn)();
    auto f = reinterpret_cast<Fn>(Real("DllRegisterServer"));
    return f ? f() : E_FAIL;
}
extern "C" __declspec(dllexport) HRESULT WINAPI DllUnregisterServer() {
    typedef HRESULT(WINAPI* Fn)();
    auto f = reinterpret_cast<Fn>(Real("DllUnregisterServer"));
    return f ? f() : E_FAIL;
}
extern "C" __declspec(dllexport) const void* WINAPI GetdfDIJoystick() {
    typedef const void*(WINAPI* Fn)();
    auto f = reinterpret_cast<Fn>(Real("GetdfDIJoystick"));
    return f ? f() : nullptr;
}

BOOL APIENTRY DllMain(HMODULE module, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(module);
        InitializeCriticalSection(&g_logLock);
        HANDLE t = CreateThread(nullptr, 0, InstallThread, nullptr, 0, nullptr);
        if (t) CloseHandle(t);
    }
    return TRUE;
}
