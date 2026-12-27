r"""Hitman: Blood Money (Steam AppID 6860) adapter.

Read-only parser for Documents\Hitman Blood Money\Profiles\*\*.pro,
plus a read-only HitmanBloodMoney.exe memory poller for Steam and GOG.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import struct
import sys
import time
from pathlib import Path
from typing import Any

from .base import GameAdapter, find_steam_userdata_dirs
from .saints_row_2_9480 import _find_module_base

APPID = 6860
PROFILE_SIZE = 24208
HEADER_BASE = 0x40
HEADER_SIZE = 0x16F0
STATS_SIZE = 0x10C
DIFFICULTIES = ["Rookie", "Normal", "Expert", "Professional"]
LEVELS = [
    "Death of a Showman", "A Vintage Year", "Curtains Down", "Flatline",
    "A New Life", "The Murder of Crows", "You Better Watch Out...",
    "Death on the Mississippi", "Till Death Do Us Part", "A House of Cards",
    "A Dance with the Devil", "Amendment XXV", "Requiem",
]
STAT_FIELDS = [
    "rating_score", "noise_rating", "violence_rating", "special_rating",
    "noise", "violence", "level", "shots_fired", "shots_hit", "shots_missed",
    "headshots", "clean_kills", "target_clean_kills", "accident_kills",
    "alarms", "witnesses", "enemies_killed", "enemies_sedated",
    "enemies_wounded", "enemies_pushed_to_death", "police_killed",
    "police_wounded", "innocents_killed", "innocents_wounded", "vips_killed",
    "vips_wounded", "targets_sniped", "targets_killed", "targets_wounded",
    "fiberwire_kills", "close_combat_kills", "preferred_weapon",
    "preferred_weapon_kills", "noisy_shots", "saves", "bodies_hidden",
    "disguises_used", "impersonations", "agency_pickups", "time", "money",
    "suit_left",
    "target_killed_with_1", "target_killed_with_2", "target_killed_with_3",
    "target_killed_with_4", "target_killed_with_5", "target_killed_with_6",
    "main_target_number", "targets_poisoned", "frisk_failed", "ghost_failed",
    "bodies_found", "target_bodies_found", "sedated_bodies_found",
    "cover_blown", "blood_trails_found", "notoriety", "total_notoriety",
    "caught_on_tape", "bribes_bought", "custom_weapons_left",
    "custom_sniper_silenced", "custom_hardballer_silenced",
    "custom_sg_silenced", "custom_mg_silenced", "custom_smg_silenced",
]
assert len(STAT_FIELDS) * 4 == STATS_SIZE

UPGRADES = [
    "Dummy", "AmmoACP", "AmmoArmorPiercing", "Ammo127mm", "AmmoMagnum",
    "AmmoFlechetteSlugs", "AmmoGaugesSlugs", "AmmoLowVelocity", "Magazine",
    "Silencer1", "Silencer2", "LaserSight", "DualAction", "DualActionAuto",
    "DoubleCapMag", "FullAuto", "ReloadBoost", "BeltFeeding", "BiPod",
    "ScopeType1", "ScopeType2", "ScopeType3", "NightVision", "Lightweight",
    "DefaultAmmo", "DefaultNoScope", "DefaultBarrel", "DefaultMagazine",
    "RailMount", "CarbonBarrel", "Buttstock", "Suitcase", "SMGButtstock2",
    "DefaultGrip", "DefaultHandguard", "DefaultHandle", "DefaultSight",
    "BoltAction", "RedDotSight", "ShortBarrel", "PistolGrip", "HandGuard",
    "RapidFire", "LongSlide", "ClipX2", "ClipX3", "ClipX4",
]
CUSTOM_WEAPONS = {2: "Silverballers", 5: "SMG Tactical", 7: "SP12 Shotgun", 6: "M4", 4: "W2000 Sniper"}

def bits(values):
    return sum(1 << v for v in values)

FULL_UPGRADES = {
    2: bits([4, 7, 9, 10, 11, 12, 14, 15, 19, 28, 38, 43, 45]),
    5: bits([4, 7, 9, 10, 11, 16, 28, 30, 32, 38, 39, 42, 45]),
    7: bits([5, 6, 8, 9, 11, 16, 28, 30, 38, 39, 45]),
    6: bits([2, 7, 9, 10, 11, 16, 17, 19, 28, 30, 38, 40, 41, 45]),
    4: bits([2, 7, 9, 10, 14, 19, 20, 23, 29, 37, 44, 45]),
}
# Excludes the unobtainable Mark III (23) and the nail gun (16), which is not displayed.
HIDEOUT_FIREARMS = {
    11: "Desert Eagle", 12: "SLP .40", 13: "SLP .40 .S", 17: "Six Shooter",
    18: "Snub Nosed", 19: "Bull .480", 22: "Air Rifle", 24: "FN-2000",
    25: "M14", 26: "Shotgun", 27: "SG552", 29: "Elephant Rifle",
    30: "Dragunov", 31: "Kazo TRG", 32: "SAF SMG", 33: "MP5", 34: "MP7",
    35: "MP9", 36: "TMP",
}
# Published ranges: tier 2 $150,000; tier 3 $350,000-$400,000;
# tier 4 $600,000-$650,000. Upper ends avoid awarding a tier too early.
TIER_THRESHOLDS = {2: 150000, 3: 400000, 4: 650000}
TIER_UPGRADES = {
    2: {2: [11, 28, 45], 7: [16, 6, 45], 5: [28, 4, 45], 6: [11, 28, 2, 45], 4: [19, 23, 44]},
    3: {2: [4, 43, 12], 7: [28, 39], 5: [42, 39, 9], 6: [9, 40], 4: [9, 2]},
    4: {2: [38, 14], 7: [11, 8], 5: [11, 16], 6: [16, 38], 4: [45, 29, 37]},
    5: {2: [10, 15, 19], 7: [38, 9], 5: [10, 38], 6: [10, 17, 19], 4: [10, 20]},
}

class ProfileError(ValueError):
    pass

def cstr(b):
    return b.split(bytes([0]), 1)[0].decode("latin-1")

def parse_stats(b, off):
    s = dict(zip(STAT_FIELDS, struct.unpack_from("<67I", b, off)))
    s["recorded"] = any(b[off:off + STATS_SIZE])
    # Same total displayed by the game's statistics screen.
    s["total_kills"] = s["enemies_killed"] + s["targets_killed"] + s["innocents_killed"] + s["police_killed"]
    s["silent_assassin"] = bool(
        s["recorded"] and s["rating_score"] == 10000 and s["noise_rating"] == 0
        and s["violence_rating"] == 0 and s["special_rating"] == 0
    )
    return s

def parse_save_bytes(b):
    if len(b) != PROFILE_SIZE:
        raise ProfileError(f"expected {PROFILE_SIZE} bytes, got {len(b)}")
    if 0 not in b[:64]:
        raise ProfileError("unterminated profile name")
    name = cstr(b[:64])
    if not name:
        raise ProfileError("empty profile name")
    save_id, difficulty = struct.unpack_from("<ii", b, 0x5C00)
    if difficulty not in range(4):
        raise ProfileError(f"invalid difficulty {difficulty}")
    if b[0x5C08] not in (0, 1) or b[0x5C09] not in (0, 1):
        raise ProfileError("invalid profile flags")

    careers = []
    for d, dname in enumerate(DIFFICULTIES):
        o = HEADER_BASE + d * HEADER_SIZE
        h = b[o:o + HEADER_SIZE]
        completed, unlocked = struct.unpack_from("<II", h, 8)
        last, current, num_stats, num_suitcase, num_items, money, notoriety, next_scene = struct.unpack_from("<iiiiiIII", h, 0x20)
        if completed & ~0x1FFF or unlocked & ~0x1FFF:
            raise ProfileError(f"{dname}: invalid mission bitmask")
        if not (0 <= num_items <= 64 and 0 <= num_stats <= 13):
            raise ProfileError(f"{dname}: invalid item or statistics count")
        if notoriety > 100:
            raise ProfileError(f"{dname}: invalid notoriety {notoriety}")
        missions = []
        for i, level in enumerate(LEVELS):
            s = parse_stats(h, 0x40 + i * STATS_SIZE)
            done = bool(completed & (1 << i))
            if done and s["recorded"]:
                if s["level"] != i:
                    raise ProfileError(f"{dname}: statistics index mismatch for level {i}")
                if s["noise_rating"] > 6 or s["violence_rating"] > 6 or s["special_rating"] > 20:
                    raise ProfileError(f"{dname}: invalid rating for level {i}")
            missions.append({"index": i, "name": level, "completed": done,
                             "unlocked": bool(unlocked & (1 << i)), "stats": s})
        items = []
        for j in range(num_items):
            io = 0xDE0 + j * 32
            typ, ammo, fitted, bought = struct.unpack_from("<iiQQ", h, io)
            if not 0 <= typ <= 1000:
                raise ProfileError(f"{dname}: invalid item type {typ}")
            items.append({"id": typ, "ammo": ammo, "fitted_upgrades": fitted,
                          "purchased_upgrades": bought, "in_suitcase": bool(h[io + 24])})
        weapons = {}
        for wid, wname in CUSTOM_WEAPONS.items():
            mask = 0
            fitted = 0
            for it in items:
                if it["id"] == wid or (wid == 2 and it["id"] == 3):
                    mask |= it["purchased_upgrades"] | it["fitted_upgrades"]
                    fitted |= it["fitted_upgrades"]
            weapons[wname] = {
                "id": wid, "purchased_mask": mask, "fitted_mask": fitted,
                "purchased": [UPGRADES[k] for k in range(1, len(UPGRADES)) if mask & (1 << k)],
                "fully_customised": (mask & FULL_UPGRADES[wid]) == FULL_UPGRADES[wid],
            }
        earned = sum(m["stats"]["money"] for m in missions)
        tier = 1
        for t, threshold in TIER_THRESHOLDS.items():
            if earned >= threshold:
                tier = t
        for t, per_weapon in TIER_UPGRADES.items():
            for wid, ups in per_weapon.items():
                if weapons[CUSTOM_WEAPONS[wid]]["purchased_mask"] & bits(ups):
                    tier = max(tier, min(t, 4))
        if completed & (1 << 12):
            tier = 4
        ids = {it["id"] for it in items}
        careers.append({
            "difficulty_id": d, "difficulty": dname,
            "completed_flags": completed, "unlocked_flags": unlocked,
            "last_completed_level": last, "current_level": current,
            "num_stats": num_stats, "money": money, "total_mission_earnings": earned,
            "notoriety": notoriety, "intel": list(h[0x10:0x1D]),
            "next_scene": next_scene, "shop_tier": tier,
            "missions": missions, "last_stats": parse_stats(h, 0x15E4),
            "items": items, "weapons": weapons,
            "hideout_firearms": [HIDEOUT_FIREARMS[k] for k in HIDEOUT_FIREARMS if k in ids],
            "silent_assassin_missions": [
                m["name"] for m in missions[:12]
                if m["completed"] and m["stats"]["silent_assassin"]
            ],
        })
    return {
        "name": name, "sha256": hashlib.sha256(b).hexdigest(), "save_id": save_id,
        "difficulty": DIFFICULTIES[difficulty], "difficulty_id": difficulty,
        "training_completed": bool(b[0x5C08]), "next_scene_hideout": bool(b[0x5C09]),
        "latest_savegame": cstr(b[0x5C0A:0x5C0A + 128]),
        "careers": careers,
    }


RULES: dict[str, dict[str, Any]] = {
    "01_1st_mission_complete": {
        "type": "first_mission"
    },
    "02_rookie_mode_complete": {
        "type": "game_complete",
        "difficulty": 0
    },
    "03_normal_mode_complete": {
        "type": "game_complete",
        "difficulty": 1
    },
    "04_expert_mode_complete": {
        "type": "game_complete",
        "difficulty": 2
    },
    "05_professional_mode_complete": {
        "type": "game_complete",
        "difficulty": 3
    },
    "06_redemption": {
        "type": "redemption",
        "level": 12,
        "targets": 13
    },
    "07_accidents_do_happen": {
        "type": "accident"
    },
    "08_47_kills": {
        "type": "kills",
        "exact": 47
    },
    "09_5_normal_silent_assassins": {
        "type": "silent_assassin",
        "difficulty": 1,
        "count": 5
    },
    "10_5_expert_silent_assassins": {
        "type": "silent_assassin",
        "difficulty": 2,
        "count": 5
    },
    "11_5_professional_silent_assassins": {
        "type": "silent_assassin",
        "difficulty": 3,
        "count": 5
    },
    "12_silent_assassin": {
        "type": "silent_assassin",
        "count": 1
    },
    "13_notorious": {
        "type": "notorious",
        "notoriety": 100
    },
    "14_all_firearms_collected": {
        "type": "firearms"
    },
    "15_fully_customised_silverballers": {
        "type": "upgrades",
        "weapon": 2
    },
    "16_fully_customised_smg_tactical": {
        "type": "upgrades",
        "weapon": 5
    },
    "17_fully_customised_sp12_shotgun": {
        "type": "upgrades",
        "weapon": 7
    },
    "18_fully_customised_m4": {
        "type": "upgrades",
        "weapon": 6
    },
    "19_fully_customised_w2000_sniper": {
        "type": "upgrades",
        "weapon": 4
    },
    "20_special_rating": {
        "type": "special"
    },
    "21_tier_2_kruger_schmidt": {
        "type": "tier",
        "tier": 2
    },
    "22_tier_3_kruger_schmidt": {
        "type": "tier",
        "tier": 3
    },
    "23_tier_4_kruger_schmidt": {
        "type": "tier",
        "tier": 4
    },
    "24_high_roller": {
        "type": "money",
        "minimum": 5000000
    }
}
ALL_SLUGS = tuple(RULES)


class MemoryReadError(ValueError):
    pass


def completed_records(c):
    records = []
    for m in c["missions"]:
        if m["completed"] and m["stats"]["recorded"]:
            records.append((m["index"], m["stats"]))
    last = c["last_stats"]
    if last["recorded"] and 0 <= last["level"] < len(LEVELS):
        if c["missions"][last["level"]]["completed"]:
            records.append((last["level"], last))
    return records

def career_matches(c, rule):
    kind = rule["type"]
    if "difficulty" in rule and c["difficulty_id"] != rule["difficulty"]:
        return False
    records = completed_records(c)
    if kind == "first_mission":
        return c["missions"][0]["completed"]
    if kind == "game_complete":
        return c["missions"][12]["completed"]
    if kind == "redemption":
        return any(i == 12 and s["targets_killed"] >= rule["targets"] for i, s in records)
    if kind == "accident":
        return any(s["accident_kills"] > 0 for _, s in records)
    if kind == "kills":
        return any(s["total_kills"] == rule["exact"] for _, s in records)
    if kind == "silent_assassin":
        return len({i for i, s in records if i < 12 and s["silent_assassin"]}) >= rule["count"]
    if kind == "notorious":
        return any(s["total_notoriety"] >= 100 for _, s in records) or (
            c["completed_flags"] != 0 and c["notoriety"] >= 100)
    if kind == "firearms":
        return set(HIDEOUT_FIREARMS) <= {it["id"] for it in c["items"]}
    if kind == "upgrades":
        return c["weapons"][CUSTOM_WEAPONS[rule["weapon"]]]["fully_customised"]
    if kind == "special":
        return any(1 <= s["special_rating"] <= 19 for _, s in records)
    if kind == "tier":
        return c["shop_tier"] >= rule["tier"]
    if kind == "money":
        return c["money"] >= rule["minimum"]
    raise ValueError(f"unknown rule {kind}")

def evaluate(profile):
    result = {}
    for aid, rule in RULES.items():
        evidence = [c["difficulty"] for c in profile["careers"] if career_matches(c, rule)]
        if rule["type"] == "first_mission" and profile["training_completed"] and not evidence:
            evidence = ["profile training flag"]
        if evidence:
            result[aid] = evidence
    return result

def active_scene(scene: str):
    scene = scene.lower().replace(chr(92), "/")
    m = re.fullmatch(r"(?:scenes/)?(m(?:0[0-9]|1[0-3]))/(m[0-9]{2})_main(?:\.gms)?", scene)
    if m and m.group(1) == m.group(2):
        return m
    return None


def evaluate_live(scene, stats_bytes):
    """Immediate mid-mission achievements from the current mission statistics."""
    m = active_scene(scene)
    if not m or len(stats_bytes) != STATS_SIZE:
        return set()
    s = parse_stats(stats_bytes, 0)
    out = set()
    if 0 < s["accident_kills"] < 1000:
        out.add("07_accidents_do_happen")
    if m.group(1) == "m13" and s["targets_killed"] == 13:
        out.add("06_redemption")
    return out


VERSIONS = {
    0x447EF98A: {"name": "Steam", "game_data": 0x41F83C, "stats": 0x5B2538, "sys_interface": 0x41F820},
    0x4492B845: {"name": "GOG", "game_data": 0x42083C, "stats": 0x5B3B38, "sys_interface": 0x420820},
}
PROFILE_OFFSET = 0xA60
DIFFICULTY_OFFSET = 0x6664
READ_ONLY_ACCESS = 0x0010 | 0x0400  # PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
PREFERRED_IMAGE_BASE = 0x00400000


def _valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x00010000 <= addr < 0xFFFE0000


def _find_pid() -> int | None:
    if sys.platform != "win32":
        return None
    from . import _running_process_ids
    pids = _running_process_ids("HitmanBloodMoney.exe")
    return pids[0] if pids else None


class WindowsHitmanBloodMoneyMemoryBackend:
    """Strictly read-only Windows process access."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)
        self.handle = None
        self._base = PREFERRED_IMAGE_BASE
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
        base = _find_module_base(self.pid, "hitmanbloodmoney.exe")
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
        n = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(
            ctypes.c_void_p(self.handle), ctypes.c_void_p(addr), buf,
            ctypes.c_size_t(size), ctypes.byref(n),
        )
        return buf.raw if ok and n.value == size else None

    def close(self) -> None:
        if self.handle and sys.platform == "win32":
            self._k32.CloseHandle(ctypes.c_void_p(self.handle))
        self.handle = None


class HitmanBloodMoneyMemoryPoller:
    def __init__(self, backend: Any = None) -> None:
        self.backend = backend
        self._injected = backend is not None
        self._last_scan = -10.0
        self.version: str | None = None
        self._cached_profile: bytes | None = None
        self._cached_unlocks: set[str] = set()

    def close(self) -> None:
        if self.backend is not None and not self._injected:
            self.backend.close()
        if not self._injected:
            self.backend = None
        self.version = None
        self._cached_profile = None
        self._cached_unlocks = set()

    def _read(self, addr: int, size: int) -> bytes:
        if size <= 0 or size > 65536 or not _valid_ptr(addr) or addr + size > 0x100000000:
            raise MemoryReadError("invalid memory range")
        b = self.backend.read_bytes(addr, size)
        if b is None or len(b) != size:
            raise MemoryReadError("unreadable memory")
        return b

    def _u32(self, addr: int) -> int:
        return struct.unpack("<I", self._read(addr, 4))[0]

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
        b = WindowsHitmanBloodMoneyMemoryBackend(pid)
        if not b.attached:
            b.close()
            return False
        self.backend = b
        return True

    def _version(self, base: int) -> dict[str, Any]:
        dos = self._read(base, 64)
        if dos[:2] != b"MZ":
            raise MemoryReadError("invalid executable header")
        pe = struct.unpack_from("<I", dos, 0x3C)[0]
        if not 64 <= pe <= 4096:
            raise MemoryReadError("invalid PE offset")
        hdr = self._read(base + pe, 12)
        if hdr[:4] != b"PE\x00\x00" or struct.unpack_from("<H", hdr, 4)[0] != 0x14C:
            raise MemoryReadError("unsupported executable")
        timestamp = struct.unpack_from("<I", hdr, 8)[0]
        version = VERSIONS.get(timestamp)
        if version is None:
            raise MemoryReadError("unsupported Hitman: Blood Money executable")
        self.version = version["name"]
        return version

    def _scene(self, base: int, version: dict[str, Any]) -> tuple[int, str]:
        system = self._ptr(base + version["sys_interface"])
        manager = self._ptr(system + 0xB8)
        info = self._ptr(manager + 0x24)
        out = bytearray()
        addr = info + 2
        while len(out) < 260:
            cur = addr + len(out)
            size = min(32, 4096 - cur % 4096, 260 - len(out))
            chunk = self._read(cur, size)
            end = chunk.find(b"\x00")
            if end >= 0:
                out.extend(chunk[:end])
                return info, out.decode("latin-1")
            out.extend(chunk)
        raise MemoryReadError("unterminated scene name")

    def poll(self) -> set[str]:
        try:
            if not self._ensure():
                return set()
            base = self.backend.module_base()
            version = self._version(base)
            game = self._ptr(base + version["game_data"])
            out: set[str] = set()
            profile = None
            try:
                first = self._read(game + PROFILE_OFFSET, PROFILE_SIZE)
                second = self._read(game + PROFILE_OFFSET, PROFILE_SIZE)
                if first == second:
                    if first == self._cached_profile:
                        profile = first
                        out.update(self._cached_unlocks)
                    else:
                        parsed = parse_save_bytes(first)
                        found = set(evaluate(parsed))
                        self._cached_profile = first
                        self._cached_unlocks = found
                        profile = first
                        out.update(found)
            except (ValueError, struct.error, IndexError):
                pass

            # Mid-mission feats are independent of the saved profile.
            try:
                difficulty = self._read(game + DIFFICULTY_OFFSET, 1)[0]
                if difficulty in range(4) and (profile is not None or self._has_profile(game)):
                    scene = self._scene(base, version)
                    if active_scene(scene[1]):
                        stats = self._read(base + version["stats"], STATS_SIZE)
                        again = self._read(base + version["stats"], STATS_SIZE)
                        if stats == again and self._scene(base, version) == scene:
                            out.update(evaluate_live(scene[1], stats))
            except (ValueError, struct.error, IndexError):
                pass

            if self._u32(base + version["game_data"]) != game:
                return set()
            return out
        except (OSError, ValueError, struct.error, IndexError, AttributeError):
            return set()
        finally:
            if not self._injected and self.backend is not None:
                try:
                    alive = self.backend.read_bytes(self.backend.module_base(), 2) == b"MZ"
                except (OSError, ValueError, AttributeError):
                    alive = False
                if not alive:
                    self.close()

    def _has_profile(self, game: int) -> bool:
        name = self._read(game + PROFILE_OFFSET, 64)
        return name[0] != 0 and b"\x00" in name


def default_state_path() -> Path:
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser() / "hitman_blood_money_6860_state.json"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "hitman_blood_money_6860_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "hitman_blood_money_6860_state.json"


def discover_save_dirs() -> list[Path]:
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    docs: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "Personal")
                if value:
                    docs.append(Path(os.path.expandvars(str(value))))
        except OSError:
            pass
    docs.extend([home / "Documents", home / "OneDrive" / "Documents", home / "My Documents"])
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(key):
            docs.append(Path(os.environ[key]) / "Documents")
    out = [d / "Hitman Blood Money" / "Profiles" for d in docs]
    out.extend(find_steam_userdata_dirs(APPID))
    unique: list[Path] = []
    seen: set[str] = set()
    for p in out:
        k = str(p).lower()
        if k not in seen:
            seen.add(k)
            unique.append(p)
    return unique


def _load_catalog() -> dict[str, dict[str, Any]]:
    p = Path(__file__).resolve().parents[2] / "data" / "6860.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


class HitmanBloodMoneyAdapter(GameAdapter):
    appid = APPID
    title = "Hitman: Blood Money"
    short_name = "Blood Money"
    process_names = ("hitmanbloodmoney.exe",)
    default_test_slug = "01_1st_mission_complete"
    detection_status = "verified"

    def __init__(self, memory_backend: Any = None, state_path: Path | None = None) -> None:
        self.memory_poller = HitmanBloodMoneyMemoryPoller(memory_backend)
        self._announced: set[str] = set()
        self.catalog = _load_catalog()
        self.state_path = Path(state_path) if state_path is not None else default_state_path()
        self._persistent: set[str] = set()
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("unlocked"), list):
                self._persistent = {s for s in data["unlocked"] if isinstance(s, str) and s in RULES}
        except (OSError, ValueError):
            pass

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = super().save_dirs(extra_dirs)
        seen = {str(p).lower() for p in out}
        for p in discover_save_dirs():
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                out.append(p)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[tuple[float, Path]] = []
        seen: set[str] = set()

        def add(p: Path) -> None:
            try:
                if p.suffix.lower() != ".pro" or not p.is_file():
                    return
                st = p.stat()
                key = str(p).lower()
                if st.st_size != PROFILE_SIZE or key in seen:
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
                    scan(d, 3)
            except OSError:
                continue
        found.sort(key=lambda x: x[0], reverse=True)
        return [p for _, p in found]

    def load_save_file(self, path: Path) -> dict[str, Any]:
        with Path(path).open("rb") as f:
            return parse_save_bytes(f.read(PROFILE_SIZE + 1))

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            return parse_save_bytes(data)
        except (ValueError, struct.error, IndexError, TypeError):
            return None

    def _store(self) -> None:
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"unlocked": [s for s in ALL_SLUGS if s in self._persistent]}), encoding="utf-8")
            os.replace(tmp, self.state_path)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _unlocks(self, slugs: Any, source: str) -> list[tuple[str, str]]:
        selected = set(slugs) | self._persistent
        new = selected - self._persistent
        if new:
            self._persistent.update(new)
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
        return self._unlocks(evaluate(parsed), "save")

    def poll_telemetry(self) -> list[tuple[str, str]]:
        return self._unlocks(self.memory_poller.poll(), "live")

    def close(self) -> None:
        self.memory_poller.close()

    def format_save(self, parsed: dict[str, Any]) -> str:
        counts = ", ".join(
            f"{c['difficulty']} {sum(m['completed'] for m in c['missions'])}/13"
            for c in parsed["careers"]
        )
        return f"[Hitman: Blood Money: {parsed['name']}; {counts}]"


HitmanBloodMoneyAdapter.catalog = _load_catalog()
