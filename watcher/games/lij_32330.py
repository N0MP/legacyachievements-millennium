"""LEGO Indiana Jones: The Original Adventures (Steam AppID 32330) save-file adapter.

All 24 active achievements have verified save-file rules.
Remote rules sync from %LOCALAPPDATA%\\LegacyAchievements\\library\\rules\\32330.json.
"""

from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Any

from .base import GameAdapter, find_steam_userdata_dirs
from .offset_rules import RulesMixin, hmgr_checksum_ok, parse_int

APPID = 32330
TITLE = "LEGO Indiana Jones: The Original Adventures"
PROCESS_NAMES = ("legoindy.exe",)
SAVE_SIZE = 40880

# 24 verified save-file achievements (1,000 points total).
# The 26 unimplemented achievements were set aside in v0.3.9; their original DB rows,
# points, and watcher metadata are saved in backup-v0.3.8/lij_removed_26_achievements.json.
# All 100 original icons remain bundled for future re-adding.
ACHIEVEMENT_CATALOG: dict[str, dict[str, Any]] = {
    'this-this-is-history': {'title': 'This... this is history...', 'description': 'Collect all artefacts.', 'points': 100, 'category': 'Collection', 'order': 0, 'hidden': False},
    'your-mail-is-on-your-desk': {'title': 'Your mail is on your desk.', 'description': 'Post all parcels.', 'points': 100, 'category': 'Collection', 'order': 1, 'hidden': False},
    'fortune-glory-kid': {'title': 'Fortune & glory kid.', 'description': 'Complete the game to 100%.', 'points': 125, 'category': 'Mastery', 'order': 2, 'hidden': False},
    'you-chose-wisely': {'title': 'You chose... wisely.', 'description': 'Unlock all of the available characters.', 'points': 100, 'category': 'Collection', 'order': 3, 'hidden': False},
    'there-is-nothing-to-fear-here': {'title': 'There is nothing to fear here.', 'description': 'Complete the "The Lost Temple" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 4, 'hidden': False},
    'its-important-marion-trust-me': {'title': 'It’s important Marion, trust me.', 'description': 'Complete the "Into the Mountains" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 5, 'hidden': False},
    'belloqs-staff-is-too-long': {'title': "Belloq's staff is too long.", 'description': 'Complete the "City of Danger" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 6, 'hidden': False},
    'why-did-it-have-to-be-snakes': {'title': 'Why did it have to be snakes?', 'description': 'Complete the "The Well of Souls" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 7, 'hidden': False},
    'im-making-this-up-as-i-go-along': {'title': 'I’m making this up as I go along', 'description': 'Complete the "Pursing the Ark" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 8, 'hidden': False},
    'keep-your-eyes-shut': {'title': 'Keep your eyes shut!', 'description': 'Complete the "Opening the Ark" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 9, 'hidden': False},
    'short-round-step-on-it': {'title': 'Short Round, step on it!', 'description': 'Complete the "Shanghai Showdown" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 10, 'hidden': False},
    'i-had-bugs-for-lunch': {'title': 'I had bugs for lunch!', 'description': 'Complete the "Pankot Secrets" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 11, 'hidden': False},
    'kali-ma-will-rule-the-world': {'title': 'Kali Ma will rule the world!', 'description': 'Complete the "Kali\'s Temple" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 12, 'hidden': False},
    'quit-fooling-around': {'title': 'Quit fooling around.', 'description': 'Complete the "Free The Slaves" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 13, 'hidden': False},
    'take-the-left-tunnel': {'title': 'Take the left tunnel!', 'description': 'Complete the "Escape the Mines" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 14, 'hidden': False},
    'prepare-to-meet-kali': {'title': 'Prepare to meet Kali!', 'description': 'Complete the "Battle on the Bridge" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 15, 'hidden': False},
    'x-marks-the-spot': {'title': 'X marks the spot!', 'description': 'Complete the "The Hunt for Sir Richard" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 16, 'hidden': False},
    'dont-call-me-junior': {'title': "DON'T call me Junior!", 'description': 'Complete the "Castle Rescue" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 17, 'hidden': False},
    'were-not-going-in-the-boat': {'title': 'We’re not going in the boat?', 'description': 'Complete the "Motorcycle Escape" level in Story Mode', 'points': 25, 'category': 'Progression', 'order': 18, 'hidden': False},
    'no-ticket': {'title': 'No ticket.', 'description': 'Complete the "Trouble in the Sky" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 19, 'hidden': False},
    'theyre-well-out-of-range-dad': {'title': 'They’re well out of range dad.', 'description': 'Complete the "Desert Ambush" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 20, 'hidden': False},
    'he-chose-poorly': {'title': 'He chose... poorly.', 'description': 'Complete the "Temple of the Grail" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 21, 'hidden': False},
    'that-belongs-in-a-museum': {'title': 'That belongs in a museum!', 'description': 'Complete the "Young Indy" level in Story Mode.', 'points': 25, 'category': 'Progression', 'order': 22, 'hidden': False},
    'you-cheat-very-big': {'title': 'You cheat very big!', 'description': 'Unlock all extras.', 'points': 100, 'category': 'Collection', 'order': 23, 'hidden': False},
}


DEFAULT_OFFSETS_CONFIG: dict[str, Any] = {
    "format": "lij-offsets-v1",
    "verified": False,
    "min_save_size": SAVE_SIZE,
    "save_size": SAVE_SIZE,
    "rules": {},
    "telemetry": {},
}


class LegoIndianaJonesAdapter(RulesMixin, GameAdapter):
    appid = APPID
    title = TITLE
    short_name = "lij"
    process_names = PROCESS_NAMES
    default_test_slug = "fortune-glory-kid"
    catalog = ACHIEVEMENT_CATALOG
    detection_status = "save_verified"
    snapshot_extension = ".SavedGame"
    offsets_filename = "lij_offsets.json"
    default_offsets = DEFAULT_OFFSETS_CONFIG

    def __init__(self, offsets_path: Path | None = None):
        self._init_rules(offsets_path or (Path(__file__).resolve().parent / "lij_offsets.json"))

    def _load_offsets_with_source(self) -> tuple[dict[str, Any], str]:
        cfg, source = super()._load_offsets_with_source()
        if source != "cached":
            return cfg, source
        # Older cached rule files may still disable achievements verified in v0.3.9.
        bundled = self._read_rules_file(self.offsets_path) or {}
        bundled_rules = bundled.get("rules") or {}
        cached_rules = cfg.get("rules") or {}
        merged: dict[str, Any] = {}
        for slug in self.catalog:
            rule = cached_rules.get(slug)
            if (not isinstance(rule, dict) or self._rule_is_unverified(rule)) and bundled.get("verified"):
                fallback = bundled_rules.get(slug)
                if isinstance(fallback, dict) and not self._rule_is_unverified(fallback):
                    rule = fallback
            if isinstance(rule, dict):
                merged[slug] = rule
        cfg["rules"] = merged
        return cfg, source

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
                add(Path(base) / "LucasArts" / "LEGOIndianaJones" / folder)
                add(Path(base) / "LucasArts" / "LEGO Indiana Jones" / folder)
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
                    if "legoindianajones_savedgame" in low or low.endswith(".legoindianajonessavegamedata"):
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

