"""LEGO Star Wars: The Complete Saga (Steam AppID 32440) save-file adapter.

Verified save rules come from lego_tcs.rs, lego_classic.rs, and Polly May's
LSWTCS_Save_Data.CT, checked against two public 100% PC saves.
All 12 active achievements have verified save-file rules. Remote rules sync from
%LOCALAPPDATA%\\LegacyAchievements\\library\\rules\\32440.json.
"""

from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Any

from .base import GameAdapter, find_steam_userdata_dirs
from .offset_rules import RulesMixin, hmgr_checksum_ok, parse_int

APPID = 32440
TITLE = "LEGO Star Wars: The Complete Saga"
PROCESS_NAMES = ("legostarwarssaga.exe",)
SAVE_SIZE = 40572

# 12 verified save-file achievements (1,000 points total).
# The 30 unimplemented achievements were set aside in v0.3.8; their original DB rows,
# points, and watcher metadata are saved in backup-v0.3.7/tcs_removed_30_achievements.json.
# All 84 original icons remain bundled for future re-adding.
ACHIEVEMENT_CATALOG: dict[str, dict[str, Any]] = {
    'the-phantom-menace': {'title': 'The Phantom Menace', 'description': 'Finish Episode I in story mode.', 'points': 45, 'category': 'Progression', 'order': 0, 'hidden': False},
    'attack-of-the-clones': {'title': 'Attack of the Clones', 'description': 'Finish Episode II in story mode.', 'points': 45, 'category': 'Progression', 'order': 1, 'hidden': False},
    'revenge-of-the-sith': {'title': 'Revenge of the Sith', 'description': 'Finish Episode III in story mode', 'points': 45, 'category': 'Progression', 'order': 2, 'hidden': False},
    'a-new-hope': {'title': 'A New Hope', 'description': 'Finish Episode IV in story mode.', 'points': 45, 'category': 'Progression', 'order': 3, 'hidden': False},
    'the-empire-strikes-back': {'title': 'The Empire Strikes Back', 'description': 'Finish Episode V in story mode.', 'points': 45, 'category': 'Progression', 'order': 4, 'hidden': False},
    'return-of-the-jedi': {'title': 'Return of the Jedi', 'description': 'Finish Episode VI in story mode.', 'points': 45, 'category': 'Progression', 'order': 5, 'hidden': False},
    'collector': {'title': 'Collector', 'description': 'Unlock all characters.', 'points': 120, 'category': 'Collection', 'order': 6, 'hidden': False},
    'secret-master': {'title': 'Secret Master', 'description': 'Collect all available red bricks.', 'points': 120, 'category': 'Collection', 'order': 7, 'hidden': False},
    'going-for-gold': {'title': 'Going for gold', 'description': 'Collect all available Gold Bricks.', 'points': 120, 'category': 'Collection', 'order': 8, 'hidden': False},
    'mini-mayhem': {'title': 'Mini Mayhem', 'description': 'Collect all mini-kits.', 'points': 120, 'category': 'Collection', 'order': 9, 'hidden': False},
    '100': {'title': '100%', 'description': 'Complete the game to 100%', 'points': 200, 'category': 'Mastery', 'order': 10, 'hidden': False},
    'gopher': {'title': 'Gopher', 'description': 'Max out the stud counter.', 'points': 50, 'category': 'Challenge', 'order': 11, 'hidden': False},
}


DEFAULT_OFFSETS_CONFIG: dict[str, Any] = {
    "format": "tcs-offsets-v1",
    "verified": False,
    "min_save_size": SAVE_SIZE,
    "save_size": SAVE_SIZE,
    "rules": {},
    "telemetry": {},
}


class LegoStarWarsTCSAdapter(RulesMixin, GameAdapter):
    appid = APPID
    title = TITLE
    short_name = "tcs"
    process_names = PROCESS_NAMES
    default_test_slug = "the-phantom-menace"
    catalog = ACHIEVEMENT_CATALOG
    detection_status = "save_verified"
    snapshot_extension = ".SavedGame"
    offsets_filename = "tcs_offsets.json"
    default_offsets = DEFAULT_OFFSETS_CONFIG

    def __init__(self, offsets_path: Path | None = None):
        self._init_rules(offsets_path or (Path(__file__).resolve().parent / "tcs_offsets.json"))

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out: list[Path] = []
        seen: set[str] = set()

        def add(p: Path) -> None:
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                out.append(p)

        for p in super().save_dirs(extra_dirs):
            add(p)
        for env_key in ("LOCALAPPDATA", "APPDATA"):
            base = os.environ.get(env_key, "")
            if not base:
                continue
            for folder in ("SavedGames", "Saved Games"):
                add(Path(base) / "LucasArts" / "LEGO Star Wars - The Complete Saga" / folder)
        for ud in find_steam_userdata_dirs(self.appid):
            add(ud)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[Path] = []
        seen: set[str] = set()
        for folder in self.save_dirs(extra_dirs):
            if not folder.is_dir():
                continue
            try:
                for p in sorted(folder.rglob("*")):
                    if not p.is_file():
                        continue
                    low = p.name.lower()
                    if "savedgame" in low and ("complete saga" in low or low.endswith(".legostarwarssavegamedata")):
                        key = str(p).lower()
                        if key not in seen:
                            seen.add(key)
                            found.append(p)
            except OSError:
                pass
        return found

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        expected = int(self.offsets_cfg.get("save_size") or SAVE_SIZE)
        if len(data) != expected or data[:4] != b"HMGR":
            return None
        checksum_ok = hmgr_checksum_ok(data)
        telemetry: dict[str, Any] = {}
        for key, raw_off in (self.offsets_cfg.get("telemetry") or {}).items():
            try:
                off = parse_int(raw_off)
                if key.endswith("_u32") and off + 4 <= len(data):
                    telemetry[key] = struct.unpack_from("<I", data, off)[0]
                elif key.endswith("_u16") and off + 2 <= len(data):
                    telemetry[key] = struct.unpack_from("<H", data, off)[0]
                elif key.endswith("_u8") and off < len(data):
                    telemetry[key] = data[off]
            except Exception:
                pass
        return {
            "size": len(data),
            "header_hex": data[:16].hex(" "),
            "verified_offsets": bool(self.offsets_cfg.get("verified")),
            "checksum_ok": checksum_ok,
            "telemetry": telemetry,
            "raw": data,
        }

