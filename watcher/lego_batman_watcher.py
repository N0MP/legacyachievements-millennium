#!/usr/bin/env python3
"""LEGO Batman: The Videogame (Steam AppID 21000) achievement watcher prototype.

Pure Python standard library. On Windows it can:
  - attach to LEGOBatman.exe and read LiveSplit-verified memory
  - watch the Saved Games folder for file changes
  - show a Steam-style bottom-right unlock toast with Steam's own achievement sound
  - sync an unlock to LegacyAchievements

Memory addresses come from the LiveSplit ASL by Siedemnastek and Biksel (V4):
https://raw.githubusercontent.com/Biksell/asl/main/LEGO%20Batman/LEGOBatman.asl
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import html
import re
import urllib.parse
import json
import os
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
STATE_PATH = APP_DIR / "watcher_state.json"
APPID = 21000
PROCESS_NAMES = ("legobatman.exe",)

# Relative offsets (RVAs) from LEGOBatman.exe module base (LiveSplit V4 ASL).
# Resolved at runtime as module_base + offset (e.g. 0x400000 + 0x6C98C4 = 0xAC98C4).
ASL = {
    "loading": (0x5C999C, "bool"),
    "loading3": (0x6CA7B0, "bool"),
    "loading4": (0x6B29D0, "bool"),
    "hardload": (0x6C9FD0, "bool"),
    "softload": (0x5C4A10, "bool"),
    "fades": (0x70AAC0, "bool"),
    "cutscene": (0x5D48F8, "bool"),
    "reset": (0x5A08C8, "bool"),
    "menu": (0x59D384, "int"),
    "room_id": (0x6C98C4, "int"),
    "ui_element_change": (0x6D0270, "bool"),
    "status": (0x696BA8, "bool"),
    "newgame": (0x6D5C78, "ulong"),
}

# Status-screen room IDs listed by the same ASL. The script does not name
# which level each ID belongs to, so these are telemetry only.
STATUS_ROOM_IDS = {
    22, 28, 34, 41, 46, 53, 61, 69, 77, 85, 95, 101, 107, 114, 121, 127,
    133, 140, 148, 156, 164, 170, 176, 182, 190, 196, 202, 208, 214, 220,
    225, 228,
}

# Steam LEGOBatman.exe was re-linked in July 2025 and its data addresses moved
# by +0x1000 (noted by the LB1 Archipelago mod, ZAPaDASH04: "7/9/2025 update ...
# +0x1000 is the general fix ... for data addresses"). The LiveSplit V4 ASL
# (2024) predates that, so the current Steam build uses ASL RVA + 0x1000.
DATA_SHIFT_UPDATED = 0x1000

# Pointer to the in-memory save block (g_unk009c59cc in the LB1 decompilation,
# VA 0x009C59CC -> RVA 0x5C59CC on the updated Steam build). The save block is
# 0x7E18 bytes and is written to disk verbatim, followed by a 4-byte checksum.
SAVE_BLOCK_PTR_RVA = {0x1000: 0x5C59CC, 0x0: 0x5C49CC}
SAVE_BLOCK_SIZE = 0x7E18
SAVE_CHECKSUM_SEED = 0x5C0999

# Offsets inside the save block (LB1 decompilation, wasdhjklxyz/lb1).
SAVE_AREA_BASE = 0x77D8          # 12-byte entries per area
SAVE_AREA_STRIDE = 0x0C
AREA_TRUE_HERO_STORY = 0
AREA_TRUE_HERO_FREEPLAY = 1
AREA_STORY_COMPLETE = 2
AREA_FREEPLAY_COMPLETE = 3
AREA_MINIKIT_COUNT = 5
AREA_FLAGS = 7                   # bit 0 = red power brick collected
SAVE_SUITS = 0x7BB4              # bitmask, default 0x21 (Bat Suit + Robin Suit)
SUIT_ALL_MASK = 0x3FF            # 10 suits
SAVE_EXTRAS = 0x7BB8             # g_unk00abe2c0 bitfield (extras + suit upgrades)
SUIT_UPGRADE_FIRST_BIT = 21      # Shop.cs IDs 21..35 (0x15, count 0x0F = 15 upgrades)
SUIT_UPGRADE_COUNT = 15
SUIT_UPGRADE_MASK = ((1 << SUIT_UPGRADE_COUNT) - 1) << SUIT_UPGRADE_FIRST_BIT
SAVE_STUDS = 0x7BD0              # u32 total studs
SAVE_COMPLETION_FLAGS = 0x7BD7   # bit 0 = 100% complete
SAVE_CHARACTERS = 0x7CC4         # one byte per character id, bit 0 = collected
SAVE_HOSTAGES = 0x7E10           # bitmask, 25 hostages
HOSTAGE_TOTAL = 25
STUD_MAX = 4000000000

# Area index of each story level (Archipelago LB1_AP_Mod LevelMemoryOffsets * 4 / 12).
LEVEL_AREAS = {
    "H1-1": 3, "H1-2": 4, "H1-3": 5, "H1-4": 6, "H1-5": 7,
    "H2-1": 10, "H2-2": 11, "H2-3": 12, "H2-4": 13, "H2-5": 14,
    "H3-1": 17, "H3-2": 18, "H3-3": 19, "H3-4": 20, "H3-5": 21,
    "V1-1": 23, "V1-2": 24, "V1-3": 25, "V1-4": 26, "V1-5": 27,
    "V2-1": 28, "V2-2": 29, "V2-3": 30, "V2-4": 31, "V2-5": 32,
    "V3-1": 33, "V3-2": 34, "V3-3": 35, "V3-4": 36, "V3-5": 37,
}

# Status-screen room ID -> level (LB1_AP_Mod StatusScreenMapId and ZAPaDASH04
# isSublevelStatus; both agree, and the IDs match the LiveSplit status list).
STATUS_ROOM_LEVELS = {
    0x16: "H1-1", 0x22: "H1-2", 0x2E: "H1-3", 0x35: "H1-4", 0x4D: "H1-5",
    0x5F: "H2-1", 0x79: "H2-2", 0x6B: "H2-3", 0x8C: "H2-4", 0x94: "H2-5",
    0xA4: "H3-1", 0xAA: "H3-2", 0xB0: "H3-3", 0xBE: "H3-4", 0xCA: "H3-5",
    0x1C: "V1-1", 0x29: "V1-2", 0x3D: "V1-3", 0x45: "V1-4", 0x55: "V1-5",
    0x85: "V2-1", 0x65: "V2-2", 0x7F: "V2-3", 0x72: "V2-4", 0x9C: "V2-5",
    0xB6: "V3-1", 0xD6: "V3-2", 0xDC: "V3-3", 0xC4: "V3-4", 0xD0: "V3-5",
}

# Room ID -> story level, including the rooms inside each level and its status
# screen (ZAPaDASH04 LEGO-Batman-Archipelago-Mod levels.cpp sublevelToLevel).
ROOM_LEVELS = {
    0x12: "H1-1", 0x13: "H1-1", 0x16: "H1-1",
    0x1E: "H1-2", 0x1F: "H1-2", 0x22: "H1-2",
    0x2B: "H1-3", 0x2C: "H1-3", 0x2D: "H1-3", 0x2E: "H1-3",
    0x30: "H1-4", 0x31: "H1-4", 0x32: "H1-4", 0x33: "H1-4", 0x35: "H1-4",
    0x48: "H1-5", 0x4A: "H1-5", 0x4B: "H1-5", 0x4D: "H1-5",
    0x5B: "H2-1", 0x5C: "H2-1", 0x5D: "H2-1", 0x5F: "H2-1",
    0x74: "H2-2", 0x75: "H2-2", 0x77: "H2-2", 0x79: "H2-2",
    0x66: "H2-3", 0x67: "H2-3", 0x68: "H2-3", 0x6B: "H2-3",
    0x87: "H2-4", 0x88: "H2-4", 0x89: "H2-4", 0x8C: "H2-4",
    0x8E: "H2-5", 0x8F: "H2-5", 0x94: "H2-5",
    0xA0: "H3-1", 0xA1: "H3-1", 0xA2: "H3-1", 0xA4: "H3-1",
    0xA6: "H3-2", 0xA7: "H3-2", 0xA8: "H3-2", 0xAA: "H3-2",
    0xAC: "H3-3", 0xAD: "H3-3", 0xAE: "H3-3", 0xB0: "H3-3",
    0xB8: "H3-4", 0xB9: "H3-4", 0xBA: "H3-4", 0xBB: "H3-4", 0xBE: "H3-4",
    0xC6: "H3-5", 0xC7: "H3-5", 0xC8: "H3-5", 0xCA: "H3-5",
    0x18: "V1-1", 0x19: "V1-1", 0x1A: "V1-1", 0x1C: "V1-1",
    0x24: "V1-2", 0x25: "V1-2", 0x26: "V1-2", 0x27: "V1-2", 0x29: "V1-2",
    0x37: "V1-3", 0x38: "V1-3", 0x39: "V1-3", 0x3A: "V1-3", 0x3B: "V1-3", 0x3D: "V1-3",
    0x3F: "V1-4", 0x40: "V1-4", 0x41: "V1-4", 0x42: "V1-4", 0x43: "V1-4", 0x45: "V1-4",
    0x50: "V1-5", 0x51: "V1-5", 0x52: "V1-5", 0x53: "V1-5", 0x55: "V1-5",
    0x81: "V2-1", 0x82: "V2-1", 0x83: "V2-1", 0x85: "V2-1",
    0x61: "V2-2", 0x62: "V2-2", 0x65: "V2-2",
    0x7B: "V2-3", 0x7C: "V2-3", 0x7D: "V2-3", 0x7F: "V2-3",
    0x6D: "V2-4", 0x6E: "V2-4", 0x6F: "V2-4", 0x70: "V2-4", 0x72: "V2-4",
    0x96: "V2-5", 0x97: "V2-5", 0x98: "V2-5", 0x9C: "V2-5",
    0xB2: "V3-1", 0xB3: "V3-1", 0xB4: "V3-1", 0xB6: "V3-1",
    0xD2: "V3-2", 0xD3: "V3-2", 0xD4: "V3-2", 0xD6: "V3-2",
    0xD8: "V3-3", 0xD9: "V3-3", 0xDA: "V3-3", 0xDC: "V3-3",
    0xC0: "V3-4", 0xC1: "V3-4", 0xC2: "V3-4", 0xC4: "V3-4",
    0xCC: "V3-5", 0xCD: "V3-5", 0xCE: "V3-5", 0xD0: "V3-5",
}

# Kill-a-Moth: Killer Moth is fought in "In the Dark Night" (IGN walkthrough),
# Hero chapter 3 level 4.
KILLER_MOTH_LEVEL = "H3-4"

# Character save bytes (save block + 0x7CC4 + character id, bit 0 = collected).
# Character ids: jradcode23/LB1_AP_Mod CharacterHandler.cs.
# Hero/villain split: LEGO Batman Wiki "Characters (LEGO Batman: The Videogame)".
# Yeti is a Mr. Freeze goon (wiki), counted as a villain. Vehicles are excluded.
HERO_CHARACTERS = {
    0x00: "Batman", 0x01: "Robin", 0x18: "Bruce Wayne", 0x13: "Alfred",
    0x02: "Batgirl", 0x11: "Nightwing", 0x1B: "Commissioner Gordon",
    0x40: "Police Officer", 0xCB: "Fishmonger", 0x32: "Military Policeman",
    0x30: "Security Guard", 0x42: "SWAT", 0x2B: "Scientist", 0x2D: "Sailor",
    0x43: "Police Marksman", 0x46: "Zoo Sweeper",
}
VILLAIN_CHARACTERS = {
    0x0F: "Clayface", 0x16: "Mr. Freeze", 0x15: "Poison Ivy", 0x07: "Two-Face",
    0x0D: "The Riddler", 0x19: "Bane", 0x04: "Catwoman", 0x05: "Catwoman (Classic)",
    0x0E: "Killer Croc", 0x10: "Man-Bat", 0x0C: "The Penguin", 0x0B: "Harley Quinn",
    0x14: "The Scarecrow", 0x1A: "Killer Moth", 0x21: "Mad Hatter", 0x09: "The Joker",
    0x0A: "The Joker (Tropical)", 0x44: "Poison Ivy Goon", 0x3B: "Freeze Girl",
    0x3D: "Yeti", 0x39: "Riddler Goon", 0x3A: "Riddler Henchman",
    0x33: "Penguin Goon", 0x34: "Penguin Henchman", 0x29: "Penguin Minion",
    0x36: "Joker Goon", 0x37: "Joker Henchman", 0x38: "Clown Goon",
    0x08: "Hush", 0x12: "Ra's al Ghul",
}

# Playable hero/villain vehicles in SAVE_CHARACTERS (jradcode23/LB1_AP_Mod CharacterHandler.cs).
# 12 landcraft + 10 watercraft + 10 aircraft = 32 vehicles total.
VEHICLE_CHARACTERS = {
    # Landcraft (12)
    0x81: "Batmobile", 0x82: "Batcycle", 0x119: "Police Car", 0x11A: "Police Bike",
    0x11F: "Police Van", 0x121: "Bat-Tank", 0x110: "Catwoman's Motorcycle",
    0xC6: "Two-Face's Armoured Truck", 0xD2: "Mr. Freeze's Kart",
    0xCD: "Harley Quinn's Hammer Truck", 0x116: "The Joker's Van", 0x11B: "Garbage Truck",
    # Watercraft (10)
    0x84: "Batboat", 0xBD: "Robin's Watercraft", 0x10D: "Robin's Submarine",
    0xD1: "Police Watercraft", 0x9E: "Police Boat", 0xCE: "Penguin's Submarine",
    0xBA: "Killer Croc's Swamp Rider", 0xC0: "Penguin Goon Submarine",
    0x11D: "Mr. Freeze's Iceberg", 0x11E: "Mad Hatter's Steamboat",
    # Aircraft (10)
    0x83: "Batwing", 0xC4: "Batcopter", 0x101: "Harbour Helicopter",
    0x112: "Police Helicopter", 0x10F: "Bruce Wayne's Private Jet",
    0xC1: "The Joker's Helicopter", 0xD0: "The Scarecrow's Biplane",
    0x118: "Goon Helicopter", 0x11C: "Riddler's Jet", 0x122: "Mad Hatter's Glider",
}

# 19 working achievements with automated save-block or live RAM triggers (1,000 points total).
# The 27 unimplemented achievements were set aside in v0.3.7; their original DB rows,
# points, and watcher metadata are saved in backup-v0.3.6/lb1_removed_27_achievements.json.
# All 92 original icons remain bundled for future re-adding.
ACHIEVEMENT_CATALOG: dict[str, dict] = {
    "hero": {"title": "Hero", "description": "Complete the first episode - Hero.", "points": 45, "wired": True, "trigger": "save + status room (H1-5)"},
    "super-hero": {"title": "Super Hero", "description": "Complete the second episode - Hero.", "points": 45, "wired": True, "trigger": "save + status room (H2-5)"},
    "crusader": {"title": "Crusader", "description": "Complete the third episode - Hero.", "points": 45, "wired": True, "trigger": "save + status room (H3-5)"},
    "villain": {"title": "Villain", "description": "Complete the first episode - Villain.", "points": 45, "wired": True, "trigger": "save + status room (V1-5)"},
    "super-villain": {"title": "Super-villain", "description": "Complete the second episode - Villain.", "points": 45, "wired": True, "trigger": "save + status room (V2-5)"},
    "crime-lord": {"title": "Crime Lord", "description": "Complete the third episode - Villain.", "points": 45, "wired": True, "trigger": "save + status room (V3-5)"},
    "sidekick": {"title": "Sidekick", "description": "Complete a level in co-op.", "points": 30, "wired": True, "trigger": "live RAM (P2 active at status screen)"},
    "memorabilia": {"title": "Memorabilia", "description": "Collect all Memorabilia.", "points": 65, "wired": True, "trigger": "save (10/10 minikits on all 30 story levels)"},
    "league-of-assassins": {"title": "League of Assassins", "description": "Unlock all the Villain characters.", "points": 55, "wired": True, "trigger": "save (all 30 villain characters unlocked)"},
    "justice-league": {"title": "Justice League", "description": "Unlock all the Hero characters.", "points": 55, "wired": True, "trigger": "save (all 16 hero characters unlocked)"},
    "its-the-car-right": {"title": "It's the car, right?", "description": "Unlock all Vehicles (Hero/Villain).", "points": 55, "wired": True, "trigger": "save (all 32 hero/villain vehicles unlocked)"},
    "unbreakable": {"title": "Unbreakable", "description": "Finish a level without dying (Character) with no extras.", "points": 55, "wired": True, "trigger": "live RAM (death/extras counter == 0 at status screen)"},
    "the-city-is-safe-for-now": {"title": "The city is safe... for now", "description": "100% game completion.", "points": 100, "wired": True, "trigger": "save (100% completion flag at 0x7BD7 bit 0)"},
    "vigilante": {"title": "Vigilante", "description": "Rescue 25 civilians.", "points": 45, "wired": True, "trigger": "save (25 hostages rescued at 0x7E10)"},
    "be-a-hero": {"title": "Be a Hero", "description": "Super Hero on every level.", "points": 75, "wired": True, "trigger": "save (True Hero/Super Hero on all 30 story levels)"},
    "nice-outfit": {"title": "Nice Outfit!", "description": "Collect all suits.", "points": 40, "wired": True, "trigger": "save (all 10 suits at 0x7BB4 mask 0x3FF)"},
    "dressed-to-impress": {"title": "Dressed to Impress", "description": "Get all suit upgrades.", "points": 40, "wired": True, "trigger": "save (all 15 suit upgrades at 0x7BB8 bits 21..35)"},
    "the-richest-man-in-gotham": {"title": "The Richest Man in Gotham", "description": "Max out the stud counter.", "points": 75, "wired": True, "trigger": "save (studs >= 4,000,000,000 at 0x7BD0)"},
    "kill-a-moth": {"title": "Kill-a moth", "description": "Defeat Killer Moth.", "points": 40, "wired": True, "trigger": "save + status room (H3-4 In the Dark Night)"},
}

# Live RAM (LB1 decompilation, updated Steam build addresses = VA - 0x400000).
# g_unk00aca418 (VA 0x00ACA418): incremented when a player character dies
# (KillGameObject), reset to 0 at level start (FUN_004a7ad0), forced to 1 when
# cheat flag 0x2000 is active. So 0 at the status screen = no deaths.
DEATH_COUNTER_RVA = {0x1000: 0x6CA418, 0x0: 0x6C9418}
# Player[] pointer array (VA 0x00AB3960). Player object flags at +0x1FC,
# bit 0x80 = active (same bit the status screen uses for player_active).
PLAYER_PTRS_RVA = {0x1000: 0x6B3960, 0x0: 0x6B2960}
PLAYER_ACTIVE_FLAGS_OFFSET = 0x1FC
PLAYER_ACTIVE_BIT = 0x80

# Episode achievements: completing the last level of an episode.
EPISODE_FINAL_LEVELS = {
    "H1-5": "hero",
    "H2-5": "super-hero",
    "H3-5": "crusader",
    "V1-5": "villain",
    "V2-5": "super-villain",
    "V3-5": "crime-lord",
}
STATUS_ROOM_UNLOCKS = {
    room: EPISODE_FINAL_LEVELS[level]
    for room, level in STATUS_ROOM_LEVELS.items()
    if level in EPISODE_FINAL_LEVELS
}

DEFAULT_CONFIG = {
    "site_url": "https://legacyachievements.vercel.app",
    "username": "",
    "password": "",
    "api_token": "",
    "vercel_bypass_token": "",
    "appid": APPID,
    "poll_seconds": 0.4,
    "test_unlock_slug": "hero",
    "unlock_on_level_complete_slug": "",
    "status_room_unlocks": {},
    "toast_sound_enabled": True,
    "toast_sound_path": "",
}


def log(msg: str) -> None:
    stamp = time.strftime("%H:%M:%S")
    print(f"[{stamp}] {msg}", flush=True)


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except json.JSONDecodeError as exc:
            log(f"config.json is not valid JSON: {exc}")
    env_bypass = os.environ.get("VERCEL_BYPASS_TOKEN", "").strip()
    if env_bypass and not str(cfg.get("vercel_bypass_token") or "").strip():
        cfg["vercel_bypass_token"] = env_bypass
    # Accept the uppercase key if someone put it in config.json.
    if not str(cfg.get("vercel_bypass_token") or "").strip():
        alt = cfg.get("VERCEL_BYPASS_TOKEN")
        if isinstance(alt, str):
            cfg["vercel_bypass_token"] = alt
    return cfg


def save_dirs() -> list[Path]:
    dirs: list[Path] = []
    for env_name in ("LOCALAPPDATA", "APPDATA"):
        root = os.environ.get(env_name)
        if not root:
            continue
        base = Path(root) / "Warner Bros. Interactive Entertainment" / "LEGO Batman"
        dirs.append(base / "Saved Games")
        dirs.append(base / "SavedGames")
        dirs.append(base)
    # Also check Steam userdata for AppID 21000 (Steam Cloud saves)
    for pf in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
        root = os.environ.get(pf)
        if not root:
            continue
        userdata = Path(root) / "Steam" / "userdata"
        if userdata.is_dir():
            try:
                for user_dir in userdata.iterdir():
                    remote = user_dir / str(APPID) / "remote"
                    if remote.is_dir():
                        dirs.append(remote)
            except OSError:
                pass
    # Keep order, drop duplicates.
    seen = set()
    unique = []
    for d in dirs:
        key = str(d).lower()
        if key not in seen:
            seen.add(key)
            unique.append(d)
    return unique


def list_save_files() -> list[Path]:
    found: list[Path] = []
    for folder in save_dirs():
        if not folder.is_dir():
            continue
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for path in entries:
            if not path.is_file():
                continue
            name = path.name.lower()
            if name.startswith("savegame") or name.endswith(".lego batman") or name.endswith("_savedgame"):
                found.append(path)
    return found


def file_snapshot(path: Path) -> dict | None:
    try:
        data = path.read_bytes()
        stat = path.stat()
    except OSError:
        return None
    return {
        "path": str(path),
        "size": len(data),
        "mtime": stat.st_mtime,
        "sha256": hashlib.sha256(data).hexdigest(),
        "data": data,
    }


def diff_offsets(old: bytes, new: bytes, limit: int = 24) -> list[str]:
    changes = []
    n = max(len(old), len(new))
    for i in range(n):
        a = old[i] if i < len(old) else None
        b = new[i] if i < len(new) else None
        if a != b:
            changes.append(f"0x{i:04X}:{'' if a is None else f'{a:02X}'}->{'' if b is None else f'{b:02X}'}")
            if len(changes) >= limit:
                changes.append("...")
                break
    if len(old) != len(new):
        changes.append(f"size {len(old)}->{len(new)}")
    return changes


class SiteClient:
    def __init__(self, cfg: dict):
        self.base = str(cfg.get("site_url") or DEFAULT_CONFIG["site_url"]).rstrip("/")
        self.username = str(cfg.get("username") or "")
        self.password = str(cfg.get("password") or "")
        self.api_token = str(cfg.get("api_token") or "").strip()
        self.bypass = str(cfg.get("vercel_bypass_token") or "").strip()
        self.cookie = ""
        self.appid = int(cfg.get("appid") or APPID)

    def _headers(self, extra: dict | None = None) -> dict:
        headers = {"Accept": "application/json", "User-Agent": "LegacyAchievementsWatcher/0.1"}
        if self.bypass:
            headers["x-vercel-protection-bypass"] = self.bypass
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        elif self.cookie:
            headers["Cookie"] = self.cookie
        if extra:
            headers.update(extra)
        return headers

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, object, dict]:
        data = None
        headers = self._headers()
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                return resp.status, self._decode(raw, resp.headers.get("content-type", "")), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            return exc.code, self._decode(raw, exc.headers.get("content-type", "") if exc.headers else ""), dict(exc.headers or {})

    @staticmethod
    def _decode(raw: bytes, content_type: str):
        text = raw.decode("utf-8", errors="replace")
        if "json" in (content_type or "") or text[:1] in "{[":
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return text
        return text

    def login(self) -> bool:
        if self.api_token:
            return True
        if not self.username or not self.password:
            log("No API token or password in config.json, so unlocks cannot be synced yet.")
            log("Add api_token, or username + password, then run again.")
            return False
        status, payload, headers = self.request(
            "POST",
            "/api/auth/login",
            {"login": self.username, "password": self.password},
        )
        cookie = headers.get("Set-Cookie") or headers.get("set-cookie") or ""
        if status == 200 and "la_session=" in cookie:
            self.cookie = cookie.split(";", 1)[0]
            user = payload.get("user", {}) if isinstance(payload, dict) else {}
            log(f"Signed in to LegacyAchievements as {user.get('username') or self.username}.")
            return True
        # Some clients expose multiple Set-Cookie headers only via get_all; urllib combines them.
        if status == 200 and isinstance(payload, dict) and payload.get("user"):
            if cookie:
                self.cookie = cookie.split(";", 1)[0]
            log(f"Login returned HTTP {status} for {payload.get('user', {}).get('username')}.")
            return bool(self.cookie)
        detail = payload if isinstance(payload, str) else json.dumps(payload)[:240]
        log(f"Login failed (HTTP {status}): {detail}")
        return False

    def unlock(self, slug: str) -> dict | None:
        if not self.api_token and not self.cookie:
            if not self.login():
                return None
        status, payload, _headers = self.request(
            "POST",
            "/api/unlocks",
            {"appid": self.appid, "slug": slug, "unlocked": True},
        )
        if status == 401 and not self.api_token:
            self.cookie = ""
            if self.login():
                status, payload, _headers = self.request(
                    "POST",
                    "/api/unlocks",
                    {"appid": self.appid, "slug": slug, "unlocked": True},
                )
        if status == 200 and isinstance(payload, dict):
            ach = payload.get("achievement") or {}
            log(f"Synced unlock '{ach.get('title') or slug}' to {self.username or 'the signed-in profile'}.")
            return payload
        detail = payload if isinstance(payload, str) else json.dumps(payload)[:300]
        if isinstance(payload, str) and "<html" in payload.lower():
            detail = "Received the Vercel login page. Check vercel_bypass_token in config.json."
        log(f"Unlock sync failed (HTTP {status}): {detail}")
        return None

    def fetch_achievement(self, slug: str) -> dict | None:
        status, payload, _headers = self.request("GET", f"/api/games/{self.appid}")
        if status != 200 or not isinstance(payload, dict):
            return None
        game = payload.get("game") or {}
        for item in game.get("achievements") or []:
            if item.get("slug") == slug:
                return item
        return None


# --- Steam-style unlock sound ------------------------------------------------

# Steam's desktop client plays steamui\sounds\desktop_toast_default.wav for the
# in-game achievement toast (Steam Client Beta discussion, Oct 2023, and the
# Steam community guide "Custom Steam Achievement Sound"). Big Picture / Deck
# play steamui\sounds\deck_ui_achievement_toast.wav instead, so that is the
# second choice.
STEAM_ACHIEVEMENT_SOUNDS = (
    ("steamui", "sounds", "desktop_toast_default.wav"),
    ("steamui", "sounds", "deck_ui_achievement_toast.wav"),
)


def config_flag(cfg: dict, key: str, default: bool = True) -> bool:
    value = cfg.get(key, default)
    if isinstance(value, str):
        return value.strip().lower() not in ("0", "false", "no", "off", "")
    if value is None:
        return default
    return bool(value)


def steam_registry_paths() -> list[str]:
    """Steam install folders recorded in the Windows registry."""
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:
        return []
    lookups = [
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "InstallPath"),
    ]
    found: list[str] = []
    for hive, subkey, name in lookups:
        for access in (0, getattr(winreg, "KEY_WOW64_32KEY", 0), getattr(winreg, "KEY_WOW64_64KEY", 0)):
            try:
                with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | access) as key:
                    value, _kind = winreg.QueryValueEx(key, name)
            except OSError:
                continue
            if isinstance(value, str) and value.strip():
                found.append(value.strip())
    return found


def steam_install_dirs(registry_paths: list[str] | None = None) -> list[Path]:
    """Candidate Steam folders: registry first, then the usual install paths."""
    raw: list[str] = list(steam_registry_paths() if registry_paths is None else registry_paths)
    for env_name in ("PROGRAMFILES(X86)", "PROGRAMFILES", "PROGRAMW6432"):
        root = os.environ.get(env_name)
        if root:
            raw.append(os.path.join(root, "Steam"))
    raw.extend([r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"])
    dirs: list[Path] = []
    seen: set[str] = set()
    for item in raw:
        cleaned = os.path.expandvars(item.strip().strip('"')).replace("/", os.sep).replace("\\", os.sep)
        if not cleaned:
            continue
        key = os.path.normcase(os.path.normpath(cleaned))
        if key in seen:
            continue
        seen.add(key)
        dirs.append(Path(cleaned))
    return dirs


def find_steam_achievement_sound(
    cfg: dict,
    registry_paths: list[str] | None = None,
    steam_dirs: list[Path] | None = None,
) -> tuple[Path | None, str]:
    """Return (wav path, description). Path is None when no Steam sound exists."""
    override = str(cfg.get("toast_sound_path") or "").strip().strip('"')
    if override:
        custom = Path(os.path.expandvars(os.path.expanduser(override)))
        if not custom.is_absolute():
            custom = APP_DIR / custom
        if custom.is_file():
            return custom, "custom toast_sound_path"
        log(f"toast_sound_path was not found ({custom}); looking for Steam's own sound instead.")
    dirs = steam_dirs if steam_dirs is not None else steam_install_dirs(registry_paths)
    # Prefer the desktop achievement sound across every Steam folder before
    # falling back to the Big Picture / Deck achievement sound.
    for parts in STEAM_ACHIEVEMENT_SOUNDS:
        for folder in dirs:
            candidate = folder.joinpath(*parts)
            try:
                if candidate.is_file():
                    return candidate, "Steam " + "/".join(parts)
            except OSError:
                continue
    return None, "Steam achievement sound not found"


def write_fallback_chime(path: Path) -> Path:
    """Write a short, soft two-tone chime (E6 then B6) as a 16-bit mono WAV."""
    import math
    import wave

    rate = 22050
    frames = bytearray()
    notes = ((1318.51, 0.16), (1975.53, 0.34))
    for freq, seconds in notes:
        count = int(rate * seconds)
        for i in range(count):
            t = i / rate
            attack = min(1.0, t / 0.012)
            decay = math.exp(-t * 7.0)
            tail = min(1.0, (count - i) / (rate * 0.02))
            sample = math.sin(2 * math.pi * freq * t) + 0.25 * math.sin(4 * math.pi * freq * t)
            value = int(max(-1.0, min(1.0, sample / 1.25)) * attack * decay * tail * 0.35 * 32767)
            frames += struct.pack("<h", value)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))
    return path


def fallback_chime_path() -> Path | None:
    import tempfile

    path = Path(tempfile.gettempdir()) / "legacyachievements_unlock_chime.wav"
    try:
        if not path.is_file() or path.stat().st_size < 1000:
            write_fallback_chime(path)
        return path
    except Exception:
        return None


def play_unlock_sound(cfg: dict) -> str:
    """Play the unlock sound without blocking. Returns what was played."""
    if not config_flag(cfg, "toast_sound_enabled", True):
        return "muted"
    if sys.platform != "win32":
        return "skipped (not Windows)"
    try:
        import winsound
    except Exception:
        return "skipped (winsound unavailable)"
    flags = winsound.SND_FILENAME | winsound.SND_ASYNC | getattr(winsound, "SND_NODEFAULT", 0)
    try:
        sound, source = find_steam_achievement_sound(cfg)
    except Exception as exc:
        sound, source = None, f"sound lookup failed: {exc}"
    if sound is not None:
        try:
            winsound.PlaySound(str(sound), flags)
            return f"{source}: {sound}"
        except Exception as exc:
            log(f"Could not play {sound} ({exc}); using the built-in chime.")
    chime = fallback_chime_path()
    if chime is not None:
        try:
            winsound.PlaySound(str(chime), flags)
            return f"built-in chime ({source})"
        except Exception:
            pass
    try:
        winsound.MessageBeep(winsound.MB_OK)
        return "system beep"
    except Exception:
        return "no sound"


# --- Steam-style unlock toast --------------------------------------------------

TOAST_BG = "#1b2838"
TOAST_BORDER = "#2a475e"
TOAST_ICON_BG = "#171d25"
TOAST_ICON_BORDER = "#3d4450"
TOAST_BLUE = "#66c0f4"
TOAST_LABEL = "#8f98a0"
TOAST_DESC = "#c7d5e0"
TOAST_WIDTH = 348
TOAST_HEIGHT = 88
TOAST_MARGIN = 16
TOAST_SLIDE = 36
TOAST_HOLD_MS = 4700

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = -1


def _window_handles(win) -> list[int]:
    user32 = ctypes.windll.user32
    hwnd = int(win.winfo_id())
    handles = [hwnd]
    try:
        parent = int(user32.GetParent(hwnd) or 0)
        if parent and parent not in handles:
            handles.append(parent)
    except Exception:
        pass
    return handles


def make_window_non_activating(win) -> None:
    """Keep the toast from taking focus or appearing in Alt+Tab, and let clicks pass through."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        if ctypes.sizeof(ctypes.c_void_p) == 8 and hasattr(user32, "GetWindowLongPtrW"):
            get_long = user32.GetWindowLongPtrW
            set_long = user32.SetWindowLongPtrW
            get_long.restype = ctypes.c_ssize_t
            get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
            set_long.restype = ctypes.c_ssize_t
            set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        else:
            get_long = user32.GetWindowLongW
            set_long = user32.SetWindowLongW
        for hwnd in _window_handles(win):
            style = int(get_long(hwnd, GWL_EXSTYLE))
            style |= WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_TOPMOST
            set_long(hwnd, GWL_EXSTYLE, style)
            user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
    except Exception:
        pass


def show_window_without_activation(win) -> None:
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        for hwnd in _window_handles(win):
            user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    except Exception:
        pass


def desktop_work_area(win) -> tuple[int, int, int, int]:
    """Usable desktop rectangle (left, top, right, bottom), excluding the taskbar."""
    if sys.platform == "win32":
        try:
            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            rect = RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                if rect.right > rect.left and rect.bottom > rect.top:
                    return rect.left, rect.top, rect.right, rect.bottom
        except Exception:
            pass
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight() - 48


def enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _draw_trophy(canvas, cx: float, cy: float, scale: float = 1.0) -> None:
    """Simple trophy glyph used when no achievement icon is available."""
    def p(x, y):
        return cx + x * scale, cy + y * scale

    gold = "#d9b44a"
    light = "#f2d27a"
    shade = "#a8842c"
    # Handles
    canvas.create_arc(*p(-17, -13), *p(-5, 3), start=60, extent=240, style="arc", outline=gold, width=2)
    canvas.create_arc(*p(5, -13), *p(17, 3), start=-120, extent=240, style="arc", outline=gold, width=2)
    # Cup
    canvas.create_polygon(
        *p(-11, -15), *p(11, -15), *p(9, -2), *p(4, 4), *p(-4, 4), *p(-9, -2),
        fill=gold, outline=shade,
    )
    canvas.create_line(*p(-7, -12), *p(-6, -3), fill=light, width=2)
    # Stem and base
    canvas.create_rectangle(*p(-2, 4), *p(2, 10), fill=gold, outline=shade)
    canvas.create_rectangle(*p(-8, 10), *p(8, 14), fill=gold, outline=shade)
    canvas.create_line(*p(-8, 10), *p(8, 10), fill=light)


# --- Official achievement icons ------------------------------------------------
# icons/<appid>/<slug>.png ships next to this script (64x64 PNG, readable by
# tkinter.PhotoImage with no extra packages). If the site ever returns an
# icon_url / iconUrl, a PNG from it is cached under icons/cache/.

ICON_ROOT = APP_DIR / "icons"
ICON_TILE_INNER = 58  # inside the toast's 62x62 tile, leaving the 1px border


def _safe_slug(slug: str) -> str:
    slug = str(slug or "").strip().lower()
    return slug if slug and all(c.isalnum() or c in "-_" for c in slug) else ""


def _is_png(data: bytes) -> bool:
    return data[:8] == b"\x89PNG\r\n\x1a\n"


def _cache_remote_icon(slug: str, meta: dict | None, appid: int) -> Path | None:
    if not isinstance(meta, dict):
        return None
    url = ""
    for key in ("iconUrl", "icon_url", "iconURL"):
        value = meta.get(key)
        if isinstance(value, str) and value.strip().lower().startswith("https://"):
            url = value.strip()
            break
    if not url:
        return None
    cache_dir = ICON_ROOT / "cache"
    cached = cache_dir / f"{appid}-{slug}.png"
    if cached.is_file() and _is_png(cached.read_bytes()[:8]):
        return cached
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "LegacyAchievementsWatcher/1.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = resp.read(2_000_000)
    except Exception as exc:
        log(f"Could not download the icon for '{slug}' ({exc}).")
        return None
    if not _is_png(data):
        # tkinter.PhotoImage only reads PNG/GIF, so skip JPEG/WebP icons.
        return None
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(data)
    except OSError:
        return None
    return cached


def resolve_achievement_icon(slug: str, meta: dict | None = None, appid: int = APPID) -> str:
    """Return a PNG path for the toast icon, or '' to use the drawn trophy."""
    safe = _safe_slug(slug)
    if not safe:
        return ""
    local = ICON_ROOT / str(appid) / f"{safe}.png"
    try:
        if local.is_file() and _is_png(local.read_bytes()[:8]):
            return str(local)
    except OSError:
        pass
    remote = _cache_remote_icon(safe, meta, appid)
    return str(remote) if remote else ""


def _fit_photo(tk, root, image, target: int):
    """Downscale a PhotoImage to about target px using only Tk (no Pillow)."""
    w, h = image.width(), image.height()
    scale = max(w, h) / float(target)
    out_w, out_h = max(1, round(w / scale)), max(1, round(h / scale))
    out = tk.PhotoImage(master=root, width=out_w, height=out_h)
    # Copy rows/columns in blocks through Tk's own copy, which is fast enough for 64px icons.
    for oy in range(out_h):
        sy = min(h - 1, int(oy * scale))
        for ox in range(out_w):
            sx = min(w - 1, int(ox * scale))
            out.tk.call(out, "copy", image, "-from", sx, sy, sx + 1, sy + 1, "-to", ox, oy)
    return out


class ToastQueue:
    def __init__(self, enabled: bool, cfg: dict | None = None):
        self.enabled = enabled
        self.cfg = cfg or {}
        self.items: list[tuple[str, str, str]] = []
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.sound_logged = False

    def show(self, title: str, description: str, icon_path: str = "") -> None:
        log(f"TOAST: Achievement unlocked — {title}")
        if description:
            log(f"       {description}")
        if not self.enabled:
            return
        with self.lock:
            self.items.append((title, description, icon_path))
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def wait(self, timeout: float = 8.0) -> None:
        """Block until queued toasts have been shown, or until timeout."""
        if self.thread is None:
            return
        deadline = time.time() + timeout
        # Give the UI thread a moment to pick the items up.
        time.sleep(0.3)
        while time.time() < deadline:
            with self.lock:
                pending = len(self.items)
            if pending == 0 and not getattr(self, "showing", False):
                # Allow the exit animation to finish.
                time.sleep(0.2)
                with self.lock:
                    if not self.items and not getattr(self, "showing", False):
                        return
            time.sleep(0.1)

    def _run(self) -> None:
        try:
            import tkinter as tk
        except Exception:
            log("tkinter is not available, so the popup was printed in the console only.")
            with self.lock:
                self.items.clear()
            return
        enable_dpi_awareness()
        try:
            root = tk.Tk()
        except Exception as exc:
            log(f"Could not open the popup window ({exc}); unlocks are printed in the console only.")
            return
        root.withdraw()
        self.showing = False

        def pump():
            if not self.showing:
                item = None
                with self.lock:
                    if self.items:
                        item = self.items.pop(0)
                if item is not None:
                    self.showing = True
                    try:
                        self._popup(root, *item)
                    except Exception as exc:
                        self.showing = False
                        log(f"Popup failed: {exc}")
            root.after(80, pump)

        root.after(30, pump)
        # Keep the toast UI alive while the process runs. Daemon thread exits with the process.
        root.mainloop()

    def _play_sound(self) -> None:
        try:
            played = play_unlock_sound(self.cfg)
        except Exception as exc:
            played = f"sound failed: {exc}"
        if not self.sound_logged:
            self.sound_logged = True
            log(f"Unlock sound: {played}")

    def _load_icon(self, root, icon_path: str):
        if not icon_path:
            return None
        try:
            import tkinter as tk

            path = Path(icon_path)
            if not path.is_file() or path.suffix.lower() not in (".png", ".gif", ".ppm", ".pgm"):
                return None
            image = tk.PhotoImage(master=root, file=str(path))
            # Shrink big icons by whole steps, then enlarge small ones by whole
            # steps while they still fit, so the icon fills the 62x62 tile.
            while max(image.width(), image.height()) >= ICON_TILE_INNER * 2:
                image = image.subsample(2, 2)
            while max(image.width(), image.height()) * 2 <= ICON_TILE_INNER:
                image = image.zoom(2, 2)
            if max(image.width(), image.height()) > ICON_TILE_INNER:
                # e.g. 64x64: drop every 11th row/column to land near 58x58.
                image = _fit_photo(tk, root, image, ICON_TILE_INNER)
            return image
        except Exception:
            return None

    def _popup(self, root, title: str, description: str, icon_path: str = "") -> None:
        import tkinter as tk

        win = tk.Toplevel(root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-disabled", True)
        except tk.TclError:
            pass
        alpha_ok = True
        try:
            win.attributes("-alpha", 0.0)
        except tk.TclError:
            alpha_ok = False

        width, height = TOAST_WIDTH, TOAST_HEIGHT
        left, top, right, bottom = desktop_work_area(win)
        x = right - width - TOAST_MARGIN
        y_final = bottom - height - TOAST_MARGIN
        y_start = min(bottom - height, y_final + TOAST_SLIDE)
        win.geometry(f"{width}x{height}+{x}+{y_start}")
        win.configure(bg=TOAST_BORDER)

        card = tk.Frame(win, bg=TOAST_BG)
        card.place(x=1, y=1, width=width - 2, height=height - 2)

        icon = tk.Canvas(card, width=62, height=62, bg=TOAST_BG, highlightthickness=0)
        icon.place(x=11, y=12)
        icon.create_rectangle(1, 1, 61, 61, fill=TOAST_ICON_BG, outline=TOAST_ICON_BORDER, width=1)
        self._icon_image = self._load_icon(root, icon_path)
        if self._icon_image is not None:
            icon.create_image(31, 31, image=self._icon_image)
        else:
            _draw_trophy(icon, 31, 31, 1.15)

        text_x = 86
        wrap = width - text_x - 14
        label = tk.Label(
            card, text="ACHIEVEMENT UNLOCKED", fg=TOAST_BLUE, bg=TOAST_BG,
            font=("Segoe UI", 8, "bold"), anchor="w",
        )
        name = tk.Label(
            card, text=title, fg="#ffffff", bg=TOAST_BG,
            font=("Segoe UI", 12, "bold"), anchor="w", justify="left", wraplength=wrap,
        )
        desc = tk.Label(
            card, text=description, fg=TOAST_DESC, bg=TOAST_BG,
            font=("Segoe UI", 9), anchor="w", justify="left", wraplength=wrap,
        )
        # Stack the lines and vertically center them in the card.
        card.update_idletasks()
        lines = [label, name] + ([desc] if description else [])
        total = sum(w.winfo_reqheight() for w in lines) + 1
        y = max(4, (height - 2 - total) // 2)
        for widget in lines:
            widget.place(x=text_x, y=y, width=wrap)
            y += widget.winfo_reqheight() + (1 if widget is label else 0)

        make_window_non_activating(win)
        win.deiconify()
        show_window_without_activation(win)
        make_window_non_activating(win)

        self._play_sound()

        def ease_out(t: float) -> float:
            return 1 - (1 - t) ** 3

        def ease_in(t: float) -> float:
            return t * t

        def place(yy: float, alpha: float) -> None:
            try:
                win.geometry(f"{width}x{height}+{x}+{int(round(yy))}")
                if alpha_ok:
                    win.attributes("-alpha", max(0.0, min(1.0, alpha)))
            except tk.TclError:
                pass

        def animate(duration_ms, step, done, steps=18):
            state = {"i": 0}

            def tick():
                state["i"] += 1
                t = min(1.0, state["i"] / steps)
                try:
                    if not win.winfo_exists():
                        return
                except tk.TclError:
                    return
                step(t)
                if t >= 1.0:
                    done()
                else:
                    win.after(max(10, duration_ms // steps), tick)

            tick()

        def finish():
            try:
                win.destroy()
            except tk.TclError:
                pass
            self.showing = False

        def exit_anim():
            animate(
                380,
                lambda t: place(y_final + TOAST_SLIDE * ease_in(t), 1.0 - t),
                finish,
            )

        def hold():
            win.after(TOAST_HOLD_MS, exit_anim)

        animate(
            320,
            lambda t: place(y_start + (y_final - y_start) * ease_out(t), ease_out(t)),
            hold,
        )


# --- Save block parser -------------------------------------------------------

def save_checksum(block: bytes) -> int:
    total = SAVE_CHECKSUM_SEED
    for i in range(len(block) // 4):
        total = (total + struct.unpack_from("<I", block, i * 4)[0]) & 0xFFFFFFFF
    return total


def parse_save_block(data: bytes) -> dict | None:
    """Parse a LEGO Batman save block (file bytes or in-memory copy)."""
    if len(data) < SAVE_BLOCK_SIZE:
        return None
    block = data[:SAVE_BLOCK_SIZE]
    checksum_ok = None
    if len(data) >= SAVE_BLOCK_SIZE + 4:
        stored = struct.unpack_from("<I", data, SAVE_BLOCK_SIZE)[0]
        checksum_ok = stored == save_checksum(block)

    levels = {}
    for name, area in LEVEL_AREAS.items():
        base = SAVE_AREA_BASE + area * SAVE_AREA_STRIDE
        e = block[base:base + SAVE_AREA_STRIDE]
        levels[name] = {
            "story": e[AREA_STORY_COMPLETE] != 0,
            "freeplay": e[AREA_FREEPLAY_COMPLETE] != 0,
            "true_hero": e[AREA_TRUE_HERO_STORY] != 0 or e[AREA_TRUE_HERO_FREEPLAY] != 0,
            "minikits": e[AREA_MINIKIT_COUNT],
            "red_brick": bool(e[AREA_FLAGS] & 1),
        }

    hostage_bits = int.from_bytes(block[SAVE_HOSTAGES:SAVE_HOSTAGES + 4], "little")
    hostages = sum(1 for i in range(HOSTAGE_TOTAL) if hostage_bits & (1 << i))
    suits = struct.unpack_from("<I", block, SAVE_SUITS)[0]
    chars = block[SAVE_CHARACTERS:SAVE_CHARACTERS + 0x130]

    def collected(cid: int) -> bool:
        idx = SAVE_CHARACTERS + cid
        return idx < len(block) and bool(block[idx] & 1)

    extras_bits = int.from_bytes(block[SAVE_EXTRAS:SAVE_EXTRAS + 8], "little")
    suit_upgrades = bin(extras_bits & SUIT_UPGRADE_MASK).count("1")
    heroes = [name for cid, name in HERO_CHARACTERS.items() if collected(cid)]
    villains = [name for cid, name in VILLAIN_CHARACTERS.items() if collected(cid)]
    vehicles = [name for cid, name in VEHICLE_CHARACTERS.items() if collected(cid)]
    return {
        "checksum_ok": checksum_ok,
        "levels": levels,
        "studs": struct.unpack_from("<I", block, SAVE_STUDS)[0],
        "complete_100": bool(block[SAVE_COMPLETION_FLAGS] & 1),
        "hostages": hostages,
        "suits": suits,
        "suits_collected": bin(suits & SUIT_ALL_MASK).count("1"),
        "extras_bits": extras_bits,
        "suit_upgrades": suit_upgrades,
        "characters_collected": sum(1 for b in chars if b & 1),
        "heroes": heroes,
        "villains": villains,
        "vehicles": vehicles,
    }


def level_done(info: dict) -> bool:
    return bool(info["story"] or info["freeplay"])


def save_unlocks(parsed: dict) -> list[tuple[str, str]]:
    """Achievements whose documented save condition is met."""
    out: list[tuple[str, str]] = []
    lv = parsed["levels"]
    for final, slug in EPISODE_FINAL_LEVELS.items():
        if level_done(lv[final]):
            out.append((slug, f"{final} completed in save"))
    if parsed["hostages"] >= HOSTAGE_TOTAL:
        out.append(("vigilante", "25 civilians rescued"))
    if all(v["minikits"] >= 10 for v in lv.values()):
        out.append(("memorabilia", "10/10 minikits on all 30 levels"))
    if all(v["true_hero"] for v in lv.values()):
        out.append(("be-a-hero", "Super Hero on every level"))
    if (parsed["suits"] & SUIT_ALL_MASK) == SUIT_ALL_MASK:
        out.append(("nice-outfit", "all 10 suits collected"))
    if parsed["suit_upgrades"] >= SUIT_UPGRADE_COUNT:
        out.append(("dressed-to-impress", f"all {SUIT_UPGRADE_COUNT} suit upgrades unlocked"))
    if parsed["studs"] >= STUD_MAX:
        out.append(("the-richest-man-in-gotham", f"studs = {parsed['studs']}"))
    if parsed["complete_100"]:
        out.append(("the-city-is-safe-for-now", "100% completion flag set"))
    if level_done(lv[KILLER_MOTH_LEVEL]):
        out.append(("kill-a-moth", f"{KILLER_MOTH_LEVEL} (In the Dark Night, Killer Moth) completed in save"))
    if len(parsed["heroes"]) == len(HERO_CHARACTERS):
        out.append(("justice-league", "every hero character collected"))
    if len(parsed["villains"]) == len(VILLAIN_CHARACTERS):
        out.append(("league-of-assassins", "every villain character collected"))
    if len(parsed["vehicles"]) == len(VEHICLE_CHARACTERS):
        out.append(("its-the-car-right", f"all {len(VEHICLE_CHARACTERS)} vehicles unlocked"))
    return out


def format_save(parsed: dict) -> str:
    lv = parsed["levels"]
    done = sum(1 for v in lv.values() if level_done(v))
    kits = sum(min(v["minikits"], 10) for v in lv.values())
    bricks = sum(1 for v in lv.values() if v["red_brick"])
    true_hero = sum(1 for v in lv.values() if v["true_hero"])
    episodes = " ".join(
        f"{final}={'done' if level_done(lv[final]) else '-'}" for final in EPISODE_FINAL_LEVELS
    )
    chk = {True: "ok", False: "MISMATCH", None: "n/a"}[parsed["checksum_ok"]]
    return (
        f"studs={parsed['studs']} levels_done={done}/30 minikits={kits}/300 "
        f"red_bricks={bricks}/30 true_hero={true_hero}/30 hostages={parsed['hostages']}/25 "
        f"suits={parsed['suits_collected']}/10 suit_upgrades={parsed['suit_upgrades']}/{SUIT_UPGRADE_COUNT} "
        f"heroes={len(parsed['heroes'])}/{len(HERO_CHARACTERS)} "
        f"villains={len(parsed['villains'])}/{len(VILLAIN_CHARACTERS)} "
        f"vehicles={len(parsed['vehicles'])}/{len(VEHICLE_CHARACTERS)} "
        f"100%={'yes' if parsed['complete_100'] else 'no'} checksum={chk} | episode finals: {episodes}"
    )


# --- Windows process memory -------------------------------------------------

TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_char * 260),
    ]


class MODULEENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD),
        ("modBaseAddr", ctypes.POINTER(ctypes.c_byte)),
        ("modBaseSize", wintypes.DWORD),
        ("hModule", wintypes.HMODULE),
        ("szModule", ctypes.c_char * 256),
        ("szExePath", ctypes.c_char * 260),
    ]


class MemoryReader:
    def __init__(self):
        self.handle = None
        self.pid = None
        self.module_base = None
        self.image_base = None
        self.name = None

    def close(self) -> None:
        if self.handle:
            ctypes.windll.kernel32.CloseHandle(self.handle)
        self.handle = None
        self.pid = None

    def attach(self) -> bool:
        if sys.platform != "win32":
            return False
        pid, name = find_game_process()
        if not pid:
            self.close()
            return False
        if self.pid == pid and self.handle:
            return True
        self.close()
        access = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION | PROCESS_QUERY_LIMITED_INFORMATION
        handle = ctypes.windll.kernel32.OpenProcess(access, False, pid)
        if not handle:
            log(f"Found {name} (pid {pid}) but OpenProcess failed. Try running the watcher as the same user as the game.")
            return False
        self.handle = handle
        self.pid = pid
        self.name = name
        self.module_base = module_base(pid, name)
        self.image_base = self._preferred_base()
        base_txt = f"0x{self.module_base:X}" if self.module_base else "unknown"
        pref_txt = f"0x{self.image_base:X}" if self.image_base else "unknown"
        log(f"Attached to {name} pid {pid}. Module base {base_txt}, preferred image base {pref_txt}.")
        return True

    def _preferred_base(self) -> int | None:
        if not self.module_base:
            return 0x400000
        header = self.read_raw(self.module_base, 0x100)
        if not header or len(header) < 0x40 or header[:2] != b"MZ":
            return 0x400000
        e_lfanew = struct.unpack_from("<I", header, 0x3C)[0]
        pe = self.read_raw(self.module_base + e_lfanew, 0x80)
        if not pe or pe[:4] != b"PE\0\0":
            return 0x400000
        magic = struct.unpack_from("<H", pe, 24)[0]
        if magic == 0x10B:
            return struct.unpack_from("<I", pe, 24 + 28)[0]
        if magic == 0x20B:
            return struct.unpack_from("<Q", pe, 24 + 24)[0]
        return 0x400000

    def resolve(self, rva: int) -> int | None:
        if self.module_base:
            return self.module_base + rva
        return (self.image_base or 0x400000) + rva

    def read_raw(self, address: int, size: int) -> bytes | None:
        if not self.handle:
            return None
        buf = (ctypes.c_char * size)()
        read = ctypes.c_size_t(0)
        ok = ctypes.windll.kernel32.ReadProcessMemory(
            self.handle,
            ctypes.c_void_p(address),
            buf,
            size,
            ctypes.byref(read),
        )
        if not ok or read.value != size:
            return None
        return bytes(buf)

    def read_value(self, absolute: int, kind: str):
        address = self.resolve(absolute)
        if address is None:
            return None
        size = {"bool": 1, "int": 4, "ulong": 8}[kind]
        raw = self.read_raw(address, size)
        if raw is None:
            return None
        if kind == "bool":
            return raw[0]
        if kind == "int":
            return struct.unpack("<i", raw)[0]
        return struct.unpack("<Q", raw)[0]

    def snapshot(self, shift: int = 0) -> dict:
        values = {}
        for key, (addr, kind) in ASL.items():
            values[key] = self.read_value(addr + shift, kind)
        return values

    def read_save_block(self, shift: int) -> bytes | None:
        ptr_addr = self.resolve(SAVE_BLOCK_PTR_RVA[shift])
        if ptr_addr is None:
            return None
        raw = self.read_raw(ptr_addr, 4)
        if not raw:
            return None
        ptr = struct.unpack("<I", raw)[0]
        if ptr < 0x10000:
            return None
        return self.read_raw(ptr, SAVE_BLOCK_SIZE)

    def read_death_counter(self, shift: int) -> int | None:
        addr = self.resolve(DEATH_COUNTER_RVA[shift])
        raw = self.read_raw(addr, 4) if addr is not None else None
        return struct.unpack("<i", raw)[0] if raw else None

    def read_player_active(self, shift: int, player: int) -> bool | None:
        base = self.resolve(PLAYER_PTRS_RVA[shift])
        raw = self.read_raw(base + 4 * player, 4) if base is not None else None
        if not raw:
            return None
        ptr = struct.unpack("<I", raw)[0]
        if ptr == 0:
            return False
        if ptr < 0x10000:
            return None
        flags = self.read_raw(ptr + PLAYER_ACTIVE_FLAGS_OFFSET, 4)
        if not flags:
            return None
        return bool(struct.unpack("<I", flags)[0] & PLAYER_ACTIVE_BIT)


def find_game_process() -> tuple[int | None, str | None]:
    if sys.platform != "win32":
        return None, None
    kernel32 = ctypes.windll.kernel32
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE or snap == -1:
        return None, None
    entry = PROCESSENTRY32()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
    found = (None, None)
    try:
        if not kernel32.Process32First(snap, ctypes.byref(entry)):
            return None, None
        while True:
            name = entry.szExeFile.decode("mbcs", errors="replace")
            if name.lower() in PROCESS_NAMES:
                found = (int(entry.th32ProcessID), name)
                break
            if not kernel32.Process32Next(snap, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snap)
    return found


def module_base(pid: int, exe_name: str) -> int | None:
    kernel32 = ctypes.windll.kernel32
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if snap == INVALID_HANDLE_VALUE or snap == -1:
        return None
    entry = MODULEENTRY32()
    entry.dwSize = ctypes.sizeof(MODULEENTRY32)
    base = None
    try:
        if not kernel32.Module32First(snap, ctypes.byref(entry)):
            return None
        while True:
            name = entry.szModule.decode("mbcs", errors="replace")
            addr = ctypes.cast(entry.modBaseAddr, ctypes.c_void_p).value
            if name.lower() == exe_name.lower() or base is None:
                base = addr
                if name.lower() == exe_name.lower():
                    break
            if not kernel32.Module32Next(snap, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snap)
    return base


def format_values(values: dict) -> str:
    parts = []
    for key in ("room_id", "status", "ui_element_change", "menu", "cutscene", "newgame", "loading", "hardload"):
        val = values.get(key)
        parts.append(f"{key}={val}")
    room = values.get("room_id")
    if isinstance(room, int) and room in STATUS_ROOM_IDS:
        parts.append("room_is_status_screen=yes")
        if room in STATUS_ROOM_LEVELS:
            parts.append(f"status_level={STATUS_ROOM_LEVELS[room]}")
    return " ".join(parts)


# --- Steam library export (Millennium plugin) ---------------------------------
# The LegacyAchievements Millennium plugin reads
#   Windows: %LOCALAPPDATA%\LegacyAchievements\library\21000.json
#   Linux:   $XDG_DATA_HOME/LegacyAchievements/library/21000.json
# and shows those achievements in Steam's Library page. The file uses the
# "legacyachievements-library-v1" schema (same as the plugin's bundled
# data/21000.json). Icons are loaded by the plugin from its own
# data/icons/21000/<slug>.png and locked/<slug>.png.

STEAM_LIBRARY_FORMAT = "legacyachievements-library-v1"
STEAM_LIBRARY_GAME = "LEGO Batman: The Videogame"

# Categories as stored on the site (Turso achievements.category).
ACHIEVEMENT_CATEGORIES: dict[str, str] = {
    "hero": "Progression", "super-hero": "Progression", "crusader": "Progression",
    "villain": "Progression", "super-villain": "Progression", "crime-lord": "Progression",
    "sidekick": "Challenge", "memorabilia": "Collection", "league-of-assassins": "Collection",
    "justice-league": "Collection", "its-the-car-right": "Collection", "unbreakable": "Challenge",
    "the-city-is-safe-for-now": "Mastery", "vigilante": "Challenge", "be-a-hero": "Challenge",
    "nice-outfit": "Collection", "dressed-to-impress": "Collection", "the-richest-man-in-gotham": "Challenge",
    "kill-a-moth": "Progression",
}



# 40 live achievements (1,000 points); original 19 retain their existing fallback.
LEGACY_ACHIEVEMENT_SLUGS = frozenset(ACHIEVEMENT_CATALOG)
_LIVE_CATALOG = [
    ('hero', 'Hero', 'Complete the first episode - Hero.', 35, 'Progression'),
    ('super-hero', 'Super Hero', 'Complete the second episode - Hero.', 35, 'Progression'),
    ('crusader', 'Crusader', 'Complete the third episode - Hero.', 35, 'Progression'),
    ('villain', 'Villain', 'Complete the first episode - Villain.', 35, 'Progression'),
    ('super-villain', 'Super-villain', 'Complete the second episode - Villain.', 35, 'Progression'),
    ('crime-lord', 'Crime Lord', 'Complete the third episode - Villain.', 35, 'Progression'),
    ('sidekick', 'Sidekick', 'Complete a level in co-op.', 20, 'Challenge'),
    ('memorabilia', 'Memorabilia', 'Collect all Memorabilia.', 50, 'Collection'),
    ('league-of-assassins', 'League of Assassins', 'Unlock all the Villain characters.', 40, 'Collection'),
    ('justice-league', 'Justice League', 'Unlock all the Hero characters.', 40, 'Collection'),
    ('its-the-car-right', "It's the car, right?", 'Unlock all Vehicles (Hero/Villain).', 40, 'Collection'),
    ('unbreakable', 'Unbreakable', 'Finish a level without dying (Character) with no extras.', 40, 'Challenge'),
    ('the-city-is-safe-for-now', 'The city is safe... for now', '100% game completion.', 75, 'Mastery'),
    ('vigilante', 'Vigilante', 'Rescue 25 civilians.', 35, 'Challenge'),
    ('be-a-hero', 'Be a Hero', 'Super Hero on every level.', 55, 'Challenge'),
    ('nice-outfit', 'Nice Outfit!', 'Collect all suits.', 30, 'Collection'),
    ('dressed-to-impress', 'Dressed to Impress', 'Get all suit upgrades.', 30, 'Collection'),
    ('the-richest-man-in-gotham', 'The Richest Man in Gotham', 'Max out the stud counter.', 55, 'Challenge'),
    ('kill-a-moth', 'Kill-a moth', 'Defeat Killer Moth.', 30, 'Progression'),
    ('1007-mountain-drive', '1007 Mountain Drive', 'Complete Wayne Manor bonus level.', 20, 'Progression'),
    ('super-builder', 'Super Builder', 'Build 50 LEGO build-its.', 15, 'Challenge'),
    ('the-most-dangerous-man-on-earth', 'The Most Dangerous Man on Earth', 'Defeat Joker, Two-Face, Riddler and Catwoman as Batman.', 15, 'Challenge'),
    ('heads-i-win-tails-you-lose', 'Heads I win, tails you lose', 'Defeat 10 goons and 10 police officers with Two-Face in a level.', 15, 'Challenge'),
    ('who-needs-curiosity', 'Who needs curiosity?', 'Defeat Catwoman 9 times.', 15, 'Challenge'),
    ('shot-to-the-goon', 'Shot to the Goon', 'Defeat 8 goons in 8 seconds.', 15, 'Challenge'),
    ('atomic-backbreaker', 'Atomic Backbreaker', 'As Bane do the Backbreaker on Batman.', 15, 'Challenge'),
    ('oh-i-got-a-live-one-here', 'Oh, I got a live one here!', "Shock 30 people with Joker's hand buzzer.", 5, 'Challenge'),
    ('smash-gordon', 'Smash Gordon', "Defeat Commissioner Gordon with Harley Quinn's hammer.", 15, 'Challenge'),
    ('start-of-something-wonderful', 'Start of something wonderful', 'Shock the Joker with the Joker.', 10, 'Challenge'),
    ('boy-wonder', 'Boy Wonder', 'Perform 20 backflips in a row with Robin.', 5, 'Challenge'),
    ('thanks-a-million', 'Thanks a million', 'Complete Arkham Bonus level.', 20, 'Progression'),
    ('is-it-a-bird-is-it-a-plane', 'Is it a bird? Is it a plane?', 'Glide for 9 seconds.', 5, 'Challenge'),
    ('gentlemen-start-your-screaming', 'Gentlemen, start your screaming', 'Knock 5 people into the ground with a vehicle at once.', 10, 'Challenge'),
    ('the-destroyer-of-worlds', 'The Destroyer of Worlds', 'Destroy 12 objects at once with Bat Bombs.', 10, 'Challenge'),
    ('there-and-back', 'There and back', 'Destroy 10 objects in one Batarang throw.', 5, 'Challenge'),
    ('kiss-from-a-rose', 'Kiss from a Rose', 'Eat 15 enemies with the Venus ride on.', 10, 'Challenge'),
    ('ice-to-see-you', 'Ice to see you', 'Freeze 50 enemies with Mr. Freeze.', 10, 'Challenge'),
    ('say-hello-to-my-little-friends', 'Say hello to my little friends', 'Destroy 20 policemen with penguin bombers.', 10, 'Challenge'),
    ('down-the-rabbit-hole', 'Down the rabbit hole', "Use Mad Hatter's mind control to walk 5 enemies to their deaths.", 15, 'Challenge'),
    ('eat-floor-high-fiber', 'Eat floor... High fiber', 'Slam 20 goons into the floor with Batman.', 10, 'Challenge'),
]
for _slug, _title, _description, _points, _category in _LIVE_CATALOG:
    _meta = ACHIEVEMENT_CATALOG.setdefault(_slug, {"wired": True, "trigger": "live bridge"})
    _meta.update(title=_title, description=_description, points=_points)
ACHIEVEMENT_CATEGORIES.update({_entry[0]: _entry[4] for _entry in _LIVE_CATALOG})
del _LIVE_CATALOG

def _to_unix_seconds(value) -> int:
    """Accept seconds, milliseconds, or ISO-8601; return Unix seconds (0 = unknown)."""
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float)):
        n = float(value)
    elif isinstance(value, str):
        text = value.strip()
        try:
            n = float(text)
        except ValueError:
            m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})", text)
            if not m:
                return 0
            import calendar
            import datetime as _dt
            try:
                dt = _dt.datetime(*(int(g) for g in m.groups()), tzinfo=_dt.timezone.utc)
            except ValueError:
                return 0
            n = float(calendar.timegm(dt.timetuple()))
    else:
        return 0
    if n <= 0 or n != n:
        return 0
    if n > 1e11:
        n = n / 1000.0
    return int(n)


def steam_library_dir(cfg: dict | None = None) -> Path | None:
    """Folder the Millennium plugin reads. None means export is disabled."""
    cfg = cfg or {}
    override = str(cfg.get("steam_library_dir") or os.environ.get("LEGACYACHIEVEMENTS_LIBRARY_DIR") or "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser()
    if cfg.get("steam_library_export") is False:
        return None
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "LegacyAchievements" / "library"
    if sys.platform == "win32":
        return None
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "library"


def steam_library_path(cfg: dict | None = None, appid: int = APPID) -> Path | None:
    folder = steam_library_dir(cfg)
    return None if folder is None else folder / f"{int(appid)}.json"


def _read_json_file(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _unlocked_from_library_doc(doc) -> dict[str, int]:
    """Unlocked slug -> unlocked_at (seconds) from a library JSON document."""
    out: dict[str, int] = {}
    if isinstance(doc, list):
        raw, top = doc, None
    elif isinstance(doc, dict):
        raw, top = doc.get("achievements", doc if all(isinstance(v, dict) for v in doc.values()) else []), doc.get("unlocked")
    else:
        return out
    entries: list[tuple[str | None, dict]] = []
    if isinstance(raw, list):
        entries = [(None, it) for it in raw if isinstance(it, dict)]
    elif isinstance(raw, dict):
        entries = [(str(k), it) for k, it in raw.items() if isinstance(it, dict)]
    top_set: dict[str, int] = {}
    if isinstance(top, list):
        for s in top:
            top_set[str(s)] = 0
    elif isinstance(top, dict):
        for k, v in top.items():
            if v:
                top_set[str(k)] = _to_unix_seconds(v)
    for key, it in entries:
        slug = str(it.get("slug") or it.get("id") or it.get("api_name") or key or "")
        if not slug:
            continue
        flag = it.get("unlocked", it.get("achieved", it.get("bAchieved")))
        if flag in (True, 1, "1", "true") or slug in top_set:
            when = _to_unix_seconds(it.get("unlocked_at", it.get("unlockedAt", it.get("unlock_time"))))
            out[slug] = when or top_set.get(slug, 0)
    return out


def _title_to_slug() -> dict[str, str]:
    return {str(v.get("title") or "").strip().casefold(): s for s, v in ACHIEVEMENT_CATALOG.items()}


def _unlocks_from_profile_page(page: str) -> dict[str, int]:
    """Parse the 'Recent unlocks' list on /u/<username> into slug -> unlocked_at seconds.

    The rendered HTML rows carry the title and game; the React payload that follows
    carries the same rows keyed "<achievement id>-<unlocked_at ms>", in the same order.
    """
    titles = _title_to_slug()
    rows: list[str | None] = []
    pattern = re.compile(
        r'<article class="achievement-row">.*?<h3>(.*?)</h3><p>(.*?)</p>', re.S)
    for m in pattern.finditer(page):
        title = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip().casefold()
        detail = html.unescape(re.sub(r"<!--.*?-->", "", m.group(2), flags=re.S))
        detail = re.sub(r"<[^>]+>", "", detail)
        game_name = detail.split("\u00b7")[0].strip()
        if game_name and game_name != STEAM_LIBRARY_GAME:
            rows.append(None)
            continue
        rows.append(titles.get(title))
    stamps = [_to_unix_seconds(ts) for ts in re.findall(
        r'article.{0,8}?\d+-(\d{13}).{0,40}?achievement-row', page)]
    out: dict[str, int] = {}
    for i, slug in enumerate(rows):
        if not slug:
            continue
        when = stamps[i] if len(stamps) == len(rows) else 0
        if slug not in out or (when and not out[slug]):
            out[slug] = when
    return out


class SteamLibraryExport:
    """Keeps <library dir>/21000.json in sync with the player's unlocks."""

    def __init__(self, cfg: dict, client: "SiteClient | None" = None):
        self.cfg = cfg
        self.client = client
        self.appid = int(cfg.get("appid") or APPID)
        self.path = steam_library_path(cfg, self.appid)
        self.unlocked: dict[str, int] = {}
        self.enabled = self.path is not None and config_flag(cfg, "steam_library_export", True)
        self._last_written: str | None = None
        # slug -> {"global_pct": float, "unlock_count": int | None}; site rarity.
        self.rarity: dict[str, dict] = {}
        self.rarity_from_site = False

    @property
    def state_path(self) -> Path | None:
        return None if self.path is None else self.path.with_name(f"{self.appid}.watcher-state.json")

    def _merge(self, found: dict[str, int]) -> None:
        for slug, when in found.items():
            if slug not in ACHIEVEMENT_CATALOG:
                continue
            old = self.unlocked.get(slug)
            if old is None or (not old and when):
                self.unlocked[slug] = int(when or 0)

    def load_local(self) -> None:
        # Existing library file (for example one written earlier, or edited by hand).
        if self.path is not None and self.path.is_file():
            doc = _read_json_file(self.path)
            self._merge(_unlocked_from_library_doc(doc))
            if not self.rarity:
                self._load_previous_rarity(doc)
        # Watcher's own record of unlocks it has seen.
        sp = self.state_path
        if sp is not None and sp.is_file():
            doc = _read_json_file(sp)
            if isinstance(doc, dict) and isinstance(doc.get("unlocked"), dict):
                self._merge({str(k): _to_unix_seconds(v) for k, v in doc["unlocked"].items()})

    def fetch_site(self) -> dict[str, int]:
        """Unlocked achievements for the configured profile, from the site."""
        found: dict[str, int] = {}
        client = self.client
        if client is None:
            return found
        # 1. Signed-in game API, if this deployment exposes per-achievement unlock flags.
        try:
            if client.api_token or client.password:
                if not client.api_token and not client.cookie:
                    client.login()
            status, payload, _ = client.request("GET", f"/api/games/{self.appid}")
            if status == 200 and isinstance(payload, dict):
                game = payload.get("game") or payload
                for item in game.get("achievements") or []:
                    if isinstance(item, dict) and item.get("slug"):
                        flag = item.get("unlocked", item.get("achieved"))
                        if flag in (True, 1, "1", "true") or item.get("unlockedAt") or item.get("unlocked_at"):
                            found[str(item["slug"])] = _to_unix_seconds(item.get("unlocked_at", item.get("unlockedAt")))
                for slug in game.get("unlockedSlugs") or []:
                    found.setdefault(str(slug), 0)
        except Exception as exc:  # network errors must never stop the watcher
            log(f"Steam export: site game API not available ({exc}).")
        # 2. Public profile page lists the profile's recent unlocks (title + time).
        username = str(self.cfg.get("username") or "").strip()
        if username:
            try:
                status, page, _ = client.request("GET", "/u/" + urllib.parse.quote(username))
                if status == 200 and isinstance(page, str):
                    found_profile = _unlocks_from_profile_page(page)
                    for slug, when in found_profile.items():
                        if slug not in found or (when and not found[slug]):
                            found[slug] = when
            except Exception as exc:
                log(f"Steam export: could not read the public profile ({exc}).")
        return found

    def _load_previous_rarity(self, doc) -> None:
        if not isinstance(doc, dict):
            return
        raw = doc.get("achievements")
        if not isinstance(raw, list):
            return
        for it in raw:
            if not isinstance(it, dict):
                continue
            slug = str(it.get("slug") or "")
            pct = it.get("global_pct", it.get("unlockPercent"))
            if slug in ACHIEVEMENT_CATALOG and isinstance(pct, (int, float)) and not isinstance(pct, bool):
                count = it.get("unlockCount")
                self.rarity[slug] = {
                    "global_pct": float(pct),
                    "unlock_count": int(count) if isinstance(count, (int, float)) and not isinstance(count, bool) else None,
                }

    def site_base_configured(self) -> bool:
        base = str(self.cfg.get("api_base_url") or self.cfg.get("site_url") or "").strip()
        return bool(base) and self.client is not None

    def register_ownership(self) -> bool:
        """POST /api/games/<appid>/ownership so this profile counts as an owner. Non-fatal."""
        username = str(self.cfg.get("username") or "").strip()
        if not username or not self.site_base_configured():
            return False
        client = self.client
        try:
            # The ownership endpoint requires the signed-in profile (session cookie or bearer token).
            if not client.api_token and not client.cookie and client.password:
                client.login()
            status, payload, _ = client.request(
                "POST", f"/api/games/{self.appid}/ownership", {"username": username})
            if status == 401 and not client.api_token and client.password:
                client.cookie = ""
                if client.login():
                    status, payload, _ = client.request(
                        "POST", f"/api/games/{self.appid}/ownership", {"username": username})
        except Exception as exc:
            log(f"Ownership registration skipped (site not reachable: {exc}).")
            return False
        if status in (200, 201, 204):
            log(f"Ownership of app {self.appid} registered for {username}.")
            return True
        detail = ""
        if isinstance(payload, dict):
            detail = str(payload.get("error") or payload.get("message") or "")
        if status == 401 and not client.api_token:
            detail = (detail + "; " if detail else "") + "set api_token or password in config.json so the watcher can sign in"
        log(f"Ownership registration returned HTTP {status}{': ' + detail if detail else ''}.")
        return False

    def fetch_rarity(self) -> bool:
        """GET /api/games/<appid> and remember unlockPercent / unlockCount by slug."""
        if not self.site_base_configured():
            return False
        try:
            status, payload, _ = self.client.request("GET", f"/api/games/{self.appid}")
        except Exception as exc:
            log(f"Rarity: could not reach the site ({exc}); keeping previous percentages.")
            return False
        if status != 200 or not isinstance(payload, dict):
            log(f"Rarity: site returned HTTP {status}; keeping previous percentages.")
            return False
        game = payload.get("game") if isinstance(payload.get("game"), dict) else payload
        items = game.get("achievements")
        if not isinstance(items, list):
            log("Rarity: site response had no achievement list; keeping previous percentages.")
            return False
        fresh: dict[str, dict] = {}
        for it in items:
            if not isinstance(it, dict) or not it.get("slug"):
                continue
            slug = str(it["slug"])
            pct = it.get("unlockPercent", it.get("rarity", it.get("global_pct")))
            try:
                pct = float(pct)
            except (TypeError, ValueError):
                continue
            if pct != pct:
                continue
            pct = max(0.0, min(100.0, pct))
            count = it.get("unlockCount")
            fresh[slug] = {
                "global_pct": round(pct, 1),
                "unlock_count": int(count) if isinstance(count, (int, float)) and not isinstance(count, bool) else None,
            }
        if not fresh:
            log("Rarity: site response had no unlock percentages; keeping previous percentages.")
            return False
        self.rarity = fresh
        self.rarity_from_site = True
        players = game.get("playerCount")
        shown = ", ".join(f"{s} {v['global_pct']}%" for s, v in sorted(fresh.items()) if v["global_pct"])
        log(f"Rarity updated from site ({len(fresh)} achievements"
            + (f", {players} player(s)" if players is not None else "") + ")"
            + (f": {shown}" if shown else "."))
        return True

    def build_doc(self) -> dict:
        achievements = []
        for order, (slug, meta) in enumerate(ACHIEVEMENT_CATALOG.items()):
            unlocked = slug in self.unlocked
            achievements.append({
                "slug": slug,
                "title": meta.get("title") or slug,
                "description": meta.get("description") or "",
                "points": int(meta.get("points") or 0),
                "category": ACHIEVEMENT_CATEGORIES.get(slug, ""),
                "order": order,
                "hidden": False,
                "unlocked": unlocked,
                "unlocked_at": int(self.unlocked.get(slug) or 0) if unlocked else 0,
                # The Millennium plugin (backend/main.lua) reads "global_pct" and the
                # frontend shows it as Steam's flAchieved. unlockPercent mirrors the site.
                "global_pct": float(self.rarity.get(slug, {}).get("global_pct", 0.0)),
                "unlockPercent": float(self.rarity.get(slug, {}).get("global_pct", 0.0)),
                "unlockCount": self.rarity.get(slug, {}).get("unlock_count"),
                "icon": f"{slug}.png",
                "icon_locked": f"locked/{slug}.png",
            })
        return {
            "format": STEAM_LIBRARY_FORMAT,
            "appid": self.appid,
            "game": STEAM_LIBRARY_GAME,
            "generated_by": "lego_batman_watcher.py",
            "updated_at": int(time.time()),
            "achievements": achievements,
        }

    def write(self, reason: str = "") -> bool:
        if not self.enabled or self.path is None:
            return False
        doc = self.build_doc()
        # Skip rewriting when only updated_at would change.
        comparable = json.dumps({k: v for k, v in doc.items() if k != "updated_at"}, sort_keys=True)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self._last_written == comparable and self.path.is_file():
                return True
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
            sp = self.state_path
            if sp is not None:
                sp.write_text(json.dumps({"unlocked": self.unlocked}, indent=2) + "\n", encoding="utf-8")
            self._last_written = comparable
            count = sum(1 for a in doc["achievements"] if a["unlocked"])
            log(f"Steam library file updated ({count}/{len(doc['achievements'])} unlocked{', ' + reason if reason else ''}): {self.path}")
            return True
        except OSError as exc:
            log(f"Could not write the Steam library file {self.path}: {exc}")
            return False

    def startup(self, sync: bool = True) -> None:
        self.register_ownership()
        if not self.enabled:
            log("Steam library export is disabled (no LOCALAPPDATA and no steam_library_dir).")
            return
        self.load_local()
        if sync:
            self._merge(self.fetch_site())
        self.fetch_rarity()
        self.write("startup")

    def mark_unlocked(self, slug: str, when: int | None = None) -> None:
        if slug not in ACHIEVEMENT_CATALOG:
            return
        if slug not in self.unlocked or (when and not self.unlocked.get(slug)):
            self.unlocked[slug] = int(when or time.time())
        if self.enabled:
            self.fetch_rarity()
        self.write(f"unlocked {slug}")


def _legacy_protection(self):
    guard = getattr(self, "_save_protection", None)
    if guard is None:
        from types import SimpleNamespace
        from save_protection import SaveProtection
        proxy = SimpleNamespace(adapters={}, active_process=None)
        guard = self._save_protection = SaveProtection(proxy, log=log)
    if self.live_adapter is not None:
        guard.w.adapters[21000] = self.live_adapter
    attached = bool(getattr(self, "attached", False))
    guard.w.active_process = (21000, 0, "LEGOBatman.exe") if attached else None
    return guard

class Watcher:
    def __init__(self, cfg: dict, args: argparse.Namespace):
        self.cfg = cfg
        self.args = args
        self.client = SiteClient(cfg)
        self.toasts = ToastQueue(enabled=not args.no_toast, cfg=cfg)
        self.memory = MemoryReader()
        self.prev_status = None
        self.prev_ui = None
        self.attached = False
        self.save_state: dict[str, dict] = {}
        self.seen_level_complete = False
        self.unlocked_slugs: set[str] = set()
        self.last_report = 0.0
        self.shift: int | None = None
        self.last_mem_save_summary = None
        self.mem_save_missing_logged = False
        self.level_attempt: str | None = None
        self.level_coop_seen = False
        self.level_death_seen = False
        self.level_death_read = False
        self.last_live_summary = None
        self.steam_export = SteamLibraryExport(cfg, self.client)
        self.live_adapter = None

    def poll_live_bridge(self, inspect: bool = False) -> None:
        try:
            if self.live_adapter is None:
                from games.lb1_21000 import LegoBatman1Adapter
                dry = bool(getattr(self.args, "dry_run", False))
                self.live_adapter = LegoBatman1Adapter(
                    auto_install=False if dry or inspect else None
                )
            unlocks = _legacy_protection(self).telemetry(21000, self.live_adapter, self.live_adapter.poll_telemetry)
            for slug, reason in unlocks:
                if not inspect and slug not in self.unlocked_slugs:
                    self.announce(slug, reason, sync=not self.args.no_sync)
        except Exception as exc:
            log(f"Live bridge poll skipped ({type(exc).__name__}).")

    def announce(self, slug: str, reason: str, sync: bool) -> None:
        if slug in self.unlocked_slugs:
            log(f"Already handled '{slug}' this session ({reason}).")
            return
        meta = None
        if sync and not self.args.dry_run:
            meta = self.client.unlock(slug)
        if meta is None:
            meta_ach = self.client.fetch_achievement(slug) or {}
        else:
            meta_ach = meta.get("achievement") or {}
        cat_ach = ACHIEVEMENT_CATALOG.get(slug) or {}
        title = meta_ach.get("title") or cat_ach.get("title") or slug
        description = meta_ach.get("description") or cat_ach.get("description") or reason
        self.toasts.show(title, description, resolve_achievement_icon(slug, meta_ach, self.client.appid))
        self.unlocked_slugs.add(slug)
        self.steam_export.mark_unlocked(slug)
        if self.args.dry_run:
            log(f"Dry run: did not POST unlock for '{slug}'.")
        elif not sync:
            log(f"Detected '{slug}' but sync was skipped.")
        elif meta is None:
            log(f"Popup shown for '{slug}', but the site sync did not succeed.")

    def check_parsed_save(self, parsed: dict | None, source: str,
                          path: Path | None = None, snap: dict | None = None) -> None:
        if not parsed:
            return
        if parsed["checksum_ok"] is False:
            log(f"  {source}: checksum mismatch, so this save was not used for unlocks.")
            return
        guard = _legacy_protection(self)
        result = save_unlocks(parsed)
        current = {slug for slug, _ in result}
        if path is not None and snap is not None:
            unlocks = guard.save(21000, path, snap, parsed, result, current)
        elif source == "in-memory save":
            guard.observe(21000, "lb1:memory", current, source="in-memory save", reasons=dict(result))
            unlocks = guard.drain(21000)
        else:
            unlocks = []
        for slug, reason in unlocks:
            if slug not in self.unlocked_slugs:
                self.announce(slug, f"{reason} ({source})", sync=not self.args.no_sync)

    def inspect_saves(self, announce_missing: bool = False) -> None:
        files = list_save_files()
        guard = _legacy_protection(self)
        guard.begin_saves(21000, files)
        if not files:
            guard.end_saves(21000)
            if announce_missing:
                checked = ", ".join(str(p) for p in save_dirs()) or "(LOCALAPPDATA/APPDATA not set)"
                log(f"No LEGO Batman save file found yet. Checked: {checked}")
            return
        for path in files:
            snap = file_snapshot(path)
            if not snap:
                continue
            key = str(path)
            prev = self.save_state.get(key)
            changed = prev is None or prev["sha256"] != snap["sha256"]
            if prev is None:
                log(f"Save file detected: {path} ({snap['size']} bytes, sha256 {snap['sha256'][:12]})")
            elif changed:
                changes = diff_offsets(prev["data"], snap["data"])
                log(f"Save file changed: {path}")
                log("  changed bytes: " + (", ".join(changes) if changes else "(none)"))
            if changed:
                parsed = parse_save_block(snap["data"])
                if parsed is None:
                    log(f"  Save is {snap['size']} bytes, smaller than the 0x7E18-byte save block, so it was not parsed.")
                else:
                    log("  Save: " + format_save(parsed))
                    self.check_parsed_save(parsed, f"save file {path.name}", path=path, snap=snap)
            self.save_state[key] = snap
        guard.end_saves(21000)

    def choose_shift(self) -> int:
        forced = str(self.cfg.get("memory_layout") or "auto").strip().lower()
        if forced == "updated":
            return DATA_SHIFT_UPDATED
        if forced in ("legacy", "original", "pre-2025"):
            return 0
        # Auto: prefer the layout whose save-block pointer leads to readable save data.
        if self.memory.read_save_block(DATA_SHIFT_UPDATED) is not None:
            return DATA_SHIFT_UPDATED
        if self.memory.read_save_block(0) is not None:
            return 0
        return DATA_SHIFT_UPDATED

    def inspect_memory_save(self, shift: int, inspect: bool) -> None:
        block = self.memory.read_save_block(shift)
        if block is None:
            _legacy_protection(self).invalidate(21000, "lb1:memory")
            if inspect and not self.mem_save_missing_logged:
                log("In-memory save block not readable yet (no save loaded?).")
                self.mem_save_missing_logged = True
            return
        self.mem_save_missing_logged = False
        parsed = parse_save_block(block)
        if not parsed:
            return
        summary = format_save(parsed)
        if summary != self.last_mem_save_summary:
            log("Memory save: " + summary)
            self.last_mem_save_summary = summary
        self.check_parsed_save(parsed, "in-memory save")

    def track_level_attempt(self, values: dict, shift: int, inspect: bool) -> None:
        room = values.get("room_id")
        deaths = self.memory.read_death_counter(shift)
        p2 = self.memory.read_player_active(shift, 1)
        values["_deaths"] = deaths
        values["_p2"] = p2
        level = ROOM_LEVELS.get(room) if isinstance(room, int) else None
        if level is not None and level != self.level_attempt and room not in STATUS_ROOM_LEVELS:
            # Entered a (different) story level: start a fresh attempt.
            # Arriving straight on a status screen does not start an attempt.
            self.level_attempt = level
            self.level_coop_seen = False
            self.level_death_seen = False
            self.level_death_read = False
            log(f"Entered level {level}.")
        if level is not None and level == self.level_attempt:
            if p2:
                self.level_coop_seen = True
            if isinstance(deaths, int):
                self.level_death_read = True
                if deaths > 0:
                    self.level_death_seen = True
        if inspect:
            summary = (
                f"  Live: level={self.level_attempt} deaths_counter={deaths} "
                f"player2_active={p2} coop_seen_this_level={self.level_coop_seen} "
                f"death_seen_this_level={self.level_death_seen}"
            )
            if summary != self.last_live_summary:
                log(summary)
                self.last_live_summary = summary

    def check_level_clear_achievements(self, room) -> None:
        level = STATUS_ROOM_LEVELS.get(room) if isinstance(room, int) else None
        if level is None:
            log("Status screen is not a story-level status screen, so Unbreakable/Sidekick were not checked.")
            return
        if level == KILLER_MOTH_LEVEL and "kill-a-moth" not in self.unlocked_slugs:
            self.announce("kill-a-moth", f"Completed {level} (Killer Moth defeated)", sync=not self.args.no_sync)
        if self.level_attempt != level:
            log(f"No tracked attempt for {level} (watcher started mid-level?), so Unbreakable/Sidekick were not checked.")
            return
        log(
            f"Level {level} clear: coop_seen={self.level_coop_seen} death_or_extras_seen={self.level_death_seen}"
        )
        if self.level_coop_seen and "sidekick" not in self.unlocked_slugs:
            self.announce("sidekick", f"Completed {level} in co-op", sync=not self.args.no_sync)
        if not self.level_death_read:
            log("Death counter was never readable during this level, so Unbreakable was not checked.")
        elif not self.level_death_seen and "unbreakable" not in self.unlocked_slugs:
            self.announce("unbreakable", f"Completed {level} without dying or extras", sync=not self.args.no_sync)
        # Require a fresh entry into a level before checking again.
        self.level_attempt = None

    def handle_memory(self, values: dict, inspect: bool) -> None:
        status = values.get("status")
        ui = values.get("ui_element_change")
        room = values.get("room_id")
        now = time.time()
        if inspect or now - self.last_report >= 2.0:
            layout = "updated Steam (+0x1000)" if values.get("_shift") else "pre-2025 layout"
            log(f"Memory [{layout}]: " + format_values(values))
            other = values.get("_other_room")
            if other is not None:
                log(f"  other layout room_id={other} status={values.get('_other_status')}")
            self.last_report = now

        level_complete = False
        if self.prev_status in (0, None) and status == 1 and self.prev_status is not None:
            level_complete = True
            log(f"Level completion detected: status screen enabled (roomID={room}).")
        elif (
            isinstance(room, int)
            and room in STATUS_ROOM_IDS
            and status == 1
            and self.prev_status != 1
            and self.prev_status is not None
        ):
            level_complete = True
            log(f"Level completion detected on status room {room}.")

        if self.prev_ui == 1 and ui == 0:
            log(f"Continue Story / stud-counter UI closed (roomID={room}).")

        if level_complete:
            self.seen_level_complete = True
            level = STATUS_ROOM_LEVELS.get(room) if isinstance(room, int) else None
            if level:
                log(f"Status screen is for level {level}.")
            slug = str(self.cfg.get("unlock_on_level_complete_slug") or "").strip()
            if isinstance(room, int) and room in STATUS_ROOM_UNLOCKS:
                slug = STATUS_ROOM_UNLOCKS[room]
            mapping = self.cfg.get("status_room_unlocks") or {}
            if isinstance(mapping, dict) and room is not None and str(room) in mapping:
                slug = str(mapping[str(room)]).strip() or slug
            if slug:
                self.announce(slug, f"Level complete, roomID={room}", sync=not self.args.no_sync)
            else:
                log("No episode achievement is tied to this status screen (only H1-5, H2-5, H3-5, V1-5, V2-5, V3-5 finish an episode).")
                log("Other achievements are checked from the save data instead.")
            self.check_level_clear_achievements(room)

        self.prev_status = status if isinstance(status, int) else self.prev_status
        self.prev_ui = ui if isinstance(ui, int) else self.prev_ui

    def loop(self, inspect: bool) -> None:
        log("Watching LEGO Batman: The Videogame (AppID 21000). Press Ctrl+C to stop.")
        if sys.platform != "win32":
            log("This computer is not Windows, so process memory cannot be read here. Save scanning still runs if the folders exist.")
        # Write the Steam library file first so achievements already earned on the
        # site show up in Steam, then let save scanning add anything new.
        self.steam_export.startup(sync=not self.args.no_sync)
        self.inspect_saves(announce_missing=True)
        missing_logged = False
        try:
            while True:
                self.poll_live_bridge(inspect=inspect)
                if sys.platform == "win32":
                    if self.memory.attach():
                        if not self.attached:
                            self.attached = True
                            self.prev_status = None
                            self.shift = None
                        if self.shift is None:
                            self.shift = self.choose_shift()
                            log("Memory layout: " + ("updated Steam build, data addresses +0x1000" if self.shift else "pre-July-2025 layout") + f" (memory_layout={self.cfg.get('memory_layout') or 'auto'}).")
                        values = self.memory.snapshot(self.shift)
                        other = self.memory.snapshot(0 if self.shift else DATA_SHIFT_UPDATED)
                        values["_shift"] = self.shift
                        values["_other_room"] = other.get("room_id")
                        values["_other_status"] = other.get("status")
                        if all(v is None for k, v in values.items() if not k.startswith("_")):
                            log("Attached, but memory reads failed. The game may be protected or still starting.")
                        else:
                            self.handle_memory(values, inspect=inspect)
                            self.track_level_attempt(values, self.shift, inspect)
                            self.inspect_memory_save(self.shift, inspect)
                        missing_logged = False
                    else:
                        if self.attached:
                            log("LEGOBatman.exe closed.")
                            self.memory.close()
                            self.attached = False
                            _legacy_protection(self).invalidate(21000, "lb1:memory")
                        elif not missing_logged:
                            log("Waiting for LEGOBatman.exe...")
                            missing_logged = True
                self.inspect_saves(announce_missing=False)
                if inspect and sys.platform == "win32" and not self.attached:
                    pass
                time.sleep(float(self.cfg.get("poll_seconds") or 0.4))
        except KeyboardInterrupt:
            log("Stopped.")
        finally:
            self.memory.close()
            self.toasts.wait(1.0)


def run_test_unlock(cfg: dict, args: argparse.Namespace) -> int:
    slug = args.slug or str(cfg.get("test_unlock_slug") or "hero")
    client = SiteClient(cfg)
    toasts = ToastQueue(enabled=not args.no_toast, cfg=cfg)
    log(f"Test unlock for slug '{slug}'.")
    meta = None
    if args.dry_run or args.no_sync:
        log("Skipping site sync.")
        meta_ach = client.fetch_achievement(slug) or {}
    else:
        meta = client.unlock(slug)
        meta_ach = (meta or {}).get("achievement") or client.fetch_achievement(slug) or {}
    cat_ach = ACHIEVEMENT_CATALOG.get(slug) or {}
    title = meta_ach.get("title") or cat_ach.get("title") or slug
    description = meta_ach.get("description") or cat_ach.get("description") or "Test unlock"
    toasts.show(title, description, resolve_achievement_icon(slug, meta_ach, client.appid))
    steam_export = SteamLibraryExport(cfg, client)
    steam_export.startup(sync=not (args.dry_run or args.no_sync))
    steam_export.mark_unlocked(slug)
    toasts.wait(8.0)
    if args.dry_run or args.no_sync:
        return 0
    return 0 if meta else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="LEGO Batman achievement watcher prototype")
    parser.add_argument("--test-unlock", action="store_true", help="Show the unlock toast and sync one achievement without launching the game")
    parser.add_argument("--slug", default="", help="Achievement slug for --test-unlock (default: test_unlock_slug in config.json)")
    parser.add_argument("--inspect", action="store_true", help="Print live memory values while watching")
    parser.add_argument("--dry-run", action="store_true", help="Watch and print detections without posting unlocks")
    parser.add_argument("--no-sync", action="store_true", help="Do not call the site unlock API")
    parser.add_argument("--no-toast", action="store_true", help="Do not open the popup window")
    parser.add_argument("--list-saves", action="store_true", help="List detected save files and exit")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config()
    log(f"Config: {CONFIG_PATH}")
    log(f"Site: {cfg.get('site_url')}")
    log(f"Profile: {cfg.get('username')}")
    bypass_set = bool(str(cfg.get("vercel_bypass_token") or "").strip())
    log("Vercel bypass token: " + ("configured" if bypass_set else "missing"))

    if args.list_saves:
        files = list_save_files()
        if not files:
            log("No save files found.")
            for folder in save_dirs():
                log(f"  looked in {folder}")
            return 0
        for path in files:
            snap = file_snapshot(path)
            if snap:
                log(f"{path} size={snap['size']} sha256={snap['sha256']}")
                parsed = parse_save_block(snap["data"])
                if parsed:
                    log("  Save: " + format_save(parsed))
        return 0

    if args.test_unlock:
        return run_test_unlock(cfg, args)

    watcher = Watcher(cfg, args)
    watcher.loop(inspect=args.inspect or args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
