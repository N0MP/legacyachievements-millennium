#!/usr/bin/env python3
r"""F.E.A.R. (Steam AppID 21090) read-only RAM + save/profile achievement watcher.

100% read-only Windows ReadProcessMemory (PROCESS_VM_READ | PROCESS_QUERY_INFORMATION = 0x0410)
combined with save/profile monitoring under:
  - C:\Users\Public\Documents\Monolith Productions\FEAR\Save\Profile*\SinglePlayer\
  - C:\Users\Public\Documents\Monolith Productions\FEAR\Profiles\Profile*.gdb
  - C:\Users\Public\Documents\Monolith Productions\FEAR\Game.ini

Uses ONLY the unhooked PlayerObjList AOB signature in Gam*.tmp / GameServer.dll so it is
100% compatible with both vanilla Steam FEAR.exe (v1.08) and EchoPatch.

Pure Python 3 standard library.
"""

from __future__ import annotations

import configparser
import ctypes
import json
import math
import os
import struct
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

APPID = 21090
GAME_TITLE = "F.E.A.R."
PROCESS_NAMES: tuple[str, ...] = ("fear.exe",)

# Read-only Windows process access flags (never writes to game memory)
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
READ_ONLY_ACCESS = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION  # 0x0410
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
MODULE_FLAGS = TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32

# LiveSplit.FEAR verified world/loading offsets
RETAIL_10_EXE_SIZE = 10059776
WORLD_OFFSET_108 = 0x16C036
WORLD_OFFSET_10 = 0x163FCE
BLOADING_OFFSET_108 = 0x173DB0

# Unhooked EchoPatch PlayerObjList AOB signature (verified unique on Steam 1.08 + EchoPatch)
PLAYER_OBJ_LIST_AOB = (
    "8B 35 ?? ?? ?? ?? 3B 35 ?? ?? ?? ?? 74 2D 8B 06 85 C0 74 1B "
    "8B 88 ?? ?? 00 00 85 C9 74 11"
)

# Verified CPlayerObj struct offsets (live Steam 1.08 + EchoPatch)
OFF_M_HOBJECT = 0x08
OFF_M_DAMAGE = 0x668
OFF_M_HLASTDAMAGER = OFF_M_DAMAGE + 0x28       # 0x690 (u32)
OFF_M_FMAXHITPOINTS = OFF_M_DAMAGE + 0x74      # 0x6DC (f32)
OFF_M_FHITPOINTS = OFF_M_DAMAGE + 0x78         # 0x6E0 (f32)
OFF_M_FMAXARMORPOINTS = OFF_M_DAMAGE + 0x7C    # 0x6E4 (f32)
OFF_M_FARMORPOINTS = OFF_M_DAMAGE + 0x80       # 0x6E8 (f32)
OFF_M_DESTRUCTIBLEFLAGS = OFF_M_DAMAGE + 0x88  # 0x6F0 (u8)

OFF_M_ARSENAL = 0x780
OFF_M_PAMMO = OFF_M_ARSENAL + 0x2C             # 0x7AC (u32* -> 35 x u32)
OFF_M_HCURWEAPON = OFF_M_ARSENAL + 0x24        # 0x7A4 (HRECORD)
OFF_M_PWEAPONS = OFF_M_ARSENAL + 0x28          # 0x7A8 (CWeapon**)
OFF_DW_NUM_SHOTS_FIRED = 0x2454                # MissionStats.dwNumShotsFired
OFF_DW_NUM_ENEMY_KILLS = 0x2468                # MissionStats.dwNumEnemyKills
AMMO_ARRAY_COUNT = 35

OFF_M_EPLAYERSTATE = 0xA94                     # i32 (1=PS_ALIVE, 2=PS_DYING, 3=PS_DEAD)
OFF_DW_NUM_TIMES_KILLED = 0x2474               # u32
OFF_DW_HEADSHOT_HITS = 0x2480                  # MissionStats.dwHitLocations[HL_HEAD] (u32)

OFF_M_INVENTORY = 0x24A4
OFF_M_VEC_GEAR_BEGIN = OFF_M_INVENTORY + 0x28  # 0x24CC (u8* begin)
OFF_M_VEC_GEAR_END = OFF_M_INVENTORY + 0x2C    # 0x24D0 (u8* end)
OFF_M_FSLOWMO_CHARGE = OFF_M_INVENTORY + 0x5C  # 0x2500 (f32)
OFF_M_BSLOWMO_PLAYER = OFF_M_INVENTORY + 0x60  # 0x2504 (u8)
OFF_M_FSLOWMO_MAX = OFF_M_INVENTORY + 0x64     # 0x2508 (f32)

PLAYER_READ_SIZE = 0x2600

# Ordered F.E.A.R. single-player campaign worlds (22 levels: 01_Intro .. 22_Aftermath)
CAMPAIGN_WORLDS: tuple[str, ...] = (
    "intro",
    "docks",
    "wtf_entry",
    "wtf_ambush",
    "moody",
    "wtf_exfil",
    "atc_roof",
    "admin",
    "bishop_rescue",
    "bishop_evac",
    "mapes_elevator",
    "badge",
    "hives",
    "alice",
    "getting_out",
    "wades",
    "factory",
    "facility_upper",
    "facility_bypass",
    "vault",
    "alma",
    "aftermath",
)

MISSION_TO_WORLD: dict[str, str] = {
    "01_intro": "intro",
    "02_docks": "docks",
    "03_wtf_entry": "wtf_entry",
    "04_wtf_ambush": "wtf_ambush",
    "05_moody": "moody",
    "06_wtf_exfil": "wtf_exfil",
    "07_atc_roof": "atc_roof",
    "08_admin": "admin",
    "09_bishop_rescue": "bishop_rescue",
    "10_bishop_evac": "bishop_evac",
    "11_mapes_elevator": "mapes_elevator",
    "12_badge": "badge",
    "13_hives": "hives",
    "14_alice": "alice",
    "15_getting_out": "getting_out",
    "16_wades": "wades",
    "17_factory": "factory",
    "18_facility_upper": "facility_upper",
    "19_facility_bypass": "facility_bypass",
    "20_vault": "vault",
    "21_alma": "alma",
    "22_aftermath": "aftermath",
}

# Forward world transition -> Interval achievement slug
INTERVAL_TRANSITIONS: dict[tuple[str, str], str] = {
    ("docks", "wtf_entry"): "initiation",
    ("wtf_exfil", "atc_roof"): "water-treatment-facility",
    ("getting_out", "wades"): "armacham",
    ("factory", "facility_upper"): "slums",
    ("vault", "alma"): "secret-facility",
}

# Destination world -> Interval slug (used when Reload.sav is newly written on level entry)
RELOAD_ENTRY_INTERVAL: dict[str, str] = {
    "wtf_entry": "initiation",
    "atc_roof": "water-treatment-facility",
    "wades": "armacham",
    "facility_upper": "slums",
    "alma": "secret-facility",
}

# Official 38-achievement F.E.A.R. catalog (EXACTLY 1,000 points, 1:1 with Turso & data/21090.json)
ACHIEVEMENT_CATALOG: dict[str, dict[str, Any]] = {
    'initiation': {
        'title': 'Initiation',
        'description': 'Completed Interval 2 in the Campaign.',
        'points': 15,
        'category': 'Progression',
        'hidden': False,
    },
    'water-treatment-facility': {
        'title': 'Water Treatment Facility',
        'description': 'Completed Interval 3 in the Campaign.',
        'points': 15,
        'category': 'Progression',
        'hidden': False,
    },
    'armacham': {
        'title': 'Armacham',
        'description': 'Completed Interval 7 in the Campaign.',
        'points': 15,
        'category': 'Progression',
        'hidden': False,
    },
    'slums': {
        'title': 'Slums',
        'description': 'Completed Interval 8 in the Campaign.',
        'points': 15,
        'category': 'Progression',
        'hidden': False,
    },
    'secret-facility': {
        'title': 'Secret Facility',
        'description': 'Completed Interval 10 in the Campaign.',
        'points': 15,
        'category': 'Progression',
        'hidden': False,
    },
    'fearless': {
        'title': 'Fearless',
        'description': 'Win the Campaign on any difficulty except Low.',
        'points': 40,
        'category': 'Completion',
        'hidden': False,
    },
    'fearsome': {
        'title': 'Fearsome',
        'description': 'Complete the Campaign on Extreme difficulty.',
        'points': 80,
        'category': 'Mastery',
        'hidden': False,
    },
    'explorer': {
        'title': 'Explorer',
        'description': 'Find every Health Booster and Reflex Booster in the campaign.',
        'points': 40,
        'category': 'Collection',
        'hidden': False,
    },
    'intel': {
        'title': 'Intel',
        'description': 'Gather every phone message and laptop in the campaign.',
        'points': 45,
        'category': 'Collection',
        'hidden': False,
    },
    'no-juice': {
        'title': 'No Juice',
        'description': 'Complete the Campaign on any difficulty without using any boosters.',
        'points': 45,
        'category': 'Challenge',
        'hidden': False,
    },
    'ammo-hog': {
        'title': 'Ammo Hog',
        'description': 'Won the Campaign using less than 500 rounds of ammo.',
        'points': 40,
        'category': 'Challenge',
        'hidden': False,
    },
    'real-time': {
        'title': 'Real Time',
        'description': 'Complete the Campaign on any difficulty without using SlowMo.',
        'points': 45,
        'category': 'Challenge',
        'hidden': False,
    },
    'survivalist': {
        'title': 'Survivalist',
        'description': 'Complete the Campaign on any difficulty without dying.',
        'points': 100,
        'category': 'Mastery',
        'hidden': False,
    },
    'suicide-king': {
        'title': 'Suicide King',
        'description': 'Kill yourself 5 times in the Campaign.',
        'points': 0,
        'category': 'Combat',
        'hidden': True,
    },
    'medic': {
        'title': 'Medic!',
        'description': 'Use 50 Medkits in the Campaign.',
        'points': 25,
        'category': 'Combat',
        'hidden': False,
    },
    'bullet-sponge': {
        'title': 'Bullet Sponge',
        'description': 'Use 50 armor vests in the Campaign.',
        'points': 25,
        'category': 'Combat',
        'hidden': False,
    },
    'pistoleer': {
        'title': 'Pistoleer',
        'description': 'Kill 50 enemies with the AT-14 Pistol or Dual Pistols in the campaign.',
        'points': 15,
        'category': 'Combat',
        'hidden': False,
    },
    'sub-jugator': {
        'title': 'Sub-Jugator',
        'description': 'Kill 50 enemies with the RPL Submachine Gun in the campaign.',
        'points': 15,
        'category': 'Combat',
        'hidden': False,
    },
    'assaulter': {
        'title': 'Assaulter',
        'description': 'Kill 50 enemies with the G2A2 Assault Rifle in the campaign.',
        'points': 15,
        'category': 'Combat',
        'hidden': False,
    },
    'pumpshotty-ownage': {
        'title': 'PumpShotty Ownage',
        'description': 'Kill 50 enemies with the VK-12 Combat Shotgun in the campaign.',
        'points': 15,
        'category': 'Combat',
        'hidden': False,
    },
    'perforator': {
        'title': 'Perforator',
        'description': 'Kill 50 enemies with the 10mm HV Penetrator in the campaign.',
        'points': 15,
        'category': 'Combat',
        'hidden': False,
    },
    'sniper': {
        'title': 'Sniper',
        'description': 'Kill 50 enemies with the ASP Rifle in the campaign.',
        'points': 15,
        'category': 'Combat',
        'hidden': False,
    },
    'repeating-offender': {
        'title': 'Repeating Offender',
        'description': 'Kill 25 enemies with the MP-50 Repeating Cannon in the campaign.',
        'points': 20,
        'category': 'Combat',
        'hidden': False,
    },
    'disintegrator': {
        'title': 'Disintegrator',
        'description': 'Kill 25 enemies with the Type-7 Particle Weapon in the campaign.',
        'points': 20,
        'category': 'Combat',
        'hidden': False,
    },
    'rocketman': {
        'title': 'Rocketman',
        'description': 'Kill 25 enemies with the MOD-3 Multi-Rocket Launcher in the campaign.',
        'points': 20,
        'category': 'Combat',
        'hidden': False,
    },
    'grenadier': {
        'title': 'Grenadier',
        'description': 'Kill 25 enemies with the N6A3 Fragmentation Grenade in the campaign.',
        'points': 20,
        'category': 'Combat',
        'hidden': False,
    },
    'trap-layer': {
        'title': 'Trap Layer',
        'description': 'Kill 25 enemies with the AT-S Proximity Mine in the campaign.',
        'points': 20,
        'category': 'Combat',
        'hidden': False,
    },
    'sapper': {
        'title': 'Sapper',
        'description': 'Kill 25 enemies with the M77 Remote Bomb in the campaign.',
        'points': 20,
        'category': 'Combat',
        'hidden': False,
    },
    'demolitions-expert': {
        'title': 'Demolitions Expert',
        'description': 'Kill 25 enemies with the N6A3, AT-S, or M77 in the campaign.',
        'points': 25,
        'category': 'Combat',
        'hidden': False,
    },
    'explosives-expert': {
        'title': 'Explosives Expert',
        'description': 'Kill 3 or more enemies with a single N6A3, AT-S, or M77 in the Campaign.',
        'points': 20,
        'category': 'Combat',
        'hidden': False,
    },
    'environmentalist': {
        'title': 'Environmentalist',
        'description': 'Kill 10 enemies with barrels, fire extinguishers, or fuse boxes in the Campaign.',
        'points': 20,
        'category': 'Combat',
        'hidden': False,
    },
    'slow-jo': {
        'title': 'Slow Jo',
        'description': 'Kill 5 enemies with one SlowMo use in the Campaign.',
        'points': 20,
        'category': 'Combat',
        'hidden': False,
    },
    'vermin-badge': {
        'title': 'Vermin Badge',
        'description': 'Kill 5 rats or crows in the Campaign.',
        'points': 5,
        'category': 'Combat',
        'hidden': False,
    },
    'dead-eye': {
        'title': 'Dead Eye',
        'description': 'Kill 150 enemies with headshots in the Campaign.',
        'points': 30,
        'category': 'Combat',
        'hidden': False,
    },
    'brawler': {
        'title': 'Brawler',
        'description': 'Kill 50 enemies with Punches or Rifle Butts in the Campaign.',
        'points': 25,
        'category': 'Combat',
        'hidden': False,
    },
    'black-belt': {
        'title': 'Black Belt',
        'description': 'Kill 50 enemies with Roundhouse Kicks, Flying Kicks, or Slide Tackles in the Campaign.',
        'points': 25,
        'category': 'Combat',
        'hidden': False,
    },
    'belly-gunner': {
        'title': 'Belly Gunner',
        'description': 'Kill 20 enemies with mounted turrets in the Campaign.',
        'points': 20,
        'category': 'Combat',
        'hidden': False,
    },
    'exterminator': {
        'title': 'Exterminator',
        'description': 'Kill every enemy in the Campaign.',
        'points': 40,
        'category': 'Mastery',
        'hidden': False,
    },
}

log: Callable[[str], None] = lambda msg: print(msg, flush=True)


# ------------------------------------------------------------------ helpers

def normalize_world_name(raw: str | None) -> str:
    """Normalize 'Worlds\\Release\\Docks.World00p' or '02_Docks' -> 'docks'."""
    if not raw:
        return ""
    s = raw.strip().replace("/", "\\")
    if "\\" in s:
        s = s.rsplit("\\", 1)[-1]
    low = s.lower()
    if low.endswith(".world00p"):
        low = low[:-9]
    elif low.endswith(".world00"):
        low = low[:-8]
    if low in MISSION_TO_WORLD:
        return MISSION_TO_WORLD[low]
    return low


def valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x10000 <= addr <= 0xFFFF0000


def parse_aob(pattern: str) -> tuple[bytes, bytes]:
    """Return (needle, mask) byte strings for an AOB pattern with '??' wildcards."""
    tokens = pattern.strip().split()
    needle = bytearray()
    mask = bytearray()
    for tok in tokens:
        if tok in ("?", "??"):
            needle.append(0)
            mask.append(0)
        else:
            needle.append(int(tok, 16))
            mask.append(0xFF)
    return bytes(needle), bytes(mask)


def scan_aob(buf: bytes, pattern: str) -> list[int]:
    """Scan a byte buffer for all offsets matching an AOB pattern."""
    needle, mask = parse_aob(pattern)
    plen = len(needle)
    if plen == 0 or len(buf) < plen:
        return []
    # Anchor on the first fixed byte for fast C-level skipping
    anchor_idx = next((i for i, m in enumerate(mask) if m == 0xFF), -1)
    if anchor_idx < 0:
        return []
    anchor_byte = needle[anchor_idx]
    hits: list[int] = []
    pos = anchor_idx
    end = len(buf) - plen + anchor_idx + 1
    while pos < end:
        found = buf.find(anchor_byte, pos, end)
        if found == -1:
            break
        start = found - anchor_idx
        ok = True
        for i in range(plen):
            if mask[i] and buf[start + i] != needle[i]:
                ok = False
                break
        if ok:
            hits.append(start)
        pos = found + 1
    return hits


def default_state_path() -> Path:
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        base = Path(os.path.expandvars(override)).expanduser()
    else:
        local = os.environ.get("LOCALAPPDATA", "").strip()
        if local:
            base = Path(local) / "LegacyAchievements"
        else:
            xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
            base = Path(xdg) / "LegacyAchievements"
    return base / "fear_state.json"


def default_fear_roots(extra_dirs: list[str] | None = None) -> list[Path]:
    """Return candidate F.E.A.R. user-data root directories."""
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        key = str(p).lower()
        if key not in seen and p.is_dir():
            seen.add(key)
            roots.append(p)

    for raw in extra_dirs or []:
        if raw:
            p = Path(os.path.expandvars(raw)).expanduser()
            _add(p)

    pub = os.environ.get("PUBLIC", "").strip()
    if pub:
        _add(Path(pub) / "Documents" / "Monolith Productions" / "FEAR")
    _add(Path(r"C:UsersPublicDocumentsMonolith ProductionsFEAR"))

    # EchoPatch optional DocumentsMy Games redirect
    userprofile = os.environ.get("USERPROFILE", "").strip()
    if userprofile:
        _add(Path(userprofile) / "Documents" / "My Games" / "Monolith Productions" / "FEAR")
        _add(Path(userprofile) / "Documents" / "My Games" / "FEAR")
    return roots


# ------------------------------------------------------------------ save/profile parsers

def parse_gdb_bytes(data: bytes) -> dict[str, Any] | None:
    """Parse LithTech GADB v3 Profile*.gdb and return categories/records/attrs."""
    if len(data) < 28 or data[:4] != b"GADB":
        return None
    ver, table_size = struct.unpack_from("<II", data, 4)
    if ver != 3 or 28 + table_size > len(data):
        return None
    table = data[28 : 28 + table_size]
    pos = 28 + table_size
    n = len(data)

    def read_u32() -> int:
        nonlocal pos
        if pos + 4 > n:
            raise ValueError("EOF in GADB")
        v = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        return v

    def read_cstr(off: int) -> str:
        end = table.find(b"\x00", off)
        if end == -1:
            end = len(table)
        return table[off:end].decode("latin1", errors="replace")

    def read_wstr(off: int) -> str:
        e = off
        while e + 2 <= len(table) and table[e : e + 2] != b"\x00\x00":
            e += 2
        return table[off:e].decode("utf-16le", errors="replace")

    out: dict[str, Any] = {}
    try:
        cat_count = read_u32()
        for _ in range(cat_count):
            cat = read_cstr(read_u32())
            out[cat] = {}
            rec_count = read_u32()
            for _ in range(rec_count):
                rec = read_cstr(read_u32())
                attrs: dict[str, Any] = {}
                attr_count = read_u32()
                for _ in range(attr_count):
                    name = read_cstr(read_u32())
                    typ = read_u32()
                    _usage = read_u32()
                    cnt = read_u32()
                    vals: list[Any] = []
                    for _ in range(cnt):
                        start = pos
                        v = read_u32()
                        if typ == 1:
                            val: Any = bool(v)
                        elif typ == 2:
                            val = struct.unpack_from("<f", data, start)[0]
                        elif typ == 3:
                            val = struct.unpack_from("<i", data, start)[0]
                        elif typ == 4:
                            val = read_cstr(v)
                        elif typ == 5:
                            val = read_wstr(v)
                        elif typ in (6, 7, 8):
                            val = list(struct.unpack_from("<" + "f" * (typ - 4), table, v))
                        elif typ == 9:
                            val = list(struct.unpack_from("<hh", data, start))
                        elif typ == 10:
                            val = v
                        else:
                            val = v
                        vals.append(val)
                    attrs[name] = vals[0] if len(vals) == 1 else vals
                out[cat][rec] = attrs
    except Exception:
        return None
    return out


def extract_profile_difficulty(gdb_data: dict[str, Any] | None) -> int | None:
    """Return Game.Game.Difficulty (0=Low, 1=Normal/Moderate, 2=Hard, 3=Extreme)."""
    if not gdb_data:
        return None
    game_cat = gdb_data.get("Game")
    if isinstance(game_cat, dict):
        rec = game_cat.get("Game")
        if isinstance(rec, dict) and "Difficulty" in rec:
            try:
                d = int(rec["Difficulty"])
                if 0 <= d <= 3:
                    return d
            except (TypeError, ValueError):
                pass
    return None


def parse_game_ini(text: str) -> dict[str, Any]:
    """Parse FEAR/Game.ini and extract EndGame flag."""
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read_string(text)
    except Exception:
        return {"end_game": False}
    end_game = False
    if cp.has_option("Game", "EndGame"):
        raw = cp.get("Game", "EndGame").strip()
        end_game = raw in ("1", "true", "True", "yes")
    return {"end_game": end_game}


def parse_save_ini(text: str) -> dict[str, Any]:
    """Parse Save1001.ini and extract Reload_World / Reload_Time / Continue."""
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read_string(text)
    except Exception:
        return {}
    out: dict[str, Any] = {}
    if cp.has_section("FEAR"):
        for k in ("Reload_World", "Reload_Time", "Reload_Title", "Continue"):
            if cp.has_option("FEAR", k):
                out[k] = cp.get("FEAR", k).strip()
        if "Reload_World" in out:
            out["reload_world_norm"] = normalize_world_name(out["Reload_World"])
    return out


# Pure-stdlib bitstream marker finder for F.E.A.R. .sav files
_SAV_HEADER = bytes.fromhex("d2070000afefcdab")
_SAV_MARKER_BYTES = bytes.fromhex("afefcdab")


def _find_bit_markers_stdlib(data: bytes) -> list[int]:
    """Find all bit positions of 32-bit LE marker 0xABCDEF (af ef cd ab) using pure stdlib."""
    n = len(data)
    if n < 4:
        return []
    hits: list[int] = []
    chunk_size = 65536
    overlap = 4
    offset = 0
    while offset < n:
        end = min(n, offset + chunk_size + overlap)
        chunk = data[offset:end]
        clen = len(chunk)
        big = int.from_bytes(chunk, "little")
        limit_byte = min(chunk_size, n - offset)
        for shift in range(8):
            shifted = (big >> shift).to_bytes(clen, "little")
            pos = shifted.find(_SAV_MARKER_BYTES)
            while pos != -1 and pos < limit_byte:
                bit_pos = (offset + pos) * 8 + shift
                if bit_pos + 32 <= n * 8:
                    hits.append(bit_pos)
                pos = shifted.find(_SAV_MARKER_BYTES, pos + 1)
        offset += chunk_size
    hits.sort()
    return hits


class _BitReader:
    def __init__(self, data: bytes) -> None:
        self.b = data

    def get(self, pos: int, nbits: int) -> int:
        o = pos // 8
        chunk = self.b[o : (pos + nbits + 7) // 8]
        return (int.from_bytes(chunk, "little") >> (pos % 8)) & ((1 << nbits) - 1)

    def data(self, pos: int, nbits: int) -> bytes:
        return self.get(pos, nbits).to_bytes((nbits + 7) // 8, "little")


def _sav_string(bs: _BitReader, item: tuple[int, int]) -> str | None:
    p, n = item
    if n < 8 or n % 8 != 0 or n > 4096:
        return None
    d = bs.data(p, n)
    if not d or d[-1] != 0:
        return None
    body = d[:-1]
    if all(32 <= c < 127 for c in body):
        return body.decode("ascii")
    return None


# Verified base F.E.A.R. campaign intel: 25 voicemail phones + 20 laptops = 45 items across 15 worlds.
# Each entry maps world_key -> (unique_fingerprint_bytes, tuple_of_switch_prefixes).
FEAR1_INTEL_WORLDS: dict[str, tuple[bytes, tuple[str, ...]]] = {
    "docks": (b"PhoneDocks.switch\x00", ("PhoneDocks",)),
    "wtf_entry": (b"110_Phone01.switch\x00", ("110_Phone01", "200_Laptop01")),
    "wtf_ambush": (b"WTFPhone01.switch\x00", ("WTFPhone01",)),
    "wtf_exfil": (b"laptop01.switch\x00", ("laptop01",)),
    "moody": (b"phone10.switch\x00", ("phone10",)),
    "admin": (b"Phone11.switch\x00", ("Phone11", "PhoneMisc01", "phone16", "Laptop_Backstory00", "Laptop_Backstory01")),
    "bishop_rescue": (b"Phone12.switch\x00", ("Phone12", "Phone15", "phone02", "phone09", "Laptop_Backstory00")),
    "mapes_elevator": (b"PhoneLab01.switch\x00", ("PhoneLab01", "phone17", "Laptop_Backstory00")),
    "badge": (b"Phone05.switch\x00", ("Phone05", "Phone08", "Laptop_Backstory00", "Laptop_Backstory01")),
    "hives": (b"OfficePhone01.switch\x00", ("OfficePhone01", "Phone07", "Laptop_Backstory01")),
    "alice": (b"03_Phone01.switch\x00", ("03_Phone01", "Phone01", "Phone06", "PhoneMisc02", "phone03", "Laptop03", "Laptop_Backstory00", "Laptop_Backstory01", "Laptop_Backstory02")),
    "getting_out": (b"Phone13.switch\x00", ("Phone13", "Phone14", "Laptop_Backstory_Alma00", "Laptop_Backstory_Alma01")),
    "facility_upper": (b"AOM_LabDoor02.Door\x00", ("Laptop_Backstory_Alma00", "Laptop_Backstory_Alma01")),
    "facility_bypass": (b"Phone04.switch\x00", ("Phone04", "Laptop_Backstory_Alma00", "Laptop_Backstory_Alma01")),
    "vault": (b"LaptopWade.switch\x00", ("LaptopWade",)),
}
FEAR1_INTEL_TOTAL = sum(len(items) for _, items in FEAR1_INTEL_WORLDS.values())  # 45


def is_jupiter_switch_activated(data: bytes, prefix: str) -> bool | None:
    """Return True if Jupiter EX <prefix>.switch has been activated (collected), False if still active, None if absent.

    Verified across F.E.A.R., Extraction Point, and Perseus Mandate .sav bitstreams:
    CActivateObjectHandler serializes <len16><name><len16><name> with field[-1] bit 0x100 (USRFLG_CAN_ACTIVATE)
    and field[+20] (m_bCanActivate). Uncollected switches have bit 0x100 set and field[+20] == 1;
    activated/collected switches clear bit 0x100 and flip field[+20] to 0.
    """
    name = (prefix + ".switch").encode("ascii")
    sig = struct.pack("<H", len(name)) + name + struct.pack("<H", len(name)) + name
    pos = data.find(sig)
    if pos == -1:
        return None
    start = max(0, pos - 64)
    end = min(len(data), pos + 450)
    win = data[start:end]
    bs = _BitReader(win)
    markers = _find_bit_markers_stdlib(win)
    fs: list[tuple[int, int]] = []
    prev = 0
    end_bits = len(win) * 8
    for h in markers:
        if h < prev:
            continue
        fs.append((prev, h - prev))
        prev = h + 32
    fs.append((prev, end_bits - prev))

    rel_bit = (pos - start) * 8
    idx = next((j for j, (s, n) in enumerate(fs) if s <= rel_bit < s + n), None)
    if idx is None or idx - 1 < 0 or idx + 20 >= len(fs):
        return None
    if fs[idx - 1][1] != 32 or fs[idx + 20][1] != 8:
        return None
    flags = bs.get(*fs[idx - 1])
    can_activate = bs.get(*fs[idx + 20])
    return (flags & 0x100) == 0 and can_activate == 0


def scan_fear1_intel(data: bytes) -> list[str]:
    """Scan a base F.E.A.R. .sav buffer and return canonical 'world:prefix' IDs of collected intel items."""
    if len(data) < 64 or data[:8] != _SAV_HEADER:
        return []
    collected: list[str] = []
    for world_key, (fp, prefixes) in FEAR1_INTEL_WORLDS.items():
        if fp not in data:
            continue
        for pref in prefixes:
            if is_jupiter_switch_activated(data, pref) is True:
                collected.append(f"{world_key}:{pref}")
        break
    return collected


def parse_fear_sav(data: bytes) -> dict[str, Any] | None:
    """Parse an uncompressed F.E.A.R. .sav bitstream file (pure stdlib).

    Extracts mission name/world, SlowMo max_charge/charge, client max_health/health/armor,
    gear counts, and global script variables (healthmax, slowmomax).
    """
    if len(data) < 64 or data[:8] != _SAV_HEADER:
        return None
    bs = _BitReader(data)
    markers = _find_bit_markers_stdlib(data)
    fs: list[tuple[int, int]] = []
    prev = 0
    end_bits = len(data) * 8
    for h in markers:
        if h < prev:
            continue
        fs.append((prev, h - prev))
        prev = h + 32
    fs.append((prev, end_bits - prev))

    def val(j: int) -> int:
        return bs.get(*fs[j])

    def flt(j: int) -> float:
        return struct.unpack("<f", bs.data(*fs[j]))[0]

    def st(j: int) -> str | None:
        return _sav_string(bs, fs[j]) if 0 <= j < len(fs) else None

    result: dict[str, Any] = {
        "valid": True,
        "mission": None,
        "world": "",
        "max_health": None,
        "health": None,
        "armor": None,
        "max_armor": None,
        "max_slowmo": None,
        "slowmo_charge": None,
        "slowmo_player_controlled": False,
        "gear": {},
        "global_vars": {},
        "collected_intel": scan_fear1_intel(data),
    }

    # 1. Mission manager: count, mission names, current index
    for j in range(len(fs) - 4):
        if fs[j][1] != 8:
            continue
        cnt = val(j)
        if not (1 <= cnt <= 100) or j + cnt + 4 >= len(fs):
            continue
        first_name = st(j + 1)
        if not first_name:
            continue
        e = j + 1 + cnt
        if [fs[e + t][1] for t in range(3)] != [8, 8, 32]:
            continue
        cur_idx = val(e)
        if cur_idx >= cnt or val(e + 1) > 3:
            continue
        names = [st(j + 1 + t) for t in range(cnt)]
        if all(names):
            cur_mission = names[cur_idx]
            result["mission"] = cur_mission
            result["world"] = normalize_world_name(cur_mission)
            break

    # 2. Player inventory/SlowMo/health anchored on 'ammobox2'
    anchors = [j for j in range(len(fs)) if fs[j][1] == 72 and st(j) == "ammobox2"]
    for a in anchors:
        try:
            gc = val(a - 1)
            j = a
            gear: dict[str, int] = {}
            for _ in range(gc):
                name = st(j)
                if name is None or fs[j + 1][1] != 8:
                    raise ValueError("gear")
                gear[name] = val(j + 1)
                j += 2
            result["gear"] = {k: v for k, v in gear.items() if v}
            if j + 4 < len(fs) and fs[j + 1][1] == 32 and fs[j + 3][1] == 32:
                result["slowmo_charge"] = round(flt(j + 1), 3)
                result["slowmo_player_controlled"] = bool(val(j + 2))
                result["max_slowmo"] = round(flt(j + 3), 3)

            # Client health/armor nested block right after inventory
            for hj in range(a, min(a + 150, len(fs) - 1)):
                if fs[hj][1] == 224 and fs[hj + 1][1] == 224:
                    for k in range(hj + 2, min(hj + 8, len(fs))):
                        if fs[k][1] > 1000:
                            s_bit = fs[k][0]
                            vals = [bs.get(s_bit + 24 + 32 * t, 32) for t in range(5)]
                            result["health"] = vals[0]
                            result["armor"] = vals[2]
                            result["max_health"] = vals[3]
                            result["max_armor"] = vals[4]
                            break
                    break

            # Global vars (search backwards from weapon list)
            found_w = None
            for cap in range(1, 16):
                w = a - 1 - cap - 1
                if (
                    w >= 17
                    and fs[w][1] == 8
                    and val(w) == cap
                    and all(st(w + 1 + k) is not None for k in range(cap))
                    and all(fs[w - 17 + k][1] == 32 for k in range(17))
                ):
                    found_w = w
                    break
            if found_w is not None:
                for g in range(found_w - 18, max(0, found_w - 3000), -1):
                    if fs[g][1] != 32:
                        continue
                    cnt = val(g)
                    if not (0 < cnt < 500):
                        continue
                    q = g + 1
                    gvars: dict[str, int] = {}
                    ok = True
                    for _ in range(cnt):
                        if q + 5 >= len(fs):
                            ok = False
                            break
                        gname = st(q)
                        if not gname or [fs[q + t][1] for t in range(1, 6)] != [32, 32, 20, 1, 32] or val(q + 4) != 1:
                            ok = False
                            break
                        gvars[gname] = struct.unpack("<i", bs.data(*fs[q + 2]))[0]
                        q += 6
                    if ok:
                        result["global_vars"] = gvars
                        break
            break
        except Exception:
            continue

    return result


# ------------------------------------------------------------------ state & tracker

@dataclass
class FearRamSnapshot:
    world: str = ""
    loading: bool = False
    player_ptr: int = 0
    m_hobject: int = 0
    m_hlast_damager: int = 0
    max_hp: float = 100.0
    hp: float = 100.0
    max_armor: float = 100.0
    armor: float = 0.0
    destructible_flags: int = 0
    player_state: int = 1
    num_times_killed: int = 0
    ammo_ptr: int = 0
    ammo: tuple[int, ...] = ()
    gear_ptr: int = 0
    gear: tuple[int, ...] = ()
    slowmo_charge: float = 10.0
    slowmo_player_controlled: bool = False
    slowmo_max_charge: float = 10.0
    cur_weapon_handle: int = 0
    cur_weapon_name: str = ""
    weapons_ptr: int = 0
    shots_fired: int | None = None
    enemy_kills: int | None = None

    @property
    def is_dead(self) -> bool:
        return self.player_state in (2, 3) or self.hp <= 0.0

    @property
    def medkit_count(self) -> int | None:
        n = len(self.gear)
        if n >= 18:
            return self.gear[12]
        if n == 17:
            return self.gear[11]
        return None


def _default_persistent_state() -> dict[str, Any]:
    return {
        "version": 1,
        "suicides": 0,
        "medkits_used": 0,
        "armor_vests_used": 0,
        "run_started": False,
        "run_min_difficulty": None,
        "run_shots_consumed": 0,
        "run_deaths": 0,
        "run_used_slowmo": False,
        "run_used_boosters": False,
        "run_last_world": "",
        "save_last_world": "",
        "endgame_seen": False,
        "collected_intel": [],
        "weapon_kills": {},
        "unlocked": [],
    }


class FearAchievementTracker:
    """Stateful evaluator for all 15 F.E.A.R. achievements across live RAM + saves."""

    def __init__(self, state_path: Path | None = None) -> None:
        self.state_path = state_path or default_state_path()
        self.state: dict[str, Any] = _default_persistent_state()
        self._load_state()

        # Ephemeral live RAM baselines (never persisted across process restarts)
        self._last_world: str = ""
        self._prev_snap: FearRamSnapshot | None = None
        self._prev_dead: bool = False
        self._prev_killed_count: int | None = None
        self._current_difficulty: int | None = None
        self._weapon_attributor = WeaponKillAttributor(BASE_AMMO_INDEX_TO_WEAPON)
        self._weapon_prev: FearRamSnapshot | None = None
        if not isinstance(self.state.get("weapon_kills"), dict):
            self.state["weapon_kills"] = {}

        # Players who already recorded 25-49 explosive kills before the threshold
        # changed receive Demolitions Expert on their next live explosive kill.
        if not self.state.get("demolitions_threshold_v25"):
            explosive = sum(int(self.state["weapon_kills"].get(k) or 0) for k in BASE_THROWABLE_EXPLOSIVES)
            if explosive >= 25 and "demolitions-expert" not in self.state.get("unlocked", []):
                self.state["demolitions_threshold_v25"] = "pending"
            else:
                self.state["demolitions_threshold_v25"] = "check_bridge"

    def _load_state(self) -> None:
        if not self.state_path.is_file():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                merged = _default_persistent_state()
                merged.update(raw)
                self.state = merged
        except Exception:
            pass

    def save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self.state, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self.state_path)
        except OSError:
            pass

    def reset_ram_baselines(self) -> None:
        self._prev_snap = None
        self._prev_dead = False
        self._prev_killed_count = None
        self._reset_weapon_baseline()

    def _reset_weapon_baseline(self) -> None:
        self._weapon_attributor.reset()
        self._weapon_attributor._handle_to_weapon.clear()
        self._weapon_prev = None


    def process_live_bridge_state(self, doc: dict[str, Any]) -> list[tuple[str, str]]:
        """Process live fear_live_state.json emitted by fear_winmm_bridge.dll."""
        if not isinstance(doc, dict):
            return []
        out: list[tuple[str, str]] = []
        changed = False

        # 1. Direct unlocked slugs from bridge
        for slug in doc.get("unlocked") or []:
            if isinstance(slug, str) and slug in ACHIEVEMENT_CATALOG:
                if slug not in self.state["unlocked"]:
                    self._mark_unlocked(out, slug, "F.E.A.R. live winmm bridge")
                    changed = True

        # 2. Cumulative combat stats from bridge
        stats = doc.get("stats") if isinstance(doc.get("stats"), dict) else {}
        if stats:
            bs = self.state.setdefault("bridge_stats", {})
            for k in (
                "headshot_kills",
                "punch_melee_kills",
                "kick_melee_kills",
                "turret_kills",
                "environmental_kills",
                "vermin_kills",
                "max_slowmo_kills",
                "max_explosive_multikill",
                "campaign_kills",
                "total_kills",
            ):
                val = int(stats.get(k, 0) or 0)
                if val > int(bs.get(k, 0) or 0):
                    bs[k] = val
                    changed = True

            unlocked_set = set(self.state.setdefault("unlocked", []))
            if int(bs.get("max_explosive_multikill", 0)) >= 3 and "explosives-expert" not in unlocked_set:
                self._mark_unlocked(out, "explosives-expert", "3+ kills with a single explosive")
            if int(bs.get("environmental_kills", 0)) >= 10 and "environmentalist" not in unlocked_set:
                self._mark_unlocked(out, "environmentalist", "10 environmental kills")
            if int(bs.get("max_slowmo_kills", 0)) >= 5 and "slow-jo" not in unlocked_set:
                self._mark_unlocked(out, "slow-jo", "5 kills in a single SlowMo use")
            if int(bs.get("vermin_kills", 0)) >= 5 and "vermin-badge" not in unlocked_set:
                self._mark_unlocked(out, "vermin-badge", "5 rats/crows killed")
            if int(bs.get("headshot_kills", 0)) >= 150 and "dead-eye" not in unlocked_set:
                self._mark_unlocked(out, "dead-eye", "150 headshot kills")
            if int(bs.get("punch_melee_kills", 0)) >= 50 and "brawler" not in unlocked_set:
                self._mark_unlocked(out, "brawler", "50 punch/rifle-butt kills")
            if int(bs.get("kick_melee_kills", 0)) >= 50 and "black-belt" not in unlocked_set:
                self._mark_unlocked(out, "black-belt", "50 kick/slide-tackle kills")
            if int(bs.get("turret_kills", 0)) >= 20 and "belly-gunner" not in unlocked_set:
                self._mark_unlocked(out, "belly-gunner", "20 mounted turret kills")

        # 3. Exact weapon kills from bridge m_hDeathAmmo
        has_wk = isinstance(doc.get("weapon_kills"), dict)
        wk = doc.get("weapon_kills") if has_wk else {}
        if self.state.get("demolitions_threshold_v25") == "check_bridge" and (has_wk or stats):
            combined = dict(self.state.get("weapon_kills") or {})
            for key, cnt in wk.items():
                if isinstance(key, str) and isinstance(cnt, int) and cnt > int(combined.get(key) or 0):
                    combined[key] = cnt
            explosive = sum(int(combined.get(k) or 0) for k in BASE_THROWABLE_EXPLOSIVES)
            # The protected watcher decides whether this first document is a baseline.
            self.state["demolitions_threshold_v25"] = (
                "pending"
                if explosive >= 25 and "demolitions-expert" not in self.state.get("unlocked", [])
                else "done"
            )
            changed = True

        if has_wk:
            cur_wk = self.state.setdefault("weapon_kills", {})
            if self._merge_bridge_weapon_kills(doc, wk, cur_wk):
                changed = True
        if has_wk or stats:
            unlocked = self.state.setdefault("unlocked", [])
            cur_wk = self.state.setdefault("weapon_kills", {})
            for slug, key, target in BASE_WEAPON_KILL_TARGETS:
                if key == "explosives":
                    count = sum(int(cur_wk.get(k) or 0) for k in BASE_THROWABLE_EXPLOSIVES)
                else:
                    count = int(cur_wk.get(key) or 0)
                if count >= target and slug not in unlocked:
                    self._mark_unlocked(out, slug, f"{count}/{target} kills: {ACHIEVEMENT_CATALOG[slug]['title']}")

        if changed or out:
            self.save_state()
        return out

    def _merge_bridge_weapon_kills(
        self, doc: dict[str, Any], wk: dict[str, Any], cur_wk: dict[str, Any]
    ) -> bool:
        """Merge lifetime bridge counters, retaining progress if an older bridge restarts at zero."""
        changed = False
        cursors = self.state.get("bridge_weapon_cursors")
        if not isinstance(cursors, dict):
            cursors = {}
            self.state["bridge_weapon_cursors"] = cursors

        incoming: dict[str, int] = {
            key: cnt for key, cnt in wk.items()
            if isinstance(key, str) and isinstance(cnt, int) and not isinstance(cnt, bool) and cnt >= 0
        }
        persistent = doc.get("counter_version") == 2
        native = doc.get("bridge") == "fear_winmm_bridge"
        if persistent:
            # Updated bridges restore lifetime counters and recover the watcher's totals.
            for cursor in cursors.values():
                if isinstance(cursor, dict) and cursor.get("offset"):
                    cursor["offset"] = 0
                    changed = True
        elif native:
            # The bridge writes its complete map; keys missing after a restart are zero.
            for key in cursors:
                incoming.setdefault(key, 0)

        for key, cnt in incoming.items():
            total = int(cur_wk.get(key) or 0)
            cursor = cursors.get(key)
            if not isinstance(cursor, dict):
                offset = 0
                # Older bridges could have reset before this watcher version first saw them.
                if not persistent and native and cnt < total:
                    offset = total - cnt
                cursor = {"last": cnt, "offset": offset}
                cursors[key] = cursor
                changed = True
            else:
                last = int(cursor.get("last") or 0)
                offset = int(cursor.get("offset") or 0)
                if cnt < last and not persistent:
                    # Account for kills that the RAM fallback may already have added.
                    offset = max(last + offset, total - cnt)
                if cursor.get("last") != cnt or cursor.get("offset") != offset:
                    cursor["last"] = cnt
                    cursor["offset"] = offset
                    changed = True

            effective = cnt + int(cursor.get("offset") or 0)
            if effective > total:
                cur_wk[key] = effective
                changed = True
        return changed

    def process_ram_snapshot(self, snap: FearRamSnapshot) -> list[tuple[str, str]]:
        """Process one live RAM snapshot and return any newly triggered (slug, reason) unlocks."""
        out = self._process_campaign_snapshot(snap)
        if self._process_weapon_kills(snap, out):
            self.save_state()
        return out

    def _process_weapon_kills(self, snap: FearRamSnapshot, out: list[tuple[str, str]]) -> bool:
        world = normalize_world_name(snap.world)
        raw_world = (snap.world or "").strip().replace("/", "\\").lower()
        campaign = world in CAMPAIGN_WORLDS and (
            "\\" not in raw_world or raw_world.startswith("worlds\\release\\")
        )
        if (
            snap.loading or not campaign or not valid_ptr(snap.player_ptr)
            or snap.is_dead or snap.player_state == 4
            or snap.enemy_kills is None or snap.shots_fired is None
            or len(snap.ammo) != AMMO_ARRAY_COUNT
        ):
            self._reset_weapon_baseline()
            return False

        prev = self._weapon_prev
        self._weapon_prev = snap
        reset = prev is None or (
            prev.player_ptr != snap.player_ptr
            or prev.m_hobject != snap.m_hobject
            or prev.ammo_ptr != snap.ammo_ptr
            or prev.weapons_ptr != snap.weapons_ptr
            or normalize_world_name(prev.world) != world
            or snap.enemy_kills < prev.enemy_kills
            or snap.shots_fired < prev.shots_fired
            or snap.num_times_killed != prev.num_times_killed
            or snap.enemy_kills - prev.enemy_kills > 20
        )
        if reset:
            self._weapon_attributor.reset()
            self._weapon_attributor._handle_to_weapon.clear()

        name = snap.cur_weapon_name or ""
        turret = "turret" in name.lower()
        # Use exact base-game records so NPC/vehicle weapons cannot credit campaign guns.
        if name:
            name = BASE_WEAPON_RECORD_TO_KEY.get(name.strip().lower(), "")
            if not name:
                # A resolved but unrelated weapon (melee, NPC weapon) is not a target gun.
                name = "unsupported_base_weapon"
        attributed = self._weapon_attributor.process_sample(
            player_ptr=snap.player_ptr,
            cur_weapon_handle=snap.cur_weapon_handle,
            cur_weapon_name=name,
            ammo=snap.ammo[:AMMO_ARRAY_COUNT],
            shots_fired=snap.shots_fired,
            enemy_kills=snap.enemy_kills,
        )
        if reset or not attributed:
            return False

        wkills = self.state.setdefault("weapon_kills", {})
        changed = False
        for key, delta in attributed:
            # The mounted turret shares assault-rifle ammo index 1 with the G2A2.
            if key == "assault_rifle" and (
                turret or (prev is not None and "turret" in (prev.cur_weapon_name or "").lower())
            ):
                continue
            if key not in BASE_TRACKED_WEAPONS:
                continue
            wkills[key] = int(wkills.get(key) or 0) + int(delta)
            changed = True
        if changed:
            unlocked = self.state.setdefault("unlocked", [])
            for slug, key, target in BASE_WEAPON_KILL_TARGETS:
                if key == "explosives":
                    count = sum(int(wkills.get(k) or 0) for k in BASE_THROWABLE_EXPLOSIVES)
                else:
                    count = int(wkills.get(key) or 0)
                if count >= target and slug not in unlocked:
                    self._mark_unlocked(out, slug, f"{count}/{target} kills: {ACHIEVEMENT_CATALOG[slug]['title']}")
        return changed

    def _mark_unlocked(self, out: list[tuple[str, str]], slug: str, reason: str) -> None:
        unlocked = self.state.setdefault("unlocked", [])
        if slug not in unlocked:
            unlocked.append(slug)
        out.append((slug, reason))

    def set_profile_difficulty(self, difficulty: int | None) -> None:
        if difficulty is None or not (0 <= difficulty <= 3):
            return
        self._current_difficulty = difficulty
        if self.state.get("run_started"):
            cur_min = self.state.get("run_min_difficulty")
            if cur_min is None or difficulty < cur_min:
                self.state["run_min_difficulty"] = difficulty
                self.save_state()

    def _start_new_campaign_run(self) -> None:
        self.state["run_started"] = True
        self.state["run_min_difficulty"] = self._current_difficulty
        self.state["run_shots_consumed"] = 0
        self.state["run_deaths"] = 0
        self.state["run_used_slowmo"] = False
        self.state["run_used_boosters"] = False
        self.state["run_last_world"] = "intro"
        self.save_state()

    def _evaluate_campaign_completion(
        self,
        out: list[tuple[str, str]],
        source_label: str,
        max_hp: float | None = None,
        max_slowmo: float | None = None,
    ) -> None:
        # Determine effective difficulty (minimum seen during run, or current profile difficulty)
        eff_diff = self.state.get("run_min_difficulty")
        if eff_diff is None:
            eff_diff = self._current_difficulty

        if eff_diff is not None:
            if eff_diff >= 1:
                self._mark_unlocked(out, "fearless", f"Campaign completed on difficulty {eff_diff} ({source_label})")
            if eff_diff == 3:
                self._mark_unlocked(out, "fearsome", f"Campaign completed on Extreme ({source_label})")

        if self.state.get("run_started"):
            used_boosters = bool(self.state.get("run_used_boosters"))
            if max_hp is not None and max_hp > 100.5:
                used_boosters = True
            if max_slowmo is not None and max_slowmo > 10.05:
                used_boosters = True
            if not used_boosters:
                self._mark_unlocked(out, "no-juice", f"Campaign completed without boosters ({source_label})")

            shots = int(self.state.get("run_shots_consumed") or 0)
            if shots < 500:
                self._mark_unlocked(out, "ammo-hog", f"Campaign completed with {shots} rounds consumed ({source_label})")

            if not self.state.get("run_used_slowmo"):
                self._mark_unlocked(out, "real-time", f"Campaign completed without SlowMo ({source_label})")

            if int(self.state.get("run_deaths") or 0) == 0:
                self._mark_unlocked(out, "survivalist", f"Campaign completed with 0 deaths ({source_label})")

    def _process_campaign_snapshot(self, snap: FearRamSnapshot) -> list[tuple[str, str]]:
        """Process existing campaign achievements for one live RAM snapshot."""
        out: list[tuple[str, str]] = []
        dirty = False

        # 1. Loading screen or empty world: pause delta tracking cleanly
        if snap.loading or not snap.world:
            self._prev_snap = None
            return out

        world = normalize_world_name(snap.world)
        prev_world = self._last_world

        # 2. World transition handling
        if world != prev_world:
            if world == "intro":
                self._start_new_campaign_run()
                dirty = True
            elif prev_world:
                pair = (prev_world, world)
                if pair in INTERVAL_TRANSITIONS:
                    slug = INTERVAL_TRANSITIONS[pair]
                    self._mark_unlocked(out, slug, f"RAM transition {prev_world} -> {world}")
                    dirty = True
                if pair == ("alma", "aftermath"):
                    self._evaluate_campaign_completion(
                        out,
                        "RAM Alma->Aftermath",
                        max_hp=snap.max_hp,
                        max_slowmo=snap.slowmo_max_charge,
                    )
                    dirty = True
            self._last_world = world
            if self.state.get("run_started"):
                self.state["run_last_world"] = world
                dirty = True
            # World changed -> take fresh baseline without counting deltas
            self._prev_snap = snap
            self._prev_dead = snap.is_dead
            self._prev_killed_count = snap.num_times_killed
            if dirty:
                self.save_state()
            return out

        # 3. Validate player object
        if not valid_ptr(snap.player_ptr):
            self._prev_snap = None
            return out

        # 4. Booster tracking (Explorer + No Juice)
        if snap.max_hp > 100.5 or snap.slowmo_max_charge > 10.05:
            if self.state.get("run_started") and not self.state.get("run_used_boosters"):
                self.state["run_used_boosters"] = True
                dirty = True
        if snap.max_hp >= 199.0 and snap.slowmo_max_charge >= 15.0:
            self._mark_unlocked(
                out,
                "explorer",
                f"RAM max HP {snap.max_hp:.0f} & SlowMo {snap.slowmo_max_charge:.2f}s",
            )
            dirty = True

        # 5. Reload / pointer reallocation detection (reset baselines without counting deltas)
        prev = self._prev_snap
        if prev is None or (
            prev.player_ptr != snap.player_ptr
            or prev.m_hobject != snap.m_hobject
            or prev.ammo_ptr != snap.ammo_ptr
            or prev.gear_ptr != snap.gear_ptr
        ):
            self._prev_snap = snap
            self._prev_dead = snap.is_dead
            self._prev_killed_count = snap.num_times_killed
            if dirty:
                self.save_state()
            return out

        # 6. Death detection (Survivalist + Suicide King)
        just_died = (not self._prev_dead and snap.is_dead) or (
            self._prev_killed_count is not None and snap.num_times_killed > self._prev_killed_count
        )
        if just_died:
            if self.state.get("run_started"):
                self.state["run_deaths"] = int(self.state.get("run_deaths") or 0) + 1
                dirty = True
            if snap.m_hobject != 0 and snap.m_hlast_damager == snap.m_hobject:
                self.state["suicides"] = int(self.state.get("suicides") or 0) + 1
                dirty = True
                if self.state["suicides"] >= 5:
                    self._mark_unlocked(
                        out,
                        "suicide-king",
                        f"Self-inflicted deaths: {self.state['suicides']}/5",
                    )
            self._prev_dead = True
            self._prev_killed_count = snap.num_times_killed
            # Ignore ammo/gear/armor changes on death
            self._prev_snap = snap
            if dirty:
                self.save_state()
            return out

        if not snap.is_dead:
            self._prev_dead = False
        self._prev_killed_count = snap.num_times_killed

        # Skip gameplay stat deltas while dead
        if snap.is_dead:
            self._prev_snap = snap
            if dirty:
                self.save_state()
            return out

        # 7. Real Time (player-activated SlowMo)
        if snap.slowmo_player_controlled or (
            prev.slowmo_player_controlled and snap.slowmo_charge < prev.slowmo_charge - 0.05
        ):
            if self.state.get("run_started") and not self.state.get("run_used_slowmo"):
                self.state["run_used_slowmo"] = True
                dirty = True

        # 8. Ammo Hog (actual ammo consumed from [player+0x7AC] indices 0..34)
        if len(prev.ammo) == AMMO_ARRAY_COUNT and len(snap.ammo) == AMMO_ARRAY_COUNT:
            consumed = 0
            for old_v, new_v in zip(prev.ammo, snap.ammo):
                if old_v > new_v:
                    delta = old_v - new_v
                    # Guard against script/reload wipe anomalies
                    if delta <= 50:
                        consumed += delta
            if consumed > 0 and self.state.get("run_started"):
                self.state["run_shots_consumed"] = int(self.state.get("run_shots_consumed") or 0) + consumed
                dirty = True

        # 9. Medic! (MedKit gear decrement paired with HP increase)
        prev_med = prev.medkit_count
        cur_med = snap.medkit_count
        if (
            prev_med is not None
            and cur_med is not None
            and cur_med < prev_med
            and snap.hp > prev.hp + 0.5
        ):
            used = prev_med - cur_med
            if 1 <= used <= 3:
                self.state["medkits_used"] = int(self.state.get("medkits_used") or 0) + used
                dirty = True
                if self.state["medkits_used"] >= 50:
                    self._mark_unlocked(out, "medic", f"Medkits used: {self.state['medkits_used']}/50")

        # 10. Bullet Sponge (m_fArmorPoints at player+0x6E8 increase while alive)
        if snap.armor > prev.armor + 0.5 and snap.armor <= snap.max_armor + 1.0:
            self.state["armor_vests_used"] = int(self.state.get("armor_vests_used") or 0) + 1
            dirty = True
            if self.state["armor_vests_used"] >= 50:
                self._mark_unlocked(
                    out,
                    "bullet-sponge",
                    f"Armor vests used: {self.state['armor_vests_used']}/50",
                )

        self._prev_snap = snap
        if dirty:
            self.save_state()
        return out

    def process_save_event(
        self,
        parsed_sav: dict[str, Any],
        is_reload_sav: bool = False,
        is_initial_scan: bool = False,
    ) -> list[tuple[str, str]]:
        """Evaluate unlocks from a parsed .sav file (e.g. Reload.sav on level transition)."""
        out: list[tuple[str, str]] = []
        if not parsed_sav or not parsed_sav.get("valid"):
            return out
        dirty = False

        world = normalize_world_name(parsed_sav.get("world") or parsed_sav.get("mission") or "")
        # Persist collected phones/laptops across checkpoints, quicksaves, manual saves, and level reloads
        found_intel = parsed_sav.get("collected_intel") or []
        if found_intel:
            known = set(self.state.get("collected_intel") or [])
            before_cnt = len(known)
            known.update(found_intel)
            if len(known) != before_cnt:
                self.state["collected_intel"] = sorted(known)
                dirty = True
            if len(known) >= FEAR1_INTEL_TOTAL:
                self._mark_unlocked(out, "intel", f"Collected all {len(known)}/{FEAR1_INTEL_TOTAL} phones & laptops")
                dirty = True

        max_hp = parsed_sav.get("max_health")
        max_slowmo = parsed_sav.get("max_slowmo")

        # Explorer can be detected from any valid save (both health & reflex boosters maxed)
        if max_hp is not None and max_slowmo is not None:
            if max_hp >= 199 and max_slowmo >= 15.0:
                self._mark_unlocked(out, "explorer", f"Save max HP {max_hp} & SlowMo {max_slowmo:.2f}s")
                dirty = True
            if self.state.get("run_started") and (max_hp > 100 or max_slowmo > 10.05):
                if not self.state.get("run_used_boosters"):
                    self.state["run_used_boosters"] = True
                    dirty = True

        # Interval & completion detection only on newly written Reload.sav (never on initial scan)
        if is_reload_sav and world and not is_initial_scan:
            prev_save_world = self.state.get("save_last_world", "")
            if world == "intro":
                self._start_new_campaign_run()
                dirty = True
            elif prev_save_world and (prev_save_world, world) in INTERVAL_TRANSITIONS:
                slug = INTERVAL_TRANSITIONS[(prev_save_world, world)]
                self._mark_unlocked(out, slug, f"Reload.sav transition {prev_save_world} -> {world}")
                dirty = True
            elif world in RELOAD_ENTRY_INTERVAL and prev_save_world != world:
                slug = RELOAD_ENTRY_INTERVAL[world]
                self._mark_unlocked(out, slug, f"Reload.sav entered {world}")
                dirty = True

            if world == "aftermath" and prev_save_world != "aftermath":
                self._evaluate_campaign_completion(
                    out,
                    "Reload.sav 22_Aftermath",
                    max_hp=float(max_hp) if max_hp is not None else None,
                    max_slowmo=float(max_slowmo) if max_slowmo is not None else None,
                )
                dirty = True

            if world != prev_save_world:
                self.state["save_last_world"] = world
                dirty = True
        elif is_reload_sav and world and is_initial_scan:
            # Record current world without firing stale interval unlocks
            if not self.state.get("save_last_world"):
                self.state["save_last_world"] = world
                dirty = True

        if dirty:
            self.save_state()
        return out

    def process_game_ini_event(self, ini_data: dict[str, Any], is_initial_scan: bool = False) -> list[tuple[str, str]]:
        """Evaluate Game.ini EndGame=1 transition."""
        out: list[tuple[str, str]] = []
        end_game = bool(ini_data.get("end_game"))
        prev_seen = bool(self.state.get("endgame_seen"))
        if is_initial_scan:
            if end_game != prev_seen:
                self.state["endgame_seen"] = end_game
                self.save_state()
            return out
        if end_game and not prev_seen:
            self.state["endgame_seen"] = True
            self._evaluate_campaign_completion(out, "Game.ini EndGame=1")
            self.save_state()
        elif not end_game and prev_seen:
            self.state["endgame_seen"] = False
            self.save_state()
        return out


# ------------------------------------------------------------------ Windows read-only memory reader

class MemoryBackend:
    """Abstract read-only memory backend (implemented by Windows and mock backends)."""

    def list_modules(self) -> list[tuple[str, int, int]]:
        raise NotImplementedError

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class WindowsFearMemoryBackend(MemoryBackend):
    """Read-only Windows ReadProcessMemory backend (0x0410 access mask)."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.handle: int | None = None
        if sys.platform != "win32":
            return
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.ReadProcessMemory.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        k32.ReadProcessMemory.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = ctypes.c_int
        self._k32 = k32
        h = k32.OpenProcess(READ_ONLY_ACCESS, 0, int(pid))
        self.handle = int(h) if h else None

    @property
    def attached(self) -> bool:
        return bool(self.handle)

    def list_modules(self) -> list[tuple[str, int, int]]:
        if sys.platform != "win32" or not self.handle:
            return []

        class MODULEENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", ctypes.c_uint32),
                ("th32ModuleID", ctypes.c_uint32),
                ("th32ProcessID", ctypes.c_uint32),
                ("GlblcntUsage", ctypes.c_uint32),
                ("ProccntUsage", ctypes.c_uint32),
                ("modBaseAddr", ctypes.c_void_p),
                ("modBaseSize", ctypes.c_uint32),
                ("hModule", ctypes.c_void_p),
                ("szModule", ctypes.c_wchar * 256),
                ("szExePath", ctypes.c_wchar * 260),
            ]

        k32 = self._k32
        snap = k32.CreateToolhelp32Snapshot(MODULE_FLAGS, int(self.pid))
        if not snap or snap == ctypes.c_void_p(-1).value:
            return []
        modules: list[tuple[str, int, int]] = []
        try:
            me = MODULEENTRY32W()
            me.dwSize = ctypes.sizeof(MODULEENTRY32W)
            ok = k32.Module32FirstW(snap, ctypes.byref(me))
            while ok:
                modules.append((str(me.szModule), int(me.modBaseAddr or 0), int(me.modBaseSize)))
                ok = k32.Module32NextW(snap, ctypes.byref(me))
        finally:
            k32.CloseHandle(snap)
        return modules

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        if not self.handle or size <= 0 or addr <= 0:
            return None
        buf = (ctypes.c_char * size)()
        read_n = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(
            ctypes.c_void_p(self.handle),
            ctypes.c_void_p(addr),
            buf,
            size,
            ctypes.byref(read_n),
        )
        if not ok or read_n.value < size:
            return None
        return bytes(buf[: read_n.value])

    def close(self) -> None:
        if self.handle and sys.platform == "win32":
            try:
                self._k32.CloseHandle(ctypes.c_void_p(self.handle))
            except Exception:
                pass
        self.handle = None


class FearMemoryReader:
    """Resolves FEAR.exe + Gam*.tmp PlayerObjList AOB and reads live FearRamSnapshot."""

    def __init__(self, backend: MemoryBackend | None = None) -> None:
        self.backend: MemoryBackend | None = backend
        self.pid: int | None = None
        self.exe_base: int = 0
        self.exe_size: int = 0
        self.server_base: int = 0
        self.server_size: int = 0
        self.begin_global: int = 0
        self.end_global: int = 0

    def attach(self, pid: int, backend: MemoryBackend | None = None) -> bool:
        self.close()
        self.pid = pid
        if backend is not None:
            self.backend = backend
        else:
            wb = WindowsFearMemoryBackend(pid)
            if not wb.attached:
                return False
            self.backend = wb
        return self._resolve_modules()

    def _resolve_modules(self) -> bool:
        if self.backend is None:
            return False
        mods = self.backend.list_modules()
        self.exe_base = 0
        self.exe_size = 0
        self.server_base = 0
        self.server_size = 0
        self.begin_global = 0
        self.end_global = 0

        gam_candidates: list[tuple[str, int, int]] = []
        for name, base, size in mods:
            low = name.lower()
            if low == "fear.exe" and self.exe_base == 0:
                self.exe_base, self.exe_size = base, size
            elif (low.startswith("gam") and low.endswith(".tmp")) or low == "gameserver.dll":
                gam_candidates.append((low, base, size))

        if self.exe_base == 0:
            return False

        # Scan all Gam*.tmp candidates (GameClient.dll often appears before GameServer.dll)
        for _low, base, size in gam_candidates:
            if size >= 0x200000:
                img = self.backend.read_bytes(base, size)
                if img:
                    hits = scan_aob(img, PLAYER_OBJ_LIST_AOB)
                    if hits:
                        off = hits[0]
                        bg = struct.unpack_from("<I", img, off + 2)[0]
                        eg = struct.unpack_from("<I", img, off + 8)[0]
                        if valid_ptr(bg) and valid_ptr(eg):
                            self.server_base, self.server_size = base, size
                            self.begin_global, self.end_global = bg, eg
                            break
        return True

    def _resolve_player_list_aob(self) -> bool:
        if self.backend is None or not self.server_base or not self.server_size:
            return False
        img = self.backend.read_bytes(self.server_base, self.server_size)
        if not img:
            return False
        hits = scan_aob(img, PLAYER_OBJ_LIST_AOB)
        if not hits:
            return False
        off = hits[0]
        self.begin_global = struct.unpack_from("<I", img, off + 2)[0]
        self.end_global = struct.unpack_from("<I", img, off + 8)[0]
        return valid_ptr(self.begin_global) and valid_ptr(self.end_global)

    def _read_u32(self, addr: int) -> int | None:
        if self.backend is None or not valid_ptr(addr):
            return None
        b = self.backend.read_bytes(addr, 4)
        if not b or len(b) < 4:
            return None
        return struct.unpack("<I", b)[0]

    def read_snapshot(self) -> FearRamSnapshot | None:
        if self.backend is None or not self.exe_base:
            return None

        # 1. Read world string & loading flag from FEAR.exe
        world_off = WORLD_OFFSET_10 if self.exe_size == RETAIL_10_EXE_SIZE else WORLD_OFFSET_108
        raw_world = self.backend.read_bytes(self.exe_base + world_off, 64)
        if raw_world is None:
            return None  # Process likely exited
        nul = raw_world.find(b"\x00")
        if nul != -1:
            raw_world = raw_world[:nul]
        world_str = raw_world.decode("ascii", errors="ignore").strip()

        loading = False
        if self.exe_size != RETAIL_10_EXE_SIZE:
            bl_bytes = self.backend.read_bytes(self.exe_base + BLOADING_OFFSET_108, 4)
            if bl_bytes and len(bl_bytes) == 4:
                bl = struct.unpack("<I", bl_bytes)[0]
                if bl in (1, 2):
                    loading = True

        snap = FearRamSnapshot(world=world_str, loading=loading)
        if loading or not world_str:
            return snap

        # 2. Lazily resolve server module & PlayerObjList AOB once in-game
        if not self.begin_global:
            if not self.server_base:
                self._resolve_modules()
            elif not self._resolve_player_list_aob():
                return snap
        if not self.begin_global:
            return snap

        # 3. Re-resolve CPlayerObj* on EVERY poll
        begin_ptr = self._read_u32(self.begin_global)
        end_ptr = self._read_u32(self.end_global)
        if not valid_ptr(begin_ptr) or not valid_ptr(end_ptr) or begin_ptr >= end_ptr:
            return snap
        player_ptr = self._read_u32(begin_ptr)
        if not valid_ptr(player_ptr):
            return snap

        pbuf = self.backend.read_bytes(player_ptr, PLAYER_READ_SIZE)
        if not pbuf or len(pbuf) < PLAYER_READ_SIZE:
            return snap

        snap.player_ptr = player_ptr
        snap.m_hobject = struct.unpack_from("<I", pbuf, OFF_M_HOBJECT)[0]
        snap.m_hlast_damager = struct.unpack_from("<I", pbuf, OFF_M_HLASTDAMAGER)[0]
        snap.max_hp = struct.unpack_from("<f", pbuf, OFF_M_FMAXHITPOINTS)[0]
        snap.hp = struct.unpack_from("<f", pbuf, OFF_M_FHITPOINTS)[0]
        snap.max_armor = struct.unpack_from("<f", pbuf, OFF_M_FMAXARMORPOINTS)[0]
        snap.armor = struct.unpack_from("<f", pbuf, OFF_M_FARMORPOINTS)[0]
        snap.destructible_flags = pbuf[OFF_M_DESTRUCTIBLEFLAGS]
        snap.player_state = struct.unpack_from("<i", pbuf, OFF_M_EPLAYERSTATE)[0]
        snap.num_times_killed = struct.unpack_from("<I", pbuf, OFF_DW_NUM_TIMES_KILLED)[0]
        snap.slowmo_charge = struct.unpack_from("<f", pbuf, OFF_M_FSLOWMO_CHARGE)[0]
        snap.slowmo_player_controlled = bool(pbuf[OFF_M_BSLOWMO_PLAYER])
        snap.slowmo_max_charge = struct.unpack_from("<f", pbuf, OFF_M_FSLOWMO_MAX)[0]

        # Sanity-guard NaN/inf floats
        for attr in ("max_hp", "hp", "max_armor", "armor", "slowmo_charge", "slowmo_max_charge"):
            v = getattr(snap, attr)
            if not math.isfinite(v):
                setattr(snap, attr, 0.0)

        # 4. Re-resolve heap ammo array [player+0x7AC]
        ammo_ptr = struct.unpack_from("<I", pbuf, OFF_M_PAMMO)[0]
        if valid_ptr(ammo_ptr):
            abuf = self.backend.read_bytes(ammo_ptr, AMMO_ARRAY_COUNT * 4)
            if abuf and len(abuf) == AMMO_ARRAY_COUNT * 4:
                snap.ammo_ptr = ammo_ptr
                snap.ammo = struct.unpack("<" + "I" * AMMO_ARRAY_COUNT, abuf)

        snap.cur_weapon_handle = struct.unpack_from("<I", pbuf, OFF_M_HCURWEAPON)[0]
        snap.cur_weapon_name = read_hrecord_name(self.backend, snap.cur_weapon_handle)
        snap.weapons_ptr = struct.unpack_from("<I", pbuf, OFF_M_PWEAPONS)[0]
        snap.shots_fired = struct.unpack_from("<I", pbuf, OFF_DW_NUM_SHOTS_FIRED)[0]
        snap.enemy_kills = struct.unpack_from("<I", pbuf, OFF_DW_NUM_ENEMY_KILLS)[0]
        snap.headshot_hits = struct.unpack_from("<I", pbuf, OFF_DW_HEADSHOT_HITS)[0]

        # 5. Re-resolve heap gear vector [player+0x24CC..0x24D0]
        gear_begin = struct.unpack_from("<I", pbuf, OFF_M_VEC_GEAR_BEGIN)[0]
        gear_end = struct.unpack_from("<I", pbuf, OFF_M_VEC_GEAR_END)[0]
        if valid_ptr(gear_begin) and valid_ptr(gear_end) and gear_begin < gear_end:
            glen = gear_end - gear_begin
            if 1 <= glen <= 64:
                gbuf = self.backend.read_bytes(gear_begin, glen)
                if gbuf and len(gbuf) == glen:
                    snap.gear_ptr = gear_begin
                    snap.gear = tuple(gbuf)

        return snap

    def close(self) -> None:
        if self.backend is not None:
            self.backend.close()
        self.backend = None
        self.pid = None
        self.exe_base = 0
        self.exe_size = 0
        self.server_base = 0
        self.server_size = 0
        self.begin_global = 0
        self.end_global = 0


# ---------------------------------------------------------------------------
# Shared LithTech Jupiter EX HRECORD & CArsenal weapon-kill attribution
# Verified against live Steam FEARXP.exe / FEARXP2.exe probe (16-byte CRecord:
# +0x00 const char* m_pszName, +0x04 HCATEGORY, +0x08 nAttrs, +0x0C pAttrs).
# ---------------------------------------------------------------------------

def read_hrecord_name(backend: MemoryBackend | None, hrecord: int) -> str:
    """Resolve an untagged LithTech Jupiter EX HRECORD pointer to its ASCII record name.

    Live probe verified that HRECORD points directly (unmasked) to a 16-byte CRecord
    whose first 32-bit word (+0x00) is a char* into the loaded GameDatabase string pool.
    """
    if backend is None or not valid_ptr(hrecord):
        return ""
    raw_ptr = backend.read_bytes(hrecord, 4)
    if not raw_ptr or len(raw_ptr) != 4:
        return ""
    name_ptr = struct.unpack("<I", raw_ptr)[0]
    if not valid_ptr(name_ptr):
        return ""
    raw_name = backend.read_bytes(name_ptr, 64)
    if not raw_name:
        return ""
    nul = raw_name.find(b"\x00")
    if nul != -1:
        raw_name = raw_name[:nul]
    if not (2 <= len(raw_name) <= 64):
        return ""
    if not all(0x20 <= b <= 0x7E for b in raw_name):
        return ""
    return raw_name.decode("ascii")


def canonicalize_fear_weapon_name(raw_name: str | None) -> str | None:
    """Map a LithTech GameDatabase weapon/ammo record name to a canonical weapon key."""
    if not raw_name:
        return None
    norm = "".join(ch for ch in raw_name.lower() if ch.isalnum())
    if not norm:
        return None
    if norm == "unsupportedbaseweapon":
        return None
    if norm == "turret":
        return "deployable_turret"
    if "grenadelauncher" in norm or "k3bt" in norm:
        return "grenade_launcher"
    if "lasercarbine" in norm or "type12" in norm or "laser" in norm:
        return "laser_carbine"
    if "minigun" in norm or "tg2a" in norm or "chaingun" in norm:
        return "minigun"
    if "lightning" in norm or "lp4" in norm:
        return "lightning_arc"
    if "advancedrifle" in norm or "ves" in norm or "ve5" in norm:
        return "advanced_rifle"
    if "assaultrifle" in norm or "g2a2" in norm:
        return "assault_rifle"
    if "pistol" in norm or "at14" in norm:
        return "pistol"
    if "shotgun" in norm or "vk12" in norm:
        return "shotgun"
    if "submachine" in norm or "smg" in norm or "rpl" in norm:
        return "submachine_gun"
    if "semiauto" in norm or "asprifle" in norm or norm == "asp":
        return "asp_rifle"
    if "nailgun" in norm or "penetrator" in norm:
        return "penetrator"
    if "cannon" in norm or "mp50" in norm:
        return "repeating_cannon"
    if "plasma" in norm or "particle" in norm or "type7" in norm:
        return "particle_weapon"
    if "missile" in norm or "rocket" in norm or "mod3" in norm:
        return "rocket_launcher"
    if "prox" in norm or "mine" in norm:
        return "proximity_mine"
    if "remote" in norm or "detonator" in norm or "m77" in norm:
        return "remote_bomb"
    if "turret" in norm:
        return "deployable_turret"
    if "frag" in norm or "grenade" in norm:
        return "frag_grenade"
    return None


ORDNANCE_TTL_SECONDS: dict[str, float] = {
    "frag_grenade": 10.0,
    "grenade_launcher": 10.0,
    "rocket_launcher": 10.0,
    "proximity_mine": 120.0,
    "remote_bomb": 120.0,
    "deployable_turret": 120.0,
}

THROWABLE_KEYS: frozenset[str] = frozenset({
    "frag_grenade",
    "proximity_mine",
    "remote_bomb",
    "deployable_turret",
})


class WeaponKillAttributor:
    """Attributes live MissionStats.dwNumEnemyKills increments to canonical weapons.

    Combines:
      1. Direct HRECORD -> ASCII record name resolution on CArsenal.m_hCurWeapon.
      2. CArsenal.m_pAmmo per-slot decrement tracking (auto-binding unknown handles
         and catching delayed kills from grenades, mines, remote bombs, and turrets).
    """

    def __init__(self, ammo_index_to_weapon: dict[int, str]) -> None:
        self.ammo_index_to_weapon = dict(ammo_index_to_weapon)
        self._last_player_ptr: int = 0
        self._prev_kills: int | None = None
        self._prev_shots: int | None = None
        self._prev_ammo: tuple[int, ...] | None = None
        self._handle_to_weapon: dict[int, str] = {}
        self._active_ordnance: list[tuple[str, float]] = []

    def reset(self) -> None:
        self._last_player_ptr = 0
        self._prev_kills = None
        self._prev_shots = None
        self._prev_ammo = None
        self._active_ordnance.clear()

    def process_sample(
        self,
        *,
        player_ptr: int,
        cur_weapon_handle: int,
        cur_weapon_name: str,
        ammo: tuple[int, ...],
        shots_fired: int,
        enemy_kills: int,
        now_ts: float | None = None,
    ) -> list[tuple[str, int]]:
        """Return list of (canonical_weapon_key, kill_delta) attributed on this poll."""
        if player_ptr == 0:
            return []
        ts = time.monotonic() if now_ts is None else now_ts

        # Prune expired ordnance entries
        self._active_ordnance = [
            (wk, exp) for (wk, exp) in self._active_ordnance if exp >= ts
        ]

        canon_cur = canonicalize_fear_weapon_name(cur_weapon_name)
        if canon_cur and cur_weapon_handle:
            self._handle_to_weapon[cur_weapon_handle] = canon_cur

        # New player object (level transition / reload): establish baseline only
        if player_ptr != self._last_player_ptr:
            self._last_player_ptr = player_ptr
            self._prev_kills = enemy_kills
            self._prev_shots = shots_fired
            self._prev_ammo = ammo
            self._active_ordnance.clear()
            return []

        decremented_guns: list[str] = []
        decremented_throwables: list[str] = []
        if self._prev_ammo is not None and ammo:
            n = min(len(self._prev_ammo), len(ammo))
            for idx in range(n):
                if ammo[idx] < self._prev_ammo[idx]:
                    wk = self.ammo_index_to_weapon.get(idx)
                    if wk:
                        if wk in THROWABLE_KEYS:
                            decremented_throwables.append(wk)
                        else:
                            decremented_guns.append(wk)
                        if wk in ORDNANCE_TTL_SECONDS:
                            self._active_ordnance.append((wk, ts + ORDNANCE_TTL_SECONDS[wk]))

        # Bind current weapon handle from gun ammo decrement as fallback
        if cur_weapon_handle and len(decremented_guns) == 1 and cur_weapon_handle not in self._handle_to_weapon:
            self._handle_to_weapon[cur_weapon_handle] = decremented_guns[0]

        prev_kills = self._prev_kills
        prev_shots = self._prev_shots
        self._prev_kills = enemy_kills
        self._prev_shots = shots_fired
        self._prev_ammo = ammo

        if prev_kills is None or enemy_kills <= prev_kills:
            return []
        dk = enemy_kills - prev_kills
        if dk > 20:
            # Guard against bogus counter jump on reload/corruption
            return []

        shots_inc = (prev_shots is not None and shots_fired > prev_shots)

        # Attribution priority:
        # 1. If a throwable decremented this tick and no gun shot fired -> that throwable.
        # 2. If no gun shot fired and active ordnance exists -> most recent active ordnance.
        # 3. Equipped weapon via HRECORD name -> gun ammo decrement this tick -> learned handle map.
        chosen: str | None = None
        if not shots_inc and decremented_throwables:
            chosen = decremented_throwables[-1]
        elif not shots_inc and self._active_ordnance:
            chosen = self._active_ordnance[-1][0]
        elif cur_weapon_name == "unsupported_base_weapon":
            chosen = None
        else:
            chosen = canon_cur
            if chosen is None and decremented_guns:
                chosen = decremented_guns[-1]
            if chosen is None and cur_weapon_handle:
                chosen = self._handle_to_weapon.get(cur_weapon_handle)

        if not chosen:
            return []
        return [(chosen, dk)]

# Base F.E.A.R. (21090) weapon tracking; indices differ from both expansions.
BASE_AMMO_INDEX_TO_WEAPON: dict[int, str] = {
    1: "assault_rifle",
    4: "repeating_cannon",
    6: "frag_grenade",
    19: "rocket_launcher",
    20: "penetrator",
    23: "pistol",
    24: "particle_weapon",
    25: "proximity_mine",
    26: "remote_bomb",
    28: "asp_rifle",
    30: "shotgun",
    31: "submachine_gun"
}
BASE_WEAPON_RECORD_TO_KEY: dict[str, str] = {
    "pistol": "pistol",
    "dual pistols": "pistol",
    "submachinegun": "submachine_gun",
    "assault rifle": "assault_rifle",
    "shotgun": "shotgun",
    "nail gun": "penetrator",
    "semi-auto rifle": "asp_rifle",
    "cannon": "repeating_cannon",
    "plasma weapon": "particle_weapon",
    "missile launcher": "rocket_launcher",
    "frag grenade": "frag_grenade",
    "proximity": "proximity_mine",
    "remote charge": "remote_bomb",
    "remote detonator": "remote_bomb",
    "turret": "turret",
    "turret_ceiling": "turret",
    "turret_helicopter": "turret",
    "turret_remote": "turret",
    "turret_street": "turret"
}
BASE_TRACKED_WEAPONS = frozenset(BASE_AMMO_INDEX_TO_WEAPON.values())
BASE_THROWABLE_EXPLOSIVES = ("frag_grenade", "proximity_mine", "remote_bomb")
BASE_WEAPON_KILL_TARGETS: tuple[tuple[str, str, int], ...] = (
    ('pistoleer', 'pistol', 50),
    ('sub-jugator', 'submachine_gun', 50),
    ('assaulter', 'assault_rifle', 50),
    ('pumpshotty-ownage', 'shotgun', 50),
    ('perforator', 'penetrator', 50),
    ('sniper', 'asp_rifle', 50),
    ('repeating-offender', 'repeating_cannon', 25),
    ('disintegrator', 'particle_weapon', 25),
    ('rocketman', 'rocket_launcher', 25),
    ('grenadier', 'frag_grenade', 25),
    ('trap-layer', 'proximity_mine', 25),
    ('sapper', 'remote_bomb', 25),
    ('demolitions-expert', 'explosives', 25),
)
