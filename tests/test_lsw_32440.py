"""LEGO Star Wars: The Complete Saga (32440) catalog, live bridge, and save fallback."""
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
from games import lsw_bridge as bridge
from games import tcs_32440 as tcs
from games.offset_rules import fix_hmgr_checksum
from test_morrowind_22320 import run_backend, write_live

SAVE_SLUGS = {
    "the-phantom-menace", "attack-of-the-clones", "revenge-of-the-sith",
    "a-new-hope", "the-empire-strikes-back", "return-of-the-jedi",
    "collector", "secret-master", "going-for-gold", "mini-mayhem", "100", "gopher",
}
LIVE_SLUGS = {
    "lightsaber-master", "lightsaber-defender", "dodger", "stormtrooper-slayer",
    "droid-slayer", "fighter-ace", "yee-haw", "crowd-pleaser", "slam-dunk",
    "harmless", "fire-in-the-hole", "disco-king", "use-the-force-luke",
    "bar-room-brawl", "lego-build-master", "cloud-cover", "follower-of-fashion",
    "undecided", "love-is", "unfaithful", "did-i-break-your-concentration",
    "nobody-expects", "hands-off", "who-needs-obi-wan", "strike-me-down", "shoot-first",
}
ALL = SAVE_SLUGS | LIVE_SLUGS


def state(unlocked, **extra):
    doc = {
        "format": "legacyachievements-lsw-live-v1",
        "appid": 32440,
        "bridge": "lsw_dinput8_bridge",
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


class LegoStarWarsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="la-lsw-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "local")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.live = bridge.live_state_path()
        self.live.parent.mkdir(parents=True, exist_ok=True)
        self.adapter = tcs.LegoStarWarsTCSAdapter(auto_install=False)

    def write(self, doc):
        self.live.write_text(json.dumps(doc), encoding="utf-8")

    def game(self):
        game = self.root / "steam" / "steamapps" / "common" / "Custom LEGO Star Wars"
        game.mkdir(parents=True, exist_ok=True)
        (game / "LEGOStarWarsSaga.exe").write_bytes(executable())
        (self.root / "steam" / "steamapps" / "appmanifest_32440.acf").write_text(
            '"AppState" { "appid" "32440" "installdir" "Custom LEGO Star Wars" }'
        )
        return game

    def test_catalog_has_38_achievements_and_1000_points(self):
        doc = json.loads((PLUGIN / "data" / "32440.json").read_text(encoding="utf-8"))
        items = doc["achievements"]
        self.assertEqual(doc["appid"], 32440)
        self.assertEqual(len(ALL), 38)
        self.assertEqual(len(items), 38)
        self.assertEqual({a["slug"] for a in items}, ALL)
        self.assertEqual(set(self.adapter.catalog), ALL)
        self.assertEqual(sum(a["points"] for a in items), 1000)
        self.assertEqual(sum(a["points"] for a in self.adapter.catalog.values()), 1000)
        self.assertIsInstance(games.get_adapter(32440), tcs.LegoStarWarsTCSAdapter)
        dll = (PLUGIN / "extras" / "lsw_dinput8_bridge.dll").read_bytes()
        self.assertIn(bridge.BRIDGE_MARKER, dll)
        self.assertEqual(bridge_pe(dll), True)
        for a in items:
            slug = a["slug"]
            self.assertEqual(a["points"], self.adapter.catalog[slug]["points"])
            rule = a["trigger_rule"]
            self.assertEqual(rule["live"]["value"], slug)
            self.assertEqual(rule["live"]["telemetry"], "lsw_live_state.json")
            self.assertEqual("save_rule" in rule, slug in SAVE_SLUGS)
            self.assertIn(slug.encode() + b"\0", dll)
            for rel in (a["icon"], a["icon_locked"]):
                icon = PLUGIN / "data" / "icons" / "32440" / rel
                data = icon.read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n", str(icon))
                self.assertLessEqual(len(data), 512 * 1024)

    def test_each_live_achievement_unlocks_individually(self):
        for slug in sorted(ALL):
            with self.subTest(slug=slug):
                adapter = tcs.LegoStarWarsTCSAdapter(auto_install=False)
                self.write(state([slug]))
                self.assertEqual([s for s, _ in adapter.poll_telemetry()], [slug])

    def test_live_state_parsing_and_invalid_documents(self):
        self.assertEqual(self.live, self.root / "local" / "LegacyAchievements" / "lsw_live_state.json")
        self.assertEqual(self.adapter.poll_telemetry(), [])
        raw = json.dumps(state(["dodger", "dodger", "unknown", 3, None, {"x": 1}, "100", "cash-in"]))
        self.assertEqual(bridge.parse_live_state(raw.encode("utf-8-sig"), ALL), ["dodger", "100"])
        self.assertEqual(bridge.parse_live_state(json.dumps(state(sorted(ALL))), ALL), sorted(ALL))
        for bad in (
            b"", b'{"unlocked": [', b"\xff\xfe", b"[]", b"null",
            json.dumps({"unlocked": "dodger"}),
            json.dumps({"unlocked": {"dodger": True}}),
            json.dumps(state(["dodger"], appid=21000)),
            json.dumps(state(["dodger"], format="other")),
            json.dumps({"slots": {"0": {"unlocked": ["dodger"]}}}),
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(bridge.parse_live_state(bad, ALL))

    def test_watcher_announces_live_unlocks_once_and_preserves_them(self):
        announced = []
        fake = SimpleNamespace(
            adapters={32440: self.adapter},
            unlocked_slugs={32440: {"the-phantom-menace"}},
            args=SimpleNamespace(no_sync=True, dry_run=True),
            exports={},
        )

        def announce(appid, slug, reason, sync):
            if slug not in fake.unlocked_slugs[appid]:
                announced.append(slug)
                fake.unlocked_slugs[appid].add(slug)

        fake.announce = announce
        self.write(state(sorted(ALL - {"the-phantom-menace"})))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(announced, [])  # Existing live state is only a baseline.
        self.write(state([]))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(announced, [])
        self.write(state(sorted(ALL - {"the-phantom-menace"})))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(set(announced), ALL - {"the-phantom-menace"})
        self.assertEqual(len(announced), 37)
        self.live.write_text('{"unlocked":', encoding="utf-8")
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.write(state([]))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.live.unlink()
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(fake.unlocked_slugs[32440], ALL)
        self.assertEqual(len(announced), 37)

    def test_save_file_fallback_for_original_twelve(self):
        rules = self.adapter.offsets_cfg["rules"]
        self.assertEqual(set(rules), SAVE_SLUGS)

        def save(selected):
            data = bytearray(tcs.SAVE_SIZE)
            data[:4] = b"HMGR"
            for slug in selected:
                rule = rules[slug]
                kind = rule["type"]
                if kind in ("all_eq", "all_u8_gte"):
                    for off in rule["offsets"]:
                        data[int(off, 16)] = rule["value"]
                else:
                    fmt = {"u8_gte": "<B", "u16_gte": "<H", "u32_gte": "<I"}[kind]
                    struct.pack_into(fmt, data, int(rule["offset"], 16), rule["value"])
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
        adapter = tcs.LegoStarWarsTCSAdapter(auto_install=True)
        with mock.patch.object(bridge, "discover_game_dirs", return_value=[game]):
            adapter.poll_telemetry()
        self.assertEqual(
            (game / "dinput8.dll").read_bytes(),
            (PLUGIN / "extras" / "lsw_dinput8_bridge.dll").read_bytes(),
        )
        self.assertEqual(bridge.install_bridge(game), "current")

    def test_install_never_overwrites_unknown_mod(self):
        game = self.game()
        target = game / "dinput8.dll"
        foreign = b"MZ third-party dinput8 mod"
        target.write_bytes(foreign)
        # Even a leftover ownership record must not authorize replacing a mod.
        (game / bridge.INSTALL_MARKER).write_text(json.dumps({
            "owner": "LegacyAchievements", "appid": 32440, "sha256": bridge._sha(foreign)
        }))
        self.assertEqual(bridge.install_bridge(game), "conflict")
        adapter = tcs.LegoStarWarsTCSAdapter(game_dirs=[game], auto_install=True)
        self.write(state(["dodger"]))
        self.assertEqual([s for s, _ in adapter.poll_telemetry()], ["dodger"])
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
        self.assertEqual(target.read_bytes(), (PLUGIN / "extras" / "lsw_dinput8_bridge.dll").read_bytes())

        target.unlink()
        (game / "LEGOStarWarsSaga.exe").write_bytes(executable(0x12345678))
        self.assertEqual(bridge.install_bridge(game), "unsupported")
        self.assertFalse(target.exists())

    def test_stale_catalog_keeps_all_achievements_and_unlocks(self):
        lib = self.root / "library-root"
        write_live(lib, 32440)
        path = lib / "library" / "games" / "32440.json"
        doc = json.loads(path.read_text())
        doc["achievements"] = [a for a in doc["achievements"] if a["slug"] in SAVE_SLUGS]
        doc["achievements"][0].update(unlocked=True, unlocked_at=123, points=45)
        path.write_text(json.dumps(doc))
        exp = SimpleNamespace(cfg={}, appid=32440, adapter=self.adapter, unlocked={})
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
                    write_live(root, 32440)
                if mode == "stale":
                    path = root / "library" / "games" / "32440.json"
                    doc = json.loads(path.read_text())
                    doc["achievements"] = [a for a in doc["achievements"] if a["slug"] in SAVE_SLUGS]
                    path.write_text(json.dumps(doc))
                row = run_backend(root, [32440])[0]
                self.assertTrue(row["ok"], row)
                self.assertEqual(row["source"], "bundled" if mode == "bundled" else "live")
                self.assertEqual(row["count"], 38)
                self.assertEqual(row["points"], 1000)
                self.assertLess(row["bytes"], limit)
                self.assertLess(row["bytes"], 256 * 1024)
                self.assertFalse(row.get("embedded"), row)
                self.assertEqual(row["icons"], 38)
                self.assertEqual(row["missing_icons"], 0)
                self.assertNotIn("icon_error", row)
                self.assertLess(row["max_batch"], limit)

    def test_version(self):
        self.assertEqual(json.loads((PLUGIN / "plugin.json").read_text())["version"], "0.45.0")
        self.assertEqual(watcher.WATCHER_VERSION, "0.45.0")


def bridge_pe(data):
    off = struct.unpack_from("<I", data, 0x3C)[0]
    return data[:2] == b"MZ" and data[off:off + 4] == b"PE\0\0" and struct.unpack_from("<H", data, off + 4)[0] == 0x14C


if __name__ == "__main__":
    unittest.main()
