r"""Hitman: Contracts (Steam AppID 247430) adapter.

Read-only parser for <game directory>\Save\*.blap and mid-mission saves,
plus read-only live memory tracking for Steam Build 116 HitmanContracts.exe.
"""

from __future__ import annotations

import copy
import ctypes
import datetime
import hashlib
import json
import os
import re
import struct
import sys
import time
import zlib
from collections import Counter
from pathlib import Path, PureWindowsPath
from typing import Any

from .base import GameAdapter, find_steam_userdata_dirs
from .saints_row_2_9480 import _find_module_base

APPID = 247430

ALL_SLUGS = ['1st_mission_complete',
 'silent_assassin',
 '5_normal_silent_assassins',
 '5_expert_silent_assassins',
 '5_professional_silent_assassins',
 'normal_mode_complete',
 'expert_mode_complete',
 'professional_mode_complete',
 'all_firearms_collected',
 'all_melee_weapons_found',
 'all_hand_guns_collected',
 'all_machine_guns_collected',
 'all_assault_rifles_collected',
 'all_shotguns_collected',
 'all_sniper_rifles_collected',
 'all_heavy_weapons_collected',
 '1st_kill',
 '47_kills_in_a_mission',
 'headshot',
 'killed_the_wrong_guy',
 'sleep_well',
 'double_eagle',
 'minigun',
 'termination',
 'ghost_buster']

POINTS = {'1st_mission_complete': 20,
 'silent_assassin': 20,
 '5_normal_silent_assassins': 40,
 '5_expert_silent_assassins': 40,
 '5_professional_silent_assassins': 80,
 'normal_mode_complete': 20,
 'expert_mode_complete': 40,
 'professional_mode_complete': 80,
 'all_firearms_collected': 80,
 'all_melee_weapons_found': 20,
 'all_hand_guns_collected': 20,
 'all_machine_guns_collected': 20,
 'all_assault_rifles_collected': 20,
 'all_shotguns_collected': 20,
 'all_sniper_rifles_collected': 20,
 'all_heavy_weapons_collected': 20,
 '1st_kill': 20,
 '47_kills_in_a_mission': 80,
 'headshot': 40,
 'killed_the_wrong_guy': 20,
 'sleep_well': 40,
 'double_eagle': 40,
 'minigun': 40,
 'termination': 80,
 'ghost_buster': 80}

RULES = {'1st_mission_complete': {'type': 'any_mission'},
 'silent_assassin': {'type': 'silent_assassin', 'count': 1},
 '5_normal_silent_assassins': {'type': 'silent_assassin', 'count': 5, 'difficulty': 'Normal'},
 '5_expert_silent_assassins': {'type': 'silent_assassin', 'count': 5, 'difficulty': 'Expert'},
 '5_professional_silent_assassins': {'type': 'silent_assassin',
                                     'count': 5,
                                     'difficulty': 'Professional'},
 'normal_mode_complete': {'type': 'campaign', 'difficulty': 'Normal'},
 'expert_mode_complete': {'type': 'campaign', 'difficulty': 'Expert'},
 'professional_mode_complete': {'type': 'campaign', 'difficulty': 'Professional'},
 'all_firearms_collected': {'type': 'weapons', 'category': 'firearms'},
 'all_melee_weapons_found': {'type': 'live_ram_inventory_collection',
                             'templates': ['CC_FiberWire',
                                           'CC_Syringe',
                                           'CC_StunGun',
                                           'CC_Knife_Kitchen',
                                           'CC_MeatHook',
                                           'CC_Knife_MeatCleaver',
                                           'CC_FirePoker',
                                           'CC_Shovel',
                                           'CC_CueStick',
                                           'CC_Sword_Chinese',
                                           'CC_BoltGun'],
                             'aliases': {'CC_Knife_MeatCleacer': 'CC_Knife_MeatCleaver'}},
 'all_hand_guns_collected': {'type': 'weapons', 'category': 'handguns'},
 'all_machine_guns_collected': {'type': 'weapons', 'category': 'machine_guns'},
 'all_assault_rifles_collected': {'type': 'weapons', 'category': 'assault_rifles'},
 'all_shotguns_collected': {'type': 'weapons', 'category': 'shotguns'},
 'all_sniper_rifles_collected': {'type': 'weapons', 'category': 'sniper_rifles'},
 'all_heavy_weapons_collected': {'type': 'weapons', 'category': 'heavy_weapons'},
 '1st_kill': {'type': 'any_stat', 'stats': ['enemies_killed', 'innocents_killed']},
 '47_kills_in_a_mission': {'type': 'exact_kills', 'count': 47, 'enable_save_detection': False},
 'headshot': {'type': 'stat', 'stat': 'headshots'},
 'killed_the_wrong_guy': {'type': 'stat', 'stat': 'innocents_killed'},
 'sleep_well': {'type': 'live_ram_actor_flag_transition',
                'list': 'TrackLinkObjects',
                'offset': '0x75E',
                'bit_mask': '0x08',
                'transition': '0->1'},
 'double_eagle': {'type': 'weapon', 'aliases': ['Gun_DesertEagle_Dual']},
 'minigun': {'type': 'weapon', 'aliases': ['Spec_MiniGun']},
 'termination': {'type': 'live_ram_inventory_item_on_map',
                 'map': 'C07-1',
                 'geom_name': 'FlowerPumpGun',
                 'template_name': 'Rifle_Spas12'},
 'ghost_buster': {'type': 'live_ram_actor_death_on_map',
                  'map': 'C07-1',
                  'actor_ref_pointer': {'rva': '0x3947C0', 'offsets': ['0xBE0']},
                  'is_alive_offset': '0x527',
                  'transition': 'nonzero->0'}}

WEAPON_CATEGORIES = {'handguns': [['Gun_Hardballer'],
              ['Gun_CZ-G2000'],
              ['Gun_Hardballer_Silenced'],
              ['Gun_SIG-220'],
              ['Gun_Glock18'],
              ['Gun_500Magnum'],
              ['Gun_DesertEagle'],
              ['Gun_CZ-G2000_Dual'],
              ['Gun_Hardballer_Silenced_Dual'],
              ['Gun_500Magnum_Dual'],
              ['Gun_SIG-220_Dual'],
              ['Gun_Glock18_Dual'],
              ['Gun_DesertEagle_Dual']],
 'machine_guns': [['Smg_SteyrAug'],
                  ['Smg_RugerMP9 '],
                  ['Smg_UziMicro'],
                  ['Smg_UziMicro_Silenced'],
                  ['Rifle_M60'],
                  ['Smg_MP5-A3'],
                  ['Smg_UziMicro_Dual'],
                  ['Smg_MP5-A3_Silenced'],
                  ['Smg_UziMicro_Silenced_Dual'],
                  ['Spec_MiniGun']],
 'assault_rifles': [['Rifle_AK47'],
                    ['Rifle_M4A1'],
                    ['Rifle_M4A1_Silenced'],
                    ['Rifle_AK47_Silenced']],
 'shotguns': [['Rifle_Spas12'],
              ['Rifle_Shotgun'],
              ['Gun_SawnOffShutgun'],
              ['Gun_SawnOffShutgun_Dual']],
 'sniper_rifles': [['Rifle_Sniper_Enforcer'],
                   ['Rifle_Sniper_Dragunov'],
                   ['Rifle_Sniper_R93'],
                   ['Rifle_Sniper_WaltherWA2000'],
                   ['Rifle_Sniper_PGM'],
                   ['Rifle_Sniper_PGM_Silenced']],
 'heavy_weapons': [['Rifle_M60'], ['Spec_MiniGun']],
 'firearms': [['Gun_Hardballer'],
              ['Gun_CZ-G2000'],
              ['Gun_Hardballer_Silenced'],
              ['Gun_SIG-220'],
              ['Gun_Glock18'],
              ['Gun_500Magnum'],
              ['Gun_DesertEagle'],
              ['Gun_CZ-G2000_Dual'],
              ['Gun_Hardballer_Silenced_Dual'],
              ['Gun_500Magnum_Dual'],
              ['Gun_SIG-220_Dual'],
              ['Gun_Glock18_Dual'],
              ['Gun_DesertEagle_Dual'],
              ['Smg_SteyrAug'],
              ['Smg_RugerMP9 '],
              ['Smg_UziMicro'],
              ['Smg_UziMicro_Silenced'],
              ['Rifle_M60'],
              ['Smg_MP5-A3'],
              ['Smg_UziMicro_Dual'],
              ['Smg_MP5-A3_Silenced'],
              ['Smg_UziMicro_Silenced_Dual'],
              ['Spec_MiniGun'],
              ['Rifle_AK47'],
              ['Rifle_M4A1'],
              ['Rifle_M4A1_Silenced'],
              ['Rifle_AK47_Silenced'],
              ['Rifle_Spas12'],
              ['Rifle_Shotgun'],
              ['Gun_SawnOffShutgun'],
              ['Gun_SawnOffShutgun_Dual'],
              ['Rifle_Sniper_Enforcer'],
              ['Rifle_Sniper_Dragunov'],
              ['Rifle_Sniper_R93'],
              ['Rifle_Sniper_WaltherWA2000'],
              ['Rifle_Sniper_PGM'],
              ['Rifle_Sniper_PGM_Silenced']]}

MELEE = ['CC_FiberWire',
 'CC_Syringe',
 'CC_StunGun',
 'CC_Knife_Kitchen',
 'CC_MeatHook',
 'CC_Knife_MeatCleaver',
 'CC_FirePoker',
 'CC_Shovel',
 'CC_CueStick',
 'CC_Sword_Chinese',
 'CC_BoltGun']

MISSIONS = {
    "C01-1": "Asylum Aftermath",
    "C01-2": "The Meat King's Party",
    "C02-1": "The Bjarkhov Bomb",
    "C03-1": "Beldingford Manor",
    "C06-1": "Rendezvous in Rotterdam",
    "C06-2": "Deadly Cargo",
    "C07-1": "Traditions of the Trade",
    "C08-1": "Slaying a Dragon",
    "C08-2": "The Wang Fou Incident",
    "C08-3": "The Seafood Massacre",
    "C08-4": "Lee Hong Assassination",
    "C09-1": "Hunter and Hunted",
}
ORDER = list(MISSIONS)
DIFFICULTIES = {1: "Normal", 2: "Expert", 3: "Professional"}
STATS = ["shots_fired", "close_encounters", "headshots", "alerts",
         "enemies_killed", "enemies_harmed", "innocents_killed", "innocents_harmed"]

# Maximum combinations published by Attrup/StatTracker and Deji69/hitman-contracts-ratings.
SA_COMBINATIONS = [
    (999,0,999,1,0,0,0,0),(2,1,1,0,0,0,0,0),(2,1,0,0,0,1,0,0),
    (2,0,1,1,0,1,0,0),(2,0,0,0,0,2,0,0),(1,1,1,0,0,2,0,0),
    (1,1,0,0,1,0,0,0),(1,1,0,0,0,3,0,0),(1,0,1,1,1,0,0,0),
    (1,0,1,1,0,3,0,0),(1,0,0,1,1,1,0,0),(1,0,0,1,0,4,0,0),
    (0,1,0,0,1,2,0,0),(0,1,0,0,0,5,0,0),(0,0,0,1,1,3,0,0),
    (0,0,0,1,2,0,0,0),(0,0,0,1,0,6,0,0),
]

class SaveError(ValueError):
    pass

def need(cond, msg):
    if not cond:
        raise SaveError(msg)

def u32(b, o):
    need(0 <= o and o + 4 <= len(b), f"truncated integer at {o:#x}")
    return struct.unpack_from("<I", b, o)[0]

def xstr(b, o, size=60):
    need(0 <= o < len(b), f"truncated string at {o:#x}")
    end = b.find(b"\0", o, min(len(b), o + size))
    need(end >= 0, f"unterminated string at {o:#x}")
    d = bytes(c ^ 0xED for c in b[o:end])
    need(all(32 <= c < 127 for c in d), f"invalid encoded string at {o:#x}")
    return d.decode("ascii")

def canonical(name):
    n = re.sub(r"_(PICKUP|01)$", "", name)
    return n

def dual_capable(name):
    return name.startswith("Gun_") or name.startswith("Smg_UziMicro")

def weapon_set(items):
    """Dual weapons are stored as two instances of the same base weapon."""
    counts = Counter(canonical(x) for x in items)
    out = set()
    for name, count in counts.items():
        if name.endswith("_Dual"):
            base = name[:-5]
            out.add(base)
            out.add(name)
            continue
        out.add(name)
        if dual_capable(name) and count >= 2:
            out.add(name + "_Dual")
    return out

def is_sa(mid, stats):
    v = tuple(stats[k] for k in STATS)
    if mid == "C01-1" and stats["close_encounters"] > 0:
        return False
    return any(all(a <= b for a, b in zip(v, c)) for c in SA_COMBINATIONS)

def mission(mid, values, completed, difficulty):
    stats = {k: values[i] for i, k in enumerate(STATS)}
    return {
        "id": mid, "name": MISSIONS[mid], "completed": completed,
        "difficulty": difficulty, "stats": stats,
        "stealth": values[8], "aggression": values[9],
        "time_seconds": values[10], "extra_flag": values[11],
        "silent_assassin": bool(completed and is_sa(mid, stats)),
    }

def decompress_section_bytes(b):

    need(len(b) >= 21, f"truncated section")
    a, unpacked, level, unpacked2, packed = struct.unpack_from("<5I", b)
    need(a == packed == len(b) - 12 and unpacked == unpacked2,
         f"invalid section header")
    need(unpacked <= 64 * 1024 * 1024, f"section too large")
    try:
        d = zlib.decompressobj(-15)
        out = d.decompress(b[21:], unpacked + 1)
    except zlib.error as e:
        raise SaveError(f"invalid deflate data: {e}") from e
    need(d.eof and len(out) == unpacked, f"decompressed size mismatch")
    return out


def named_variables(d):
    """Read serialized GlobalCom variables: [size][name len][ptr][value len][name][value][type]."""
    out = {}
    for i in range(0, len(d) - 20):
        nl = d[i + 4]
        if not 2 <= nl <= 128 or d[i+5] or d[i+6] or d[i+7]:
            continue
        total = struct.unpack_from("<I", d, i)[0]
        vl = struct.unpack_from("<I", d, i + 12)[0]
        if total not in (nl + 16, nl + vl + 12):
            continue
        start = i + 16
        if start + nl > len(d) or d[start+nl-1] != 0:
            continue
        name = d[start:start+nl-1]
        if not all(33 <= c < 127 for c in name):
            continue
        vl = struct.unpack_from("<I", d, i + 12)[0]
        end = start + nl + vl
        if vl > 4096 or end + 4 > len(d):
            continue
        v = d[start+nl:end]
        typ = struct.unpack_from("<I", d, end)[0]
        if typ == 10:
            value = v.split(b"\0")[0].decode("latin1")
        elif len(v) == 4 and typ == 3:
            value = struct.unpack("<f", v)[0]
        elif len(v) == 4:
            value = struct.unpack("<I", v)[0]
        else:
            continue
        out[name.decode("ascii")] = value
    return out

def parse_bytes(b):
    need(len(b) >= 0x88 + 52, "file too short")
    need(u32(b, 0) == 1 and b[8:15] == b"Header\0", "not a Hitman: Contracts .blap file")
    diff = u32(b, 0x90)
    need(diff in DIFFICULTIES, f"invalid difficulty {diff}")
    difficulty = DIFFICULTIES[diff]
    flag = b[0x88 + 20]
    need(flag in (0, 1), f"unknown save type {flag}")
    post = flag == 1
    ft = struct.unpack_from("<Q", b, 0x88)[0]
    try:
        saved = (datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)
                 + datetime.timedelta(microseconds=ft // 10)).isoformat()
    except OverflowError as e:
        raise SaveError("invalid timestamp") from e

    maps = [xstr(b, 0x88 + o, 8) for o in (21, 29, 37)]
    for m in maps:
        need(m == "" or m in MISSIONS or m == "C00-1", f"unknown map {m!r}")

    count = u32(b, 0x88 + 45)
    need(1 <= count <= 256, f"invalid collection count {count}")
    collection = []
    off = 0x88
    for k in range(count):
        no = off + (53 if k == 0 else 52)
        collection.append(xstr(b, no))
        off += 133 if k == 0 else 132
    need(b[off:off+8] == b[0x88:0x90], "collection boundary mismatch")

    selected_count = u32(b, off + 48)
    need(selected_count <= 256, "invalid selected inventory count")
    selected, missions, ammo = [], [], []
    warnings = []
    progress = u32(b, 0x84)

    if selected_count:
        need(not post, "unexpected selected inventory in post-mission save")
        for k in range(selected_count):
            no = off + (56 if k == 0 else 52)
            selected.append(xstr(b, no))
            off += 136 if k == 0 else 132
        need(b[off:off+8] == b[0x88:0x90], "selected inventory boundary mismatch")
        need(len(b) - off == 56, "unexpected mid-mission trailer length")
    else:
        need(post, "mid-mission save has no selected inventory")
        mc = u32(b, off + 52)
        need(mc <= 12, f"invalid mission count {mc}")
        p = off + 60
        if progress > 12:
            warnings.append(f"nonstandard campaign progress value {progress}; using recorded mission history only")
        for k in range(mc):
            need(p + 184 <= len(b), "truncated mission record")
            mid = b[p:p+5].decode("ascii", errors="replace")
            need(mid in MISSIONS and b[p+5] == 0, f"invalid mission at {p:#x}")
            need(b[p+20:p+26] == b[p:p+6] and b[p+128:p+134] == b[p:p+6],
                 f"mission identifier mismatch at {p:#x}")
            values = list(struct.unpack_from("<12I", b, p + 136))
            need(all(v < 100000 for v in values[:11]), f"implausible mission statistics for {mid}")
            if progress <= 12:
                completed = ORDER.index(mid) < progress
            else:
                # The lone anomalous sample contains a full history. Do not infer
                # completion of the final mission from an unknown counter.
                completed = k < mc - 1
            missions.append(mission(mid, values, completed, difficulty))
            p += 188
        p -= 4
        ac = u32(b, p)
        need(ac <= 256, f"invalid ammo count {ac}")
        for k in range(ac):
            ammo.append(xstr(b, p + 8 + k * 136))
        expected = p + 8 + (ac - 1) * 136 + 132 if ac else p + 8
        need(len(b) == expected, f"unexpected end of file: {len(b)} != {expected}")

    return {
        "save_type": "post_mission" if post else "mid_mission",
        "saved_at_utc": saved,
        "difficulty": difficulty,
        "difficulty_id": diff,
        "current_map": maps[2],
        "current_mission": MISSIONS.get(maps[2], "Training" if maps[2] == "C00-1" else None),
        "map_fields": maps,
        "progress_raw": progress if post else None,
        "collection": collection,
        "selected_inventory": selected,
        "ammo": ammo,
        "missions": missions,
        "warnings": warnings,
    }


def read_limited(path: Path) -> bytes:
    with Path(path).open("rb") as f:
        b = f.read(64 * 1024 * 1024 + 1)
    need(len(b) <= 64 * 1024 * 1024, "save file too large")
    return b


def decompress_section(path: Path) -> bytes:
    b = read_limited(path)
    out = decompress_section_bytes(b)
    need(len(b) >= 25 and b[20] == 0 and struct.unpack_from("<I", b, 8)[0] == 6,
         "invalid mid-mission section header")
    d = zlib.decompressobj(-15)
    d.decompress(b[21:])
    need(d.unused_data == struct.pack(">I", zlib.adler32(out)), "mid-mission checksum mismatch")
    return out


def companion(path: Path, n: int) -> Path:
    p = path.with_suffix(f".{n}")
    return p


def parse_file(path: Path, data: bytes | None = None) -> dict:
    path = Path(path)
    if path.suffix in (".1", ".2", ".3"):
        sibling = path.with_suffix(".blap")
        if not sibling.is_file():
            sibling = path.with_suffix(".BLAP")
        path = sibling
        data = None
    b = read_limited(path) if data is None else data
    result = parse_bytes(b)
    sections = {}
    for n in (1, 2):
        sp = companion(path, n)
        if result["save_type"] == "mid_mission" and sp.exists():
            sections[n] = decompress_section(sp)
    if 1 in sections:
        match = re.search(rb"(C\d\d-\d)\\", sections[1])
        need(match is not None, "section 1 has no scene name")
        need(match.group(1).decode() == result["current_map"], "section 1 scene disagrees with .blap")
    if 2 in sections:
        apply_midmission_history(result, sections[2])
    result["history_available"] = result["save_type"] == "post_mission" or 2 in sections
    if not result["history_available"]:
        result["warnings"].append("mid-mission save is missing companion section .2; mission history unavailable")
    result["completed_missions"] = [x["id"] for x in result["missions"] if x["completed"]]
    return result


def apply_midmission_history(result: dict, section: bytes) -> None:
    vs = named_variables(section)
    need("NST" in vs and "NC" in vs, "section 2 missing profile counters")
    need(type(vs["NST"]) is int and 0 <= vs["NST"] <= 12, "invalid mission count")
    need(type(vs["NC"]) is int and 0 <= vs["NC"] <= 256, "invalid collection count")
    base = 0 if "c0" in vs else 1
    coll = [vs.get(f"c{i}") for i in range(base, base + vs["NC"])]
    need(all(isinstance(x, str) for x in coll), "section 2 collection incomplete")
    need(coll == result["collection"], "section 2 collection disagrees with .blap")
    if "strCurrentScene" in vs:
        need(decode_map(vs["strCurrentScene"]) == (result["current_map"] or None),
             "section 2 scene disagrees with .blap")
    if "lethed" in vs:
        need(vs["lethed"] == result["difficulty_id"], "section 2 difficulty disagrees with .blap")
    found = []
    for mid in ORDER:
        if f"{mid}0" not in vs:
            continue
        need(vs[f"{mid}0"] == mid, "section 2 mission mismatch")
        f = [vs.get(f"{mid}{i}") for i in range(1, 7)]
        need(all(type(x) is int for x in f), f"section 2 incomplete stats for {mid}")
        values = [
            f[0] & 0xFFFF, f[0] >> 16,
            f[1] & 0xFFFF, f[1] >> 16,
            f[2] & 0xFFFF, f[2] >> 16, f[3] & 0xFFFF, f[3] >> 16,
            f[4] & 0xFF, ((f[4] >> 8) & 0x7FFF) // 8,
            f[5], (f[4] >> 22) & 3,
        ]
        found.append(mission(mid, values, True, result["difficulty"]))
    need(len(found) == vs["NST"], "section 2 mission count mismatch")
    result["missions"] = found


def decode_map(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    level = value[:5].upper()
    if len(value) > 5 and value[5] not in (chr(92), "/"):
        return None
    return level if level in MISSIONS or level == "C00-1" else None


def weapon_unlocks(items: list[str]) -> set[str]:
    weapons = weapon_set(items)
    out = set()
    for slug, c in RULES.items():
        if c["type"] == "weapons":
            if all(any(alias in weapons for alias in group)
                   for group in WEAPON_CATEGORIES[c["category"]]):
                out.add(slug)
        elif c["type"] == "weapon" and any(x in weapons for x in c["aliases"]):
            out.add(slug)
    return out


def evaluate(parsed: dict) -> list[str]:
    if not parsed or parsed.get("save_type") not in ("post_mission", "mid_mission"):
        return []
    completed = [x for x in parsed.get("missions", []) if x["completed"]]
    ids = {x["id"] for x in completed}
    unlocked = weapon_unlocks(parsed.get("collection", []))
    for slug, c in RULES.items():
        t = c["type"]
        ok = False
        if t == "any_mission":
            ok = bool(completed)
        elif t == "campaign":
            ok = parsed["difficulty"] == c["difficulty"] and set(ORDER) <= ids
        elif t == "silent_assassin":
            ds = c.get("difficulty")
            ok = len({x["id"] for x in completed if x["silent_assassin"]
                      and (ds is None or x["difficulty"] == ds)}) >= c["count"]
        elif t == "stat":
            ok = any(x["stats"][c["stat"]] > 0 for x in completed)
        elif t == "any_stat":
            ok = any(x["stats"][k] > 0 for x in completed for k in c["stats"])
        if ok:
            unlocked.add(slug)
    return [s for s in ALL_SLUGS if s in unlocked]


def new_progress() -> dict:
    return {"unlocked": [], "melee": [], "silent_assassin": {"1": [], "2": [], "3": []}}


def record_silent_assassin(progress: dict, level: str, difficulty: Any) -> set[str]:
    if level not in MISSIONS:
        return set()
    out = {"silent_assassin"}
    if difficulty in DIFFICULTIES:
        levels = progress["silent_assassin"][str(difficulty)]
        if level not in levels:
            levels.append(level)
    for slug, c in RULES.items():
        if c["type"] == "silent_assassin" and "difficulty" in c:
            for diff, name in DIFFICULTIES.items():
                if name == c["difficulty"] and len(set(progress["silent_assassin"][str(diff)])) >= c["count"]:
                    out.add(slug)
    return out

READ_ONLY_ACCESS = 0x0010 | 0x0400  # PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
PREFERRED_IMAGE_BASE = 0x00400000
EXE_TIMESTAMP = 0x52B2D458
EXE_SIZE = 0x4C5000
GLOBAL_COM = 0x390D08
GLOBAL_COM_USED = 0x390D14
GLOBAL_COM_BUFFER = 0x390D18
ROUT_MGR = 0x394570
SYS_INTERFACE = 0x39457C
HITMAN = 0x3947B0
LEVEL_CONTROL = 0x3947C0
INVENTORY_VTABLE = 0x31B290

class MemoryReadError(ValueError):
    pass


def _valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x00010000 <= addr < 0xFFFE0000


def _find_pid() -> int | None:
    if sys.platform != "win32":
        return None
    from . import _running_process_ids
    pids = _running_process_ids("hitmancontracts.exe")
    return pids[0] if pids else None


class WindowsHitmanContractsMemoryBackend:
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
        base = _find_module_base(self.pid, "hitmancontracts.exe")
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




def decode_global_com(buf: bytes, base: int) -> dict[str, bytes]:
    """Decode CGlobalCom entries as walked by the Steam executable at 0x613920.

    Each entry has a 5-byte outer header (total size and active flag), followed
    by key length, type pointer, value length, key, and value.
    """
    out: dict[str, bytes] = {}
    off = 0
    while off < len(buf):
        if off + 5 > len(buf):
            raise MemoryReadError("truncated GlobalCom entry")
        size = struct.unpack_from("<I", buf, off)[0]
        if size < 5 or off + size > len(buf):
            raise MemoryReadError("invalid GlobalCom entry size")
        active = buf[off + 4]
        if active:
            if size < 17:
                raise MemoryReadError("truncated GlobalCom variable")
            keylen, typ, vlen = struct.unpack_from("<3I", buf, off + 5)
            start = off + 17
            end = start + keylen
            if keylen < 1 or end + vlen > off + size:
                raise MemoryReadError("invalid GlobalCom variable")
            key = buf[start:end]
            if key[-1:] != bytes([0]):
                raise MemoryReadError("unterminated GlobalCom key")
            try:
                name = key[:-1].decode("ascii").lower()
            except UnicodeDecodeError:
                name = ""
            if name:
                out[name] = bytes(buf[end:end + vlen])
        off += size
    return out


def com_string(values: dict[str, bytes], key: str) -> str | None:
    raw = values.get(key.lower())
    if raw is None:
        return None
    end = raw.find(bytes([0]))
    if end < 0:
        return None
    try:
        return raw[:end].decode("ascii")
    except UnicodeDecodeError:
        return None


def com_int(values: dict[str, bytes], key: str) -> int | None:
    raw = values.get(key.lower())
    if raw is None or len(raw) != 4:
        return None
    return struct.unpack("<I", raw)[0]


class HitmanContractsMemoryPoller:
    def __init__(self, backend: Any = None, progress: dict | None = None) -> None:
        self.backend = backend
        self._injected = backend is not None
        self._last_scan = -10.0
        self.version: str | None = None
        self.progress = progress if progress is not None else new_progress()
        self.saved_difficulty: int | None = None
        self.snapshot: dict | None = None
        self.reset()

    def reset(self) -> None:
        self.previous: dict | None = None
        self.ghost: tuple | None = None
        self.npcs: dict[tuple[int, int], bool] = {}
        self.track_link: int | None = None
        self.snapshot = None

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
        b = WindowsHitmanContractsMemoryBackend(pid)
        if not b.attached:
            b.close()
            return False
        self.backend = b
        return True

    def _check_module(self, base: int) -> None:
        dos = self._read(base, 64)
        if dos[:2] != b"MZ":
            raise MemoryReadError("invalid module header")
        pe = struct.unpack_from("<I", dos, 0x3C)[0]
        if not 64 <= pe <= 4096:
            raise MemoryReadError("invalid PE offset")
        hdr = self._read(base + pe, 84)
        if (hdr[:4] != b"PE" + bytes(2) or struct.unpack_from("<H", hdr, 4)[0] != 0x14C
                or struct.unpack_from("<I", hdr, 8)[0] != EXE_TIMESTAMP
                or struct.unpack_from("<H", hdr, 24)[0] != 0x10B
                or struct.unpack_from("<I", hdr, 80)[0] != EXE_SIZE):
            raise MemoryReadError("unsupported Hitman: Contracts module")

    def _string(self, addr: int, limit: int = 128) -> str:
        out = bytearray()
        while len(out) < limit:
            cur = addr + len(out)
            size = min(32, 4096 - cur % 4096, limit - len(out))
            try:
                chunk = self._read(cur, size)
            except MemoryReadError:
                # A valid string may end just before unreadable memory.
                chunk = bytearray()
                for j in range(size):
                    c = self._read(cur + j, 1)
                    chunk.extend(c)
                    if c == bytes([0]):
                        break
                chunk = bytes(chunk)
            end = chunk.find(bytes([0]))
            if end >= 0:
                out.extend(chunk[:end])
                return out.decode("latin1")
            out.extend(chunk)
        raise MemoryReadError("unterminated string")

    def _name(self, geom: int) -> str:
        p = self._u32(geom + 0x04)
        return self._string(p) if _valid_ptr(p) else ""

    def _globals(self, base: int) -> dict[str, bytes]:
        if self._u32(base + GLOBAL_COM) != base + 0x32CEEC:
            raise MemoryReadError("invalid GlobalCom object")
        used = self._u32(base + GLOBAL_COM_USED)
        if used > 0x2000:
            raise MemoryReadError("invalid GlobalCom size")
        if used == 0:
            return {}
        pointer = self._u32(base + GLOBAL_COM + 8)
        if pointer != base + GLOBAL_COM_BUFFER:
            raise MemoryReadError("unexpected GlobalCom buffer")
        return decode_global_com(self._read(pointer, used), base)

    def ref_to_geom(self, manager: int, ref: int) -> int | None:
        if not ref:
            return None
        try:
            if ref & 0x40000000:
                node = self._ptr(self._ptr(manager + 0x14) + 0x04) + (ref & 0x3FFFFFFF)
                if self._u32(node + 0x3C) & 0x04000000:
                    return None
            else:
                mask = self._u32(self._ptr(manager + 0x08) + 0x10)
                node = self._u32(self._ptr(manager + 0x0C) + (ref & mask) * 4)
                if not _valid_ptr(node):
                    return None
            geom = self._u32(node + 0x54)
            return geom if _valid_ptr(geom) else None
        except MemoryReadError:
            return None

    def ref_to_rout(self, base: int, ref: int) -> int | None:
        try:
            manager = self._ptr(base + ROUT_MGR)
            idx, gen = ref & 0x3FFFF, ref >> 18
            if self._u32(self._ptr(manager + 0x24) + idx * 4) >> 18 != gen:
                return None
            rout = self._u32(self._ptr(manager + 0x28) + idx * 4)
            return rout if _valid_ptr(rout) else None
        except MemoryReadError:
            return None

    def walk_reftab(self, table: int) -> list[int]:
        head = self._u32(table + 0x04)
        tail = self._u32(table + 0x08)
        block_dwords = self._u32(table + 0x10)
        stride = self._u32(table + 0x18)
        if not head:
            return []
        if not 1 <= stride <= 64 or block_dwords > 16384:
            raise MemoryReadError("invalid reference table")
        out: list[int] = []
        seen: set[int] = set()
        block = head
        while block:
            if block in seen or len(seen) >= 256:
                raise MemoryReadError("invalid reference table chain")
            seen.add(block)
            nxt = self._u32(block + 0x04)
            limit = self._u32(block + 0x08) if block == tail and nxt == 0 else block_dwords
            if limit > block_dwords or limit > 16384:
                raise MemoryReadError("invalid reference table block")
            if limit:
                raw = self._read(block + 0x10, limit * 4)
                for i in range(0, limit, stride):
                    ref = struct.unpack_from("<I", raw, i * 4)[0]
                    if ref and ref != 0xFFFFFFFF:
                        out.append(ref)
            if len(out) > 8192:
                raise MemoryReadError("reference table too large")
            block = nxt
        return out

    def _item(self, manager: int, ref: int) -> dict | None:
        item = self.ref_to_geom(manager, ref)
        if item is None:
            return None
        try:
            name = self._name(item)
            template = self.ref_to_geom(manager, self._u32(item + 0x4C))
            template_name = self._name(template) if template is not None else ""
            return {"ref": ref, "item": item, "name": name, "template": template_name}
        except MemoryReadError:
            return None

    def inventory(self, base: int, manager: int, hero: int) -> list[dict]:
        items: dict[int, dict] = {}
        try:
            routes = self._ptr(self._ptr(hero + 0x10) + 0x08)
            for ref in self.walk_reftab(routes):
                rout = self.ref_to_rout(base, ref)
                if rout is None:
                    continue
                try:
                    if self._u32(rout) != base + INVENTORY_VTABLE:
                        continue
                    for item_ref in self.walk_reftab(rout + 0x5C):
                        item = self._item(manager, item_ref)
                        if item is not None:
                            items[item["item"]] = item
                except MemoryReadError:
                    continue
        except MemoryReadError:
            pass
        try:
            if self._read(hero + 0x401, 1)[0]:
                item = self._item(manager, self._u32(hero + 0x3FD))
                if item is not None:
                    items[item["item"]] = item
        except MemoryReadError:
            pass
        return list(items.values())

    def find_track_link_objects(self, edb: int) -> int | None:
        root = self._ptr(edb + 0xAD8)
        if self.track_link is not None:
            try:
                if self._name(self.track_link) == "TrackLinkObjects":
                    return self.track_link
            except MemoryReadError:
                pass
            self.track_link = None
        node = self._u32(root + 0x40)
        seen: set[int] = set()
        while node:
            if node in seen or len(seen) >= 8192:
                raise MemoryReadError("invalid scene chain")
            seen.add(node)
            geom = self._u32(node + 0x54)
            if _valid_ptr(geom):
                try:
                    if self._name(geom) == "TrackLinkObjects":
                        self.track_link = geom
                        return geom
                except MemoryReadError:
                    pass
            node = self._u32(node + 0x60)
        return None

    def _snapshot(self, base: int) -> dict | None:
        values = self._globals(base)
        level = decode_map(com_string(values, "STRCurrentScene"))
        if level not in MISSIONS or com_int(values, "InsideMainMenu") not in (None, 0):
            return None
        system = self._ptr(base + SYS_INTERFACE)
        edb = self._ptr(system + 0xA5)
        manager = self._ptr(edb + 0x04)
        control = self._ptr(base + LEVEL_CONTROL)
        hero = self._ptr(base + HITMAN)
        timer = self._i32(system + 0x38)
        if timer < 0:
            raise MemoryReadError("invalid mission timer")
        completed = self._read(control + 0xB9B, 1)[0]
        if completed not in (0, 1):
            raise MemoryReadError("invalid mission completion flag")
        raw = struct.unpack("<7I", self._read(control + 0xB17, 28))
        stats = dict(zip(("headshots", "enemies_harmed", "enemies_killed", "innocents_harmed",
                          "innocents_killed", "alerts", "close_encounters"), raw))
        stats["close_encounters"] += self._u32(hero + 0x13DF)
        stats["shots_fired"] = self._u32(hero + 0x13DB)
        if any(v > 100000 for v in stats.values()):
            raise MemoryReadError("invalid mission statistics")
        difficulty = com_int(values, "lethed")
        if "lethed" not in values:
            difficulty = self.saved_difficulty
        if difficulty not in DIFFICULTIES:
            difficulty = None

        collection = None
        count = com_int(values, "NC")
        if count is not None and 0 <= count <= 256:
            first = 0 if "c0" in values else 1
            collected = [com_string(values, f"c{i}") for i in range(first, first + count)]
            if all(x is not None for x in collected):
                collection = collected

        inventory = self.inventory(base, manager, hero)
        ghost = None
        if level == "C07-1":
            ref = self._u32(control + 0xBE0)
            actor = self.ref_to_geom(manager, ref)
            if actor is not None:
                try:
                    ghost = (ref, actor, self._u32(actor + 0x527))
                except MemoryReadError:
                    pass

        npcs: dict[tuple[int, int], bool] = {}
        try:
            track = self.find_track_link_objects(edb)
            if track is not None:
                table = self._ptr(track + 0x18)
                for ref in self.walk_reftab(table):
                    actor = self.ref_to_geom(manager, ref)
                    if actor is not None:
                        try:
                            npcs[(ref, actor)] = bool(self._read(actor + 0x75E, 1)[0] & 0x08)
                        except MemoryReadError:
                            continue
        except MemoryReadError:
            npcs = {}

        after = self._globals(base)
        if (decode_map(com_string(after, "STRCurrentScene")) != level
                or self._ptr(base + SYS_INTERFACE) != system
                or self._ptr(system + 0xA5) != edb
                or self._ptr(base + LEVEL_CONTROL) != control
                or self._ptr(base + HITMAN) != hero
                or self._read(control + 0xB9B, 1)[0] != completed):
            raise MemoryReadError("scene changed during read")
        return {
            "level": level, "context": (level, edb, manager, control, hero),
            "timer": timer, "time_seconds": timer >> 10, "completed": completed,
            "stats": stats, "difficulty": difficulty, "inventory": inventory,
            "collection": collection, "ghost": ghost, "npcs": npcs,
        }

    def poll(self) -> set[str]:
        out: set[str] = set()
        try:
            if not self._ensure():
                return out
            base = self.backend.module_base()
            self._check_module(base)
            self.version = "Steam Build 116"
            cur = self._snapshot(base)
            if cur is None:
                self.reset()
                return out
            prev = self.previous
            stats = cur["stats"]
            if prev is not None and (
                prev["context"] != cur["context"]
                or cur["timer"] < prev["timer"]
                or (prev["difficulty"] is not None and cur["difficulty"] is not None
                    and prev["difficulty"] != cur["difficulty"])
                or any(stats[k] < prev["stats"][k] for k in stats)
            ):
                self.reset()
                prev = None

            if cur["timer"] > 0 or cur["completed"]:
                kills = stats["enemies_killed"] + stats["innocents_killed"]
                if kills > 0:
                    out.add("1st_kill")
                if stats["headshots"] > 0:
                    out.add("headshot")
                if stats["innocents_killed"] > 0:
                    out.add("killed_the_wrong_guy")

                inventory = cur["inventory"]
                melee = list(self.progress["melee"])
                for item in inventory:
                    name = canonical(item["template"])
                    name = RULES["all_melee_weapons_found"]["aliases"].get(name, name)
                    if name in MELEE and name not in melee:
                        melee.append(name)
                self.progress["melee"] = melee
                if set(MELEE) <= set(melee):
                    out.add("all_melee_weapons_found")

                if cur["level"] == "C07-1":
                    if any(item["name"] == "FlowerPumpGun"
                           or canonical(item["template"]) == "Rifle_Spas12" for item in inventory):
                        out.add("termination")
                    ghost = cur["ghost"]
                    if (ghost is not None and self.ghost is not None
                            and ghost[:2] == self.ghost[:2]
                            and self.ghost[2] != 0 and ghost[2] == 0):
                        out.add("ghost_buster")

                for key, unconscious in cur["npcs"].items():
                    if unconscious and self.npcs.get(key) is False:
                        out.add("sleep_well")

                # Double Eagle and Minigun describe picking up a weapon.
                for item in inventory:
                    name = canonical(item["template"])
                    if name == "Gun_DesertEagle_Dual":
                        out.add("double_eagle")
                    elif name == "Spec_MiniGun":
                        out.add("minigun")
                if cur["collection"] is not None:
                    out.update(weapon_unlocks(cur["collection"]))

                if prev is not None and prev["completed"] == 0 and cur["completed"] == 1:
                    level = cur["level"]
                    difficulty = cur["difficulty"]
                    out.add("1st_mission_complete")
                    if kills == 47:
                        out.add("47_kills_in_a_mission")
                    if is_sa(level, stats):
                        out.update(record_silent_assassin(self.progress, level, difficulty))
                    if level == "C09-1" and difficulty in DIFFICULTIES:
                        out.add(DIFFICULTIES[difficulty].lower() + "_mode_complete")

                self.ghost = cur["ghost"]
                self.npcs = dict(cur["npcs"])
                self.previous = cur
                self.snapshot = cur
            else:
                self.reset()
            return out
        except (OSError, ValueError, struct.error, IndexError, AttributeError, TypeError):
            self.reset()
            return out
        finally:
            if not self._injected and self.backend is not None:
                try:
                    alive = self.backend.read_bytes(self.backend.module_base(), 2) == b"MZ"
                except (OSError, ValueError, AttributeError):
                    alive = False
                if not alive:
                    self.close()


def default_state_path() -> Path:
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser() / "hitman_contracts_247430_state.json"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "hitman_contracts_247430_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "hitman_contracts_247430_state.json"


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
                r"Software\Eidos\Hitman Contracts",
                r"Software\WOW6432Node\Eidos\Hitman Contracts",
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
        installs.append(pf / "Eidos" / "Hitman Contracts")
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
        names = ["Hitman Contracts", "Hitman Contracts", "Hitman: Contracts"]
        try:
            manifest = (lib / "steamapps" / "appmanifest_247430.acf").read_text(encoding="utf-8", errors="ignore")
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
    p = Path(__file__).resolve().parents[2] / "data" / "247430.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


MAX_SAVE_SIZE = 64 * 1024 * 1024


def supported_save(p: Path) -> bool:
    return p.suffix.lower() == ".blap" or re.fullmatch(r"\d+\.[12]", p.name) is not None




class HitmanContractsAdapter(GameAdapter):
    appid = APPID
    title = "Hitman: Contracts"
    short_name = "Hitman: Contracts"
    process_names = ("hitmancontracts.exe",)
    default_test_slug = "1st_mission_complete"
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
                melee = data.get("melee", [])
                if isinstance(melee, list):
                    self.progress["melee"] = [k for k in MELEE if k in melee]
                sa = data.get("silent_assassin", {})
                if isinstance(sa, dict):
                    for diff in ("1", "2", "3"):
                        values = sa.get(diff, [])
                        if isinstance(values, list):
                            self.progress["silent_assassin"][diff] = list(dict.fromkeys(
                                v for v in values if isinstance(v, str) and v in MISSIONS))
        except (OSError, ValueError, TypeError):
            pass
        self.memory_poller = HitmanContractsMemoryPoller(memory_backend, self.progress)
        self._stored = json.dumps(self.progress, sort_keys=True)
        self._runtime_dirs: list[Path] = []
        self._discovery_cache: list[Path] | None = None
        self._discovery_time = -100.0
        self._latest_save_time = ""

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
                # associated with a Hitman: Contracts progression save.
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

    def load_save_file(self, path: Path, data: bytes | None = None) -> dict[str, Any]:
        return parse_file(Path(path), data)

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            result = parse_bytes(data)
            result["history_available"] = result["save_type"] == "post_mission"
            if not result["history_available"]:
                result["warnings"].append("mid-mission save requires its companion section .2 for mission history")
            result["completed_missions"] = [x["id"] for x in result["missions"] if x["completed"]]
            return result
        except (ValueError, struct.error, IndexError, TypeError, OverflowError, zlib.error):
            return None

    def parse_save_path(self, path: Path, data: bytes | None = None) -> dict[str, Any] | None:
        try:
            return self.load_save_file(path, data)
        except (OSError, ValueError, struct.error, IndexError, TypeError, OverflowError, zlib.error):
            return None

    def save_fingerprint(self, path: Path) -> str:
        path = Path(path)
        base = path if path.suffix.lower() == ".blap" else path.with_suffix(".blap")
        h = hashlib.sha256()
        for p in (base, base.with_suffix(".1"), base.with_suffix(".2")):
            try:
                with p.open("rb") as f:
                    data = f.read(MAX_SAVE_SIZE + 1)
                h.update(hashlib.sha256(data).digest())
            except OSError:
                h.update(bytes(32))
        return h.hexdigest()

    def inspect_save(self, path: Path, search_studs: int | None = None,
                     search_gold_bricks: int | None = None) -> dict[str, Any]:
        info = super().inspect_save(path, search_studs=search_studs, search_gold_bricks=search_gold_bricks)
        parsed = self.parse_save_path(path)
        if parsed is not None:
            info["parsed_summary"] = self.format_save(parsed)
        return info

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
        for m in parsed.get("missions", []):
            if m.get("completed") and m.get("silent_assassin"):
                found.update(record_silent_assassin(self.progress, m["id"], parsed.get("difficulty_id")))
        saved = parsed.get("saved_at_utc", "")
        if saved and saved >= self._latest_save_time:
            self._latest_save_time = saved
            self.memory_poller.saved_difficulty = parsed.get("difficulty_id")
        return self._unlocks(found, "save")

    def poll_telemetry(self) -> list[tuple[str, str]]:
        return self._unlocks(self.memory_poller.poll(), "live")

    def close(self) -> None:
        self.memory_poller.close()

    def format_save(self, parsed: dict[str, Any]) -> str:
        return (f"[Hitman: Contracts: {parsed['difficulty']}; "
                f"{len(parsed['completed_missions'])} completed missions; "
                f"{len(parsed['collection'])} collected items]")


HitmanContractsAdapter.catalog = _load_catalog()
