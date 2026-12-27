#pragma once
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
static constexpr int kExportCount = sizeof(kExports)/sizeof(kExports[0]);
__asm__(
 ".text\n.globl _Proxy_CloseDriver\n_Proxy_CloseDriver:\n pushl $0\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_DefDriverProc\n_Proxy_DefDriverProc:\n pushl $1\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_DriverCallback\n_Proxy_DriverCallback:\n pushl $2\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_DrvGetModuleHandle\n_Proxy_DrvGetModuleHandle:\n pushl $3\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_GetDriverModuleHandle\n_Proxy_GetDriverModuleHandle:\n pushl $4\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_NotifyCallbackData\n_Proxy_NotifyCallbackData:\n pushl $5\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_OpenDriver\n_Proxy_OpenDriver:\n pushl $6\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_PlaySound\n_Proxy_PlaySound:\n pushl $7\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_PlaySoundA\n_Proxy_PlaySoundA:\n pushl $8\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_PlaySoundW\n_Proxy_PlaySoundW:\n pushl $9\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_SendDriverMessage\n_Proxy_SendDriverMessage:\n pushl $10\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_WOW32DriverCallback\n_Proxy_WOW32DriverCallback:\n pushl $11\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_WOW32ResolveMultiMediaHandle\n_Proxy_WOW32ResolveMultiMediaHandle:\n pushl $12\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_WOWAppExit\n_Proxy_WOWAppExit:\n pushl $13\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_aux32Message\n_Proxy_aux32Message:\n pushl $14\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_auxGetDevCapsA\n_Proxy_auxGetDevCapsA:\n pushl $15\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_auxGetDevCapsW\n_Proxy_auxGetDevCapsW:\n pushl $16\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_auxGetNumDevs\n_Proxy_auxGetNumDevs:\n pushl $17\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_auxGetVolume\n_Proxy_auxGetVolume:\n pushl $18\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_auxOutMessage\n_Proxy_auxOutMessage:\n pushl $19\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_auxSetVolume\n_Proxy_auxSetVolume:\n pushl $20\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joy32Message\n_Proxy_joy32Message:\n pushl $21\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joyConfigChanged\n_Proxy_joyConfigChanged:\n pushl $22\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joyGetDevCapsA\n_Proxy_joyGetDevCapsA:\n pushl $23\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joyGetDevCapsW\n_Proxy_joyGetDevCapsW:\n pushl $24\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joyGetNumDevs\n_Proxy_joyGetNumDevs:\n pushl $25\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joyGetPos\n_Proxy_joyGetPos:\n pushl $26\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joyGetPosEx\n_Proxy_joyGetPosEx:\n pushl $27\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joyGetThreshold\n_Proxy_joyGetThreshold:\n pushl $28\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joyReleaseCapture\n_Proxy_joyReleaseCapture:\n pushl $29\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joySetCapture\n_Proxy_joySetCapture:\n pushl $30\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_joySetThreshold\n_Proxy_joySetThreshold:\n pushl $31\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mci32Message\n_Proxy_mci32Message:\n pushl $32\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciDriverNotify\n_Proxy_mciDriverNotify:\n pushl $33\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciDriverYield\n_Proxy_mciDriverYield:\n pushl $34\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciExecute\n_Proxy_mciExecute:\n pushl $35\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciFreeCommandResource\n_Proxy_mciFreeCommandResource:\n pushl $36\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciGetCreatorTask\n_Proxy_mciGetCreatorTask:\n pushl $37\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciGetDeviceIDA\n_Proxy_mciGetDeviceIDA:\n pushl $38\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciGetDeviceIDFromElementIDA\n_Proxy_mciGetDeviceIDFromElementIDA:\n pushl $39\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciGetDeviceIDFromElementIDW\n_Proxy_mciGetDeviceIDFromElementIDW:\n pushl $40\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciGetDeviceIDW\n_Proxy_mciGetDeviceIDW:\n pushl $41\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciGetDriverData\n_Proxy_mciGetDriverData:\n pushl $42\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciGetErrorStringA\n_Proxy_mciGetErrorStringA:\n pushl $43\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciGetErrorStringW\n_Proxy_mciGetErrorStringW:\n pushl $44\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciGetYieldProc\n_Proxy_mciGetYieldProc:\n pushl $45\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciLoadCommandResource\n_Proxy_mciLoadCommandResource:\n pushl $46\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciSendCommandA\n_Proxy_mciSendCommandA:\n pushl $47\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciSendCommandW\n_Proxy_mciSendCommandW:\n pushl $48\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciSendStringA\n_Proxy_mciSendStringA:\n pushl $49\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciSendStringW\n_Proxy_mciSendStringW:\n pushl $50\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciSetDriverData\n_Proxy_mciSetDriverData:\n pushl $51\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mciSetYieldProc\n_Proxy_mciSetYieldProc:\n pushl $52\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mid32Message\n_Proxy_mid32Message:\n pushl $53\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiConnect\n_Proxy_midiConnect:\n pushl $54\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiDisconnect\n_Proxy_midiDisconnect:\n pushl $55\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInAddBuffer\n_Proxy_midiInAddBuffer:\n pushl $56\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInClose\n_Proxy_midiInClose:\n pushl $57\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInGetDevCapsA\n_Proxy_midiInGetDevCapsA:\n pushl $58\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInGetDevCapsW\n_Proxy_midiInGetDevCapsW:\n pushl $59\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInGetErrorTextA\n_Proxy_midiInGetErrorTextA:\n pushl $60\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInGetErrorTextW\n_Proxy_midiInGetErrorTextW:\n pushl $61\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInGetID\n_Proxy_midiInGetID:\n pushl $62\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInGetNumDevs\n_Proxy_midiInGetNumDevs:\n pushl $63\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInMessage\n_Proxy_midiInMessage:\n pushl $64\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInOpen\n_Proxy_midiInOpen:\n pushl $65\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInPrepareHeader\n_Proxy_midiInPrepareHeader:\n pushl $66\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInReset\n_Proxy_midiInReset:\n pushl $67\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInStart\n_Proxy_midiInStart:\n pushl $68\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInStop\n_Proxy_midiInStop:\n pushl $69\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiInUnprepareHeader\n_Proxy_midiInUnprepareHeader:\n pushl $70\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutCacheDrumPatches\n_Proxy_midiOutCacheDrumPatches:\n pushl $71\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutCachePatches\n_Proxy_midiOutCachePatches:\n pushl $72\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutClose\n_Proxy_midiOutClose:\n pushl $73\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutGetDevCapsA\n_Proxy_midiOutGetDevCapsA:\n pushl $74\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutGetDevCapsW\n_Proxy_midiOutGetDevCapsW:\n pushl $75\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutGetErrorTextA\n_Proxy_midiOutGetErrorTextA:\n pushl $76\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutGetErrorTextW\n_Proxy_midiOutGetErrorTextW:\n pushl $77\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutGetID\n_Proxy_midiOutGetID:\n pushl $78\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutGetNumDevs\n_Proxy_midiOutGetNumDevs:\n pushl $79\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutGetVolume\n_Proxy_midiOutGetVolume:\n pushl $80\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutLongMsg\n_Proxy_midiOutLongMsg:\n pushl $81\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutMessage\n_Proxy_midiOutMessage:\n pushl $82\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutOpen\n_Proxy_midiOutOpen:\n pushl $83\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutPrepareHeader\n_Proxy_midiOutPrepareHeader:\n pushl $84\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutReset\n_Proxy_midiOutReset:\n pushl $85\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutSetVolume\n_Proxy_midiOutSetVolume:\n pushl $86\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutShortMsg\n_Proxy_midiOutShortMsg:\n pushl $87\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiOutUnprepareHeader\n_Proxy_midiOutUnprepareHeader:\n pushl $88\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiStreamClose\n_Proxy_midiStreamClose:\n pushl $89\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiStreamOpen\n_Proxy_midiStreamOpen:\n pushl $90\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiStreamOut\n_Proxy_midiStreamOut:\n pushl $91\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiStreamPause\n_Proxy_midiStreamPause:\n pushl $92\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiStreamPosition\n_Proxy_midiStreamPosition:\n pushl $93\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiStreamProperty\n_Proxy_midiStreamProperty:\n pushl $94\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiStreamRestart\n_Proxy_midiStreamRestart:\n pushl $95\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_midiStreamStop\n_Proxy_midiStreamStop:\n pushl $96\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerClose\n_Proxy_mixerClose:\n pushl $97\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerGetControlDetailsA\n_Proxy_mixerGetControlDetailsA:\n pushl $98\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerGetControlDetailsW\n_Proxy_mixerGetControlDetailsW:\n pushl $99\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerGetDevCapsA\n_Proxy_mixerGetDevCapsA:\n pushl $100\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerGetDevCapsW\n_Proxy_mixerGetDevCapsW:\n pushl $101\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerGetID\n_Proxy_mixerGetID:\n pushl $102\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerGetLineControlsA\n_Proxy_mixerGetLineControlsA:\n pushl $103\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerGetLineControlsW\n_Proxy_mixerGetLineControlsW:\n pushl $104\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerGetLineInfoA\n_Proxy_mixerGetLineInfoA:\n pushl $105\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerGetLineInfoW\n_Proxy_mixerGetLineInfoW:\n pushl $106\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerGetNumDevs\n_Proxy_mixerGetNumDevs:\n pushl $107\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerMessage\n_Proxy_mixerMessage:\n pushl $108\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerOpen\n_Proxy_mixerOpen:\n pushl $109\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mixerSetControlDetails\n_Proxy_mixerSetControlDetails:\n pushl $110\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmDrvInstall\n_Proxy_mmDrvInstall:\n pushl $111\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmGetCurrentTask\n_Proxy_mmGetCurrentTask:\n pushl $112\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioAdvance\n_Proxy_mmioAdvance:\n pushl $113\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioAscend\n_Proxy_mmioAscend:\n pushl $114\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioClose\n_Proxy_mmioClose:\n pushl $115\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioCreateChunk\n_Proxy_mmioCreateChunk:\n pushl $116\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioDescend\n_Proxy_mmioDescend:\n pushl $117\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioFlush\n_Proxy_mmioFlush:\n pushl $118\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioGetInfo\n_Proxy_mmioGetInfo:\n pushl $119\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioInstallIOProcA\n_Proxy_mmioInstallIOProcA:\n pushl $120\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioInstallIOProcW\n_Proxy_mmioInstallIOProcW:\n pushl $121\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioOpenA\n_Proxy_mmioOpenA:\n pushl $122\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioOpenW\n_Proxy_mmioOpenW:\n pushl $123\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioRead\n_Proxy_mmioRead:\n pushl $124\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioRenameA\n_Proxy_mmioRenameA:\n pushl $125\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioRenameW\n_Proxy_mmioRenameW:\n pushl $126\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioSeek\n_Proxy_mmioSeek:\n pushl $127\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioSendMessage\n_Proxy_mmioSendMessage:\n pushl $128\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioSetBuffer\n_Proxy_mmioSetBuffer:\n pushl $129\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioSetInfo\n_Proxy_mmioSetInfo:\n pushl $130\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioStringToFOURCCA\n_Proxy_mmioStringToFOURCCA:\n pushl $131\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioStringToFOURCCW\n_Proxy_mmioStringToFOURCCW:\n pushl $132\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmioWrite\n_Proxy_mmioWrite:\n pushl $133\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmsystemGetVersion\n_Proxy_mmsystemGetVersion:\n pushl $134\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmTaskBlock\n_Proxy_mmTaskBlock:\n pushl $135\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmTaskCreate\n_Proxy_mmTaskCreate:\n pushl $136\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmTaskSignal\n_Proxy_mmTaskSignal:\n pushl $137\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mmTaskYield\n_Proxy_mmTaskYield:\n pushl $138\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mod32Message\n_Proxy_mod32Message:\n pushl $139\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_mxd32Message\n_Proxy_mxd32Message:\n pushl $140\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_sndPlaySoundA\n_Proxy_sndPlaySoundA:\n pushl $141\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_sndPlaySoundW\n_Proxy_sndPlaySoundW:\n pushl $142\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_tid32Message\n_Proxy_tid32Message:\n pushl $143\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_timeBeginPeriod\n_Proxy_timeBeginPeriod:\n pushl $144\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_timeEndPeriod\n_Proxy_timeEndPeriod:\n pushl $145\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_timeGetDevCaps\n_Proxy_timeGetDevCaps:\n pushl $146\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_timeGetSystemTime\n_Proxy_timeGetSystemTime:\n pushl $147\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_timeGetTime\n_Proxy_timeGetTime:\n pushl $148\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_timeKillEvent\n_Proxy_timeKillEvent:\n pushl $149\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_timeSetEvent\n_Proxy_timeSetEvent:\n pushl $150\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInAddBuffer\n_Proxy_waveInAddBuffer:\n pushl $151\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInClose\n_Proxy_waveInClose:\n pushl $152\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInGetDevCapsA\n_Proxy_waveInGetDevCapsA:\n pushl $153\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInGetDevCapsW\n_Proxy_waveInGetDevCapsW:\n pushl $154\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInGetErrorTextA\n_Proxy_waveInGetErrorTextA:\n pushl $155\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInGetErrorTextW\n_Proxy_waveInGetErrorTextW:\n pushl $156\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInGetID\n_Proxy_waveInGetID:\n pushl $157\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInGetNumDevs\n_Proxy_waveInGetNumDevs:\n pushl $158\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInGetPosition\n_Proxy_waveInGetPosition:\n pushl $159\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInMessage\n_Proxy_waveInMessage:\n pushl $160\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInOpen\n_Proxy_waveInOpen:\n pushl $161\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInPrepareHeader\n_Proxy_waveInPrepareHeader:\n pushl $162\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInReset\n_Proxy_waveInReset:\n pushl $163\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInStart\n_Proxy_waveInStart:\n pushl $164\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInStop\n_Proxy_waveInStop:\n pushl $165\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveInUnprepareHeader\n_Proxy_waveInUnprepareHeader:\n pushl $166\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutBreakLoop\n_Proxy_waveOutBreakLoop:\n pushl $167\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutClose\n_Proxy_waveOutClose:\n pushl $168\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutGetDevCapsA\n_Proxy_waveOutGetDevCapsA:\n pushl $169\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutGetDevCapsW\n_Proxy_waveOutGetDevCapsW:\n pushl $170\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutGetErrorTextA\n_Proxy_waveOutGetErrorTextA:\n pushl $171\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutGetErrorTextW\n_Proxy_waveOutGetErrorTextW:\n pushl $172\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutGetID\n_Proxy_waveOutGetID:\n pushl $173\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutGetNumDevs\n_Proxy_waveOutGetNumDevs:\n pushl $174\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutGetPitch\n_Proxy_waveOutGetPitch:\n pushl $175\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutGetPlaybackRate\n_Proxy_waveOutGetPlaybackRate:\n pushl $176\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutGetPosition\n_Proxy_waveOutGetPosition:\n pushl $177\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutGetVolume\n_Proxy_waveOutGetVolume:\n pushl $178\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutMessage\n_Proxy_waveOutMessage:\n pushl $179\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutOpen\n_Proxy_waveOutOpen:\n pushl $180\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutPause\n_Proxy_waveOutPause:\n pushl $181\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutPrepareHeader\n_Proxy_waveOutPrepareHeader:\n pushl $182\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutReset\n_Proxy_waveOutReset:\n pushl $183\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutRestart\n_Proxy_waveOutRestart:\n pushl $184\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutSetPitch\n_Proxy_waveOutSetPitch:\n pushl $185\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutSetPlaybackRate\n_Proxy_waveOutSetPlaybackRate:\n pushl $186\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutSetVolume\n_Proxy_waveOutSetVolume:\n pushl $187\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutUnprepareHeader\n_Proxy_waveOutUnprepareHeader:\n pushl $188\n jmp _TraProxyCommon\n"
 ".text\n.globl _Proxy_waveOutWrite\n_Proxy_waveOutWrite:\n pushl $189\n jmp _TraProxyCommon\n"
);
