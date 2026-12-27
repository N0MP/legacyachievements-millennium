"""LEGO Star Wars: The Complete Saga (Steam AppID 32440) save-file adapter.

Verified save rules come from lego_tcs.rs, lego_classic.rs, and Polly May's
LSWTCS_Save_Data.CT, checked against two public 100% PC saves.
All 38 achievements support live tracking; 12 also have verified save-file rules. Remote rules sync from
%LOCALAPPDATA%\\LegacyAchievements\\library\\rules\\32440.json.
"""

from __future__ import annotations

import os
import sys
import time
import struct
from pathlib import Path
from typing import Any

from . import lsw_bridge
from .base import GameAdapter, find_steam_userdata_dirs
from .offset_rules import RulesMixin, hmgr_checksum_ok, parse_int

APPID = 32440
TITLE = "LEGO Star Wars: The Complete Saga"
PROCESS_NAMES = ("legostarwarssaga.exe",)
SAVE_SIZE = 40572

# 38 live achievements (1,000 points total); 12 retain save-file fallback.
ACHIEVEMENT_CATALOG: dict[str, dict[str, Any]] = {
    'the-phantom-menace': {'title': 'The Phantom Menace', 'description': 'Finish Episode I in story mode.', 'points': 22, 'category': 'Progression', 'order': 0, 'hidden': False},
    'attack-of-the-clones': {'title': 'Attack of the Clones', 'description': 'Finish Episode II in story mode.', 'points': 22, 'category': 'Progression', 'order': 1, 'hidden': False},
    'revenge-of-the-sith': {'title': 'Revenge of the Sith', 'description': 'Finish Episode III in story mode', 'points': 22, 'category': 'Progression', 'order': 2, 'hidden': False},
    'a-new-hope': {'title': 'A New Hope', 'description': 'Finish Episode IV in story mode.', 'points': 22, 'category': 'Progression', 'order': 3, 'hidden': False},
    'the-empire-strikes-back': {'title': 'The Empire Strikes Back', 'description': 'Finish Episode V in story mode.', 'points': 22, 'category': 'Progression', 'order': 4, 'hidden': False},
    'return-of-the-jedi': {'title': 'Return of the Jedi', 'description': 'Finish Episode VI in story mode.', 'points': 22, 'category': 'Progression', 'order': 5, 'hidden': False},
    'collector': {'title': 'Collector', 'description': 'Unlock all characters.', 'points': 65, 'category': 'Collection', 'order': 6, 'hidden': False},
    'secret-master': {'title': 'Secret Master', 'description': 'Collect all available red bricks.', 'points': 65, 'category': 'Collection', 'order': 7, 'hidden': False},
    'going-for-gold': {'title': 'Going for gold', 'description': 'Collect all available Gold Bricks.', 'points': 65, 'category': 'Collection', 'order': 8, 'hidden': False},
    'mini-mayhem': {'title': 'Mini Mayhem', 'description': 'Collect all mini-kits.', 'points': 65, 'category': 'Collection', 'order': 9, 'hidden': False},
    '100': {'title': '100%', 'description': 'Complete the game to 100%', 'points': 110, 'category': 'Mastery', 'order': 10, 'hidden': False},
    'lightsaber-master': {'title': 'Lightsaber master', 'description': 'Perform 20 unblockable combo attacks.', 'points': 22, 'category': 'Challenge', 'order': 11, 'hidden': False},
    'lightsaber-defender': {'title': 'Lightsaber defender', 'description': 'Perform 200 perfect lightsaber deflections.', 'points': 22, 'category': 'Challenge', 'order': 12, 'hidden': False},
    'dodger': {'title': 'Dodger', 'description': 'Perform 200 blaster character dodges.', 'points': 22, 'category': 'Challenge', 'order': 13, 'hidden': False},
    'stormtrooper-slayer': {'title': 'Stormtrooper Slayer', 'description': 'Destroy 300 stormtroopers.', 'points': 22, 'category': 'Challenge', 'order': 14, 'hidden': False},
    'droid-slayer': {'title': 'Droid Slayer', 'description': 'Destory 300 droids.', 'points': 22, 'category': 'Challenge', 'order': 15, 'hidden': False},
    'fighter-ace': {'title': 'Fighter Ace', 'description': 'Destroy 50 TIE fighters.', 'points': 22, 'category': 'Challenge', 'order': 16, 'hidden': False},
    'yee-haw': {'title': 'Yee Haw', 'description': 'Ride all mounts types & ride-ons.', 'points': 22, 'category': 'Challenge', 'order': 17, 'hidden': False},
    'crowd-pleaser': {'title': 'Crowd Pleaser', 'description': 'Break Jar Jar 20 times.', 'points': 22, 'category': 'Secret', 'order': 18, 'hidden': True},
    'slam-dunk': {'title': 'Slam Dunk', 'description': 'Destroy 5 people with one attack (Jedi super slam).', 'points': 22, 'category': 'Challenge', 'order': 19, 'hidden': False},
    'harmless': {'title': 'Harmless?', 'description': 'Disable 5 Droidikas with R2D2.', 'points': 22, 'category': 'Challenge', 'order': 20, 'hidden': False},
    'fire-in-the-hole': {'title': 'Fire in the hole!', 'description': 'Destroy 10 characters with one thermal detonator.', 'points': 22, 'category': 'Challenge', 'order': 21, 'hidden': False},
    'disco-king': {'title': 'Disco King', 'description': 'Set off all three Discos.', 'points': 22, 'category': 'Secret', 'order': 22, 'hidden': True},
    'use-the-force-luke': {'title': 'Use the Force Luke', 'description': 'Death Star Trench Run without Firing.', 'points': 22, 'category': 'Secret', 'order': 23, 'hidden': True},
    'bar-room-brawl': {'title': 'Bar Room Brawl', 'description': 'Start a Cantina Fight with 50 casualties.', 'points': 22, 'category': 'Secret', 'order': 24, 'hidden': True},
    'lego-build-master': {'title': 'LEGO build-master', 'description': 'Make 100 Build-its throughout the game.', 'points': 22, 'category': 'Challenge', 'order': 25, 'hidden': False},
    'gopher': {'title': 'Gopher', 'description': 'Max out the stud counter.', 'points': 22, 'category': 'Challenge', 'order': 26, 'hidden': False},
    'cloud-cover': {'title': 'Cloud Cover', 'description': 'Finish Cloud City still wearing a Helmet.', 'points': 22, 'category': 'Secret', 'order': 27, 'hidden': True},
    'follower-of-fashion': {'title': 'Follower of Fashion', 'description': 'Wear Every Hat.', 'points': 22, 'category': 'Collection', 'order': 28, 'hidden': False},
    'undecided': {'title': 'Undecided.', 'description': 'Crossover: Destroy Anakin with Vader.', 'points': 10, 'category': 'Secret', 'order': 29, 'hidden': True},
    'love-is': {'title': 'Love is...', 'description': 'Crossover: Destroy Jango Fett with Boba Fett.', 'points': 10, 'category': 'Secret', 'order': 30, 'hidden': True},
    'unfaithful': {'title': 'Unfaithful', 'description': 'Crossover: Destroy The Emperor with Darth Maul.', 'points': 10, 'category': 'Secret', 'order': 31, 'hidden': True},
    'did-i-break-your-concentration': {'title': 'Did I Break your Concentration?', 'description': 'Revenge: Destroy The Emperor with Mace Windu.', 'points': 10, 'category': 'Secret', 'order': 32, 'hidden': True},
    'nobody-expects': {'title': 'Nobody Expects...', 'description': 'Revenge: Destroy The Emperor with Kit Fisto.', 'points': 10, 'category': 'Secret', 'order': 33, 'hidden': True},
    'hands-off': {'title': 'Hands Off!', 'description': 'Revenge: Destroy Anakin with Dooku.', 'points': 10, 'category': 'Secret', 'order': 34, 'hidden': True},
    'who-needs-obi-wan': {'title': 'Who needs Obi-Wan?', 'description': 'Revenge: Destroy Darth Maul with Qui-Gon.', 'points': 10, 'category': 'Secret', 'order': 35, 'hidden': True},
    'strike-me-down': {'title': 'Strike me down', 'description': 'Revenge: Destroy Darth Vader with Obi-Wan.', 'points': 10, 'category': 'Secret', 'order': 36, 'hidden': True},
    'shoot-first': {'title': 'Shoot First', 'description': 'Shoot First', 'points': 22, 'category': 'Secret', 'order': 37, 'hidden': True},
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
    detection_status = "live_and_save_verified"
    snapshot_extension = ".SavedGame"
    offsets_filename = "tcs_offsets.json"
    default_offsets = DEFAULT_OFFSETS_CONFIG

    def __init__(
        self,
        offsets_path: Path | None = None,
        *,
        live_path: Path | None = None,
        game_dirs: list[Path] | None = None,
        auto_install: bool | None = None,
    ):
        self._init_rules(offsets_path or (Path(__file__).resolve().parent / "tcs_offsets.json"))
        self._live_path = Path(live_path) if live_path is not None else None
        self._game_dirs = [Path(p) for p in game_dirs] if game_dirs is not None else None
        self.auto_install = (sys.platform == "win32") if auto_install is None else auto_install
        self._last_install: float | None = None
        self._install_status: dict[str, str] = {}
        self._live_cache_key: tuple | None = None
        self._live_cache: list[str] = []

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        # Preserve the original save fallback even if a cached remote rule set
        # is missing some of the twelve verified rules.
        cfg = dict(self.offsets_cfg)
        bundled = self._read_rules_file(self.offsets_path) or {}
        rules = dict(bundled.get("rules") or {})
        cached = cfg.get("rules") or {}
        if isinstance(cached, dict):
            for slug, rule in cached.items():
                if slug in rules and isinstance(rule, dict):
                    rules[slug] = rule
        if not parsed or not parsed.get("verified_offsets") or parsed.get("checksum_ok") is False:
            return []
        data = parsed.get("raw") or b""
        from .offset_rules import evaluate_offset_rule
        unlocks: list[tuple[str, str]] = []
        for slug, rule in rules.items():
            if slug not in ACHIEVEMENT_CATALOG or not isinstance(rule, dict) or rule.get("verified") is False:
                continue
            try:
                hit, reason = evaluate_offset_rule(data, rule)
                if hit:
                    unlocks.append((slug, reason or slug))
            except Exception:
                continue
        return unlocks

    def _ensure_bridges(self) -> None:
        if not self.auto_install:
            return
        now = time.monotonic()
        if self._last_install is not None and now - self._last_install < 60.0:
            return
        self._last_install = now
        try:
            dirs = self._game_dirs if self._game_dirs is not None else lsw_bridge.discover_game_dirs()
            running = bool(lsw_bridge._processes()) if dirs else False
            for game in dirs:
                status = lsw_bridge.install_bridge(game, running=running)
                if self._install_status.get(str(game)) != status:
                    lsw_bridge.LOG.info("LEGO Star Wars bridge %s: %s", game, status)
                    self._install_status[str(game)] = status
        except Exception as exc:
            lsw_bridge.LOG.warning("LEGO Star Wars bridge discovery skipped: %s", exc)

    def poll_telemetry(self) -> list[tuple[str, str]]:
        path = self._live_path or lsw_bridge.live_state_path()
        try:
            st = path.stat()
            key = (str(path), st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
            if key != self._live_cache_key:
                parsed = lsw_bridge.read_live_state(path, ACHIEVEMENT_CATALOG)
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
        return [(slug, "LEGO Star Wars live tracking") for slug in self._live_cache]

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

