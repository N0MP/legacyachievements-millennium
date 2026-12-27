"""Geometry Wars: Retro Evolved (8400) read-only memory, leaderboard, and parity tests."""
from __future__ import annotations

import ast
import json
import os
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(HERE.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))

import games
from games import geowars_8400 as m

ART = Path("/cursor/stores/store-4dc6ceae-aacd-4042-8bf2-bf902d9be616/geowars-art")
EXPECTED = {
    "multitastic": 100, "mad-cat-skillz": 100, "quartermaster": 100, "pacifism": 50,
    "score-100000": 25, "score-250000": 50, "score-500000": 100, "score-1000000": 150,
    "survived-100000": 25, "survived-250000": 50, "survived-500000": 100, "survived-1000000": 150,
}
FIELDS = {
    "flags": (0x24, "<I"), "score": (0x98, "<q"), "bombs": (0x8C, "<i"),
    "lives": (0xA0, "<i"), "weapon": (0xA4, "<i"), "multiplier": (0xC0, "<i"),
    "fired": (0xCC, "<B"), "died": (0xCD, "<B"), "elapsed": (0xD0, "<f"),
}


def leaderboard(scores=()):
    out = bytearray(320)
    for i, score in enumerate(scores):
        struct.pack_into("<q", out, i * 32, score)
        out[i * 32 + 8:i * 32 + 14] = b"Player"
    return bytes(out)


class FakeMemory:
    def __init__(self, base=m.PREFERRED_BASE):
        self.base = base
        self.regions = {}
        self.attached = True
        self.closed = False
        self.reads = []
        self.hook = None
        self.regions[base + 0x10000] = bytearray(0x240000)
        for off, sig in m.SIGNATURES.items():
            self.put(base + off, sig)
        self.put(base + m.PLAYER_SENTINEL, struct.pack("<III", 0, base + m.PLAYER_SENTINEL, base + m.PLAYER_SENTINEL))
        self.state(2)
        self.player = self.add_player(0x10000000)
        self.chain([self.player])

    def put(self, addr, data):
        for start, region in self.regions.items():
            if start <= addr and addr + len(data) <= start + len(region):
                region[addr - start:addr - start + len(data)] = data
                return
        raise AssertionError(hex(addr))

    def read_bytes(self, addr, size):
        self.reads.append((addr, size))
        if self.hook:
            self.hook(addr, size)
        for start, region in self.regions.items():
            if start <= addr and addr + size <= start + len(region):
                return bytes(region[addr - start:addr - start + size])
        return None

    def module_base(self):
        return self.base

    def close(self):
        self.closed = True
        self.attached = False

    def add_player(self, addr, **values):
        self.regions[addr] = bytearray(m.PLAYER_SIZE)
        self.put(addr, struct.pack("<I", self.base + m.PLAYER_VTABLE))
        self.put(addr + 0xD8, struct.pack("<I", addr))
        self.put(addr + 0xAC, struct.pack("<iii", 100000, 75000, 10000))
        initial = dict(flags=0x4012, score=0, bombs=3, lives=3, weapon=0,
                       multiplier=1, fired=0, died=0, elapsed=0.0)
        initial.update(values)
        self.set_at(addr, **initial)
        return addr

    def set_at(self, addr, **values):
        for key, value in values.items():
            off, fmt = FIELDS[key]
            self.put(addr + off, struct.pack(fmt, value))

    def set(self, **values):
        self.set_at(self.player, **values)

    def chain(self, players):
        nodes = [p + 0xD8 for p in players]
        self.put(self.base + m.PLAYER_LIST, struct.pack("<I", nodes[0] if nodes else self.base + m.PLAYER_SENTINEL))
        for i, p in enumerate(players):
            nxt = nodes[i + 1] if i + 1 < len(nodes) else self.base + m.PLAYER_SENTINEL
            self.put(p + 0xD8, struct.pack("<II", p, nxt))

    def state(self, value):
        self.put(self.base + m.GAME_STATE, struct.pack("<i", value))

    def high(self, value):
        self.put(self.base + m.HIGH_SCORE, struct.pack("<q", value))

    def board(self, scores):
        self.put(self.base + m.LEADERBOARD, leaderboard(scores))


class GeometryWarsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.mem = FakeMemory()
        self.adapters = []
        self.adapter = self.make(self.mem)

    def tearDown(self):
        for a in self.adapters:
            a.close()
        self.tmp.cleanup()

    def make(self, mem=None, **kw):
        kw.setdefault("background", False)
        if mem is not None:
            kw.setdefault("save_dirs", [self.dir])
            a = m.GeometryWarsAdapter(memory_backend=mem, **kw)
        else:
            a = m.GeometryWarsAdapter(**kw)
        self.adapters.append(a)
        return a

    def poll(self, **values):
        self.mem.set(**values)
        return [s for s, _ in self.adapter.poll_telemetry()]

    def fresh(self, **values):
        mem = FakeMemory()
        mem.set(**values)
        a = self.make(mem)
        return [s for s, _ in a.poll_telemetry()]

    def test_initial_player_unlocks_nothing(self):
        self.assertEqual(self.poll(), [])

    def test_multiplier_threshold(self):
        self.assertEqual(self.poll(multiplier=9), [])
        self.assertEqual(self.poll(multiplier=10), ["multitastic"])
        self.assertEqual(self.fresh(multiplier=20), ["multitastic"])

    def test_lives_threshold(self):
        self.assertEqual(self.poll(lives=8), [])
        self.assertEqual(self.poll(lives=9), ["mad-cat-skillz"])
        self.assertEqual(self.fresh(lives=12), ["mad-cat-skillz"])

    def test_bombs_threshold(self):
        self.assertEqual(self.poll(bombs=8), [])
        self.assertEqual(self.poll(bombs=9), ["quartermaster"])
        self.assertEqual(self.fresh(bombs=15), ["quartermaster"])

    def test_pacifism(self):
        self.assertEqual(self.poll(elapsed=59.99, fired=0, died=0), [])
        self.assertEqual(self.poll(elapsed=60.0, fired=0, died=0), ["pacifism"])
        self.assertEqual(self.fresh(elapsed=90.0, fired=1), [])
        self.assertEqual(self.fresh(elapsed=90.0, fired=0, died=1), [])
        self.assertEqual(self.fresh(elapsed=90.0, fired=1, died=1), [])

    def test_pacifism_after_missed_shot_or_bomb(self):
        for weapon in (0, 1, 2, 3):
            with self.subTest(weapon=weapon):
                self.assertEqual(self.fresh(elapsed=61, fired=1, score=0, bombs=3, weapon=weapon), [])

    def test_score_and_deathless_thresholds(self):
        thresholds = (100000, 250000, 500000, 1000000)
        for threshold in thresholds:
            for delta in (-1, 0):
                score = threshold + delta
                reached = [n for n in thresholds if score >= n]
                scores = [f"score-{n}" for n in reached]
                survived = [f"survived-{n}" for n in reached]
                with self.subTest(score=score):
                    self.assertEqual(self.fresh(score=score, fired=1), scores + survived)
                    self.assertEqual(self.fresh(score=score, fired=1, died=1, lives=3), scores)

    def test_64_bit_score(self):
        got = self.poll(score=(1 << 32) + 5, fired=1, died=1)
        self.assertEqual(got, [f"score-{n}" for n in (100000, 250000, 500000, 1000000)])

    def test_all_twelve_live_and_no_duplicates(self):
        got = self.poll(elapsed=60)
        got += self.poll(score=1000000, fired=1, lives=9, bombs=9, multiplier=10)
        self.assertEqual(set(got), set(EXPECTED))
        self.assertEqual(len(got), 12)
        self.assertEqual(self.poll(), [])

    def test_new_run_does_not_inherit_previous_flags(self):
        self.assertEqual(self.poll(elapsed=10, fired=1, died=1), [])
        self.mem.state(0)
        self.assertEqual(self.poll(), [])
        p = self.mem.add_player(0x10010000, elapsed=60)
        self.mem.chain([p])
        self.mem.state(2)
        self.assertEqual(self.poll(), ["pacifism"])

    def test_game_state_gating(self):
        for state in (-1, 0, 1, 4, 5):
            with self.subTest(state=state):
                mem = FakeMemory()
                mem.set(score=1000000, lives=9, bombs=9, multiplier=10, elapsed=60)
                mem.state(state)
                self.assertIsNone(m.GeometryWarsReader(mem).player_snapshot())
                self.assertEqual(self.make(mem).poll_telemetry(), [])
        for state in (2, 3):
            with self.subTest(state=state):
                mem = FakeMemory()
                mem.set(multiplier=10)
                mem.state(state)
                self.assertEqual([s for s, _ in self.make(mem).poll_telemetry()], ["multitastic"])

    def test_linked_list_skips_deleted_nodes(self):
        first = self.mem.add_player(0x10010000, flags=1, score=1000000, multiplier=10)
        second = self.mem.add_player(0x10020000, flags=0x4013, lives=9)
        self.mem.chain([first, second, self.mem.player])
        reader = m.GeometryWarsReader(self.mem)
        self.assertEqual(reader.find_player(self.mem.base), self.mem.player)
        self.assertEqual(self.poll(), [])
        self.mem.set(bombs=9)
        self.assertEqual(self.poll(), ["quartermaster"])
        self.mem.set(flags=1, multiplier=10)
        self.assertIsNone(reader.player_snapshot())
        self.assertEqual(self.poll(), [])

    def test_empty_null_cyclic_and_invalid_lists(self):
        reader = m.GeometryWarsReader(self.mem)
        self.mem.chain([])
        self.assertIsNone(reader.player_snapshot())
        self.mem.put(self.mem.base + m.PLAYER_LIST, struct.pack("<I", 0))
        self.assertIsNone(reader.player_snapshot())
        self.mem.put(self.mem.base + m.PLAYER_LIST, struct.pack("<I", 0x30000000))
        self.assertIsNone(reader.player_snapshot())
        self.mem.chain([self.mem.player])
        self.mem.set(flags=1)
        self.mem.put(self.mem.player + 0xDC, struct.pack("<I", self.mem.player + 0xD8))
        self.assertIsNone(reader.player_snapshot())

    def test_vtable_and_relocated_base(self):
        self.mem.set(multiplier=10)
        self.mem.put(self.mem.player, struct.pack("<I", self.mem.base + m.PLAYER_VTABLE + 4))
        self.assertEqual(self.poll(), [])
        self.mem.put(self.mem.player, struct.pack("<I", self.mem.base + m.PLAYER_VTABLE))
        self.assertEqual(self.poll(), ["multitastic"])
        for relocated_signature in (False, True):
            mem = FakeMemory(base=0x20000000)
            if relocated_signature:
                mem.put(mem.base + 0x24BE0, b"\xA1" + struct.pack("<I", mem.base + m.PLAYER_LIST))
            mem.set(lives=9)
            self.assertEqual([s for s, _ in self.make(mem).poll_telemetry()], ["mad-cat-skillz"])

    def test_signatures_required_and_retried_after_unpacking(self):
        for offset, sig in m.SIGNATURES.items():
            with self.subTest(offset=hex(offset)):
                mem = FakeMemory()
                mem.set(multiplier=10)
                mem.high(1000000)
                mem.put(mem.base + offset, b"\0" * len(sig))
                a = self.make(mem)
                self.assertEqual(a.poll_telemetry(), [])
                mem.put(mem.base + offset, sig)
                self.assertIn("multitastic", [s for s, _ in a.poll_telemetry()])

    def test_inconsistent_and_invalid_snapshots(self):
        reader = m.GeometryWarsReader(self.mem)
        self.mem.set(score=100000, elapsed=60)
        count = [0]

        def change(addr, size):
            if addr == self.mem.player and size == m.PLAYER_SIZE:
                count[0] += 1
                if count[0] == 2:
                    self.mem.set(died=1, lives=2, fired=1)
        self.mem.hook = change
        self.assertIsNone(reader.player_snapshot())
        self.mem.hook = None
        self.assertEqual(self.poll(), ["score-100000"])

        def pause(addr, size):
            if addr == self.mem.player and size == m.PLAYER_SIZE:
                self.mem.state(0)
        self.mem.hook = pause
        self.assertIsNone(reader.player_snapshot())
        self.mem.hook = None
        self.mem.state(2)

        for values in ({"score": -1}, {"elapsed": float("nan")}, {"elapsed": -1.0},
                       {"fired": 2}, {"died": 2}, {"multiplier": 0}, {"lives": -1}):
            with self.subTest(values=values):
                mem = FakeMemory()
                mem.set(**values)
                self.assertIsNone(m.GeometryWarsReader(mem).player_snapshot())
        self.mem.put(self.mem.player + 0xAC, struct.pack("<iii", 0, 0, 0))
        self.assertIsNone(reader.player_snapshot())

    def test_high_score_and_memory_leaderboard(self):
        self.mem.state(0)
        self.mem.high(250000)
        self.assertEqual(self.poll(), ["score-100000", "score-250000"])
        self.mem.board([1000000, 250000])
        self.assertEqual(self.poll(), ["score-500000", "score-1000000"])
        mem = FakeMemory()
        mem.high(-1)
        mem.board([-5])
        self.assertEqual(self.make(mem).poll_telemetry(), [])

    def test_data_bin_parsing(self):
        parsed = self.adapter.parse_save(leaderboard([100000, 500000, 250000]))
        self.assertEqual(parsed["high_score"], 500000)
        self.assertEqual(parsed["entries"][0]["name"], "Player")
        self.assertEqual(parsed["unlocked"], ["score-100000", "score-250000", "score-500000"])
        self.assertEqual(self.adapter.parse_save(leaderboard())["unlocked"], [])
        for bad in (b"", b"JBOA" + bytes(316)[:0], leaderboard()[:-1], leaderboard() + b"\0",
                    leaderboard([-1]), leaderboard([m.MAX_SCORE + 1]), b"JBOA" + bytes(11929), None, "text"):
            with self.subTest(kind=type(bad).__name__, size=len(bad) if bad is not None else None):
                self.assertIsNone(self.adapter.parse_save(bad))

    def test_startup_data_bin_fallback_is_read_only(self):
        folder = self.dir / "Bizarre Creations" / "Geometry Wars Retro Evolved"
        folder.mkdir(parents=True)
        path = folder / "data.bin"
        raw = leaderboard([1000000])
        path.write_bytes(raw)
        (folder / "config.xml").write_text("<config/>")
        (folder / "GW2_PC.dat").write_bytes(b"JBOA")
        before = path.stat().st_mtime_ns
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.dir)}):
            a = self.make(state_path=self.dir / "state.json", process_finder=lambda: [])
            self.assertEqual(a.list_save_files(), [path])
            got = [s for s, _ in a.poll_telemetry()]
            self.assertEqual(got, [f"score-{n}" for n in (100000, 250000, 500000, 1000000)])
            self.assertEqual(a.poll_telemetry(), [])
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(path.stat().st_mtime_ns, before)
        self.assertEqual(self.adapter.list_save_files([str(path)]), [path])

    def test_generic_save_watcher_integration(self):
        path = self.dir / "data.bin"
        path.write_bytes(leaderboard([100000]))
        import legacyachievements_watcher as w
        watcher = w.MultiGameWatcher.__new__(w.MultiGameWatcher)
        watcher.cfg = {}
        watcher.args = mock.Mock(no_sync=True)
        watcher.adapters = {8400: self.adapter}
        watcher.save_state = {}
        watcher.announce = mock.Mock()
        with mock.patch.object(w, "log"):
            watcher.poll_saves()
            watcher.poll_saves()
            self.assertEqual(watcher.announce.call_args_list, [])
            path.write_bytes(leaderboard([250000]))
            watcher.poll_saves()
            watcher.poll_saves()
        self.assertEqual([c.args[1] for c in watcher.announce.call_args_list], ["score-250000"])
        self.assertEqual(self.adapter.poll_telemetry(), [])

    def test_persistence_and_process_reattach(self):
        state = self.dir / "watcher" / "state.json"
        first = FakeMemory()
        first.set(elapsed=60)
        current = [first]
        pids = [[11]]
        now = [0.0]
        a = self.make(state_path=state, save_dirs=[self.dir], process_finder=lambda: pids[0],
                      memory_factory=lambda pid: current[0], clock=lambda: now[0])
        self.assertEqual([s for s, _ in a.poll_telemetry()], ["pacifism"])
        first.attached = False
        pids[0] = []
        self.assertEqual(a.poll_telemetry(), [])
        self.assertTrue(first.closed)
        second = FakeMemory()
        second.set(multiplier=10)
        current[0] = second
        pids[0] = [22]
        now[0] = 3.0
        self.assertEqual([s for s, _ in a.poll_telemetry()], ["multitastic"])
        a.close()
        self.assertTrue(second.closed)
        restored = self.make(FakeMemory(), state_path=state)
        self.assertEqual({s for s, _ in restored.poll_telemetry()}, {"pacifism", "multitastic"})

    def test_background_sampling_captures_transient_unlock(self):
        a = self.make(self.mem, background=True)
        self.assertEqual(a.poll_telemetry(), [])
        with a._lock:
            self.mem.set(multiplier=10)
        deadline = time.monotonic() + 2
        while not a.has_pending() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(a.has_pending())
        with a._lock:
            self.mem.set(multiplier=1, died=1)
        self.assertEqual([s for s, _ in a.poll_telemetry()], ["multitastic"])

    def test_windows_backend_is_read_only(self):
        from games import fallout_3_22370 as f
        self.assertEqual(f.READ_ONLY_ACCESS, 0x0410)
        source = (PLUGIN / "watcher/games/geowars_8400.py").read_text()
        ast.parse(source)
        for forbidden in ("WriteProcessMemory", "VirtualAlloc", "VirtualProtect", "CreateRemoteThread"):
            self.assertNotIn(forbidden, source)

        class Backend:
            def __init__(self, pid):
                self.pid = pid
                self.handle = 1
                self._base = 0
        from games import syberia2_46510
        with mock.patch.object(f, "WindowsFallout3MemoryBackend", Backend), \
             mock.patch.object(syberia2_46510, "_modules", return_value={"geometrywars.exe": {"base": 0x400000}}):
            backend = m.open_memory(123)
            self.assertEqual(backend.module_base(), 0x400000)

    def test_catalog_points_rules_and_icons(self):
        d = json.loads((PLUGIN / "data/8400.json").read_text())
        ach = d["achievements"]
        self.assertEqual(d["appid"], 8400)
        self.assertEqual(d["game"], "Geometry Wars: Retro Evolved")
        self.assertEqual(len(ach), 12)
        self.assertEqual(sum(a["points"] for a in ach), 1000)
        self.assertEqual({a["slug"]: a["points"] for a in ach}, EXPECTED)
        self.assertEqual(list(self.adapter.catalog), list(EXPECTED))
        self.assertEqual(set(m.ALL_SLUGS), set(EXPECTED))
        names = {f"{s}.png" for s in EXPECTED}
        for sub in ("", "locked"):
            folder = PLUGIN / "data/icons/8400" / sub
            self.assertEqual({p.name for p in folder.glob("*.png")}, names)
            if ART.is_dir():
                self.assertEqual({p.name for p in (ART / sub).glob("*.png")}, names)
        for a in ach:
            s = a["slug"]
            self.assertEqual(a["trigger_rule"], m.trigger_rule(s))
            self.assertEqual(json.loads(json.dumps(a["trigger_rule"])), a["trigger_rule"])
            self.assertEqual(a["icon"], f"icons/8400/{s}.png")
            self.assertEqual(a["lockedIcon"], f"icons/8400/locked/{s}.png")
            for sub in ("", "locked"):
                raw = (PLUGIN / "data/icons/8400" / sub / f"{s}.png").read_bytes()
                self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(struct.unpack(">II", raw[16:24]), (256, 256))
                if ART.is_dir():
                    self.assertEqual(raw, (ART / sub / f"{s}.png").read_bytes())
            self.assertNotEqual((PLUGIN / "data" / a["icon"]).read_bytes(),
                                (PLUGIN / "data" / a["lockedIcon"]).read_bytes())
        for kind in ("hero", "thumb"):
            self.assertTrue((PLUGIN / f"data/headers/8400-{kind}.jpg").is_file())

    def test_registration_and_versions(self):
        self.assertIs(games.ADAPTER_CLASSES[8400], m.GeometryWarsAdapter)
        self.assertIn(8400, games.DEFAULT_ACTIVE_APPIDS)
        self.assertIs(games.find_adapter_for_process("GeometryWars.exe", {8400: self.adapter}), self.adapter)
        lua = (PLUGIN / "backend/main.lua").read_text()
        self.assertRegex(lua, r"local SUPPORTED_DEFAULT = \{[^}]*\b8400\b")
        self.assertIn('local PLUGIN_VERSION = "0.46.1"', lua)
        self.assertIn("appid == 8400", lua)
        for name in ("plugin.json", "package.json"):
            self.assertEqual(json.loads((PLUGIN / name).read_text())["version"], "0.46.1")
        self.assertIn(8400, json.loads((PLUGIN / "watcher/config.example.json").read_text())["games"])
        import legacyachievements_watcher as w
        self.assertEqual(w.WATCHER_VERSION, "0.46.1")
        self.assertIn(8400, w.DEFAULT_MULTI_CONFIG["games"])

    def test_existing_config_migration(self):
        import auto_config
        import legacyachievements_watcher as w
        path = self.dir / "config.json"
        path.write_text(json.dumps({"games": [22320], "username": "tester", "site_url": "https://example.com"}))
        auto_config.initialize(path, self.dir / "fallback.json", w.DEFAULT_MULTI_CONFIG, explicit=path, log=lambda _: None)
        d = json.loads(path.read_text())
        self.assertIn(8400, d["games"])
        self.assertEqual(d["username"], "tester")
        d["games"] = [22320]
        path.write_text(json.dumps(d))
        auto_config.initialize(path, self.dir / "fallback.json", w.DEFAULT_MULTI_CONFIG, explicit=path, log=lambda _: None)
        self.assertEqual(json.loads(path.read_text())["games"], [22320])


if __name__ == "__main__":
    unittest.main()
