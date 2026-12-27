// LegacyAchievements optional 32-bit dinput8.dll proxy for The Saboteur (Steam 24880).
// Captures Freeplay.UnlockFreeplayAchievement(key) at 0x0072BEB0 (for "EIFFEL" and the 8 "AFP_*"
// ambient achievements) and both updates the live WSAchievementManager RAM slot
// [*(0x0120F4B8) + 0x27074 + id * 4] and appends a JSONL event to
// %LOCALAPPDATA%\LegacyAchievements\saboteur_24880_events.jsonl.
//
// Build (32-bit MinGW-w64):
//   i686-w64-mingw32-g++ -shared -O2 -static -o dinput8.dll saboteur_dinput8_bridge.cpp -Wl,--enable-stdcall-fixup
//
// Verified on Steam Saboteur.exe (PE32, ImageBase 0x00400000, ASLR disabled):
//   - Freeplay.UnlockFreeplayAchievement:         0x0072BEB0 (B8 01 00 00 00 C3)
//   - Freeplay.UnlockFreeplayAchievement functor: 0x0072BEC0 (B8 B0 BE 72 00 C3 CC CC CC CC CC CC)
//   - WSAchievementManager live table ptr:        0x0120F4B8 (+0x27074 + id*4, int32[45])

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <unknwn.h>
#include <cstdio>
#include <cstring>
#include <cstdint>

typedef HRESULT(WINAPI* DirectInput8Create_t)(HINSTANCE, DWORD, REFIID, LPVOID*, LPUNKNOWN);
static HMODULE g_realDinput8 = nullptr;
static DirectInput8Create_t g_realCreate = nullptr;

static constexpr uintptr_t VA_UNLOCK_FREEPLAY  = 0x0072BEB0;
static constexpr uintptr_t VA_FREEPLAY_FUNCTOR = 0x0072BEC0;
static constexpr uintptr_t VA_ACH_TABLE_PTR    = 0x0120F4B8;
static constexpr uintptr_t ACH_TABLE_OFFSET    = 0x27074;

struct FreeplayMap { const char* key; int id; const char* slug; };
static constexpr FreeplayMap kFreeplayMap[] = {
    { "EIFFEL",        16, "top-o-the-world" },
    { "AFP_ANY",       30, "first-blood" },
    { "AFP_EACH_TYPE", 31, "commando" },
    { "AFP_PARIS1",    32, "wrecking-crew" },
    { "AFP_PARIS2",    33, "unnatural-disaster" },
    { "AFP_PARIS3",    34, "walking-wmd" },
    { "AFP_SAAR",      35, "fatherland-fighter" },
    { "AFP_LEHAVRE",   36, "coast-guard" },
    { "AFP_COUNTRY",   37, "guerilla-warfare" },
};

static void EmitFreeplayEvent(const char* key) {
    if (!key || !key[0]) return;
    for (const auto& entry : kFreeplayMap) {
        if (_stricmp(key, entry.key) == 0) {
            // 1. Mark live RAM slot so read-only RAM watcher also sees it immediately.
            uint32_t basePtr = *reinterpret_cast<volatile uint32_t*>(VA_ACH_TABLE_PTR);
            if (basePtr >= 0x00100000 && basePtr < 0x7FFF0000) {
                volatile int32_t* slot = reinterpret_cast<volatile int32_t*>(basePtr + ACH_TABLE_OFFSET + entry.id * 4);
                if (*slot < 1) *slot = 1;
            }
            // 2. Append JSONL telemetry event for LegacyAchievements watcher.
            char dir[MAX_PATH] = {};
            if (GetEnvironmentVariableA("LOCALAPPDATA", dir, MAX_PATH) > 0) {
                char path[MAX_PATH] = {};
                std::snprintf(path, sizeof(path), "%s\\LegacyAchievements", dir);
                CreateDirectoryA(path, nullptr);
                std::snprintf(path, sizeof(path), "%s\\LegacyAchievements\\saboteur_24880_events.jsonl", dir);
                if (FILE* f = std::fopen(path, "ab")) {
                    std::fprintf(f, "{\"slug\":\"%s\",\"key\":\"%s\",\"id\":%d}\n", entry.slug, entry.key, entry.id);
                    std::fclose(f);
                }
            }
            break;
        }
    }
}

// Helper to read Lua string argument 1 via Saboteur's internal Lua adapter (0x006F8470 / 0x006F7A80).
typedef void*(__cdecl* GetLuaAdapter_t)(void* L);
typedef const char*(__thiscall* LuaToString_t)(void* adapter, int idx);

static int __cdecl HookedUnlockFreeplayAchievement(void* L) {
    auto getAdapter = reinterpret_cast<GetLuaAdapter_t>(0x006F8470);
    auto toString   = reinterpret_cast<LuaToString_t>(0x006F7A80);
    if (void* adapter = getAdapter(L)) {
        const char* key = toString(adapter, 1);
        EmitFreeplayEvent(key);
    }
    return 1;
}

static DWORD WINAPI InstallHookThread(LPVOID) {
    // Wait up to 15s for SteamStub (.bind) to finish decrypting .text in memory.
    static constexpr uint8_t kExpectedFunctor[12] = {
        0xB8, 0xB0, 0xBE, 0x72, 0x00, 0xC3, 0xCC, 0xCC, 0xCC, 0xCC, 0xCC, 0xCC
    };
    static constexpr uint8_t kExpectedStub[6] = {
        0xB8, 0x01, 0x00, 0x00, 0x00, 0xC3
    };
    for (int i = 0; i < 150; ++i) {
        if (std::memcmp(reinterpret_cast<const void*>(VA_FREEPLAY_FUNCTOR), kExpectedFunctor, sizeof(kExpectedFunctor)) == 0 &&
            std::memcmp(reinterpret_cast<const void*>(VA_UNLOCK_FREEPLAY), kExpectedStub, sizeof(kExpectedStub)) == 0) {
            DWORD oldProt = 0;
            if (VirtualProtect(reinterpret_cast<void*>(VA_UNLOCK_FREEPLAY), 6, PAGE_EXECUTE_READWRITE, &oldProt)) {
                uint8_t patch[6] = { 0xE9, 0, 0, 0, 0, 0x90 };
                int32_t rel = static_cast<int32_t>(reinterpret_cast<uintptr_t>(&HookedUnlockFreeplayAchievement) - (VA_UNLOCK_FREEPLAY + 5));
                std::memcpy(patch + 1, &rel, 4);
                std::memcpy(reinterpret_cast<void*>(VA_UNLOCK_FREEPLAY), patch, sizeof(patch));
                VirtualProtect(reinterpret_cast<void*>(VA_UNLOCK_FREEPLAY), 6, oldProt, &oldProt);
                FlushInstructionCache(GetCurrentProcess(), reinterpret_cast<void*>(VA_UNLOCK_FREEPLAY), 6);
            }
            break;
        }
        Sleep(100);
    }
    return 0;
}

static void EnsureRealDinput8() {
    if (g_realDinput8) return;
    char sysDir[MAX_PATH] = {};
    GetSystemDirectoryA(sysDir, MAX_PATH);
    char full[MAX_PATH] = {};
    std::snprintf(full, sizeof(full), "%s\\dinput8.dll", sysDir);
    g_realDinput8 = LoadLibraryA(full);
    if (g_realDinput8) {
        g_realCreate = reinterpret_cast<DirectInput8Create_t>(GetProcAddress(g_realDinput8, "DirectInput8Create"));
    }
}

extern "C" __declspec(dllexport) HRESULT WINAPI DirectInput8Create(
    HINSTANCE hinst, DWORD dwVersion, REFIID riidltf, LPVOID* ppvOut, LPUNKNOWN punkOuter) {
    EnsureRealDinput8();
    if (!g_realCreate) return E_FAIL;
    return g_realCreate(hinst, dwVersion, riidltf, ppvOut, punkOuter);
}

BOOL APIENTRY DllMain(HMODULE hModule, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(hModule);
        CreateThread(nullptr, 0, InstallHookThread, nullptr, 0, nullptr);
    }
    return TRUE;
}
