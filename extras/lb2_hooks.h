// Generated from the verified Steam runtime dump.
#pragma once
#include <cstdint>
enum SigId {
 S_save,
 S_unlock,
 S_chars,
 S_lookup,
 S_collection,
 S_completion,
 S_party,
 S_death,
 S_death_event,
 S_kill,
 S_flight,
 S_flight_flags,
 S_combo,
 S_combo1,
 S_combo2,
 S_special,
 S_test,
 S_test2,
 S_test_state,
 S_takeover,
 S_takeover2,
 S_takeover_link,
 S_release,
 S_collection_ptr,
 S_COUNT
};
struct SigDef { const char* name; uint32_t address; const char* pattern; uint32_t global; int offset; };
static const SigDef kSigs[S_COUNT]={
 {"save",0x009D56A1,"A1 64 47 39 01 8D 48 1C",0x01394764,1},
 {"unlock",0x008F69BB,"A1 5C 94 39 01 85 C0 75 07",0x0139945C,1},
 {"chars",0x008F3F40,"8B 44 24 04 8B 0D F0 DE 1B 01 50 E8 ?? ?? ?? ?? 85 C0 74 05",0x011BDEF0,6},
 {"lookup",0x0087A7B0,"53 8B 5C 24 08 57 8B F9 85 DB 74 4B",0x00000000,-1},
 {"collection",0x008F6CDA,"57 33 FF 39 3D 20 95 39 01 0F 8E ?? ?? ?? ??",0x01399520,5},
 {"completion",0x00910BD4,"03 D0 66 89 11 8B 0D D8 95 39 01 0F B7 01 8B 1D 28 96 39 01",0x01399628,16},
 {"party",0x00A64BA6,"6A 01 B9 E0 F4 38 01 8B F0 E8 ?? ?? ?? ?? 3B F7",0x0138F4E0,3},
 {"death",0x00A87960,"55 8B EC 83 E4 F0 81 EC B4 00 00 00 A1 10 C0 1B 01 33 C4 89 84 24 B0 00 00 00 53 8B 5D 08",0x00000000,-1},
 {"death_event",0x00A88BE3,"8B 44 24 24 50 C6 83 00 12 00 00 00",0x00000000,-1},
 {"kill",0x0087D400,"6A FF 68 D8 F8 C2 00 64 A1 00 00 00 00 50 83 EC 0C 56 57 A1 10 C0 1B 01 33 C4 50 8D 44 24 18 64 A3 00 00 00 00 8B 7C 24 28",0x00000000,-1},
 {"flight",0x004ECC10,"55 8B EC 83 E4 F0 83 EC 74 A1 10 C0 1B 01 33 C4 89 44 24 70 53 8B D9",0x00000000,-1},
 {"flight_flags",0x004ECD80,"8B 43 44 81 88 F4 02 00 00 00 80 00 00",0x00000000,-1},
 {"combo",0x004F15E0,"55 8B EC 83 E4 F0 6A FF 68 BE 3A C1 00",0x00000000,-1},
 {"combo1",0x004F182F,"83 7D 10 00 74 10 8B 45 08",0x00000000,-1},
 {"combo2",0x004F1AC3,"8B 7D 0C 6A 01 50 57 53",0x00000000,-1},
 {"special",0x00AD9360,"8B 0D A0 DF 1B 01 8B 01 8B 90 24 01 00 00",0x00000000,-1},
 {"test",0x00A9776E,"8B B6 0C 16 00 00 83 7E 04 02",0x00000000,-1},
 {"test2",0x00A4E2C5,"D9 EE D9 5E 58 39 5E 04",0x00000000,-1},
 {"test_state",0x0094B873,"8B B6 0C 16 00 00 85 F6",0x00000000,-1},
 {"takeover",0x00A63B30,"83 EC 14 83 3D 60 2E 1A 01 FF",0x00000000,-1},
 {"takeover2",0x00A64650,"8B 0D 84 DF 1B 01 53 56",0x00000000,-1},
 {"takeover_link",0x00A642ED,"89 BE F0 07 00 00 8B 8F A4 01 00 00",0x00000000,-1},
 {"release",0x00A64B00,"55 8B EC 83 E4 F0 83 EC 64 53 8B 5D 08 56 57 33 FF",0x00000000,-1},
 {"collection_ptr",0x008F6CE9,"A1 1C 95 39 01 55 8B 6C 24 0C",0x0139951C,1},
};
enum HookId {
 H_kill,
 H_combo1,
 H_combo2,
 H_flight,
 H_test,
 H_test2,
 H_serialize,
 H_reset,
 H_select_slot,
 H_clear_slot,
 H_COUNT
};
struct HookDef { const char* name; uint32_t address; uint32_t stolen; bool call; uint32_t target; uint8_t sig[16]; int deps[4]; int ndeps; int call_offset; };
static const HookDef kHookDefs[H_COUNT]={
 {"kill",0x00A88C04,5,true,0x0087D400,{0xE8,0xF7,0x47,0xDF,0xFF},{S_death,S_death_event,S_kill,S_party},4,-1},
 {"combo1",0x004F183D,5,true,0x00AD9360,{0xE8,0x1E,0x7B,0x5E,0x00},{S_combo,S_combo1,S_special,S_party},4,-1},
 {"combo2",0x004F1AD5,5,true,0x00AD9360,{0xE8,0x86,0x78,0x5E,0x00},{S_combo,S_combo2,S_special,S_party},4,-1},
 {"flight",0x004ECD9A,5,false,0x00000000,{0x8B,0x4C,0x24,0x7C,0x5F},{S_flight,S_flight_flags,S_party},3,-1},
 {"test",0x00A9778F,7,false,0x00000000,{0xC7,0x46,0x04,0x02,0x00,0x00,0x00},{S_test,S_test_state,S_party},3,-1},
 {"test2",0x00A4E2E4,8,false,0x00000000,{0x89,0x5E,0x04,0xE8,0xA4,0xD1,0xEF,0xFF},{S_test2,S_test_state,S_party},3,3},
 {"serialize",0x00A59750,6,false,0x00000000,{0x53,0x56,0x8B,0x74,0x24,0x10},{S_save},1,-1},
 {"reset",0x009120B0,7,false,0x00000000,{0x51,0x8B,0x0D,0x6C,0x8F,0x39,0x01},{S_save},1,-1},
 {"select_slot",0x0054D3C0,10,false,0x00000000,{0x8B,0x44,0x24,0x04,0x89,0x81,0x3C,0x01,0x00,0x00},{S_save},1,-1},
 {"clear_slot",0x0054D3E0,10,false,0x00000000,{0xC7,0x81,0x3C,0x01,0x00,0x00,0xFF,0xFF,0xFF,0xFF},{S_save},1,-1},
};
struct ExtraSig { uint32_t address; const char* pattern; };
// Save-slot manager and slot setter/getter.
static const ExtraSig kSlotSigs[]={
 {0x005579A3,"C7 06 3C 98 D1 00 89 35 7C 38 1C 01 89 35 78 38 1C"},
 {0x0054D3C0,"8B 44 24 04 89 81 3C 01 00 00"},
 {0x0054D3E0,"C7 81 3C 01 00 00 FF FF FF FF"},
 {0x00533D10,"8B 81 3C 01 00 00 C3"},
};
