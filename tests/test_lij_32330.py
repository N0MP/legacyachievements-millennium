"""LEGO Indiana Jones: The Original Adventures (32330) catalog, live bridge, and save fallback."""
from __future__ import annotations

import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(HERE.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))
sys.path.insert(0, str(HERE))

import games
import legacyachievements_watcher as watcher
from games import lindy_bridge as bridge
from games import lij_32330 as lij
from games.offset_rules import fix_hmgr_checksum
from test_morrowind_22320 import run_backend, write_live

SAVE_SLUGS = {
    "there-is-nothing-to-fear-here",
    "its-important-marion-trust-me",
    "belloqs-staff-is-too-long",
    "why-did-it-have-to-be-snakes",
    "im-making-this-up-as-i-go-along",
    "keep-your-eyes-shut",
    "short-round-step-on-it",
    "i-had-bugs-for-lunch",
    "kali-ma-will-rule-the-world",
    "quit-fooling-around",
    "take-the-left-tunnel",
    "prepare-to-meet-kali",
    "x-marks-the-spot",
    "dont-call-me-junior",
    "were-not-going-in-the-boat",
    "no-ticket",
    "theyre-well-out-of-range-dad",
    "he-chose-poorly",
    "that-belongs-in-a-museum",
    "this-this-is-history",
    "your-mail-is-on-your-desk",
    "fortune-glory-kid",
    "you-chose-wisely",
    "you-cheat-very-big",
}
LIVE_SLUGS = {
    "you-will-become-a-true-believer",
    "bad-dates",
    "what-a-cautious-fellow-i-am",
    "you-call-this-archaeology",
    "the-best-digger-in-cairo",
    "start-the-engines-jock",
    "how-we-say-goodbye-in-germany",
    "show-a-little-backbone-will-ya",
    "i-step-on-fortune-cookie",
    "i-hate-these-guys",
    "we-go-for-a-ride",
    "throw-me-the-idol",
    "i-cant-believe-what-you-did",
    "he-no-nuts-hes-crazy",
    "a-source-of-unspeakable-power",
    "its-not-the-years-honey",
    "blow-it-up",
    "thats-for-blasphemy",
    "nice-try-lao-che",
    "goodbye-dr-jones",
    "got-lost-in-his-own-museum",
    "hey-you-call-him-dr-jones",
    "where-forrestal-cashed-in",
    "how-dare-you-kiss-me",
    "oh-it-breaks-the-heart",
}
ALL = SAVE_SLUGS | LIVE_SLUGS


def state(unlocked, **extra):
    doc = {
        "format": "legacyachievements-lindy-live-v1",
        "appid": 32330,
        "bridge": "lindy_dinput8_bridge",
        "version": 1,
        "pid": 1234,
        "status": "ready",
        "unlocked": unlocked,
        "slots": {},
    }
    doc.update(extra)
    return doc


def executable(timestamp=bridge.TIMESTAMP):
    data = bytearray(512)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", data, 0x84, 0x14C)
    struct.pack_into("<I", data, 0x88, timestamp)
    return bytes(data)


class LegoIndianaJonesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="la-lindy-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "local")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.live = bridge.live_state_path()
        self.live.parent.mkdir(parents=True, exist_ok=True)
        self.adapter = lij.LegoIndianaJonesAdapter(auto_install=False)

    def write(self, doc):
        self.live.write_text(json.dumps(doc), encoding="utf-8")

    def game(self):
        game = self.root / "steam" / "steamapps" / "common" / "Custom LEGO Indiana Jones"
        game.mkdir(parents=True, exist_ok=True)
        (game / "LEGOIndy.exe").write_bytes(executable())
        (self.root / "steam" / "steamapps" / "appmanifest_32330.acf").write_text(
            '"AppState" { "appid" "32330" "installdir" "Custom LEGO Indiana Jones" }'
        )
        return game

    def test_catalog_has_49_achievements_and_1000_points(self):
        doc = json.loads((PLUGIN / "data" / "32330.json").read_text(encoding="utf-8"))
        items = doc["achievements"]
        self.assertEqual(doc["appid"], 32330)
        self.assertEqual(len(ALL), 49)
        self.assertEqual(len(SAVE_SLUGS), 24)
        self.assertEqual(len(LIVE_SLUGS), 25)
        self.assertNotIn("trouble-with-her-is-the-noise", ALL)
        self.assertEqual(len(items), 49)
        self.assertEqual({a["slug"] for a in items}, ALL)
        self.assertEqual(set(self.adapter.catalog), ALL)
        self.assertEqual(sum(a["points"] for a in items), 1000)
        self.assertEqual(sum(a["points"] for a in self.adapter.catalog.values()), 1000)
        self.assertIsInstance(games.get_adapter(32330), lij.LegoIndianaJonesAdapter)
        dll = (PLUGIN / "extras" / "lindy_dinput8_bridge.dll").read_bytes()
        self.assertIn(bridge.BRIDGE_MARKER, dll)
        self.assertEqual(bridge_pe(dll), True)
        for a in items:
            slug = a["slug"]
            self.assertEqual(a["points"], self.adapter.catalog[slug]["points"])
            rule = a["trigger_rule"]
            self.assertEqual(rule["live"]["value"], slug)
            self.assertEqual(rule["live"]["telemetry"], "lindy_live_state.json")
            self.assertEqual("save_rule" in rule, slug in SAVE_SLUGS)
            self.assertIn(slug.encode() + b"\0", dll)
            for rel in (a["icon"], a["icon_locked"]):
                icon = PLUGIN / "data" / "icons" / "32330" / rel
                data = icon.read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n", str(icon))
                self.assertLessEqual(len(data), 512 * 1024)

    def test_each_live_achievement_unlocks_individually(self):
        for slug in sorted(ALL):
            with self.subTest(slug=slug):
                adapter = lij.LegoIndianaJonesAdapter(auto_install=False)
                self.write(state([slug]))
                self.assertEqual([s for s, _ in adapter.poll_telemetry()], [slug])

    def test_live_state_parsing_and_invalid_documents(self):
        self.assertEqual(self.live, self.root / "local" / "LegacyAchievements" / "lindy_live_state.json")
        self.assertEqual(self.adapter.poll_telemetry(), [])
        raw = json.dumps(state(["you-will-become-a-true-believer", "you-will-become-a-true-believer", "unknown", 3, None, {"x": 1}, "this-this-is-history", "trouble-with-her-is-the-noise"]))
        self.assertEqual(bridge.parse_live_state(raw.encode("utf-8-sig"), ALL), ["you-will-become-a-true-believer", "this-this-is-history"])
        nested = {str(i): {"counters": {}, "progress": {}, "unlocked": {slug: i == 5 for slug in ALL}}
                  for i in range(6)}
        self.assertEqual(bridge.parse_live_state(json.dumps(state(sorted(ALL), slots=nested)), ALL), sorted(ALL))
        for bad in (
            b"", b'{"unlocked": [', b"\xff\xfe", b"[]", b"null",
            json.dumps({"unlocked": "you-will-become-a-true-believer"}),
            json.dumps({"unlocked": {"you-will-become-a-true-believer": True}}),
            json.dumps(state(["you-will-become-a-true-believer"], appid=21000)),
            json.dumps(state(["you-will-become-a-true-believer"], format="other")),
            json.dumps({"slots": {"0": {"unlocked": ["you-will-become-a-true-believer"]}}}),
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(bridge.parse_live_state(bad, ALL))

    def test_watcher_announces_live_unlocks_once_and_preserves_them(self):
        announced = []
        fake = SimpleNamespace(
            adapters={32330: self.adapter},
            unlocked_slugs={32330: {"fortune-glory-kid"}},
            args=SimpleNamespace(no_sync=True, dry_run=True),
            exports={},
        )

        def announce(appid, slug, reason, sync):
            if slug not in fake.unlocked_slugs[appid]:
                announced.append(slug)
                fake.unlocked_slugs[appid].add(slug)

        fake.announce = announce
        self.write(state(sorted(ALL - {"fortune-glory-kid"})))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(announced, [])  # Existing live state is only a baseline.
        self.write(state([]))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(announced, [])
        self.write(state(sorted(ALL - {"fortune-glory-kid"})))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(set(announced), ALL - {"fortune-glory-kid"})
        self.assertEqual(len(announced), 48)
        self.live.write_text('{"unlocked":', encoding="utf-8")
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.write(state([]))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.live.unlink()
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(fake.unlocked_slugs[32330], ALL)
        self.assertEqual(len(announced), 48)

    def test_save_file_fallback_for_original_24(self):
        rules = self.adapter.offsets_cfg["rules"]
        self.assertEqual(set(rules), SAVE_SLUGS)
        self.assertEqual(set(lij.SAVE_ACHIEVEMENT_SLUGS), SAVE_SLUGS)

        def apply(data, rule):
            kind = rule["type"]
            if kind == "all_of":
                for sub in rule["rules"]:
                    apply(data, sub)
            elif kind in ("all_eq", "all_u8_gte"):
                for off in rule["offsets"]:
                    data[int(off, 16)] = rule["value"]
            elif kind == "bit":
                data[int(rule["offset"], 16)] |= 1 << int(rule["bit"])
            else:
                fmt = {"u8_eq": "<B", "u8_gte": "<B", "u16_gte": "<H", "u32_gte": "<I"}[kind]
                struct.pack_into(fmt, data, int(rule["offset"], 16), rule["value"])

        def save(selected):
            data = bytearray(lij.SAVE_SIZE)
            data[:4] = b"HMGR"
            for slug in selected:
                apply(data, rules[slug])
            fix_hmgr_checksum(data)
            return data

        self.assertEqual(self.adapter.evaluate_save_unlocks(self.adapter.parse_save(bytes(save([])))), [])
        for slug in sorted(SAVE_SLUGS):
            with self.subTest(slug=slug):
                parsed = self.adapter.parse_save(bytes(save([slug])))
                got = {s for s, _ in self.adapter.evaluate_save_unlocks(parsed)}
                self.assertIn(slug, got)
        data = save(SAVE_SLUGS)
        self.assertEqual({s for s, _ in self.adapter.evaluate_save_unlocks(self.adapter.parse_save(bytes(data)))}, SAVE_SLUGS)

        folder = self.root / "saves"
        folder.mkdir()
        path = folder / "LEGOIndianaJones_SavedGame.SavedGame"
        path.write_bytes(data)
        announced = []
        fake = SimpleNamespace(adapters={32330: self.adapter}, cfg={}, save_state={},
                               args=SimpleNamespace(no_sync=True))
        fake.announce = lambda appid, slug, reason, sync: announced.append(slug)
        with mock.patch.object(self.adapter, "list_save_files", return_value=[path]), \
             mock.patch.object(watcher, "_extra_save_dirs", return_value=[]), \
             mock.patch.object(watcher, "log"):
            watcher.MultiGameWatcher.poll_saves(fake)
            self.assertEqual(announced, [])
            path.write_bytes(save([]))
            watcher.MultiGameWatcher.poll_saves(fake)
            self.assertEqual(announced, [])
            for slug in sorted(SAVE_SLUGS):
                candidate = self.adapter.parse_save(bytes(save([slug])))
                got = {s for s, _ in self.adapter.evaluate_save_unlocks(candidate)}
                if got == {slug}:
                    path.write_bytes(save([slug]))
                    watcher.MultiGameWatcher.poll_saves(fake)
                    self.assertEqual(announced, [slug])
                    break
            else:
                self.fail("No independent save achievement found")

        data[0x989D] ^= 0x80
        self.assertEqual(self.adapter.evaluate_save_unlocks(self.adapter.parse_save(bytes(data))), [])

        # An older or incomplete cached rule set must not remove save fallback.
        self.adapter.offsets_cfg["rules"] = {}
        parsed = self.adapter.parse_save(bytes(save(SAVE_SLUGS)))
        self.assertEqual({s for s, _ in self.adapter.evaluate_save_unlocks(parsed)}, SAVE_SLUGS)

    def test_automatic_install_discovers_steam_library(self):
        game = self.game()
        main = self.root / "main-steam"
        (main / "steamapps").mkdir(parents=True)
        secondary = str(self.root / "steam").replace("\\", "\\\\")
        (main / "steamapps" / "libraryfolders.vdf").write_text(
            '"libraryfolders" { "1" { "path" "' + secondary + '" } }'
        )
        self.assertEqual(
            [p.resolve() for p in bridge.discover_game_dirs([main])],
            [game.resolve()],
        )
        adapter = lij.LegoIndianaJonesAdapter(auto_install=True)
        with mock.patch.object(bridge, "discover_game_dirs", return_value=[game]):
            adapter.poll_telemetry()
        self.assertEqual(
            (game / "dinput8.dll").read_bytes(),
            (PLUGIN / "extras" / "lindy_dinput8_bridge.dll").read_bytes(),
        )
        self.assertEqual(bridge.install_bridge(game), "current")

    def test_install_never_overwrites_unknown_mod(self):
        game = self.game()
        target = game / "dinput8.dll"
        foreign = b"MZ third-party dinput8 mod"
        target.write_bytes(foreign)
        # Even a leftover ownership record must not authorize replacing a mod.
        (game / bridge.INSTALL_MARKER).write_text(json.dumps({
            "owner": "LegacyAchievements", "appid": 32330, "sha256": bridge._sha(foreign)
        }))
        self.assertEqual(bridge.install_bridge(game), "conflict")
        adapter = lij.LegoIndianaJonesAdapter(game_dirs=[game], auto_install=True)
        self.write(state(["you-will-become-a-true-believer"]))
        self.assertEqual([s for s, _ in adapter.poll_telemetry()], ["you-will-become-a-true-believer"])
        self.assertEqual(target.read_bytes(), foreign)
        self.assertFalse((game / "dinput8.dll.legacyachievements.bak").exists())

        target.write_bytes(b"MZ LegacyAchievements:farcry2_dinput8_bridge:v1")
        self.assertEqual(bridge.install_bridge(game), "conflict")

        target.unlink()
        other = self.root / "other.dll"
        other.write_bytes(foreign)
        try:
            target.symlink_to(other)
        except OSError:
            return
        self.assertEqual(bridge.install_bridge(game), "conflict")
        self.assertTrue(target.is_symlink())
        self.assertEqual(other.read_bytes(), foreign)

    def test_update_owned_bridge_and_skip_unsupported_game(self):
        game = self.game()
        target = game / "dinput8.dll"
        old = b"MZ old " + bridge.BRIDGE_MARKER
        target.write_bytes(old)
        self.assertEqual(bridge.install_bridge(game, running=True), "deferred")
        self.assertEqual(target.read_bytes(), old)
        self.assertEqual(bridge.install_bridge(game), "updated")
        self.assertEqual(target.read_bytes(), (PLUGIN / "extras" / "lindy_dinput8_bridge.dll").read_bytes())

        target.unlink()
        (game / "LEGOIndy.exe").write_bytes(executable(0x12345678))
        self.assertEqual(bridge.install_bridge(game), "unsupported")
        self.assertFalse(target.exists())

    def test_stale_catalog_keeps_all_achievements_and_unlocks(self):
        lib = self.root / "library-root"
        write_live(lib, 32330)
        path = lib / "library" / "games" / "32330.json"
        doc = json.loads(path.read_text())
        doc["achievements"] = [a for a in doc["achievements"] if a["slug"] in SAVE_SLUGS]
        doc["achievements"][0].update(unlocked=True, unlocked_at=123, points=45)
        path.write_text(json.dumps(doc))
        exp = SimpleNamespace(cfg={}, appid=32330, adapter=self.adapter, unlocked={})
        with mock.patch.object(watcher, "user_library_dir", return_value=lib / "library"):
            self.assertTrue(watcher.apply_live_catalog(exp))
        self.assertEqual(set(self.adapter.catalog), ALL)
        self.assertEqual(sum(a["points"] for a in self.adapter.catalog.values()), 1000)
        self.assertIn(doc["achievements"][0]["slug"], exp.unlocked)

    @unittest.skipUnless(shutil.which("lua"), "Lua is required")
    def test_bundled_and_cached_catalogs_stay_under_ipc_limit(self):
        limit = 8 * 1024 * 1024
        for mode in ("bundled", "live", "stale"):
            with self.subTest(mode=mode):
                root = self.root / mode
                root.mkdir()
                if mode != "bundled":
                    write_live(root, 32330)
                if mode == "stale":
                    path = root / "library" / "games" / "32330.json"
                    doc = json.loads(path.read_text())
                    doc["achievements"] = [a for a in doc["achievements"] if a["slug"] in SAVE_SLUGS]
                    path.write_text(json.dumps(doc))
                row = run_backend(root, [32330])[0]
                self.assertTrue(row["ok"], row)
                self.assertEqual(row["source"], "bundled" if mode == "bundled" else "live")
                self.assertEqual(row["count"], 49)
                self.assertEqual(row["points"], 1000)
                self.assertLess(row["bytes"], limit)
                self.assertLess(row["bytes"], 256 * 1024)
                self.assertFalse(row.get("embedded"), row)
                self.assertEqual(row["icons"], 49)
                self.assertEqual(row["missing_icons"], 0)
                self.assertNotIn("icon_error", row)
                self.assertLess(row["max_batch"], limit)

    def test_version(self):
        self.assertEqual(json.loads((PLUGIN / "plugin.json").read_text())["version"], "0.48.0")
        self.assertEqual(watcher.WATCHER_VERSION, "0.48.0")


def bridge_pe(data):
    off = struct.unpack_from("<I", data, 0x3C)[0]
    return data[:2] == b"MZ" and data[off:off + 4] == b"PE\0\0" and struct.unpack_from("<H", data, off + 4)[0] == 0x14C


if __name__ == "__main__":
    unittest.main()
