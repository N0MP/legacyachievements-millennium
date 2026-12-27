// LegacyAchievements 32-bit winmm.dll proxy for Assassin's Creed II (Steam 33230).
// Forwards multimedia calls to the system winmm.dll and records live achievement events.
//
// Build:
//   i686-w64-mingw32-g++ -shared -O2 -s -static -static-libgcc -static-libstdc++
//     -o extras/ac2_winmm_bridge.dll extras/ac2_winmm_bridge.cpp extras/ac2_winmm_bridge.def

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <cstdio>
#include <cstring>
#include <cstdint>
#include <cwchar>
#include <set>
#include <map>
#include <vector>

extern "C" {
__attribute__((used)) const char LegacyAchievementsMarker[] = "LegacyAchievements:ac2_winmm_bridge:v1";
}

static constexpr uintptr_t BASE = 0x00400000;
static constexpr uint32_t TIMESTAMP = 0x5925BA62;
static constexpr uint32_t IMAGE_SIZE = 0x02190000;

static CRITICAL_SECTION g_lock;
static HMODULE g_self = nullptr;
static INIT_ONCE g_realOnce = INIT_ONCE_STATIC_INIT;
static HMODULE g_real = nullptr;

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

// ---- safe memory access ----
static bool ReadMem(uintptr_t addr, void* out, size_t n) {
    if (addr < 0x10000 || !out) return false;
    SIZE_T got = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(addr), out, n, &got) && got == n;
}
static uint32_t R(uintptr_t addr) {
    uint32_t v = 0;
    return ReadMem(addr, &v, sizeof(v)) ? v : 0;
}
static bool Matches(uintptr_t addr, const uint8_t* expected, size_t n) {
    uint8_t buf[32] = {};
    return n <= sizeof(buf) && ReadMem(addr, buf, n) && std::memcmp(buf, expected, n) == 0;
}

// ---- achievement rules ----
enum Kind { MISSIONS, ITEMS, GLYPHS, TASKS, EVENTS };
struct Task { uint32_t id; uint32_t minimum; };
struct Rule {
    const char* slug;
    Kind kind;
    std::vector<uint32_t> ids;
    uint32_t minimum;
    std::vector<Task> tasks;
    std::vector<uint32_t> anyEvents;
    std::vector<uint32_t> allEvents;
};

// Rules are initialized by the worker thread before any hook is installed.
static std::vector<Rule>* g_rules = nullptr;
static std::set<uint32_t>* g_missions = nullptr;
static std::set<uint32_t>* g_items = nullptr;
static std::set<uint32_t>* g_glyphs = nullptr;
static std::set<uint32_t>* g_events = nullptr;
static std::map<uint32_t, uint32_t>* g_tasks = nullptr;
static std::set<uint32_t>* g_knownMissions = nullptr;
static std::set<uint32_t>* g_knownItems = nullptr;
static std::set<uint32_t>* g_knownTasks = nullptr;
static bool g_done[50] = {};
static bool g_conflict = false, g_hit = false;
static uint32_t g_streak = 0;
static bool g_noHitter = false;

static void InitRules() {
    g_rules = new std::vector<Rule>{
        {"01_the_birth_of_an_assassin", MISSIONS, {0xD4A26D0, 0xD4A2712, 0xD4A274F, 0xD4A2785, 0xD4A27BE, 0xD4A27E8, 0xD4A280F, 0xD4A2851, 0xD4A2889, 0xD4A28CF, 0xD4A291C, 0xD4A2942, 0xDB13BF3, 0xE553CCF, 0xFBED01F, 0x1594A6F1, 0x15B3D7A0, 0x15DF90C1, 0x161B79EE, 0x16C116C9, 0x1CA10BB1, 0x2532C038, 0x385B98EB, 0x38EA7247, 0x38EA724A, 0x38EA724D, 0x38EA7253, 0x38EA7256, 0x3904C2E5, 0x3904EBE9, 0x3904EBEC, 0x3904EBEF, 0x3904EBF2, 0x3904EBF5, 0x3904EC40, 0x3904EC44, 0x3904EC47, 0x3904EC4A, 0x3904EC4D, 0x397E179C, 0x397E179F, 0x39E0A284, 0x39E0A287, 0x39E0A28A, 0x39E0A28D, 0x44C119BD, 0x44C119C0, 0x44C119C3, 0x44C119C6, 0x44C119C9, 0x44F3E3CF, 0x44F3E3D2, 0x44F3E3D5, 0x44F3E3D8, 0x44F3E3DB, 0x44F3E3DE, 0x44F3E3E1, 0x45112AA2, 0x45112AA8, 0x53AC7948, 0x53E662CA, 0x53E662E4, 0x53E662E7, 0x53E662EA, 0x53E662ED, 0x635BC901, 0x635BC904, 0x635BC907, 0x635BC90A, 0x635BC90D, 0x635BC910, 0x635BC913, 0x635BC916, 0x635BC9A6, 0x635BC9A9, 0x635BC9AC, 0x635BC9AF, 0x635BC9B2, 0x63904392, 0x63904398, 0x6697F883, 0x747EB081, 0x900AFDA9, 0x9AF3C2C1, 0x9AF3C2C4, 0x9AF3C2C7, 0x9AF3C2CA, 0x9AF3C2CD, 0x9C1E07D6, 0xABB3E6A6, 0xD2365A19}, 1, {}, {}, {}},
        {"02_arrivederci_abstergo", MISSIONS, {0xD4A26D0, 0xD4A2712, 0xD4A274F, 0xD4A2785, 0xD4A27BE, 0xD4A27E8, 0xD4A280F, 0xD4A2851, 0xD4A2889, 0xD4A28CF, 0xD4A291C, 0xD4A2942, 0xDB13BF3, 0xE553CCF, 0xFBED01F, 0x1594A6F1, 0x15B3D7A0, 0x15DF90C1, 0x161B79EE, 0x16C116C9, 0x1CA10BB1, 0x2532C038, 0x385B98EB, 0x38EA7247, 0x38EA724A, 0x38EA724D, 0x38EA7253, 0x38EA7256, 0x3904C2E5, 0x3904EBE9, 0x3904EBEC, 0x3904EBEF, 0x3904EBF2, 0x3904EBF5, 0x3904EC40, 0x3904EC44, 0x3904EC47, 0x3904EC4A, 0x3904EC4D, 0x397E179C, 0x397E179F, 0x39E0A284, 0x39E0A287, 0x39E0A28A, 0x39E0A28D, 0x44C119BD, 0x44C119C0, 0x44C119C3, 0x44C119C6, 0x44C119C9, 0x44F3E3CF, 0x44F3E3D2, 0x44F3E3D5, 0x44F3E3D8, 0x44F3E3DB, 0x44F3E3DE, 0x44F3E3E1, 0x45112AA2, 0x45112AA8, 0x53AC7948, 0x53E662CA, 0x53E662E4, 0x53E662E7, 0x53E662EA, 0x53E662ED, 0x635BC901, 0x635BC904, 0x635BC907, 0x635BC90A, 0x635BC90D, 0x635BC910, 0x635BC913, 0x635BC916, 0x635BC9A6, 0x635BC9A9, 0x635BC9AC, 0x635BC9AF, 0x635BC9B2, 0x63904392, 0x63904398, 0x6697F883, 0x747EB081, 0x900AFDA9, 0x9AF3C2C1, 0x9AF3C2C4, 0x9AF3C2C7, 0x9AF3C2CA, 0x9AF3C2CD, 0x9C1E07D6, 0xABB3E6A6, 0xD2365A19}, 1, {}, {}, {}},
        {"03_welcome_to_the_animus_2_0", MISSIONS, {0xD4A26D0, 0xD4A2712, 0xD4A274F, 0xD4A2785, 0xD4A27BE, 0xD4A27E8, 0xD4A280F, 0xD4A2851, 0xD4A2889, 0xD4A28CF, 0xD4A291C, 0xD4A2942, 0xDB13BF3, 0xE553CCF, 0xFBED01F, 0x1594A6F1, 0x15B3D7A0, 0x15DF90C1, 0x161B79EE, 0x16C116C9, 0x1CA10BB1, 0x2532C038, 0x385B98EB, 0x38EA7247, 0x38EA724A, 0x38EA724D, 0x38EA7253, 0x38EA7256, 0x3904C2E5, 0x3904EBE9, 0x3904EBEC, 0x3904EBEF, 0x3904EBF2, 0x3904EBF5, 0x3904EC40, 0x3904EC44, 0x3904EC47, 0x3904EC4A, 0x3904EC4D, 0x397E179C, 0x397E179F, 0x39E0A284, 0x39E0A287, 0x39E0A28A, 0x39E0A28D, 0x44C119BD, 0x44C119C0, 0x44C119C3, 0x44C119C6, 0x44C119C9, 0x44F3E3CF, 0x44F3E3D2, 0x44F3E3D5, 0x44F3E3D8, 0x44F3E3DB, 0x44F3E3DE, 0x44F3E3E1, 0x45112AA2, 0x45112AA8, 0x53AC7948, 0x53E662CA, 0x53E662E4, 0x53E662E7, 0x53E662EA, 0x53E662ED, 0x635BC901, 0x635BC904, 0x635BC907, 0x635BC90A, 0x635BC90D, 0x635BC910, 0x635BC913, 0x635BC916, 0x635BC9A6, 0x635BC9A9, 0x635BC9AC, 0x635BC9AF, 0x635BC9B2, 0x63904392, 0x63904398, 0x747EB081, 0x900AFDA9, 0x9AF3C2C1, 0x9AF3C2C4, 0x9AF3C2C7, 0x9AF3C2CA, 0x9AF3C2CD, 0x9C1E07D6, 0xABB3E6A6, 0xD2365A19}, 1, {}, {}, {}},
        {"04_the_pain_of_betrayal", MISSIONS, {0x3904EC4D}, 1, {}, {}, {}},
        {"05_vengeance", MISSIONS, {0x39E0A284}, 1, {}, {}, {}},
        {"06_exit_the_son", MISSIONS, {0x53E662ED}, 1, {}, {}, {}},
        {"07_bloody_sunday", MISSIONS, {0x747EB081}, 1, {}, {}, {}},
        {"08_undertaker", MISSIONS, {0x4549D89D}, 1, {}, {}, {}},
        {"09_the_conspirators", MISSIONS, {0x44F3E3E1}, 1, {}, {}, {}},
        {"10_an_unexpected_journey", MISSIONS, {0x45112AA8}, 1, {}, {}, {}},
        {"11_bleeding_effect", MISSIONS, {0x6799E8DE, 0xD4A26D0, 0xD4A2712, 0xD4A274F, 0xD4A2785, 0xD4A27BE, 0xD4A27E8, 0xD4A280F, 0xD4A2851, 0xD4A2889, 0xD4A28CF, 0xD4A291C, 0xD4A2942, 0xDB13BF3, 0xE553CCF, 0xFBED01F, 0x1594A6F1, 0x15B3D7A0, 0x15DF90C1, 0x161B79EE, 0x16C116C9, 0x1CA10BB1, 0x2532C038, 0x44C119BD, 0x44C119C0, 0x44C119C3, 0x44C119C6, 0x44C119C9, 0x635BC901, 0x635BC904, 0x635BC907, 0x635BC90A, 0x635BC90D, 0x635BC910, 0x635BC913, 0x635BC9A6, 0x635BC9A9, 0x635BC9AC, 0x635BC9AF, 0x635BC9B2, 0x63904392, 0x63904398, 0x9AF3C2C1, 0x9AF3C2C4, 0x9AF3C2C7, 0x9AF3C2CA, 0x9AF3C2CD, 0xABB3E6A6, 0xD2365A19}, 1, {}, {}, {}},
        {"12_the_merchant_of_venice", MISSIONS, {0xDB13BF3}, 1, {}, {}, {}},
        {"13_the_impenetrable_palazzo", MISSIONS, {0x44C119C9}, 1, {}, {}, {}},
        {"14_masquerade", MISSIONS, {0x635BC916}, 1, {}, {}, {}},
        {"15_bianca_s_man", MISSIONS, {0x635BC9B2}, 1, {}, {}, {}},
        {"16_the_prophet", MISSIONS, {0x63904398}, 1, {}, {}, {}},
        {"17_the_vault", MISSIONS, {0xD2365A19}, 1, {}, {}, {}},
        {"18_an_old_friend_returns", MISSIONS, {0xA2AD5ED6}, 1, {}, {}, {}},
        {"19_myth_maker", ITEMS, {0xE0828D10, 0xE0828D11, 0xE0828D12, 0xE0828D13, 0xE0828D14, 0xE0828D15, 0xE0828D16, 0xE0828D17}, 8, {}, {}, {}},
        {"20_vitruvian_man", GLYPHS, {}, 20, {}, {0x2B}, {}},
        {"21_street_cleaner", EVENTS, {}, 0, {}, {0x37}, {}},
        {"22_fly_swatter", EVENTS, {}, 0, {}, {0x2C}, {}},
        {"23_messer_sandman", EVENTS, {}, 0, {}, {0x2E}, {}},
        {"24_doctor", EVENTS, {}, 0, {}, {0x30}, {}},
        {"25_no_hitter", EVENTS, {}, 0, {}, {}, {}},
        {"26_kleptomaniac", TASKS, {}, 0, {{0x25620DB1, 1000}}, {}, {}},
        {"27_lightning_strike", EVENTS, {}, 0, {}, {0x36}, {}},
        {"28_sweeper", EVENTS, {}, 0, {}, {0x2F}, {}},
        {"29_venetian_gladiator", MISSIONS, {0x4549D8AC}, 1, {}, {}, {}},
        {"30_i_can_see_your_house_from_here", MISSIONS, {0x4549D89A}, 1, {}, {}, {}},
        {"31_hallowed_be_thy_name", MISSIONS, {0x4549D8A6}, 1, {}, {}, {}},
        {"32_prison_escape", MISSIONS, {0x4549D8A0}, 1, {}, {}, {}},
        {"33_choir_boy", MISSIONS, {0x4549D894}, 1, {}, {}, {}},
        {"34_assassin_for_hire", MISSIONS, {0x51B0DB1, 0x51B0DB4, 0xFFD9F80, 0x145E9035, 0x27E64C73, 0x39F47F22, 0x6DDC5159, 0x6FF6AA70, 0x736414AB, 0x74270337, 0x7A902D1C, 0x7B1C3628, 0x7C3E2B51, 0x7EA2784D, 0x826386FD, 0x8A54D90F, 0x9B72ACBA, 0x9F88CCA2, 0xA147B2DA, 0xA7C5545A, 0xB6BAA21A, 0xBCDF22FB, 0xC294FFF2, 0xC6AA690F, 0xCA17C837, 0xCB8380AA, 0xD37A91D9, 0xD37A91DC}, 1, {}, {}, {}},
        {"35_macho_man", MISSIONS, {0x3904EBF2, 0x3D04F583, 0x3EEED808, 0x3F801804, 0x4120B4ED, 0xD2A03B37}, 1, {}, {}, {}},
        {"36_steal_home", MISSIONS, {0x8BFA9700, 0x8BFA9703, 0x8BFA9706, 0x8BFA9709, 0x8BFA970C}, 1, {}, {}, {}},
        {"37_show_your_colors", TASKS, {}, 0, {{0xC962822F, 0}, {0xC9628230, 0}, {0xC9628232, 0}, {0xC9628233, 0}, {0xC9628234, 0}, {0xC9628235, 0}}, {}, {0x42, 0x43, 0x44, 0x45, 0x46, 0x48}},
        {"38_handy_man", EVENTS, {}, 0, {}, {0x39}, {}},
        {"39_i_like_the_view", TASKS, {}, 0, {{0x25620DBE, 10}}, {}, {}},
        {"40_high_dive", EVENTS, {}, 0, {}, {0x3B}, {}},
        {"41_mailman", EVENTS, {}, 0, {}, {0x3A}, {}},
        {"42_tip_of_the_iceberg", GLYPHS, {}, 1, {}, {0x29}, {}},
        {"43_a_piece_of_the_puzzle", GLYPHS, {}, 1, {}, {0x2A}, {}},
        {"44_art_connoisseur", TASKS, {}, 0, {{0xBACDC7D8, 0}, {0xBACDC7D7, 0}}, {}, {0x3D, 0x3E}},
        {"45_podesta_of_monteriggioni", EVENTS, {}, 0, {}, {0x3F}, {}},
        {"46_perfect_harmony", TASKS, {}, 0, {{0xBACDC7E3, 0}, {0xBACDC7E4, 0}}, {}, {0x40, 0x41}},
        {"47_in_memory_of_petruccio", ITEMS, {0x8F3EC15B, 0x8F3EC15C, 0x8F3EC15D, 0x8F3EC15E, 0x8F3EC15F, 0x8F3EC160, 0x8F3EC161, 0x8F3EC162, 0x8F3EC163, 0x8F3EC164, 0x8F3EC165, 0x8F3EC166, 0xABD79407, 0xABD79411, 0xABD79416, 0xABD79425, 0xABD7942A, 0xABD7942F, 0xABD79434, 0xABD79439, 0xABD7943E, 0xABD79443, 0xABD7944D, 0xABD7945C, 0xABD79461, 0xABD79466, 0xABD7946B, 0xABD79470, 0xABD79475, 0xABD7947A, 0xABD79484, 0xABD7949D, 0xABD794A2, 0xABD794A7, 0xABD794AC, 0xABD794B1, 0xABD794B6, 0xABD794BB, 0xABD794C0, 0xABD794C5, 0xABD794D9, 0xABD794DE, 0xABD794E3, 0xABD794E8, 0xABD794ED, 0xABD794F2, 0xABD794F7, 0xABD794FC, 0xABD79501, 0xABD79506, 0xABD7950B, 0xABD79510, 0xABD79515, 0xABD7951A, 0xABD7951F, 0xABD79524, 0xABD79529, 0xABD7952E, 0xABD79533, 0xABD79538, 0xABD7953D, 0xABD79542, 0xABD79547, 0xABD7954C, 0xABD79551, 0xABD79556, 0xABD7955B, 0xABD79560, 0xABD79565, 0xABD7956A, 0xABD79583, 0xABD7958D, 0xABD79592, 0xABD79597, 0xABD7959C, 0xABD795A1, 0xABD795A6, 0xABD795AB, 0xABD795B0, 0xABD795B5, 0xABD795BA, 0xABD795BF, 0xABD795C4, 0xABD795CE, 0xABD795D3, 0xABD795D8, 0xABD795DD, 0xABD795E2, 0xABD795E7, 0xABD795EC, 0xABD795F1, 0xABD795F6, 0xABD795FB, 0xABD79600, 0xABD79605, 0xABD7960A, 0xABD7960F, 0xABD79614, 0xABD79619, 0xABD7961E}, 100, {}, {}, {}},
        {"48_red_light_addict", TASKS, {}, 0, {{0x25620DC7, 5000}}, {}, {}},
        {"49_man_of_the_people", TASKS, {}, 0, {{0x25620DC8, 300}}, {}, {}},
        {"50_victory_lies_in_preparation", ITEMS, {0x2E09583C, 0x2E095802, 0x2E095826, 0xB2186F1D, 0x55308E81, 0x55308EA6, 0x61D961DE, 0x6621BE50, 0x6621BE58}, 9, {}, {0x38}, {}},
    };
    g_missions = new std::set<uint32_t>();
    g_items = new std::set<uint32_t>();
    g_glyphs = new std::set<uint32_t>();
    g_events = new std::set<uint32_t>();
    g_tasks = new std::map<uint32_t, uint32_t>();
    g_knownMissions = new std::set<uint32_t>();
    g_knownItems = new std::set<uint32_t>();
    g_knownTasks = new std::set<uint32_t>();
    for (const auto& r : *g_rules) {
        if (r.kind == MISSIONS) g_knownMissions->insert(r.ids.begin(), r.ids.end());
        if (r.kind == ITEMS) g_knownItems->insert(r.ids.begin(), r.ids.end());
        for (const auto& t : r.tasks) g_knownTasks->insert(t.id);
    }
}

static bool WriteLine(const char* fields) {
    wchar_t dir[MAX_PATH] = {}, path[MAX_PATH] = {};
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", dir, MAX_PATH - 64);
    if (!n || n >= MAX_PATH - 64) return false;
    std::swprintf(path, MAX_PATH, L"%ls\\LegacyAchievements", dir);
    CreateDirectoryW(path, nullptr);
    std::swprintf(path, MAX_PATH, L"%ls\\LegacyAchievements\\ac2_33230_events.jsonl", dir);
    char line[512];
    int len = std::snprintf(line, sizeof(line), "{\"appid\":33230,\"pid\":%lu,%s}\n",
                            static_cast<unsigned long>(GetCurrentProcessId()), fields);
    if (len <= 0 || len >= static_cast<int>(sizeof(line))) return false;
    HANDLE f = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (f == INVALID_HANDLE_VALUE) return false;
    DWORD written = 0;
    bool ok = WriteFile(f, line, static_cast<DWORD>(len), &written, nullptr) && written == static_cast<DWORD>(len);
    CloseHandle(f);
    return ok;
}

struct Lock {
    DWORD error;
    Lock() : error(GetLastError()) { EnterCriticalSection(&g_lock); }
    ~Lock() { LeaveCriticalSection(&g_lock); SetLastError(error); }
};

static bool ContainsAll(const std::vector<uint32_t>& ids, const std::set<uint32_t>& s) {
    if (ids.empty()) return false;
    for (uint32_t id : ids) if (!s.count(id)) return false;
    return true;
}

static void Evaluate() {
    for (size_t i = 0; i < g_rules->size() && i < 50; ++i) {
        if (g_done[i]) continue;
        const Rule& r = (*g_rules)[i];
        bool ok = false;
        for (uint32_t e : r.anyEvents) if (g_events->count(e)) ok = true;
        if (ContainsAll(r.allEvents, *g_events)) ok = true;
        if (i == 24 && g_noHitter) ok = true;
        uint32_t count = 0;
        switch (r.kind) {
        case MISSIONS:
            for (uint32_t id : r.ids) if (g_missions->count(id)) ++count;
            break;
        case ITEMS:
            for (uint32_t id : r.ids) if (g_items->count(id)) ++count;
            break;
        case GLYPHS:
            count = static_cast<uint32_t>(g_glyphs->size());
            break;
        case TASKS: {
            bool all = !r.tasks.empty();
            for (const auto& t : r.tasks) {
                auto it = g_tasks->find(t.id);
                if (it == g_tasks->end() || it->second < t.minimum) all = false;
            }
            if (all) ok = true;
            break;
        }
        case EVENTS:
            break;
        }
        if (r.minimum && count >= r.minimum) ok = true;
        if (ok) {
            char fields[256];
            std::snprintf(fields, sizeof(fields), "\"type\":\"achievement\",\"slug\":\"%s\"", r.slug);
            if (WriteLine(fields)) g_done[i] = true;
        }
    }
}

typedef uint32_t(__thiscall* ObjectId)(void*, void*, uint32_t, uint32_t);
static uint32_t GetId(void* object) {
    return reinterpret_cast<ObjectId>(0x014A6160)(reinterpret_cast<void*>(0x0223E000), object, 0, 1);
}

typedef void(__thiscall* NotifyFn)(void*, void*);
typedef void(__cdecl* EventFn)(uint32_t, uint32_t);
typedef void(__cdecl* EntityEventFn)(void*, uint32_t, uint32_t);
typedef void(__thiscall* MissionFn)(void*);
static NotifyFn g_notify = nullptr;
static EventFn g_event = nullptr;
static EntityEventFn g_entityEvent = nullptr;
static MissionFn g_mission = nullptr;

static void __fastcall HookNotify(void* self, void*, void* outputs) {
    uint32_t obj[16] = {};
    if (ReadMem(reinterpret_cast<uintptr_t>(self), obj, sizeof(obj)) &&
        obj[0] == 0x01CE1550 && obj[3] == 3) {
        uint32_t id = GetId(self);
        Lock lock;
        if (g_knownTasks->count(id)) {
            char fields[192];
            std::snprintf(fields, sizeof(fields),
                          "\"type\":\"accomplishment\",\"id\":%lu,\"state\":3,\"count\":%lu",
                          static_cast<unsigned long>(id), static_cast<unsigned long>(obj[6]));
            if (WriteLine(fields)) {
                auto it = g_tasks->find(id);
                if (it == g_tasks->end() || it->second < obj[6]) (*g_tasks)[id] = obj[6];
                Evaluate();
            }
        }
    }
    g_notify(self, outputs);
}

static bool RelevantEvent(uint32_t e) {
    switch (e) {
    case 0x03: case 0x04: case 0x31: case 0x32:
    case 0x29: case 0x2A: case 0x2B: case 0x2C:
    case 0x2E: case 0x2F: case 0x30:
    case 0x33: case 0x34: case 0x35: case 0x36: case 0x37:
    case 0x38: case 0x39: case 0x3A: case 0x3B:
    case 0x3D: case 0x3E: case 0x3F:
    case 0x40: case 0x41: case 0x42: case 0x43: case 0x44:
    case 0x45: case 0x46: case 0x48:
        return true;
    default:
        return false;
    }
}

static void RecordEvent(uint32_t e, uint32_t data, bool entity) {
    if (!RelevantEvent(e)) return;
    Lock lock;
    bool conflict = e == 0x03 || e == 0x04 || e == 0x31 || e == 0x32;
    if (conflict) {
        if (e == 0x03) { g_conflict = true; g_hit = false; g_streak = 0; }
        else if (e == 0x04) { g_conflict = false; g_hit = false; g_streak = 0; }
        else if (e == 0x32) { g_hit = true; g_streak = 0; }
        else if (g_conflict && !g_hit) {
            if (++g_streak >= 10) g_noHitter = true;
        }
    } else if (g_events->count(e) && e != 0x33 && e != 0x34 && e != 0x35) {
        Evaluate();
        return;
    }
    char fields[192];
    std::snprintf(fields, sizeof(fields), "\"type\":\"aae\",\"aae\":%lu,\"data\":%lu,\"entity\":%s",
                  static_cast<unsigned long>(e), static_cast<unsigned long>(data), entity ? "true" : "false");
    WriteLine(fields);
    if (!conflict) g_events->insert(e);
    Evaluate();
}

static void __cdecl HookEvent(uint32_t e, uint32_t data) {
    g_event(e, data);
    RecordEvent(e, data, false);
}

static bool IsPlayer(void* entity) {
    uint32_t p = R(0x02210AC0);
    if (!p || !entity) return false;
    p = R(p + 0x4C);
    if (!p) return false;
    uint32_t a = R(p + 0x53C);
    if (!a) return false;
    uint32_t c = R(a + 4);
    uint32_t t = R(0x0223DBC0);
    if (!c || !t) return false;
    uint32_t index = R(t + 0x24);
    uint32_t player = R(static_cast<uintptr_t>(c) + static_cast<uintptr_t>(index) * 4);
    return player != 0 && player == reinterpret_cast<uintptr_t>(entity);
}

static void __cdecl HookEntityEvent(void* entity, uint32_t e, uint32_t data) {
    bool player = RelevantEvent(e) && IsPlayer(entity);
    g_entityEvent(entity, e, data);
    if (player) RecordEvent(e, data, true);
}

static void RecordMission(uint32_t id) {
    Lock lock;
    if (!g_knownMissions->count(id) || g_missions->count(id)) return;
    char fields[128];
    std::snprintf(fields, sizeof(fields), "\"type\":\"mission\",\"id\":%lu", static_cast<unsigned long>(id));
    if (WriteLine(fields)) {
        g_missions->insert(id);
        Evaluate();
    }
}

static void __fastcall HookMission(void* self, void*) {
    uint8_t skip1 = 0, skip2 = 0;
    ReadMem(0x0221200C, &skip1, 1);
    ReadMem(0x0221200D, &skip2, 1);
    g_mission(self);
    if (!skip1 && !skip2 && R(reinterpret_cast<uintptr_t>(self) + 0x18) == 6) {
        uint32_t id = GetId(self);
        RecordMission(id);
    }
}

static void PollProgress() {
    uint32_t mgr = R(0x022134BC);
    if (mgr && R(mgr) == 0x01DA7268) {
        uint32_t arr[2] = {};
        if (ReadMem(mgr + 0x30, arr, sizeof(arr))) {
            uint32_t count = (arr[1] >> 16) & 0x3FFF;
            if (arr[0] && count && count <= 8192) {
                std::vector<uint32_t> items(count);
                if (ReadMem(arr[0], items.data(), count * sizeof(uint32_t))) {
                    Lock lock;
                    for (uint32_t id : items) {
                        if (!g_knownItems->count(id) || g_items->count(id)) continue;
                        char fields[128];
                        std::snprintf(fields, sizeof(fields), "\"type\":\"item\",\"id\":%lu",
                                      static_cast<unsigned long>(id));
                        if (WriteLine(fields)) g_items->insert(id);
                    }
                    Evaluate();
                }
            }
        }
    }

    // The glyph manager address is taken from the Steam executable's own instruction.
    uint32_t glyphMgr = R(0x0222C2E0);
    if (glyphMgr) {
        uint32_t arr[2] = {};
        if (ReadMem(glyphMgr + 0x28, arr, sizeof(arr))) {
            uint32_t count = (arr[1] >> 16) & 0x3FFF;
            if (arr[0] && count <= 20) {
                Lock lock;
                for (uint32_t i = 0; i < count; ++i) {
                    if (g_glyphs->count(i)) continue;
                    uint32_t slot = R(arr[0] + i * 4);
                    uint32_t handle[3] = {};
                    if (!slot || !ReadMem(slot, handle, sizeof(handle)) || !(handle[2] & 0x80000000)) continue;
                    uint8_t flags = 0;
                    if (!ReadMem(handle[0] + 0x44, &flags, 1) || !(flags & 2)) continue;
                    char fields[128];
                    std::snprintf(fields, sizeof(fields), "\"type\":\"glyph\",\"index\":%lu,\"solved\":true",
                                  static_cast<unsigned long>(i));
                    if (WriteLine(fields)) g_glyphs->insert(i);
                }
                Evaluate();
            }
        }
    }
}

// ---- installation ----
struct Hook {
    uintptr_t address;
    uint8_t bytes[24];
    size_t stolen;
    bool relativeCall;
    void* detour;
    void** original;
};

static Hook g_hooks[] = {
    {0x008FF570, {0x55, 0x8B, 0xEC, 0x53, 0x56, 0x57, 0x8B, 0x7D, 0x08, 0x0F, 0xB7, 0x47, 0x06, 0x8B, 0x37, 0x25, 0xFF, 0x3F, 0x00, 0x00, 0x8B, 0xD9, 0x8D, 0x0C}, 6, false, reinterpret_cast<void*>(&HookNotify), reinterpret_cast<void**>(&g_notify)},
    {0x00AE2E70, {0x55, 0x8B, 0xEC, 0x56, 0xE8, 0xD7, 0xFD, 0xFF, 0xFF, 0x8B, 0x4D, 0x0C, 0x8B, 0xF0, 0x8B, 0x45, 0x08, 0x89, 0x46, 0x08, 0x89, 0x4E, 0x0C, 0xE8}, 9, true, reinterpret_cast<void*>(&HookEvent), reinterpret_cast<void**>(&g_event)},
    {0x00AE2EA0, {0x55, 0x8B, 0xEC, 0x56, 0xE8, 0x07, 0x96, 0x94, 0xFF, 0x8B, 0xF0, 0x85, 0xF6, 0x74, 0x37, 0x8B, 0xCE, 0xE8, 0x4A, 0x74, 0x95, 0xFF, 0x85, 0xC0}, 9, true, reinterpret_cast<void*>(&HookEntityEvent), reinterpret_cast<void**>(&g_entityEvent)},
    {0x005D1D00, {0x55, 0x8B, 0xEC, 0x6A, 0xFF, 0x68, 0xB0, 0x23, 0xB9, 0x01, 0x64, 0xA1, 0x00, 0x00, 0x00, 0x00, 0x50, 0x64, 0x89, 0x25, 0x00, 0x00, 0x00, 0x00}, 5, false, reinterpret_cast<void*>(&HookMission), reinterpret_cast<void**>(&g_mission)},
};
static constexpr size_t kHookCount = sizeof(g_hooks) / sizeof(g_hooks[0]);

static bool SupportedHeader() {
    if (reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr)) != BASE) return false;
    wchar_t path[MAX_PATH] = {};
    DWORD n = GetModuleFileNameW(nullptr, path, MAX_PATH);
    if (!n || n >= MAX_PATH) return false;
    const wchar_t* name = std::wcsrchr(path, L'\\');
    name = name ? name + 1 : path;
    if (_wcsicmp(name, L"AssassinsCreedIIGame.exe") != 0) return false;
    IMAGE_DOS_HEADER dos = {};
    IMAGE_NT_HEADERS32 nt = {};
    if (!ReadMem(BASE, &dos, sizeof(dos)) || dos.e_magic != IMAGE_DOS_SIGNATURE) return false;
    if (dos.e_lfanew <= 0 || dos.e_lfanew > 0x1000) return false;
    if (!ReadMem(BASE + dos.e_lfanew, &nt, sizeof(nt))) return false;
    return nt.Signature == IMAGE_NT_SIGNATURE && nt.FileHeader.Machine == IMAGE_FILE_MACHINE_I386 &&
           nt.FileHeader.TimeDateStamp == TIMESTAMP && nt.OptionalHeader.Magic == IMAGE_NT_OPTIONAL_HDR32_MAGIC &&
           nt.OptionalHeader.ImageBase == BASE && nt.OptionalHeader.SizeOfImage == IMAGE_SIZE;
}

static bool SignaturesMatch() {
    for (const auto& h : g_hooks)
        if (!Matches(h.address, h.bytes, sizeof(h.bytes))) return false;
    static const uint8_t idBytes[] = {0x55, 0x8B, 0xEC, 0x64, 0xA1, 0x00, 0x00, 0x00, 0x00, 0x6A, 0xFF, 0x68, 0x98, 0xEA, 0xC7, 0x01, 0x50, 0x64, 0x89, 0x25, 0x00, 0x00, 0x00, 0x00};
    static const uint8_t glyphBytes[] = {0x8A,0x49,0x61,0x80,0xE1,0x1F,0x76,0x7D,0xA1,0xE0,0xC2,0x22,0x02,0x0F,0xB7,0x50,0x2E};
    return Matches(0x014A6160, idBytes, sizeof(idBytes)) &&
           Matches(0x00D57CA2, glyphBytes, sizeof(glyphBytes)) &&
           R(0x00414A55) == 0x01CA6FC8;
}

static void Jump(uint8_t* at, uintptr_t from, uintptr_t to) {
    at[0] = 0xE9;
    uint32_t rel = static_cast<uint32_t>(to - (from + 5));
    std::memcpy(at + 1, &rel, 4);
}

static bool InstallHooks() {
    uint8_t* tramp = static_cast<uint8_t*>(VirtualAlloc(nullptr, 4096, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE));
    if (!tramp) return false;
    for (size_t i = 0; i < kHookCount; ++i) {
        Hook& h = g_hooks[i];
        uint8_t* t = tramp + i * 32;
        std::memcpy(t, h.bytes, h.stolen);
        if (h.relativeCall) {
            uint32_t rel = 0;
            std::memcpy(&rel, h.bytes + 5, 4);
            uintptr_t target = h.address + 9 + rel;
            uint32_t adjusted = static_cast<uint32_t>(target - (reinterpret_cast<uintptr_t>(t) + 9));
            std::memcpy(t + 5, &adjusted, 4);
        }
        Jump(t + h.stolen, reinterpret_cast<uintptr_t>(t + h.stolen), h.address + h.stolen);
        *h.original = t;
    }
    DWORD old = 0;
    if (!VirtualProtect(tramp, 4096, PAGE_EXECUTE_READ, &old)) {
        VirtualFree(tramp, 0, MEM_RELEASE);
        return false;
    }
    FlushInstructionCache(GetCurrentProcess(), tramp, 4096);

    HANDLE threads[512] = {};
    size_t threadCount = 0;
    for (int attempt = 0; attempt < 20; ++attempt) {
        HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
        if (snap == INVALID_HANDLE_VALUE) break;
        THREADENTRY32 te = {};
        te.dwSize = sizeof(te);
        bool safe = true;
        threadCount = 0;
        if (Thread32First(snap, &te)) {
            do {
                if (te.th32OwnerProcessID != GetCurrentProcessId() || te.th32ThreadID == GetCurrentThreadId()) continue;
                HANDLE th = OpenThread(THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_QUERY_INFORMATION,
                                       FALSE, te.th32ThreadID);
                if (!th) {
                    if (GetLastError() != ERROR_INVALID_PARAMETER) safe = false;
                    continue;
                }
                if (threadCount == 512) { CloseHandle(th); safe = false; break; }
                if (SuspendThread(th) == static_cast<DWORD>(-1)) {
                    DWORD code = 0;
                    if (!GetExitCodeThread(th, &code) || code == STILL_ACTIVE) safe = false;
                    CloseHandle(th);
                    continue;
                }
                threads[threadCount++] = th;
                CONTEXT ctx = {};
                ctx.ContextFlags = CONTEXT_CONTROL;
                if (!GetThreadContext(th, &ctx)) safe = false;
                else {
                    for (const auto& h : g_hooks)
                        if (ctx.Eip >= h.address && ctx.Eip < h.address + h.stolen) safe = false;
                }
            } while (Thread32Next(snap, &te));
        } else safe = false;
        CloseHandle(snap);

        bool installed = false;
        bool changed = !SignaturesMatch();
        if (safe && !changed) {
            DWORD protect[kHookCount] = {};
            size_t writable = 0;
            for (; writable < kHookCount; ++writable) {
                if (!VirtualProtect(reinterpret_cast<void*>(g_hooks[writable].address), g_hooks[writable].stolen,
                                    PAGE_EXECUTE_READWRITE, &protect[writable])) break;
            }
            if (writable == kHookCount) {
                for (size_t i = 0; i < kHookCount; ++i) {
                    Hook& h = g_hooks[i];
                    uint8_t patch[16];
                    std::memset(patch, 0x90, sizeof(patch));
                    Jump(patch, h.address, reinterpret_cast<uintptr_t>(h.detour));
                    std::memcpy(reinterpret_cast<void*>(h.address), patch, h.stolen);
                    FlushInstructionCache(GetCurrentProcess(), reinterpret_cast<void*>(h.address), h.stolen);
                }
                installed = true;
            }
            for (size_t i = 0; i < writable; ++i) {
                DWORD ignored = 0;
                VirtualProtect(reinterpret_cast<void*>(g_hooks[i].address), g_hooks[i].stolen, protect[i], &ignored);
            }
        }
        for (size_t i = 0; i < threadCount; ++i) {
            ResumeThread(threads[i]);
            CloseHandle(threads[i]);
        }
        if (installed) return true;
        if (changed) break;
        Sleep(50);
    }
    VirtualFree(tramp, 0, MEM_RELEASE);
    return false;
}

static DWORD WINAPI Worker(void*) {
    // Preload the real multimedia library outside the loader lock.
    InitOnceExecuteOnce(&g_realOnce, LoadReal, nullptr, nullptr);
    if (!SupportedHeader()) return 0;
    // Steam decrypts the game code during startup. Never patch until every signature matches.
    bool ready = false;
    for (int i = 0; i < 1200; ++i) {
        if (SignaturesMatch()) { ready = true; break; }
        Sleep(100);
    }
    if (!ready) return 0;
    HMODULE pinned = nullptr;
    if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
                            reinterpret_cast<LPCWSTR>(&Worker), &pinned)) return 0;
    InitRules();
    if (!InstallHooks()) return 0;
    {
        Lock lock;
        WriteLine("\"type\":\"bridge\",\"status\":\"ready\"");
    }
    for (;;) {
        PollProgress();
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

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_self = instance;
        DisableThreadLibraryCalls(instance);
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
    }
    return TRUE;
}
