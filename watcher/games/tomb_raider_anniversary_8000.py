r"""Tomb Raider: Anniversary (Steam AppID 8000) adapter.

Live WINMM bridge state from %LOCALAPPDATA%\LegacyAchievements\tra_live_state.json,
with read-only fallback to PC save files under:
  Documents\Eidos\Tomb Raider - Anniversary\<Profile>\*.TRAProfile
  Documents\Eidos\Tomb Raider - Anniversary\<Profile>\*.TRASave

Format verified against 16 sequential PC .TRAProfile files (Croft Manor through
Final Conflict and 100% Time Trials) and 80+ per-checkpoint .TRASave files.
"""

from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Any

try:
    from .base import GameAdapter
except ImportError:  # pragma: no cover - standalone staging import fallback
    import importlib.util as _ilu
    _base_path = Path("/workspace/legacyachievements-millennium/legacyachievements/watcher/games/base.py")
    _spec = _ilu.spec_from_file_location("_la_games_base", _base_path)
    _mod = _ilu.module_from_spec(_spec)
    assert _spec and _spec.loader
    _spec.loader.exec_module(_mod)
    GameAdapter = _mod.GameAdapter

try:
    from . import tra_bridge
except ImportError:  # standalone staging
    import importlib.util as _bridge_ilu
    _bridge_spec = _bridge_ilu.spec_from_file_location("_tra_bridge", Path(__file__).with_name("tra_bridge.py"))
    tra_bridge = _bridge_ilu.module_from_spec(_bridge_spec)
    assert _bridge_spec and _bridge_spec.loader
    _bridge_spec.loader.exec_module(tra_bridge)

APPID = 8000
MAGIC_U16 = 0x0C29
PROFILE_MIN_SIZE = 0x0354
SAVE_MIN_SIZE = 0x0A00

# 20 level/chapter entries in .TRAProfile starting at 0x164, stride 0x18 (24 bytes):
# <BBBBIIIII -> (reserved, artifacts, relics, completed, time_trial_done, t2, t3, t4, t5)
PROFILE_LEVEL_TABLE_OFFSET = 0x164
PROFILE_LEVEL_STRIDE = 0x18
PROFILE_LEVEL_NAMES: tuple[str, ...] = (
    "summary_croft_manor",   # 0  @ 0x164
    "summary_peru",          # 1  @ 0x17C
    "summary_greece",        # 2  @ 0x194
    "summary_egypt",         # 3  @ 0x1AC
    "summary_lost_island",   # 4  @ 0x1C4
    "croft_manor",           # 5  @ 0x1DC
    "mountain_caves",        # 6  @ 0x1F4
    "city_of_vilcabamba",    # 7  @ 0x20C
    "the_lost_valley",       # 8  @ 0x224
    "tomb_of_qualopec",      # 9  @ 0x23C
    "st_francis_folly",      # 10 @ 0x254
    "the_coliseum",          # 11 @ 0x26C
    "midas_palace",          # 12 @ 0x284
    "tomb_of_tihocan",       # 13 @ 0x29C
    "temple_of_khamoon",     # 14 @ 0x2B4
    "obelisk_of_khamoon",    # 15 @ 0x2CC
    "sanctuary_of_the_scion",# 16 @ 0x2E4
    "natlas_mines",          # 17 @ 0x2FC
    "the_great_pyramid",     # 18 @ 0x314
    "final_conflict",        # 19 @ 0x32C
)

CHAPTER_LEVELS: dict[str, tuple[str, ...]] = {
    "croft_manor": ("croft_manor",),
    "peru": ("mountain_caves", "city_of_vilcabamba", "the_lost_valley", "tomb_of_qualopec"),
    "greece": ("st_francis_folly", "the_coliseum", "midas_palace", "tomb_of_tihocan"),
    "egypt": ("temple_of_khamoon", "obelisk_of_khamoon", "sanctuary_of_the_scion"),
    "lost_island": ("natlas_mines", "the_great_pyramid", "final_conflict"),
}

CHAPTER_COLLECTIBLE_TOTALS: dict[str, tuple[int, int]] = {
    "peru": (8, 2),
    "greece": (10, 2),
    "egypt": (9, 2),
    "lost_island": (9, 2),
}

DIFFICULTY_NAMES = {0: "Easy", 1: "Medium", 2: "Hard"}

CATALOG: dict[str, dict[str, Any]] = {
    "croft_manor": {
        "title": 'Croft Manor',
        "description": 'Completed all challenges in the Croft Manor.',
        "points": 25,
        "category": 'exploration',
        "hidden": True,
        "trigger_rule": {'type': 'tra_profile', 'field': 'croft_manor_completed', 'op': '==', 'value': True},
    },
    "weapon_master_iii": {
        "title": 'Weapon Master III',
        "description": 'Collect the Shotgun weapon.',
        "points": 15,
        "category": 'combat',
        "hidden": False,
        "trigger_rule": {'type': 'tra_save', 'field': 'has_shotgun', 'op': '==', 'value': True},
    },
    "weapon_master_i": {
        "title": 'Weapon Master I',
        "description": 'Collect the Magnum weapon.',
        "points": 15,
        "category": 'combat',
        "hidden": False,
        "trigger_rule": {'type': 'tra_save', 'field': 'has_magnums', 'op': '==', 'value': True},
    },
    "weapon_master_ii": {
        "title": 'Weapon Master II',
        "description": 'Collect the Uzi weapon.',
        "points": 15,
        "category": 'combat',
        "hidden": False,
        "trigger_rule": {'type': 'tra_save', 'field': 'has_uzis', 'op': '==', 'value': True},
    },
    "peruvian_tomb_raider": {
        "title": 'Peruvian Tomb Raider',
        "description": 'Collect all the artifacts and relics in Peru.',
        "points": 55,
        "category": 'collectibles',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'chapter': 'peru', 'artifacts_gte': 8, 'relics_gte': 2},
    },
    "greek_tomb_raider": {
        "title": 'Greek Tomb Raider',
        "description": 'Collect all the artifacts and relics in Greece.',
        "points": 55,
        "category": 'collectibles',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'chapter': 'greece', 'artifacts_gte': 10, 'relics_gte': 2},
    },
    "egyptian_tomb_raider": {
        "title": 'Egyptian Tomb Raider',
        "description": 'Collect all the artifacts and relics in Egypt.',
        "points": 55,
        "category": 'collectibles',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'chapter': 'egypt', 'artifacts_gte': 9, 'relics_gte': 2},
    },
    "lost_island_tomb_raider": {
        "title": 'Lost Island Tomb Raider',
        "description": 'Collect all the artifacts and relics in Lost Island.',
        "points": 55,
        "category": 'collectibles',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'chapter': 'lost_island', 'artifacts_gte': 9, 'relics_gte': 2},
    },
    "easy_game": {
        "title": 'Easy Game',
        "description": 'Complete the game on Easy difficulty.',
        "points": 25,
        "category": 'story',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'field': 'game_completed', 'min_difficulty': 0},
    },
    "medium_game": {
        "title": 'Medium Game',
        "description": 'Complete the game on Medium difficulty (includes Easy Game achievement).',
        "points": 35,
        "category": 'story',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'field': 'game_completed', 'min_difficulty': 1},
    },
    "hard_game": {
        "title": 'Hard Game',
        "description": 'Complete the game on Hard difficulty (includes Easy and Medium Game achievements).',
        "points": 60,
        "category": 'story',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'field': 'game_completed', 'min_difficulty': 2},
    },
    "croft_manor_speed_run": {
        "title": 'Croft Manor Speed Run',
        "description": 'Complete the Croft Manor Time Trial.',
        "points": 40,
        "category": 'challenge',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'chapter': 'croft_manor', 'time_trial': True},
    },
    "peruvian_speed_run": {
        "title": 'Peruvian Speed Run',
        "description": 'Complete all the Peru Time Trials.',
        "points": 40,
        "category": 'challenge',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'chapter': 'peru', 'time_trial': True},
    },
    "greek_speed_run": {
        "title": 'Greek Speed Run',
        "description": 'Complete all the Greece Time Trials.',
        "points": 40,
        "category": 'challenge',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'chapter': 'greece', 'time_trial': True},
    },
    "egyptian_speed_run": {
        "title": 'Egyptian Speed Run',
        "description": 'Complete all the Egypt Time Trials.',
        "points": 40,
        "category": 'challenge',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'chapter': 'egypt', 'time_trial': True},
    },
    "lost_island_speed_run": {
        "title": 'Lost Island Speed Run',
        "description": 'Complete all the Lost Island Time Trials.',
        "points": 40,
        "category": 'challenge',
        "hidden": False,
        "trigger_rule": {'type': 'tra_profile', 'chapter': 'lost_island', 'time_trial': True},
    },
    "iron_raider_peru": {
        "title": 'IRON Raider in Peru',
        "description": 'Complete Peru without dying.',
        "points": 50,
        "category": 'challenge',
        "hidden": False,
        "trigger_rule": {'type': 'tra_live_challenge', 'challenge': 'no_death_region', 'region': 1, 'start_level': 1, 'end_level': 4, 'start_areas': ['pu1'], 'completion_region': 2, 'completion_level': 5, 'field': 'iron_raider_peru', 'op': '==', 'value': True, 'invalidate_on': ['death', 'restore', 'time_trial', 'main_menu']},
    },
    "iron_raider_greece": {
        "title": 'IRON Raider in Greece',
        "description": 'Complete Greece without dying.',
        "points": 50,
        "category": 'challenge',
        "hidden": False,
        "trigger_rule": {'type': 'tra_live_challenge', 'challenge': 'no_death_region', 'region': 2, 'start_level': 5, 'end_level': 8, 'start_areas': ['gr1', 'cn4'], 'completion_region': 3, 'completion_level': 9, 'field': 'iron_raider_greece', 'op': '==', 'value': True, 'invalidate_on': ['death', 'restore', 'time_trial', 'main_menu']},
    },
    "iron_raider_egypt": {
        "title": 'IRON Raider in Egypt',
        "description": 'Complete Egypt without dying.',
        "points": 55,
        "category": 'challenge',
        "hidden": False,
        "trigger_rule": {'type': 'tra_live_challenge', 'challenge': 'no_death_region', 'region': 3, 'start_level': 9, 'end_level': 11, 'start_areas': ['eg1', 'cn9'], 'completion_region': 4, 'completion_level': 12, 'field': 'iron_raider_egypt', 'op': '==', 'value': True, 'invalidate_on': ['death', 'restore', 'time_trial', 'main_menu']},
    },
    "iron_raider_lost_island": {
        "title": 'IRON Raider on Lost Island',
        "description": 'Complete Lost Island without dying.',
        "points": 55,
        "category": 'challenge',
        "hidden": False,
        "trigger_rule": {'type': 'tra_live_challenge', 'challenge': 'no_death_region', 'region': 4, 'start_level': 12, 'end_level': 14, 'start_areas': ['lc1', 'cn8'], 'completion_save_flag': 64, 'field': 'iron_raider_lost_island', 'op': '==', 'value': True, 'invalidate_on': ['death', 'restore', 'time_trial', 'main_menu']},
    },
    "slayer_ii": {
        "title": 'Slayer II',
        "description": 'Defeat the Twin Centaur Bosses without dying (Greece).',
        "points": 40,
        "category": 'combat',
        "hidden": False,
        "trigger_rule": {'type': 'tra_live_challenge', 'challenge': 'no_death_boss', 'region': 2, 'level': 8, 'before_areas': ['gr18', 'gr27'], 'areas': ['gr29', 'gr30'], 'completion_region': 3, 'completion_level': 9, 'field': 'slayer_ii', 'op': '==', 'value': True, 'invalidate_on': ['death', 'restore', 'time_trial', 'main_menu']},
    },
    "slayer_iii": {
        "title": 'Slayer III',
        "description": 'Defeat the Torso Boss without dying (Lost Island).',
        "points": 40,
        "category": 'combat',
        "hidden": False,
        "trigger_rule": {'type': 'tra_live_challenge', 'challenge': 'no_death_boss', 'region': 4, 'level': 14, 'before_areas': ['lc16'], 'areas': ['lc17'], 'completion_areas': ['lc18'], 'field': 'slayer_iii', 'op': '==', 'value': True, 'invalidate_on': ['death', 'restore', 'time_trial', 'main_menu']},
    },
    "slayer_iv": {
        "title": 'Slayer IV',
        "description": 'Defeat Natla without dying (Lost Island).',
        "points": 55,
        "category": 'combat',
        "hidden": False,
        "trigger_rule": {'type': 'tra_live_challenge', 'challenge': 'no_death_boss', 'region': 4, 'level': 14, 'before_areas': ['lc19'], 'areas': ['lc20'], 'completion_save_flag': 64, 'field': 'slayer_iv', 'op': '==', 'value': True, 'invalidate_on': ['death', 'restore', 'time_trial', 'main_menu']},
    },
    "central_shaft_survivor": {
        "title": 'Central Shaft Survivor',
        "description": 'Completed the central shaft in the Lost Island without dying.',
        "points": 45,
        "category": 'challenge',
        "hidden": True,
        "trigger_rule": {'type': 'tra_live_challenge', 'challenge': 'no_death_area', 'region': 4, 'level': 13, 'before_areas': ['lc12'], 'areas': ['lc13'], 'completion_areas': ['lc14'], 'field': 'central_shaft_survivor', 'op': '==', 'value': True, 'invalidate_on': ['death', 'restore', 'time_trial', 'main_menu']},
    },
}

def parse_tra_profile(data: bytes) -> dict[str, Any] | None:
    """Parse a Tomb Raider: Anniversary .TRAProfile binary file."""
    if len(data) < PROFILE_MIN_SIZE:
        return None
    if struct.unpack_from("<H", data, 0x02)[0] != MAGIC_U16:
        return None
    # Distinguish .TRAProfile from .TRASave:
    # .TRASave has '&' padding from 0x30..0x7EC; .TRAProfile has header data at 0x30 and '&' padding starting at 0x34C.
    if data[0x30:0x38] == b"&&&&&&&&" or data[0x34C:0x354] != b"&&&&&&&&":
        return None

    game_complete_flag = bool(data[0x00] & 0x40)
    completion_pct = struct.unpack_from("<H", data, 0x08)[0]
    rewards_unlocked = struct.unpack_from("<H", data, 0x0A)[0]
    difficulty = struct.unpack_from("<I", data, 0x20)[0]
    collectibles_total = struct.unpack_from("<H", data, 0x44)[0]
    outfits_mask = struct.unpack_from("<H", data, 0x344)[0]
    final_complete_byte = data[0x347]
    relics_mask = data[0x348]

    entries: dict[str, dict[str, Any]] = {}
    for idx, name in enumerate(PROFILE_LEVEL_NAMES):
        off = PROFILE_LEVEL_TABLE_OFFSET + idx * PROFILE_LEVEL_STRIDE
        _, artifacts, relics, completed, time_trial = struct.unpack_from("<BBBBI", data, off)
        entries[name] = {
            "artifacts": artifacts,
            "relics": relics,
            "completed": bool(completed),
            "time_trial": bool(time_trial),
        }

    game_completed = (
        game_complete_flag
        or bool(final_complete_byte)
        or entries["summary_lost_island"]["completed"]
        or entries["final_conflict"]["completed"]
    )

    return {
        "kind": "profile",
        "game_completed": game_completed,
        "completion_pct": completion_pct,
        "rewards_unlocked": rewards_unlocked,
        "difficulty": difficulty,
        "difficulty_name": DIFFICULTY_NAMES.get(difficulty, f"Unknown({difficulty})"),
        "collectibles_total": collectibles_total,
        "outfits_mask": outfits_mask,
        "relics_mask": relics_mask,
        "entries": entries,
    }


def parse_tra_save(data: bytes) -> dict[str, Any] | None:
    """Parse a Tomb Raider: Anniversary .TRASave binary checkpoint file."""
    if len(data) < SAVE_MIN_SIZE:
        return None
    if struct.unpack_from("<H", data, 0x02)[0] != MAGIC_U16:
        return None
    # .TRASave has '&' padding at 0x30 and a mirrored header magic at 0x802.
    if data[0x30:0x38] != b"&&&&&&&&" or struct.unpack_from("<H", data, 0x802)[0] != MAGIC_U16:
        return None

    game_complete_flag = bool(data[0x00] & 0x40)
    completion_pct = struct.unpack_from("<H", data, 0x08)[0]
    level_code = data[0x10:0x20].split(b"\x00")[0].decode("ascii", errors="ignore")

    weapon_flags = data[0x9C8]
    shotgun_slot = data[0x9CA]
    shotgun_clip, shotgun_reserve = struct.unpack_from("<HH", data, 0x9CC)
    uzi_clip, uzi_reserve = struct.unpack_from("<HH", data, 0x9D0)
    magnum_clip, magnum_reserve = struct.unpack_from("<HH", data, 0x9D4)
    small_medipacks = data[0x9D8]
    large_medipacks = data[0x9D9]

    # Shotgun slot byte at 0x9CA is 0xFF when not owned (or stripped in Natla's Mines), 0x00 when owned.
    has_shotgun = (shotgun_slot == 0x00) or (shotgun_clip > 0)
    # Magnums (.50 Cal Pistols): bit 2 (0x04) in 0x9C8 and clip at 0x9D4.
    has_magnums = bool(weapon_flags & 0x04) or (magnum_clip > 0)
    # Uzis (Mini SMGs): bit 3 (0x08) in 0x9C8 and clip at 0x9D0.
    has_uzis = bool(weapon_flags & 0x08) or (uzi_clip > 0)

    return {
        "kind": "save",
        "game_completed": game_complete_flag,
        "completion_pct": completion_pct,
        "level_code": level_code,
        "weapon_flags": weapon_flags,
        "shotgun_slot": shotgun_slot,
        "has_shotgun": has_shotgun,
        "has_magnums": has_magnums,
        "has_uzis": has_uzis,
        "ammo": {
            "shotgun": (shotgun_clip, shotgun_reserve),
            "uzis": (uzi_clip, uzi_reserve),
            "magnums": (magnum_clip, magnum_reserve),
        },
        "medipacks": (small_medipacks, large_medipacks),
    }


class TombRaiderAnniversaryAdapter(GameAdapter):
    """LegacyAchievements adapter for Tomb Raider: Anniversary (AppID 8000)."""

    appid = APPID
    title = "Tomb Raider: Anniversary"
    short_name = "TRA"
    process_names = ("tra.exe",)
    default_test_slug = "croft_manor"
    catalog = CATALOG
    detection_status = "verified"

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        candidates: list[Path] = list(super().save_dirs(extra_dirs))
        seen = {str(p).lower() for p in candidates}

        userprofile = os.environ.get("USERPROFILE", "")
        onedrive = os.environ.get("OneDrive", "") or os.environ.get("OneDriveConsumer", "")
        roots: list[Path] = []
        if userprofile:
            up = Path(userprofile)
            roots.extend([
                up / "Documents" / "Eidos" / "Tomb Raider - Anniversary",
                up / "My Documents" / "Eidos" / "Tomb Raider - Anniversary",
                up / "OneDrive" / "Documents" / "Eidos" / "Tomb Raider - Anniversary",
            ])
        if onedrive:
            roots.append(Path(onedrive) / "Documents" / "Eidos" / "Tomb Raider - Anniversary")

        for root in roots:
            key = str(root).lower()
            if root.is_dir() and key not in seen:
                seen.add(key)
                candidates.append(root)
        return candidates

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[Path] = []
        seen: set[str] = set()
        for base in self.save_dirs(extra_dirs):
            if not base.is_dir():
                continue
            try:
                for p in base.rglob("*"):
                    if not p.is_file():
                        continue
                    ext = p.suffix.lower()
                    if ext in (".traprofile", ".trasave"):
                        key = str(p.resolve()).lower()
                        if key not in seen:
                            seen.add(key)
                            found.append(p)
            except OSError:
                continue
        found.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)
        return found

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        parsed = parse_tra_profile(data)
        if parsed is not None:
            return parsed
        return parse_tra_save(data)

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        unlocks: list[tuple[str, str]] = []
        kind = parsed.get("kind")

        if kind == "profile":
            entries = parsed["entries"]

            # Croft Manor completion
            if entries["summary_croft_manor"]["completed"] or entries["croft_manor"]["completed"]:
                unlocks.append(("croft_manor", "Croft Manor completed in .TRAProfile"))

            # Difficulty / Game completion (stacking: Hard includes Medium & Easy; Medium includes Easy)
            if parsed["game_completed"]:
                diff = parsed["difficulty"]
                unlocks.append(("easy_game", f"Game completed ({parsed['difficulty_name']})"))
                if diff >= 1:
                    unlocks.append(("medium_game", f"Game completed ({parsed['difficulty_name']})"))
                if diff >= 2:
                    unlocks.append(("hard_game", f"Game completed ({parsed['difficulty_name']})"))

            # Chapter collectibles (Artifacts + Relics)
            chapter_slugs = {
                "peru": "peruvian_tomb_raider",
                "greece": "greek_tomb_raider",
                "egypt": "egyptian_tomb_raider",
                "lost_island": "lost_island_tomb_raider",
            }
            for chap, slug in chapter_slugs.items():
                req_art, req_rel = CHAPTER_COLLECTIBLE_TOTALS[chap]
                summ = entries[f"summary_{chap}"]
                lvl_art = sum(entries[lv]["artifacts"] for lv in CHAPTER_LEVELS[chap])
                lvl_rel = sum(entries[lv]["relics"] for lv in CHAPTER_LEVELS[chap])
                art = max(summ["artifacts"], lvl_art)
                rel = max(summ["relics"], lvl_rel)
                if art >= req_art and rel >= req_rel:
                    unlocks.append((slug, f"{chap}: {art}/{req_art} artifacts, {rel}/{req_rel} relics"))

            # Time Trial Speed Runs
            tt_slugs = {
                "croft_manor": "croft_manor_speed_run",
                "peru": "peruvian_speed_run",
                "greece": "greek_speed_run",
                "egypt": "egyptian_speed_run",
                "lost_island": "lost_island_speed_run",
            }
            for chap, slug in tt_slugs.items():
                summ_tt = entries[f"summary_{chap}"]["time_trial"]
                all_lv_tt = all(entries[lv]["time_trial"] for lv in CHAPTER_LEVELS[chap])
                if summ_tt or all_lv_tt:
                    unlocks.append((slug, f"{chap} Time Trials completed"))

        elif kind == "save":
            if parsed.get("has_shotgun"):
                unlocks.append(("weapon_master_iii", f"Shotgun owned in .TRASave ({parsed['level_code']})"))
            if parsed.get("has_magnums"):
                unlocks.append(("weapon_master_i", f"Magnums (.50 Cal) owned in .TRASave ({parsed['level_code']})"))
            if parsed.get("has_uzis"):
                unlocks.append(("weapon_master_ii", f"Uzis (Mini SMGs) owned in .TRASave ({parsed['level_code']})"))

        return unlocks


    def __init__(self, bridge_path: str | Path | None = None, extra_save_dirs: list[str] | None = None) -> None:
        self.bridge_path = Path(bridge_path) if bridge_path is not None else None
        self.extra_save_dirs = list(extra_save_dirs or [])
        self._announced: set[str] = set()
        self._auto_install_started = False
        self._save_cache: dict[str, tuple[tuple[int, int], list[str]]] = {}
        self.live_status = "unavailable"

    def install_bridge(self, game_dir: str | Path | None = None) -> Path | None:
        return tra_bridge.ensure_bridge(game_dir)

    def evaluate_live_unlocks(self, doc: dict[str, Any]) -> set[str]:
        """Achievements reported by the bridge, re-derived from profile_hex and weapons."""
        found = {slug for slug in doc.get("unlocked", []) if slug in CATALOG}
        profile_hex = doc.get("profile_hex")
        if isinstance(profile_hex, str):
            try:
                raw = bytes.fromhex(profile_hex)
            except ValueError:
                raw = b""
            if len(raw) == tra_bridge.PROFILE_BYTES:
                # The bridge copies the 0x34C-byte in-memory profile; the on-disk
                # parser also checks the '&' padding that follows it.
                parsed = parse_tra_profile(raw + b"&&&&&&&&")
                if parsed is not None:
                    found.update(slug for slug, _ in self.evaluate_save_unlocks(parsed))
        weapons = doc.get("weapons")
        if isinstance(weapons, dict):
            if weapons.get("has_shotgun") is True:
                found.add("weapon_master_iii")
            if weapons.get("has_magnums") is True:
                found.add("weapon_master_i")
            if weapons.get("has_uzis") is True:
                found.add("weapon_master_ii")
        return found

    def _fallback_save_unlocks(self, extra_dirs: list[str] | None = None) -> set[str]:
        found: set[str] = set()
        dirs = self.extra_save_dirs + list(extra_dirs or [])
        seen: set[str] = set()
        for path in self.list_save_files(dirs):
            key = str(path)
            seen.add(key)
            try:
                st = path.stat()
                sig = (st.st_size, st.st_mtime_ns)
                cached = self._save_cache.get(key)
                if cached is not None and cached[0] == sig:
                    found.update(cached[1])
                    continue
                parsed = self.parse_save(path.read_bytes())
            except OSError:
                self._save_cache.pop(key, None)
                continue
            slugs = [slug for slug, _ in self.evaluate_save_unlocks(parsed)] if parsed is not None else []
            self._save_cache[key] = (sig, slugs)
            found.update(slugs)
        for key in list(self._save_cache):
            if key not in seen:
                del self._save_cache[key]
        return found

    def _emit(self, slugs: set[str], source: str) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for slug in CATALOG:
            if slug in slugs and slug not in self._announced:
                self._announced.add(slug)
                out.append((slug, f"{CATALOG[slug]['title']} [{source}]"))
        return out

    def poll_telemetry(self, extra_dirs: list[str] | None = None) -> list[tuple[str, str]]:
        """Live bridge unlocks, falling back to .TRAProfile/.TRASave files."""
        import sys
        if sys.platform == "win32" and not self._auto_install_started:
            self._auto_install_started = True
            import threading
            threading.Thread(target=self.install_bridge, name="tra-bridge-install", daemon=True).start()
        doc = tra_bridge.read_live_state_doc(self.bridge_path)
        live: set[str] = set()
        live_active = False
        if doc is not None:
            self.live_status = doc["status"]
            live = self.evaluate_live_unlocks(doc)
            hooks = doc["hooks"]
            live_active = doc["status"] == "active" and (hooks["profile"] or hooks["weapons"])
        else:
            self.live_status = "unavailable"
        out = self._emit(live, "live")
        if not live_active:
            out.extend(self._emit(self._fallback_save_unlocks(extra_dirs), "save fallback"))
        return out

    def format_save(self, parsed: dict[str, Any]) -> str:
        if parsed.get("kind") == "profile":
            entries = parsed["entries"]
            completed_lvls = sum(1 for k in PROFILE_LEVEL_NAMES[5:] if entries[k]["completed"])
            tt_lvls = sum(1 for k in PROFILE_LEVEL_NAMES[5:] if entries[k]["time_trial"])
            return (
                f"TRAProfile: {parsed['completion_pct']}% | diff={parsed['difficulty_name']} | "
                f"levels={completed_lvls}/15 | time_trials={tt_lvls}/15 | "
                f"collectibles={parsed['collectibles_total']}/52 | game_done={parsed['game_completed']}"
            )
        if parsed.get("kind") == "save":
            weapons = [
                w for w, flag in (
                    ("Shotgun", parsed["has_shotgun"]),
                    ("Magnums", parsed["has_magnums"]),
                    ("Uzis", parsed["has_uzis"]),
                ) if flag
            ]
            return (
                f"TRASave: level={parsed['level_code']} | {parsed['completion_pct']}% | "
                f"weapons={','.join(weapons) or 'Pistols'}"
            )
        return str(parsed)


ADAPTER = TombRaiderAnniversaryAdapter()
