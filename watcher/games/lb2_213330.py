r"""LEGO Batman 2: DC Super Heroes (Steam AppID 213330) adapter.

Supports:
  - All 33 achievements (1,000 points) through live bridge tracking, with save-file fallback for 20 achievements
  - Automatic Windows save-file discovery (%APPDATA%\Warner Bros. Interactive Entertainment\LEGO Batman 2\SavedGames\Slot*\*.LEGOBATMAN2SAVEGAMEDATA, plus non-dot variant, %LOCALAPPDATA%, and Steam userdata)
  - Configurable offset-driven save evaluator (loads optional lb2_offsets.json next to the watcher)
  - Real-time byte & u32/f32 diff logging + standalone save inspector for fast offset calibration
"""

from __future__ import annotations

import json
import os
import struct
import sys
import time
from pathlib import Path
from typing import Any

from . import lb2_bridge
from .base import GameAdapter, find_steam_userdata_dirs

APPID = 213330
TITLE = "LEGO Batman 2: DC Super Heroes"
PROCESS_NAMES = ("legobatman2.exe",)
SAVE_EXTENSIONS = (".legobatman2savegamedata",)

# 33 live achievements (1,000 points total); 20 retain save-file fallback.
ACHIEVEMENT_CATALOG: dict[str, dict[str, Any]] = {
    'theatrical-pursuits': {'title': 'Theatrical Pursuits', 'description': 'Complete story level 1', 'points': 20, 'category': 'Progression', 'order': 0, 'hidden': False},
    'harboring-a-criminal': {'title': 'Harboring a Criminal', 'description': 'Complete story level 2', 'points': 20, 'category': 'Progression', 'order': 1, 'hidden': False},
    'arkham-asylum-antics': {'title': 'Arkham Asylum Antics', 'description': 'Complete story level 3', 'points': 20, 'category': 'Progression', 'order': 2, 'hidden': False},
    'asylum-assignment': {'title': 'Asylum Assignment', 'description': 'Complete story level 4', 'points': 20, 'category': 'Progression', 'order': 3, 'hidden': False},
    'chemical-crisis': {'title': 'Chemical Crisis', 'description': 'Complete story level 5', 'points': 20, 'category': 'Progression', 'order': 4, 'hidden': False},
    'chemical-signature': {'title': 'Chemical Signature', 'description': 'Complete story level 6', 'points': 20, 'category': 'Progression', 'order': 5, 'hidden': False},
    'unwelcome-guests': {'title': 'Unwelcome Guests', 'description': 'Complete story level 7', 'points': 20, 'category': 'Progression', 'order': 6, 'hidden': False},
    'destination-metropolis': {'title': 'Destination Metropolis', 'description': 'Complete story level 8', 'points': 20, 'category': 'Progression', 'order': 7, 'hidden': False},
    'research-and-development': {'title': 'Research and Development', 'description': 'Complete story level 9', 'points': 20, 'category': 'Progression', 'order': 8, 'hidden': False},
    'down-to-earth': {'title': 'Down to Earth', 'description': 'Complete story level 10', 'points': 20, 'category': 'Progression', 'order': 9, 'hidden': False},
    'underground-retreat': {'title': 'Underground Retreat', 'description': 'Complete story level 11', 'points': 20, 'category': 'Progression', 'order': 10, 'hidden': False},
    'the-next-president': {'title': 'The Next President', 'description': 'Complete story level 12', 'points': 20, 'category': 'Progression', 'order': 11, 'hidden': False},
    'core-instability': {'title': 'Core Instability', 'description': 'Complete story level 13', 'points': 20, 'category': 'Progression', 'order': 12, 'hidden': False},
    'tower-defiance': {'title': 'Tower Defiance', 'description': 'Complete story level 14', 'points': 20, 'category': 'Progression', 'order': 13, 'hidden': False},
    'heroes-unite': {'title': 'Heroes Unite', 'description': 'Complete story level 15', 'points': 20, 'category': 'Progression', 'order': 14, 'hidden': False},
    'city-slicker': {'title': 'City Slicker', 'description': 'Collect all the gold bricks (Single Player Only)', 'points': 60, 'category': 'Collection', 'order': 15, 'hidden': False},
    'halfway-through': {'title': 'Halfway Through', 'description': 'Get 50% (Single Player Only)', 'points': 30, 'category': 'Progression', 'order': 16, 'hidden': False},
    'the-end': {'title': 'The End', 'description': 'Get 100% (Single Player Only)', 'points': 100, 'category': 'Mastery', 'order': 17, 'hidden': False},
    'extra-extra': {'title': 'Extra! Extra!', 'description': 'Collect all the red bricks (Single Player Only)', 'points': 40, 'category': 'Collection', 'order': 18, 'hidden': False},
    'team-building': {'title': 'Team Building', 'description': 'Unlock all characters (Single Player Only)', 'points': 80, 'category': 'Collection', 'order': 19, 'hidden': False},
    'super-hero': {'title': 'Super Hero', 'description': 'Get Super Hero in all levels (Single Player Only)', 'points': 60, 'category': 'Challenge', 'order': 20, 'hidden': False},
    'my-hero': {'title': 'My Hero', 'description': 'Rescue all Citizens in Peril (Single Player Only)', 'points': 60, 'category': 'Challenge', 'order': 21, 'hidden': False},
    'justice-league': {'title': 'Justice League', 'description': 'Unlock all Justice League characters (Single Player Only)', 'points': 30, 'category': 'Collection', 'order': 22, 'hidden': False},
    'toy-gotham': {'title': 'Toy Gotham', 'description': 'Complete the Bonus level', 'points': 20, 'category': 'Progression', 'order': 23, 'hidden': False},
    'super-villain': {'title': 'Super-Villain', 'description': 'Unlock all the Bosses (Single Player Only)', 'points': 40, 'category': 'Collection', 'order': 24, 'hidden': False},
    'the-house-of-luthor': {'title': 'The House of Luthor', 'description': 'Obtain more than 10,100,000,000 Studs (Single Player Only)', 'points': 40, 'category': 'Challenge', 'order': 25, 'hidden': False},
    'girl-power': {'title': 'Girl Power', 'description': 'Unlock all female heroes and villains. (Single Player Only)', 'points': 30, 'category': 'Collection', 'order': 26, 'hidden': False},
    'test-hero': {'title': 'Test Hero', 'description': 'Test a custom character', 'points': 10, 'category': 'Challenge', 'order': 27, 'hidden': False},
    'combo-hero': {'title': 'Combo Hero', 'description': 'Do a finishing move', 'points': 10, 'category': 'Challenge', 'order': 28, 'hidden': False},
    'inferior-machines': {'title': 'Inferior Machines', 'description': 'With Brainiac, defeat any LexBot', 'points': 20, 'category': 'Secret', 'order': 29, 'hidden': False},
    'its-a-bird-its-a-plane': {'title': "It's A Bird... It's A Plane...", 'description': 'Fly with Superman', 'points': 10, 'category': 'Secret', 'order': 30, 'hidden': False},
    'green-lanterns-light': {'title': "Green Lantern's Light", 'description': 'Defeat Sinestro as Green Lantern', 'points': 30, 'category': 'Secret', 'order': 31, 'hidden': False},
    'kal-el-last-son-of-krypton': {'title': 'Kal-El Last Son of Krypton', 'description': 'Defeat Zod as Superman', 'points': 30, 'category': 'Secret', 'order': 32, 'hidden': False},
}

# Classification of how each LB2 achievement is detected:
#   "save_file" -> state persists in .LEGOBATMAN2SAVEGAMEDATA (story levels, bricks, studs, %, characters)
#   "ram_hook"  -> transient in-game action/event requiring live LEGOBatman2.exe memory hook or save-flag discovery
DETECTION_MODE: dict[str, str] = {
    # 15 Story levels (save_file)
    "theatrical-pursuits": "save_file",
    "harboring-a-criminal": "save_file",
    "arkham-asylum-antics": "save_file",
    "asylum-assignment": "save_file",
    "chemical-crisis": "save_file",
    "chemical-signature": "save_file",
    "unwelcome-guests": "save_file",
    "destination-metropolis": "save_file",
    "research-and-development": "save_file",
    "down-to-earth": "save_file",
    "underground-retreat": "save_file",
    "the-next-president": "save_file",
    "core-instability": "save_file",
    "tower-defiance": "save_file",
    "heroes-unite": "save_file",
    # Bonus level & progression/collection counters (save_file)
    "toy-gotham": "save_file",
    "city-slicker": "save_file",
    "halfway-through": "save_file",
    "the-end": "save_file",
    "extra-extra": "save_file",
    "team-building": "save_file",
    "super-hero": "save_file",
    "my-hero": "save_file",
    "justice-league": "save_file",
    "super-villain": "save_file",
    "the-house-of-luthor": "save_file",
    "girl-power": "save_file",
    # Action / event / secret achievements (ram_hook)
    "test-hero": "ram_hook",
    "minikit-hero": "ram_hook",
    "dynamic-duo": "ram_hook",
    "subway-hero": "ram_hook",
    "combo-hero": "ram_hook",
    "inferior-machines": "ram_hook",
    "its-a-bird-its-a-plane": "ram_hook",
    "green-lanterns-light": "ram_hook",
    "kal-el-last-son-of-krypton": "ram_hook",
    "gorilla-thriller": "ram_hook",
}

STORY_LEVEL_SLUGS = [
    "theatrical-pursuits",
    "harboring-a-criminal",
    "arkham-asylum-antics",
    "asylum-assignment",
    "chemical-crisis",
    "chemical-signature",
    "unwelcome-guests",
    "destination-metropolis",
    "research-and-development",
    "down-to-earth",
    "underground-retreat",
    "the-next-president",
    "core-instability",
    "tower-defiance",
    "heroes-unite",
]

# Configurable save-file offset ruleset.
# Set "verified": true in lb2_offsets.json once offsets are calibrated against a real
# .LEGOBATMAN2SAVEGAMEDATA dump from Windows (via inspect_lb2_save.bat).
# Keeping verified=False by default guarantees ZERO false-positive unlocks before calibration.
DEFAULT_OFFSETS_CONFIG: dict[str, Any] = {
    "format": "lb2-offsets-v1",
    "verified": False,
    "min_save_size": 1024,
    "rules": {
        # Example rule shapes once calibrated:
        # "theatrical-pursuits": {"type": "bit", "offset": "0x0000", "bit": 0, "label": "Story level 1 complete"},
        # "city-slicker": {"type": "u32_gte", "offset": "0x0000", "value": 250, "label": "250 Gold Bricks"},
        # "halfway-through": {"type": "f32_gte", "offset": "0x0000", "value": 50.0, "label": "50% completion"},
        # "the-end": {"type": "f32_gte", "offset": "0x0000", "value": 100.0, "label": "100% completion"},
        # "the-house-of-luthor": {"type": "u64_gte", "offset": "0x0000", "value": 10100000000, "label": "10.1B studs"},
        # "extra-extra": {"type": "bitmask_all", "offset": "0x0000", "mask": "0xFFFFF", "size": 4, "label": "All 20 Red Bricks"},
        # "my-hero": {"type": "u32_gte", "offset": "0x0000", "value": 50, "label": "50 Citizens in Peril"},
        # "super-hero": {"type": "count_bits_gte", "offset": "0x0000", "length": 4, "value": 15, "label": "Super Hero on all 15 levels"},
    },
    "telemetry": {
        # Optional offsets to display in save summary logs:
        # "studs_u64": "0x0000",
        # "gold_bricks_u32": "0x0000",
        # "red_bricks_u32": "0x0000",
        # "citizens_u32": "0x0000",
        # "completion_f32": "0x0000",
    },
}


def _parse_int(value: Any) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return int(value.strip(), 0)
    raise ValueError(f"Invalid integer value: {value!r}")


def evaluate_offset_rule(data: bytes, rule: dict[str, Any]) -> tuple[bool, str]:
    """Evaluate one declarative binary offset rule against save bytes."""
    rtype = str(rule.get("type") or "").strip().lower()
    label = str(rule.get("label") or rtype)

    if rtype in ("", "disabled", "unverified"):
        return False, ""

    if rtype == "all_of":
        sub_rules = rule.get("rules") or []
        if not isinstance(sub_rules, list) or not sub_rules:
            return False, ""
        reasons: list[str] = []
        for sub in sub_rules:
            if not isinstance(sub, dict):
                return False, ""
            if sub.get("verified") is False:
                return False, ""
            ok, reason = evaluate_offset_rule(data, sub)
            if not ok:
                return False, ""
            if reason:
                reasons.append(reason)
        return True, f"{label} ({'; '.join(reasons)})" if reasons else label

    off = _parse_int(rule["offset"])

    if rtype == "bit":
        bit = int(rule.get("bit", 0))
        if off < 0 or off >= len(data):
            return False, ""
        if (data[off] >> bit) & 1:
            return True, f"{label} (0x{off:X} bit {bit})"
        return False, ""

    if rtype == "u8_gte":
        target = _parse_int(rule["value"])
        if off < 0 or off >= len(data):
            return False, ""
        val = data[off]
        return (val >= target, f"{label} ({val}/{target})") if val >= target else (False, "")

    if rtype == "u16_gte":
        target = _parse_int(rule["value"])
        if off < 0 or off + 2 > len(data):
            return False, ""
        val = struct.unpack_from("<H", data, off)[0]
        return (val >= target, f"{label} ({val}/{target})") if val >= target else (False, "")

    if rtype == "u32_gte":
        target = _parse_int(rule["value"])
        if off < 0 or off + 4 > len(data):
            return False, ""
        val = struct.unpack_from("<I", data, off)[0]
        return (val >= target, f"{label} ({val}/{target})") if val >= target else (False, "")

    if rtype == "u64_gte":
        target = _parse_int(rule["value"])
        if off < 0 or off + 8 > len(data):
            return False, ""
        val = struct.unpack_from("<Q", data, off)[0]
        return (val >= target, f"{label} ({val:,}/{target:,})") if val >= target else (False, "")

    if rtype == "f32_gte":
        target = float(rule["value"])
        if off < 0 or off + 4 > len(data):
            return False, ""
        val = struct.unpack_from("<f", data, off)[0]
        if val != val:  # NaN
            return False, ""
        return (val >= target, f"{label} ({val:.1f}%/{target:.1f}%)") if val >= target else (False, "")

    if rtype == "bitmask_all":
        mask = _parse_int(rule["mask"])
        size = int(rule.get("size", 4))
        if off < 0 or off + size > len(data):
            return False, ""
        val = int.from_bytes(data[off : off + size], "little")
        return ((val & mask) == mask, f"{label} (0x{val:X})") if (val & mask) == mask else (False, "")

    if rtype == "count_bits_gte":
        length = int(rule.get("length", 4))
        target = _parse_int(rule["value"])
        if off < 0 or off + length > len(data):
            return False, ""
        bits = sum(bin(b).count("1") for b in data[off : off + length])
        return (bits >= target, f"{label} ({bits}/{target})") if bits >= target else (False, "")

    if rtype == "all_nonzero":
        offsets = [_parse_int(o) for o in (rule.get("offsets") or [])]
        if not offsets:
            return False, ""
        if all(0 <= o < len(data) and data[o] != 0 for o in offsets):
            return True, f"{label} ({len(offsets)}/{len(offsets)})"
        return False, ""

    return False, ""


class LegoBatman2Adapter(GameAdapter):
    appid = APPID
    title = TITLE
    short_name = "lb2"
    process_names = PROCESS_NAMES
    default_test_slug = "theatrical-pursuits"
    catalog = ACHIEVEMENT_CATALOG
    detection_status = "live_and_save_verified"

    snapshot_extension = ".LEGOBATMAN2SAVEGAMEDATA"

    def __init__(
        self,
        offsets_path: Path | None = None,
        *,
        live_path: Path | None = None,
        game_dirs: list[Path] | None = None,
        auto_install: bool | None = None,
    ):
        self._live_path = Path(live_path) if live_path is not None else None
        self._game_dirs = [Path(p) for p in game_dirs] if game_dirs is not None else None
        self.auto_install = (sys.platform == "win32") if auto_install is None else auto_install
        self._last_install: float | None = None
        self._install_status: dict[str, str] = {}
        self._live_cache_key: tuple | None = None
        self._live_cache: list[str] = []
        self.offsets_path = offsets_path or (Path(__file__).resolve().parent.parent / "lb2_offsets.json")
        # Optional synced/cached rules file (%LOCALAPPDATA%\\LegacyAchievements\\library\\rules\\213330.json).
        self.cached_rules_path: Path | None = None
        self.rules_source = "bundled"
        self._rules_signature: tuple[Any, ...] | None = None
        self.offsets_cfg: dict[str, Any] = self._load_offsets()

    @staticmethod
    def _stat_sig(path: Path | None) -> tuple[int, int] | None:
        if not path:
            return None
        try:
            st = path.stat()
            return (int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            return None

    @staticmethod
    def _read_rules_file(path: Path | None) -> dict[str, Any] | None:
        if not path or not path.is_file():
            return None
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            return None
        if not isinstance(loaded, dict):
            return None
        for key in ("rules_doc", "rulesDoc", "document", "data"):
            inner = loaded.get(key)
            if isinstance(inner, dict) and ("verified" in inner or isinstance(inner.get("rules"), dict)):
                loaded = inner
                break
        if "verified" not in loaded and not isinstance(loaded.get("rules"), dict):
            return None
        return loaded

    def set_cached_rules_path(self, path: Path | None) -> bool:
        self.cached_rules_path = Path(path) if path else None
        return self.reload_rules_if_changed(force=True)

    def reload_rules_if_changed(self, force: bool = False) -> bool:
        """Hot-reload bundled/cached rules when either file changes on disk."""
        sig = (self._stat_sig(self.offsets_path), self._stat_sig(self.cached_rules_path))
        if not force and sig == self._rules_signature:
            return False
        self._rules_signature = sig
        new_cfg, source = self._load_offsets_with_source()
        changed = force or new_cfg != self.offsets_cfg or source != self.rules_source
        self.offsets_cfg = new_cfg
        self.rules_source = source
        return changed and not force

    def rules_verified(self) -> bool:
        return bool(self.offsets_cfg.get("verified"))

    def verified_rule_counts(self) -> tuple[int, int]:
        """Return (verified_rules, unverified_rules) counts in the active ruleset."""
        rules = self.offsets_cfg.get("rules") or {}
        if not self.rules_verified():
            return (0, len(rules))
        v = 0
        u = 0
        for slug, rule in rules.items():
            if slug not in self.catalog or not isinstance(rule, dict):
                continue
            if rule.get("verified") is False or str(rule.get("type") or "").strip().lower() in ("", "disabled", "unverified"):
                u += 1
            else:
                v += 1
        return (v, u)

    def needs_calibration(self) -> bool:
        """True if top-level rules are unverified OR any rule in the active ruleset is still unverified."""
        if not self.rules_verified():
            return True
        rules = self.offsets_cfg.get("rules") or {}
        for slug, rule in rules.items():
            if slug not in self.catalog or not isinstance(rule, dict):
                continue
            if rule.get("verified") is False or str(rule.get("type") or "").strip().lower() in ("", "disabled", "unverified"):
                return True
        return False

    def _load_offsets(self) -> dict[str, Any]:
        cfg, source = self._load_offsets_with_source()
        self.rules_source = source
        self._rules_signature = (self._stat_sig(self.offsets_path), self._stat_sig(self.cached_rules_path))
        return cfg

    def _load_offsets_with_source(self) -> tuple[dict[str, Any], str]:
        bundled = self._read_rules_file(self.offsets_path)
        cached = self._read_rules_file(self.cached_rules_path)
        try:
            from calibration import choose_rules

            b_sig = self._stat_sig(self.offsets_path)
            c_sig = self._stat_sig(self.cached_rules_path)
            chosen, source = choose_rules(
                bundled,
                (b_sig[0] / 1e9) if b_sig else None,
                cached,
                (c_sig[0] / 1e9) if c_sig else None,
            )
        except Exception:
            chosen, source = (cached, "cached") if cached is not None and bundled is None else (bundled, "bundled")
        cfg = json.loads(json.dumps(DEFAULT_OFFSETS_CONFIG))
        if isinstance(chosen, dict):
            cfg.update(chosen)
        cfg["verified"] = bool(cfg.get("verified")) if not isinstance(cfg.get("verified"), str) else cfg.get("verified", "").strip().lower() in ("1", "true", "yes")
        return cfg, source

    def _ensure_bridges(self) -> None:
        if not self.auto_install:
            return
        now = time.monotonic()
        if self._last_install is not None and now - self._last_install < 60.0:
            return
        self._last_install = now
        try:
            dirs = self._game_dirs if self._game_dirs is not None else lb2_bridge.discover_game_dirs()
            running = bool(lb2_bridge._processes()) if dirs else False
            for game in dirs:
                status = lb2_bridge.install_bridge(game, running=running)
                if self._install_status.get(str(game)) != status:
                    lb2_bridge.LOG.info("LEGO Batman 2 bridge %s: %s", game, status)
                    self._install_status[str(game)] = status
        except Exception as exc:
            lb2_bridge.LOG.warning("LEGO Batman 2 bridge discovery skipped: %s", exc)

    def poll_telemetry(self) -> list[tuple[str, str]]:
        path = self._live_path or lb2_bridge.live_state_path()
        try:
            st = path.stat()
            key = (str(path), st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
            if key != self._live_cache_key:
                parsed = lb2_bridge.read_live_state(path, ACHIEVEMENT_CATALOG)
                if parsed is not None:
                    # Never revoke an unlock because a later snapshot omits it.
                    for slug in parsed:
                        if slug not in self._live_cache:
                            self._live_cache.append(slug)
                    self._live_cache_key = key
        except OSError:
            pass
        self._ensure_bridges()
        # The multi-game watcher deduplicates announcements and preserves earlier unlocks.
        return [(slug, "LEGO Batman 2 live tracking") for slug in self._live_cache]

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        candidates: list[Path] = []
        seen: set[str] = set()

        def add(p: Path) -> None:
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                candidates.append(p)

        for p in super().save_dirs(extra_dirs):
            add(p)

        for env_key in ("APPDATA", "LOCALAPPDATA"):
            base = os.environ.get(env_key, "")
            if not base:
                continue
            for vendor in (
                "Warner Bros. Interactive Entertainment",
                "Warner Bros Interactive Entertainment",
                "Warner Bros.Interactive Entertainment",
            ):
                for game_dir in ("LEGO Batman 2", "LEGOBatman2"):
                    add(Path(base) / vendor / game_dir / "SavedGames")
                    add(Path(base) / vendor / game_dir / "Saved Games")

        for ud in find_steam_userdata_dirs(self.appid):
            add(ud)

        return candidates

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
                    parent_low = p.parent.name.lower()
                    is_lb2 = (
                        any(low.endswith(ext) for ext in SAVE_EXTENSIONS)
                        or ("slot" in parent_low and not low.endswith((".txt", ".log", ".json", ".bak", ".tmp")))
                    )
                    if is_lb2:
                        key = str(p).lower()
                        if key not in seen:
                            seen.add(key)
                            found.append(p)
            except OSError:
                pass
        return found

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        min_size = int(self.offsets_cfg.get("min_save_size") or 64)
        if len(data) < min_size:
            return None
        telemetry: dict[str, Any] = {}
        t_cfg = self.offsets_cfg.get("telemetry") or {}
        for key, raw_off in t_cfg.items():
            try:
                off = _parse_int(raw_off)
                if key.endswith("_u64") and off + 8 <= len(data):
                    telemetry[key] = struct.unpack_from("<Q", data, off)[0]
                elif key.endswith("_u32") and off + 4 <= len(data):
                    telemetry[key] = struct.unpack_from("<I", data, off)[0]
                elif key.endswith("_f32") and off + 4 <= len(data):
                    telemetry[key] = round(struct.unpack_from("<f", data, off)[0], 2)
                elif key.endswith("_u8") and off < len(data):
                    telemetry[key] = data[off]
            except Exception:
                pass

        return {
            "size": len(data),
            "header_hex": data[:16].hex(" "),
            "verified_offsets": bool(self.offsets_cfg.get("verified")),
            "telemetry": telemetry,
            "raw": data,
        }

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed:
            return []
        data: bytes = parsed.get("raw") or b""
        bundled = self._read_rules_file(self.offsets_path) or {}
        rules = {
            slug: rule for slug, rule in (bundled.get("rules") or {}).items()
            if isinstance(rule, dict) and rule.get("verified") is True
        }
        cached = self.offsets_cfg.get("rules") or {}
        if parsed.get("verified_offsets") and isinstance(cached, dict):
            for slug, rule in cached.items():
                if not isinstance(rule, dict):
                    continue
                # An older or incomplete cache must not disable verified save fallback.
                if slug in rules and (rule.get("verified") is False or
                        str(rule.get("type") or "").strip().lower() in ("", "disabled", "unverified")):
                    continue
                rules[slug] = rule
        unlocks: list[tuple[str, str]] = []
        for slug, rule in rules.items():
            if slug not in ACHIEVEMENT_CATALOG or not isinstance(rule, dict):
                continue
            if rule.get("verified") is False:
                continue
            try:
                hit, reason = evaluate_offset_rule(data, rule)
                if hit:
                    unlocks.append((slug, reason or slug))
            except Exception:
                continue
        return unlocks

    def format_save(self, parsed: dict[str, Any]) -> str:
        parts = [f"size={parsed['size']} bytes", f"hdr={parsed['header_hex'][:23]}"]
        if parsed.get("verified_offsets"):
            v_cnt, u_cnt = self.verified_rule_counts()
            if u_cnt > 0:
                parts.append(f"offsets=verified ({v_cnt} live, {u_cnt} capturing diffs)")
            else:
                parts.append(f"offsets=verified ({v_cnt} live)")
        else:
            parts.append("offsets=uncalibrated (capturing save diffs automatically)")
        for k, v in (parsed.get("telemetry") or {}).items():
            parts.append(f"{k}={v}")
        return ", ".join(parts)
