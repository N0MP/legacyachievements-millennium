r"""Hitman 2: Silent Assassin (Steam AppID 6850) adapter.

Read-only parser for <game directory>\Save\*.blap and mid-mission saves,
plus read-only live memory tracking for Steam v1.02 hitman2.exe.
"""

from __future__ import annotations

import ctypes
import datetime
import json
import os
import re
import struct
import sys
import time
import zlib
from pathlib import Path, PureWindowsPath
from typing import Any

from .base import GameAdapter, find_steam_userdata_dirs
from .saints_row_2_9480 import _find_module_base

APPID = 6850

ALL_SLUGS = ['01_1st_mission_complete', '02_silent_assassin', '03_5_normal_silent_assassins', '04_5_expert_silent_assassins', '05_5_professional_silent_assassins', '06_normal_mode_complete', '07_expert_mode_complete', '08_professional_mode_complete', '09_all_firearms_collected', '10_all_melee_weapons_collected', '11_all_hand_guns_collected', '12_all_machine_guns_collected', '13_all_assault_rifles_collected', '14_all_shotguns_collected', '15_all_sniper_rifles_collected', '16_all_heavy_weapons_collected', '17_1st_kill', '18_47_kills_in_a_mission', '19_headshot', '20_killed_the_wrong_guy', '21_samurai_gaijin', '22_call_the_caddy', '23_humanist', '24_jack_the_ripper', '25_redrum']
RULES = {
    "01_1st_mission_complete": {
        "type": "mission_completed",
        "level": "C1-1"
    },
    "02_silent_assassin": {
        "type": "silent_assassin",
        "count": 1,
        "minimum_difficulty": 1
    },
    "03_5_normal_silent_assassins": {
        "type": "silent_assassin",
        "count": 5,
        "minimum_difficulty": 1
    },
    "04_5_expert_silent_assassins": {
        "type": "silent_assassin",
        "count": 5,
        "minimum_difficulty": 2
    },
    "05_5_professional_silent_assassins": {
        "type": "silent_assassin",
        "count": 5,
        "minimum_difficulty": 3
    },
    "06_normal_mode_complete": {
        "type": "game_completed",
        "minimum_difficulty": 1
    },
    "07_expert_mode_complete": {
        "type": "game_completed",
        "minimum_difficulty": 2
    },
    "08_professional_mode_complete": {
        "type": "game_completed",
        "minimum_difficulty": 3
    },
    "09_all_firearms_collected": {
        "type": "weapons",
        "category": "firearms"
    },
    "10_all_melee_weapons_collected": {
        "type": "weapons",
        "category": "melee"
    },
    "11_all_hand_guns_collected": {
        "type": "weapons",
        "category": "handguns"
    },
    "12_all_machine_guns_collected": {
        "type": "weapons",
        "category": "machine_guns"
    },
    "13_all_assault_rifles_collected": {
        "type": "weapons",
        "category": "assault_rifles"
    },
    "14_all_shotguns_collected": {
        "type": "weapons",
        "category": "shotguns"
    },
    "15_all_sniper_rifles_collected": {
        "type": "weapons",
        "category": "sniper_rifles"
    },
    "16_all_heavy_weapons_collected": {
        "type": "weapons",
        "category": "heavy_weapons"
    },
    "17_1st_kill": {
        "type": "mission_stat",
        "fields": [
            "enemies_killed",
            "innocents_killed"
        ],
        "op": ">=",
        "value": 1
    },
    "18_47_kills_in_a_mission": {
        "type": "mission_stat",
        "fields": [
            "enemies_killed",
            "innocents_killed"
        ],
        "op": "==",
        "value": 47
    },
    "19_headshot": {
        "type": "mission_stat",
        "fields": [
            "headshots"
        ],
        "op": ">=",
        "value": 1
    },
    "20_killed_the_wrong_guy": {
        "type": "mission_stat",
        "fields": [
            "innocents_killed"
        ],
        "op": ">=",
        "value": 1
    },
    "21_samurai_gaijin": {
        "type": "weapon",
        "weapon": "CloseCombatSword"
    },
    "22_call_the_caddy": {
        "type": "event",
        "event": "kill",
        "weapon": "CloseCombatGolfClub",
        "count": 18
    },
    "23_humanist": {
        "type": "event",
        "event": "anesthetic_used",
        "weapon": "CloseCombatChloroform",
        "count": 1
    },
    "24_jack_the_ripper": {
        "type": "event_set",
        "event": "kill",
        "weapons": [
            "CloseCombatScalpel",
            "CloseCombatKnifePentagon",
            "CloseCombatKitchenKnife"
        ]
    },
    "25_redrum": {
        "type": "event",
        "event": "kill",
        "weapon": "CloseCombatAxe",
        "count": 1
    }
}
WEAPON_CATEGORIES = {
    "handguns": [
        [
            "GunHardballer",
            "GunHardballer_PICKUP"
        ],
        [
            "GunHardballerSilenced",
            "GunHardballerSilenced_PICKUP"
        ],
        [
            "GunBeretta92"
        ],
        [
            "GunBeretta92Silenced"
        ],
        [
            "GunDesertEagle"
        ],
        [
            "GunColtPython"
        ],
        [
            "GunPSM"
        ],
        [
            "GunRuger22Silenced"
        ]
    ],
    "machine_guns": [
        [
            "SmgMP5"
        ],
        [
            "SmgMP5SD6"
        ],
        [
            "SmgUzi"
        ]
    ],
    "assault_rifles": [
        [
            "RifleAKSU"
        ],
        [
            "RifleM4A1"
        ]
    ],
    "shotguns": [
        [
            "RifleShotgun"
        ],
        [
            "GunSawnOffShotgun"
        ],
        [
            "RifleFranchiSpas12"
        ]
    ],
    "sniper_rifles": [
        [
            "RifleSniperR93"
        ],
        [
            "RifleSniperDragunov",
            "RifleSniperDragunovFakeAmmo"
        ],
        [
            "RifleSniperCrossbow"
        ],
        [
            "RifleSniperBarrettM95"
        ],
        [
            "RifleSniperWaltherWA2000"
        ],
        [
            "RifleSniperWaltherCustom"
        ]
    ],
    "heavy_weapons": [
        [
            "RifleM60"
        ]
    ],
    "melee": [
        [
            "CloseCombatKitchenKnife"
        ],
        [
            "CloseCombatKnifePentagon"
        ],
        [
            "CloseCombatScalpel"
        ],
        [
            "CloseCombatGolfClub"
        ],
        [
            "CloseCombatSword"
        ],
        [
            "CloseCombatAxe"
        ]
    ],
    "firearms": [
        [
            "GunHardballer",
            "GunHardballer_PICKUP"
        ],
        [
            "GunHardballerSilenced",
            "GunHardballerSilenced_PICKUP"
        ],
        [
            "GunBeretta92"
        ],
        [
            "GunBeretta92Silenced"
        ],
        [
            "GunDesertEagle"
        ],
        [
            "GunColtPython"
        ],
        [
            "GunPSM"
        ],
        [
            "GunRuger22Silenced"
        ],
        [
            "SmgMP5"
        ],
        [
            "SmgMP5SD6"
        ],
        [
            "SmgUzi"
        ],
        [
            "RifleAKSU"
        ],
        [
            "RifleM4A1"
        ],
        [
            "RifleShotgun"
        ],
        [
            "GunSawnOffShotgun"
        ],
        [
            "RifleFranchiSpas12"
        ],
        [
            "RifleSniperR93"
        ],
        [
            "RifleSniperDragunov",
            "RifleSniperDragunovFakeAmmo"
        ],
        [
            "RifleSniperCrossbow"
        ],
        [
            "RifleSniperBarrettM95"
        ],
        [
            "RifleSniperWaltherWA2000"
        ],
        [
            "RifleSniperWaltherCustom"
        ],
        [
            "RifleM60"
        ]
    ]
}
MAP_OFFSETS = {'C1-1': 2104, 'C2-1': 2852, 'C2-2': 2208, 'C2-3': 312, 'C2-4': 2952, 'C3-1': 3000, 'C3-2a': 2888, 'C3-2b': 3304, 'C3-3': 4972, 'C4-1': 2768, 'C4-2': 3920, 'C4-3': 2260, 'C5-1': 2540, 'C5-2': 1024, 'C5-3': 2540, 'C6-1': 1604, 'C6-2': 2824, 'C6-3': 2412, 'C7-1': 2816, 'C8-1': 8}

MISSIONS = {
    "C0-1": "The Gontranno Sanctuary",
    "C1-1": "Anathema",
    "C2-1": "St. Petersburg Stakeout",
    "C2-2": "Kirov Park Meeting",
    "C2-3": "Tubeway Torpedo",
    "C2-4": "Invitation to a Party",
    "C3-1": "Tracking Hayamoto",
    "C3-2a": "Hidden Valley",
    "C3-2b": "At the Gates",
    "C3-3": "Shogun Showdown",
    "C4-1": "Basement Killing",
    "C4-2": "The Graveyard Shift",
    "C4-3": "The Jacuzzi Job",
    "C5-1": "Murder at the Bazaar",
    "C5-2": "The Motorcade Interception",
    "C5-3": "Tunnel Rat",
    "C6-1": "Temple City Ambush",
    "C6-2": "The Death of Hannelore",
    "C6-3": "Terminal Hospitality",
    "C7-1": "St. Petersburg Revisited",
    "C8-1": "Redemption at Gontranno",
}
DIFFICULTIES = {1: "Normal", 2: "Expert", 3: "Professional"}
TABLES = [
    ("header", 0xB1),
    ("collected_weapons", 0x84),
    ("selected_weapons", 0x84),
    ("statistics", 0xBC),
    ("ammo", 0x88),
]
# Serialized vtables differ between executable versions.
VTABLES = {
    "retail_2002": [0x653584, 0x65357C, 0x653578, 0x653570, 0x653574],
    "gog_decomp": [0x65C85C, 0x65C854, 0x65C850, 0x65C848, 0x65C84C],
}
STAT_FIELDS = [
    "shots_fired", "close_encounters", "headshots", "alerts",
    "enemies_killed", "enemies_harmed", "innocents_killed", "innocents_harmed",
]
SA_COMBINATIONS = [
    (0, 1, 0, 0, 1, 2, 0, 0),
    (0, 1, 0, 0, 0, 5, 0, 0),
    (0, 1, 0, 0, 0, 2, 0, 1),
    (0, 0, 0, 1, 2, 0, 0, 0),
    (0, 0, 0, 1, 1, 3, 0, 0),
    (0, 0, 0, 1, 1, 0, 0, 1),
    (0, 0, 0, 1, 0, 6, 0, 0),
    (0, 0, 0, 1, 0, 3, 0, 1),
    (0, 0, 0, 1, 0, 0, 1, 0),
    (0, 0, 0, 1, 0, 0, 0, 2),
    (0, 0, 0, 0, 1, 0, 0, 1),
    (1, 1, 1, 0, 0, 2, 0, 0),
    (1, 1, 0, 0, 1, 0, 0, 0),
    (1, 1, 0, 0, 0, 3, 0, 0),
    (1, 1, 0, 0, 0, 0, 0, 1),
    (1, 0, 1, 1, 1, 0, 0, 0),
    (1, 0, 1, 1, 0, 3, 0, 0),
    (1, 0, 1, 1, 0, 0, 0, 1),
    (1, 0, 0, 1, 1, 1, 0, 0),
    (1, 0, 0, 1, 0, 4, 0, 0),
    (1, 0, 0, 1, 0, 1, 0, 1),
    (1, 0, 0, 0, 1, 1, 0, 0),
    (2, 1, 1, 0, 0, 0, 0, 0),
    (2, 1, 0, 0, 0, 1, 0, 0),
    (2, 0, 2, 1, 0, 0, 0, 0),
    (2, 0, 1, 1, 0, 1, 0, 0),
    (3, 0, 0, 1, 0, 0, 0, 0),
]

class SaveError(ValueError):
    pass

def u32(b: bytes, off: int) -> int:
    if off < 0 or off + 4 > len(b):
        raise SaveError(f"truncated integer at 0x{off:X}")
    return struct.unpack_from("<I", b, off)[0]

def plain(b: bytes) -> str:
    end = b.find(b"\0")
    if end < 0:
        raise SaveError("unterminated string")
    try:
        return b[:end].decode("ascii")
    except UnicodeDecodeError as e:
        raise SaveError("non-ASCII string") from e

def encoded(b: bytes) -> str:
    end = b.find(b"\0")
    if end < 0:
        raise SaveError("unterminated encoded string")
    out = bytes(c ^ 0xED for c in b[:end])
    if any(c < 32 or c > 126 for c in out):
        raise SaveError("invalid XOR-encoded string")
    return out.decode("ascii")

def is_silent_assassin(stats: dict) -> bool:
    values = [stats[k] for k in STAT_FIELDS]
    return any(all(v <= lim for v, lim in zip(values, combo)) for combo in SA_COMBINATIONS)

def parse_blap(b: bytes) -> dict:
    off = 0
    tables = {}
    versions = set(VTABLES) | {"compatible"}
    tags = dict(VTABLES)
    tags["compatible"] = [None] * len(TABLES)
    for ti, (name, size) in enumerate(TABLES):
        count = u32(b, off)
        off += 4
        if count > 1000 or off + count * size > len(b):
            raise SaveError(f"invalid {name} count {count} at 0x{off-4:X}")
        records = []
        for _ in range(count):
            r = b[off:off + size]
            off += size
            vt = u32(r, 0)
            # The game overwrites serialized vtable tags when loading. Other
            # builds use the same relative tag layout at different addresses.
            if ti == 0 and not any(vt == v[0] for v in VTABLES.values()):
                if 0x400000 <= vt < 0x800000 and vt % 4 == 0:
                    compatible = [vt + (v - VTABLES["gog_decomp"][0]) for v in VTABLES["gog_decomp"]]
                    tags["compatible"] = compatible
            versions = {v for v in versions if tags[v][ti] == vt}
            if not versions:
                raise SaveError(f"unexpected {name} vtable 0x{vt:X}")
            records.append(r)
        tables[name] = records
    if off != len(b):
        raise SaveError(f"{len(b)-off} trailing bytes")
    if len(tables["header"]) != 1:
        raise SaveError("expected exactly one header")
    h = tables["header"][0]
    if plain(h[4:0x80]) != "Header":
        raise SaveError("invalid header name")

    difficulty = u32(h, 0x8C)
    if difficulty not in DIFFICULTIES:
        raise SaveError(f"invalid difficulty {difficulty}")
    levels = [encoded(h[x:x+8]) for x in (0x99, 0xA1, 0xA9)]
    for level in levels:
        if level and level not in MISSIONS:
            raise SaveError(f"unknown header level {level!r}")
    ticks = struct.unpack_from("<Q", h, 0x84)[0]
    try:
        saved_at = (datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)
                    + datetime.timedelta(microseconds=ticks // 10)).isoformat()
    except OverflowError as e:
        raise SaveError("invalid timestamp") from e

    missions = []
    seen = set()
    for r in tables["statistics"]:
        level = plain(r[0x84:0x8C])
        if level not in MISSIONS:
            raise SaveError(f"unknown statistics level {level!r}")
        if level in seen:
            raise SaveError(f"duplicate statistics for {level}")
        seen.add(level)
        vals = list(struct.unpack_from("<12i", r, 0x8C))
        if any(v < 0 for v in vals):
            raise SaveError(f"negative statistics for {level}")
        m = {"level": level, "name": MISSIONS[level]}
        m.update(zip(STAT_FIELDS, vals[:8]))
        m.update({
            "stat_0xAC": vals[8],
            "stat_0xB0": vals[9],
            "time_seconds": vals[10],
            "rating_code": vals[11],
            "total_kills": vals[4] + vals[6],
        })
        m["silent_assassin"] = level not in ("C0-1", "C8-1") and is_silent_assassin(m)
        missions.append(m)

    collected = [encoded(r[4:0x84]) for r in tables["collected_weapons"]]
    selected = [encoded(r[4:0x84]) for r in tables["selected_weapons"]]
    ammo = [{"name": encoded(r[4:0x84]), "count": u32(r, 0x84)} for r in tables["ammo"]]
    return {
        "type": "progression",
        "version": next(iter(versions)),
        "saved_at_utc": saved_at,
        "difficulty_code": difficulty,
        "difficulty": DIFFICULTIES[difficulty],
        "levels": levels,
        "current_level": levels[0] or levels[2],
        "mid_mission_flag": h[0x98],
        "header_0x80": u32(h, 0x80),
        "header_0x90": u32(h, 0x90),
        "header_0x94": u32(h, 0x94),
        "completed_missions": [m["level"] for m in missions],
        "missions": missions,
        "collected_weapons": collected,
        "selected_weapons": selected,
        "ammo": ammo,
    }

def com_values(out: bytes) -> dict:
    """Extract the serialized named engine variables from a .2 mid-mission file."""
    result = {}
    i = 0
    while i + 16 <= len(out):
        length, keylen, vt, vlen = struct.unpack_from("<4I", out, i)
        if (13 <= length <= 4096 and 1 <= keylen <= 200
                and length == 12 + keylen + vlen
                and i + 4 + length <= len(out)
                and 0x400000 <= vt < 0x800000):
            k = out[i+16:i+16+keylen]
            if k.endswith(b"\0") and all(32 <= c < 127 for c in k[:-1]) and len(k) > 1:
                v = out[i+16+keylen:i+4+length]
                key = k[:-1].decode("ascii")
                if v.endswith(b"\0") and all(32 <= c < 127 for c in v[:-1]) and (
                    key.startswith("str") or re.fullmatch(r"[csa]\d+", key)
                ):
                    value = v[:-1].decode("ascii")
                elif len(v) == 4:
                    value = struct.unpack("<i", v)[0]
                else:
                    value = {"hex": v.hex()}
                result[key] = value
                i += 4 + length
                continue
        i += 1
    return result

def parse_midmission(b: bytes, part: int) -> dict:
    if len(b) < 25:
        raise SaveError("truncated mid-mission save")
    stored, size, version, size2, stored2 = struct.unpack_from("<5I", b)
    if version != 6 or size != size2 or stored != stored2 or b[20] != 0:
        raise SaveError("invalid mid-mission header")
    if size > 64 * 1024 * 1024:
        raise SaveError("mid-mission save too large")
    try:
        d = zlib.decompressobj(-15)
        out = d.decompress(b[21:-4], size + 1)
    except zlib.error as e:
        raise SaveError(f"invalid deflate stream: {e}") from e
    if not d.eof or d.unused_data or d.unconsumed_tail or len(out) != size:
        raise SaveError("invalid decompressed mid-mission data")
    if zlib.adler32(out) != struct.unpack('>I', b[-4:])[0]:
        raise SaveError("mid-mission Adler-32 mismatch")
    result = {"type": "mid_mission", "part": part, "decompressed_size": size}
    if part == 1:
        result["scene"] = next((s.decode("ascii") for s in re.findall(rb"[\x20-\x7e]{4,}", out)), None)
    elif part == 2:
        values = com_values(out)
        result["current_level"] = values.get("strCurrentScene")
        result["last_completed_level"] = values.get("strLastCompletedScene")
        result["highest_completed_level"] = values.get("strHighestCompletedScene")
        result["variables"] = {
            k: v for k, v in values.items()
            if k.startswith("str") or k in ("NC", "NA", "NS", "NST") or re.fullmatch(r"[csa]\d+", k)
        }
    return result

def parse_bytes(b: bytes, name: str) -> dict:
    p = Path(name)
    if p.suffix.lower() == ".blap":
        return parse_blap(b)
    if re.fullmatch(r"\d+\.[123]", p.name):
        return parse_midmission(b, int(p.suffix[1:]))
    raise SaveError(f"unsupported file {p.name}")



def S(n: int) -> str:
    return ALL_SLUGS[n - 1]


def parse_save_bytes(data: bytes) -> dict:
    """Parse either save format; the main watcher supplies bytes without a filename."""
    try:
        return parse_blap(data)
    except (ValueError, struct.error, IndexError, OverflowError):
        pass
    d = parse_midmission(data, 2)
    if d.get("current_level") is not None or d.get("last_completed_level") is not None or d.get("variables"):
        return d
    # Parts 1 and 3 are validated for integrity but carry no achievement data.
    scene = parse_midmission(data, 1)
    if scene.get("scene") and re.match(r"C\d-\d", scene["scene"]) and d["decompressed_size"] < 1024:
        return scene
    return {"type": "mid_mission", "part": 3, "decompressed_size": d["decompressed_size"]}


def evaluate(d: dict) -> list[str]:
    if not d:
        return []
    progression = d.get("type") == "progression"
    missions = d.get("missions", []) if progression else []
    weapons = set(d.get("collected_weapons", [])) if progression else set()
    difficulty = d.get("difficulty_code", 0) if progression else 0
    unlocked = []
    for slug, r in RULES.items():
        t = r["type"]
        ok = False
        if t == "mission_completed":
            ok = any(m["level"] == r["level"] for m in missions)
            if d.get("type") == "mid_mission" and d.get("part") == 2:
                ok = r["level"] in (d.get("last_completed_level"), d.get("highest_completed_level"))
        elif t == "silent_assassin":
            levels = {m["level"] for m in missions if m.get("silent_assassin")}
            ok = difficulty >= r["minimum_difficulty"] and len(levels) >= r["count"]
        elif t == "weapons":
            ok = all(any(alias in weapons for alias in group) for group in WEAPON_CATEGORIES[r["category"]])
        elif t == "mission_stat":
            for m in missions:
                value = sum(m[f] for f in r["fields"])
                if (r["op"] == ">=" and value >= r["value"]) or (r["op"] == "==" and value == r["value"]):
                    ok = True
        elif t == "weapon":
            ok = r["weapon"] in weapons
        if ok:
            unlocked.append(slug)
    return unlocked


READ_ONLY_ACCESS = 0x0010 | 0x0400  # PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
PREFERRED_IMAGE_BASE = 0x00400000
EXE_TIMESTAMP = 0x3EF859D5
EXE_SIZE = 0x2EC000
RENDER_TIMESTAMP = 0x3EF85A48
RENDER_SIZE = 0x1D2000
SYS_INTERFACE = 0x2A6C5C
LEVEL_DATA = 0x2A6C50
TIMER_DATA = 0x2A6C58
ALL_LEVELS = 0x2AE1E4
LOAD_DATA = 0x2AB1E8
END_CUTSCENE = 0x4D9EC
END_CUTSCENE_VALUE = 1117714243
HERO_VTABLE = 0x00656B08
KNIVES = ("CloseCombatScalpel", "CloseCombatKitchenKnife", "CloseCombatKnifePentagon")

# AutoSplitter transitions (previous AllLevels, next AllLevels), keyed by completed mission.
MISSION_TRANSITIONS = {
    "C1-1": (457, 212), "C2-1": (457, 209), "C2-2": (426, 299),
    "C2-3": (461, 212), "C2-4": (457, 132), "C3-1": (412, 228),
    "C3-2a": (428, 424), "C3-2b": (424, 160), "C3-3": (457, 260),
    "C4-1": (428, 425), "C4-2": (425, 432), "C4-3": (457, 146),
    "C5-1": (409, 107), "C5-2": (434, 146), "C5-3": (457, 172),
    "C6-1": (402, 260), "C6-2": (417, 240), "C6-3": (457, 200),
    "C7-1": (421, 409),
}


class MemoryReadError(ValueError):
    pass


def new_progress() -> dict:
    return {"unlocked": [], "golf_club_kills": 0, "knives": [],
            "silent_assassin": {"1": [], "2": [], "3": []}}


def record_silent_assassin(progress: dict, level: str, difficulty: int) -> set[str]:
    if level in MAP_OFFSETS and level != "C8-1" and difficulty in DIFFICULTIES:
        levels = progress["silent_assassin"][str(difficulty)]
        if level not in levels:
            levels.append(level)
    out = set()
    for slug, r in RULES.items():
        if r["type"] == "silent_assassin":
            # Each difficulty is counted separately for the five-rating achievements.
            levels = set()
            for diff, values in progress["silent_assassin"].items():
                if int(diff) >= r["minimum_difficulty"]:
                    levels.update(values)
            if len(levels) >= r["count"]:
                out.add(slug)
    return out


def _valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x00010000 <= addr < 0xFFFE0000


def _find_pid() -> int | None:
    if sys.platform != "win32":
        return None
    from . import _running_process_ids
    pids = _running_process_ids("hitman2.exe")
    return pids[0] if pids else None


class WindowsHitman2MemoryBackend:
    """Strictly read-only Windows process access."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)
        self.handle = None
        self._base = PREFERRED_IMAGE_BASE
        self.exe_path: str | None = None
        if sys.platform != "win32":
            return
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.ReadProcessMemory.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
        ]
        k32.ReadProcessMemory.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        self._k32 = k32
        self.handle = k32.OpenProcess(READ_ONLY_ACCESS, 0, self.pid)
        base = _find_module_base(self.pid, "hitman2.exe")
        if base:
            self._base = base
        if self.handle:
            try:
                k32.QueryFullProcessImageNameW.argtypes = [
                    ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
                k32.QueryFullProcessImageNameW.restype = ctypes.c_int
                buf = ctypes.create_unicode_buffer(32768)
                size = ctypes.c_uint32(len(buf))
                if k32.QueryFullProcessImageNameW(ctypes.c_void_p(self.handle), 0, buf, ctypes.byref(size)):
                    self.exe_path = buf.value
            except (OSError, AttributeError):
                pass

    @property
    def attached(self) -> bool:
        return bool(self.handle)

    def module_base(self) -> int:
        return self._base

    def named_module_base(self, name: str) -> int | None:
        return _find_module_base(self.pid, name.lower())

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        if not self.handle or size <= 0 or not _valid_ptr(addr) or addr + size > 0x100000000:
            return None
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(
            ctypes.c_void_p(self.handle), ctypes.c_void_p(addr), buf,
            ctypes.c_size_t(size), ctypes.byref(n))
        return buf.raw if ok and n.value == size else None

    def close(self) -> None:
        if self.handle and sys.platform == "win32":
            self._k32.CloseHandle(ctypes.c_void_p(self.handle))
        self.handle = None


def decode_map(raw: bytes) -> str | None:
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        return None
    for level in MISSIONS:
        if len(level) == 5:
            if text == level:
                return level
        elif text[:4] == level and text[4:] in ("\\", "/", "\x00"):
            return level
    return None


class Hitman2MemoryPoller:
    def __init__(self, backend: Any = None, progress: dict | None = None) -> None:
        self.backend = backend
        self._injected = backend is not None
        self._last_scan = -10.0
        self.version: str | None = None
        self.progress = progress if progress is not None else new_progress()
        self.reset()

    def reset(self) -> None:
        self.hero: int | None = None
        self.hero_context = None
        self._last_hero_scan = -10.0
        self.previous: dict | None = None
        self.mission: dict | None = None
        self.last_all_levels: int | None = None
        self.last_end: int | None = None
        self._renderer: int | None = None

    def close(self) -> None:
        if self.backend is not None and not self._injected:
            self.backend.close()
        if not self._injected:
            self.backend = None
        self.version = None
        self.reset()

    def _read(self, addr: int, size: int) -> bytes:
        if size <= 0 or size > 65536 or not _valid_ptr(addr) or addr + size > 0x100000000:
            raise MemoryReadError("invalid memory range")
        b = self.backend.read_bytes(addr, size)
        if b is None or len(b) != size:
            raise MemoryReadError("unreadable memory")
        return b

    def _u32(self, addr: int) -> int:
        return struct.unpack("<I", self._read(addr, 4))[0]

    def _i32(self, addr: int) -> int:
        return struct.unpack("<i", self._read(addr, 4))[0]

    def _ptr(self, addr: int) -> int:
        p = self._u32(addr)
        if not _valid_ptr(p):
            raise MemoryReadError("invalid pointer")
        return p

    def _ensure(self) -> bool:
        if self.backend is not None:
            if self._injected or self.backend.attached:
                return True
            self.close()
        if sys.platform != "win32":
            return False
        now = time.monotonic()
        if now - self._last_scan < 2.0:
            return False
        self._last_scan = now
        pid = _find_pid()
        if pid is None:
            return False
        b = WindowsHitman2MemoryBackend(pid)
        if not b.attached:
            b.close()
            return False
        self.backend = b
        return True

    def _check_module(self, base: int, timestamp: int, size: int) -> None:
        dos = self._read(base, 64)
        if dos[:2] != b"MZ":
            raise MemoryReadError("invalid module header")
        pe = struct.unpack_from("<I", dos, 0x3C)[0]
        if not 64 <= pe <= 4096:
            raise MemoryReadError("invalid PE offset")
        hdr = self._read(base + pe, 84)
        if (hdr[:4] != b"PE\x00\x00" or struct.unpack_from("<H", hdr, 4)[0] != 0x14C
                or struct.unpack_from("<I", hdr, 8)[0] != timestamp
                or struct.unpack_from("<H", hdr, 24)[0] != 0x10B
                or struct.unpack_from("<I", hdr, 80)[0] != size):
            raise MemoryReadError("unsupported Hitman 2 module")

    def _string(self, addr: int, limit: int = 128) -> str:
        out = bytearray()
        while len(out) < limit:
            cur = addr + len(out)
            size = min(32, 4096 - cur % 4096, limit - len(out))
            chunk = self._read(cur, size)
            end = chunk.find(b"\x00")
            if end >= 0:
                out.extend(chunk[:end])
                return out.decode("ascii")
            out.extend(chunk)
        raise MemoryReadError("unterminated string")

    def geom_ref_to_ptr(self, manager: int, ref: int) -> int | None:
        if ref == 0:
            return None
        if ref & 0x40000000:
            nodes = self._ptr(self._ptr(manager + 0x14) + 0x04)
            node = nodes + (ref & 0x3FFFFFFF)
            if self._u32(node + 0x3C) & 0x04000000:
                return None
        else:
            pool = self._ptr(manager + 0x08)
            mask = self._u32(pool + 0x10)
            table = self._ptr(manager + 0x0C)
            node = self._u32(table + (ref & mask) * 4)
            if not _valid_ptr(node):
                return None
        geom = self._u32(node + 0x54)
        return geom if _valid_ptr(geom) else None

    def _is_hero(self, hero: int | None, base: int) -> bool:
        if not hero or not _valid_ptr(hero):
            return False
        try:
            return self._u32(hero) == HERO_VTABLE + base - PREFERRED_IMAGE_BASE
        except MemoryReadError:
            return False

    def find_hero(self, base: int, manager: int, context: Any) -> int | None:
        if context != self.hero_context:
            self.hero = None
            self.hero_context = context
            self._last_hero_scan = -10.0
        if self._is_hero(self.hero, base):
            return self.hero
        self.hero = None
        now = time.monotonic()
        if now - self._last_hero_scan < 1.0:
            return None
        self._last_hero_scan = now
        nodes = self._ptr(self._ptr(manager + 0x14) + 0x04)
        count = self._u32(manager + 0x61)
        if count > 200000:
            raise MemoryReadError("invalid static node count")
        expected = HERO_VTABLE + base - PREFERRED_IMAGE_BASE
        chunk_nodes = 512
        for start in range(0, count, chunk_nodes):
            n = min(chunk_nodes, count - start)
            addr = nodes + start * 0x70
            try:
                chunks = [self._read(addr, n * 0x70)]
            except MemoryReadError:
                chunks = []
                for i in range(n):
                    try:
                        chunks.append(self._read(addr + i * 0x70, 0x70))
                    except MemoryReadError:
                        continue
            for chunk in chunks:
                for off in range(0, len(chunk), 0x70):
                    flags = struct.unpack_from("<I", chunk, off + 0x3C)[0]
                    if flags & 0x04000000:
                        continue
                    geom = struct.unpack_from("<I", chunk, off + 0x54)[0]
                    if not _valid_ptr(geom):
                        continue
                    try:
                        if self._u32(geom) == expected:
                            self.hero = geom
                            return geom
                    except MemoryReadError:
                        continue
        return None

    def right_hand(self, manager: int, hero: int) -> dict | None:
        if not self._read(hero + 0x3C9, 1)[0]:
            return None
        ref = self._u32(hero + 0x3C5)
        item = self.geom_ref_to_ptr(manager, ref)
        if not item:
            return None
        template = self.geom_ref_to_ptr(manager, self._u32(item + 0x60))
        if not template:
            return None
        name = self._string(self._ptr(template + 0x04))
        result = {"ref": ref, "item": item, "name": name}
        if name == "CloseCombatChloroform":
            result["doses"] = self._i32(item + 0x96)
        return result

    def _timer(self, base: int) -> int:
        addr = base + TIMER_DATA
        for off in (0x118, 0xB38, 0x8, 0x1084, 0x24):
            addr = self._ptr(addr) + off
        return self._u32(addr)

    def _loading(self, base: int) -> bool:
        try:
            p = self._ptr(base + LOAD_DATA)
            return self._read(p + 8, 1)[0] == 0
        except MemoryReadError:
            return False

    def _end_cutscene(self) -> int | None:
        try:
            renderer = None
            fn = getattr(self.backend, "named_module_base", None)
            if callable(fn):
                renderer = self._renderer or fn("RenderD3D.dll")
            if not renderer:
                return None
            self._check_module(renderer, RENDER_TIMESTAMP, RENDER_SIZE)
            self._renderer = renderer
            return self._i32(renderer + END_CUTSCENE)
        except MemoryReadError:
            self._renderer = None
            return None

    def _complete(self, mission: dict, difficulty: int | None = None) -> set[str]:
        out: set[str] = set()
        if mission.get("completed"):
            return out
        mission["completed"] = True
        level = mission["level"]
        stats = mission["stats"]
        diff = difficulty if difficulty in DIFFICULTIES else mission["difficulty"]
        if level == "C1-1":
            out.add(S(1))
        if stats is not None:
            if stats["enemies_killed"] + stats["innocents_killed"] == 47:
                out.add(S(18))
            if (level not in ("C0-1", "C8-1") and stats.get("shots_fired") is not None
                    and is_silent_assassin(stats)):
                out.update(record_silent_assassin(self.progress, level, diff))
        return out

    def _weapon_events(self, prev: dict | None, cur: dict) -> set[str]:
        out: set[str] = set()
        weapon = cur.get("weapon")
        if weapon and weapon["name"] == "CloseCombatSword":
            out.add(S(21))
        if prev is None:
            return out
        old, new = prev["stats"], cur["stats"]
        enemy_delta = new["enemies_killed"] - old["enemies_killed"]
        innocent_delta = new["innocents_killed"] - old["innocents_killed"]
        delta = enemy_delta + innocent_delta
        if weapon and enemy_delta >= 0 and innocent_delta >= 0 and 1 <= delta <= 5:
            name = weapon["name"]
            if name == "CloseCombatGolfClub":
                self.progress["golf_club_kills"] += delta
                if self.progress["golf_club_kills"] >= 18:
                    out.add(S(22))
            elif name in KNIVES:
                if name not in self.progress["knives"]:
                    self.progress["knives"].append(name)
                if set(KNIVES).issubset(self.progress["knives"]):
                    out.add(S(24))
            elif name == "CloseCombatAxe":
                out.add(S(25))
        before = prev.get("weapon")
        if (weapon and before and weapon["name"] == before["name"] == "CloseCombatChloroform"
                and weapon["ref"] == before["ref"] and weapon["item"] == before["item"]):
            doses, old_doses = weapon["doses"], before["doses"]
            if 1 <= old_doses <= 5 and 0 <= doses < old_doses:
                out.add(S(23))
            elif cur["infinite_ammo"] and prev.get("chloroform") == 0 and cur.get("chloroform") == 1:
                out.add(S(23))
        return out

    def poll(self) -> set[str]:
        out: set[str] = set()
        try:
            if not self._ensure():
                return out
            base = self.backend.module_base()
            self._check_module(base, EXE_TIMESTAMP, EXE_SIZE)
            self.version = "Steam v1.02"
            all_levels = struct.unpack("<h", self._read(base + ALL_LEVELS, 2))[0]
            end = self._end_cutscene()
            difficulty = None
            cur = None
            level = None
            try:
                system = self._ptr(base + SYS_INTERFACE)
                difficulty = self._i32(system + 0x7A0)
                edb = self._ptr(system + 0x98)
                level = decode_map(self._read(edb + 0xBC2, 5))
            except MemoryReadError:
                system = edb = None

            if level in MAP_OFFSETS and difficulty in DIFFICULTIES:
                try:
                    control = self._ptr(self._ptr(self._ptr(base + LEVEL_DATA) + 0x28) + MAP_OFFSETS[level])
                    timer = self._timer(base)
                    raw = self._read(control + 0x208, 28)
                    values = struct.unpack("<7i", raw)
                    if any(v < 0 or v > 100000 for v in values):
                        raise MemoryReadError("invalid mission statistics")
                    stats = dict(zip(
                        ("headshots", "enemies_harmed", "enemies_killed", "innocents_harmed",
                         "innocents_killed", "alerts", "close_encounters"), values))
                    stats["shots_fired"] = None
                    manager = self._ptr(edb + 0x04)
                    context = (level, edb, manager, control)
                    hero = None
                    weapon = None
                    chloroform = None
                    try:
                        hero = self.find_hero(base, manager, context)
                        if hero:
                            shots = self._i32(hero + 0x11C7)  # ZHITMAN2::WeaponShotFired
                            if 0 <= shots <= 1000000:
                                stats["shots_fired"] = shots
                            chloroform = self._read(hero + 0x11E0, 1)[0]
                            weapon = self.right_hand(manager, hero)
                    except (MemoryReadError, UnicodeDecodeError):
                        weapon = None
                    # Discard a snapshot if the game changed scenes during the read.
                    if (self._ptr(base + SYS_INTERFACE) != system
                            or self._ptr(system + 0x98) != edb
                            or decode_map(self._read(edb + 0xBC2, 5)) != level
                            or self._ptr(self._ptr(self._ptr(base + LEVEL_DATA) + 0x28)
                                         + MAP_OFFSETS[level]) != control):
                        raise MemoryReadError("scene changed during read")
                    cur = {
                        "level": level, "context": context, "difficulty": difficulty,
                        "stats": stats, "timer": timer, "hero": hero, "weapon": weapon,
                        "chloroform": chloroform,
                        "infinite_ammo": self._read(edb + 0xB98, 1)[0] != 0,
                    }
                except MemoryReadError:
                    cur = None

            loading = self._loading(base)
            prev = self.previous

            # Completion may coincide with the next scene, so evaluate the retained
            # snapshot of the mission that actually finished.
            transition_done = False
            if self.last_all_levels is not None and self.mission is not None:
                mission = self.mission
                expected = MISSION_TRANSITIONS.get(mission["level"])
                if expected == (self.last_all_levels, all_levels):
                    if cur is not None and cur["level"] == mission["level"] and not loading:
                        self._apply_current(prev, cur, out)
                        prev = cur
                        mission = self.mission or mission
                    out.update(self._complete(mission))
                    transition_done = True

            ending = (end == END_CUTSCENE_VALUE and self.last_end is not None
                      and self.last_end != end and all_levels == 409)
            if ending:
                mission = self.mission
                final_diff = difficulty if difficulty in DIFFICULTIES else None
                if mission is not None and mission["level"] == "C8-1":
                    if cur is not None and cur["level"] == "C8-1" and not loading and not transition_done:
                        self._apply_current(prev, cur, out)
                        prev = cur
                        mission = self.mission or mission
                    final_diff = mission["difficulty"]
                    out.update(self._complete(mission, final_diff))
                if final_diff in DIFFICULTIES:
                    for n, minimum in ((6, 1), (7, 2), (8, 3)):
                        if final_diff >= minimum:
                            out.add(S(n))

            self.last_all_levels = all_levels
            if end is not None:
                self.last_end = end

            if cur is not None and not loading and cur["timer"] > 0:
                if cur is not prev:
                    self._apply_current(self.previous, cur, out)
                self.previous = cur
            else:
                # Loading or leaving a mission breaks delta continuity.
                self.previous = None
                if loading or level not in MAP_OFFSETS:
                    self.hero = None
                    self.hero_context = None
                if level not in MAP_OFFSETS and not transition_done:
                    # Keep the last mission briefly only while a completion transition
                    # could still arrive; menus invalidate it to avoid stale completions.
                    if self.mission is not None:
                        self.mission["left"] = self.mission.get("left", 0) + 1
                        if self.mission["left"] > 10:
                            self.mission = None
            return out
        except (OSError, ValueError, struct.error, IndexError, AttributeError, UnicodeDecodeError):
            self.previous = None
            return out
        finally:
            if not self._injected and self.backend is not None:
                try:
                    alive = self.backend.read_bytes(self.backend.module_base(), 2) == b"MZ"
                except (OSError, ValueError, AttributeError):
                    alive = False
                if not alive:
                    self.close()

    def _apply_current(self, prev: dict | None, cur: dict, out: set[str]) -> None:
        stats = cur["stats"]
        if prev is not None:
            old = prev["stats"]
            reloaded = (
                prev["context"] != cur["context"]
                or (prev["hero"] is not None and cur["hero"] is not None and prev["hero"] != cur["hero"])
                or cur["timer"] < prev["timer"]
                or any(stats[k] < old[k] for k in stats
                       if stats[k] is not None and old[k] is not None)
            )
            if reloaded:
                prev = None
        if self.mission is None or self.mission["level"] != cur["level"]:
            self.mission = {"level": cur["level"], "stats": dict(stats),
                            "difficulty": cur["difficulty"], "completed": False}
        elif prev is None and self.mission.get("completed") and cur["timer"] > 0:
            # Replaying the same mission after completing it.
            if self.mission.get("context") != cur["context"] or cur["timer"] < self.mission.get("timer", 0):
                self.mission = {"level": cur["level"], "stats": dict(stats),
                                "difficulty": cur["difficulty"], "completed": False}

        if cur["timer"] > 0:
            if stats["enemies_killed"] + stats["innocents_killed"] >= 1:
                out.add(S(17))
            if stats["headshots"] >= 1:
                out.add(S(19))
            if stats["innocents_killed"] >= 1:
                out.add(S(20))
            out.update(self._weapon_events(prev, cur))
            mission = self.mission
            # After completion, the old map may remain briefly. Don't replace the
            # completed snapshot with a newly reset state.
            if not mission.get("completed"):
                mission["stats"] = dict(stats)
                mission["difficulty"] = cur["difficulty"]
            mission["context"] = cur["context"]
            mission["timer"] = cur["timer"]
            mission["left"] = 0


def default_state_path() -> Path:
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser() / "hitman_2_6850_state.json"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "hitman_2_6850_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "hitman_2_6850_state.json"


def discover_save_dirs() -> list[Path]:
    roots: list[Path] = []
    installs: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            for hive, keyname, value in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"Software\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, keyname) as key:
                        v, _ = winreg.QueryValueEx(key, value)
                        if v:
                            roots.append(Path(str(v)))
                except OSError:
                    pass
            for keyname in (
                r"Software\Eidos Interactive\Hitman 2",
                r"Software\WOW6432Node\Eidos Interactive\Hitman 2",
            ):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, keyname) as key:
                        v, _ = winreg.QueryValueEx(key, "InstallDir")
                        if v:
                            installs.append(Path(str(v)))
                except OSError:
                    pass
        except ImportError:
            pass
    for env, default in (("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                         ("PROGRAMFILES", r"C:\Program Files")):
        pf = Path(os.environ.get(env, default))
        roots.append(pf / "Steam")
        installs.append(pf / "Eidos Interactive" / "Hitman 2 Silent Assassin")
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    if sys.platform != "win32":
        roots.extend([home / ".steam" / "steam", home / ".local" / "share" / "Steam"])

    libraries = list(roots)
    for root in roots:
        try:
            text = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for match in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', text):
            libraries.append(Path(match.group(1).replace("\\\\", "\\")))
    for lib in dict.fromkeys(libraries):
        names = ["Hitman 2 Silent Assassin", "Hitman 2", "Hitman 2 - Silent Assassin"]
        try:
            manifest = (lib / "steamapps" / "appmanifest_6850.acf").read_text(encoding="utf-8", errors="ignore")
            match = re.search(r'"installdir"\s+"([^"]+)"', manifest, re.IGNORECASE)
            if match:
                names.insert(0, match.group(1))
        except OSError:
            pass
        installs.extend(lib / "steamapps" / "common" / name for name in names)

    out: list[Path] = []
    local = os.environ.get("LOCALAPPDATA", "").strip()
    for install in installs:
        out.append(install / "Save")
        if local and sys.platform == "win32":
            wp = PureWindowsPath(str(install))
            if wp.drive and wp.root:
                out.append(Path(local) / "VirtualStore" / Path(*wp.parts[1:]) / "Save")
    out.extend(find_steam_userdata_dirs(APPID, [r for r in roots if r.is_dir()] or None))
    unique: list[Path] = []
    seen: set[str] = set()
    for p in out:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _load_catalog() -> dict[str, dict[str, Any]]:
    p = Path(__file__).resolve().parents[2] / "data" / "6850.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


MAX_SAVE_SIZE = 64 * 1024 * 1024


def supported_save(p: Path) -> bool:
    return p.suffix.lower() == ".blap" or re.fullmatch(r"\d+\.[123]", p.name) is not None


class Hitman2Adapter(GameAdapter):
    appid = APPID
    title = "Hitman 2: Silent Assassin"
    short_name = "Hitman 2"
    process_names = ("hitman2.exe",)
    default_test_slug = "01_1st_mission_complete"
    detection_status = "verified"

    def __init__(self, memory_backend: Any = None, state_path: Path | None = None) -> None:
        self._announced: set[str] = set()
        self.catalog = _load_catalog()
        self.state_path = Path(state_path) if state_path is not None else default_state_path()
        self.progress = new_progress()
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                unlocked = data.get("unlocked", [])
                if isinstance(unlocked, list):
                    self.progress["unlocked"] = [s for s in ALL_SLUGS if s in unlocked]
                golf = data.get("golf_club_kills", 0)
                if type(golf) is int and golf >= 0:
                    self.progress["golf_club_kills"] = golf
                knives = data.get("knives", [])
                if isinstance(knives, list):
                    self.progress["knives"] = [k for k in KNIVES if k in knives]
                sa = data.get("silent_assassin", {})
                if isinstance(sa, dict):
                    for diff in ("1", "2", "3"):
                        values = sa.get(diff, [])
                        if isinstance(values, list):
                            self.progress["silent_assassin"][diff] = list(dict.fromkeys(
                                v for v in values if isinstance(v, str) and v in MAP_OFFSETS and v != "C8-1"))
        except (OSError, ValueError, TypeError):
            pass
        self.memory_poller = Hitman2MemoryPoller(memory_backend, self.progress)
        self._stored = json.dumps(self.progress, sort_keys=True)
        self._runtime_dirs: list[Path] = []
        self._discovery_cache: list[Path] | None = None
        self._discovery_time = -100.0

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = super().save_dirs(extra_dirs)
        now = time.monotonic()
        if self._discovery_cache is None or now - self._discovery_time > 30:
            self._discovery_cache = discover_save_dirs()
            self._discovery_time = now
        backend = self.memory_poller.backend
        exe = getattr(backend, "exe_path", None) if backend is not None else None
        if exe:
            p = Path(exe).parent / "Save"
            if p not in self._runtime_dirs:
                self._runtime_dirs.append(p)
        seen = {str(p).lower() for p in out}
        for p in self._runtime_dirs + self._discovery_cache:
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                out.append(p)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[tuple[float, Path]] = []
        seen: set[str] = set()

        def add(p: Path) -> None:
            try:
                if not supported_save(p) or not p.is_file():
                    return
                st = p.stat()
                key = str(p).lower()
                if st.st_size < 25 or st.st_size > MAX_SAVE_SIZE or key in seen:
                    return
                # Numeric extensions are generic; only watch mid-mission files
                # associated with a Hitman 2 progression save.
                if p.suffix.lower() != ".blap":
                    sibling = p.with_suffix(".blap")
                    if not sibling.is_file() and not p.with_suffix(".BLAP").is_file():
                        return
                seen.add(key)
                found.append((st.st_mtime, p))
            except OSError:
                return

        def scan(d: Path, depth: int) -> None:
            try:
                entries = list(d.iterdir())
            except OSError:
                return
            for p in entries:
                try:
                    if p.is_dir():
                        if depth > 0 and not p.is_symlink():
                            scan(p, depth - 1)
                    else:
                        add(p)
                except OSError:
                    continue

        for d in self.save_dirs(extra_dirs):
            try:
                if d.is_file():
                    add(d)
                elif d.is_dir():
                    scan(d, 2)
            except OSError:
                continue
        found.sort(key=lambda x: x[0], reverse=True)
        return [p for _, p in found]

    def load_save_file(self, path: Path) -> dict[str, Any]:
        path = Path(path)
        with path.open("rb") as f:
            data = f.read(MAX_SAVE_SIZE + 1)
        if len(data) > MAX_SAVE_SIZE:
            raise SaveError("save file too large")
        return parse_bytes(data, path.name)

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            return parse_save_bytes(data)
        except (ValueError, struct.error, IndexError, TypeError, OverflowError, zlib.error):
            return None

    def _store(self) -> None:
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self.progress), encoding="utf-8")
            os.replace(tmp, self.state_path)
            self._stored = json.dumps(self.progress, sort_keys=True)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _unlocks(self, slugs: Any, source: str) -> list[tuple[str, str]]:
        selected = set(slugs) | set(self.progress["unlocked"])
        self.progress["unlocked"] = [s for s in ALL_SLUGS if s in selected]
        if json.dumps(self.progress, sort_keys=True) != self._stored:
            self._store()
        out = []
        for slug in ALL_SLUGS:
            if slug in selected and slug not in self._announced:
                self._announced.add(slug)
                title = (self.catalog.get(slug) or {}).get("title", slug)
                out.append((slug, f"{title} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        found = set(evaluate(parsed))
        if parsed.get("type") == "progression":
            for mission in parsed.get("missions", []):
                if mission.get("silent_assassin"):
                    found.update(record_silent_assassin(
                        self.progress, mission["level"], parsed.get("difficulty_code", 0)))
        return self._unlocks(found, "save")

    def poll_telemetry(self) -> list[tuple[str, str]]:
        return self._unlocks(self.memory_poller.poll(), "live")

    def close(self) -> None:
        self.memory_poller.close()

    def format_save(self, parsed: dict[str, Any]) -> str:
        if parsed.get("type") == "mid_mission":
            return (f"[Hitman 2: Silent Assassin: mid-mission part {parsed.get('part')}; "
                    f"{parsed.get('current_level') or parsed.get('scene') or 'world state'}]")
        return (f"[Hitman 2: Silent Assassin: {parsed['difficulty']}; "
                f"{len(parsed['completed_missions'])} completed missions; "
                f"{len(parsed['collected_weapons'])} collected weapons]")


Hitman2Adapter.catalog = _load_catalog()
