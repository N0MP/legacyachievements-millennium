r"""F.E.A.R. 2: Project Origin + Reborn DLC (Steam AppID 16450) profile-file adapter.

Pure read-only file-based adapter — zero RAM scanning required.
F.E.A.R. 2 on PC natively tracks all 58 built-in awards (including all 30 Base
single-player and all 9 Reborn DLC single-player awards) inside the unencrypted
binary profile file `Profile000.gps` (or whatever `ProfileName=` is set in
`Game.ini`) under `%USERPROFILE%\Documents\WBGames\FEAR2\<SteamID>\Profiles\`.

Binary format (verified against public 100% PC saves):
  - Header (12 bytes): uint32 version1, uint32 version2, uint32 record_count
  - Records (record_count entries): uint32 crc32_key, uint32 value_len, byte[value_len]
  - Award unlock flag key: zlib.crc32(("Achievements" + storage_name).encode("ascii"))
    -> 1-byte boolean (1 == unlocked).
"""

from __future__ import annotations

import os
import re
import struct
import zlib
from pathlib import Path
from typing import Any

from .base import GameAdapter

APPID = 16450
TITLE = "F.E.A.R. 2: Project Origin"
PROCESS_NAMES = ("fear2.exe",)

# 39 verified single-player achievements (30 Base + 9 Reborn DLC, 1,000 points exact;
# Suicidal Tendencies is 0 points per standing convention).
ACHIEVEMENT_CATALOG: dict[str, dict[str, Any]] = {
    "complete-sanctuary": {"title": "Complete: Sanctuary", "description": "Complete mission on any difficulty: Sanctuary.", "points": 20, "category": "Progression", "order": 0, "hidden": False},
    "complete-awakening": {"title": "Complete: Awakening", "description": "Complete mission on any difficulty: Awakening.", "points": 20, "category": "Progression", "order": 1, "hidden": False},
    "complete-discovery": {"title": "Complete: Discovery", "description": "Complete mission on any difficulty: Discovery.", "points": 20, "category": "Progression", "order": 2, "hidden": False},
    "complete-withdrawal": {"title": "Complete: Withdrawal", "description": "Complete mission on any difficulty: Withdrawal.", "points": 20, "category": "Progression", "order": 3, "hidden": False},
    "complete-replica": {"title": "Complete: Replica", "description": "Complete mission on any difficulty: Replica.", "points": 20, "category": "Progression", "order": 4, "hidden": False},
    "complete-ruin": {"title": "Complete: Ruin", "description": "Complete mission on any difficulty: Ruin.", "points": 20, "category": "Progression", "order": 5, "hidden": False},
    "complete-top": {"title": "Complete: Top", "description": "Complete mission on any difficulty: Top.", "points": 20, "category": "Progression", "order": 6, "hidden": False},
    "complete-elementary": {"title": "Complete: Elementary", "description": "Complete mission on any difficulty: Elementary.", "points": 20, "category": "Progression", "order": 7, "hidden": False},
    "complete-nurses-office": {"title": "Complete: Nurse's Office", "description": "Complete mission on any difficulty: Nurse's Office.", "points": 20, "category": "Progression", "order": 8, "hidden": False},
    "complete-snake-fist": {"title": "Complete: Snake Fist", "description": "Complete mission on any difficulty: Snake Fist.", "points": 20, "category": "Progression", "order": 9, "hidden": False},
    "complete-keegan": {"title": "Complete: Keegan", "description": "Complete mission on any difficulty: Keegan.", "points": 20, "category": "Progression", "order": 10, "hidden": False},
    "complete-epicenter": {"title": "Complete: Epicenter", "description": "Complete mission on any difficulty: Epicenter.", "points": 20, "category": "Progression", "order": 11, "hidden": False},
    "complete-approach": {"title": "Complete: Approach", "description": "Complete mission on any difficulty: Approach.", "points": 20, "category": "Progression", "order": 12, "hidden": False},
    "complete-climax": {"title": "Complete: Climax", "description": "Complete mission on any difficulty: Climax.", "points": 25, "category": "Progression", "order": 13, "hidden": False},
    "veteran": {"title": "Veteran", "description": "Complete all missions on the hardest difficulty.", "points": 60, "category": "Mastery", "order": 14, "hidden": False},
    "all-juiced-up": {"title": "All Juiced Up", "description": "Collect all Reflex Injectors in the campaign.", "points": 40, "category": "Collection", "order": 15, "hidden": False},
    "paparazzi": {"title": "Paparazzi", "description": "Collect 25% of the journal intelligence found throughout the campaign.", "points": 20, "category": "Collection", "order": 16, "hidden": False},
    "historian": {"title": "Historian", "description": "Collect 50% of the journal intelligence found throughout the campaign.", "points": 25, "category": "Collection", "order": 17, "hidden": False},
    "stalker": {"title": "Stalker", "description": "Collect 75% of the journal intelligence found throughout the campaign.", "points": 30, "category": "Collection", "order": 18, "hidden": False},
    "oracle": {"title": "Oracle", "description": "Collect 100% of the journal intelligence found throughout the campaign.", "points": 50, "category": "Collection", "order": 19, "hidden": False},
    "dead-eye": {"title": "Dead Eye", "description": "Headshot 10 enemies with the Sniper Rifle.", "points": 20, "category": "Combat", "order": 20, "hidden": False},
    "kiss-the-cook": {"title": "Kiss the Cook", "description": "Roast 10 enemies with the Napalm Cannon.", "points": 20, "category": "Combat", "order": 21, "hidden": False},
    "snake-fist": {"title": "Snake Fist!", "description": "Kill 10 enemies with Melee.", "points": 20, "category": "Combat", "order": 22, "hidden": False},
    "stick-around": {"title": "Stick Around", "description": "Pin 10 enemies to the wall with the Hammerhead.", "points": 20, "category": "Combat", "order": 23, "hidden": False},
    "blinding-truth": {"title": "Blinding Truth", "description": "Slice up 10 enemies with the Laser.", "points": 20, "category": "Combat", "order": 24, "hidden": False},
    "raining-men": {"title": "Raining Men", "description": "Kill 4 enemies with one Grenade.", "points": 25, "category": "Combat", "order": 25, "hidden": False},
    "deadly-ballet": {"title": "Deadly Ballet", "description": "Kill 4 enemies with one Slow-Mo use.", "points": 25, "category": "Combat", "order": 26, "hidden": False},
    "home-wrecker": {"title": "Home Wrecker", "description": "Use 50 pieces of interactable cover.", "points": 20, "category": "Combat", "order": 27, "hidden": False},
    "bank-shot": {"title": "Bank Shot", "description": "Kill 10 enemies using combat opportunities.", "points": 20, "category": "Combat", "order": 28, "hidden": False},
    "suicidal-tendencies": {"title": "Suicidal Tendencies", "description": "Kill yourself 5 times.", "points": 0, "category": "Challenge", "order": 29, "hidden": False},
    "find-paxton-fettel": {"title": "Find Paxton Fettel", "description": "Complete the Reborn campaign.", "points": 50, "category": "Progression", "order": 30, "hidden": False},
    "cut-me-some-flak": {"title": "Cut Me Some Flak", "description": "Reborn — Mission 1: Foxtrot 813: Destroy all of the helicopters.", "points": 30, "category": "Combat", "order": 31, "hidden": False},
    "foot-soldier": {"title": "Foot Soldier", "description": "Reborn — Mission 1: Foxtrot 813: Complete the level on foot without an EPA.", "points": 40, "category": "Challenge", "order": 32, "hidden": False},
    "a-maze-ing": {"title": "A-maze-ing", "description": "Reborn — Mission 2: Contact: Escape the Replica Forces without killing any Heavy Armor.", "points": 40, "category": "Challenge", "order": 33, "hidden": False},
    "batten-down-the-hatches": {"title": "Batten Down the Hatches", "description": "Reborn — Mission 3: Influence: Close all of the sewer hatches.", "points": 25, "category": "Exploration", "order": 34, "hidden": False},
    "collateral-damage": {"title": "Collateral Damage", "description": "Reborn — Mission 3: Influence: Kill an enemy with an exploding vehicle.", "points": 25, "category": "Combat", "order": 35, "hidden": False},
    "tour-de-force": {"title": "Tour de Force", "description": "Reborn — Mission 4: Rebirth: Destroy a Powered Armor unit in under thirty seconds.", "points": 35, "category": "Combat", "order": 36, "hidden": False},
    "dead-weight": {"title": "Dead Weight", "description": "Reborn — Mission 4: Rebirth: Kill all fast-ropers before they hit the ground.", "points": 35, "category": "Combat", "order": 37, "hidden": False},
    "miniature-replica-soldier": {"title": "Miniature Replica Soldier!", "description": "Reborn — Crank up the 'Miniature Replica Soldier' theme song.", "points": 20, "category": "Exploration", "order": 38, "hidden": False},
}

# (slug, storage_record_name, flag_crc32, counter_crc32_or_None, is_dlc)
AWARD_DEFINITIONS: tuple[tuple[str, str, int, int | None, bool], ...] = (
    ("complete-sanctuary", "PCACH_Mission_01", 0xBA8AA9C2, 0x8149EE26, False),
    ("complete-awakening", "PCACH_Mission_02", 0x2383F878, 0x6F478F0A, False),
    ("complete-discovery", "PCACH_Mission_03", 0x5484C8EE, 0xF1231AA9, False),
    ("complete-withdrawal", "PCACH_Mission_04", 0xCAE05D4D, 0xDE45D7AF, False),
    ("complete-replica", "PCACH_Mission_05", 0xBDE76DDB, 0x86242A3F, False),
    ("complete-ruin", "PCACH_Mission_06", 0x24EE3C61, 0x1F2D7B85, False),
    ("complete-top", "PCACH_Mission_07", 0x53E90CF7, 0x682A4B13, False),
    ("complete-elementary", "PCACH_Mission_08", 0xC3561166, 0x8F926614, False),
    ("complete-nurses-office", "PCACH_Mission_09", 0xB45121F0, 0xEF55EFF1, False),
    ("complete-snake-fist", "PCACH_Mission_10", 0xD496A815, 0x9852DF67, False),
    ("complete-keegan", "PCACH_Mission_11", 0xA3919883, 0xE8382BE8, False),
    ("complete-epicenter", "PCACH_Mission_12", 0x3A98C939, 0x9F3F1B7E, False),
    ("complete-approach", "PCACH_Mission_13", 0x4D9FF9AF, 0x06364AC4, False),
    ("complete-climax", "PCACH_Mission_14", 0xD3FB6C0C, 0xE18E67C3, False),
    ("veteran", "PCACH_Mission_CompleteAll", 0x7BFD246B, 0xC730213F, False),
    ("all-juiced-up", "PCACH_Collect_SlowMo", 0x1C3CE106, 0x6128C185, False),
    ("paparazzi", "PCACH_Collect_Journals_25", 0x9E11CC1F, 0x49DBA574, False),
    ("historian", "PCACH_Collect_Journals_50", 0xA13AAE57, 0x76F0C73C, False),
    ("stalker", "PCACH_Collect_Journals_75", 0xE366385A, 0x34AC5131, False),
    ("oracle", "PCACH_Collect_Journals_100", 0x067C8904, 0x6BA25A18, False),
    ("dead-eye", "PCACH_SniperHeadshots", 0xC77FFF65, 0xB3B339DF, False),
    ("kiss-the-cook", "PCACH_FlameThrowerKills", 0xA7949D26, 0xCBB9C85D, False),
    ("snake-fist", "PCACH_MeleeKills", 0x8B8EC88E, 0xB04D8F6A, False),
    ("stick-around", "PCACH_NailGunKills", 0xF1A0D281, 0x230A0B99, False),
    ("blinding-truth", "PCACH_LaserKills", 0x82E8E318, 0xB92BA4FC, False),
    ("raining-men", "PCACH_GrenadeKills", 0xFBA08EBA, 0x290A57A2, False),
    ("deadly-ballet", "PCACH_SlowMoKills", 0x37E99363, 0x90B57645, False),
    ("home-wrecker", "PCACH_CoverUse", 0xA1486D4E, 0xA1EC0B24, False),
    ("bank-shot", "PCACH_CombatOppKills", 0xAAA8D19E, 0xD7BCF11D, False),
    ("suicidal-tendencies", "PCACH_Suicides", 0x296085B4, 0x29C4E3DE, False),
    ("find-paxton-fettel", "PC_DLC_ACH_Complete", 0x455EE76B, None, True),
    ("cut-me-some-flak", "PC_DLC_ACH_AllHelicopters", 0xEBC2E8F9, None, True),
    ("foot-soldier", "PC_DLC_ACH_NoEPA", 0x4A96C1E2, None, True),
    ("a-maze-ing", "PC_DLC_ACH_NoHeavyArmor", 0x0A773C3E, None, True),
    ("batten-down-the-hatches", "PC_DLC_ACH_Hatches", 0x00ED6B19, None, True),
    ("collateral-damage", "PC_DLC_ACH_Turret", 0xE4E452D3, None, True),
    ("tour-de-force", "PC_DLC_ACH_EPAWeaponKill", 0xB27B5398, None, True),
    ("dead-weight", "PC_DLC_ACH_FastRopers", 0x658C5713, None, True),
    ("miniature-replica-soldier", "PC_DLC_ACH_Song", 0x2AB00427, None, True),
)


def _crc32_key(storage_name: str) -> int:
    return zlib.crc32(("Achievements" + storage_name).encode("ascii")) & 0xFFFFFFFF


# Sanity verify CRC table at import time
for _slug, _storage, _expected_crc, _counter_crc, _is_dlc in AWARD_DEFINITIONS:
    assert _crc32_key(_storage) == _expected_crc, f"CRC mismatch for {_storage}"


def _read_profile_name_from_ini(ini_path: Path) -> str | None:
    """Parse ProfileName=... from FEAR2 Game.ini if present."""
    try:
        text = ini_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    m = re.search(r"(?im)^\s*ProfileName\s*=\s*([^\r\n;#]+)", text)
    if not m:
        return None
    name = m.group(1).strip().strip('"').strip("'")
    return name or None


def parse_gps_profile(data: bytes) -> dict[str, Any] | None:
    """Safely parse a F.E.A.R. 2 .gps binary profile file.

    Returns None on empty, truncated, or malformed data (e.g. mid-write) so the
    watcher simply retries cleanly on the next poll tick without crashing.
    """
    if not data or len(data) < 12:
        return None
    try:
        version1, version2, record_count = struct.unpack_from("<III", data, 0)
    except struct.error:
        return None

    # Reject clearly bogus headers / partial writes
    if record_count == 0 or record_count > 10000:
        return None

    records: dict[int, bytes] = {}
    offset = 12
    total_len = len(data)
    for _ in range(record_count):
        if offset + 8 > total_len:
            return None
        crc_key, val_len = struct.unpack_from("<II", data, offset)
        offset += 8
        if val_len > 1024 * 1024 or offset + val_len > total_len:
            return None
        records[crc_key] = data[offset : offset + val_len]
        offset += val_len

    unlocked_slugs: list[str] = []
    unlocked_flags: dict[str, bool] = {}
    counters: dict[str, int] = {}

    for slug, storage, flag_crc, counter_crc, _is_dlc in AWARD_DEFINITIONS:
        raw_flag = records.get(flag_crc)
        is_unlocked = bool(raw_flag and len(raw_flag) >= 1 and raw_flag[0] == 1)
        unlocked_flags[slug] = is_unlocked
        if is_unlocked:
            unlocked_slugs.append(slug)
        if counter_crc is not None:
            raw_cnt = records.get(counter_crc)
            if raw_cnt and len(raw_cnt) == 4:
                counters[slug] = struct.unpack_from("<I", raw_cnt, 0)[0]

    return {
        "version1": version1,
        "version2": version2,
        "record_count": record_count,
        "bytes_parsed": offset,
        "total_bytes": total_len,
        "unlocked_slugs": unlocked_slugs,
        "unlocked_flags": unlocked_flags,
        "counters": counters,
    }


class Fear2Adapter(GameAdapter):
    appid = APPID
    title = TITLE
    short_name = "fear2"
    process_names = PROCESS_NAMES
    default_test_slug = "complete-sanctuary"
    catalog = ACHIEVEMENT_CATALOG
    detection_status = "verified"

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        """Return candidate FEAR2 root/profile directories."""
        candidates: list[Path] = []
        seen: set[str] = set()

        def _add(p: Path) -> None:
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                candidates.append(p)

        for p in super().save_dirs(extra_dirs):
            _add(p)

        userprofile = os.environ.get("USERPROFILE", "")
        if userprofile:
            up = Path(userprofile)
            for base in (
                up / "Documents" / "WBGames" / "FEAR2",
                up / "OneDrive" / "Documents" / "WBGames" / "FEAR2",
            ):
                _add(base)
        else:
            # Cross-platform fallback for non-Windows environments / tests
            home_docs = Path.home() / "Documents" / "WBGames" / "FEAR2"
            _add(home_docs)

        public_dir = os.environ.get("PUBLIC", r"C:\Users\Public")
        if public_dir:
            _add(Path(public_dir) / "Documents" / "WBGames" / "FEAR2")

        return candidates

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        r"""Discover .gps profile files across Steam and non-Steam FEAR2 layouts.

        Supports:
          - %USERPROFILE%\Documents\WBGames\FEAR2\<SteamID>\Profiles\*.gps
          - %USERPROFILE%\Documents\WBGames\FEAR2\Profiles\*.gps
          - Direct profile directory passed via save_dirs config
        Reads Game.ini's ProfileName= when present to prioritize the active profile
        (defaulting to Profile000.gps).
        """
        found: list[Path] = []
        seen: set[str] = set()

        def _add_file(p: Path) -> None:
            if not p.is_file():
                return
            try:
                key = str(p.resolve()).lower()
            except OSError:
                key = str(p).lower()
            if key not in seen:
                seen.add(key)
                found.append(p)

        def _scan_profile_dir(profiles_dir: Path, ini_parent: Path | None) -> None:
            if not profiles_dir.is_dir():
                return
            preferred = "Profile000"
            if ini_parent is not None:
                ini_name = _read_profile_name_from_ini(ini_parent / "Game.ini")
                if ini_name:
                    preferred = ini_name
            pref_file = profiles_dir / (preferred if preferred.lower().endswith(".gps") else f"{preferred}.gps")
            if pref_file.is_file():
                _add_file(pref_file)
            try:
                for p in sorted(profiles_dir.glob("*.gps")):
                    _add_file(p)
            except OSError:
                pass

        for root in self.save_dirs(extra_dirs):
            if not root.exists():
                continue
            if root.is_file() and root.suffix.lower() == ".gps":
                _add_file(root)
                continue
            if not root.is_dir():
                continue
            # Case 1: root itself contains *.gps (e.g. user pointed directly at Profiles/)
            if any(root.glob("*.gps")):
                _scan_profile_dir(root, root.parent)
            # Case 2: non-Steam layout -> root/Profiles/*.gps
            if (root / "Profiles").is_dir():
                _scan_profile_dir(root / "Profiles", root)
            # Case 3: Steam layout -> root/<SteamID>/Profiles/*.gps
            try:
                for child in sorted(root.iterdir()):
                    if child.is_dir() and (child / "Profiles").is_dir():
                        _scan_profile_dir(child / "Profiles", child)
            except OSError:
                pass

        return found

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        return parse_gps_profile(data)

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed:
            return []
        flags = parsed.get("unlocked_flags") or {}
        out: list[tuple[str, str]] = []
        for slug, storage, _flag_crc, _counter_crc, is_dlc in AWARD_DEFINITIONS:
            if flags.get(slug):
                tag = "Reborn DLC award" if is_dlc else "Campaign award"
                out.append((slug, f"{tag} unlocked in profile ({storage})"))
        return out

    def format_save(self, parsed: dict[str, Any]) -> str:
        unlocked = parsed.get("unlocked_slugs") or []
        base_cnt = sum(1 for slug, _, _, _, is_dlc in AWARD_DEFINITIONS if not is_dlc and slug in unlocked)
        dlc_cnt = sum(1 for slug, _, _, _, is_dlc in AWARD_DEFINITIONS if is_dlc and slug in unlocked)
        return (
            f"FEAR2 .gps v{parsed.get('version1')}.{parsed.get('version2')} "
            f"({parsed.get('record_count')} records): "
            f"{len(unlocked)}/39 SP awards unlocked ({base_cnt}/30 Base, {dlc_cnt}/9 Reborn)"
        )
