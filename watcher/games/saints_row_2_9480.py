r"""Saints Row 2 (Steam AppID 9480) adapter.

Read-only parser for %LOCALAPPDATA%\THQ\Saints Row 2\*.bbsave and profile.dat,
plus a read-only SR2_pc.exe memory poller for live mid-gameplay unlocks.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import re
import struct
import sys
import time
import zlib
from pathlib import Path
from typing import Any

from .base import GameAdapter

APPID = 9480
SAVE_SIZE = 0x3AB58
SAVE_STRUCT_SIZE = 0x3AC00
SAVE_VERSION = 108
PROFILE_SIZE = 1966
PREFERRED_IMAGE_BASE = 0x00400000
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
READ_ONLY_ACCESS = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010

RULES = {'welcome-back': {'type': 'missions',
                  'missions': ['tss01', 'tss02', 'tss03', 'tss04', 'sh_tss_caverns'],
                  'hashes': ['0xADF7A9BD', '0x34FEF807', '0x43F9C891', '0xDD9D5D32', '0xFC271908']},
 'seppuku': {'type': 'missions',
             'missions': ['rn01',
                          'rn02',
                          'rn03',
                          'rn04',
                          'rn05',
                          'rn06',
                          'rn07',
                          'rn08',
                          'rn09',
                          'rn10',
                          'rn11'],
             'hashes': ['0x0DE7B8F4',
                        '0x94EEE94E',
                        '0xE3E9D9D8',
                        '0x7D8D4C7B',
                        '0x0A8A7CED',
                        '0x93832D57',
                        '0xE4841DC1',
                        '0x743B0050',
                        '0x033C30C6',
                        '0x63FBB923',
                        '0x14FC89B5']},
 'brothers-keeper': {'type': 'missions',
                     'missions': ['bh01',
                                  'bh02',
                                  'bh03',
                                  'bh04',
                                  'bh05',
                                  'bh06',
                                  'bh07',
                                  'bh08',
                                  'bh09',
                                  'bh10',
                                  'bh11'],
                     'hashes': ['0x597393D9',
                                '0xC07AC263',
                                '0xB77DF2F5',
                                '0x29196756',
                                '0x5E1E57C0',
                                '0xC717067A',
                                '0xB01036EC',
                                '0x20AF2B7D',
                                '0x57A81BEB',
                                '0x376F920E',
                                '0x4068A298']},
 'remind-me-of-the-babe': {'type': 'missions',
                           'missions': ['ss01',
                                        'ss02',
                                        'ss03',
                                        'ss04',
                                        'ss05',
                                        'ss06',
                                        'ss07',
                                        'ss08',
                                        'ss09',
                                        'ss10',
                                        'ss11'],
                           'hashes': ['0xA1A5EFB2',
                                      '0x38ACBE08',
                                      '0x4FAB8E9E',
                                      '0xD1CF1B3D',
                                      '0xA6C82BAB',
                                      '0x3FC17A11',
                                      '0x48C64A87',
                                      '0xD8795716',
                                      '0xAF7E6780',
                                      '0xCFB9EE65',
                                      '0xB8BEDEF3']},
 'a-brighter-future': {'type': 'missions', 'missions': ['ep04'], 'hashes': ['0xA6FBAD27']},
 'vengeance': {'type': 'missions', 'missions': ['em01'], 'hashes': ['0xC26F698B']},
 'velvet-rope': {'type': 'activities', 'activities': ['crowd_ht', 'crowd_su'], 'levels': 6},
 'demolition-man': {'type': 'activities', 'activities': ['demoderby_un'], 'levels': 6},
 'purple-haze': {'type': 'activities', 'activities': ['drug_ai', 'drug_ht'], 'levels': 6},
 'trickster': {'type': 'activities', 'activities': ['escort_rl', 'escort_un'], 'levels': 6},
 'do-not-talk-about-it': {'type': 'activities', 'activities': ['fight_ar', 'fight_pr'], 'levels': 6},
 'reality-star': {'type': 'activities', 'activities': ['fuzz_pj', 'fuzz_sx'], 'levels': 6},
 'heligood': {'type': 'activities', 'activities': ['heli_br', 'heli_tp'], 'levels': 6},
 'stuntman': {'type': 'activities', 'activities': ['torch_ap', 'torch_dt'], 'levels': 6},
 'ambulance-chaser': {'type': 'activities', 'activities': ['fraud_fc', 'fraud_mu'], 'levels': 6},
 'wrecking-crew': {'type': 'activities', 'activities': ['mayhem_nu', 'mayhem_st'], 'levels': 6},
 'splatster-chief': {'type': 'activities', 'activities': ['sewage_rl', 'sewage_sx'], 'levels': 6},
 'but-it-sure-is-fun': {'type': 'activities', 'activities': ['snatch_ct', 'snatch_dt'], 'levels': 6},
 'crime-lord': {'type': 'activities',
                'activities': ['crowd_ht',
                               'crowd_su',
                               'demoderby_un',
                               'drug_ai',
                               'drug_ht',
                               'escort_rl',
                               'escort_un',
                               'fuzz_pj',
                               'fuzz_sx',
                               'fight_ar',
                               'fight_pr',
                               'heli_br',
                               'heli_tp',
                               'fraud_fc',
                               'fraud_mu',
                               'mayhem_nu',
                               'mayhem_st',
                               'sewage_rl',
                               'sewage_sx',
                               'snatch_ct',
                               'snatch_dt',
                               'torch_ap',
                               'torch_dt'],
                'levels': 6},
 'romeros-hero': {'type': 'activities', 'activities': ['zombie'], 'levels': 1},
 'blue-collar': {'type': 'stats',
                 'stats': {'tow truck - levels completed': 10,
                           'firetruck - levels completed': 10,
                           'ambulance - levels completed': 10,
                           'taxi - levels completed': 10}},
 'duke-of-stilwater': {'type': 'counter', 'counter': 'stunt_jumps', 'at_least': 80},
 'maverick-goose': {'type': 'counter', 'counter': 'barnstorming', 'at_least': 35},
 'hi-fidelity': {'type': 'counter', 'counter': 'cds', 'at_least': 50},
 'all-city': {'type': 'counter', 'counter': 'tags', 'at_least': 50},
 'wheres-my-car': {'type': 'counter', 'counter': 'chop_shops', 'at_least': 5},
 'hello-47': {'type': 'counter', 'counter': 'hitman', 'at_least': 5},
 '2-quick-2-pissed': {'type': 'counter', 'counter': 'races', 'at_least': 27},
 'surfs-up': {'type': 'stats', 'stats': {'vehicle surfing - best rating': 9}, 'value_type': 'u32'},
 'stilwater-welcoming-committee': {'type': 'stats',
                                   'stats': {'mugging - people mugged': 50},
                                   'value_type': 'u32'},
 'im-not-addicted': {'type': 'stats',
                     'stats': {'gambling - total money gambled': 500000},
                     'value_type': 'f32'},
 'aww-nuts': {'type': 'stats', 'stats': {'nut shot - total nut shots': 100}, 'value_type': 'u32'},
 'trash-talker': {'type': 'stats',
                  'stats': {'taunting - total gang members taunted': 50},
                  'value_type': 'u32'},
 'going-the-distance': {'type': 'stats', 'stats': {'throwing - longest distance': 30}, 'value_type': 'f32'},
 'love-thy-neighbor': {'type': 'stats',
                       'stats': {'human shield - total shields taken': 50},
                       'value_type': 'u32'},
 'still-addicted-to-tha-row': {'type': 'stats',
                               'stats': {'time played': 180000},
                               'value_type': 'f32',
                               'save_playtime_fallback': True}}

ACTIVITIES = {'crowd_ht': 3190536793,
 'crowd_su': 1612333397,
 'demoderby_un': 213298731,
 'drug_ai': 2176356014,
 'drug_ht': 863787326,
 'escort_rl': 779444865,
 'escort_un': 2402981226,
 'fuzz_pj': 3788621062,
 'fuzz_sx': 960882573,
 'fight_ar': 4115249108,
 'fight_pr': 2794493124,
 'heli_br': 1957482006,
 'heli_tp': 2251954925,
 'fraud_fc': 2874224228,
 'fraud_mu': 3161539326,
 'mayhem_nu': 139830253,
 'mayhem_st': 2151612263,
 'sewage_rl': 2722467955,
 'sewage_sx': 2709812559,
 'snatch_ct': 4016403362,
 'snatch_dt': 2686772581,
 'torch_ap': 2014158730,
 'torch_dt': 35106774,
 'zombie': 3122903954}

COMPLEX_STATS = frozenset([1, 8, 9, 10, 14, 16, 17, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 44, 47, 49, 51, 53, 55, 57, 60, 64, 69, 72, 75, 95, 105, 124, 125, 126, 129, 130, 131, 157, 160, 162, 163, 164, 165, 166, 167, 168, 169, 170, 171, 175, 178, 192, 195, 197, 274, 275, 276, 277, 278, 279, 397])

CDS = {'cds_sr2_city_01': 4041632833,
 'cds_sr2_city_02': 1777286651,
 'cds_sr2_city_03': 518524269,
 'cds_sr2_city_04': 2156697806,
 'cds_sr2_city_05': 4153124952,
 'cds_sr2_city_06': 1854077410,
 'cds_sr2_city_07': 428198260,
 'cds_sr2_city_08': 2302334181,
 'cds_sr2_city_09': 4265469043,
 'cds_sr2_city_10': 2667212182,
 'cds_sr2_city_11': 3925695744,
 'cds_sr2_city_12': 1895042234,
 'cds_sr2_city_13': 133381164,
 'cds_sr2_city_14': 2576853391,
 'cds_sr2_city_15': 4002453785,
 'cds_sr2_city_16': 2006567075,
 'cds_sr2_city_17': 10418229,
 'cds_sr2_city_18': 2418140580,
 'cds_sr2_city_19': 3878081842,
 'cds_sr2_city_20': 3050782293,
 'cds_sr2_city_21': 3268415171,
 'cds_sr2_city_22': 1540972409,
 'cds_sr2_city_23': 752775151,
 'cds_sr2_city_24': 2998598220,
 'cds_sr2_city_25': 3317549786,
 'cds_sr2_city_26': 1555340128,
 'cds_sr2_city_27': 733195254,
 'cds_sr2_city_28': 3138172519,
 'cds_sr2_city_29': 3423307505,
 'cds_sr2_city_30': 2899054356,
 'cds_sr2_city_31': 3687530370,
 'cds_sr2_city_32': 1120038456,
 'cds_sr2_city_33': 902127278,
 'cds_sr2_city_34': 2879507213,
 'cds_sr2_city_35': 3701930907,
 'cds_sr2_city_36': 1169140257,
 'cds_sr2_city_37': 849910455,
 'cds_sr2_city_38': 2719450918,
 'cds_sr2_city_39': 3574642608,
 'cds_sr2_city_40': 3817707987,
 'cds_sr2_city_41': 2492115269,
 'cds_sr2_city_42': 226752767,
 'cds_sr2_city_43': 2055522409,
 'cds_sr2_city_44': 3839909322,
 'cds_sr2_city_45': 2481417564,
 'cds_sr2_city_46': 183385318,
 'cds_sr2_city_47': 2112425072,
 'cds_sr2_city_48': 3981840865,
 'cds_sr2_city_49': 2589008247,
 'cds_sr2_city_50': 4204177554}

TAGS = {'tagging_spots_spot00': 2384406478,
 'tagging_spots_spot01': 4179105624,
 'tagging_spots_spot02': 1611744994,
 'tagging_spots_spot03': 387348084,
 'tagging_spots_spot04': 2306008023,
 'tagging_spots_spot05': 4269134657,
 'tagging_spots_spot06': 1736213243,
 'tagging_spots_spot07': 276542061,
 'tagging_spots_spot08': 2160373756,
 'tagging_spots_spot09': 4156792682,
 'tagging_spots_spot10': 2533627535,
 'tagging_spots_spot11': 3758302745,
 'tagging_spots_spot12': 2030729123,
 'tagging_spots_spot13': 235751221,
 'tagging_spots_spot14': 2422854294,
 'tagging_spots_spot15': 3882803712,
 'tagging_spots_spot16': 2120725434,
 'tagging_spots_spot17': 157319980,
 'tagging_spots_spot18': 2581569213,
 'tagging_spots_spot19': 4007177771,
 'tagging_spots_spot20': 3156821324,
 'tagging_spots_spot21': 3408819674,
 'tagging_spots_spot22': 1378296928,
 'tagging_spots_spot23': 622859510,
 'tagging_spots_spot24': 3141828949,
 'tagging_spots_spot25': 3426988483,
 'tagging_spots_spot26': 1430970489,
 'tagging_spots_spot27': 575525103,
 'tagging_spots_spot28': 3002256766,
 'tagging_spots_spot29': 3321232872,
 'tagging_spots_spot30': 2771547149,
 'tagging_spots_spot31': 3526706331,
 'tagging_spots_spot32': 1262228769,
 'tagging_spots_spot33': 1010509239,
 'tagging_spots_spot34': 2724179988,
 'tagging_spots_spot35': 3579347074,
 'tagging_spots_spot36': 1280430392,
 'tagging_spots_spot37': 995549614,
 'tagging_spots_spot38': 2884238399,
 'tagging_spots_spot39': 3706637481,
 'tagging_spots_spot40': 3933463242,
 'tagging_spots_spot41': 2641678940,
 'tagging_spots_spot42': 75334630,
 'tagging_spots_spot43': 1937421168,
 'tagging_spots_spot44': 3978176211,
 'tagging_spots_spot45': 2585335365,
 'tagging_spots_spot46': 51398655,
 'tagging_spots_spot47': 1947694953,
 'tagging_spots_spot48': 3836242680,
 'tagging_spots_spot49': 2477742702}

RACES = {'bike_air': 1867437897,
 'bike_ht': 1281654580,
 'bike_mu': 1175763943,
 'bike_tp': 2910774896,
 'bike_un': 1315629650,
 'boat_ht': 942191730,
 'boat_pr': 1397786910,
 'car_air1': 122122078,
 'car_air2': 2655928036,
 'car_dt': 3659348245,
 'car_ht': 1990751769,
 'car_mu': 2094576330,
 'car_nu': 1475731721,
 'car_pj': 247255843,
 'car_sr': 922556598,
 'car_sx': 3593007528,
 'car_tp': 2545086301,
 'heli_dt': 3415592101,
 'heli_mu': 1833977722,
 'heli_sr': 662039814,
 'jetski_cv': 4232926599,
 'jetski_fa': 48833541,
 'jetski_nu': 3505027696,
 'jetski_pr': 2597310476,
 'jetski_sr': 2984412111,
 'plane_air': 3913668986,
 'plane_un': 2528513410}

BASE_ACTIVITIES = frozenset(v for k, v in ACTIVITIES.items() if k != "zombie")


STAT_COUNT = 398
SAVED_COMPLEX = frozenset({8, 9, 10, 95, 105, 129, 130, 131, 157, 160, 162, 175, 178, 192, 195, 197, 397})
FLOAT_STATS = frozenset({"time played", "gambling - total money gambled", "throwing - longest distance"})
TRACKED_STATS = tuple(dict.fromkeys(
    name for rule in RULES.values() if rule["type"] == "stats" for name in rule["stats"]
))
HIDDEN_STATS = tuple(n for n in TRACKED_STATS if n != "time played" and not n.endswith("levels completed"))

# Preferred-image virtual addresses for the Steam PC build (patch 1.2).
VA_MISSION_COUNT = 0x1450384
VA_MISSIONS = 0x27AC860
VA_ACTIVITY_COUNT = 0x279719C
VA_ACTIVITIES = 0x2796E9C
VA_PLAYER = 0x21703D4
VA_RACE_COUNT = 0x2527B2C
VA_RACES = 0x27A5EF8
VA_TAGS = 0x27A3FB4
VA_HITMAN = 0xEA1214
VA_CHOP = 0x140B178
VA_STATS = 0x1452BE0
VA_STAT_COUNT = 0x2527CE8
VA_STAT_NAMES = 0xE94F90
VA_STAT_TYPES = 0x27DA820
VA_GAME_LOADED = 0xE94D3E
VA_MENU_STATE = 0xEBE860
VA_PDB = 0xE66958
PDB_PATH = b"g:\\Projects\\SaintsRow\\sr2\\main\\code\\SR2___Win32_Final\\SR2_pc_final.pdb"

KNOWN_STATS = {
    0: "time played", 1: "percent complete", 28: "missions completed",
    157: "ambulance - levels completed", 160: "firetruck - levels completed",
    175: "taxi - levels completed", 178: "tow truck - levels completed",
}


def name_hash(name: str) -> int:
    return zlib.crc32(name.lower().encode("ascii"), 0xFFFFFFFF) ^ 0xFFFFFFFF


def checksum(data: bytes) -> int:
    return zlib.crc32(data[4:] + bytes(SAVE_STRUCT_SIZE - len(data)), 0xFFFFFFFF) ^ 0xFFFFFFFF


def _load_catalog() -> dict[str, dict[str, Any]]:
    p = Path(__file__).resolve().parents[2] / "data" / "9480.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


CATALOG = _load_catalog()


def _u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def _records(raw: bytes, stride: int, label: str) -> dict[int, bytes]:
    out: dict[int, bytes] = {}
    for i in range(0, len(raw), stride):
        rec = raw[i:i + stride]
        key = _u32(rec, 0)
        if key in out:
            raise ValueError(f"Duplicate {label} record")
        out[key] = rec
    return out


def _activities(raw: bytes) -> dict[int, tuple[int, int]]:
    out = {}
    for key, rec in _records(raw, 12, "activity").items():
        levels, mask = _u32(rec, 4), rec[8]
        if key in BASE_ACTIVITIES:
            if levels > 8 or mask != (1 << levels) - 1:
                raise ValueError("Inconsistent activity progress")
        out[key] = (levels, mask)
    return out


def parse_save_bytes(data: bytes) -> dict[str, Any]:
    if len(data) not in (SAVE_SIZE, SAVE_STRUCT_SIZE):
        raise ValueError("Invalid Saints Row 2 save size")
    if _u32(data, 4) != SAVE_VERSION or _u32(data, 8) != 0xFA0:
        raise ValueError("Unsupported Saints Row 2 save version")
    if data[0xC:0x15] != b"sr2_city\x00":
        raise ValueError("Invalid Saints Row 2 save zone")
    if _u32(data, 0) != checksum(data):
        raise ValueError("Saints Row 2 save checksum mismatch")
    completion = struct.unpack_from("<i", data, 0x78)[0]
    if not 0 <= completion <= 100:
        raise ValueError("Invalid completion percentage")

    def array(count_off: int, start: int, stride: int, capacity: int, label: str) -> bytes:
        n = _u32(data, count_off)
        if n > capacity:
            raise ValueError(f"Invalid {label} count")
        return data[start:start + n * stride]

    barn, secret, jumps, cd_count = struct.unpack_from("<4I", data, 0x1CC)
    if barn > 1000 or secret > 1000 or jumps > 1000 or cd_count > 50:
        raise ValueError("Invalid collectible count")
    cds = list(struct.unpack_from(f"<{cd_count}I", data, 0x1DC))
    if len(set(cds)) != len(cds):
        raise ValueError("Duplicate CD record")

    missions = {k: v[4] for k, v in _records(array(0x37274, 0x37278, 8, 136, "mission"), 8, "mission").items()}
    activities = _activities(array(0x379BC, 0x376BC, 12, 64, "activity"))
    races = _records(array(0x388C4, 0x388C8, 16, 128, "race"), 16, "race")
    tags = _records(array(0x39894, 0x39898, 8, 100, "tag"), 8, "tag")
    hit = array(0x39C78, 0x39C7C, 8, 5, "hitman")
    chop = array(0x39CA4, 0x39CA8, 2, 8, "chop shop")

    race_done = 0
    for key in RACES.values():
        if key in races:
            medal = _u32(races[key], 4)
            if medal > 4:
                raise ValueError("Invalid race medal")
            race_done += int(medal in (1, 2, 3))

    hit_done = sum(1 for i in range(min(5, len(hit) // 8)) if hit[i * 8] & 1 and hit[i * 8 + 1] & 0x3F == 0x3F)
    chop_done = sum(1 for i in range(min(5, len(chop) // 2)) if chop[i * 2] & 1 and chop[i * 2 + 1] == 0)

    return {
        "kind": "save",
        "checksum_ok": True,
        "completion": completion,
        "playtime": _u32(data, 0x90),
        "missions": missions,
        "activities": activities,
        "counters": {
            "cds": len(set(cds) & set(CDS.values())),
            "stunt_jumps": jumps,
            "barnstorming": barn,
            "tags": sum(1 for k in TAGS.values() if k in tags and tags[k][4] & 1),
            "races": race_done,
            "hitman": hit_done,
            "chop_shops": chop_done,
        },
        "stats": {},
    }


def profile_layout() -> dict[int, tuple[int, int]]:
    """Return serialized statistic id -> (file offset, byte length)."""
    out: dict[int, tuple[int, int]] = {}
    pos = 4
    second = False
    first_end = 4 + 998
    for i in range(STAT_COUNT):
        if i in COMPLEX_STATS and i not in SAVED_COMPLEX:
            continue
        length = 0 if i == 95 else 24 if i == 105 else 1 if i == 189 else 4
        if not second and pos + 1 + length > first_end:
            if pos != first_end:
                raise ValueError("Invalid profile layout")
            pos += 4
            second = True
        out[i] = (pos + 1, length)
        pos += 1 + length
    if pos != PROFILE_SIZE - 4 - 216:
        raise ValueError("Invalid profile layout")
    return out


PROFILE_LAYOUT = profile_layout()


def _decode_stat(raw: bytes, name: str) -> int | float | None:
    if name in FLOAT_STATS:
        value = struct.unpack("<f", raw[:4])[0]
        if not math.isfinite(value) or value < 0 or value > 1e12:
            return None
        return value
    value = struct.unpack("<I", raw[:4])[0]
    if value > 10_000_000:
        return None
    return value


def _valid_mapping(mapping: Any) -> dict[str, int]:
    if not isinstance(mapping, dict):
        return {}
    out: dict[str, int] = {}
    for name, idx in mapping.items():
        if name not in TRACKED_STATS or type(idx) is not int or not 0 <= idx < STAT_COUNT:
            return {}
        if idx not in PROFILE_LAYOUT or PROFILE_LAYOUT[idx][1] != 4:
            return {}
        if idx in KNOWN_STATS and KNOWN_STATS[idx] != name:
            return {}
        if name in KNOWN_STATS.values() and KNOWN_STATS.get(idx) != name:
            return {}
        out[name] = idx
    if len(set(out.values())) != len(out):
        return {}
    return out


def parse_profile_bytes(data: bytes, mapping: dict[str, int] | None = None) -> dict[str, Any]:
    if len(data) != PROFILE_SIZE:
        raise ValueError("Invalid Saints Row 2 profile size")
    pos = 0
    for expected in (998, 740, 216):
        if pos + 4 > len(data) or _u32(data, pos) != expected:
            raise ValueError("Invalid Saints Row 2 profile block")
        pos += 4 + expected
    if pos != len(data):
        raise ValueError("Invalid Saints Row 2 profile size")
    for idx, (off, length) in PROFILE_LAYOUT.items():
        if data[off - 1] != length:
            raise ValueError(f"Invalid profile statistic entry {idx}")

    ids = {name: idx for idx, name in KNOWN_STATS.items() if name in TRACKED_STATS}
    ids.update(_valid_mapping(mapping or {}))
    stats: dict[str, int | float] = {}
    for name, idx in ids.items():
        off, length = PROFILE_LAYOUT[idx]
        value = _decode_stat(data[off:off + length], name)
        if value is not None:
            stats[name] = value
    return {"kind": "profile", "checksum_ok": True, "stats": stats}


def evaluate_state(s: dict[str, Any]) -> dict[str, bool]:
    missions = s.get("missions") or {}
    activities = s.get("activities") or {}
    counters = s.get("counters") or {}
    stats = s.get("stats") or {}
    out: dict[str, bool] = {}
    for slug, rule in RULES.items():
        kind = rule["type"]
        ok = False
        if kind == "missions":
            ok = all(missions.get(name_hash(n), 0) & 0x06 for n in rule["missions"])
        elif kind == "activities":
            need = rule["levels"]
            mask = (1 << need) - 1
            ok = True
            for n in rule["activities"]:
                key = ACTIVITIES[n]
                levels, flags = activities.get(key, (0, 0))
                done = levels >= need and flags & mask == mask
                if slug == "romeros-hero" and missions.get(key, 0) & 0x02:
                    done = True
                if not done:
                    ok = False
                    break
        elif kind == "counter":
            ok = counters.get(rule["counter"], 0) >= rule["at_least"]
        elif kind == "stats":
            ok = all(n in stats and stats[n] >= threshold for n, threshold in rule["stats"].items())
            if not ok and rule.get("save_playtime_fallback"):
                ok = s.get("playtime", 0) >= 180000
        out[slug] = bool(ok)
    return out


def _valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x00010000 <= addr < 0xFFFE0000


def default_cache_path() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".local" / "share"
    return root / "LegacyAchievements" / "saints_row_2_9480_stats.json"


class SaintsRow2MemoryBackend:
    def read_bytes(self, addr: int, size: int) -> bytes | None:
        raise NotImplementedError

    def module_base(self) -> int:
        return PREFERRED_IMAGE_BASE

    def close(self) -> None:
        pass

    @property
    def attached(self) -> bool:
        return True


class WindowsSaintsRow2MemoryBackend(SaintsRow2MemoryBackend):
    """Strictly read-only Windows backend (access mask 0x0410)."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)
        self.handle: int | None = None
        self._base = PREFERRED_IMAGE_BASE
        if sys.platform != "win32":
            return
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.ReadProcessMemory.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k32.ReadProcessMemory.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        self._k32 = k32
        h = k32.OpenProcess(READ_ONLY_ACCESS, 0, self.pid)
        self.handle = int(h) if h else None
        base = _find_module_base(self.pid, "sr2_pc.exe")
        if base:
            self._base = base

    @property
    def attached(self) -> bool:
        return bool(self.handle)

    def module_base(self) -> int:
        return self._base

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        if not self.handle or size <= 0 or not _valid_ptr(addr) or addr + size > 0x100000000:
            return None
        buf = ctypes.create_string_buffer(size)
        nread = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(ctypes.c_void_p(self.handle), ctypes.c_void_p(addr), buf, ctypes.c_size_t(size), ctypes.byref(nread))
        if not ok or nread.value != size:
            return None
        return buf.raw

    def close(self) -> None:
        if self.handle and sys.platform == "win32":
            try:
                self._k32.CloseHandle(ctypes.c_void_p(self.handle))
            except Exception:
                pass
            self.handle = None


def _find_sr2_pid() -> int | None:
    if sys.platform != "win32":
        return None
    k32 = ctypes.windll.kernel32

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
            ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", ctypes.c_uint32), ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32), ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if str(pe.szExeFile).lower() == "sr2_pc.exe":
                return int(pe.th32ProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return None


def _find_module_base(pid: int, module_name: str) -> int | None:
    if sys.platform != "win32":
        return None
    k32 = ctypes.windll.kernel32

    class MODULEENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("th32ModuleID", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
            ("GlblcntUsage", ctypes.c_uint32), ("ProccntUsage", ctypes.c_uint32), ("modBaseAddr", ctypes.c_void_p),
            ("modBaseSize", ctypes.c_uint32), ("hModule", ctypes.c_void_p), ("szModule", ctypes.c_wchar * 256),
            ("szExePath", ctypes.c_wchar * 260),
        ]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        me = MODULEENTRY32W()
        me.dwSize = ctypes.sizeof(MODULEENTRY32W)
        ok = k32.Module32FirstW(snap, ctypes.byref(me))
        while ok:
            if str(me.szModule).lower() == module_name:
                return int(me.modBaseAddr or 0) or None
            ok = k32.Module32NextW(snap, ctypes.byref(me))
    finally:
        k32.CloseHandle(snap)
    return None




def read_executable_stat_names(path: Path) -> dict[str, int]:
    """Read the static statistic-name table from an installed executable, if present."""
    try:
        data = Path(path).read_bytes()
        if data[:2] != b"MZ":
            return {}
        pe = _u32(data, 0x3C)
        if data[pe:pe + 6] != b"PE\0\0\x4c\x01":
            return {}
        sections = struct.unpack_from("<H", data, pe + 6)[0]
        opt_size = struct.unpack_from("<H", data, pe + 20)[0]
        opt = pe + 24
        if struct.unpack_from("<H", data, opt)[0] != 0x10B:
            return {}
        image_base = _u32(data, opt + 28)
        table = opt + opt_size

        def read_va(addr: int, size: int) -> bytes:
            rva = addr - image_base
            for i in range(min(sections, 96)):
                off = table + i * 40
                virtual_size, va, raw_size, raw_ptr = struct.unpack_from("<4I", data, off + 8)
                if va <= rva and rva + size <= va + raw_size:
                    start = raw_ptr + rva - va
                    chunk = data[start:start + size]
                    if len(chunk) == size:
                        return chunk
            raise ValueError("Unmapped executable address")

        def cstr(addr: int) -> str:
            chars = bytearray()
            for i in range(128):
                c = read_va(addr + i, 1)
                if c == b"\0":
                    return chars.decode("ascii").lower()
                chars += c
            raise ValueError("Unterminated statistic name")

        rva_base = VA_STAT_NAMES - PREFERRED_IMAGE_BASE + image_base
        raw = read_va(rva_base, STAT_COUNT * 8)
        names: dict[int, str] = {}
        for i in range(STAT_COUNT):
            ptr = _u32(raw, i * 8)
            # Disk images retain preferred-base pointers.
            names[i] = cstr(ptr - PREFERRED_IMAGE_BASE + image_base)
        if any(names.get(i) != n for i, n in KNOWN_STATS.items()):
            return {}
        mapping = {n.lower(): i for i, n in names.items() if n in TRACKED_STATS}
        return _valid_mapping(mapping)
    except (OSError, ValueError, struct.error, UnicodeDecodeError):
        return {}


class SaintsRow2MemoryPoller:
    def __init__(self, backend: SaintsRow2MemoryBackend | None = None, cache_path: Path | None = None) -> None:
        self.backend = backend
        self._injected = backend is not None
        self.last_error = ""
        self.cache_path = Path(cache_path) if cache_path is not None else (None if self._injected else default_cache_path())
        self.stat_mapping: dict[str, int] = {}
        self._resolved: dict[str, int] | None = None
        self._resolved_base: int | None = None
        self._exe_checked = False
        self._load_cache()

    def _load_cache(self) -> None:
        if self.cache_path is None:
            return
        try:
            d = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if d.get("appid") == APPID and d.get("version") == 1:
                self.stat_mapping = _valid_mapping(d.get("stats"))
        except (OSError, ValueError, AttributeError):
            pass

    def _store_cache(self, mapping: dict[str, int]) -> None:
        if mapping == self.stat_mapping:
            return
        self.stat_mapping = dict(mapping)
        if self.cache_path is not None:
            try:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.cache_path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"appid": APPID, "version": 1, "stats": mapping}, indent=2), encoding="utf-8")
                os.replace(tmp, self.cache_path)
            except OSError:
                pass

    def resolve_offline_mapping(self) -> dict[str, int]:
        """Try the installed executable once when no runtime mapping has been cached."""
        if self.stat_mapping or self._exe_checked or self._injected:
            return self.stat_mapping
        self._exe_checked = True
        if sys.platform != "win32":
            return self.stat_mapping
        roots = [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Steam",
        ]
        libraries = list(roots)
        for root in roots:
            try:
                text = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    libraries.append(Path(m.group(1).replace("\\\\", "\\")))
            except OSError:
                pass
        for lib in dict.fromkeys(libraries):
            exe = lib / "steamapps" / "common" / "Saints Row 2" / "SR2_pc.exe"
            if exe.is_file():
                mapping = read_executable_stat_names(exe)
                if mapping:
                    self._store_cache(mapping)
                    break
        return self.stat_mapping

    def close(self) -> None:
        if self.backend is not None:
            self.backend.close()
        if not self._injected:
            self.backend = None
        self._resolved = None
        self._resolved_base = None

    def _ensure_backend(self) -> SaintsRow2MemoryBackend | None:
        if self._injected:
            return self.backend
        if self.backend is not None:
            if self.backend.attached and self.backend.read_bytes(self.backend.module_base(), 2) == b"MZ":
                return self.backend
            self.close()
        pid = _find_sr2_pid()
        if pid is None:
            return None
        be = WindowsSaintsRow2MemoryBackend(pid)
        if not be.attached:
            be.close()
            return None
        self.backend = be
        return be

    def read_snapshot(self) -> dict[str, Any] | None:
        self.last_error = ""
        try:
            be = self._ensure_backend()
            if be is None:
                self.last_error = "SR2_pc.exe is not running"
                return None
            base = be.module_base()
            delta = base - PREFERRED_IMAGE_BASE

            def read(addr: int, size: int) -> bytes:
                if not _valid_ptr(addr) or size <= 0 or addr + size > 0x100000000:
                    raise ValueError(f"Invalid memory range at {addr:#x}")
                data = be.read_bytes(addr, size)
                if data is None or len(data) != size:
                    raise ValueError(f"Unreadable memory at {addr:#x}")
                return data

            def va(addr: int, size: int) -> bytes:
                return read(addr + delta, size)

            def u32(addr: int) -> int:
                return _u32(va(addr, 4), 0)

            def cstr(addr: int, limit: int = 128) -> str:
                # Read in small chunks without crossing a page boundary.
                out = bytearray()
                while len(out) < limit:
                    n = min(16, limit - len(out), 0x1000 - ((addr + len(out)) & 0xFFF))
                    chunk = read(addr + len(out), n)
                    end = chunk.find(b"\0")
                    if end >= 0:
                        out += chunk[:end]
                        try:
                            return out.decode("ascii").lower()
                        except UnicodeDecodeError as exc:
                            raise ValueError("Invalid statistic name") from exc
                    out += chunk
                raise ValueError("Unterminated string")

            dos = read(base, 64)
            if dos[:2] != b"MZ":
                raise ValueError("Invalid executable header")
            pe_off = _u32(dos, 0x3C)
            if not 0x40 <= pe_off <= 0x1000:
                raise ValueError("Invalid PE offset")
            pe = read(base + pe_off, 84)
            if pe[:6] != b"PE\0\0\x4c\x01" or struct.unpack_from("<H", pe, 24)[0] != 0x10B:
                raise ValueError("Unsupported executable format")
            image_size = _u32(pe, 24 + 56)
            if not 0x3000000 <= image_size <= 0x4000000:
                raise ValueError("Unsupported SR2_pc.exe image size")

            # Data signatures are shared by vanilla Steam and Juiced Patch, which
            # may change code. Do not require a particular code-patch layout.
            names_raw = va(VA_STAT_NAMES, STAT_COUNT * 8)

            def stat_name(i: int) -> str:
                return cstr(_u32(names_raw, i * 8))

            if self._resolved is None or self._resolved_base != base:
                for i, expected in KNOWN_STATS.items():
                    if stat_name(i) != expected:
                        raise ValueError("Unsupported SR2_pc.exe statistic table")
                pdb = be.read_bytes(VA_PDB + delta, len(PDB_PATH))
                if pdb != PDB_PATH:
                    # Accept only if additional independent table entries agree.
                    extra = {29: "strongholds completed", 163: "racing - races completed",
                             181: "chop shop - cash earned", 182: "hitman - cash earned"}
                    if any(stat_name(i) != n for i, n in extra.items()):
                        raise ValueError("Unsupported SR2_pc.exe version")
                resolved: dict[str, int] = {}
                wanted = set(TRACKED_STATS)
                for i in range(STAT_COUNT):
                    n = stat_name(i)
                    if n in wanted:
                        if n in resolved:
                            raise ValueError("Duplicate statistic name")
                        resolved[n] = i
                valid = _valid_mapping(resolved)
                if valid != resolved:
                    raise ValueError("Invalid statistic mapping")
                self._resolved = resolved
                self._resolved_base = base

            if va(VA_GAME_LOADED, 1)[0] == 0 or va(VA_MENU_STATE, 1)[0] == 13:
                raise ValueError("Game is not in gameplay")
            player = u32(VA_PLAYER)
            if not _valid_ptr(player):
                raise ValueError("Player is not initialized")

            mc = u32(VA_MISSION_COUNT)
            if not 1 <= mc <= 256:
                raise ValueError("Invalid live mission count")
            raw = va(VA_MISSIONS, mc * 0xE8)
            missions: dict[int, int] = {}
            for i in range(mc):
                key = _u32(raw, i * 0xE8)
                if key in missions:
                    raise ValueError("Duplicate live mission")
                missions[key] = raw[i * 0xE8 + 8]
            if name_hash("tss01") not in missions:
                raise ValueError("Mission table is not initialized")

            ac = u32(VA_ACTIVITY_COUNT)
            if not 1 <= ac <= 64:
                raise ValueError("Invalid live activity count")
            activities = _activities(va(VA_ACTIVITIES, ac * 12))

            counters: dict[str, int] = {}
            errors: list[str] = []

            def section(label: str, fn: Any) -> None:
                try:
                    counters[label] = fn()
                except (ValueError, struct.error) as exc:
                    errors.append(f"{label}: {exc}")

            def collectibles() -> None:
                raw_c = read(player + 0x13C0, 0x14CC - 0x13C0)
                cd_count = _u32(raw_c, 0x14B0 - 0x13C0)
                cd_total = _u32(raw_c, 0x14B4 - 0x13C0)
                if cd_total == 50 and cd_count <= 50:
                    cds = list(struct.unpack_from(f"<{cd_count}I", raw_c, 0))
                    if len(set(cds)) == len(cds) and set(cds) <= set(CDS.values()):
                        counters["cds"] = len(cds)
                    else:
                        errors.append("cds: invalid CD list")
                jumps = _u32(raw_c, 0x14C0 - 0x13C0)
                jumps_total = _u32(raw_c, 0x14C4 - 0x13C0)
                if jumps_total == 80 and jumps <= 80:
                    counters["stunt_jumps"] = jumps
                barn = _u32(raw_c, 0x14C8 - 0x13C0)
                if barn <= 35:
                    counters["barnstorming"] = barn

            try:
                collectibles()
            except (ValueError, struct.error) as exc:
                errors.append(f"collectibles: {exc}")

            def tags() -> int:
                head = u32(VA_TAGS)
                current = head
                seen: set[int] = set()
                ids: set[int] = set()
                done = 0
                wanted = set(TAGS.values())
                for _ in range(100):
                    rec = read(current, 0x14)
                    if current in seen:
                        raise ValueError("Invalid tag list")
                    seen.add(current)
                    key = _u32(read(_u32(rec, 4), 4), 0)
                    if key in ids:
                        raise ValueError("Duplicate tag")
                    ids.add(key)
                    if key in wanted and rec[0] & 0x02:
                        done += 1
                    current = _u32(rec, 0x10)
                    if current == head:
                        break
                if current != head or not wanted <= ids:
                    raise ValueError("Incomplete tag list")
                return done

            def races() -> int:
                n = u32(VA_RACE_COUNT)
                if not 27 <= n <= 128:
                    raise ValueError("Invalid race count")
                raw_r = va(VA_RACES, n * 0x24)
                found: dict[int, int] = {}
                for i in range(n):
                    key = _u32(raw_r, i * 0x24 + 4)
                    medal = _u32(raw_r, i * 0x24 + 0x10)
                    if key in found or medal > 4:
                        raise ValueError("Invalid race record")
                    found[key] = medal
                if not set(RACES.values()) <= set(found):
                    raise ValueError("Incomplete race list")
                return sum(1 for k in RACES.values() if found[k] in (1, 2, 3))

            def hitman() -> int:
                desc = va(VA_HITMAN, 5 * 0xC)
                done = 0
                for i in range(5):
                    rows = _u32(desc, i * 0xC)
                    if not base <= rows < base + image_size:
                        raise ValueError("Invalid hitman list")
                    n = _u32(read(rows + 0x173C, 4), 0)
                    if n != 6:
                        raise ValueError("Invalid hitman target count")
                    raw_h = read(rows, (n - 1) * 0x3CC + 0xEC + 11)
                    killed = 0
                    for j in range(n):
                        off = j * 0x3CC
                        flag = raw_h[off + 0x74]
                        if flag > 1 or raw_h[off + 0xEC:off + 0xEC + 11] != b"HITMAN_LOC_":
                            raise ValueError("Invalid hitman target")
                        killed += flag
                    done += int(killed == n)
                return done

            def chop() -> int:
                root = u32(VA_CHOP)
                nlists = _u32(read(root + 0x133C, 4), 0)
                if nlists != 5:
                    raise ValueError("Invalid chop shop count")
                done = 0
                for i in range(nlists):
                    desc = read(root + 0x1288 + i * 0x24, 0x24)
                    rows = _u32(desc, 0)
                    n = _u32(read(rows + 0x398, 4), 0)
                    if n != 8:
                        raise ValueError("Invalid chop shop vehicle count")
                    flags = desc[5:5 + n]
                    if any(f > 1 for f in flags):
                        raise ValueError("Invalid chop shop flags")
                    raw_c = read(rows, (n - 1) * 0x6C + 0x44 + 17)
                    for j in range(n):
                        off = j * 0x6C + 0x44
                        if raw_c[off:off + 17] != b"CHOP_SHOP_TARGET_":
                            raise ValueError("Invalid chop shop vehicle")
                    done += int(bool(desc[4] & 1) and all(f == 0 for f in flags))
                return done

            section("tags", tags)
            section("races", races)
            section("hitman", hitman)
            section("chop_shops", chop)

            stats: dict[str, int | float] = {}
            try:
                if u32(VA_STAT_COUNT) != STAT_COUNT:
                    raise ValueError("Statistics are not initialized")
                raw_s = va(VA_STATS, STAT_COUNT * 0x44)
                mapping = self._resolved or {}
                # Verify serialization callbacks against the documented profile layout.
                types = va(VA_STAT_TYPES, 69 * 0x18)
                consistent = True
                for i in range(STAT_COUNT):
                    typ = _u32(raw_s, i * 0x44)
                    if typ >= 69:
                        consistent = False
                        break
                    save_cb = _u32(types, typ * 0x18 + 16)
                    if bool(save_cb) != (i in PROFILE_LAYOUT):
                        consistent = False
                        break
                for name, idx in mapping.items():
                    value = _decode_stat(raw_s[idx * 0x44 + 0x34:idx * 0x44 + 0x38], name)
                    if value is not None:
                        stats[name] = value
                if consistent:
                    self._store_cache(mapping)
                else:
                    errors.append("stats: profile serialization layout differs")
            except (ValueError, struct.error) as exc:
                errors.append(f"stats: {exc}")

            if (u32(VA_PLAYER) != player or u32(VA_MISSION_COUNT) != mc
                    or u32(VA_ACTIVITY_COUNT) != ac or va(VA_GAME_LOADED, 1)[0] == 0
                    or va(VA_MENU_STATE, 1)[0] == 13):
                raise ValueError("Game state changed during read")
            self.last_error = "; ".join(errors)
            return {"kind": "live", "missions": missions, "activities": activities,
                    "counters": counters, "stats": stats}
        except (ValueError, OSError, struct.error) as exc:
            self.last_error = str(exc)
            return None


class SaintsRow2Adapter(GameAdapter):
    """Adapter for Saints Row 2 (9480)."""

    appid = APPID
    title = "Saints Row 2"
    short_name = "Saints Row 2"
    process_names = ("sr2_pc.exe",)
    default_test_slug = "welcome-back"
    catalog = CATALOG
    detection_status = "verified"

    def __init__(self, memory_backend: SaintsRow2MemoryBackend | None = None, cache_path: Path | None = None) -> None:
        self.memory_poller = SaintsRow2MemoryPoller(backend=memory_backend, cache_path=cache_path)
        self._announced: set[str] = set()
        self._dirs: list[Path] = []
        self._profile_cache: dict[str, Any] = {}

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = super().save_dirs(extra_dirs)
        local = os.environ.get("LOCALAPPDATA")
        candidates = []
        if local:
            candidates.append(Path(local) / "THQ" / "Saints Row 2")
        home = Path(os.environ.get("USERPROFILE") or Path.home())
        candidates.append(home / "AppData" / "Local" / "THQ" / "Saints Row 2")
        seen = {str(p).lower() for p in out}
        for p in candidates:
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                out.append(p)
        self._dirs = list(out)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[tuple[float, Path]] = []
        seen: set[str] = set()
        for d in self.save_dirs(extra_dirs):
            try:
                if not d.is_dir():
                    continue
                entries = list(d.iterdir())
            except OSError:
                continue
            for p in entries:
                low = p.name.lower()
                if not (low.endswith(".bbsave") or low == "profile.dat"):
                    continue
                try:
                    if not p.is_file():
                        continue
                    key = str(p).lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    found.append((p.stat().st_mtime, p))
                except OSError:
                    continue
        found.sort(key=lambda t: t[0], reverse=True)
        return [p for _, p in found]

    def load_save_file(self, path: Path) -> dict[str, Any]:
        path = Path(path)
        data = path.read_bytes()
        if path.name.lower() == "profile.dat":
            return parse_profile_bytes(data, self.memory_poller.resolve_offline_mapping())
        return parse_save_bytes(data)

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            if len(data) == PROFILE_SIZE:
                return parse_profile_bytes(data, self.memory_poller.resolve_offline_mapping())
            return parse_save_bytes(data)
        except (ValueError, struct.error):
            return None

    def _unlocks(self, state: dict[str, Any], source: str) -> list[tuple[str, str]]:
        out = []
        for slug, ok in evaluate_state(state).items():
            if ok and slug not in self._announced:
                self._announced.add(slug)
                title = (CATALOG.get(slug) or {}).get("title", slug)
                out.append((slug, f"{title} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        return self._unlocks(parsed, "profile" if parsed.get("kind") == "profile" else "save")

    def poll_telemetry(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        try:
            snap = self.memory_poller.read_snapshot()
        except Exception:
            snap = None
        if snap is not None:
            out.extend(self._unlocks(snap, "live"))

        # Re-read profiles when they change or when a runtime mapping becomes available.
        dirs = self._dirs or self.save_dirs()
        mapping = self.memory_poller.stat_mapping
        for d in dirs:
            p = d / "profile.dat"
            try:
                st = p.stat()
                sig = (st.st_mtime_ns, st.st_size, tuple(sorted(mapping.items())))
                if self._profile_cache.get(str(p)) == sig:
                    continue
                if st.st_size != PROFILE_SIZE:
                    continue
                parsed = parse_profile_bytes(p.read_bytes(), mapping)
                self._profile_cache[str(p)] = sig
                out.extend(self._unlocks(parsed, "profile"))
            except (OSError, ValueError, struct.error):
                continue
        return out

    def format_save(self, parsed: dict[str, Any]) -> str:
        if parsed.get("kind") == "profile":
            return "[Saints Row 2 profile]"
        return f"[Saints Row 2 save] {parsed.get('completion', 0)}% complete"
