"""LEGO Batman: The Videogame (21000) catalog, live bridge, and save fallback."""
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
import lego_batman_watcher as legacy
from games import lb1_bridge as bridge
from games import lb1_21000 as lb1
from test_morrowind_22320 import run_backend, write_live

SAVE_SLUGS = {
    'be-a-hero',
    'crime-lord',
    'crusader',
    'dressed-to-impress',
    'hero',
    'its-the-car-right',
    'justice-league',
    'kill-a-moth',
    'league-of-assassins',
    'memorabilia',
    'nice-outfit',
    'sidekick',
    'super-hero',
    'super-villain',
    'the-city-is-safe-for-now',
    'the-richest-man-in-gotham',
    'unbreakable',
    'vigilante',
    'villain',
}
LIVE_SLUGS = {
    '1007-mountain-drive',
    'atomic-backbreaker',
    'boy-wonder',
    'down-the-rabbit-hole',
    'eat-floor-high-fiber',
    'gentlemen-start-your-screaming',
    'heads-i-win-tails-you-lose',
    'ice-to-see-you',
    'is-it-a-bird-is-it-a-plane',
    'kiss-from-a-rose',
    'oh-i-got-a-live-one-here',
    'say-hello-to-my-little-friends',
    'shot-to-the-goon',
    'smash-gordon',
    'start-of-something-wonderful',
    'super-builder',
    'thanks-a-million',
    'the-destroyer-of-worlds',
    'the-most-dangerous-man-on-earth',
    'there-and-back',
    'who-needs-curiosity',
}
ALL = SAVE_SLUGS | LIVE_SLUGS


def state(unlocked, **extra):
    doc = {
        "format": "legacyachievements-lb1-live-v1",
        "appid": 21000,
        "bridge": "lb1_dinput8_bridge",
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


class LegoBatman1Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="la-lb1-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "local")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.live = bridge.live_state_path()
        self.live.parent.mkdir(parents=True, exist_ok=True)
        self.adapter = lb1.LegoBatman1Adapter(auto_install=False)

    def write(self, doc):
        self.live.write_text(json.dumps(doc), encoding="utf-8")

    def game(self):
        game = self.root / "steam" / "steamapps" / "common" / "Custom LEGO Batman"
        game.mkdir(parents=True, exist_ok=True)
        (game / "LEGOBatman.exe").write_bytes(executable())
        (self.root / "steam" / "steamapps" / "appmanifest_21000.acf").write_text(
            '"AppState" { "appid" "21000" "installdir" "Custom LEGO Batman" }'
        )
        return game

    def test_catalog_has_40_achievements_and_1000_points(self):
        doc = json.loads((PLUGIN / "data" / "21000.json").read_text(encoding="utf-8"))
        items = doc["achievements"]
        self.assertEqual(doc["appid"], 21000)
        self.assertEqual(len(SAVE_SLUGS), 19)
        self.assertEqual(len(ALL), 40)
        self.assertEqual(len(items), 40)
        self.assertEqual({a["slug"] for a in items}, ALL)
        self.assertEqual(set(self.adapter.catalog), ALL)
        self.assertEqual(set(legacy.ACHIEVEMENT_CATALOG), ALL)
        self.assertEqual(set(legacy.LEGACY_ACHIEVEMENT_SLUGS), SAVE_SLUGS)
        self.assertEqual(sum(a["points"] for a in items), 1000)
        self.assertEqual(sum(a["points"] for a in self.adapter.catalog.values()), 1000)
        self.assertIsInstance(games.get_adapter(21000), lb1.LegoBatman1Adapter)
        dll = (PLUGIN / "extras" / "lb1_dinput8_bridge.dll").read_bytes()
        self.assertIn(bridge.BRIDGE_MARKER, dll)
        self.assertTrue(bridge_pe(dll))
        for a in items:
            slug = a["slug"]
            self.assertEqual(a["points"], self.adapter.catalog[slug]["points"])
            rule = json.loads(json.dumps(a["trigger_rule"]))
            self.assertEqual(rule["live"]["value"], slug)
            self.assertEqual(rule["live"]["telemetry"], "lb1_live_state.json")
            self.assertEqual(bool(rule.get("save_poll")), slug in SAVE_SLUGS - {"sidekick", "unbreakable"})
            self.assertIn(slug.encode() + b"\0", dll)
            for rel in (a["icon"], a["icon_locked"]):
                icon = PLUGIN / "data" / "icons" / "21000" / rel
                data = icon.read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n", str(icon))
                self.assertLessEqual(len(data), 512 * 1024)

    def test_each_live_achievement_unlocks_individually(self):
        for slug in sorted(ALL):
            with self.subTest(slug=slug):
                adapter = lb1.LegoBatman1Adapter(auto_install=False)
                self.write(state([slug]))
                self.assertEqual([s for s, _ in adapter.poll_telemetry()], [slug])

    def test_live_state_parsing_and_invalid_documents(self):
        self.assertEqual(self.live, self.root / "local" / "LegacyAchievements" / "lb1_live_state.json")
        self.assertEqual(self.adapter.poll_telemetry(), [])
        raw = json.dumps(state(["super-builder", "super-builder", "unknown", 3, None, {"x": 1}, "boy-wonder", "scare-tactics"]))
        self.assertEqual(bridge.parse_live_state(raw.encode("utf-8-sig"), ALL), ["super-builder", "boy-wonder"])
        self.assertEqual(bridge.parse_live_state(json.dumps(state(sorted(ALL))), ALL), sorted(ALL))
        for bad in (
            b"", b'{"unlocked": [', b"\xff\xfe", b"[]", b"null",
            json.dumps({"unlocked": "super-builder"}),
            json.dumps({"unlocked": {"super-builder": True}}),
            json.dumps(state(["super-builder"], appid=213330)),
            json.dumps(state(["super-builder"], format="other")),
            json.dumps({"slots": {"0": {"unlocked": ["super-builder"]}}}),
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(bridge.parse_live_state(bad, ALL))

    def test_watcher_announces_live_unlocks_once_and_preserves_them(self):
        announced = []
        fake = SimpleNamespace(
            adapters={21000: self.adapter},
            unlocked_slugs={21000: {"hero"}},
            args=SimpleNamespace(no_sync=True, dry_run=True),
            exports={},
        )

        def announce(appid, slug, reason, sync):
            if slug not in fake.unlocked_slugs[appid]:
                announced.append(slug)
                fake.unlocked_slugs[appid].add(slug)

        fake.announce = announce
        self.write(state(sorted(ALL - {"hero"})))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(announced, [])  # Existing live state is only a baseline.
        self.write(state([]))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(announced, [])
        self.write(state(sorted(ALL - {"hero"})))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(set(announced), ALL - {"hero"})
        self.assertEqual(len(announced), 39)
        self.live.write_text('{"unlocked":', encoding="utf-8")
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.write(state([]))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.live.unlink()
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(fake.unlocked_slugs[21000], ALL)
        self.assertEqual(len(announced), 39)

    def test_save_file_fallback_for_original_achievements(self):
        data = bytearray(legacy.SAVE_BLOCK_SIZE)
        self.assertEqual(self.adapter.evaluate_save_unlocks(self.adapter.parse_save(bytes(data))), [])
        for area in legacy.LEVEL_AREAS.values():
            base = legacy.SAVE_AREA_BASE + area * legacy.SAVE_AREA_STRIDE
            data[base + legacy.AREA_STORY_COMPLETE] = 1
            data[base + legacy.AREA_TRUE_HERO_STORY] = 1
            data[base + legacy.AREA_MINIKIT_COUNT] = 10
        for group in (legacy.HERO_CHARACTERS, legacy.VILLAIN_CHARACTERS, legacy.VEHICLE_CHARACTERS):
            for cid in group:
                data[legacy.SAVE_CHARACTERS + cid] = 1
        struct.pack_into("<I", data, legacy.SAVE_HOSTAGES, (1 << legacy.HOSTAGE_TOTAL) - 1)
        struct.pack_into("<I", data, legacy.SAVE_SUITS, legacy.SUIT_ALL_MASK)
        data[legacy.SAVE_EXTRAS:legacy.SAVE_EXTRAS + 8] = legacy.SUIT_UPGRADE_MASK.to_bytes(8, "little")
        struct.pack_into("<I", data, legacy.SAVE_STUDS, legacy.STUD_MAX)
        data[legacy.SAVE_COMPLETION_FLAGS] = 1

        folder = self.root / "saves"
        folder.mkdir()
        (folder / "SaveGame.dat").write_bytes(data)
        announced = []
        fake = SimpleNamespace(adapters={21000: self.adapter}, cfg={}, save_state={},
                               args=SimpleNamespace(no_sync=True))
        fake.announce = lambda appid, slug, reason, sync: announced.append(slug)
        with mock.patch.object(self.adapter, "list_save_files", return_value=[folder / "SaveGame.dat"]),              mock.patch.object(watcher, "_extra_save_dirs", return_value=[]),              mock.patch.object(watcher, "log"):
            watcher.MultiGameWatcher.poll_saves(fake)
            self.assertEqual(announced, [])
            (folder / "SaveGame.dat").write_bytes(bytes(legacy.SAVE_BLOCK_SIZE))
            watcher.MultiGameWatcher.poll_saves(fake)
            self.assertEqual(announced, [])
            # Earn individual achievements through successive gameplay writes.
            for area in legacy.LEVEL_AREAS.values():
                progress = bytearray(legacy.SAVE_BLOCK_SIZE)
                off = legacy.SAVE_AREA_BASE + area * legacy.SAVE_AREA_STRIDE
                progress[off + legacy.AREA_STORY_COMPLETE] = 1
                (folder / "SaveGame.dat").write_bytes(progress)
                watcher.MultiGameWatcher.poll_saves(fake)
                if announced:
                    break
        self.assertTrue(announced)
        self.assertLessEqual(set(announced), SAVE_SLUGS - {"sidekick", "unbreakable"})

    def test_standalone_watcher_announces_live_unlocks_once(self):
        announced = []
        fake = SimpleNamespace(live_adapter=self.adapter, unlocked_slugs={"hero"},
                               args=SimpleNamespace(no_sync=True, dry_run=False))
        def announce(slug, reason, sync):
            announced.append(slug)
            fake.unlocked_slugs.add(slug)
        fake.announce = announce
        self.write(state(sorted(ALL)))
        legacy.Watcher.poll_live_bridge(fake, inspect=True)
        self.assertEqual(announced, [])
        legacy.Watcher.poll_live_bridge(fake)
        self.assertEqual(announced, [])
        self.write(state([]))
        legacy.Watcher.poll_live_bridge(fake)
        self.write(state(sorted(ALL)))
        legacy.Watcher.poll_live_bridge(fake)
        legacy.Watcher.poll_live_bridge(fake)
        self.assertEqual(set(announced), ALL - {"hero"})
        self.assertEqual(len(announced), 39)

    def test_live_and_save_unlocks_are_independent(self):
        self.write(state(["super-builder"]))
        self.assertEqual([s for s, _ in self.adapter.poll_telemetry()], ["super-builder"])
        self.live.write_bytes(b"x" * (bridge.MAX_STATE_BYTES + 1))
        self.assertIsNone(bridge.read_live_state(self.live, ALL))
        self.assertEqual([s for s, _ in self.adapter.poll_telemetry()], ["super-builder"])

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
        adapter = lb1.LegoBatman1Adapter(auto_install=True)
        with mock.patch.object(bridge, "discover_game_dirs", return_value=[game]):
            adapter.poll_telemetry()
        self.assertEqual(
            (game / "dinput8.dll").read_bytes(),
            (PLUGIN / "extras" / "lb1_dinput8_bridge.dll").read_bytes(),
        )
        self.assertEqual(bridge.install_bridge(game), "current")

    def test_install_never_overwrites_unknown_mod(self):
        game = self.game()
        target = game / "dinput8.dll"
        foreign = b"MZ third-party dinput8 mod"
        target.write_bytes(foreign)
        # Even a leftover ownership record must not authorize replacing a mod.
        (game / bridge.INSTALL_MARKER).write_text(json.dumps({
            "owner": "LegacyAchievements", "appid": 21000, "sha256": bridge._sha(foreign)
        }))
        self.assertEqual(bridge.install_bridge(game), "conflict")
        adapter = lb1.LegoBatman1Adapter(game_dirs=[game], auto_install=True)
        self.write(state(["super-builder"]))
        self.assertEqual([s for s, _ in adapter.poll_telemetry()], ["super-builder"])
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
        self.assertEqual(target.read_bytes(), (PLUGIN / "extras" / "lb1_dinput8_bridge.dll").read_bytes())

        target.unlink()
        (game / "LEGOBatman.exe").write_bytes(executable(0x12345678))
        self.assertEqual(bridge.install_bridge(game), "unsupported")
        self.assertFalse(target.exists())

    def test_stale_catalog_keeps_all_achievements_and_unlocks(self):
        lib = self.root / "library-root"
        write_live(lib, 21000)
        path = lib / "library" / "games" / "21000.json"
        doc = json.loads(path.read_text())
        doc["achievements"] = [a for a in doc["achievements"] if a["slug"] in SAVE_SLUGS]
        doc["achievements"][0].update(unlocked=True, unlocked_at=123, points=45)
        path.write_text(json.dumps(doc))
        exp = SimpleNamespace(cfg={}, appid=21000, adapter=self.adapter, unlocked={})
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
                    write_live(root, 21000)
                if mode == "stale":
                    path = root / "library" / "games" / "21000.json"
                    doc = json.loads(path.read_text())
                    doc["achievements"] = [a for a in doc["achievements"] if a["slug"] in SAVE_SLUGS]
                    path.write_text(json.dumps(doc))
                row = run_backend(root, [21000])[0]
                self.assertTrue(row["ok"], row)
                self.assertEqual(row["source"], "bundled" if mode == "bundled" else "live")
                self.assertEqual(row["count"], 40)
                self.assertEqual(row["points"], 1000)
                self.assertLess(row["bytes"], limit)
                self.assertLess(row["bytes"], 256 * 1024)
                self.assertFalse(row.get("embedded"), row)
                self.assertEqual(row["icons"], 40)
                self.assertEqual(row["missing_icons"], 0)
                self.assertNotIn("icon_error", row)
                self.assertLess(row["max_batch"], limit)

    def test_version(self):
        self.assertEqual(json.loads((PLUGIN / "plugin.json").read_text())["version"], "0.47.0")
        self.assertEqual(watcher.WATCHER_VERSION, "0.47.0")


def bridge_pe(data):
    off = struct.unpack_from("<I", data, 0x3C)[0]
    return data[:2] == b"MZ" and data[off:off + 4] == b"PE\0\0" and struct.unpack_from("<H", data, off + 4)[0] == 0x14C


if __name__ == "__main__":
    unittest.main()
