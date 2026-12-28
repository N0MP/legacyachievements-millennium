"""LEGO Batman 2: DC Super Heroes (213330) catalog, live bridge, and save fallback."""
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
from games import lb2_bridge as bridge
from games import lb2_213330 as lb2
from test_morrowind_22320 import run_backend, write_live

SAVE_SLUGS = {
    "arkham-asylum-antics",
    "asylum-assignment",
    "chemical-crisis",
    "chemical-signature",
    "core-instability",
    "destination-metropolis",
    "down-to-earth",
    "extra-extra",
    "halfway-through",
    "harboring-a-criminal",
    "heroes-unite",
    "research-and-development",
    "the-end",
    "the-house-of-luthor",
    "the-next-president",
    "theatrical-pursuits",
    "tower-defiance",
    "toy-gotham",
    "underground-retreat",
    "unwelcome-guests",
}
LIVE_SLUGS = {
    "city-slicker",
    "combo-hero",
    "girl-power",
    "green-lanterns-light",
    "inferior-machines",
    "its-a-bird-its-a-plane",
    "justice-league",
    "kal-el-last-son-of-krypton",
    "my-hero",
    "super-hero",
    "super-villain",
    "team-building",
    "test-hero",
}
ALL = SAVE_SLUGS | LIVE_SLUGS


def state(unlocked, **extra):
    doc = {
        "format": "legacyachievements-lb2-live-v1",
        "appid": 213330,
        "bridge": "lb2_dinput8_bridge",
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


class LegoBatman2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="la-lb2-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "local")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.live = bridge.live_state_path()
        self.live.parent.mkdir(parents=True, exist_ok=True)
        self.adapter = lb2.LegoBatman2Adapter(auto_install=False)

    def write(self, doc):
        self.live.write_text(json.dumps(doc), encoding="utf-8")

    def game(self):
        game = self.root / "steam" / "steamapps" / "common" / "Custom LEGO Batman 2"
        game.mkdir(parents=True, exist_ok=True)
        (game / "LEGOBatman2.exe").write_bytes(executable())
        (self.root / "steam" / "steamapps" / "appmanifest_213330.acf").write_text(
            '"AppState" { "appid" "213330" "installdir" "Custom LEGO Batman 2" }'
        )
        return game

    def test_catalog_has_33_achievements_and_1000_points(self):
        doc = json.loads((PLUGIN / "data" / "213330.json").read_text(encoding="utf-8"))
        items = doc["achievements"]
        self.assertEqual(doc["appid"], 213330)
        self.assertEqual(len(ALL), 33)
        self.assertEqual(len(items), 33)
        self.assertEqual({a["slug"] for a in items}, ALL)
        self.assertEqual(set(self.adapter.catalog), ALL)
        self.assertEqual(sum(a["points"] for a in items), 1000)
        self.assertEqual(sum(a["points"] for a in self.adapter.catalog.values()), 1000)
        self.assertIsInstance(games.get_adapter(213330), lb2.LegoBatman2Adapter)
        dll = (PLUGIN / "extras" / "lb2_dinput8_bridge.dll").read_bytes()
        self.assertIn(bridge.BRIDGE_MARKER, dll)
        self.assertEqual(bridge_pe(dll), True)
        for a in items:
            slug = a["slug"]
            self.assertEqual(a["points"], self.adapter.catalog[slug]["points"])
            rule = a["trigger_rule"]
            self.assertEqual(rule["live"]["value"], slug)
            self.assertEqual(rule["live"]["telemetry"], "lb2_live_state.json")
            offsets = json.loads((PLUGIN / "watcher" / "lb2_offsets.json").read_text())["rules"]
            verified = {k for k, v in offsets.items() if v.get("verified") is True}
            self.assertEqual(len(verified), 20)
            self.assertEqual(verified, SAVE_SLUGS)
            if slug not in SAVE_SLUGS:
                self.assertNotIn("save_rule", rule)
            self.assertIn(slug.encode() + b"\0", dll)
            for rel in (a["icon"], a["icon_locked"]):
                icon = PLUGIN / "data" / "icons" / "213330" / rel
                data = icon.read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n", str(icon))
                self.assertLessEqual(len(data), 512 * 1024)

    def test_each_live_achievement_unlocks_individually(self):
        for slug in sorted(ALL):
            with self.subTest(slug=slug):
                adapter = lb2.LegoBatman2Adapter(auto_install=False)
                self.write(state([slug]))
                self.assertEqual([s for s, _ in adapter.poll_telemetry()], [slug])

    def test_live_state_parsing_and_invalid_documents(self):
        self.assertEqual(self.live, self.root / "local" / "LegacyAchievements" / "lb2_live_state.json")
        self.assertEqual(self.adapter.poll_telemetry(), [])
        raw = json.dumps(state(["combo-hero", "combo-hero", "unknown", 3, None, {"x": 1}, "test-hero", "dynamic-duo"]))
        self.assertEqual(bridge.parse_live_state(raw.encode("utf-8-sig"), ALL), ["combo-hero", "test-hero"])
        self.assertEqual(bridge.parse_live_state(json.dumps(state(sorted(ALL))), ALL), sorted(ALL))
        for bad in (
            b"", b'{"unlocked": [', b"\xff\xfe", b"[]", b"null",
            json.dumps({"unlocked": "combo-hero"}),
            json.dumps({"unlocked": {"combo-hero": True}}),
            json.dumps(state(["combo-hero"], appid=21000)),
            json.dumps(state(["combo-hero"], format="other")),
            json.dumps({"slots": {"0": {"unlocked": ["combo-hero"]}}}),
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(bridge.parse_live_state(bad, ALL))

    def test_watcher_announces_live_unlocks_once_and_preserves_them(self):
        announced = []
        fake = SimpleNamespace(
            adapters={213330: self.adapter},
            unlocked_slugs={213330: {"theatrical-pursuits"}},
            args=SimpleNamespace(no_sync=True, dry_run=True),
            exports={},
        )

        def announce(appid, slug, reason, sync):
            if slug not in fake.unlocked_slugs[appid]:
                announced.append(slug)
                fake.unlocked_slugs[appid].add(slug)

        fake.announce = announce
        self.write(state(sorted(ALL - {"theatrical-pursuits"})))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(announced, [])  # Existing live state is only a baseline.
        self.write(state([]))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(announced, [])
        self.write(state(sorted(ALL - {"theatrical-pursuits"})))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(set(announced), ALL - {"theatrical-pursuits"})
        self.assertEqual(len(announced), 32)
        self.live.write_text('{"unlocked":', encoding="utf-8")
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.write(state([]))
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.live.unlink()
        watcher.MultiGameWatcher.poll_telemetry(fake)
        self.assertEqual(fake.unlocked_slugs[213330], ALL)
        self.assertEqual(len(announced), 32)

    def test_save_file_fallback_for_original_twenty(self):
        rules = json.loads((PLUGIN / "watcher" / "lb2_offsets.json").read_text())["rules"]

        def apply(data, rule):
            kind = rule["type"]
            if kind == "all_of":
                for sub in rule["rules"]:
                    apply(data, sub)
                return
            off = int(rule["offset"], 16)
            if kind == "bitmask_all":
                size = rule["size"]
                old = int.from_bytes(data[off:off + size], "little")
                data[off:off + size] = (old | int(rule["mask"], 16)).to_bytes(size, "little")
            else:
                fmt = {"f32_gte": "<f", "u64_gte": "<Q"}[kind]
                struct.pack_into(fmt, data, off, rule["value"])

        def save(selected):
            data = bytearray(97336)
            data[:4] = b"HMGR"
            for slug in selected:
                apply(data, rules[slug])
            return data

        def evaluate(data):
            return {s for s, _ in self.adapter.evaluate_save_unlocks(self.adapter.parse_save(bytes(data)))}

        self.assertEqual(evaluate(save([])), set())
        for slug in sorted(SAVE_SLUGS):
            with self.subTest(slug=slug):
                self.assertIn(slug, evaluate(save([slug])))
        # Sorted so "the-end" (100%) is written after "halfway-through" (50%), which share one offset.
        data = save(sorted(SAVE_SLUGS))
        self.assertEqual(evaluate(data), SAVE_SLUGS)

        # An older or incomplete cache must not remove save fallback.
        self.adapter.offsets_cfg["rules"] = {}
        self.assertEqual(evaluate(data), SAVE_SLUGS)
        self.adapter.offsets_cfg["rules"] = {"theatrical-pursuits": {"type": "disabled", "verified": False}}
        self.assertEqual(evaluate(data), SAVE_SLUGS)
        self.adapter.offsets_cfg = {"verified": False, "rules": {}}
        self.assertEqual(evaluate(data), SAVE_SLUGS)

    def test_live_and_save_unlocks_are_independent(self):
        self.write(state(["combo-hero"]))
        self.assertEqual([s for s, _ in self.adapter.poll_telemetry()], ["combo-hero"])
        self.live.write_bytes(b"x" * (bridge.MAX_STATE_BYTES + 1))
        self.assertIsNone(bridge.read_live_state(self.live, ALL))
        self.assertEqual([s for s, _ in self.adapter.poll_telemetry()], ["combo-hero"])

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
        adapter = lb2.LegoBatman2Adapter(auto_install=True)
        with mock.patch.object(bridge, "discover_game_dirs", return_value=[game]):
            adapter.poll_telemetry()
        self.assertEqual(
            (game / "dinput8.dll").read_bytes(),
            (PLUGIN / "extras" / "lb2_dinput8_bridge.dll").read_bytes(),
        )
        self.assertEqual(bridge.install_bridge(game), "current")

    def test_install_never_overwrites_unknown_mod(self):
        game = self.game()
        target = game / "dinput8.dll"
        foreign = b"MZ third-party dinput8 mod"
        target.write_bytes(foreign)
        # Even a leftover ownership record must not authorize replacing a mod.
        (game / bridge.INSTALL_MARKER).write_text(json.dumps({
            "owner": "LegacyAchievements", "appid": 213330, "sha256": bridge._sha(foreign)
        }))
        self.assertEqual(bridge.install_bridge(game), "conflict")
        adapter = lb2.LegoBatman2Adapter(game_dirs=[game], auto_install=True)
        self.write(state(["combo-hero"]))
        self.assertEqual([s for s, _ in adapter.poll_telemetry()], ["combo-hero"])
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
        self.assertEqual(target.read_bytes(), (PLUGIN / "extras" / "lb2_dinput8_bridge.dll").read_bytes())

        target.unlink()
        (game / "LEGOBatman2.exe").write_bytes(executable(0x12345678))
        self.assertEqual(bridge.install_bridge(game), "unsupported")
        self.assertFalse(target.exists())

    def test_stale_catalog_keeps_all_achievements_and_unlocks(self):
        lib = self.root / "library-root"
        write_live(lib, 213330)
        path = lib / "library" / "games" / "213330.json"
        doc = json.loads(path.read_text())
        doc["achievements"] = [a for a in doc["achievements"] if a["slug"] in SAVE_SLUGS]
        doc["achievements"][0].update(unlocked=True, unlocked_at=123, points=45)
        path.write_text(json.dumps(doc))
        exp = SimpleNamespace(cfg={}, appid=213330, adapter=self.adapter, unlocked={})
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
                    write_live(root, 213330)
                if mode == "stale":
                    path = root / "library" / "games" / "213330.json"
                    doc = json.loads(path.read_text())
                    doc["achievements"] = [a for a in doc["achievements"] if a["slug"] in SAVE_SLUGS]
                    path.write_text(json.dumps(doc))
                row = run_backend(root, [213330])[0]
                self.assertTrue(row["ok"], row)
                self.assertEqual(row["source"], "bundled" if mode == "bundled" else "live")
                self.assertEqual(row["count"], 33)
                self.assertEqual(row["points"], 1000)
                self.assertLess(row["bytes"], limit)
                self.assertLess(row["bytes"], 256 * 1024)
                self.assertFalse(row.get("embedded"), row)
                self.assertEqual(row["icons"], 33)
                self.assertEqual(row["missing_icons"], 0)
                self.assertNotIn("icon_error", row)
                self.assertLess(row["max_batch"], limit)

    def test_version(self):
        self.assertEqual(json.loads((PLUGIN / "plugin.json").read_text())["version"], "0.49.1")
        self.assertEqual(watcher.WATCHER_VERSION, "0.49.1")


def bridge_pe(data):
    off = struct.unpack_from("<I", data, 0x3C)[0]
    return data[:2] == b"MZ" and data[off:off + 4] == b"PE\0\0" and struct.unpack_from("<H", data, off + 4)[0] == 0x14C


if __name__ == "__main__":
    unittest.main()
