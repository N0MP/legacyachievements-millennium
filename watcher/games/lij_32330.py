"""LEGO Indiana Jones: The Original Adventures (Steam AppID 32330) live bridge and save-file adapter.

All 49 achievements support live tracking; 24 also have verified save-file rules.
Remote rules sync from %LOCALAPPDATA%\\LegacyAchievements\\library\\rules\\32330.json.
"""

from __future__ import annotations

import os
import sys
import time
import struct
from pathlib import Path
from typing import Any

from . import lindy_bridge
from .base import GameAdapter, find_steam_userdata_dirs
from .offset_rules import RulesMixin, hmgr_checksum_ok, parse_int

APPID = 32330
TITLE = "LEGO Indiana Jones: The Original Adventures"
PROCESS_NAMES = ("legoindy.exe",)
SAVE_SIZE = 40880

# Original achievements retain their verified save-file fallback.
SAVE_ACHIEVEMENT_SLUGS = frozenset(['belloqs-staff-is-too-long', 'dont-call-me-junior', 'fortune-glory-kid', 'he-chose-poorly', 'i-had-bugs-for-lunch', 'im-making-this-up-as-i-go-along', 'its-important-marion-trust-me', 'kali-ma-will-rule-the-world', 'keep-your-eyes-shut', 'no-ticket', 'prepare-to-meet-kali', 'quit-fooling-around', 'short-round-step-on-it', 'take-the-left-tunnel', 'that-belongs-in-a-museum', 'there-is-nothing-to-fear-here', 'theyre-well-out-of-range-dad', 'this-this-is-history', 'were-not-going-in-the-boat', 'why-did-it-have-to-be-snakes', 'x-marks-the-spot', 'you-cheat-very-big', 'you-chose-wisely', 'your-mail-is-on-your-desk'])
# 49 live achievements (1,000 points total).
ACHIEVEMENT_CATALOG: dict[str, dict[str, Any]] = {
    'there-is-nothing-to-fear-here': {'title': 'There is nothing to fear here.', 'description': 'Complete the "The Lost Temple" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 0, 'hidden': False},
    'its-important-marion-trust-me': {'title': 'It’s important Marion, trust me.', 'description': 'Complete the "Into the Mountains" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 1, 'hidden': False},
    'belloqs-staff-is-too-long': {'title': "Belloq's staff is too long.", 'description': 'Complete the "City of Danger" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 2, 'hidden': False},
    'why-did-it-have-to-be-snakes': {'title': 'Why did it have to be snakes?', 'description': 'Complete the "The Well of Souls" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 3, 'hidden': False},
    'im-making-this-up-as-i-go-along': {'title': 'I’m making this up as I go along', 'description': 'Complete the "Pursing the Ark" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 4, 'hidden': False},
    'keep-your-eyes-shut': {'title': 'Keep your eyes shut!', 'description': 'Complete the "Opening the Ark" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 5, 'hidden': False},
    'short-round-step-on-it': {'title': 'Short Round, step on it!', 'description': 'Complete the "Shanghai Showdown" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 6, 'hidden': False},
    'i-had-bugs-for-lunch': {'title': 'I had bugs for lunch!', 'description': 'Complete the "Pankot Secrets" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 7, 'hidden': False},
    'kali-ma-will-rule-the-world': {'title': 'Kali Ma will rule the world!', 'description': 'Complete the "Kali\'s Temple" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 8, 'hidden': False},
    'quit-fooling-around': {'title': 'Quit fooling around.', 'description': 'Complete the "Free The Slaves" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 9, 'hidden': False},
    'take-the-left-tunnel': {'title': 'Take the left tunnel!', 'description': 'Complete the "Escape the Mines" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 10, 'hidden': False},
    'prepare-to-meet-kali': {'title': 'Prepare to meet Kali!', 'description': 'Complete the "Battle on the Bridge" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 11, 'hidden': False},
    'x-marks-the-spot': {'title': 'X marks the spot!', 'description': 'Complete the "The Hunt for Sir Richard" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 12, 'hidden': False},
    'dont-call-me-junior': {'title': "DON'T call me Junior!", 'description': 'Complete the "Castle Rescue" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 13, 'hidden': False},
    'were-not-going-in-the-boat': {'title': 'We’re not going in the boat?', 'description': 'Complete the "Motorcycle Escape" level in Story Mode', 'points': 10, 'category': 'Progression', 'order': 14, 'hidden': False},
    'no-ticket': {'title': 'No ticket.', 'description': 'Complete the "Trouble in the Sky" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 15, 'hidden': False},
    'theyre-well-out-of-range-dad': {'title': 'They’re well out of range dad.', 'description': 'Complete the "Desert Ambush" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 16, 'hidden': False},
    'he-chose-poorly': {'title': 'He chose... poorly.', 'description': 'Complete the "Temple of the Grail" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 17, 'hidden': False},
    'that-belongs-in-a-museum': {'title': 'That belongs in a museum!', 'description': 'Complete the "Young Indy" level in Story Mode.', 'points': 10, 'category': 'Progression', 'order': 18, 'hidden': False},
    'this-this-is-history': {'title': 'This... this is history...', 'description': 'Collect all artefacts.', 'points': 40, 'category': 'Collection', 'order': 19, 'hidden': False},
    'your-mail-is-on-your-desk': {'title': 'Your mail is on your desk.', 'description': 'Post all parcels.', 'points': 40, 'category': 'Collection', 'order': 20, 'hidden': False},
    'fortune-glory-kid': {'title': 'Fortune & glory kid.', 'description': 'Complete the game to 100%.', 'points': 120, 'category': 'Mastery', 'order': 21, 'hidden': False},
    'you-chose-wisely': {'title': 'You chose... wisely.', 'description': 'Unlock all of the available characters.', 'points': 30, 'category': 'Collection', 'order': 22, 'hidden': False},
    'you-cheat-very-big': {'title': 'You cheat very big!', 'description': 'Unlock all extras.', 'points': 30, 'category': 'Collection', 'order': 23, 'hidden': False},
    'you-will-become-a-true-believer': {'title': 'You will become a true believer.', 'description': 'Use a Thuggee Statue 20 times.', 'points': 20, 'category': 'Challenge', 'order': 24, 'hidden': False},
    'bad-dates': {'title': 'Bad dates!', 'description': 'Give 20 bananas to monkeys.', 'points': 20, 'category': 'Secret', 'order': 25, 'hidden': True},
    'what-a-cautious-fellow-i-am': {'title': 'What a cautious fellow I am.', 'description': 'Destroy 50 objects with a bazooka or other explosive device.', 'points': 20, 'category': 'Challenge', 'order': 26, 'hidden': False},
    'you-call-this-archaeology': {'title': 'You call this archaeology?', 'description': "Use a scholar character's academic ability 50 times.", 'points': 20, 'category': 'Challenge', 'order': 27, 'hidden': False},
    'the-best-digger-in-cairo': {'title': 'The best digger in Cairo.', 'description': 'Uncover 50 pieces of buried treasures using the excavation ability.', 'points': 20, 'category': 'Challenge', 'order': 28, 'hidden': False},
    'start-the-engines-jock': {'title': 'Start the engines, Jock!', 'description': "Use a mechanic character's repair ability 50 times.", 'points': 20, 'category': 'Challenge', 'order': 29, 'hidden': False},
    'how-we-say-goodbye-in-germany': {'title': 'How we say goodbye in Germany.', 'description': 'Access restricted enemy locations 50 times.', 'points': 20, 'category': 'Challenge', 'order': 30, 'hidden': False},
    'show-a-little-backbone-will-ya': {'title': 'Show a little backbone will ya?', 'description': 'Destroy 100 snakes', 'points': 20, 'category': 'Secret', 'order': 31, 'hidden': True},
    'i-step-on-fortune-cookie': {'title': 'I step on fortune cookie!', 'description': 'Destroy 50 creepy-crawlies.', 'points': 20, 'category': 'Challenge', 'order': 32, 'hidden': False},
    'i-hate-these-guys': {'title': 'I hate these guys.', 'description': 'Destroy 200 bad guys.', 'points': 20, 'category': 'Challenge', 'order': 33, 'hidden': False},
    'we-go-for-a-ride': {'title': 'We go for a ride.', 'description': 'Perform 250 whip swings in the game.', 'points': 20, 'category': 'Challenge', 'order': 34, 'hidden': False},
    'throw-me-the-idol': {'title': 'Throw me the idol.', 'description': 'Perform 150 whip grabs in the game.', 'points': 20, 'category': 'Challenge', 'order': 35, 'hidden': False},
    'i-cant-believe-what-you-did': {'title': "I can't believe what you did!", 'description': 'Disarm 100 enemies with the whip.', 'points': 20, 'category': 'Challenge', 'order': 36, 'hidden': False},
    'he-no-nuts-hes-crazy': {'title': "He no nuts. He's crazy!!", 'description': 'Smash 250 LEGO objects.', 'points': 20, 'category': 'Challenge', 'order': 37, 'hidden': False},
    'a-source-of-unspeakable-power': {'title': 'A source of unspeakable power!', 'description': 'Build 250 LEGO objects.', 'points': 20, 'category': 'Challenge', 'order': 38, 'hidden': False},
    'its-not-the-years-honey': {'title': "It's not the years honey...", 'description': 'Complete any level with out dying, without invincibility.', 'points': 40, 'category': 'Challenge', 'order': 39, 'hidden': False},
    'blow-it-up': {'title': 'Blow it up!', 'description': 'Blow up 5 enemies with 1 explosion.', 'points': 40, 'category': 'Challenge', 'order': 40, 'hidden': False},
    'thats-for-blasphemy': {'title': 'That’s for blasphemy!', 'description': 'Destroy Indy with Jones Snr.', 'points': 20, 'category': 'Secret', 'order': 41, 'hidden': True},
    'nice-try-lao-che': {'title': 'Nice try, Lao Che!', 'description': 'Destroy Lao Che with Indy.', 'points': 20, 'category': 'Secret', 'order': 42, 'hidden': True},
    'goodbye-dr-jones': {'title': 'Goodbye Dr. Jones.', 'description': 'Destroy Indy with Lao Che.', 'points': 20, 'category': 'Secret', 'order': 43, 'hidden': True},
    'got-lost-in-his-own-museum': {'title': 'Got lost in his own museum.', 'description': 'Unlock secret area in the museum.', 'points': 30, 'category': 'Secret', 'order': 44, 'hidden': True},
    'hey-you-call-him-dr-jones': {'title': 'Hey! You call him Dr. Jones!', 'description': 'Create and name a custom build character.', 'points': 20, 'category': 'Secret', 'order': 45, 'hidden': True},
    'where-forrestal-cashed-in': {'title': 'Where Forrestal cashed in.', 'description': 'Collect 1,000,000 studs in the Ancient City Level.', 'points': 30, 'category': 'Challenge', 'order': 46, 'hidden': False},
    'how-dare-you-kiss-me': {'title': 'How dare you kiss me!', 'description': 'Use your whip to kiss Marion, Willie and Elsa.', 'points': 15, 'category': 'Secret', 'order': 47, 'hidden': True},
    'oh-it-breaks-the-heart': {'title': 'Oh it breaks the heart.', 'description': 'Smash 20 LEGO objects on enemy heads.', 'points': 15, 'category': 'Challenge', 'order': 48, 'hidden': False},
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
    detection_status = "live_and_save_verified"
    snapshot_extension = ".SavedGame"
    offsets_filename = "lij_offsets.json"
    default_offsets = DEFAULT_OFFSETS_CONFIG

    def __init__(
        self,
        offsets_path: Path | None = None,
        *,
        live_path: Path | None = None,
        game_dirs: list[Path] | None = None,
        auto_install: bool | None = None,
    ):
        self._init_rules(offsets_path or (Path(__file__).resolve().parent / "lij_offsets.json"))
        self._live_path = Path(live_path) if live_path is not None else None
        self._game_dirs = [Path(p) for p in game_dirs] if game_dirs is not None else None
        self.auto_install = (sys.platform == "win32") if auto_install is None else auto_install
        self._last_install: float | None = None
        self._install_status: dict[str, str] = {}
        self._live_cache_key: tuple | None = None
        self._live_cache: list[str] = []

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        # Preserve the original save fallback even if a cached remote rule set
        # is missing some of the 24 verified rules.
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
            dirs = self._game_dirs if self._game_dirs is not None else lindy_bridge.discover_game_dirs()
            running = bool(lindy_bridge._processes()) if dirs else False
            for game in dirs:
                status = lindy_bridge.install_bridge(game, running=running)
                if self._install_status.get(str(game)) != status:
                    lindy_bridge.LOG.info("LEGO Indiana Jones bridge %s: %s", game, status)
                    self._install_status[str(game)] = status
        except Exception as exc:
            lindy_bridge.LOG.warning("LEGO Indiana Jones bridge discovery skipped: %s", exc)

    def poll_telemetry(self) -> list[tuple[str, str]]:
        path = self._live_path or lindy_bridge.live_state_path()
        try:
            st = path.stat()
            key = (str(path), st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
            if key != self._live_cache_key:
                parsed = lindy_bridge.read_live_state(path, ACHIEVEMENT_CATALOG)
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
        return [(slug, "LEGO Indiana Jones live tracking") for slug in self._live_cache]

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

