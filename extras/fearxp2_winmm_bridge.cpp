// LegacyAchievements 32-bit winmm.dll bridge for F.E.A.R.: Perseus Mandate (Steam AppID 21120).
// EchoPatch-safe (does not touch dinput8.dll). Forwards all winmm.dll exports to system winmm.dll,
// dynamically hooks GameServer.dll and GameClient.dll (Gam*.tmp) after verifying unique AOBs,
// and streams live achievement state + diagnostic logs to %LOCALAPPDATA%\LegacyAchievements\.
//
// Build:
//   i686-w64-mingw32-g++ -shared -O2 -Wall -Wextra -Werror -s -static -static-libgcc -static-libstdc++ -o fearxp2_winmm_bridge.dll fearxp2_winmm_bridge.cpp fearxp2_winmm_bridge.def

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <cstdarg>
#include <cwchar>
#include <cctype>
#include <string>
#include <map>
#include <set>
#include <algorithm>

extern "C" {
__attribute__((used)) const char LegacyAchievementsMarker[] = "LegacyAchievements:fearxp2_winmm_bridge:v1";
}

// Verified FEARXP2 PE timestamps & RVAs
static constexpr uint32_t SRV_TIMESTAMP = 0x46FC10E0u;
static constexpr uint32_t CLI_TIMESTAMP = 0x46FC10FEu;

// FEARXP2.exe offsets
static constexpr uintptr_t EXE_MAP_OFFSET = 0x21208Cu;

// GameServer.dll (GamDE3C.tmp) verified RVAs
static constexpr uintptr_t SRV_RVA_HANDLE_DESTRUCTION = 0x19F3B0u;
static constexpr uintptr_t SRV_RVA_QUEUE_MESSAGE      = 0x184130u;
static constexpr uintptr_t SRV_RVA_CHKSTK             = 0x28D0A0u;
static constexpr uintptr_t SRV_RVA_EXIT_LEVEL_SWITCH  = 0x229360u;
static constexpr uintptr_t SRV_RVA_IS_PLAYER          = 0x231A00u;
static constexpr uintptr_t SRV_RVA_IS_CHARACTER       = 0x231A50u;
static constexpr uintptr_t SRV_RVA_G_PLTSERVER        = 0x3370B8u;
static constexpr uintptr_t SRV_RVA_G_PLTDATABASE      = 0x347E88u;
static constexpr uintptr_t SRV_RVA_CHARMGR_AILIST     = 0x325E10u;
static constexpr uintptr_t SRV_RVA_PLAYER_LIST_BEGIN  = 0x345C24u;
static constexpr uintptr_t SRV_RVA_PLAYER_LIST_END    = 0x345C28u;

// GameClient.dll (GamB9DC.tmp / Gam6EE6.tmp) verified RVAs
static constexpr uintptr_t CLI_RVA_BONUS_SUCCESS      = 0x11B4CAu;
static constexpr uintptr_t CLI_RVA_G_PPROFILEMGR      = 0x234B40u;
static constexpr uintptr_t CLI_RVA_MAX_HEALTH         = 0x23248Cu;
static constexpr uintptr_t CLI_RVA_CREDITS_END_CHECK  = 0x05A78Eu;
static constexpr uintptr_t CLI_RVA_CREDITS_TERM_CALL  = 0x05A7A2u;
static constexpr uintptr_t CLI_RVA_CREDITS_TERM_FN    = 0x059550u;

// ---- winmm.dll lazy forwarding ----
static HMODULE g_self = nullptr;
static INIT_ONCE g_realOnce = INIT_ONCE_STATIC_INIT;
static HMODULE g_real = nullptr;

static const char* const kExports[] = {
    "CloseDriver",
    "DefDriverProc",
    "DriverCallback",
    "DrvGetModuleHandle",
    "GetDriverModuleHandle",
    "NotifyCallbackData",
    "OpenDriver",
    "PlaySound",
    "PlaySoundA",
    "PlaySoundW",
    "SendDriverMessage",
    "WOW32DriverCallback",
    "WOW32ResolveMultiMediaHandle",
    "WOWAppExit",
    "aux32Message",
    "auxGetDevCapsA",
    "auxGetDevCapsW",
    "auxGetNumDevs",
    "auxGetVolume",
    "auxOutMessage",
    "auxSetVolume",
    "joy32Message",
    "joyConfigChanged",
    "joyGetDevCapsA",
    "joyGetDevCapsW",
    "joyGetNumDevs",
    "joyGetPos",
    "joyGetPosEx",
    "joyGetThreshold",
    "joyReleaseCapture",
    "joySetCapture",
    "joySetThreshold",
    "mci32Message",
    "mciDriverNotify",
    "mciDriverYield",
    "mciExecute",
    "mciFreeCommandResource",
    "mciGetCreatorTask",
    "mciGetDeviceIDA",
    "mciGetDeviceIDFromElementIDA",
    "mciGetDeviceIDFromElementIDW",
    "mciGetDeviceIDW",
    "mciGetDriverData",
    "mciGetErrorStringA",
    "mciGetErrorStringW",
    "mciGetYieldProc",
    "mciLoadCommandResource",
    "mciSendCommandA",
    "mciSendCommandW",
    "mciSendStringA",
    "mciSendStringW",
    "mciSetDriverData",
    "mciSetYieldProc",
    "mid32Message",
    "midiConnect",
    "midiDisconnect",
    "midiInAddBuffer",
    "midiInClose",
    "midiInGetDevCapsA",
    "midiInGetDevCapsW",
    "midiInGetErrorTextA",
    "midiInGetErrorTextW",
    "midiInGetID",
    "midiInGetNumDevs",
    "midiInMessage",
    "midiInOpen",
    "midiInPrepareHeader",
    "midiInReset",
    "midiInStart",
    "midiInStop",
    "midiInUnprepareHeader",
    "midiOutCacheDrumPatches",
    "midiOutCachePatches",
    "midiOutClose",
    "midiOutGetDevCapsA",
    "midiOutGetDevCapsW",
    "midiOutGetErrorTextA",
    "midiOutGetErrorTextW",
    "midiOutGetID",
    "midiOutGetNumDevs",
    "midiOutGetVolume",
    "midiOutLongMsg",
    "midiOutMessage",
    "midiOutOpen",
    "midiOutPrepareHeader",
    "midiOutReset",
    "midiOutSetVolume",
    "midiOutShortMsg",
    "midiOutUnprepareHeader",
    "midiStreamClose",
    "midiStreamOpen",
    "midiStreamOut",
    "midiStreamPause",
    "midiStreamPosition",
    "midiStreamProperty",
    "midiStreamRestart",
    "midiStreamStop",
    "mixerClose",
    "mixerGetControlDetailsA",
    "mixerGetControlDetailsW",
    "mixerGetDevCapsA",
    "mixerGetDevCapsW",
    "mixerGetID",
    "mixerGetLineControlsA",
    "mixerGetLineControlsW",
    "mixerGetLineInfoA",
    "mixerGetLineInfoW",
    "mixerGetNumDevs",
    "mixerMessage",
    "mixerOpen",
    "mixerSetControlDetails",
    "mmDrvInstall",
    "mmGetCurrentTask",
    "mmioAdvance",
    "mmioAscend",
    "mmioClose",
    "mmioCreateChunk",
    "mmioDescend",
    "mmioFlush",
    "mmioGetInfo",
    "mmioInstallIOProcA",
    "mmioInstallIOProcW",
    "mmioOpenA",
    "mmioOpenW",
    "mmioRead",
    "mmioRenameA",
    "mmioRenameW",
    "mmioSeek",
    "mmioSendMessage",
    "mmioSetBuffer",
    "mmioSetInfo",
    "mmioStringToFOURCCA",
    "mmioStringToFOURCCW",
    "mmioWrite",
    "mmsystemGetVersion",
    "mmTaskBlock",
    "mmTaskCreate",
    "mmTaskSignal",
    "mmTaskYield",
    "mod32Message",
    "mxd32Message",
    "sndPlaySoundA",
    "sndPlaySoundW",
    "tid32Message",
    "timeBeginPeriod",
    "timeEndPeriod",
    "timeGetDevCaps",
    "timeGetSystemTime",
    "timeGetTime",
    "timeKillEvent",
    "timeSetEvent",
    "waveInAddBuffer",
    "waveInClose",
    "waveInGetDevCapsA",
    "waveInGetDevCapsW",
    "waveInGetErrorTextA",
    "waveInGetErrorTextW",
    "waveInGetID",
    "waveInGetNumDevs",
    "waveInGetPosition",
    "waveInMessage",
    "waveInOpen",
    "waveInPrepareHeader",
    "waveInReset",
    "waveInStart",
    "waveInStop",
    "waveInUnprepareHeader",
    "waveOutBreakLoop",
    "waveOutClose",
    "waveOutGetDevCapsA",
    "waveOutGetDevCapsW",
    "waveOutGetErrorTextA",
    "waveOutGetErrorTextW",
    "waveOutGetID",
    "waveOutGetNumDevs",
    "waveOutGetPitch",
    "waveOutGetPlaybackRate",
    "waveOutGetPosition",
    "waveOutGetVolume",
    "waveOutMessage",
    "waveOutOpen",
    "waveOutPause",
    "waveOutPrepareHeader",
    "waveOutReset",
    "waveOutRestart",
    "waveOutSetPitch",
    "waveOutSetPlaybackRate",
    "waveOutSetVolume",
    "waveOutUnprepareHeader",
    "waveOutWrite",
};
static constexpr int kExportCount = static_cast<int>(sizeof(kExports) / sizeof(kExports[0]));

static BOOL CALLBACK LoadReal(PINIT_ONCE, PVOID, PVOID*) {
    wchar_t win[MAX_PATH] = {}, path[MAX_PATH] = {};
    UINT n = GetWindowsDirectoryW(win, MAX_PATH);
    if (!n || n >= MAX_PATH - 32) return TRUE;
    std::swprintf(path, MAX_PATH, L"%ls\\SysWOW64\\winmm.dll", win);
    if (GetFileAttributesW(path) == INVALID_FILE_ATTRIBUTES) {
        std::swprintf(path, MAX_PATH, L"%ls\\System32\\winmm.dll", win);
    }
    HMODULE h = LoadLibraryExW(path, nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (h && h != g_self) g_real = h;
    return TRUE;
}

static int WINAPI MissingExport() { return 0; }

extern "C" {
void* g_targets[kExportCount] = {};
}

extern "C" void* __cdecl ResolveProxy(int index) {
    DWORD error = GetLastError();
    void* result = reinterpret_cast<void*>(&MissingExport);
    if (index >= 0 && index < kExportCount) {
        InitOnceExecuteOnce(&g_realOnce, LoadReal, nullptr, nullptr);
        if (g_real) {
            FARPROC p = GetProcAddress(g_real, kExports[index]);
            if (p) result = reinterpret_cast<void*>(p);
        }
        InterlockedExchangePointer(&g_targets[index], result);
    }
    SetLastError(error);
    return result;
}

__asm__(
    ".text\n"
    ".globl _Proxy_CloseDriver\n"
    "_Proxy_CloseDriver:\n"
    "  jmp *_g_targets+0\n"
    ".globl _Lazy_CloseDriver\n"
    "_Lazy_CloseDriver:\n"
    "  pushl $0\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_DefDriverProc\n"
    "_Proxy_DefDriverProc:\n"
    "  jmp *_g_targets+4\n"
    ".globl _Lazy_DefDriverProc\n"
    "_Lazy_DefDriverProc:\n"
    "  pushl $1\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_DriverCallback\n"
    "_Proxy_DriverCallback:\n"
    "  jmp *_g_targets+8\n"
    ".globl _Lazy_DriverCallback\n"
    "_Lazy_DriverCallback:\n"
    "  pushl $2\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_DrvGetModuleHandle\n"
    "_Proxy_DrvGetModuleHandle:\n"
    "  jmp *_g_targets+12\n"
    ".globl _Lazy_DrvGetModuleHandle\n"
    "_Lazy_DrvGetModuleHandle:\n"
    "  pushl $3\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_GetDriverModuleHandle\n"
    "_Proxy_GetDriverModuleHandle:\n"
    "  jmp *_g_targets+16\n"
    ".globl _Lazy_GetDriverModuleHandle\n"
    "_Lazy_GetDriverModuleHandle:\n"
    "  pushl $4\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_NotifyCallbackData\n"
    "_Proxy_NotifyCallbackData:\n"
    "  jmp *_g_targets+20\n"
    ".globl _Lazy_NotifyCallbackData\n"
    "_Lazy_NotifyCallbackData:\n"
    "  pushl $5\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_OpenDriver\n"
    "_Proxy_OpenDriver:\n"
    "  jmp *_g_targets+24\n"
    ".globl _Lazy_OpenDriver\n"
    "_Lazy_OpenDriver:\n"
    "  pushl $6\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_PlaySound\n"
    "_Proxy_PlaySound:\n"
    "  jmp *_g_targets+28\n"
    ".globl _Lazy_PlaySound\n"
    "_Lazy_PlaySound:\n"
    "  pushl $7\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_PlaySoundA\n"
    "_Proxy_PlaySoundA:\n"
    "  jmp *_g_targets+32\n"
    ".globl _Lazy_PlaySoundA\n"
    "_Lazy_PlaySoundA:\n"
    "  pushl $8\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_PlaySoundW\n"
    "_Proxy_PlaySoundW:\n"
    "  jmp *_g_targets+36\n"
    ".globl _Lazy_PlaySoundW\n"
    "_Lazy_PlaySoundW:\n"
    "  pushl $9\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_SendDriverMessage\n"
    "_Proxy_SendDriverMessage:\n"
    "  jmp *_g_targets+40\n"
    ".globl _Lazy_SendDriverMessage\n"
    "_Lazy_SendDriverMessage:\n"
    "  pushl $10\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_WOW32DriverCallback\n"
    "_Proxy_WOW32DriverCallback:\n"
    "  jmp *_g_targets+44\n"
    ".globl _Lazy_WOW32DriverCallback\n"
    "_Lazy_WOW32DriverCallback:\n"
    "  pushl $11\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_WOW32ResolveMultiMediaHandle\n"
    "_Proxy_WOW32ResolveMultiMediaHandle:\n"
    "  jmp *_g_targets+48\n"
    ".globl _Lazy_WOW32ResolveMultiMediaHandle\n"
    "_Lazy_WOW32ResolveMultiMediaHandle:\n"
    "  pushl $12\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_WOWAppExit\n"
    "_Proxy_WOWAppExit:\n"
    "  jmp *_g_targets+52\n"
    ".globl _Lazy_WOWAppExit\n"
    "_Lazy_WOWAppExit:\n"
    "  pushl $13\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_aux32Message\n"
    "_Proxy_aux32Message:\n"
    "  jmp *_g_targets+56\n"
    ".globl _Lazy_aux32Message\n"
    "_Lazy_aux32Message:\n"
    "  pushl $14\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_auxGetDevCapsA\n"
    "_Proxy_auxGetDevCapsA:\n"
    "  jmp *_g_targets+60\n"
    ".globl _Lazy_auxGetDevCapsA\n"
    "_Lazy_auxGetDevCapsA:\n"
    "  pushl $15\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_auxGetDevCapsW\n"
    "_Proxy_auxGetDevCapsW:\n"
    "  jmp *_g_targets+64\n"
    ".globl _Lazy_auxGetDevCapsW\n"
    "_Lazy_auxGetDevCapsW:\n"
    "  pushl $16\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_auxGetNumDevs\n"
    "_Proxy_auxGetNumDevs:\n"
    "  jmp *_g_targets+68\n"
    ".globl _Lazy_auxGetNumDevs\n"
    "_Lazy_auxGetNumDevs:\n"
    "  pushl $17\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_auxGetVolume\n"
    "_Proxy_auxGetVolume:\n"
    "  jmp *_g_targets+72\n"
    ".globl _Lazy_auxGetVolume\n"
    "_Lazy_auxGetVolume:\n"
    "  pushl $18\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_auxOutMessage\n"
    "_Proxy_auxOutMessage:\n"
    "  jmp *_g_targets+76\n"
    ".globl _Lazy_auxOutMessage\n"
    "_Lazy_auxOutMessage:\n"
    "  pushl $19\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_auxSetVolume\n"
    "_Proxy_auxSetVolume:\n"
    "  jmp *_g_targets+80\n"
    ".globl _Lazy_auxSetVolume\n"
    "_Lazy_auxSetVolume:\n"
    "  pushl $20\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joy32Message\n"
    "_Proxy_joy32Message:\n"
    "  jmp *_g_targets+84\n"
    ".globl _Lazy_joy32Message\n"
    "_Lazy_joy32Message:\n"
    "  pushl $21\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joyConfigChanged\n"
    "_Proxy_joyConfigChanged:\n"
    "  jmp *_g_targets+88\n"
    ".globl _Lazy_joyConfigChanged\n"
    "_Lazy_joyConfigChanged:\n"
    "  pushl $22\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joyGetDevCapsA\n"
    "_Proxy_joyGetDevCapsA:\n"
    "  jmp *_g_targets+92\n"
    ".globl _Lazy_joyGetDevCapsA\n"
    "_Lazy_joyGetDevCapsA:\n"
    "  pushl $23\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joyGetDevCapsW\n"
    "_Proxy_joyGetDevCapsW:\n"
    "  jmp *_g_targets+96\n"
    ".globl _Lazy_joyGetDevCapsW\n"
    "_Lazy_joyGetDevCapsW:\n"
    "  pushl $24\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joyGetNumDevs\n"
    "_Proxy_joyGetNumDevs:\n"
    "  jmp *_g_targets+100\n"
    ".globl _Lazy_joyGetNumDevs\n"
    "_Lazy_joyGetNumDevs:\n"
    "  pushl $25\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joyGetPos\n"
    "_Proxy_joyGetPos:\n"
    "  jmp *_g_targets+104\n"
    ".globl _Lazy_joyGetPos\n"
    "_Lazy_joyGetPos:\n"
    "  pushl $26\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joyGetPosEx\n"
    "_Proxy_joyGetPosEx:\n"
    "  jmp *_g_targets+108\n"
    ".globl _Lazy_joyGetPosEx\n"
    "_Lazy_joyGetPosEx:\n"
    "  pushl $27\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joyGetThreshold\n"
    "_Proxy_joyGetThreshold:\n"
    "  jmp *_g_targets+112\n"
    ".globl _Lazy_joyGetThreshold\n"
    "_Lazy_joyGetThreshold:\n"
    "  pushl $28\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joyReleaseCapture\n"
    "_Proxy_joyReleaseCapture:\n"
    "  jmp *_g_targets+116\n"
    ".globl _Lazy_joyReleaseCapture\n"
    "_Lazy_joyReleaseCapture:\n"
    "  pushl $29\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joySetCapture\n"
    "_Proxy_joySetCapture:\n"
    "  jmp *_g_targets+120\n"
    ".globl _Lazy_joySetCapture\n"
    "_Lazy_joySetCapture:\n"
    "  pushl $30\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_joySetThreshold\n"
    "_Proxy_joySetThreshold:\n"
    "  jmp *_g_targets+124\n"
    ".globl _Lazy_joySetThreshold\n"
    "_Lazy_joySetThreshold:\n"
    "  pushl $31\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mci32Message\n"
    "_Proxy_mci32Message:\n"
    "  jmp *_g_targets+128\n"
    ".globl _Lazy_mci32Message\n"
    "_Lazy_mci32Message:\n"
    "  pushl $32\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciDriverNotify\n"
    "_Proxy_mciDriverNotify:\n"
    "  jmp *_g_targets+132\n"
    ".globl _Lazy_mciDriverNotify\n"
    "_Lazy_mciDriverNotify:\n"
    "  pushl $33\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciDriverYield\n"
    "_Proxy_mciDriverYield:\n"
    "  jmp *_g_targets+136\n"
    ".globl _Lazy_mciDriverYield\n"
    "_Lazy_mciDriverYield:\n"
    "  pushl $34\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciExecute\n"
    "_Proxy_mciExecute:\n"
    "  jmp *_g_targets+140\n"
    ".globl _Lazy_mciExecute\n"
    "_Lazy_mciExecute:\n"
    "  pushl $35\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciFreeCommandResource\n"
    "_Proxy_mciFreeCommandResource:\n"
    "  jmp *_g_targets+144\n"
    ".globl _Lazy_mciFreeCommandResource\n"
    "_Lazy_mciFreeCommandResource:\n"
    "  pushl $36\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciGetCreatorTask\n"
    "_Proxy_mciGetCreatorTask:\n"
    "  jmp *_g_targets+148\n"
    ".globl _Lazy_mciGetCreatorTask\n"
    "_Lazy_mciGetCreatorTask:\n"
    "  pushl $37\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciGetDeviceIDA\n"
    "_Proxy_mciGetDeviceIDA:\n"
    "  jmp *_g_targets+152\n"
    ".globl _Lazy_mciGetDeviceIDA\n"
    "_Lazy_mciGetDeviceIDA:\n"
    "  pushl $38\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciGetDeviceIDFromElementIDA\n"
    "_Proxy_mciGetDeviceIDFromElementIDA:\n"
    "  jmp *_g_targets+156\n"
    ".globl _Lazy_mciGetDeviceIDFromElementIDA\n"
    "_Lazy_mciGetDeviceIDFromElementIDA:\n"
    "  pushl $39\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciGetDeviceIDFromElementIDW\n"
    "_Proxy_mciGetDeviceIDFromElementIDW:\n"
    "  jmp *_g_targets+160\n"
    ".globl _Lazy_mciGetDeviceIDFromElementIDW\n"
    "_Lazy_mciGetDeviceIDFromElementIDW:\n"
    "  pushl $40\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciGetDeviceIDW\n"
    "_Proxy_mciGetDeviceIDW:\n"
    "  jmp *_g_targets+164\n"
    ".globl _Lazy_mciGetDeviceIDW\n"
    "_Lazy_mciGetDeviceIDW:\n"
    "  pushl $41\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciGetDriverData\n"
    "_Proxy_mciGetDriverData:\n"
    "  jmp *_g_targets+168\n"
    ".globl _Lazy_mciGetDriverData\n"
    "_Lazy_mciGetDriverData:\n"
    "  pushl $42\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciGetErrorStringA\n"
    "_Proxy_mciGetErrorStringA:\n"
    "  jmp *_g_targets+172\n"
    ".globl _Lazy_mciGetErrorStringA\n"
    "_Lazy_mciGetErrorStringA:\n"
    "  pushl $43\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciGetErrorStringW\n"
    "_Proxy_mciGetErrorStringW:\n"
    "  jmp *_g_targets+176\n"
    ".globl _Lazy_mciGetErrorStringW\n"
    "_Lazy_mciGetErrorStringW:\n"
    "  pushl $44\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciGetYieldProc\n"
    "_Proxy_mciGetYieldProc:\n"
    "  jmp *_g_targets+180\n"
    ".globl _Lazy_mciGetYieldProc\n"
    "_Lazy_mciGetYieldProc:\n"
    "  pushl $45\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciLoadCommandResource\n"
    "_Proxy_mciLoadCommandResource:\n"
    "  jmp *_g_targets+184\n"
    ".globl _Lazy_mciLoadCommandResource\n"
    "_Lazy_mciLoadCommandResource:\n"
    "  pushl $46\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciSendCommandA\n"
    "_Proxy_mciSendCommandA:\n"
    "  jmp *_g_targets+188\n"
    ".globl _Lazy_mciSendCommandA\n"
    "_Lazy_mciSendCommandA:\n"
    "  pushl $47\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciSendCommandW\n"
    "_Proxy_mciSendCommandW:\n"
    "  jmp *_g_targets+192\n"
    ".globl _Lazy_mciSendCommandW\n"
    "_Lazy_mciSendCommandW:\n"
    "  pushl $48\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciSendStringA\n"
    "_Proxy_mciSendStringA:\n"
    "  jmp *_g_targets+196\n"
    ".globl _Lazy_mciSendStringA\n"
    "_Lazy_mciSendStringA:\n"
    "  pushl $49\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciSendStringW\n"
    "_Proxy_mciSendStringW:\n"
    "  jmp *_g_targets+200\n"
    ".globl _Lazy_mciSendStringW\n"
    "_Lazy_mciSendStringW:\n"
    "  pushl $50\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciSetDriverData\n"
    "_Proxy_mciSetDriverData:\n"
    "  jmp *_g_targets+204\n"
    ".globl _Lazy_mciSetDriverData\n"
    "_Lazy_mciSetDriverData:\n"
    "  pushl $51\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mciSetYieldProc\n"
    "_Proxy_mciSetYieldProc:\n"
    "  jmp *_g_targets+208\n"
    ".globl _Lazy_mciSetYieldProc\n"
    "_Lazy_mciSetYieldProc:\n"
    "  pushl $52\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mid32Message\n"
    "_Proxy_mid32Message:\n"
    "  jmp *_g_targets+212\n"
    ".globl _Lazy_mid32Message\n"
    "_Lazy_mid32Message:\n"
    "  pushl $53\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiConnect\n"
    "_Proxy_midiConnect:\n"
    "  jmp *_g_targets+216\n"
    ".globl _Lazy_midiConnect\n"
    "_Lazy_midiConnect:\n"
    "  pushl $54\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiDisconnect\n"
    "_Proxy_midiDisconnect:\n"
    "  jmp *_g_targets+220\n"
    ".globl _Lazy_midiDisconnect\n"
    "_Lazy_midiDisconnect:\n"
    "  pushl $55\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInAddBuffer\n"
    "_Proxy_midiInAddBuffer:\n"
    "  jmp *_g_targets+224\n"
    ".globl _Lazy_midiInAddBuffer\n"
    "_Lazy_midiInAddBuffer:\n"
    "  pushl $56\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInClose\n"
    "_Proxy_midiInClose:\n"
    "  jmp *_g_targets+228\n"
    ".globl _Lazy_midiInClose\n"
    "_Lazy_midiInClose:\n"
    "  pushl $57\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInGetDevCapsA\n"
    "_Proxy_midiInGetDevCapsA:\n"
    "  jmp *_g_targets+232\n"
    ".globl _Lazy_midiInGetDevCapsA\n"
    "_Lazy_midiInGetDevCapsA:\n"
    "  pushl $58\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInGetDevCapsW\n"
    "_Proxy_midiInGetDevCapsW:\n"
    "  jmp *_g_targets+236\n"
    ".globl _Lazy_midiInGetDevCapsW\n"
    "_Lazy_midiInGetDevCapsW:\n"
    "  pushl $59\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInGetErrorTextA\n"
    "_Proxy_midiInGetErrorTextA:\n"
    "  jmp *_g_targets+240\n"
    ".globl _Lazy_midiInGetErrorTextA\n"
    "_Lazy_midiInGetErrorTextA:\n"
    "  pushl $60\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInGetErrorTextW\n"
    "_Proxy_midiInGetErrorTextW:\n"
    "  jmp *_g_targets+244\n"
    ".globl _Lazy_midiInGetErrorTextW\n"
    "_Lazy_midiInGetErrorTextW:\n"
    "  pushl $61\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInGetID\n"
    "_Proxy_midiInGetID:\n"
    "  jmp *_g_targets+248\n"
    ".globl _Lazy_midiInGetID\n"
    "_Lazy_midiInGetID:\n"
    "  pushl $62\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInGetNumDevs\n"
    "_Proxy_midiInGetNumDevs:\n"
    "  jmp *_g_targets+252\n"
    ".globl _Lazy_midiInGetNumDevs\n"
    "_Lazy_midiInGetNumDevs:\n"
    "  pushl $63\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInMessage\n"
    "_Proxy_midiInMessage:\n"
    "  jmp *_g_targets+256\n"
    ".globl _Lazy_midiInMessage\n"
    "_Lazy_midiInMessage:\n"
    "  pushl $64\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInOpen\n"
    "_Proxy_midiInOpen:\n"
    "  jmp *_g_targets+260\n"
    ".globl _Lazy_midiInOpen\n"
    "_Lazy_midiInOpen:\n"
    "  pushl $65\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInPrepareHeader\n"
    "_Proxy_midiInPrepareHeader:\n"
    "  jmp *_g_targets+264\n"
    ".globl _Lazy_midiInPrepareHeader\n"
    "_Lazy_midiInPrepareHeader:\n"
    "  pushl $66\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInReset\n"
    "_Proxy_midiInReset:\n"
    "  jmp *_g_targets+268\n"
    ".globl _Lazy_midiInReset\n"
    "_Lazy_midiInReset:\n"
    "  pushl $67\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInStart\n"
    "_Proxy_midiInStart:\n"
    "  jmp *_g_targets+272\n"
    ".globl _Lazy_midiInStart\n"
    "_Lazy_midiInStart:\n"
    "  pushl $68\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInStop\n"
    "_Proxy_midiInStop:\n"
    "  jmp *_g_targets+276\n"
    ".globl _Lazy_midiInStop\n"
    "_Lazy_midiInStop:\n"
    "  pushl $69\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiInUnprepareHeader\n"
    "_Proxy_midiInUnprepareHeader:\n"
    "  jmp *_g_targets+280\n"
    ".globl _Lazy_midiInUnprepareHeader\n"
    "_Lazy_midiInUnprepareHeader:\n"
    "  pushl $70\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutCacheDrumPatches\n"
    "_Proxy_midiOutCacheDrumPatches:\n"
    "  jmp *_g_targets+284\n"
    ".globl _Lazy_midiOutCacheDrumPatches\n"
    "_Lazy_midiOutCacheDrumPatches:\n"
    "  pushl $71\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutCachePatches\n"
    "_Proxy_midiOutCachePatches:\n"
    "  jmp *_g_targets+288\n"
    ".globl _Lazy_midiOutCachePatches\n"
    "_Lazy_midiOutCachePatches:\n"
    "  pushl $72\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutClose\n"
    "_Proxy_midiOutClose:\n"
    "  jmp *_g_targets+292\n"
    ".globl _Lazy_midiOutClose\n"
    "_Lazy_midiOutClose:\n"
    "  pushl $73\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutGetDevCapsA\n"
    "_Proxy_midiOutGetDevCapsA:\n"
    "  jmp *_g_targets+296\n"
    ".globl _Lazy_midiOutGetDevCapsA\n"
    "_Lazy_midiOutGetDevCapsA:\n"
    "  pushl $74\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutGetDevCapsW\n"
    "_Proxy_midiOutGetDevCapsW:\n"
    "  jmp *_g_targets+300\n"
    ".globl _Lazy_midiOutGetDevCapsW\n"
    "_Lazy_midiOutGetDevCapsW:\n"
    "  pushl $75\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutGetErrorTextA\n"
    "_Proxy_midiOutGetErrorTextA:\n"
    "  jmp *_g_targets+304\n"
    ".globl _Lazy_midiOutGetErrorTextA\n"
    "_Lazy_midiOutGetErrorTextA:\n"
    "  pushl $76\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutGetErrorTextW\n"
    "_Proxy_midiOutGetErrorTextW:\n"
    "  jmp *_g_targets+308\n"
    ".globl _Lazy_midiOutGetErrorTextW\n"
    "_Lazy_midiOutGetErrorTextW:\n"
    "  pushl $77\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutGetID\n"
    "_Proxy_midiOutGetID:\n"
    "  jmp *_g_targets+312\n"
    ".globl _Lazy_midiOutGetID\n"
    "_Lazy_midiOutGetID:\n"
    "  pushl $78\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutGetNumDevs\n"
    "_Proxy_midiOutGetNumDevs:\n"
    "  jmp *_g_targets+316\n"
    ".globl _Lazy_midiOutGetNumDevs\n"
    "_Lazy_midiOutGetNumDevs:\n"
    "  pushl $79\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutGetVolume\n"
    "_Proxy_midiOutGetVolume:\n"
    "  jmp *_g_targets+320\n"
    ".globl _Lazy_midiOutGetVolume\n"
    "_Lazy_midiOutGetVolume:\n"
    "  pushl $80\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutLongMsg\n"
    "_Proxy_midiOutLongMsg:\n"
    "  jmp *_g_targets+324\n"
    ".globl _Lazy_midiOutLongMsg\n"
    "_Lazy_midiOutLongMsg:\n"
    "  pushl $81\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutMessage\n"
    "_Proxy_midiOutMessage:\n"
    "  jmp *_g_targets+328\n"
    ".globl _Lazy_midiOutMessage\n"
    "_Lazy_midiOutMessage:\n"
    "  pushl $82\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutOpen\n"
    "_Proxy_midiOutOpen:\n"
    "  jmp *_g_targets+332\n"
    ".globl _Lazy_midiOutOpen\n"
    "_Lazy_midiOutOpen:\n"
    "  pushl $83\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutPrepareHeader\n"
    "_Proxy_midiOutPrepareHeader:\n"
    "  jmp *_g_targets+336\n"
    ".globl _Lazy_midiOutPrepareHeader\n"
    "_Lazy_midiOutPrepareHeader:\n"
    "  pushl $84\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutReset\n"
    "_Proxy_midiOutReset:\n"
    "  jmp *_g_targets+340\n"
    ".globl _Lazy_midiOutReset\n"
    "_Lazy_midiOutReset:\n"
    "  pushl $85\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutSetVolume\n"
    "_Proxy_midiOutSetVolume:\n"
    "  jmp *_g_targets+344\n"
    ".globl _Lazy_midiOutSetVolume\n"
    "_Lazy_midiOutSetVolume:\n"
    "  pushl $86\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutShortMsg\n"
    "_Proxy_midiOutShortMsg:\n"
    "  jmp *_g_targets+348\n"
    ".globl _Lazy_midiOutShortMsg\n"
    "_Lazy_midiOutShortMsg:\n"
    "  pushl $87\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiOutUnprepareHeader\n"
    "_Proxy_midiOutUnprepareHeader:\n"
    "  jmp *_g_targets+352\n"
    ".globl _Lazy_midiOutUnprepareHeader\n"
    "_Lazy_midiOutUnprepareHeader:\n"
    "  pushl $88\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiStreamClose\n"
    "_Proxy_midiStreamClose:\n"
    "  jmp *_g_targets+356\n"
    ".globl _Lazy_midiStreamClose\n"
    "_Lazy_midiStreamClose:\n"
    "  pushl $89\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiStreamOpen\n"
    "_Proxy_midiStreamOpen:\n"
    "  jmp *_g_targets+360\n"
    ".globl _Lazy_midiStreamOpen\n"
    "_Lazy_midiStreamOpen:\n"
    "  pushl $90\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiStreamOut\n"
    "_Proxy_midiStreamOut:\n"
    "  jmp *_g_targets+364\n"
    ".globl _Lazy_midiStreamOut\n"
    "_Lazy_midiStreamOut:\n"
    "  pushl $91\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiStreamPause\n"
    "_Proxy_midiStreamPause:\n"
    "  jmp *_g_targets+368\n"
    ".globl _Lazy_midiStreamPause\n"
    "_Lazy_midiStreamPause:\n"
    "  pushl $92\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiStreamPosition\n"
    "_Proxy_midiStreamPosition:\n"
    "  jmp *_g_targets+372\n"
    ".globl _Lazy_midiStreamPosition\n"
    "_Lazy_midiStreamPosition:\n"
    "  pushl $93\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiStreamProperty\n"
    "_Proxy_midiStreamProperty:\n"
    "  jmp *_g_targets+376\n"
    ".globl _Lazy_midiStreamProperty\n"
    "_Lazy_midiStreamProperty:\n"
    "  pushl $94\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiStreamRestart\n"
    "_Proxy_midiStreamRestart:\n"
    "  jmp *_g_targets+380\n"
    ".globl _Lazy_midiStreamRestart\n"
    "_Lazy_midiStreamRestart:\n"
    "  pushl $95\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_midiStreamStop\n"
    "_Proxy_midiStreamStop:\n"
    "  jmp *_g_targets+384\n"
    ".globl _Lazy_midiStreamStop\n"
    "_Lazy_midiStreamStop:\n"
    "  pushl $96\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerClose\n"
    "_Proxy_mixerClose:\n"
    "  jmp *_g_targets+388\n"
    ".globl _Lazy_mixerClose\n"
    "_Lazy_mixerClose:\n"
    "  pushl $97\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerGetControlDetailsA\n"
    "_Proxy_mixerGetControlDetailsA:\n"
    "  jmp *_g_targets+392\n"
    ".globl _Lazy_mixerGetControlDetailsA\n"
    "_Lazy_mixerGetControlDetailsA:\n"
    "  pushl $98\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerGetControlDetailsW\n"
    "_Proxy_mixerGetControlDetailsW:\n"
    "  jmp *_g_targets+396\n"
    ".globl _Lazy_mixerGetControlDetailsW\n"
    "_Lazy_mixerGetControlDetailsW:\n"
    "  pushl $99\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerGetDevCapsA\n"
    "_Proxy_mixerGetDevCapsA:\n"
    "  jmp *_g_targets+400\n"
    ".globl _Lazy_mixerGetDevCapsA\n"
    "_Lazy_mixerGetDevCapsA:\n"
    "  pushl $100\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerGetDevCapsW\n"
    "_Proxy_mixerGetDevCapsW:\n"
    "  jmp *_g_targets+404\n"
    ".globl _Lazy_mixerGetDevCapsW\n"
    "_Lazy_mixerGetDevCapsW:\n"
    "  pushl $101\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerGetID\n"
    "_Proxy_mixerGetID:\n"
    "  jmp *_g_targets+408\n"
    ".globl _Lazy_mixerGetID\n"
    "_Lazy_mixerGetID:\n"
    "  pushl $102\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerGetLineControlsA\n"
    "_Proxy_mixerGetLineControlsA:\n"
    "  jmp *_g_targets+412\n"
    ".globl _Lazy_mixerGetLineControlsA\n"
    "_Lazy_mixerGetLineControlsA:\n"
    "  pushl $103\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerGetLineControlsW\n"
    "_Proxy_mixerGetLineControlsW:\n"
    "  jmp *_g_targets+416\n"
    ".globl _Lazy_mixerGetLineControlsW\n"
    "_Lazy_mixerGetLineControlsW:\n"
    "  pushl $104\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerGetLineInfoA\n"
    "_Proxy_mixerGetLineInfoA:\n"
    "  jmp *_g_targets+420\n"
    ".globl _Lazy_mixerGetLineInfoA\n"
    "_Lazy_mixerGetLineInfoA:\n"
    "  pushl $105\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerGetLineInfoW\n"
    "_Proxy_mixerGetLineInfoW:\n"
    "  jmp *_g_targets+424\n"
    ".globl _Lazy_mixerGetLineInfoW\n"
    "_Lazy_mixerGetLineInfoW:\n"
    "  pushl $106\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerGetNumDevs\n"
    "_Proxy_mixerGetNumDevs:\n"
    "  jmp *_g_targets+428\n"
    ".globl _Lazy_mixerGetNumDevs\n"
    "_Lazy_mixerGetNumDevs:\n"
    "  pushl $107\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerMessage\n"
    "_Proxy_mixerMessage:\n"
    "  jmp *_g_targets+432\n"
    ".globl _Lazy_mixerMessage\n"
    "_Lazy_mixerMessage:\n"
    "  pushl $108\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerOpen\n"
    "_Proxy_mixerOpen:\n"
    "  jmp *_g_targets+436\n"
    ".globl _Lazy_mixerOpen\n"
    "_Lazy_mixerOpen:\n"
    "  pushl $109\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mixerSetControlDetails\n"
    "_Proxy_mixerSetControlDetails:\n"
    "  jmp *_g_targets+440\n"
    ".globl _Lazy_mixerSetControlDetails\n"
    "_Lazy_mixerSetControlDetails:\n"
    "  pushl $110\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmDrvInstall\n"
    "_Proxy_mmDrvInstall:\n"
    "  jmp *_g_targets+444\n"
    ".globl _Lazy_mmDrvInstall\n"
    "_Lazy_mmDrvInstall:\n"
    "  pushl $111\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmGetCurrentTask\n"
    "_Proxy_mmGetCurrentTask:\n"
    "  jmp *_g_targets+448\n"
    ".globl _Lazy_mmGetCurrentTask\n"
    "_Lazy_mmGetCurrentTask:\n"
    "  pushl $112\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioAdvance\n"
    "_Proxy_mmioAdvance:\n"
    "  jmp *_g_targets+452\n"
    ".globl _Lazy_mmioAdvance\n"
    "_Lazy_mmioAdvance:\n"
    "  pushl $113\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioAscend\n"
    "_Proxy_mmioAscend:\n"
    "  jmp *_g_targets+456\n"
    ".globl _Lazy_mmioAscend\n"
    "_Lazy_mmioAscend:\n"
    "  pushl $114\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioClose\n"
    "_Proxy_mmioClose:\n"
    "  jmp *_g_targets+460\n"
    ".globl _Lazy_mmioClose\n"
    "_Lazy_mmioClose:\n"
    "  pushl $115\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioCreateChunk\n"
    "_Proxy_mmioCreateChunk:\n"
    "  jmp *_g_targets+464\n"
    ".globl _Lazy_mmioCreateChunk\n"
    "_Lazy_mmioCreateChunk:\n"
    "  pushl $116\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioDescend\n"
    "_Proxy_mmioDescend:\n"
    "  jmp *_g_targets+468\n"
    ".globl _Lazy_mmioDescend\n"
    "_Lazy_mmioDescend:\n"
    "  pushl $117\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioFlush\n"
    "_Proxy_mmioFlush:\n"
    "  jmp *_g_targets+472\n"
    ".globl _Lazy_mmioFlush\n"
    "_Lazy_mmioFlush:\n"
    "  pushl $118\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioGetInfo\n"
    "_Proxy_mmioGetInfo:\n"
    "  jmp *_g_targets+476\n"
    ".globl _Lazy_mmioGetInfo\n"
    "_Lazy_mmioGetInfo:\n"
    "  pushl $119\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioInstallIOProcA\n"
    "_Proxy_mmioInstallIOProcA:\n"
    "  jmp *_g_targets+480\n"
    ".globl _Lazy_mmioInstallIOProcA\n"
    "_Lazy_mmioInstallIOProcA:\n"
    "  pushl $120\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioInstallIOProcW\n"
    "_Proxy_mmioInstallIOProcW:\n"
    "  jmp *_g_targets+484\n"
    ".globl _Lazy_mmioInstallIOProcW\n"
    "_Lazy_mmioInstallIOProcW:\n"
    "  pushl $121\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioOpenA\n"
    "_Proxy_mmioOpenA:\n"
    "  jmp *_g_targets+488\n"
    ".globl _Lazy_mmioOpenA\n"
    "_Lazy_mmioOpenA:\n"
    "  pushl $122\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioOpenW\n"
    "_Proxy_mmioOpenW:\n"
    "  jmp *_g_targets+492\n"
    ".globl _Lazy_mmioOpenW\n"
    "_Lazy_mmioOpenW:\n"
    "  pushl $123\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioRead\n"
    "_Proxy_mmioRead:\n"
    "  jmp *_g_targets+496\n"
    ".globl _Lazy_mmioRead\n"
    "_Lazy_mmioRead:\n"
    "  pushl $124\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioRenameA\n"
    "_Proxy_mmioRenameA:\n"
    "  jmp *_g_targets+500\n"
    ".globl _Lazy_mmioRenameA\n"
    "_Lazy_mmioRenameA:\n"
    "  pushl $125\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioRenameW\n"
    "_Proxy_mmioRenameW:\n"
    "  jmp *_g_targets+504\n"
    ".globl _Lazy_mmioRenameW\n"
    "_Lazy_mmioRenameW:\n"
    "  pushl $126\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioSeek\n"
    "_Proxy_mmioSeek:\n"
    "  jmp *_g_targets+508\n"
    ".globl _Lazy_mmioSeek\n"
    "_Lazy_mmioSeek:\n"
    "  pushl $127\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioSendMessage\n"
    "_Proxy_mmioSendMessage:\n"
    "  jmp *_g_targets+512\n"
    ".globl _Lazy_mmioSendMessage\n"
    "_Lazy_mmioSendMessage:\n"
    "  pushl $128\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioSetBuffer\n"
    "_Proxy_mmioSetBuffer:\n"
    "  jmp *_g_targets+516\n"
    ".globl _Lazy_mmioSetBuffer\n"
    "_Lazy_mmioSetBuffer:\n"
    "  pushl $129\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioSetInfo\n"
    "_Proxy_mmioSetInfo:\n"
    "  jmp *_g_targets+520\n"
    ".globl _Lazy_mmioSetInfo\n"
    "_Lazy_mmioSetInfo:\n"
    "  pushl $130\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioStringToFOURCCA\n"
    "_Proxy_mmioStringToFOURCCA:\n"
    "  jmp *_g_targets+524\n"
    ".globl _Lazy_mmioStringToFOURCCA\n"
    "_Lazy_mmioStringToFOURCCA:\n"
    "  pushl $131\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioStringToFOURCCW\n"
    "_Proxy_mmioStringToFOURCCW:\n"
    "  jmp *_g_targets+528\n"
    ".globl _Lazy_mmioStringToFOURCCW\n"
    "_Lazy_mmioStringToFOURCCW:\n"
    "  pushl $132\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmioWrite\n"
    "_Proxy_mmioWrite:\n"
    "  jmp *_g_targets+532\n"
    ".globl _Lazy_mmioWrite\n"
    "_Lazy_mmioWrite:\n"
    "  pushl $133\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmsystemGetVersion\n"
    "_Proxy_mmsystemGetVersion:\n"
    "  jmp *_g_targets+536\n"
    ".globl _Lazy_mmsystemGetVersion\n"
    "_Lazy_mmsystemGetVersion:\n"
    "  pushl $134\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmTaskBlock\n"
    "_Proxy_mmTaskBlock:\n"
    "  jmp *_g_targets+540\n"
    ".globl _Lazy_mmTaskBlock\n"
    "_Lazy_mmTaskBlock:\n"
    "  pushl $135\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmTaskCreate\n"
    "_Proxy_mmTaskCreate:\n"
    "  jmp *_g_targets+544\n"
    ".globl _Lazy_mmTaskCreate\n"
    "_Lazy_mmTaskCreate:\n"
    "  pushl $136\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmTaskSignal\n"
    "_Proxy_mmTaskSignal:\n"
    "  jmp *_g_targets+548\n"
    ".globl _Lazy_mmTaskSignal\n"
    "_Lazy_mmTaskSignal:\n"
    "  pushl $137\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mmTaskYield\n"
    "_Proxy_mmTaskYield:\n"
    "  jmp *_g_targets+552\n"
    ".globl _Lazy_mmTaskYield\n"
    "_Lazy_mmTaskYield:\n"
    "  pushl $138\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mod32Message\n"
    "_Proxy_mod32Message:\n"
    "  jmp *_g_targets+556\n"
    ".globl _Lazy_mod32Message\n"
    "_Lazy_mod32Message:\n"
    "  pushl $139\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_mxd32Message\n"
    "_Proxy_mxd32Message:\n"
    "  jmp *_g_targets+560\n"
    ".globl _Lazy_mxd32Message\n"
    "_Lazy_mxd32Message:\n"
    "  pushl $140\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_sndPlaySoundA\n"
    "_Proxy_sndPlaySoundA:\n"
    "  jmp *_g_targets+564\n"
    ".globl _Lazy_sndPlaySoundA\n"
    "_Lazy_sndPlaySoundA:\n"
    "  pushl $141\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_sndPlaySoundW\n"
    "_Proxy_sndPlaySoundW:\n"
    "  jmp *_g_targets+568\n"
    ".globl _Lazy_sndPlaySoundW\n"
    "_Lazy_sndPlaySoundW:\n"
    "  pushl $142\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_tid32Message\n"
    "_Proxy_tid32Message:\n"
    "  jmp *_g_targets+572\n"
    ".globl _Lazy_tid32Message\n"
    "_Lazy_tid32Message:\n"
    "  pushl $143\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_timeBeginPeriod\n"
    "_Proxy_timeBeginPeriod:\n"
    "  jmp *_g_targets+576\n"
    ".globl _Lazy_timeBeginPeriod\n"
    "_Lazy_timeBeginPeriod:\n"
    "  pushl $144\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_timeEndPeriod\n"
    "_Proxy_timeEndPeriod:\n"
    "  jmp *_g_targets+580\n"
    ".globl _Lazy_timeEndPeriod\n"
    "_Lazy_timeEndPeriod:\n"
    "  pushl $145\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_timeGetDevCaps\n"
    "_Proxy_timeGetDevCaps:\n"
    "  jmp *_g_targets+584\n"
    ".globl _Lazy_timeGetDevCaps\n"
    "_Lazy_timeGetDevCaps:\n"
    "  pushl $146\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_timeGetSystemTime\n"
    "_Proxy_timeGetSystemTime:\n"
    "  jmp *_g_targets+588\n"
    ".globl _Lazy_timeGetSystemTime\n"
    "_Lazy_timeGetSystemTime:\n"
    "  pushl $147\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_timeGetTime\n"
    "_Proxy_timeGetTime:\n"
    "  jmp *_g_targets+592\n"
    ".globl _Lazy_timeGetTime\n"
    "_Lazy_timeGetTime:\n"
    "  pushl $148\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_timeKillEvent\n"
    "_Proxy_timeKillEvent:\n"
    "  jmp *_g_targets+596\n"
    ".globl _Lazy_timeKillEvent\n"
    "_Lazy_timeKillEvent:\n"
    "  pushl $149\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_timeSetEvent\n"
    "_Proxy_timeSetEvent:\n"
    "  jmp *_g_targets+600\n"
    ".globl _Lazy_timeSetEvent\n"
    "_Lazy_timeSetEvent:\n"
    "  pushl $150\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInAddBuffer\n"
    "_Proxy_waveInAddBuffer:\n"
    "  jmp *_g_targets+604\n"
    ".globl _Lazy_waveInAddBuffer\n"
    "_Lazy_waveInAddBuffer:\n"
    "  pushl $151\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInClose\n"
    "_Proxy_waveInClose:\n"
    "  jmp *_g_targets+608\n"
    ".globl _Lazy_waveInClose\n"
    "_Lazy_waveInClose:\n"
    "  pushl $152\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInGetDevCapsA\n"
    "_Proxy_waveInGetDevCapsA:\n"
    "  jmp *_g_targets+612\n"
    ".globl _Lazy_waveInGetDevCapsA\n"
    "_Lazy_waveInGetDevCapsA:\n"
    "  pushl $153\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInGetDevCapsW\n"
    "_Proxy_waveInGetDevCapsW:\n"
    "  jmp *_g_targets+616\n"
    ".globl _Lazy_waveInGetDevCapsW\n"
    "_Lazy_waveInGetDevCapsW:\n"
    "  pushl $154\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInGetErrorTextA\n"
    "_Proxy_waveInGetErrorTextA:\n"
    "  jmp *_g_targets+620\n"
    ".globl _Lazy_waveInGetErrorTextA\n"
    "_Lazy_waveInGetErrorTextA:\n"
    "  pushl $155\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInGetErrorTextW\n"
    "_Proxy_waveInGetErrorTextW:\n"
    "  jmp *_g_targets+624\n"
    ".globl _Lazy_waveInGetErrorTextW\n"
    "_Lazy_waveInGetErrorTextW:\n"
    "  pushl $156\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInGetID\n"
    "_Proxy_waveInGetID:\n"
    "  jmp *_g_targets+628\n"
    ".globl _Lazy_waveInGetID\n"
    "_Lazy_waveInGetID:\n"
    "  pushl $157\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInGetNumDevs\n"
    "_Proxy_waveInGetNumDevs:\n"
    "  jmp *_g_targets+632\n"
    ".globl _Lazy_waveInGetNumDevs\n"
    "_Lazy_waveInGetNumDevs:\n"
    "  pushl $158\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInGetPosition\n"
    "_Proxy_waveInGetPosition:\n"
    "  jmp *_g_targets+636\n"
    ".globl _Lazy_waveInGetPosition\n"
    "_Lazy_waveInGetPosition:\n"
    "  pushl $159\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInMessage\n"
    "_Proxy_waveInMessage:\n"
    "  jmp *_g_targets+640\n"
    ".globl _Lazy_waveInMessage\n"
    "_Lazy_waveInMessage:\n"
    "  pushl $160\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInOpen\n"
    "_Proxy_waveInOpen:\n"
    "  jmp *_g_targets+644\n"
    ".globl _Lazy_waveInOpen\n"
    "_Lazy_waveInOpen:\n"
    "  pushl $161\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInPrepareHeader\n"
    "_Proxy_waveInPrepareHeader:\n"
    "  jmp *_g_targets+648\n"
    ".globl _Lazy_waveInPrepareHeader\n"
    "_Lazy_waveInPrepareHeader:\n"
    "  pushl $162\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInReset\n"
    "_Proxy_waveInReset:\n"
    "  jmp *_g_targets+652\n"
    ".globl _Lazy_waveInReset\n"
    "_Lazy_waveInReset:\n"
    "  pushl $163\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInStart\n"
    "_Proxy_waveInStart:\n"
    "  jmp *_g_targets+656\n"
    ".globl _Lazy_waveInStart\n"
    "_Lazy_waveInStart:\n"
    "  pushl $164\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInStop\n"
    "_Proxy_waveInStop:\n"
    "  jmp *_g_targets+660\n"
    ".globl _Lazy_waveInStop\n"
    "_Lazy_waveInStop:\n"
    "  pushl $165\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveInUnprepareHeader\n"
    "_Proxy_waveInUnprepareHeader:\n"
    "  jmp *_g_targets+664\n"
    ".globl _Lazy_waveInUnprepareHeader\n"
    "_Lazy_waveInUnprepareHeader:\n"
    "  pushl $166\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutBreakLoop\n"
    "_Proxy_waveOutBreakLoop:\n"
    "  jmp *_g_targets+668\n"
    ".globl _Lazy_waveOutBreakLoop\n"
    "_Lazy_waveOutBreakLoop:\n"
    "  pushl $167\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutClose\n"
    "_Proxy_waveOutClose:\n"
    "  jmp *_g_targets+672\n"
    ".globl _Lazy_waveOutClose\n"
    "_Lazy_waveOutClose:\n"
    "  pushl $168\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutGetDevCapsA\n"
    "_Proxy_waveOutGetDevCapsA:\n"
    "  jmp *_g_targets+676\n"
    ".globl _Lazy_waveOutGetDevCapsA\n"
    "_Lazy_waveOutGetDevCapsA:\n"
    "  pushl $169\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutGetDevCapsW\n"
    "_Proxy_waveOutGetDevCapsW:\n"
    "  jmp *_g_targets+680\n"
    ".globl _Lazy_waveOutGetDevCapsW\n"
    "_Lazy_waveOutGetDevCapsW:\n"
    "  pushl $170\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutGetErrorTextA\n"
    "_Proxy_waveOutGetErrorTextA:\n"
    "  jmp *_g_targets+684\n"
    ".globl _Lazy_waveOutGetErrorTextA\n"
    "_Lazy_waveOutGetErrorTextA:\n"
    "  pushl $171\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutGetErrorTextW\n"
    "_Proxy_waveOutGetErrorTextW:\n"
    "  jmp *_g_targets+688\n"
    ".globl _Lazy_waveOutGetErrorTextW\n"
    "_Lazy_waveOutGetErrorTextW:\n"
    "  pushl $172\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutGetID\n"
    "_Proxy_waveOutGetID:\n"
    "  jmp *_g_targets+692\n"
    ".globl _Lazy_waveOutGetID\n"
    "_Lazy_waveOutGetID:\n"
    "  pushl $173\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutGetNumDevs\n"
    "_Proxy_waveOutGetNumDevs:\n"
    "  jmp *_g_targets+696\n"
    ".globl _Lazy_waveOutGetNumDevs\n"
    "_Lazy_waveOutGetNumDevs:\n"
    "  pushl $174\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutGetPitch\n"
    "_Proxy_waveOutGetPitch:\n"
    "  jmp *_g_targets+700\n"
    ".globl _Lazy_waveOutGetPitch\n"
    "_Lazy_waveOutGetPitch:\n"
    "  pushl $175\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutGetPlaybackRate\n"
    "_Proxy_waveOutGetPlaybackRate:\n"
    "  jmp *_g_targets+704\n"
    ".globl _Lazy_waveOutGetPlaybackRate\n"
    "_Lazy_waveOutGetPlaybackRate:\n"
    "  pushl $176\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutGetPosition\n"
    "_Proxy_waveOutGetPosition:\n"
    "  jmp *_g_targets+708\n"
    ".globl _Lazy_waveOutGetPosition\n"
    "_Lazy_waveOutGetPosition:\n"
    "  pushl $177\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutGetVolume\n"
    "_Proxy_waveOutGetVolume:\n"
    "  jmp *_g_targets+712\n"
    ".globl _Lazy_waveOutGetVolume\n"
    "_Lazy_waveOutGetVolume:\n"
    "  pushl $178\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutMessage\n"
    "_Proxy_waveOutMessage:\n"
    "  jmp *_g_targets+716\n"
    ".globl _Lazy_waveOutMessage\n"
    "_Lazy_waveOutMessage:\n"
    "  pushl $179\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutOpen\n"
    "_Proxy_waveOutOpen:\n"
    "  jmp *_g_targets+720\n"
    ".globl _Lazy_waveOutOpen\n"
    "_Lazy_waveOutOpen:\n"
    "  pushl $180\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutPause\n"
    "_Proxy_waveOutPause:\n"
    "  jmp *_g_targets+724\n"
    ".globl _Lazy_waveOutPause\n"
    "_Lazy_waveOutPause:\n"
    "  pushl $181\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutPrepareHeader\n"
    "_Proxy_waveOutPrepareHeader:\n"
    "  jmp *_g_targets+728\n"
    ".globl _Lazy_waveOutPrepareHeader\n"
    "_Lazy_waveOutPrepareHeader:\n"
    "  pushl $182\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutReset\n"
    "_Proxy_waveOutReset:\n"
    "  jmp *_g_targets+732\n"
    ".globl _Lazy_waveOutReset\n"
    "_Lazy_waveOutReset:\n"
    "  pushl $183\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutRestart\n"
    "_Proxy_waveOutRestart:\n"
    "  jmp *_g_targets+736\n"
    ".globl _Lazy_waveOutRestart\n"
    "_Lazy_waveOutRestart:\n"
    "  pushl $184\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutSetPitch\n"
    "_Proxy_waveOutSetPitch:\n"
    "  jmp *_g_targets+740\n"
    ".globl _Lazy_waveOutSetPitch\n"
    "_Lazy_waveOutSetPitch:\n"
    "  pushl $185\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutSetPlaybackRate\n"
    "_Proxy_waveOutSetPlaybackRate:\n"
    "  jmp *_g_targets+744\n"
    ".globl _Lazy_waveOutSetPlaybackRate\n"
    "_Lazy_waveOutSetPlaybackRate:\n"
    "  pushl $186\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutSetVolume\n"
    "_Proxy_waveOutSetVolume:\n"
    "  jmp *_g_targets+748\n"
    ".globl _Lazy_waveOutSetVolume\n"
    "_Lazy_waveOutSetVolume:\n"
    "  pushl $187\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutUnprepareHeader\n"
    "_Proxy_waveOutUnprepareHeader:\n"
    "  jmp *_g_targets+752\n"
    ".globl _Lazy_waveOutUnprepareHeader\n"
    "_Lazy_waveOutUnprepareHeader:\n"
    "  pushl $188\n"
    "  jmp _LazyCommon\n"
    ".globl _Proxy_waveOutWrite\n"
    "_Proxy_waveOutWrite:\n"
    "  jmp *_g_targets+756\n"
    ".globl _Lazy_waveOutWrite\n"
    "_Lazy_waveOutWrite:\n"
    "  pushl $189\n"
    "  jmp _LazyCommon\n"
    "_LazyCommon:\n"
    "  pushal\n"
    "  pushfl\n"
    "  movl 36(%esp), %eax\n"
    "  movl %esp, %ebp\n"
    "  andl $-16, %esp\n"
    "  subl $16, %esp\n"
    "  movl %eax, (%esp)\n"
    "  call _ResolveProxy\n"
    "  movl %ebp, %esp\n"
    "  movl %eax, 36(%esp)\n"
    "  popfl\n"
    "  popal\n"
    "  ret\n"
);

static void InitLazyTargets() {
    extern void Lazy_CloseDriver() __asm__("_Lazy_CloseDriver"); g_targets[0] = reinterpret_cast<void*>(&Lazy_CloseDriver);
    extern void Lazy_DefDriverProc() __asm__("_Lazy_DefDriverProc"); g_targets[1] = reinterpret_cast<void*>(&Lazy_DefDriverProc);
    extern void Lazy_DriverCallback() __asm__("_Lazy_DriverCallback"); g_targets[2] = reinterpret_cast<void*>(&Lazy_DriverCallback);
    extern void Lazy_DrvGetModuleHandle() __asm__("_Lazy_DrvGetModuleHandle"); g_targets[3] = reinterpret_cast<void*>(&Lazy_DrvGetModuleHandle);
    extern void Lazy_GetDriverModuleHandle() __asm__("_Lazy_GetDriverModuleHandle"); g_targets[4] = reinterpret_cast<void*>(&Lazy_GetDriverModuleHandle);
    extern void Lazy_NotifyCallbackData() __asm__("_Lazy_NotifyCallbackData"); g_targets[5] = reinterpret_cast<void*>(&Lazy_NotifyCallbackData);
    extern void Lazy_OpenDriver() __asm__("_Lazy_OpenDriver"); g_targets[6] = reinterpret_cast<void*>(&Lazy_OpenDriver);
    extern void Lazy_PlaySound() __asm__("_Lazy_PlaySound"); g_targets[7] = reinterpret_cast<void*>(&Lazy_PlaySound);
    extern void Lazy_PlaySoundA() __asm__("_Lazy_PlaySoundA"); g_targets[8] = reinterpret_cast<void*>(&Lazy_PlaySoundA);
    extern void Lazy_PlaySoundW() __asm__("_Lazy_PlaySoundW"); g_targets[9] = reinterpret_cast<void*>(&Lazy_PlaySoundW);
    extern void Lazy_SendDriverMessage() __asm__("_Lazy_SendDriverMessage"); g_targets[10] = reinterpret_cast<void*>(&Lazy_SendDriverMessage);
    extern void Lazy_WOW32DriverCallback() __asm__("_Lazy_WOW32DriverCallback"); g_targets[11] = reinterpret_cast<void*>(&Lazy_WOW32DriverCallback);
    extern void Lazy_WOW32ResolveMultiMediaHandle() __asm__("_Lazy_WOW32ResolveMultiMediaHandle"); g_targets[12] = reinterpret_cast<void*>(&Lazy_WOW32ResolveMultiMediaHandle);
    extern void Lazy_WOWAppExit() __asm__("_Lazy_WOWAppExit"); g_targets[13] = reinterpret_cast<void*>(&Lazy_WOWAppExit);
    extern void Lazy_aux32Message() __asm__("_Lazy_aux32Message"); g_targets[14] = reinterpret_cast<void*>(&Lazy_aux32Message);
    extern void Lazy_auxGetDevCapsA() __asm__("_Lazy_auxGetDevCapsA"); g_targets[15] = reinterpret_cast<void*>(&Lazy_auxGetDevCapsA);
    extern void Lazy_auxGetDevCapsW() __asm__("_Lazy_auxGetDevCapsW"); g_targets[16] = reinterpret_cast<void*>(&Lazy_auxGetDevCapsW);
    extern void Lazy_auxGetNumDevs() __asm__("_Lazy_auxGetNumDevs"); g_targets[17] = reinterpret_cast<void*>(&Lazy_auxGetNumDevs);
    extern void Lazy_auxGetVolume() __asm__("_Lazy_auxGetVolume"); g_targets[18] = reinterpret_cast<void*>(&Lazy_auxGetVolume);
    extern void Lazy_auxOutMessage() __asm__("_Lazy_auxOutMessage"); g_targets[19] = reinterpret_cast<void*>(&Lazy_auxOutMessage);
    extern void Lazy_auxSetVolume() __asm__("_Lazy_auxSetVolume"); g_targets[20] = reinterpret_cast<void*>(&Lazy_auxSetVolume);
    extern void Lazy_joy32Message() __asm__("_Lazy_joy32Message"); g_targets[21] = reinterpret_cast<void*>(&Lazy_joy32Message);
    extern void Lazy_joyConfigChanged() __asm__("_Lazy_joyConfigChanged"); g_targets[22] = reinterpret_cast<void*>(&Lazy_joyConfigChanged);
    extern void Lazy_joyGetDevCapsA() __asm__("_Lazy_joyGetDevCapsA"); g_targets[23] = reinterpret_cast<void*>(&Lazy_joyGetDevCapsA);
    extern void Lazy_joyGetDevCapsW() __asm__("_Lazy_joyGetDevCapsW"); g_targets[24] = reinterpret_cast<void*>(&Lazy_joyGetDevCapsW);
    extern void Lazy_joyGetNumDevs() __asm__("_Lazy_joyGetNumDevs"); g_targets[25] = reinterpret_cast<void*>(&Lazy_joyGetNumDevs);
    extern void Lazy_joyGetPos() __asm__("_Lazy_joyGetPos"); g_targets[26] = reinterpret_cast<void*>(&Lazy_joyGetPos);
    extern void Lazy_joyGetPosEx() __asm__("_Lazy_joyGetPosEx"); g_targets[27] = reinterpret_cast<void*>(&Lazy_joyGetPosEx);
    extern void Lazy_joyGetThreshold() __asm__("_Lazy_joyGetThreshold"); g_targets[28] = reinterpret_cast<void*>(&Lazy_joyGetThreshold);
    extern void Lazy_joyReleaseCapture() __asm__("_Lazy_joyReleaseCapture"); g_targets[29] = reinterpret_cast<void*>(&Lazy_joyReleaseCapture);
    extern void Lazy_joySetCapture() __asm__("_Lazy_joySetCapture"); g_targets[30] = reinterpret_cast<void*>(&Lazy_joySetCapture);
    extern void Lazy_joySetThreshold() __asm__("_Lazy_joySetThreshold"); g_targets[31] = reinterpret_cast<void*>(&Lazy_joySetThreshold);
    extern void Lazy_mci32Message() __asm__("_Lazy_mci32Message"); g_targets[32] = reinterpret_cast<void*>(&Lazy_mci32Message);
    extern void Lazy_mciDriverNotify() __asm__("_Lazy_mciDriverNotify"); g_targets[33] = reinterpret_cast<void*>(&Lazy_mciDriverNotify);
    extern void Lazy_mciDriverYield() __asm__("_Lazy_mciDriverYield"); g_targets[34] = reinterpret_cast<void*>(&Lazy_mciDriverYield);
    extern void Lazy_mciExecute() __asm__("_Lazy_mciExecute"); g_targets[35] = reinterpret_cast<void*>(&Lazy_mciExecute);
    extern void Lazy_mciFreeCommandResource() __asm__("_Lazy_mciFreeCommandResource"); g_targets[36] = reinterpret_cast<void*>(&Lazy_mciFreeCommandResource);
    extern void Lazy_mciGetCreatorTask() __asm__("_Lazy_mciGetCreatorTask"); g_targets[37] = reinterpret_cast<void*>(&Lazy_mciGetCreatorTask);
    extern void Lazy_mciGetDeviceIDA() __asm__("_Lazy_mciGetDeviceIDA"); g_targets[38] = reinterpret_cast<void*>(&Lazy_mciGetDeviceIDA);
    extern void Lazy_mciGetDeviceIDFromElementIDA() __asm__("_Lazy_mciGetDeviceIDFromElementIDA"); g_targets[39] = reinterpret_cast<void*>(&Lazy_mciGetDeviceIDFromElementIDA);
    extern void Lazy_mciGetDeviceIDFromElementIDW() __asm__("_Lazy_mciGetDeviceIDFromElementIDW"); g_targets[40] = reinterpret_cast<void*>(&Lazy_mciGetDeviceIDFromElementIDW);
    extern void Lazy_mciGetDeviceIDW() __asm__("_Lazy_mciGetDeviceIDW"); g_targets[41] = reinterpret_cast<void*>(&Lazy_mciGetDeviceIDW);
    extern void Lazy_mciGetDriverData() __asm__("_Lazy_mciGetDriverData"); g_targets[42] = reinterpret_cast<void*>(&Lazy_mciGetDriverData);
    extern void Lazy_mciGetErrorStringA() __asm__("_Lazy_mciGetErrorStringA"); g_targets[43] = reinterpret_cast<void*>(&Lazy_mciGetErrorStringA);
    extern void Lazy_mciGetErrorStringW() __asm__("_Lazy_mciGetErrorStringW"); g_targets[44] = reinterpret_cast<void*>(&Lazy_mciGetErrorStringW);
    extern void Lazy_mciGetYieldProc() __asm__("_Lazy_mciGetYieldProc"); g_targets[45] = reinterpret_cast<void*>(&Lazy_mciGetYieldProc);
    extern void Lazy_mciLoadCommandResource() __asm__("_Lazy_mciLoadCommandResource"); g_targets[46] = reinterpret_cast<void*>(&Lazy_mciLoadCommandResource);
    extern void Lazy_mciSendCommandA() __asm__("_Lazy_mciSendCommandA"); g_targets[47] = reinterpret_cast<void*>(&Lazy_mciSendCommandA);
    extern void Lazy_mciSendCommandW() __asm__("_Lazy_mciSendCommandW"); g_targets[48] = reinterpret_cast<void*>(&Lazy_mciSendCommandW);
    extern void Lazy_mciSendStringA() __asm__("_Lazy_mciSendStringA"); g_targets[49] = reinterpret_cast<void*>(&Lazy_mciSendStringA);
    extern void Lazy_mciSendStringW() __asm__("_Lazy_mciSendStringW"); g_targets[50] = reinterpret_cast<void*>(&Lazy_mciSendStringW);
    extern void Lazy_mciSetDriverData() __asm__("_Lazy_mciSetDriverData"); g_targets[51] = reinterpret_cast<void*>(&Lazy_mciSetDriverData);
    extern void Lazy_mciSetYieldProc() __asm__("_Lazy_mciSetYieldProc"); g_targets[52] = reinterpret_cast<void*>(&Lazy_mciSetYieldProc);
    extern void Lazy_mid32Message() __asm__("_Lazy_mid32Message"); g_targets[53] = reinterpret_cast<void*>(&Lazy_mid32Message);
    extern void Lazy_midiConnect() __asm__("_Lazy_midiConnect"); g_targets[54] = reinterpret_cast<void*>(&Lazy_midiConnect);
    extern void Lazy_midiDisconnect() __asm__("_Lazy_midiDisconnect"); g_targets[55] = reinterpret_cast<void*>(&Lazy_midiDisconnect);
    extern void Lazy_midiInAddBuffer() __asm__("_Lazy_midiInAddBuffer"); g_targets[56] = reinterpret_cast<void*>(&Lazy_midiInAddBuffer);
    extern void Lazy_midiInClose() __asm__("_Lazy_midiInClose"); g_targets[57] = reinterpret_cast<void*>(&Lazy_midiInClose);
    extern void Lazy_midiInGetDevCapsA() __asm__("_Lazy_midiInGetDevCapsA"); g_targets[58] = reinterpret_cast<void*>(&Lazy_midiInGetDevCapsA);
    extern void Lazy_midiInGetDevCapsW() __asm__("_Lazy_midiInGetDevCapsW"); g_targets[59] = reinterpret_cast<void*>(&Lazy_midiInGetDevCapsW);
    extern void Lazy_midiInGetErrorTextA() __asm__("_Lazy_midiInGetErrorTextA"); g_targets[60] = reinterpret_cast<void*>(&Lazy_midiInGetErrorTextA);
    extern void Lazy_midiInGetErrorTextW() __asm__("_Lazy_midiInGetErrorTextW"); g_targets[61] = reinterpret_cast<void*>(&Lazy_midiInGetErrorTextW);
    extern void Lazy_midiInGetID() __asm__("_Lazy_midiInGetID"); g_targets[62] = reinterpret_cast<void*>(&Lazy_midiInGetID);
    extern void Lazy_midiInGetNumDevs() __asm__("_Lazy_midiInGetNumDevs"); g_targets[63] = reinterpret_cast<void*>(&Lazy_midiInGetNumDevs);
    extern void Lazy_midiInMessage() __asm__("_Lazy_midiInMessage"); g_targets[64] = reinterpret_cast<void*>(&Lazy_midiInMessage);
    extern void Lazy_midiInOpen() __asm__("_Lazy_midiInOpen"); g_targets[65] = reinterpret_cast<void*>(&Lazy_midiInOpen);
    extern void Lazy_midiInPrepareHeader() __asm__("_Lazy_midiInPrepareHeader"); g_targets[66] = reinterpret_cast<void*>(&Lazy_midiInPrepareHeader);
    extern void Lazy_midiInReset() __asm__("_Lazy_midiInReset"); g_targets[67] = reinterpret_cast<void*>(&Lazy_midiInReset);
    extern void Lazy_midiInStart() __asm__("_Lazy_midiInStart"); g_targets[68] = reinterpret_cast<void*>(&Lazy_midiInStart);
    extern void Lazy_midiInStop() __asm__("_Lazy_midiInStop"); g_targets[69] = reinterpret_cast<void*>(&Lazy_midiInStop);
    extern void Lazy_midiInUnprepareHeader() __asm__("_Lazy_midiInUnprepareHeader"); g_targets[70] = reinterpret_cast<void*>(&Lazy_midiInUnprepareHeader);
    extern void Lazy_midiOutCacheDrumPatches() __asm__("_Lazy_midiOutCacheDrumPatches"); g_targets[71] = reinterpret_cast<void*>(&Lazy_midiOutCacheDrumPatches);
    extern void Lazy_midiOutCachePatches() __asm__("_Lazy_midiOutCachePatches"); g_targets[72] = reinterpret_cast<void*>(&Lazy_midiOutCachePatches);
    extern void Lazy_midiOutClose() __asm__("_Lazy_midiOutClose"); g_targets[73] = reinterpret_cast<void*>(&Lazy_midiOutClose);
    extern void Lazy_midiOutGetDevCapsA() __asm__("_Lazy_midiOutGetDevCapsA"); g_targets[74] = reinterpret_cast<void*>(&Lazy_midiOutGetDevCapsA);
    extern void Lazy_midiOutGetDevCapsW() __asm__("_Lazy_midiOutGetDevCapsW"); g_targets[75] = reinterpret_cast<void*>(&Lazy_midiOutGetDevCapsW);
    extern void Lazy_midiOutGetErrorTextA() __asm__("_Lazy_midiOutGetErrorTextA"); g_targets[76] = reinterpret_cast<void*>(&Lazy_midiOutGetErrorTextA);
    extern void Lazy_midiOutGetErrorTextW() __asm__("_Lazy_midiOutGetErrorTextW"); g_targets[77] = reinterpret_cast<void*>(&Lazy_midiOutGetErrorTextW);
    extern void Lazy_midiOutGetID() __asm__("_Lazy_midiOutGetID"); g_targets[78] = reinterpret_cast<void*>(&Lazy_midiOutGetID);
    extern void Lazy_midiOutGetNumDevs() __asm__("_Lazy_midiOutGetNumDevs"); g_targets[79] = reinterpret_cast<void*>(&Lazy_midiOutGetNumDevs);
    extern void Lazy_midiOutGetVolume() __asm__("_Lazy_midiOutGetVolume"); g_targets[80] = reinterpret_cast<void*>(&Lazy_midiOutGetVolume);
    extern void Lazy_midiOutLongMsg() __asm__("_Lazy_midiOutLongMsg"); g_targets[81] = reinterpret_cast<void*>(&Lazy_midiOutLongMsg);
    extern void Lazy_midiOutMessage() __asm__("_Lazy_midiOutMessage"); g_targets[82] = reinterpret_cast<void*>(&Lazy_midiOutMessage);
    extern void Lazy_midiOutOpen() __asm__("_Lazy_midiOutOpen"); g_targets[83] = reinterpret_cast<void*>(&Lazy_midiOutOpen);
    extern void Lazy_midiOutPrepareHeader() __asm__("_Lazy_midiOutPrepareHeader"); g_targets[84] = reinterpret_cast<void*>(&Lazy_midiOutPrepareHeader);
    extern void Lazy_midiOutReset() __asm__("_Lazy_midiOutReset"); g_targets[85] = reinterpret_cast<void*>(&Lazy_midiOutReset);
    extern void Lazy_midiOutSetVolume() __asm__("_Lazy_midiOutSetVolume"); g_targets[86] = reinterpret_cast<void*>(&Lazy_midiOutSetVolume);
    extern void Lazy_midiOutShortMsg() __asm__("_Lazy_midiOutShortMsg"); g_targets[87] = reinterpret_cast<void*>(&Lazy_midiOutShortMsg);
    extern void Lazy_midiOutUnprepareHeader() __asm__("_Lazy_midiOutUnprepareHeader"); g_targets[88] = reinterpret_cast<void*>(&Lazy_midiOutUnprepareHeader);
    extern void Lazy_midiStreamClose() __asm__("_Lazy_midiStreamClose"); g_targets[89] = reinterpret_cast<void*>(&Lazy_midiStreamClose);
    extern void Lazy_midiStreamOpen() __asm__("_Lazy_midiStreamOpen"); g_targets[90] = reinterpret_cast<void*>(&Lazy_midiStreamOpen);
    extern void Lazy_midiStreamOut() __asm__("_Lazy_midiStreamOut"); g_targets[91] = reinterpret_cast<void*>(&Lazy_midiStreamOut);
    extern void Lazy_midiStreamPause() __asm__("_Lazy_midiStreamPause"); g_targets[92] = reinterpret_cast<void*>(&Lazy_midiStreamPause);
    extern void Lazy_midiStreamPosition() __asm__("_Lazy_midiStreamPosition"); g_targets[93] = reinterpret_cast<void*>(&Lazy_midiStreamPosition);
    extern void Lazy_midiStreamProperty() __asm__("_Lazy_midiStreamProperty"); g_targets[94] = reinterpret_cast<void*>(&Lazy_midiStreamProperty);
    extern void Lazy_midiStreamRestart() __asm__("_Lazy_midiStreamRestart"); g_targets[95] = reinterpret_cast<void*>(&Lazy_midiStreamRestart);
    extern void Lazy_midiStreamStop() __asm__("_Lazy_midiStreamStop"); g_targets[96] = reinterpret_cast<void*>(&Lazy_midiStreamStop);
    extern void Lazy_mixerClose() __asm__("_Lazy_mixerClose"); g_targets[97] = reinterpret_cast<void*>(&Lazy_mixerClose);
    extern void Lazy_mixerGetControlDetailsA() __asm__("_Lazy_mixerGetControlDetailsA"); g_targets[98] = reinterpret_cast<void*>(&Lazy_mixerGetControlDetailsA);
    extern void Lazy_mixerGetControlDetailsW() __asm__("_Lazy_mixerGetControlDetailsW"); g_targets[99] = reinterpret_cast<void*>(&Lazy_mixerGetControlDetailsW);
    extern void Lazy_mixerGetDevCapsA() __asm__("_Lazy_mixerGetDevCapsA"); g_targets[100] = reinterpret_cast<void*>(&Lazy_mixerGetDevCapsA);
    extern void Lazy_mixerGetDevCapsW() __asm__("_Lazy_mixerGetDevCapsW"); g_targets[101] = reinterpret_cast<void*>(&Lazy_mixerGetDevCapsW);
    extern void Lazy_mixerGetID() __asm__("_Lazy_mixerGetID"); g_targets[102] = reinterpret_cast<void*>(&Lazy_mixerGetID);
    extern void Lazy_mixerGetLineControlsA() __asm__("_Lazy_mixerGetLineControlsA"); g_targets[103] = reinterpret_cast<void*>(&Lazy_mixerGetLineControlsA);
    extern void Lazy_mixerGetLineControlsW() __asm__("_Lazy_mixerGetLineControlsW"); g_targets[104] = reinterpret_cast<void*>(&Lazy_mixerGetLineControlsW);
    extern void Lazy_mixerGetLineInfoA() __asm__("_Lazy_mixerGetLineInfoA"); g_targets[105] = reinterpret_cast<void*>(&Lazy_mixerGetLineInfoA);
    extern void Lazy_mixerGetLineInfoW() __asm__("_Lazy_mixerGetLineInfoW"); g_targets[106] = reinterpret_cast<void*>(&Lazy_mixerGetLineInfoW);
    extern void Lazy_mixerGetNumDevs() __asm__("_Lazy_mixerGetNumDevs"); g_targets[107] = reinterpret_cast<void*>(&Lazy_mixerGetNumDevs);
    extern void Lazy_mixerMessage() __asm__("_Lazy_mixerMessage"); g_targets[108] = reinterpret_cast<void*>(&Lazy_mixerMessage);
    extern void Lazy_mixerOpen() __asm__("_Lazy_mixerOpen"); g_targets[109] = reinterpret_cast<void*>(&Lazy_mixerOpen);
    extern void Lazy_mixerSetControlDetails() __asm__("_Lazy_mixerSetControlDetails"); g_targets[110] = reinterpret_cast<void*>(&Lazy_mixerSetControlDetails);
    extern void Lazy_mmDrvInstall() __asm__("_Lazy_mmDrvInstall"); g_targets[111] = reinterpret_cast<void*>(&Lazy_mmDrvInstall);
    extern void Lazy_mmGetCurrentTask() __asm__("_Lazy_mmGetCurrentTask"); g_targets[112] = reinterpret_cast<void*>(&Lazy_mmGetCurrentTask);
    extern void Lazy_mmioAdvance() __asm__("_Lazy_mmioAdvance"); g_targets[113] = reinterpret_cast<void*>(&Lazy_mmioAdvance);
    extern void Lazy_mmioAscend() __asm__("_Lazy_mmioAscend"); g_targets[114] = reinterpret_cast<void*>(&Lazy_mmioAscend);
    extern void Lazy_mmioClose() __asm__("_Lazy_mmioClose"); g_targets[115] = reinterpret_cast<void*>(&Lazy_mmioClose);
    extern void Lazy_mmioCreateChunk() __asm__("_Lazy_mmioCreateChunk"); g_targets[116] = reinterpret_cast<void*>(&Lazy_mmioCreateChunk);
    extern void Lazy_mmioDescend() __asm__("_Lazy_mmioDescend"); g_targets[117] = reinterpret_cast<void*>(&Lazy_mmioDescend);
    extern void Lazy_mmioFlush() __asm__("_Lazy_mmioFlush"); g_targets[118] = reinterpret_cast<void*>(&Lazy_mmioFlush);
    extern void Lazy_mmioGetInfo() __asm__("_Lazy_mmioGetInfo"); g_targets[119] = reinterpret_cast<void*>(&Lazy_mmioGetInfo);
    extern void Lazy_mmioInstallIOProcA() __asm__("_Lazy_mmioInstallIOProcA"); g_targets[120] = reinterpret_cast<void*>(&Lazy_mmioInstallIOProcA);
    extern void Lazy_mmioInstallIOProcW() __asm__("_Lazy_mmioInstallIOProcW"); g_targets[121] = reinterpret_cast<void*>(&Lazy_mmioInstallIOProcW);
    extern void Lazy_mmioOpenA() __asm__("_Lazy_mmioOpenA"); g_targets[122] = reinterpret_cast<void*>(&Lazy_mmioOpenA);
    extern void Lazy_mmioOpenW() __asm__("_Lazy_mmioOpenW"); g_targets[123] = reinterpret_cast<void*>(&Lazy_mmioOpenW);
    extern void Lazy_mmioRead() __asm__("_Lazy_mmioRead"); g_targets[124] = reinterpret_cast<void*>(&Lazy_mmioRead);
    extern void Lazy_mmioRenameA() __asm__("_Lazy_mmioRenameA"); g_targets[125] = reinterpret_cast<void*>(&Lazy_mmioRenameA);
    extern void Lazy_mmioRenameW() __asm__("_Lazy_mmioRenameW"); g_targets[126] = reinterpret_cast<void*>(&Lazy_mmioRenameW);
    extern void Lazy_mmioSeek() __asm__("_Lazy_mmioSeek"); g_targets[127] = reinterpret_cast<void*>(&Lazy_mmioSeek);
    extern void Lazy_mmioSendMessage() __asm__("_Lazy_mmioSendMessage"); g_targets[128] = reinterpret_cast<void*>(&Lazy_mmioSendMessage);
    extern void Lazy_mmioSetBuffer() __asm__("_Lazy_mmioSetBuffer"); g_targets[129] = reinterpret_cast<void*>(&Lazy_mmioSetBuffer);
    extern void Lazy_mmioSetInfo() __asm__("_Lazy_mmioSetInfo"); g_targets[130] = reinterpret_cast<void*>(&Lazy_mmioSetInfo);
    extern void Lazy_mmioStringToFOURCCA() __asm__("_Lazy_mmioStringToFOURCCA"); g_targets[131] = reinterpret_cast<void*>(&Lazy_mmioStringToFOURCCA);
    extern void Lazy_mmioStringToFOURCCW() __asm__("_Lazy_mmioStringToFOURCCW"); g_targets[132] = reinterpret_cast<void*>(&Lazy_mmioStringToFOURCCW);
    extern void Lazy_mmioWrite() __asm__("_Lazy_mmioWrite"); g_targets[133] = reinterpret_cast<void*>(&Lazy_mmioWrite);
    extern void Lazy_mmsystemGetVersion() __asm__("_Lazy_mmsystemGetVersion"); g_targets[134] = reinterpret_cast<void*>(&Lazy_mmsystemGetVersion);
    extern void Lazy_mmTaskBlock() __asm__("_Lazy_mmTaskBlock"); g_targets[135] = reinterpret_cast<void*>(&Lazy_mmTaskBlock);
    extern void Lazy_mmTaskCreate() __asm__("_Lazy_mmTaskCreate"); g_targets[136] = reinterpret_cast<void*>(&Lazy_mmTaskCreate);
    extern void Lazy_mmTaskSignal() __asm__("_Lazy_mmTaskSignal"); g_targets[137] = reinterpret_cast<void*>(&Lazy_mmTaskSignal);
    extern void Lazy_mmTaskYield() __asm__("_Lazy_mmTaskYield"); g_targets[138] = reinterpret_cast<void*>(&Lazy_mmTaskYield);
    extern void Lazy_mod32Message() __asm__("_Lazy_mod32Message"); g_targets[139] = reinterpret_cast<void*>(&Lazy_mod32Message);
    extern void Lazy_mxd32Message() __asm__("_Lazy_mxd32Message"); g_targets[140] = reinterpret_cast<void*>(&Lazy_mxd32Message);
    extern void Lazy_sndPlaySoundA() __asm__("_Lazy_sndPlaySoundA"); g_targets[141] = reinterpret_cast<void*>(&Lazy_sndPlaySoundA);
    extern void Lazy_sndPlaySoundW() __asm__("_Lazy_sndPlaySoundW"); g_targets[142] = reinterpret_cast<void*>(&Lazy_sndPlaySoundW);
    extern void Lazy_tid32Message() __asm__("_Lazy_tid32Message"); g_targets[143] = reinterpret_cast<void*>(&Lazy_tid32Message);
    extern void Lazy_timeBeginPeriod() __asm__("_Lazy_timeBeginPeriod"); g_targets[144] = reinterpret_cast<void*>(&Lazy_timeBeginPeriod);
    extern void Lazy_timeEndPeriod() __asm__("_Lazy_timeEndPeriod"); g_targets[145] = reinterpret_cast<void*>(&Lazy_timeEndPeriod);
    extern void Lazy_timeGetDevCaps() __asm__("_Lazy_timeGetDevCaps"); g_targets[146] = reinterpret_cast<void*>(&Lazy_timeGetDevCaps);
    extern void Lazy_timeGetSystemTime() __asm__("_Lazy_timeGetSystemTime"); g_targets[147] = reinterpret_cast<void*>(&Lazy_timeGetSystemTime);
    extern void Lazy_timeGetTime() __asm__("_Lazy_timeGetTime"); g_targets[148] = reinterpret_cast<void*>(&Lazy_timeGetTime);
    extern void Lazy_timeKillEvent() __asm__("_Lazy_timeKillEvent"); g_targets[149] = reinterpret_cast<void*>(&Lazy_timeKillEvent);
    extern void Lazy_timeSetEvent() __asm__("_Lazy_timeSetEvent"); g_targets[150] = reinterpret_cast<void*>(&Lazy_timeSetEvent);
    extern void Lazy_waveInAddBuffer() __asm__("_Lazy_waveInAddBuffer"); g_targets[151] = reinterpret_cast<void*>(&Lazy_waveInAddBuffer);
    extern void Lazy_waveInClose() __asm__("_Lazy_waveInClose"); g_targets[152] = reinterpret_cast<void*>(&Lazy_waveInClose);
    extern void Lazy_waveInGetDevCapsA() __asm__("_Lazy_waveInGetDevCapsA"); g_targets[153] = reinterpret_cast<void*>(&Lazy_waveInGetDevCapsA);
    extern void Lazy_waveInGetDevCapsW() __asm__("_Lazy_waveInGetDevCapsW"); g_targets[154] = reinterpret_cast<void*>(&Lazy_waveInGetDevCapsW);
    extern void Lazy_waveInGetErrorTextA() __asm__("_Lazy_waveInGetErrorTextA"); g_targets[155] = reinterpret_cast<void*>(&Lazy_waveInGetErrorTextA);
    extern void Lazy_waveInGetErrorTextW() __asm__("_Lazy_waveInGetErrorTextW"); g_targets[156] = reinterpret_cast<void*>(&Lazy_waveInGetErrorTextW);
    extern void Lazy_waveInGetID() __asm__("_Lazy_waveInGetID"); g_targets[157] = reinterpret_cast<void*>(&Lazy_waveInGetID);
    extern void Lazy_waveInGetNumDevs() __asm__("_Lazy_waveInGetNumDevs"); g_targets[158] = reinterpret_cast<void*>(&Lazy_waveInGetNumDevs);
    extern void Lazy_waveInGetPosition() __asm__("_Lazy_waveInGetPosition"); g_targets[159] = reinterpret_cast<void*>(&Lazy_waveInGetPosition);
    extern void Lazy_waveInMessage() __asm__("_Lazy_waveInMessage"); g_targets[160] = reinterpret_cast<void*>(&Lazy_waveInMessage);
    extern void Lazy_waveInOpen() __asm__("_Lazy_waveInOpen"); g_targets[161] = reinterpret_cast<void*>(&Lazy_waveInOpen);
    extern void Lazy_waveInPrepareHeader() __asm__("_Lazy_waveInPrepareHeader"); g_targets[162] = reinterpret_cast<void*>(&Lazy_waveInPrepareHeader);
    extern void Lazy_waveInReset() __asm__("_Lazy_waveInReset"); g_targets[163] = reinterpret_cast<void*>(&Lazy_waveInReset);
    extern void Lazy_waveInStart() __asm__("_Lazy_waveInStart"); g_targets[164] = reinterpret_cast<void*>(&Lazy_waveInStart);
    extern void Lazy_waveInStop() __asm__("_Lazy_waveInStop"); g_targets[165] = reinterpret_cast<void*>(&Lazy_waveInStop);
    extern void Lazy_waveInUnprepareHeader() __asm__("_Lazy_waveInUnprepareHeader"); g_targets[166] = reinterpret_cast<void*>(&Lazy_waveInUnprepareHeader);
    extern void Lazy_waveOutBreakLoop() __asm__("_Lazy_waveOutBreakLoop"); g_targets[167] = reinterpret_cast<void*>(&Lazy_waveOutBreakLoop);
    extern void Lazy_waveOutClose() __asm__("_Lazy_waveOutClose"); g_targets[168] = reinterpret_cast<void*>(&Lazy_waveOutClose);
    extern void Lazy_waveOutGetDevCapsA() __asm__("_Lazy_waveOutGetDevCapsA"); g_targets[169] = reinterpret_cast<void*>(&Lazy_waveOutGetDevCapsA);
    extern void Lazy_waveOutGetDevCapsW() __asm__("_Lazy_waveOutGetDevCapsW"); g_targets[170] = reinterpret_cast<void*>(&Lazy_waveOutGetDevCapsW);
    extern void Lazy_waveOutGetErrorTextA() __asm__("_Lazy_waveOutGetErrorTextA"); g_targets[171] = reinterpret_cast<void*>(&Lazy_waveOutGetErrorTextA);
    extern void Lazy_waveOutGetErrorTextW() __asm__("_Lazy_waveOutGetErrorTextW"); g_targets[172] = reinterpret_cast<void*>(&Lazy_waveOutGetErrorTextW);
    extern void Lazy_waveOutGetID() __asm__("_Lazy_waveOutGetID"); g_targets[173] = reinterpret_cast<void*>(&Lazy_waveOutGetID);
    extern void Lazy_waveOutGetNumDevs() __asm__("_Lazy_waveOutGetNumDevs"); g_targets[174] = reinterpret_cast<void*>(&Lazy_waveOutGetNumDevs);
    extern void Lazy_waveOutGetPitch() __asm__("_Lazy_waveOutGetPitch"); g_targets[175] = reinterpret_cast<void*>(&Lazy_waveOutGetPitch);
    extern void Lazy_waveOutGetPlaybackRate() __asm__("_Lazy_waveOutGetPlaybackRate"); g_targets[176] = reinterpret_cast<void*>(&Lazy_waveOutGetPlaybackRate);
    extern void Lazy_waveOutGetPosition() __asm__("_Lazy_waveOutGetPosition"); g_targets[177] = reinterpret_cast<void*>(&Lazy_waveOutGetPosition);
    extern void Lazy_waveOutGetVolume() __asm__("_Lazy_waveOutGetVolume"); g_targets[178] = reinterpret_cast<void*>(&Lazy_waveOutGetVolume);
    extern void Lazy_waveOutMessage() __asm__("_Lazy_waveOutMessage"); g_targets[179] = reinterpret_cast<void*>(&Lazy_waveOutMessage);
    extern void Lazy_waveOutOpen() __asm__("_Lazy_waveOutOpen"); g_targets[180] = reinterpret_cast<void*>(&Lazy_waveOutOpen);
    extern void Lazy_waveOutPause() __asm__("_Lazy_waveOutPause"); g_targets[181] = reinterpret_cast<void*>(&Lazy_waveOutPause);
    extern void Lazy_waveOutPrepareHeader() __asm__("_Lazy_waveOutPrepareHeader"); g_targets[182] = reinterpret_cast<void*>(&Lazy_waveOutPrepareHeader);
    extern void Lazy_waveOutReset() __asm__("_Lazy_waveOutReset"); g_targets[183] = reinterpret_cast<void*>(&Lazy_waveOutReset);
    extern void Lazy_waveOutRestart() __asm__("_Lazy_waveOutRestart"); g_targets[184] = reinterpret_cast<void*>(&Lazy_waveOutRestart);
    extern void Lazy_waveOutSetPitch() __asm__("_Lazy_waveOutSetPitch"); g_targets[185] = reinterpret_cast<void*>(&Lazy_waveOutSetPitch);
    extern void Lazy_waveOutSetPlaybackRate() __asm__("_Lazy_waveOutSetPlaybackRate"); g_targets[186] = reinterpret_cast<void*>(&Lazy_waveOutSetPlaybackRate);
    extern void Lazy_waveOutSetVolume() __asm__("_Lazy_waveOutSetVolume"); g_targets[187] = reinterpret_cast<void*>(&Lazy_waveOutSetVolume);
    extern void Lazy_waveOutUnprepareHeader() __asm__("_Lazy_waveOutUnprepareHeader"); g_targets[188] = reinterpret_cast<void*>(&Lazy_waveOutUnprepareHeader);
    extern void Lazy_waveOutWrite() __asm__("_Lazy_waveOutWrite"); g_targets[189] = reinterpret_cast<void*>(&Lazy_waveOutWrite);
}

// ---- Global bridge state ----
static CRITICAL_SECTION g_lock;
static volatile LONG g_running = 0;
static HANDLE g_thread = nullptr;
static wchar_t g_statePath[MAX_PATH] = {};
static wchar_t g_stateTmpPath[MAX_PATH] = {};
static wchar_t g_logPath[MAX_PATH] = {};

static uintptr_t g_exeBase = 0;
static uintptr_t g_srvBase = 0;
static uintptr_t g_cliBase = 0;

static bool g_hookHandleDestruction = false;
static bool g_hookQueueMessage = false;
static bool g_hookExitLevel = false;
static bool g_hookBonusSuccess = false;
static bool g_hookCreditsEnd = false;

static void* g_trampHandleDestruction = nullptr;
static void* g_trampQueueMessage = nullptr;
static void* g_trampExitLevel = nullptr;
static void* g_trampBonusSuccess = nullptr;
static uintptr_t g_origCreditsTerm = 0;

// Achievement live state
static std::string g_currentWorld;
static int g_difficulty = -1;
static bool g_creditsCompleted = false;
static bool g_nightcrawlerEliteKilled = false;
static bool g_nightcrawlerCommanderKilled = false;
static bool g_triedSaveChen = false;
static uint32_t g_critterKills = 0;
static uint32_t g_playerKillsHooked = 0;
static uint32_t g_ramEnemyKills = 0;
static uint32_t g_ramDeaths = 0;
static int32_t g_ramMaxHealth = 0;
static float g_ramMaxSlowMo = 0.0f;
static std::set<std::string> g_bonusCompleted;
static std::set<std::string> g_bonusCompletedExtreme;
static std::map<std::string, uint32_t> g_weaponKills;
static std::map<std::string, uint32_t> g_levelExitHostiles;
static int g_chenCmdLogs = 0;
static int g_enemyNameLogs = 0;
static volatile LONG g_dirty = 0;

static void LogMsg(const char* fmt, ...) {
    if (!g_logPath[0]) return;
    FILE* f = _wfopen(g_logPath, L"a");
    if (!f) return;
    SYSTEMTIME st;
    GetLocalTime(&st);
    std::fprintf(f, "[%02u:%02u:%02u.%03u] ", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds);
    va_list ap;
    va_start(ap, fmt);
    std::vfprintf(f, fmt, ap);
    va_end(ap);
    std::fputc('\n', f);
    std::fclose(f);
}

static bool ReadMem(uintptr_t addr, void* out, size_t n) {
    if (addr < 0x10000u || !out || n == 0) return false;
    SIZE_T got = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(addr), out, n, &got) && got == n;
}

static std::string ToLower(const std::string& s) {
    std::string r = s;
    for (char& c : r) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return r;
}

static std::string JsonEscape(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 8);
    for (char c : s) {
        if (c == '\\') out += "\\\\";
        else if (c == '"') out += "\\\"";
        else if (static_cast<unsigned char>(c) >= 0x20) out += c;
    }
    return out;
}

static std::string NormalizeWorld(const std::string& raw) {
    std::string s = raw;
    for (char& c : s) if (c == '/') c = '\\';
    size_t slash = s.rfind('\\');
    if (slash != std::string::npos) s = s.substr(slash + 1);
    s = ToLower(s);
    if (s.size() > 9 && s.substr(s.size() - 9) == ".world00p") s.resize(s.size() - 9);
    else if (s.size() > 8 && s.substr(s.size() - 8) == ".world00") s.resize(s.size() - 8);
    return s;
}

static std::string ReadCurrentWorld() {
    if (!g_exeBase) return "";
    char buf[96] = {};
    if (!ReadMem(g_exeBase + EXE_MAP_OFFSET, buf, 90)) return "";
    buf[90] = '\0';
    return NormalizeWorld(buf);
}

static int ReadCurrentDifficulty() {
    if (!g_cliBase) return -1;
    uintptr_t profPtr = 0;
    if (!ReadMem(g_cliBase + CLI_RVA_G_PPROFILEMGR, &profPtr, sizeof(profPtr)) || profPtr < 0x10000u) return -1;
    uint8_t diff = 0xFF;
    if (!ReadMem(profPtr + 0xA5u, &diff, 1)) return -1;
    if (diff > 3) return -1;
    return static_cast<int>(diff);
}

static void FlushStateLocked() {
    if (!g_statePath[0]) return;
    FILE* f = _wfopen(g_stateTmpPath, L"w");
    if (!f) return;

    std::fprintf(f, "{\n");
    std::fprintf(f, "  \"bridge\": \"fearxp2_winmm_bridge\",\n");
    std::fprintf(f, "  \"version\": 1,\n");
    std::fprintf(f, "  \"pid\": %lu,\n", static_cast<unsigned long>(GetCurrentProcessId()));
    std::fprintf(f, "  \"world\": \"%s\",\n", JsonEscape(g_currentWorld).c_str());
    std::fprintf(f, "  \"difficulty\": %d,\n", g_difficulty);
    std::fprintf(f, "  \"credits_completed\": %s,\n", g_creditsCompleted ? "true" : "false");
    std::fprintf(f, "  \"nightcrawler_elite_killed\": %s,\n", g_nightcrawlerEliteKilled ? "true" : "false");
    std::fprintf(f, "  \"nightcrawler_commander_killed\": %s,\n", g_nightcrawlerCommanderKilled ? "true" : "false");
    std::fprintf(f, "  \"tried_save_chen\": %s,\n", g_triedSaveChen ? "true" : "false");
    std::fprintf(f, "  \"critter_kills\": %u,\n", g_critterKills);
    std::fprintf(f, "  \"player_kills_hooked\": %u,\n", g_playerKillsHooked);
    std::fprintf(f, "  \"ram_enemy_kills\": %u,\n", g_ramEnemyKills);
    std::fprintf(f, "  \"ram_deaths\": %u,\n", g_ramDeaths);
    std::fprintf(f, "  \"ram_max_health\": %d,\n", g_ramMaxHealth);
    std::fprintf(f, "  \"ram_max_slowmo\": %.2f,\n", static_cast<double>(g_ramMaxSlowMo));

    std::fprintf(f, "  \"bonus_completed\": [");
    bool first = true;
    for (const auto& m : g_bonusCompleted) {
        std::fprintf(f, "%s\"%s\"", first ? "" : ", ", JsonEscape(m).c_str());
        first = false;
    }
    std::fprintf(f, "],\n");

    std::fprintf(f, "  \"bonus_completed_extreme\": [");
    first = true;
    for (const auto& m : g_bonusCompletedExtreme) {
        std::fprintf(f, "%s\"%s\"", first ? "" : ", ", JsonEscape(m).c_str());
        first = false;
    }
    std::fprintf(f, "],\n");

    std::fprintf(f, "  \"weapon_kills\": {");
    first = true;
    for (const auto& kv : g_weaponKills) {
        std::fprintf(f, "%s\"%s\": %u", first ? "" : ", ", JsonEscape(kv.first).c_str(), kv.second);
        first = false;
    }
    std::fprintf(f, "},\n");

    std::fprintf(f, "  \"level_exit_remaining_hostiles\": {");
    first = true;
    for (const auto& kv : g_levelExitHostiles) {
        std::fprintf(f, "%s\"%s\": %u", first ? "" : ", ", JsonEscape(kv.first).c_str(), kv.second);
        first = false;
    }
    std::fprintf(f, "},\n");

    std::fprintf(f, "  \"hooks\": {\n");
    std::fprintf(f, "    \"handle_destruction\": %s,\n", g_hookHandleDestruction ? "true" : "false");
    std::fprintf(f, "    \"queue_message\": %s,\n", g_hookQueueMessage ? "true" : "false");
    std::fprintf(f, "    \"exit_level\": %s,\n", g_hookExitLevel ? "true" : "false");
    std::fprintf(f, "    \"bonus_success\": %s,\n", g_hookBonusSuccess ? "true" : "false");
    std::fprintf(f, "    \"credits_end\": %s\n", g_hookCreditsEnd ? "true" : "false");
    std::fprintf(f, "  }\n");
    std::fprintf(f, "}\n");
    std::fclose(f);
    MoveFileExW(g_stateTmpPath, g_statePath, MOVEFILE_REPLACE_EXISTING);
    InterlockedExchange(&g_dirty, 0);
}

// ---- Safe LithTech helpers ----
static void* SafeHandleToObject(void* hObj) {
    if (!g_srvBase || !hObj) return nullptr;
    uintptr_t pServer = 0;
    if (!ReadMem(g_srvBase + SRV_RVA_G_PLTSERVER, &pServer, sizeof(pServer)) || pServer < 0x10000u) return nullptr;
    uintptr_t fnAddr = 0;
    if (!ReadMem(pServer + 0x5Cu, &fnAddr, sizeof(fnAddr)) || fnAddr < 0x10000u) return nullptr;
    using Fn = void* (__cdecl*)(void*);
    return reinterpret_cast<Fn>(fnAddr)(hObj);
}

static std::string SafeGetObjectName(void* hObj) {
    if (!g_srvBase || !hObj) return "";
    uintptr_t pServer = 0;
    if (!ReadMem(g_srvBase + SRV_RVA_G_PLTSERVER, &pServer, sizeof(pServer)) || pServer < 0x10000u) return "";
    uintptr_t vtbl = 0;
    if (!ReadMem(pServer, &vtbl, sizeof(vtbl)) || vtbl < 0x10000u) return "";
    uintptr_t fnAddr = 0;
    if (!ReadMem(vtbl + 0x1C0u, &fnAddr, sizeof(fnAddr)) || fnAddr < 0x10000u) return "";
    char buf[128] = {};
    using Fn = uint32_t (__thiscall*)(void*, void*, char*, uint32_t);
    reinterpret_cast<Fn>(fnAddr)(reinterpret_cast<void*>(pServer), hObj, buf, sizeof(buf));
    buf[sizeof(buf) - 1] = '\0';
    return std::string(buf);
}

static std::string SafeGetRecordName(void* hRecord) {
    if (!g_srvBase || !hRecord) return "";
    uintptr_t pDb = 0;
    if (!ReadMem(g_srvBase + SRV_RVA_G_PLTDATABASE, &pDb, sizeof(pDb)) || pDb < 0x10000u) return "";
    uintptr_t vtbl = 0;
    if (!ReadMem(pDb, &vtbl, sizeof(vtbl)) || vtbl < 0x10000u) return "";
    uintptr_t fnAddr = 0;
    if (!ReadMem(vtbl + 0x4Cu, &fnAddr, sizeof(fnAddr)) || fnAddr < 0x10000u) return "";
    using Fn = const char* (__thiscall*)(void*, void*);
    const char* s = reinterpret_cast<Fn>(fnAddr)(reinterpret_cast<void*>(pDb), hRecord);
    if (!s || reinterpret_cast<uintptr_t>(s) < 0x10000u) return "";
    char buf[128] = {};
    if (!ReadMem(reinterpret_cast<uintptr_t>(s), buf, sizeof(buf) - 1)) {
        for (size_t i = 0; i < sizeof(buf) - 1; ++i) {
            if (!ReadMem(reinterpret_cast<uintptr_t>(s) + i, &buf[i], 1) || buf[i] == '\0') {
                buf[i] = '\0';
                break;
            }
        }
    }
    buf[sizeof(buf) - 1] = '\0';
    return std::string(buf);
}

static bool IsCritterName(const std::string& low) {
    return low.find("critter") != std::string::npos ||
           low.find("rat") != std::string::npos ||
           low.find("crow") != std::string::npos ||
           low.find("roach") != std::string::npos ||
           low.find("pigeon") != std::string::npos ||
           low.find("seagull") != std::string::npos ||
           low.find("bird") != std::string::npos;
}

static bool IsFriendlyName(const std::string& low) {
    return low.find("chen") != std::string::npos ||
           low.find("jin") != std::string::npos ||
           low.find("jankowski") != std::string::npos ||
           low.find("betters") != std::string::npos ||
           low.find("holiday") != std::string::npos ||
           low.find("raynes") != std::string::npos ||
           low.find("ally") != std::string::npos ||
           low.find("friendly") != std::string::npos ||
           low.find("civilian") != std::string::npos ||
           low.find("player") != std::string::npos;
}

// ---- Hook 1: CDestructible::HandleDestruction (GameServer + 0x19F3B0) ----
using HandleDestructionFn = void (__thiscall*)(void*, void*);

static void __fastcall Hook_HandleDestruction(void* pDestruct, void*, void* hDamager) {
    if (pDestruct && g_srvBase) {
        uint8_t flags = 0;
        if (ReadMem(reinterpret_cast<uintptr_t>(pDestruct) + 0x84u, &flags, 1) && !(flags & 0x02u)) {
            void* hVictim = nullptr;
            void* hAmmo = nullptr;
            ReadMem(reinterpret_cast<uintptr_t>(pDestruct) + 0x14u, &hVictim, sizeof(hVictim));
            ReadMem(reinterpret_cast<uintptr_t>(pDestruct) + 0x40u, &hAmmo, sizeof(hAmmo));
            bool neverDestroy = (flags & 0x01u) != 0;

            using BoolObjFn = bool (__cdecl*)(void*);
            bool killerIsPlayer = hDamager ? reinterpret_cast<BoolObjFn>(g_srvBase + SRV_RVA_IS_PLAYER)(hDamager) : false;
            bool victimIsChar = hVictim ? reinterpret_cast<BoolObjFn>(g_srvBase + SRV_RVA_IS_CHARACTER)(hVictim) : false;

            std::string objName = SafeGetObjectName(hVictim);
            std::string objLow = ToLower(objName);
            std::string modelName;
            if (victimIsChar) {
                void* pVictim = SafeHandleToObject(hVictim);
                if (pVictim) {
                    void* hModel = nullptr;
                    if (ReadMem(reinterpret_cast<uintptr_t>(pVictim) + 0xD4u, &hModel, sizeof(hModel)) && hModel) {
                        modelName = SafeGetRecordName(hModel);
                    }
                }
            }
            std::string modelLow = ToLower(modelName);
            std::string ammoName = SafeGetRecordName(hAmmo);
            std::string combined = objLow + " " + modelLow;

            EnterCriticalSection(&g_lock);
            g_currentWorld = ReadCurrentWorld();

            if (killerIsPlayer && IsCritterName(combined)) {
                g_critterKills++;
                InterlockedExchange(&g_dirty, 1);
                LogMsg("CRITTER KILL #%u: obj='%s' model='%s' world='%s'", g_critterKills, objName.c_str(), modelName.c_str(), g_currentWorld.c_str());
            }

            if (victimIsChar && !neverDestroy) {
                if ((combined.find("nightcrawler") != std::string::npos || combined.find("nc_") != std::string::npos || combined.find("ncelite") != std::string::npos) &&
                    (combined.find("elite") != std::string::npos || combined.find("assassin") != std::string::npos)) {
                    if (!g_nightcrawlerEliteKilled) {
                        g_nightcrawlerEliteKilled = true;
                        InterlockedExchange(&g_dirty, 1);
                        LogMsg("NIGHTCRAWLER ELITE KILLED: obj='%s' model='%s'", objName.c_str(), modelName.c_str());
                    }
                }
                if ((combined.find("commander") != std::string::npos && (combined.find("nightcrawler") != std::string::npos || combined.find("nc") != std::string::npos || g_currentWorld.find("w16") != std::string::npos || g_currentWorld.find("w17") != std::string::npos)) ||
                    combined.find("nc_boss") != std::string::npos || combined.find("ncboss") != std::string::npos) {
                    if (!g_nightcrawlerCommanderKilled) {
                        g_nightcrawlerCommanderKilled = true;
                        InterlockedExchange(&g_dirty, 1);
                        LogMsg("NIGHTCRAWLER COMMANDER KILLED: obj='%s' model='%s'", objName.c_str(), modelName.c_str());
                    }
                }
                if (killerIsPlayer && !IsFriendlyName(combined) && !IsCritterName(combined)) {
                    g_playerKillsHooked++;
                    if (!ammoName.empty()) {
                        g_weaponKills[ammoName]++;
                    }
                    InterlockedExchange(&g_dirty, 1);
                    if (g_enemyNameLogs < 40) {
                        g_enemyNameLogs++;
                        LogMsg("KILL #%u: obj='%s' model='%s' ammo='%s' world='%s'", g_playerKillsHooked, objName.c_str(), modelName.c_str(), ammoName.c_str(), g_currentWorld.c_str());
                    }
                }
            }
            LeaveCriticalSection(&g_lock);
        }
    }
    if (g_trampHandleDestruction) {
        reinterpret_cast<HandleDestructionFn>(g_trampHandleDestruction)(pDestruct, hDamager);
    }
}

// ---- Hook 2: CCommandMgr::QueueMessage (GameServer + 0x184130) ----
using QueueMessageFn = void (__thiscall*)(void*, const char*, void*, void*);

static void __fastcall Hook_QueueMessage(void* pCmdMgr, void*, const char* szMsg, void* pSender, void* pTarget) {
    if (szMsg && reinterpret_cast<uintptr_t>(szMsg) >= 0x10000u) {
        char buf[256] = {};
        size_t i = 0;
        for (; i < sizeof(buf) - 1; ++i) {
            if (!ReadMem(reinterpret_cast<uintptr_t>(szMsg) + i, &buf[i], 1) || buf[i] == '\0') break;
        }
        buf[i] = '\0';
        std::string low = ToLower(buf);
        if (low.find("chen") != std::string::npos) {
            EnterCriticalSection(&g_lock);
            g_currentWorld = ReadCurrentWorld();
            if (g_chenCmdLogs < 30) {
                g_chenCmdLogs++;
                LogMsg("CHEN CMD [%s]: %s", g_currentWorld.c_str(), buf);
            }
            bool inBuried = (g_currentWorld.find("w09") != std::string::npos || g_currentWorld.find("underground") != std::string::npos);
            if (inBuried && (low.find("save") != std::string::npos || low.find("rescue") != std::string::npos ||
                             low.find("pull") != std::string::npos || low.find("grab") != std::string::npos ||
                             low.find("sink") != std::string::npos || low.find("fail") != std::string::npos ||
                             low.find("hole") != std::string::npos || low.find("floor") != std::string::npos ||
                             low.find("cine") != std::string::npos || low.find("anim") != std::string::npos ||
                             low.find("friend") != std::string::npos || low.find("death") != std::string::npos)) {
                if (!g_triedSaveChen) {
                    g_triedSaveChen = true;
                    InterlockedExchange(&g_dirty, 1);
                    LogMsg("A FRIEND IN NEED TRIGGERED: %s", buf);
                }
            }
            LeaveCriticalSection(&g_lock);
        }
    }
    if (g_trampQueueMessage) {
        reinterpret_cast<QueueMessageFn>(g_trampQueueMessage)(pCmdMgr, szMsg, pSender, pTarget);
    }
}

// ---- Hook 3: CServerMissionMgr::ExitLevelSwitch (GameServer + 0x229360) ----
using ExitLevelFn = void (__thiscall*)(void*);

static uint32_t CountLivingHostileAIs() {
    if (!g_srvBase) return 0;
    uintptr_t listPtr = 0;
    if (!ReadMem(g_srvBase + SRV_RVA_CHARMGR_AILIST, &listPtr, sizeof(listPtr)) || listPtr < 0x10000u) return 0;
    uintptr_t node = 0;
    if (!ReadMem(listPtr + 4u, &node, sizeof(node)) || node < 0x10000u) return 0;
    uint32_t hostiles = 0;
    for (int step = 0; step < 512 && node && node != listPtr; ++step) {
        uintptr_t pChar = 0;
        if (ReadMem(node + 8u, &pChar, sizeof(pChar)) && pChar >= 0x10000u) {
            void* hObj = nullptr;
            if (ReadMem(pChar + 8u, &hObj, sizeof(hObj)) && hObj) {
                std::string nameLow = ToLower(SafeGetObjectName(hObj));
                void* hModel = nullptr;
                std::string modelLow;
                if (ReadMem(pChar + 0xD4u, &hModel, sizeof(hModel)) && hModel) {
                    modelLow = ToLower(SafeGetRecordName(hModel));
                }
                std::string combined = nameLow + " " + modelLow;
                if (!IsFriendlyName(combined) && !IsCritterName(combined)) {
                    hostiles++;
                }
            }
        }
        uintptr_t nextNode = 0;
        if (!ReadMem(node + 4u, &nextNode, sizeof(nextNode)) || nextNode == node) break;
        node = nextNode;
    }
    return hostiles;
}

static void __fastcall Hook_ExitLevelSwitch(void* pMgr, void*) {
    EnterCriticalSection(&g_lock);
    std::string world = ReadCurrentWorld();
    if (!world.empty()) {
        uint32_t rem = CountLivingHostileAIs();
        g_levelExitHostiles[world] = rem;
        InterlockedExchange(&g_dirty, 1);
        LogMsg("EXIT LEVEL '%s': remaining_hostiles=%u", world.c_str(), rem);
        FlushStateLocked();
    }
    LeaveCriticalSection(&g_lock);
    if (g_trampExitLevel) {
        reinterpret_cast<ExitLevelFn>(g_trampExitLevel)(pMgr);
    }
}

// ---- Hook 4: GameClient Bonus Mission Success (GameClient + 0x11B4CA) ----
extern "C" void __stdcall OnBonusMissionSuccess() {
    EnterCriticalSection(&g_lock);
    std::string world = ReadCurrentWorld();
    int diff = ReadCurrentDifficulty();
    g_currentWorld = world;
    if (diff >= 0) g_difficulty = diff;
    if (!world.empty()) {
        g_bonusCompleted.insert(world);
        if (diff == 3) {
            g_bonusCompletedExtreme.insert(world);
        }
        InterlockedExchange(&g_dirty, 1);
        LogMsg("BONUS MISSION COMPLETED: world='%s' diff=%d", world.c_str(), diff);
        FlushStateLocked();
    }
    LeaveCriticalSection(&g_lock);
}

// ---- Hook 5: GameClient CCredits::Update natural end (GameClient + 0x05A7A2) ----
using CreditsTermFn = void (__thiscall*)(void*);

static void __fastcall Hook_CreditsNaturalEnd(void* pCredits, void*) {
    EnterCriticalSection(&g_lock);
    if (!g_creditsCompleted) {
        g_creditsCompleted = true;
        InterlockedExchange(&g_dirty, 1);
        LogMsg("CREDITS COMPLETED NATURALLY (You Must Be on the Team)");
        FlushStateLocked();
    }
    LeaveCriticalSection(&g_lock);
    if (g_origCreditsTerm) {
        reinterpret_cast<CreditsTermFn>(g_origCreditsTerm)(pCredits);
    }
}

// ---- Patching helpers ----
static bool VerifyBytes(uintptr_t addr, const uint8_t* expected, size_t len) {
    uint8_t buf[32] = {};
    if (len > sizeof(buf) || !ReadMem(addr, buf, len)) return false;
    return std::memcmp(buf, expected, len) == 0;
}

static void* InstallInlineHook(uintptr_t target, size_t stolenLen, void* detour, bool fixupCallAt5 = false, uintptr_t callAbsTarget = 0) {
    uint8_t* tramp = static_cast<uint8_t*>(VirtualAlloc(nullptr, 64, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (!tramp) return nullptr;
    std::memcpy(tramp, reinterpret_cast<const void*>(target), stolenLen);
    if (fixupCallAt5 && stolenLen >= 10 && tramp[5] == 0xE8) {
        int32_t newRel = static_cast<int32_t>(callAbsTarget - (reinterpret_cast<uintptr_t>(tramp) + 10u));
        std::memcpy(tramp + 6, &newRel, 4);
    }
    tramp[stolenLen] = 0xE9;
    int32_t backRel = static_cast<int32_t>((target + stolenLen) - (reinterpret_cast<uintptr_t>(tramp) + stolenLen + 5u));
    std::memcpy(tramp + stolenLen + 1, &backRel, 4);

    DWORD oldProt = 0;
    if (!VirtualProtect(reinterpret_cast<void*>(target), stolenLen, PAGE_EXECUTE_READWRITE, &oldProt)) {
        VirtualFree(tramp, 0, MEM_RELEASE);
        return nullptr;
    }
    uint8_t* dst = reinterpret_cast<uint8_t*>(target);
    dst[0] = 0xE9;
    int32_t jmpRel = static_cast<int32_t>(reinterpret_cast<uintptr_t>(detour) - (target + 5u));
    std::memcpy(dst + 1, &jmpRel, 4);
    for (size_t i = 5; i < stolenLen; ++i) dst[i] = 0x90;
    VirtualProtect(reinterpret_cast<void*>(target), stolenLen, oldProt, &oldProt);
    FlushInstructionCache(GetCurrentProcess(), dst, stolenLen);
    return tramp;
}

static bool InstallBonusSuccessHook(uintptr_t cliBase) {
    uintptr_t target = cliBase + CLI_RVA_BONUS_SUCCESS;
    static const uint8_t kTail[] = { 0xD9, 0x80, 0x6C, 0x4F, 0x00, 0x00, 0x53, 0xD8, 0xA0, 0x68, 0x4F };
    uint8_t op0 = 0;
    if (!ReadMem(target, &op0, 1) || op0 != 0xA1 || !VerifyBytes(target + 5u, kTail, sizeof(kTail))) {
        LogMsg("SKIP bonus_success: AOB mismatch at 0x%08X", static_cast<unsigned>(target));
        return false;
    }
    uint8_t* stub = static_cast<uint8_t*>(VirtualAlloc(nullptr, 64, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
    if (!stub) return false;
    size_t p = 0;
    stub[p++] = 0x60; // pushad
    stub[p++] = 0x9C; // pushfd
    stub[p++] = 0xE8; // call OnBonusMissionSuccess
    int32_t cbRel = static_cast<int32_t>(reinterpret_cast<uintptr_t>(&OnBonusMissionSuccess) - (reinterpret_cast<uintptr_t>(stub) + p + 4u));
    std::memcpy(stub + p, &cbRel, 4); p += 4;
    stub[p++] = 0x9D; // popfd
    stub[p++] = 0x61; // popad
    std::memcpy(stub + p, reinterpret_cast<const void*>(target), 5); p += 5;
    stub[p++] = 0xE9;
    int32_t backRel = static_cast<int32_t>((target + 5u) - (reinterpret_cast<uintptr_t>(stub) + p + 4u));
    std::memcpy(stub + p, &backRel, 4); p += 4;

    DWORD oldProt = 0;
    if (!VirtualProtect(reinterpret_cast<void*>(target), 5, PAGE_EXECUTE_READWRITE, &oldProt)) {
        VirtualFree(stub, 0, MEM_RELEASE);
        return false;
    }
    uint8_t* dst = reinterpret_cast<uint8_t*>(target);
    dst[0] = 0xE9;
    int32_t jmpRel = static_cast<int32_t>(reinterpret_cast<uintptr_t>(stub) - (target + 5u));
    std::memcpy(dst + 1, &jmpRel, 4);
    VirtualProtect(reinterpret_cast<void*>(target), 5, oldProt, &oldProt);
    FlushInstructionCache(GetCurrentProcess(), dst, 5);
    g_trampBonusSuccess = stub;
    return true;
}

static bool InstallCreditsEndHook(uintptr_t cliBase) {
    uintptr_t checkAddr = cliBase + CLI_RVA_CREDITS_END_CHECK;
    static const uint8_t kSig[] = {
        0x8B, 0x56, 0x0C, 0x42, 0x8B, 0xCE, 0x89, 0x56, 0x0C,
        0xE8, 0x04, 0xF8, 0xFF, 0xFF, 0x84, 0xC0, 0x75, 0x07,
        0x8B, 0xCE, 0xE8, 0xA9, 0xED, 0xFF, 0xFF
    };
    if (!VerifyBytes(checkAddr, kSig, sizeof(kSig))) {
        LogMsg("SKIP credits_end: AOB mismatch at 0x%08X", static_cast<unsigned>(checkAddr));
        return false;
    }
    uintptr_t callSite = cliBase + CLI_RVA_CREDITS_TERM_CALL;
    g_origCreditsTerm = cliBase + CLI_RVA_CREDITS_TERM_FN;
    DWORD oldProt = 0;
    if (!VirtualProtect(reinterpret_cast<void*>(callSite), 5, PAGE_EXECUTE_READWRITE, &oldProt)) return false;
    int32_t newRel = static_cast<int32_t>(reinterpret_cast<uintptr_t>(&Hook_CreditsNaturalEnd) - (callSite + 5u));
    std::memcpy(reinterpret_cast<void*>(callSite + 1u), &newRel, 4);
    VirtualProtect(reinterpret_cast<void*>(callSite), 5, oldProt, &oldProt);
    FlushInstructionCache(GetCurrentProcess(), reinterpret_cast<void*>(callSite), 5);
    return true;
}

static void TryHookServer(uintptr_t base) {
    g_srvBase = base;
    g_hookHandleDestruction = false;
    g_hookQueueMessage = false;
    g_hookExitLevel = false;

    static const uint8_t kHdSig[] = { 0x51, 0x56, 0x8B, 0xF1, 0x8A, 0x86, 0x84, 0x00, 0x00, 0x00, 0xA8, 0x02 };
    if (VerifyBytes(base + SRV_RVA_HANDLE_DESTRUCTION, kHdSig, sizeof(kHdSig))) {
        g_trampHandleDestruction = InstallInlineHook(base + SRV_RVA_HANDLE_DESTRUCTION, 10, reinterpret_cast<void*>(&Hook_HandleDestruction));
        g_hookHandleDestruction = (g_trampHandleDestruction != nullptr);
    } else {
        LogMsg("SKIP handle_destruction: AOB mismatch");
    }

    static const uint8_t kQmSig[] = { 0xB8, 0x10, 0x19, 0x00, 0x00, 0xE8, 0x66, 0x8F, 0x10, 0x00 };
    if (VerifyBytes(base + SRV_RVA_QUEUE_MESSAGE, kQmSig, sizeof(kQmSig))) {
        g_trampQueueMessage = InstallInlineHook(base + SRV_RVA_QUEUE_MESSAGE, 10, reinterpret_cast<void*>(&Hook_QueueMessage), true, base + SRV_RVA_CHKSTK);
        g_hookQueueMessage = (g_trampQueueMessage != nullptr);
    } else {
        LogMsg("SKIP queue_message: AOB mismatch");
    }

    static const uint8_t kElSig[] = { 0x51, 0x53, 0x56, 0x57, 0x6A, 0x01, 0x8B, 0xF1, 0xE8, 0xA3, 0xF6, 0xFF, 0xFF };
    if (VerifyBytes(base + SRV_RVA_EXIT_LEVEL_SWITCH, kElSig, sizeof(kElSig))) {
        g_trampExitLevel = InstallInlineHook(base + SRV_RVA_EXIT_LEVEL_SWITCH, 8, reinterpret_cast<void*>(&Hook_ExitLevelSwitch));
        g_hookExitLevel = (g_trampExitLevel != nullptr);
    } else {
        LogMsg("SKIP exit_level: AOB mismatch");
    }

    LogMsg("GameServer hooked @ 0x%08X (hd=%d qm=%d el=%d)", static_cast<unsigned>(base), g_hookHandleDestruction, g_hookQueueMessage, g_hookExitLevel);
    InterlockedExchange(&g_dirty, 1);
}

static void TryHookClient(uintptr_t base) {
    g_cliBase = base;
    g_hookBonusSuccess = InstallBonusSuccessHook(base);
    g_hookCreditsEnd = InstallCreditsEndHook(base);
    LogMsg("GameClient hooked @ 0x%08X (bonus=%d credits=%d)", static_cast<unsigned>(base), g_hookBonusSuccess, g_hookCreditsEnd);
    InterlockedExchange(&g_dirty, 1);
}

static bool GetPeExportNameAndTs(uintptr_t base, std::string& outName, uint32_t& outTs) {
    IMAGE_DOS_HEADER dos = {};
    if (!ReadMem(base, &dos, sizeof(dos)) || dos.e_magic != IMAGE_DOS_SIGNATURE) return false;
    IMAGE_NT_HEADERS32 nt = {};
    if (!ReadMem(base + static_cast<uintptr_t>(dos.e_lfanew), &nt, sizeof(nt)) || nt.Signature != IMAGE_NT_SIGNATURE) return false;
    outTs = nt.FileHeader.TimeDateStamp;
    DWORD expRva = nt.OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_EXPORT].VirtualAddress;
    if (!expRva) return false;
    IMAGE_EXPORT_DIRECTORY exp = {};
    if (!ReadMem(base + expRva, &exp, sizeof(exp)) || !exp.Name) return false;
    char nameBuf[64] = {};
    if (!ReadMem(base + exp.Name, nameBuf, sizeof(nameBuf) - 1)) return false;
    nameBuf[sizeof(nameBuf) - 1] = '\0';
    outName = nameBuf;
    return true;
}

static void PollRamStatsLocked() {
    std::string w = ReadCurrentWorld();
    if (!w.empty()) g_currentWorld = w;
    int d = ReadCurrentDifficulty();
    if (d >= 0) g_difficulty = d;
    if (g_cliBase) {
        int32_t mh = 0;
        if (ReadMem(g_cliBase + CLI_RVA_MAX_HEALTH, &mh, sizeof(mh)) && mh >= 100 && mh <= 300) {
            g_ramMaxHealth = mh;
        }
    }
    if (g_srvBase) {
        uintptr_t pBegin = 0, pEnd = 0;
        if (ReadMem(g_srvBase + SRV_RVA_PLAYER_LIST_BEGIN, &pBegin, 4) &&
            ReadMem(g_srvBase + SRV_RVA_PLAYER_LIST_END, &pEnd, 4) &&
            pBegin >= 0x10000u && pEnd > pBegin && (pEnd - pBegin) <= 64u) {
            uintptr_t pPlayer = 0;
            if (ReadMem(pBegin, &pPlayer, 4) && pPlayer >= 0x10000u) {
                uint32_t kills = 0, deaths = 0;
                float slowmo = 0.0f;
                if (ReadMem(pPlayer + 0x2660u, &kills, 4)) g_ramEnemyKills = kills;
                if (ReadMem(pPlayer + 0x266Cu, &deaths, 4)) g_ramDeaths = deaths;
                if (ReadMem(pPlayer + 0x2700u, &slowmo, 4) && slowmo >= 0.0f && slowmo <= 100.0f) g_ramMaxSlowMo = slowmo;
            }
        }
    }
}

static DWORD WINAPI MonitorThread(LPVOID) {
    g_exeBase = reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr));
    LogMsg("FEARXP2 winmm bridge started (exe=0x%08X)", static_cast<unsigned>(g_exeBase));
    DWORD lastFlush = 0;

    while (InterlockedCompareExchange(&g_running, 1, 1) == 1) {
        uintptr_t foundSrv = 0, foundCli = 0;
        HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, GetCurrentProcessId());
        if (snap != INVALID_HANDLE_VALUE) {
            MODULEENTRY32W me = {};
            me.dwSize = sizeof(me);
            if (Module32FirstW(snap, &me)) {
                do {
                    if ((_wcsnicmp(me.szModule, L"Gam", 3) == 0) ||
                        (_wcsicmp(me.szModule, L"GameServer.dll") == 0) ||
                        (_wcsicmp(me.szModule, L"GameClient.dll") == 0)) {
                        std::string expName;
                        uint32_t ts = 0;
                        uintptr_t base = reinterpret_cast<uintptr_t>(me.modBaseAddr);
                        if (GetPeExportNameAndTs(base, expName, ts)) {
                            std::string low = ToLower(expName);
                            if (low == "gameserver.dll") {
                                foundSrv = base;
                                if (ts != SRV_TIMESTAMP) LogMsg("Note: GameServer TS=0x%08X (expected 0x%08X)", ts, SRV_TIMESTAMP);
                            } else if (low == "gameclient.dll") {
                                foundCli = base;
                                if (ts != CLI_TIMESTAMP) LogMsg("Note: GameClient TS=0x%08X (expected 0x%08X)", ts, CLI_TIMESTAMP);
                            }
                        }
                    }
                } while (Module32NextW(snap, &me));
            }
            CloseHandle(snap);
        }

        EnterCriticalSection(&g_lock);
        if (foundSrv && foundSrv != g_srvBase) {
            TryHookServer(foundSrv);
        } else if (!foundSrv && g_srvBase) {
            LogMsg("GameServer unloaded (was 0x%08X)", static_cast<unsigned>(g_srvBase));
            g_srvBase = 0;
            g_hookHandleDestruction = g_hookQueueMessage = g_hookExitLevel = false;
        }
        if (foundCli && foundCli != g_cliBase) {
            TryHookClient(foundCli);
        } else if (!foundCli && g_cliBase) {
            LogMsg("GameClient unloaded (was 0x%08X)", static_cast<unsigned>(g_cliBase));
            g_cliBase = 0;
            g_hookBonusSuccess = g_hookCreditsEnd = false;
        }

        PollRamStatsLocked();
        DWORD now = GetTickCount();
        if (InterlockedCompareExchange(&g_dirty, 0, 0) != 0 || (now - lastFlush) >= 1000u) {
            FlushStateLocked();
            lastFlush = now;
        }
        LeaveCriticalSection(&g_lock);
        Sleep(200);
    }
    return 0;
}

static void InitPaths() {
    wchar_t localApp[MAX_PATH] = {};
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", localApp, MAX_PATH);
    if (!n || n >= MAX_PATH - 64) return;
    wchar_t dir[MAX_PATH] = {};
    std::swprintf(dir, MAX_PATH, L"%ls\\LegacyAchievements", localApp);
    CreateDirectoryW(dir, nullptr);
    std::swprintf(g_statePath, MAX_PATH, L"%ls\\fearxp2_live_state.json", dir);
    std::swprintf(g_stateTmpPath, MAX_PATH, L"%ls\\fearxp2_live_state.json.tmp", dir);
    std::swprintf(g_logPath, MAX_PATH, L"%ls\\fearxp2_bridge.log", dir);
}

BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_self = hinst;
        DisableThreadLibraryCalls(hinst);
        InitLazyTargets();
        InitializeCriticalSection(&g_lock);
        InitPaths();
        InterlockedExchange(&g_running, 1);
        g_thread = CreateThread(nullptr, 0, MonitorThread, nullptr, 0, nullptr);
    } else if (reason == DLL_PROCESS_DETACH) {
        InterlockedExchange(&g_running, 0);
        if (g_thread) {
            WaitForSingleObject(g_thread, 500);
            CloseHandle(g_thread);
            g_thread = nullptr;
        }
        EnterCriticalSection(&g_lock);
        FlushStateLocked();
        LeaveCriticalSection(&g_lock);
        DeleteCriticalSection(&g_lock);
    }
    return TRUE;
}
