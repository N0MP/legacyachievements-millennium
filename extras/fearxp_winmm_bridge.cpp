// LegacyAchievements 32-bit winmm.dll proxy & live hook bridge for F.E.A.R.: Extraction Point (Steam 21110).
// Forwards all 190 multimedia exports to system winmm.dll (zero conflict with EchoPatch dinput8.dll)
// and hooks LithTech GameServer.dll (Gam*.tmp) CDestructible::HandleDestruction for live tracking.
//
// Build:
//   i686-w64-mingw32-g++ -std=c++17 -shared -O2 -Wall -Wextra -Wpedantic -s -static -static-libgcc -static-libstdc++
//     -o extras/fearxp_winmm_bridge.dll extras/fearxp_winmm_bridge.cpp extras/fearxp_winmm_bridge.def

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <cctype>
#include <cwchar>
#include <string>
#include <vector>
#include <set>
#include <map>
#include <algorithm>

extern "C" {
__attribute__((used)) const char LegacyAchievementsMarker[] = "LegacyAchievements:fearxp_winmm_bridge:v1";
}

static CRITICAL_SECTION g_lock;
static HMODULE g_self = nullptr;
static INIT_ONCE g_realOnce = INIT_ONCE_STATIC_INIT;
static HMODULE g_real = nullptr;
static volatile LONG g_shuttingDown = 0;

// ---- winmm forwarding ----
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
static constexpr int kExportCount = sizeof(kExports) / sizeof(kExports[0]);

static BOOL CALLBACK LoadReal(PINIT_ONCE, PVOID, PVOID*) {
    wchar_t win[MAX_PATH] = {}, path[MAX_PATH] = {};
    UINT n = GetWindowsDirectoryW(win, MAX_PATH);
    if (!n || n >= MAX_PATH - 32) return TRUE;
    std::swprintf(path, MAX_PATH, L"%ls\\SysWOW64\\winmm.dll", win);
    if (GetFileAttributesW(path) == INVALID_FILE_ATTRIBUTES) {
        // Native 32-bit Windows has no SysWOW64 directory.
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



// ---- RAII lock ----
struct Lock {
    Lock() { EnterCriticalSection(&g_lock); }
    ~Lock() { LeaveCriticalSection(&g_lock); }
};

// ---- safe memory helpers ----
static bool ValidPtr(uintptr_t addr) {
    return addr >= 0x10000u && addr < 0x7FFF0000u;
}

static bool ReadMem(uintptr_t addr, void* out, size_t n) {
    if (!ValidPtr(addr) || !out || n == 0) return false;
    SIZE_T got = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(addr), out, n, &got) && got == n;
}

static uint32_t ReadU32(uintptr_t addr) {
    uint32_t v = 0;
    return ReadMem(addr, &v, sizeof(v)) ? v : 0;
}

static float ReadF32(uintptr_t addr) {
    float v = 0.0f;
    return ReadMem(addr, &v, sizeof(v)) ? v : 0.0f;
}

static uint8_t ReadU8(uintptr_t addr) {
    uint8_t v = 0;
    return ReadMem(addr, &v, sizeof(v)) ? v : 0;
}

static std::string ReadCStr(uintptr_t addr, size_t maxLen = 64) {
    if (!ValidPtr(addr)) return "";
    char buf[128] = {};
    size_t lim = maxLen < sizeof(buf) - 1 ? maxLen : sizeof(buf) - 1;
    SIZE_T got = 0;
    if (!ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(addr), buf, lim, &got) || got == 0) {
        return "";
    }
    buf[got] = '\0';
    std::string s(buf);
    for (char c : s) {
        if (static_cast<unsigned char>(c) < 0x20 || static_cast<unsigned char>(c) > 0x7E) return "";
    }
    return s;
}

static std::string ReadHRecordName(uintptr_t hRecord) {
    if (!ValidPtr(hRecord)) return "";
    uint32_t namePtr = ReadU32(hRecord);
    if (!ValidPtr(namePtr)) return "";
    return ReadCStr(namePtr, 64);
}

static std::string ToLower(const std::string& s) {
    std::string out = s;
    for (char& c : out) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return out;
}

// ---- paths & logging ----
static std::wstring g_stateDir;
static std::wstring g_statePath;
static std::wstring g_logPath;

static void InitPaths() {
    wchar_t local[MAX_PATH] = {};
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", local, MAX_PATH);
    if (!n || n >= MAX_PATH - 48) {
        GetTempPathW(MAX_PATH, local);
    }
    g_stateDir = std::wstring(local) + L"\\LegacyAchievements";
    CreateDirectoryW(g_stateDir.c_str(), nullptr);
    g_statePath = g_stateDir + L"\\fearxp_live_state.json";
    g_logPath = g_stateDir + L"\\fearxp_bridge.log";
}

static void LogLine(const char* msg) {
    if (g_logPath.empty()) return;
    HANDLE h = CreateFileW(g_logPath.c_str(), FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return;
    SYSTEMTIME st = {};
    GetLocalTime(&st);
    char buf[512];
    int len = std::snprintf(buf, sizeof(buf), "[%04u-%02u-%02u %02u:%02u:%02u.%03u] %s\r\n",
                            st.wYear, st.wMonth, st.wDay, st.wHour, st.wMinute, st.wSecond, st.wMilliseconds, msg);
    if (len > 0) {
        DWORD written = 0;
        WriteFile(h, buf, static_cast<DWORD>(len), &written, nullptr);
    }
    CloseHandle(h);
}

// ---- persistent live state ----
struct LiveState {
    std::string world;
    std::set<std::string> unlocked;
    uint32_t headshot_kills = 0;
    uint32_t punch_melee_kills = 0;
    uint32_t kick_melee_kills = 0;
    uint32_t turret_kills = 0;
    uint32_t rev6_kills = 0;
    uint32_t phantom_kills = 0;
    uint32_t environmental_kills = 0;
    uint32_t max_slowmo_kills = 0;
    uint32_t max_explosive_multikill = 0;
    uint32_t campaign_kills = 0;
    uint32_t total_kills = 0;
    bool slowmo_used_in_run = false;
    bool player_died_in_run = false;
    std::map<std::string, uint32_t> weapon_kills;

    uint32_t cur_slowmo_kills = 0;
    bool prev_slowmo_active = false;
    DWORD last_prop_destroy_ms = 0;
    DWORD last_explosive_ms = 0;
    std::string last_explosive_key;
    uint32_t cur_explosive_multikill = 0;
    std::set<std::string> logged_models;
    bool dirty = false;
    DWORD last_flush_ms = 0;
};

static LiveState* g_state = nullptr;

static uint32_t ParseJsonU32(const std::string& text, const char* key) {
    std::string needle = std::string("\"") + key + "\":";
    size_t pos = text.find(needle);
    if (pos == std::string::npos) return 0;
    pos += needle.size();
    while (pos < text.size() && (text[pos] == ' ' || text[pos] == '\t')) ++pos;
    return static_cast<uint32_t>(std::strtoul(text.c_str() + pos, nullptr, 10));
}

static bool ParseJsonBool(const std::string& text, const char* key) {
    std::string needle = std::string("\"") + key + "\":";
    size_t pos = text.find(needle);
    if (pos == std::string::npos) return false;
    pos += needle.size();
    while (pos < text.size() && (text[pos] == ' ' || text[pos] == '\t')) ++pos;
    return text.compare(pos, 4, "true") == 0;
}

static void LoadExistingState() {
    if (!g_state || g_statePath.empty()) return;
    HANDLE h = CreateFileW(g_statePath.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return;
    DWORD sz = GetFileSize(h, nullptr);
    if (sz > 0 && sz < 1024 * 1024) {
        std::string text(sz, '\0');
        DWORD got = 0;
        if (ReadFile(h, &text[0], sz, &got, nullptr) && got == sz) {
            g_state->headshot_kills = ParseJsonU32(text, "headshot_kills");
            g_state->punch_melee_kills = ParseJsonU32(text, "punch_melee_kills");
            g_state->kick_melee_kills = ParseJsonU32(text, "kick_melee_kills");
            g_state->turret_kills = ParseJsonU32(text, "turret_kills");
            g_state->rev6_kills = ParseJsonU32(text, "rev6_kills");
            g_state->phantom_kills = ParseJsonU32(text, "phantom_kills");
            g_state->environmental_kills = ParseJsonU32(text, "environmental_kills");
            g_state->max_slowmo_kills = ParseJsonU32(text, "max_slowmo_kills");
            g_state->max_explosive_multikill = ParseJsonU32(text, "max_explosive_multikill");
            g_state->campaign_kills = ParseJsonU32(text, "campaign_kills");
            g_state->total_kills = ParseJsonU32(text, "total_kills");
            g_state->slowmo_used_in_run = ParseJsonBool(text, "slowmo_used_in_run");
            g_state->player_died_in_run = ParseJsonBool(text, "player_died_in_run");

            size_t u = text.find("\"unlocked\"");
            if (u != std::string::npos) {
                size_t lb = text.find('[', u);
                size_t rb = text.find(']', lb == std::string::npos ? u : lb);
                if (lb != std::string::npos && rb != std::string::npos) {
                    size_t p = lb + 1;
                    while (p < rb) {
                        size_t q1 = text.find('"', p);
                        if (q1 == std::string::npos || q1 >= rb) break;
                        size_t q2 = text.find('"', q1 + 1);
                        if (q2 == std::string::npos || q2 >= rb) break;
                        std::string slug = text.substr(q1 + 1, q2 - q1 - 1);
                        if (!slug.empty()) g_state->unlocked.insert(slug);
                        p = q2 + 1;
                    }
                }
            }
            size_t wk = text.find("\"weapon_kills\"");
            if (wk != std::string::npos) {
                size_t lb = text.find('{', wk);
                size_t rb = text.find('}', lb == std::string::npos ? wk : lb);
                if (lb != std::string::npos && rb != std::string::npos) {
                    size_t p = lb + 1;
                    while (p < rb) {
                        size_t q1 = text.find('"', p);
                        if (q1 == std::string::npos || q1 >= rb) break;
                        size_t q2 = text.find('"', q1 + 1);
                        if (q2 == std::string::npos || q2 >= rb) break;
                        std::string wkey = text.substr(q1 + 1, q2 - q1 - 1);
                        size_t col = text.find(':', q2 + 1);
                        if (col == std::string::npos || col >= rb) break;
                        uint32_t wval = static_cast<uint32_t>(std::strtoul(text.c_str() + col + 1, nullptr, 10));
                        if (!wkey.empty() && wval > 0) g_state->weapon_kills[wkey] = wval;
                        p = col + 1;
                    }
                }
            }
        }
    }
    CloseHandle(h);
}

static std::string EscapeJson(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 8);
    for (char c : s) {
        if (c == '"' || c == '\\') { out.push_back('\\'); out.push_back(c); }
        else if (static_cast<unsigned char>(c) >= 0x20) out.push_back(c);
    }
    return out;
}

static void FlushStateLocked(bool force = false) {
    if (!g_state || g_statePath.empty()) return;
    DWORD now = GetTickCount();
    if (!force && (!g_state->dirty || (now - g_state->last_flush_ms) < 250)) return;
    std::string json;
    json.reserve(2560);
    json += "{\n";
    json += "  \"format\": \"legacyachievements-fearxp-live-v1\",\n";
    json += "  \"appid\": 21110,\n";
    json += "  \"bridge\": \"fearxp_winmm_bridge\",\n";
    json += "  \"world\": \"" + EscapeJson(g_state->world) + "\",\n";
    json += "  \"unlocked\": [";
    bool first = true;
    for (const auto& s : g_state->unlocked) {
        if (!first) json += ", ";
        first = false;
        json += "\"" + EscapeJson(s) + "\"";
    }
    json += "],\n";
    char statsBuf[768];
    std::snprintf(
        statsBuf, sizeof(statsBuf),
        "  \"stats\": {\n"
        "    \"headshot_kills\": %u,\n"
        "    \"punch_melee_kills\": %u,\n"
        "    \"kick_melee_kills\": %u,\n"
        "    \"turret_kills\": %u,\n"
        "    \"rev6_kills\": %u,\n"
        "    \"phantom_kills\": %u,\n"
        "    \"environmental_kills\": %u,\n"
        "    \"max_slowmo_kills\": %u,\n"
        "    \"max_explosive_multikill\": %u,\n"
        "    \"campaign_kills\": %u,\n"
        "    \"total_kills\": %u,\n"
        "    \"slowmo_used_in_run\": %s,\n"
        "    \"player_died_in_run\": %s\n"
        "  },\n",
        g_state->headshot_kills, g_state->punch_melee_kills, g_state->kick_melee_kills,
        g_state->turret_kills, g_state->rev6_kills, g_state->phantom_kills,
        g_state->environmental_kills, g_state->max_slowmo_kills, g_state->max_explosive_multikill,
        g_state->campaign_kills, g_state->total_kills,
        g_state->slowmo_used_in_run ? "true" : "false",
        g_state->player_died_in_run ? "true" : "false");
    json += statsBuf;
    json += "  \"weapon_kills\": {";
    first = true;
    for (const auto& kv : g_state->weapon_kills) {
        if (!first) json += ", ";
        first = false;
        char num[32];
        std::snprintf(num, sizeof(num), "%u", kv.second);
        json += "\"" + EscapeJson(kv.first) + "\": " + num;
    }
    json += "}\n}\n";

    std::wstring tmpPath = g_statePath + L".tmp";
    HANDLE h = CreateFileW(tmpPath.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h != INVALID_HANDLE_VALUE) {
        DWORD written = 0;
        WriteFile(h, json.data(), static_cast<DWORD>(json.size()), &written, nullptr);
        CloseHandle(h);
        MoveFileExW(tmpPath.c_str(), g_statePath.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH);
    }
    g_state->dirty = false;
    g_state->last_flush_ms = now;
}

static bool GrantUnlockedLocked(const char* slug) {
    if (!g_state || !slug) return false;
    if (g_state->unlocked.insert(slug).second) {
        char msg[160];
        std::snprintf(msg, sizeof(msg), "UNLOCK: %s", slug);
        LogLine(msg);
        g_state->dirty = true;
        return true;
    }
    return false;
}

// ---- AOB scanner ----
struct PatternByte { uint8_t val; bool wild; };

static std::vector<uintptr_t> ScanAOB(uintptr_t base, size_t size, const PatternByte* pat, size_t len) {
    std::vector<uintptr_t> hits;
    if (!base || size < len || len == 0) return hits;
    const uint8_t* mem = reinterpret_cast<const uint8_t*>(base);
    std::vector<uint8_t> buf(size);
    size_t off = 0;
    while (off < size) {
        size_t chunk = (size - off) > 0x10000 ? 0x10000 : (size - off);
        SIZE_T got = 0;
        if (!ReadProcessMemory(GetCurrentProcess(), mem + off, &buf[off], chunk, &got)) {
            std::memset(&buf[off], 0, chunk);
        }
        off += chunk;
    }
    for (size_t i = 0; i + len <= size; ++i) {
        bool ok = true;
        for (size_t j = 0; j < len; ++j) {
            if (!pat[j].wild && buf[i + j] != pat[j].val) { ok = false; break; }
        }
        if (ok) hits.push_back(base + i);
    }
    return hits;
}

// ---- LithTech FEARXP GameServer.dll runtime bindings ----
typedef bool (__cdecl* FnIsObj)(void* hObj);
typedef void* (__cdecl* FnHandleToObject)(void* hObj);
typedef void* (__cdecl* FnGetClass)(const char* name);
typedef void* (__cdecl* FnGetObjectClass)(void* hObj);
typedef bool (__cdecl* FnIsKindOf)(void* hClassA, void* hClassB);
typedef uint32_t (__fastcall* FnGetNodeLocation)(void* pModelsDB, void* edx, void* hNode);
typedef uint32_t (__cdecl* FnStringToHitLocation)(const char* name);
typedef void (__fastcall* FnHandleDestruction)(void* self, void* edx, void* hDamager);

static uintptr_t g_hookedServerBase = 0;
static uintptr_t g_hookedHandleDestruction = 0;
static uint8_t* g_trampoline = nullptr;
static FnHandleDestruction g_origHandleDestruction = nullptr;

static void*** g_ppLTServer = nullptr;
static void*** g_ppModelsDB = nullptr;
static void*** g_ppGameServerShell = nullptr;
static FnIsObj g_fnIsPlayer = nullptr;
static FnIsObj g_fnIsAI = nullptr;
static FnGetNodeLocation g_fnGetNodeLocation = nullptr;
static uint32_t g_headLocationId = 1;
static uintptr_t g_playerListBeginAddr = 0;
static uintptr_t g_playerListEndAddr = 0;
static uintptr_t g_exeBase = 0;
static size_t g_exeSize = 0;

// Verified FEARXP GameServer.dll (PE 0x450DA83E) struct offsets
static constexpr uintptr_t kOffLTSrvHandleToObject = 0x5C;
static constexpr uintptr_t kOffCharLastHitNode = 0xD0;
static constexpr uintptr_t kOffCharModelHandle = 0xD4;
static constexpr uintptr_t kOffPlayerSlowMoControlled = 0x25F8;
static constexpr uintptr_t kOffShellSlowMoRecord = 0xAA10;
static constexpr uintptr_t kOffExeWorldStr = 0x21007F;

static void* LT_HandleToObject(void* hObj) {
    if (!hObj || !g_ppLTServer) return nullptr;
    uintptr_t pSrv = ReadU32(reinterpret_cast<uintptr_t>(g_ppLTServer));
    if (!ValidPtr(pSrv)) return nullptr;
    uintptr_t fnAddr = ReadU32(pSrv + kOffLTSrvHandleToObject);
    if (!ValidPtr(fnAddr)) return nullptr;
    return reinterpret_cast<FnHandleToObject>(fnAddr)(hObj);
}

static bool LT_IsKindOf(void* hObj, const char* className) {
    if (!hObj || !className || !g_ppLTServer) return false;
    uintptr_t pSrv = ReadU32(reinterpret_cast<uintptr_t>(g_ppLTServer));
    if (!ValidPtr(pSrv)) return false;
    uintptr_t fnGetClass = ReadU32(pSrv + 0xC4);
    uintptr_t fnGetObjClass = ReadU32(pSrv + 0xC8);
    uintptr_t fnIsKind = ReadU32(pSrv + 0xCC);
    if (!ValidPtr(fnGetClass) || !ValidPtr(fnGetObjClass) || !ValidPtr(fnIsKind)) return false;
    void* hCls = reinterpret_cast<FnGetClass>(fnGetClass)(className);
    if (!hCls) return false;
    void* hObjCls = reinterpret_cast<FnGetObjectClass>(fnGetObjClass)(hObj);
    if (!hObjCls) return false;
    return reinterpret_cast<FnIsKindOf>(fnIsKind)(hObjCls, hCls);
}

static uintptr_t GetFirstPlayerObj() {
    if (!g_playerListBeginAddr || !g_playerListEndAddr) return 0;
    uintptr_t b = ReadU32(g_playerListBeginAddr);
    uintptr_t e = ReadU32(g_playerListEndAddr);
    if (!ValidPtr(b) || !ValidPtr(e) || e <= b || (e - b) > 0x400) return 0;
    uintptr_t p = ReadU32(b);
    return ValidPtr(p) ? p : 0;
}

static bool IsPlayerSlowMoActive(uintptr_t pPlayer) {
    if (!ValidPtr(pPlayer)) return false;
    if (ReadU8(pPlayer + kOffPlayerSlowMoControlled) == 0) return false;
    if (g_ppGameServerShell) {
        uintptr_t pShell = ReadU32(reinterpret_cast<uintptr_t>(g_ppGameServerShell));
        if (ValidPtr(pShell)) {
            return ReadU32(pShell + kOffShellSlowMoRecord) != 0;
        }
    }
    return true;
}

static std::string CanonicalWeapon(const std::string& raw) {
    std::string norm;
    for (char c : raw) {
        if (std::isalnum(static_cast<unsigned char>(c)))
            norm.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(c))));
    }
    if (norm.empty()) return "";
    if (norm.find("turret") != std::string::npos) return "deployable_turret";
    if (norm.find("lasercarbine") != std::string::npos || norm.find("type12") != std::string::npos || norm.find("laser") != std::string::npos) return "laser_carbine";
    if (norm.find("minigun") != std::string::npos || norm.find("tg2a") != std::string::npos) return "minigun";
    if (norm.find("frag") != std::string::npos || norm.find("n6a3") != std::string::npos) return "frag_grenade";
    if (norm.find("prox") != std::string::npos || norm.find("mine") != std::string::npos || norm.find("ats") != std::string::npos) return "proximity_mine";
    if (norm.find("remote") != std::string::npos || norm.find("detonator") != std::string::npos || norm.find("m77") != std::string::npos) return "remote_bomb";
    if (norm.find("assaultrifle") != std::string::npos || norm.find("g2a2") != std::string::npos) return "assault_rifle";
    if (norm.find("pistol") != std::string::npos || norm.find("at14") != std::string::npos) return "pistol";
    if (norm.find("shotgun") != std::string::npos || norm.find("vk12") != std::string::npos) return "shotgun";
    if (norm.find("submachine") != std::string::npos || norm.find("smg") != std::string::npos || norm.find("rpl") != std::string::npos) return "submachine_gun";
    if (norm.find("semiauto") != std::string::npos || norm.find("asp") != std::string::npos) return "asp_rifle";
    if (norm.find("nailgun") != std::string::npos || norm.find("penetrator") != std::string::npos) return "penetrator";
    if (norm.find("cannon") != std::string::npos || norm.find("mp50") != std::string::npos) return "repeating_cannon";
    if (norm.find("plasma") != std::string::npos || norm.find("particle") != std::string::npos || norm.find("type7") != std::string::npos) return "particle_weapon";
    if (norm.find("missile") != std::string::npos || norm.find("rocket") != std::string::npos || norm.find("mod3") != std::string::npos) return "rocket_launcher";
    return "";
}

static bool IsHeadshotVictim(void* victimObj) {
    if (!victimObj) return false;
    uintptr_t v = reinterpret_cast<uintptr_t>(victimObj);
    uintptr_t hNode = ReadU32(v + kOffCharLastHitNode);
    if (!ValidPtr(hNode)) return false;
    std::string nodeName = ToLower(ReadHRecordName(hNode));
    if (nodeName.find("head") != std::string::npos) return true;
    if (g_ppModelsDB && g_fnGetNodeLocation) {
        uintptr_t pDB = ReadU32(reinterpret_cast<uintptr_t>(g_ppModelsDB));
        if (ValidPtr(pDB)) {
            uint32_t loc = g_fnGetNodeLocation(reinterpret_cast<void*>(pDB), nullptr, reinterpret_cast<void*>(hNode));
            if (loc != 0 && loc == g_headLocationId) return true;
        }
    }
    return false;
}

static void EvaluateAchievementsLocked() {
    if (!g_state) return;
    if (g_state->max_explosive_multikill >= 3) GrantUnlockedLocked("explosives-expert-ep");
    if (g_state->environmental_kills >= 10) GrantUnlockedLocked("environmentalist-ep");
    if (g_state->max_slowmo_kills >= 5) GrantUnlockedLocked("slow-jo-ep");
    if (g_state->headshot_kills >= 75) GrantUnlockedLocked("dead-eye-ep");
    if (g_state->punch_melee_kills >= 20) GrantUnlockedLocked("brawler-ep");
    if (g_state->kick_melee_kills >= 20) GrantUnlockedLocked("black-belt-ep");
    if (g_state->turret_kills >= 15) GrantUnlockedLocked("turret-master-ep");
    if (g_state->rev6_kills >= 3) GrantUnlockedLocked("heavy-metal-ep");
    if (g_state->phantom_kills >= 10) GrantUnlockedLocked("ghost-buster-ep");
    auto itL = g_state->weapon_kills.find("laser_carbine");
    if (itL != g_state->weapon_kills.end() && itL->second >= 30) GrantUnlockedLocked("laser-showoff-ep");
    auto itM = g_state->weapon_kills.find("minigun");
    if (itM != g_state->weapon_kills.end() && itM->second >= 30) GrantUnlockedLocked("minigun-marauder-ep");
    auto itS = g_state->weapon_kills.find("shotgun");
    if (itS != g_state->weapon_kills.end() && itS->second >= 40) GrantUnlockedLocked("boomstick-ep");
    auto itP = g_state->weapon_kills.find("penetrator");
    if (itP != g_state->weapon_kills.end() && itP->second >= 30) GrantUnlockedLocked("nail-gunner-ep");
}

static void __fastcall Hook_HandleDestruction(void* self, void* /*edx*/, void* hDamager) {
    if (self && g_state && !InterlockedCompareExchange(&g_shuttingDown, 0, 0)) {
        uintptr_t dest = reinterpret_cast<uintptr_t>(self);
        uint8_t flags = ReadU8(dest + 0x88);
        if ((flags & 0x02) == 0) {
            void* hVictim = reinterpret_cast<void*>(ReadU32(dest + 0x18));
            void* hKiller = hDamager ? hDamager : reinterpret_cast<void*>(ReadU32(dest + 0x28));
            uint32_t deathType = ReadU32(dest + 0x2C);
            uintptr_t hDeathAmmo = ReadU32(dest + 0x44);
            float maxHp = ReadF32(dest + 0x74);
            std::string ammoName = ReadHRecordName(hDeathAmmo);
            std::string ammoLow = ToLower(ammoName);

            bool victimIsPlayer = (hVictim && g_fnIsPlayer) ? g_fnIsPlayer(hVictim) : false;
            bool victimIsAI = (!victimIsPlayer && hVictim && g_fnIsAI) ? g_fnIsAI(hVictim) : false;
            bool killerIsPlayer = (hKiller && g_fnIsPlayer) ? g_fnIsPlayer(hKiller) : false;
            bool victimIsProp = (!victimIsAI && !victimIsPlayer && hVictim) ? LT_IsKindOf(hVictim, "Prop") : false;
            bool killerIsProp = (!killerIsPlayer && hKiller) ? LT_IsKindOf(hKiller, "Prop") : false;
            bool killerIsTurret = (hKiller && (LT_IsKindOf(hKiller, "Turret") || LT_IsKindOf(hKiller, "RemoteTurret")));

            if (!killerIsTurret && !killerIsPlayer && hKiller && g_fnIsAI && g_fnIsAI(hKiller)) {
                void* killerObj = LT_HandleToObject(hKiller);
                if (killerObj) {
                    uintptr_t hkModel = ReadU32(reinterpret_cast<uintptr_t>(killerObj) + kOffCharModelHandle);
                    std::string kmName = ToLower(ReadHRecordName(hkModel));
                    if (kmName.find("turret") != std::string::npos) {
                        killerIsTurret = true;
                    }
                }
            }

            DWORD now = GetTickCount();
            Lock lock;

            if (victimIsPlayer) {
                g_state->player_died_in_run = true;
                g_state->dirty = true;
            }

            if (victimIsProp && killerIsPlayer) {
                g_state->last_prop_destroy_ms = now;
            }

            if (victimIsAI) {
                void* victimObj = LT_HandleToObject(hVictim);
                std::string mName;
                if (victimObj) {
                    uintptr_t hModel = ReadU32(reinterpret_cast<uintptr_t>(victimObj) + kOffCharModelHandle);
                    mName = ToLower(ReadHRecordName(hModel));
                }

                if (!mName.empty() && g_state->logged_models.insert(mName).second) {
                    char mbuf[200];
                    std::snprintf(mbuf, sizeof(mbuf), "Enemy model seen: %s (maxHp=%.1f)", mName.c_str(), maxHp);
                    LogLine(mbuf);
                }

                bool isFriendlyTurret = (mName.find("deployableturret") != std::string::npos);
                bool isCritter = (maxHp > 0.0f && maxHp <= 15.0f) ||
                                 mName.find("rat") != std::string::npos ||
                                 mName.find("crow") != std::string::npos ||
                                 mName.find("critter") != std::string::npos ||
                                 mName.find("bird") != std::string::npos;

                if (!isFriendlyTurret && !isCritter && (killerIsPlayer || killerIsProp || killerIsTurret)) {
                    g_state->total_kills++;
                    g_state->campaign_kills++;
                    g_state->dirty = true;

                    std::string canon = CanonicalWeapon(ammoName);
                    if (!canon.empty()) {
                        g_state->weapon_kills[canon]++;
                    }

                    if (killerIsPlayer && IsHeadshotVictim(victimObj)) {
                        g_state->headshot_kills++;
                    }

                    uintptr_t pPlayer = GetFirstPlayerObj();
                    if (killerIsPlayer && pPlayer && IsPlayerSlowMoActive(pPlayer)) {
                        g_state->slowmo_used_in_run = true;
                        g_state->cur_slowmo_kills++;
                        if (g_state->cur_slowmo_kills > g_state->max_slowmo_kills) {
                            g_state->max_slowmo_kills = g_state->cur_slowmo_kills;
                        }
                    }

                    if (canon == "frag_grenade" || canon == "proximity_mine" || canon == "remote_bomb") {
                        if (canon == g_state->last_explosive_key && (now - g_state->last_explosive_ms) <= 300) {
                            g_state->cur_explosive_multikill++;
                        } else {
                            g_state->last_explosive_key = canon;
                            g_state->cur_explosive_multikill = 1;
                        }
                        g_state->last_explosive_ms = now;
                        if (g_state->cur_explosive_multikill > g_state->max_explosive_multikill) {
                            g_state->max_explosive_multikill = g_state->cur_explosive_multikill;
                        }
                    }

                    bool isEnv = killerIsProp ||
                                 ammoLow.find("barrel") != std::string::npos ||
                                 ammoLow.find("extinguisher") != std::string::npos ||
                                 ammoLow.find("fuse") != std::string::npos ||
                                 ammoLow.find("prop") != std::string::npos ||
                                 (g_state->last_prop_destroy_ms != 0 && (now - g_state->last_prop_destroy_ms) <= 350 &&
                                  canon.empty());
                    if (isEnv) {
                        g_state->environmental_kills++;
                    }

                    bool isKick = (ammoLow.find("kick") != std::string::npos ||
                                   ammoLow.find("slide") != std::string::npos ||
                                   ammoLow.find("tackle") != std::string::npos ||
                                   ammoLow.find("roundhouse") != std::string::npos);
                    bool isPunch = (ammoLow.find("melee") != std::string::npos ||
                                    ammoLow.find("punch") != std::string::npos ||
                                    ammoLow.find("butt") != std::string::npos ||
                                    ammoLow.find("unarmed") != std::string::npos ||
                                    ammoLow.find("fist") != std::string::npos ||
                                    (deathType == 11 && canon.empty()));
                    if (isKick) {
                        g_state->kick_melee_kills++;
                    } else if (isPunch) {
                        g_state->punch_melee_kills++;
                    }

                    if (killerIsTurret || canon == "deployable_turret") {
                        g_state->turret_kills++;
                    }

                    bool isRev6 = (mName.find("rev6") != std::string::npos ||
                                   mName.find("rev_6") != std::string::npos ||
                                   mName.find("shredder") != std::string::npos ||
                                   mName.find("powered") != std::string::npos ||
                                   mName.find("mech") != std::string::npos ||
                                   mName.find("exosuit") != std::string::npos ||
                                   maxHp >= 1500.0f);
                    if (isRev6) {
                        g_state->rev6_kills++;
                    }

                    bool isPhantom = (mName.find("phantom") != std::string::npos ||
                                      mName.find("shade") != std::string::npos ||
                                      mName.find("ghost") != std::string::npos ||
                                      mName.find("spectre") != std::string::npos ||
                                      mName.find("nightmare") != std::string::npos ||
                                      mName.find("shadow") != std::string::npos ||
                                      mName.find("wraith") != std::string::npos);
                    if (isPhantom) {
                        g_state->phantom_kills++;
                    }
                }

                EvaluateAchievementsLocked();
                FlushStateLocked(false);
            }
        }
    }
    if (g_origHandleDestruction) {
        g_origHandleDestruction(self, nullptr, hDamager);
    }
}

// ---- Detour installation ----
static void WriteJump(uint8_t* at, uintptr_t from, uintptr_t to) {
    at[0] = 0xE9;
    uint32_t rel = static_cast<uint32_t>(to - (from + 5));
    std::memcpy(at + 1, &rel, 4);
}

static bool InstallHandleDestructionHook(uintptr_t targetAddr) {
    static const uint8_t kExpected[10] = {0x51, 0x56, 0x8B, 0xF1, 0x8A, 0x86, 0x88, 0x00, 0x00, 0x00};
    uint8_t cur[10] = {};
    if (!ReadMem(targetAddr, cur, 10) || std::memcmp(cur, kExpected, 10) != 0) {
        LogLine("HandleDestruction prologue mismatch — skipping hook safely.");
        return false;
    }

    if (!g_trampoline) {
        g_trampoline = static_cast<uint8_t*>(VirtualAlloc(nullptr, 4096, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE));
        if (!g_trampoline) return false;
    }
    std::memcpy(g_trampoline, kExpected, 10);
    WriteJump(g_trampoline + 10, reinterpret_cast<uintptr_t>(g_trampoline + 10), targetAddr + 10);
    FlushInstructionCache(GetCurrentProcess(), g_trampoline, 32);
    g_origHandleDestruction = reinterpret_cast<FnHandleDestruction>(g_trampoline);

    DWORD oldProt = 0;
    if (!VirtualProtect(reinterpret_cast<void*>(targetAddr), 10, PAGE_EXECUTE_READWRITE, &oldProt)) {
        return false;
    }
    uint8_t patch[10];
    std::memset(patch, 0x90, sizeof(patch));
    WriteJump(patch, targetAddr, reinterpret_cast<uintptr_t>(&Hook_HandleDestruction));
    std::memcpy(reinterpret_cast<void*>(targetAddr), patch, 10);
    FlushInstructionCache(GetCurrentProcess(), reinterpret_cast<void*>(targetAddr), 10);
    DWORD ignored = 0;
    VirtualProtect(reinterpret_cast<void*>(targetAddr), 10, oldProt, &ignored);
    g_hookedHandleDestruction = targetAddr;
    return true;
}

static void TryHookGameServer(uintptr_t base, size_t size) {
    static const PatternByte kHdPat[] = {
        {0x51,false},{0x56,false},{0x8B,false},{0xF1,false},
        {0x8A,false},{0x86,false},{0x88,false},{0x00,false},{0x00,false},{0x00,false},
        {0xA8,false},{0x02,false},{0x0F,false},{0x85,false},{0x10,false},{0x01,false},{0x00,false},{0x00,false}
    };
    auto hdHits = ScanAOB(base, size, kHdPat, sizeof(kHdPat) / sizeof(kHdPat[0]));
    if (hdHits.size() != 1) return;
    uintptr_t hd = hdHits[0];

    if (ReadU8(hd + 0x20) == 0xA1) {
        g_ppLTServer = reinterpret_cast<void***>(ReadU32(hd + 0x21));
    }
    if (ReadU8(hd + 0xD2) == 0xE8) {
        int32_t rel = static_cast<int32_t>(ReadU32(hd + 0xD3));
        g_fnIsPlayer = reinterpret_cast<FnIsObj>(hd + 0xD2 + 5 + rel);
    }
    if (ReadU8(hd + 0xE2) == 0xE8) {
        int32_t rel = static_cast<int32_t>(ReadU32(hd + 0xE3));
        g_fnIsAI = reinterpret_cast<FnIsObj>(hd + 0xE2 + 5 + rel);
    }

    static const PatternByte kHlPat[] = {
        {0xFF,false},{0x86,false},{0x40,false},{0x25,false},{0x00,false},{0x00,false},
        {0x8B,false},{0x87,false},{0xD0,false},{0x00,false},{0x00,false},{0x00,false},
        {0x85,false},{0xC0,false},{0x74,false},{0x17,false},
        {0x8B,false},{0x0D,false},{0,true},{0,true},{0,true},{0,true},{0x50,false},{0xE8,false}
    };
    auto hlHits = ScanAOB(base, size, kHlPat, sizeof(kHlPat) / sizeof(kHlPat[0]));
    if (hlHits.size() == 1) {
        uintptr_t h = hlHits[0];
        g_ppModelsDB = reinterpret_cast<void***>(ReadU32(h + 18));
        int32_t rel = static_cast<int32_t>(ReadU32(h + 24));
        uintptr_t fnGetLoc = h + 23 + 5 + rel;
        g_fnGetNodeLocation = reinterpret_cast<FnGetNodeLocation>(fnGetLoc);
        if (ReadU8(fnGetLoc + 0x2B) == 0xE8) {
            int32_t srel = static_cast<int32_t>(ReadU32(fnGetLoc + 0x2C));
            auto fnStrToLoc = reinterpret_cast<FnStringToHitLocation>(fnGetLoc + 0x2B + 5 + srel);
            uint32_t hid = fnStrToLoc("Head");
            if (hid != 0 && hid < 16) g_headLocationId = hid;
        }
    }

    static const PatternByte kPlPat[] = {
        {0x8B,false},{0x35,false},{0,true},{0,true},{0,true},{0,true},
        {0x3B,false},{0x35,false},{0,true},{0,true},{0,true},{0,true},
        {0x74,false},{0x2D,false},{0x8B,false},{0x06,false},{0x85,false},{0xC0,false},
        {0x74,false},{0x1B,false},{0x8B,false},{0x88,false},{0,true},{0,true},
        {0x00,false},{0x00,false},{0x85,false},{0xC9,false},{0x74,false},{0x11,false}
    };
    auto plHits = ScanAOB(base, size, kPlPat, sizeof(kPlPat) / sizeof(kPlPat[0]));
    if (plHits.size() == 1) {
        g_playerListBeginAddr = ReadU32(plHits[0] + 2);
        g_playerListEndAddr = ReadU32(plHits[0] + 8);
    }

    static const PatternByte kSmPat[] = {
        {0x88,false},{0x9E,false},{0xF8,false},{0x25,false},{0x00,false},{0x00,false},
        {0x8B,false},{0x15,false},{0,true},{0,true},{0,true},{0,true},
        {0x8B,false},{0x82,false},{0x10,false},{0xAA,false},{0x00,false},{0x00,false}
    };
    auto smHits = ScanAOB(base, size, kSmPat, sizeof(kSmPat) / sizeof(kSmPat[0]));
    if (smHits.size() == 1) {
        g_ppGameServerShell = reinterpret_cast<void***>(ReadU32(smHits[0] + 8));
    }

    if (InstallHandleDestructionHook(hd)) {
        g_hookedServerBase = base;
        char msg[320];
        std::snprintf(msg, sizeof(msg),
                      "Hooked FEARXP GameServer @ 0x%08X: HD=0x%08X LTServer=0x%08X ModelsDB=0x%08X Shell=0x%08X HeadLoc=%u",
                      static_cast<unsigned>(base), static_cast<unsigned>(hd),
                      static_cast<unsigned>(reinterpret_cast<uintptr_t>(g_ppLTServer)),
                      static_cast<unsigned>(reinterpret_cast<uintptr_t>(g_ppModelsDB)),
                      static_cast<unsigned>(reinterpret_cast<uintptr_t>(g_ppGameServerShell)),
                      g_headLocationId);
        LogLine(msg);
    }
}

static bool IsFearXpProcess() {
    wchar_t path[MAX_PATH] = {};
    DWORD n = GetModuleFileNameW(nullptr, path, MAX_PATH);
    if (!n || n >= MAX_PATH) return false;
    const wchar_t* name = std::wcsrchr(path, L'\\');
    name = name ? name + 1 : path;
    return _wcsicmp(name, L"FEARXP.exe") == 0;
}

static void PollRuntime() {
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, GetCurrentProcessId());
    bool currentServerStillLoaded = false;
    if (snap != INVALID_HANDLE_VALUE) {
        MODULEENTRY32W me = {};
        me.dwSize = sizeof(me);
        if (Module32FirstW(snap, &me)) {
            do {
                uintptr_t base = reinterpret_cast<uintptr_t>(me.modBaseAddr);
                if (g_exeBase == 0 && _wcsicmp(me.szModule, L"FEARXP.exe") == 0) {
                    g_exeBase = base;
                    g_exeSize = me.modBaseSize;
                }
                if (base == g_hookedServerBase) currentServerStillLoaded = true;
                if (g_hookedServerBase == 0 && me.modBaseSize >= 0x200000) {
                    if ((_wcsnicmp(me.szModule, L"Gam", 3) == 0) || _wcsicmp(me.szModule, L"GameServer.dll") == 0) {
                        TryHookGameServer(base, me.modBaseSize);
                        if (g_hookedServerBase == base) currentServerStillLoaded = true;
                    }
                }
            } while (Module32NextW(snap, &me));
        }
        CloseHandle(snap);
    }
    if (g_hookedServerBase != 0 && !currentServerStillLoaded) {
        LogLine("FEARXP GameServer module unloaded — waiting for next reload.");
        g_hookedServerBase = 0;
        g_hookedHandleDestruction = 0;
        g_ppLTServer = nullptr;
        g_ppModelsDB = nullptr;
        g_ppGameServerShell = nullptr;
        g_fnIsPlayer = nullptr;
        g_fnIsAI = nullptr;
        g_fnGetNodeLocation = nullptr;
        g_playerListBeginAddr = 0;
        g_playerListEndAddr = 0;
    }

    if (!g_state) return;
    Lock lock;
    if (g_exeBase) {
        std::string w = ReadCStr(g_exeBase + kOffExeWorldStr, 64);
        if (!w.empty() && w != g_state->world) {
            std::string wLow = ToLower(w);
            if (wLow.find("xp_intro") != std::string::npos || wLow.find("church_01") != std::string::npos) {
                if (g_state->world.empty() || ToLower(g_state->world).find("church_01") == std::string::npos) {
                    g_state->campaign_kills = 0;
                    g_state->slowmo_used_in_run = false;
                    g_state->player_died_in_run = false;
                }
            }
            g_state->world = w;
            g_state->dirty = true;
        }
    }
    if (g_hookedServerBase) {
        uintptr_t pPlayer = GetFirstPlayerObj();
        if (pPlayer) {
            bool smActive = IsPlayerSlowMoActive(pPlayer);
            if (smActive && !g_state->slowmo_used_in_run) {
                g_state->slowmo_used_in_run = true;
                g_state->dirty = true;
            }
            if (!smActive && g_state->prev_slowmo_active) {
                g_state->cur_slowmo_kills = 0;
            }
            g_state->prev_slowmo_active = smActive;
        }
    }
    FlushStateLocked(false);
}

static DWORD WINAPI Worker(void*) {
    InitOnceExecuteOnce(&g_realOnce, LoadReal, nullptr, nullptr);
    if (!IsFearXpProcess()) return 0;
    InitPaths();
    LogLine("fearxp_winmm_bridge v1 started inside FEARXP.exe.");
    g_state = new LiveState();
    LoadExistingState();
    {
        Lock lock;
        FlushStateLocked(true);
    }
    while (!InterlockedCompareExchange(&g_shuttingDown, 0, 0)) {
        PollRuntime();
        Sleep(250);
    }
    return 0;
}

extern "C" void Lazy_CloseDriver();
extern "C" void Lazy_DefDriverProc();
extern "C" void Lazy_DriverCallback();
extern "C" void Lazy_DrvGetModuleHandle();
extern "C" void Lazy_GetDriverModuleHandle();
extern "C" void Lazy_NotifyCallbackData();
extern "C" void Lazy_OpenDriver();
extern "C" void Lazy_PlaySound();
extern "C" void Lazy_PlaySoundA();
extern "C" void Lazy_PlaySoundW();
extern "C" void Lazy_SendDriverMessage();
extern "C" void Lazy_WOW32DriverCallback();
extern "C" void Lazy_WOW32ResolveMultiMediaHandle();
extern "C" void Lazy_WOWAppExit();
extern "C" void Lazy_aux32Message();
extern "C" void Lazy_auxGetDevCapsA();
extern "C" void Lazy_auxGetDevCapsW();
extern "C" void Lazy_auxGetNumDevs();
extern "C" void Lazy_auxGetVolume();
extern "C" void Lazy_auxOutMessage();
extern "C" void Lazy_auxSetVolume();
extern "C" void Lazy_joy32Message();
extern "C" void Lazy_joyConfigChanged();
extern "C" void Lazy_joyGetDevCapsA();
extern "C" void Lazy_joyGetDevCapsW();
extern "C" void Lazy_joyGetNumDevs();
extern "C" void Lazy_joyGetPos();
extern "C" void Lazy_joyGetPosEx();
extern "C" void Lazy_joyGetThreshold();
extern "C" void Lazy_joyReleaseCapture();
extern "C" void Lazy_joySetCapture();
extern "C" void Lazy_joySetThreshold();
extern "C" void Lazy_mci32Message();
extern "C" void Lazy_mciDriverNotify();
extern "C" void Lazy_mciDriverYield();
extern "C" void Lazy_mciExecute();
extern "C" void Lazy_mciFreeCommandResource();
extern "C" void Lazy_mciGetCreatorTask();
extern "C" void Lazy_mciGetDeviceIDA();
extern "C" void Lazy_mciGetDeviceIDFromElementIDA();
extern "C" void Lazy_mciGetDeviceIDFromElementIDW();
extern "C" void Lazy_mciGetDeviceIDW();
extern "C" void Lazy_mciGetDriverData();
extern "C" void Lazy_mciGetErrorStringA();
extern "C" void Lazy_mciGetErrorStringW();
extern "C" void Lazy_mciGetYieldProc();
extern "C" void Lazy_mciLoadCommandResource();
extern "C" void Lazy_mciSendCommandA();
extern "C" void Lazy_mciSendCommandW();
extern "C" void Lazy_mciSendStringA();
extern "C" void Lazy_mciSendStringW();
extern "C" void Lazy_mciSetDriverData();
extern "C" void Lazy_mciSetYieldProc();
extern "C" void Lazy_mid32Message();
extern "C" void Lazy_midiConnect();
extern "C" void Lazy_midiDisconnect();
extern "C" void Lazy_midiInAddBuffer();
extern "C" void Lazy_midiInClose();
extern "C" void Lazy_midiInGetDevCapsA();
extern "C" void Lazy_midiInGetDevCapsW();
extern "C" void Lazy_midiInGetErrorTextA();
extern "C" void Lazy_midiInGetErrorTextW();
extern "C" void Lazy_midiInGetID();
extern "C" void Lazy_midiInGetNumDevs();
extern "C" void Lazy_midiInMessage();
extern "C" void Lazy_midiInOpen();
extern "C" void Lazy_midiInPrepareHeader();
extern "C" void Lazy_midiInReset();
extern "C" void Lazy_midiInStart();
extern "C" void Lazy_midiInStop();
extern "C" void Lazy_midiInUnprepareHeader();
extern "C" void Lazy_midiOutCacheDrumPatches();
extern "C" void Lazy_midiOutCachePatches();
extern "C" void Lazy_midiOutClose();
extern "C" void Lazy_midiOutGetDevCapsA();
extern "C" void Lazy_midiOutGetDevCapsW();
extern "C" void Lazy_midiOutGetErrorTextA();
extern "C" void Lazy_midiOutGetErrorTextW();
extern "C" void Lazy_midiOutGetID();
extern "C" void Lazy_midiOutGetNumDevs();
extern "C" void Lazy_midiOutGetVolume();
extern "C" void Lazy_midiOutLongMsg();
extern "C" void Lazy_midiOutMessage();
extern "C" void Lazy_midiOutOpen();
extern "C" void Lazy_midiOutPrepareHeader();
extern "C" void Lazy_midiOutReset();
extern "C" void Lazy_midiOutSetVolume();
extern "C" void Lazy_midiOutShortMsg();
extern "C" void Lazy_midiOutUnprepareHeader();
extern "C" void Lazy_midiStreamClose();
extern "C" void Lazy_midiStreamOpen();
extern "C" void Lazy_midiStreamOut();
extern "C" void Lazy_midiStreamPause();
extern "C" void Lazy_midiStreamPosition();
extern "C" void Lazy_midiStreamProperty();
extern "C" void Lazy_midiStreamRestart();
extern "C" void Lazy_midiStreamStop();
extern "C" void Lazy_mixerClose();
extern "C" void Lazy_mixerGetControlDetailsA();
extern "C" void Lazy_mixerGetControlDetailsW();
extern "C" void Lazy_mixerGetDevCapsA();
extern "C" void Lazy_mixerGetDevCapsW();
extern "C" void Lazy_mixerGetID();
extern "C" void Lazy_mixerGetLineControlsA();
extern "C" void Lazy_mixerGetLineControlsW();
extern "C" void Lazy_mixerGetLineInfoA();
extern "C" void Lazy_mixerGetLineInfoW();
extern "C" void Lazy_mixerGetNumDevs();
extern "C" void Lazy_mixerMessage();
extern "C" void Lazy_mixerOpen();
extern "C" void Lazy_mixerSetControlDetails();
extern "C" void Lazy_mmDrvInstall();
extern "C" void Lazy_mmGetCurrentTask();
extern "C" void Lazy_mmioAdvance();
extern "C" void Lazy_mmioAscend();
extern "C" void Lazy_mmioClose();
extern "C" void Lazy_mmioCreateChunk();
extern "C" void Lazy_mmioDescend();
extern "C" void Lazy_mmioFlush();
extern "C" void Lazy_mmioGetInfo();
extern "C" void Lazy_mmioInstallIOProcA();
extern "C" void Lazy_mmioInstallIOProcW();
extern "C" void Lazy_mmioOpenA();
extern "C" void Lazy_mmioOpenW();
extern "C" void Lazy_mmioRead();
extern "C" void Lazy_mmioRenameA();
extern "C" void Lazy_mmioRenameW();
extern "C" void Lazy_mmioSeek();
extern "C" void Lazy_mmioSendMessage();
extern "C" void Lazy_mmioSetBuffer();
extern "C" void Lazy_mmioSetInfo();
extern "C" void Lazy_mmioStringToFOURCCA();
extern "C" void Lazy_mmioStringToFOURCCW();
extern "C" void Lazy_mmioWrite();
extern "C" void Lazy_mmsystemGetVersion();
extern "C" void Lazy_mmTaskBlock();
extern "C" void Lazy_mmTaskCreate();
extern "C" void Lazy_mmTaskSignal();
extern "C" void Lazy_mmTaskYield();
extern "C" void Lazy_mod32Message();
extern "C" void Lazy_mxd32Message();
extern "C" void Lazy_sndPlaySoundA();
extern "C" void Lazy_sndPlaySoundW();
extern "C" void Lazy_tid32Message();
extern "C" void Lazy_timeBeginPeriod();
extern "C" void Lazy_timeEndPeriod();
extern "C" void Lazy_timeGetDevCaps();
extern "C" void Lazy_timeGetSystemTime();
extern "C" void Lazy_timeGetTime();
extern "C" void Lazy_timeKillEvent();
extern "C" void Lazy_timeSetEvent();
extern "C" void Lazy_waveInAddBuffer();
extern "C" void Lazy_waveInClose();
extern "C" void Lazy_waveInGetDevCapsA();
extern "C" void Lazy_waveInGetDevCapsW();
extern "C" void Lazy_waveInGetErrorTextA();
extern "C" void Lazy_waveInGetErrorTextW();
extern "C" void Lazy_waveInGetID();
extern "C" void Lazy_waveInGetNumDevs();
extern "C" void Lazy_waveInGetPosition();
extern "C" void Lazy_waveInMessage();
extern "C" void Lazy_waveInOpen();
extern "C" void Lazy_waveInPrepareHeader();
extern "C" void Lazy_waveInReset();
extern "C" void Lazy_waveInStart();
extern "C" void Lazy_waveInStop();
extern "C" void Lazy_waveInUnprepareHeader();
extern "C" void Lazy_waveOutBreakLoop();
extern "C" void Lazy_waveOutClose();
extern "C" void Lazy_waveOutGetDevCapsA();
extern "C" void Lazy_waveOutGetDevCapsW();
extern "C" void Lazy_waveOutGetErrorTextA();
extern "C" void Lazy_waveOutGetErrorTextW();
extern "C" void Lazy_waveOutGetID();
extern "C" void Lazy_waveOutGetNumDevs();
extern "C" void Lazy_waveOutGetPitch();
extern "C" void Lazy_waveOutGetPlaybackRate();
extern "C" void Lazy_waveOutGetPosition();
extern "C" void Lazy_waveOutGetVolume();
extern "C" void Lazy_waveOutMessage();
extern "C" void Lazy_waveOutOpen();
extern "C" void Lazy_waveOutPause();
extern "C" void Lazy_waveOutPrepareHeader();
extern "C" void Lazy_waveOutReset();
extern "C" void Lazy_waveOutRestart();
extern "C" void Lazy_waveOutSetPitch();
extern "C" void Lazy_waveOutSetPlaybackRate();
extern "C" void Lazy_waveOutSetVolume();
extern "C" void Lazy_waveOutUnprepareHeader();
extern "C" void Lazy_waveOutWrite();



BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_self = hinst;
        DisableThreadLibraryCalls(hinst);
        InitializeCriticalSection(&g_lock);
        g_targets[0] = reinterpret_cast<void*>(&Lazy_CloseDriver);
        g_targets[1] = reinterpret_cast<void*>(&Lazy_DefDriverProc);
        g_targets[2] = reinterpret_cast<void*>(&Lazy_DriverCallback);
        g_targets[3] = reinterpret_cast<void*>(&Lazy_DrvGetModuleHandle);
        g_targets[4] = reinterpret_cast<void*>(&Lazy_GetDriverModuleHandle);
        g_targets[5] = reinterpret_cast<void*>(&Lazy_NotifyCallbackData);
        g_targets[6] = reinterpret_cast<void*>(&Lazy_OpenDriver);
        g_targets[7] = reinterpret_cast<void*>(&Lazy_PlaySound);
        g_targets[8] = reinterpret_cast<void*>(&Lazy_PlaySoundA);
        g_targets[9] = reinterpret_cast<void*>(&Lazy_PlaySoundW);
        g_targets[10] = reinterpret_cast<void*>(&Lazy_SendDriverMessage);
        g_targets[11] = reinterpret_cast<void*>(&Lazy_WOW32DriverCallback);
        g_targets[12] = reinterpret_cast<void*>(&Lazy_WOW32ResolveMultiMediaHandle);
        g_targets[13] = reinterpret_cast<void*>(&Lazy_WOWAppExit);
        g_targets[14] = reinterpret_cast<void*>(&Lazy_aux32Message);
        g_targets[15] = reinterpret_cast<void*>(&Lazy_auxGetDevCapsA);
        g_targets[16] = reinterpret_cast<void*>(&Lazy_auxGetDevCapsW);
        g_targets[17] = reinterpret_cast<void*>(&Lazy_auxGetNumDevs);
        g_targets[18] = reinterpret_cast<void*>(&Lazy_auxGetVolume);
        g_targets[19] = reinterpret_cast<void*>(&Lazy_auxOutMessage);
        g_targets[20] = reinterpret_cast<void*>(&Lazy_auxSetVolume);
        g_targets[21] = reinterpret_cast<void*>(&Lazy_joy32Message);
        g_targets[22] = reinterpret_cast<void*>(&Lazy_joyConfigChanged);
        g_targets[23] = reinterpret_cast<void*>(&Lazy_joyGetDevCapsA);
        g_targets[24] = reinterpret_cast<void*>(&Lazy_joyGetDevCapsW);
        g_targets[25] = reinterpret_cast<void*>(&Lazy_joyGetNumDevs);
        g_targets[26] = reinterpret_cast<void*>(&Lazy_joyGetPos);
        g_targets[27] = reinterpret_cast<void*>(&Lazy_joyGetPosEx);
        g_targets[28] = reinterpret_cast<void*>(&Lazy_joyGetThreshold);
        g_targets[29] = reinterpret_cast<void*>(&Lazy_joyReleaseCapture);
        g_targets[30] = reinterpret_cast<void*>(&Lazy_joySetCapture);
        g_targets[31] = reinterpret_cast<void*>(&Lazy_joySetThreshold);
        g_targets[32] = reinterpret_cast<void*>(&Lazy_mci32Message);
        g_targets[33] = reinterpret_cast<void*>(&Lazy_mciDriverNotify);
        g_targets[34] = reinterpret_cast<void*>(&Lazy_mciDriverYield);
        g_targets[35] = reinterpret_cast<void*>(&Lazy_mciExecute);
        g_targets[36] = reinterpret_cast<void*>(&Lazy_mciFreeCommandResource);
        g_targets[37] = reinterpret_cast<void*>(&Lazy_mciGetCreatorTask);
        g_targets[38] = reinterpret_cast<void*>(&Lazy_mciGetDeviceIDA);
        g_targets[39] = reinterpret_cast<void*>(&Lazy_mciGetDeviceIDFromElementIDA);
        g_targets[40] = reinterpret_cast<void*>(&Lazy_mciGetDeviceIDFromElementIDW);
        g_targets[41] = reinterpret_cast<void*>(&Lazy_mciGetDeviceIDW);
        g_targets[42] = reinterpret_cast<void*>(&Lazy_mciGetDriverData);
        g_targets[43] = reinterpret_cast<void*>(&Lazy_mciGetErrorStringA);
        g_targets[44] = reinterpret_cast<void*>(&Lazy_mciGetErrorStringW);
        g_targets[45] = reinterpret_cast<void*>(&Lazy_mciGetYieldProc);
        g_targets[46] = reinterpret_cast<void*>(&Lazy_mciLoadCommandResource);
        g_targets[47] = reinterpret_cast<void*>(&Lazy_mciSendCommandA);
        g_targets[48] = reinterpret_cast<void*>(&Lazy_mciSendCommandW);
        g_targets[49] = reinterpret_cast<void*>(&Lazy_mciSendStringA);
        g_targets[50] = reinterpret_cast<void*>(&Lazy_mciSendStringW);
        g_targets[51] = reinterpret_cast<void*>(&Lazy_mciSetDriverData);
        g_targets[52] = reinterpret_cast<void*>(&Lazy_mciSetYieldProc);
        g_targets[53] = reinterpret_cast<void*>(&Lazy_mid32Message);
        g_targets[54] = reinterpret_cast<void*>(&Lazy_midiConnect);
        g_targets[55] = reinterpret_cast<void*>(&Lazy_midiDisconnect);
        g_targets[56] = reinterpret_cast<void*>(&Lazy_midiInAddBuffer);
        g_targets[57] = reinterpret_cast<void*>(&Lazy_midiInClose);
        g_targets[58] = reinterpret_cast<void*>(&Lazy_midiInGetDevCapsA);
        g_targets[59] = reinterpret_cast<void*>(&Lazy_midiInGetDevCapsW);
        g_targets[60] = reinterpret_cast<void*>(&Lazy_midiInGetErrorTextA);
        g_targets[61] = reinterpret_cast<void*>(&Lazy_midiInGetErrorTextW);
        g_targets[62] = reinterpret_cast<void*>(&Lazy_midiInGetID);
        g_targets[63] = reinterpret_cast<void*>(&Lazy_midiInGetNumDevs);
        g_targets[64] = reinterpret_cast<void*>(&Lazy_midiInMessage);
        g_targets[65] = reinterpret_cast<void*>(&Lazy_midiInOpen);
        g_targets[66] = reinterpret_cast<void*>(&Lazy_midiInPrepareHeader);
        g_targets[67] = reinterpret_cast<void*>(&Lazy_midiInReset);
        g_targets[68] = reinterpret_cast<void*>(&Lazy_midiInStart);
        g_targets[69] = reinterpret_cast<void*>(&Lazy_midiInStop);
        g_targets[70] = reinterpret_cast<void*>(&Lazy_midiInUnprepareHeader);
        g_targets[71] = reinterpret_cast<void*>(&Lazy_midiOutCacheDrumPatches);
        g_targets[72] = reinterpret_cast<void*>(&Lazy_midiOutCachePatches);
        g_targets[73] = reinterpret_cast<void*>(&Lazy_midiOutClose);
        g_targets[74] = reinterpret_cast<void*>(&Lazy_midiOutGetDevCapsA);
        g_targets[75] = reinterpret_cast<void*>(&Lazy_midiOutGetDevCapsW);
        g_targets[76] = reinterpret_cast<void*>(&Lazy_midiOutGetErrorTextA);
        g_targets[77] = reinterpret_cast<void*>(&Lazy_midiOutGetErrorTextW);
        g_targets[78] = reinterpret_cast<void*>(&Lazy_midiOutGetID);
        g_targets[79] = reinterpret_cast<void*>(&Lazy_midiOutGetNumDevs);
        g_targets[80] = reinterpret_cast<void*>(&Lazy_midiOutGetVolume);
        g_targets[81] = reinterpret_cast<void*>(&Lazy_midiOutLongMsg);
        g_targets[82] = reinterpret_cast<void*>(&Lazy_midiOutMessage);
        g_targets[83] = reinterpret_cast<void*>(&Lazy_midiOutOpen);
        g_targets[84] = reinterpret_cast<void*>(&Lazy_midiOutPrepareHeader);
        g_targets[85] = reinterpret_cast<void*>(&Lazy_midiOutReset);
        g_targets[86] = reinterpret_cast<void*>(&Lazy_midiOutSetVolume);
        g_targets[87] = reinterpret_cast<void*>(&Lazy_midiOutShortMsg);
        g_targets[88] = reinterpret_cast<void*>(&Lazy_midiOutUnprepareHeader);
        g_targets[89] = reinterpret_cast<void*>(&Lazy_midiStreamClose);
        g_targets[90] = reinterpret_cast<void*>(&Lazy_midiStreamOpen);
        g_targets[91] = reinterpret_cast<void*>(&Lazy_midiStreamOut);
        g_targets[92] = reinterpret_cast<void*>(&Lazy_midiStreamPause);
        g_targets[93] = reinterpret_cast<void*>(&Lazy_midiStreamPosition);
        g_targets[94] = reinterpret_cast<void*>(&Lazy_midiStreamProperty);
        g_targets[95] = reinterpret_cast<void*>(&Lazy_midiStreamRestart);
        g_targets[96] = reinterpret_cast<void*>(&Lazy_midiStreamStop);
        g_targets[97] = reinterpret_cast<void*>(&Lazy_mixerClose);
        g_targets[98] = reinterpret_cast<void*>(&Lazy_mixerGetControlDetailsA);
        g_targets[99] = reinterpret_cast<void*>(&Lazy_mixerGetControlDetailsW);
        g_targets[100] = reinterpret_cast<void*>(&Lazy_mixerGetDevCapsA);
        g_targets[101] = reinterpret_cast<void*>(&Lazy_mixerGetDevCapsW);
        g_targets[102] = reinterpret_cast<void*>(&Lazy_mixerGetID);
        g_targets[103] = reinterpret_cast<void*>(&Lazy_mixerGetLineControlsA);
        g_targets[104] = reinterpret_cast<void*>(&Lazy_mixerGetLineControlsW);
        g_targets[105] = reinterpret_cast<void*>(&Lazy_mixerGetLineInfoA);
        g_targets[106] = reinterpret_cast<void*>(&Lazy_mixerGetLineInfoW);
        g_targets[107] = reinterpret_cast<void*>(&Lazy_mixerGetNumDevs);
        g_targets[108] = reinterpret_cast<void*>(&Lazy_mixerMessage);
        g_targets[109] = reinterpret_cast<void*>(&Lazy_mixerOpen);
        g_targets[110] = reinterpret_cast<void*>(&Lazy_mixerSetControlDetails);
        g_targets[111] = reinterpret_cast<void*>(&Lazy_mmDrvInstall);
        g_targets[112] = reinterpret_cast<void*>(&Lazy_mmGetCurrentTask);
        g_targets[113] = reinterpret_cast<void*>(&Lazy_mmioAdvance);
        g_targets[114] = reinterpret_cast<void*>(&Lazy_mmioAscend);
        g_targets[115] = reinterpret_cast<void*>(&Lazy_mmioClose);
        g_targets[116] = reinterpret_cast<void*>(&Lazy_mmioCreateChunk);
        g_targets[117] = reinterpret_cast<void*>(&Lazy_mmioDescend);
        g_targets[118] = reinterpret_cast<void*>(&Lazy_mmioFlush);
        g_targets[119] = reinterpret_cast<void*>(&Lazy_mmioGetInfo);
        g_targets[120] = reinterpret_cast<void*>(&Lazy_mmioInstallIOProcA);
        g_targets[121] = reinterpret_cast<void*>(&Lazy_mmioInstallIOProcW);
        g_targets[122] = reinterpret_cast<void*>(&Lazy_mmioOpenA);
        g_targets[123] = reinterpret_cast<void*>(&Lazy_mmioOpenW);
        g_targets[124] = reinterpret_cast<void*>(&Lazy_mmioRead);
        g_targets[125] = reinterpret_cast<void*>(&Lazy_mmioRenameA);
        g_targets[126] = reinterpret_cast<void*>(&Lazy_mmioRenameW);
        g_targets[127] = reinterpret_cast<void*>(&Lazy_mmioSeek);
        g_targets[128] = reinterpret_cast<void*>(&Lazy_mmioSendMessage);
        g_targets[129] = reinterpret_cast<void*>(&Lazy_mmioSetBuffer);
        g_targets[130] = reinterpret_cast<void*>(&Lazy_mmioSetInfo);
        g_targets[131] = reinterpret_cast<void*>(&Lazy_mmioStringToFOURCCA);
        g_targets[132] = reinterpret_cast<void*>(&Lazy_mmioStringToFOURCCW);
        g_targets[133] = reinterpret_cast<void*>(&Lazy_mmioWrite);
        g_targets[134] = reinterpret_cast<void*>(&Lazy_mmsystemGetVersion);
        g_targets[135] = reinterpret_cast<void*>(&Lazy_mmTaskBlock);
        g_targets[136] = reinterpret_cast<void*>(&Lazy_mmTaskCreate);
        g_targets[137] = reinterpret_cast<void*>(&Lazy_mmTaskSignal);
        g_targets[138] = reinterpret_cast<void*>(&Lazy_mmTaskYield);
        g_targets[139] = reinterpret_cast<void*>(&Lazy_mod32Message);
        g_targets[140] = reinterpret_cast<void*>(&Lazy_mxd32Message);
        g_targets[141] = reinterpret_cast<void*>(&Lazy_sndPlaySoundA);
        g_targets[142] = reinterpret_cast<void*>(&Lazy_sndPlaySoundW);
        g_targets[143] = reinterpret_cast<void*>(&Lazy_tid32Message);
        g_targets[144] = reinterpret_cast<void*>(&Lazy_timeBeginPeriod);
        g_targets[145] = reinterpret_cast<void*>(&Lazy_timeEndPeriod);
        g_targets[146] = reinterpret_cast<void*>(&Lazy_timeGetDevCaps);
        g_targets[147] = reinterpret_cast<void*>(&Lazy_timeGetSystemTime);
        g_targets[148] = reinterpret_cast<void*>(&Lazy_timeGetTime);
        g_targets[149] = reinterpret_cast<void*>(&Lazy_timeKillEvent);
        g_targets[150] = reinterpret_cast<void*>(&Lazy_timeSetEvent);
        g_targets[151] = reinterpret_cast<void*>(&Lazy_waveInAddBuffer);
        g_targets[152] = reinterpret_cast<void*>(&Lazy_waveInClose);
        g_targets[153] = reinterpret_cast<void*>(&Lazy_waveInGetDevCapsA);
        g_targets[154] = reinterpret_cast<void*>(&Lazy_waveInGetDevCapsW);
        g_targets[155] = reinterpret_cast<void*>(&Lazy_waveInGetErrorTextA);
        g_targets[156] = reinterpret_cast<void*>(&Lazy_waveInGetErrorTextW);
        g_targets[157] = reinterpret_cast<void*>(&Lazy_waveInGetID);
        g_targets[158] = reinterpret_cast<void*>(&Lazy_waveInGetNumDevs);
        g_targets[159] = reinterpret_cast<void*>(&Lazy_waveInGetPosition);
        g_targets[160] = reinterpret_cast<void*>(&Lazy_waveInMessage);
        g_targets[161] = reinterpret_cast<void*>(&Lazy_waveInOpen);
        g_targets[162] = reinterpret_cast<void*>(&Lazy_waveInPrepareHeader);
        g_targets[163] = reinterpret_cast<void*>(&Lazy_waveInReset);
        g_targets[164] = reinterpret_cast<void*>(&Lazy_waveInStart);
        g_targets[165] = reinterpret_cast<void*>(&Lazy_waveInStop);
        g_targets[166] = reinterpret_cast<void*>(&Lazy_waveInUnprepareHeader);
        g_targets[167] = reinterpret_cast<void*>(&Lazy_waveOutBreakLoop);
        g_targets[168] = reinterpret_cast<void*>(&Lazy_waveOutClose);
        g_targets[169] = reinterpret_cast<void*>(&Lazy_waveOutGetDevCapsA);
        g_targets[170] = reinterpret_cast<void*>(&Lazy_waveOutGetDevCapsW);
        g_targets[171] = reinterpret_cast<void*>(&Lazy_waveOutGetErrorTextA);
        g_targets[172] = reinterpret_cast<void*>(&Lazy_waveOutGetErrorTextW);
        g_targets[173] = reinterpret_cast<void*>(&Lazy_waveOutGetID);
        g_targets[174] = reinterpret_cast<void*>(&Lazy_waveOutGetNumDevs);
        g_targets[175] = reinterpret_cast<void*>(&Lazy_waveOutGetPitch);
        g_targets[176] = reinterpret_cast<void*>(&Lazy_waveOutGetPlaybackRate);
        g_targets[177] = reinterpret_cast<void*>(&Lazy_waveOutGetPosition);
        g_targets[178] = reinterpret_cast<void*>(&Lazy_waveOutGetVolume);
        g_targets[179] = reinterpret_cast<void*>(&Lazy_waveOutMessage);
        g_targets[180] = reinterpret_cast<void*>(&Lazy_waveOutOpen);
        g_targets[181] = reinterpret_cast<void*>(&Lazy_waveOutPause);
        g_targets[182] = reinterpret_cast<void*>(&Lazy_waveOutPrepareHeader);
        g_targets[183] = reinterpret_cast<void*>(&Lazy_waveOutReset);
        g_targets[184] = reinterpret_cast<void*>(&Lazy_waveOutRestart);
        g_targets[185] = reinterpret_cast<void*>(&Lazy_waveOutSetPitch);
        g_targets[186] = reinterpret_cast<void*>(&Lazy_waveOutSetPlaybackRate);
        g_targets[187] = reinterpret_cast<void*>(&Lazy_waveOutSetVolume);
        g_targets[188] = reinterpret_cast<void*>(&Lazy_waveOutUnprepareHeader);
        g_targets[189] = reinterpret_cast<void*>(&Lazy_waveOutWrite);
        HANDLE th = CreateThread(nullptr, 0, Worker, nullptr, 0, nullptr);
        if (th) CloseHandle(th);
    } else if (reason == DLL_PROCESS_DETACH) {
        InterlockedExchange(&g_shuttingDown, 1);
    }
    return TRUE;
}
