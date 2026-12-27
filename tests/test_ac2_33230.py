"""Assassin's Creed II catalog, saves, live events, monotonic merging, and bridge installation."""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))

import auto_config
import games
from games import ac2_33230 as m


def u32(n):
    return struct.pack("<I", n)


def rec(cid, tag, payload):
    body = bytes.fromhex(cid) + bytes(6) + bytes.fromhex(tag) + payload
    return u32(len(body)) + body


def num(cid, value):
    return rec(cid, "07000B", u32(value))


def boolean(cid, value):
    return rec(cid, "00000B", bytes([int(value)]))


def text(cid, value):
    b = value.encode()
    return rec(cid, "1A000B", u32(len(b)) + b)


def cont(cid, children=()):
    inner = b"".join(children)
    return bytes.fromhex(cid) + u32(len(inner) + 8) + u32(len(inner)) + inner + bytes(4)


def composite(cid, children):
    children = list(children)
    return rec(cid, "1D0A0B", b"\x01" + u32(len(children)) + b"".join(children))


def save(missions=(), items=(), tasks=(), glyphs=(), stronghold=0, villa=None, options=False, incomplete=()):
    children = [text("6750BD78", "Options" if options else "Desmond")]
    for mid in missions:
        children.append(cont("13B2D75E", [rec("A0CBDA5F", "12000B", u32(mid)), num("4CB5E544", 100)]))
    for mid in incomplete:
        children.append(cont("13B2D75E", [rec("A0CBDA5F", "12000B", u32(mid)), num("4CB5E544", 50)]))
    if items:
        children.append(rec("3BF0D7EA", "1D090B", b"\x01" + u32(len(items)) + b"".join(u32(i) for i in items)))
    entries = []
    for oid, completed, count in tasks:
        entries.append(cont("01000001", [
            num("416F6A5B", oid), boolean("CDDE09B8", completed), num("E3A9BFCE", count)
        ]))
    children.append(cont("96CE1357", [composite("3993FDAE", entries)]))
    gs = []
    for i, solved in enumerate(glyphs):
        gs.append(cont("621C6A63", [
            boolean("3AE0FFDA", solved),
            rec("1F5F60AF", "12000B", u32(i + 1)),
        ]))
    children.append(cont("A1DFDF1C", [composite("00000002", gs)] if gs else []))
    villa_children = [num("28539421", stronghold)]
    if villa is not None:
        villa_children.append(rec("B2D6E808", "9D010B", b"\x01" + u32(len(villa)) + bytes(villa)))
    children.append(cont("85ABA99F", villa_children))
    header = bytearray(0x240)
    header[:4] = u32(548)
    ident = "ACII ".encode("utf-16le")
    header[40:40 + len(ident)] = ident
    header[0x228:0x231] = bytes.fromhex("11000000ACDBFE0001")
    nested = [c for c in children[1:] if c[:4] != b"" and c[0:4] in (
            bytes.fromhex("13B2D75E"), bytes.fromhex("96CE1357"),
            bytes.fromhex("A1DFDF1C"), bytes.fromhex("85ABA99F"))]
    records = [c for c in children if c not in nested]
    return bytes(header) + cont("523BBEBD", records + [composite("7169621F", nested)])


def exe(timestamp=m.TIMESTAMP):
    b = bytearray(4096)
    b[:2] = b"MZ"
    struct.pack_into("<I", b, 0x3C, 0x80)
    b[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", b, 0x84, 0x14C)
    struct.pack_into("<I", b, 0x88, timestamp)
    struct.pack_into("<H", b, 0x98, 0x10B)
    struct.pack_into("<I", b, 0x98 + 28, 0x400000)
    struct.pack_into("<I", b, 0x98 + 56, m.IMAGE_SIZE)
    return bytes(b)


class AC2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.saves = self.dir / "saves"
        self.saves.mkdir()
        self.now = 100.0
        self.a = self.adapter()
        self.data = json.loads((PLUGIN / "data" / "33230.json").read_text(encoding="utf-8"))
        self.rows = self.data["achievements"]

    def tearDown(self):
        self.tmp.cleanup()

    def adapter(self, **kw):
        return m.AC2Adapter(
            state_path=self.dir / "state.json",
            telemetry_path=self.dir / "events.jsonl",
            save_dirs=[self.saves],
            auto_install=kw.pop("auto_install", False),
            clock=lambda: self.now,
            **kw,
        )

    def slug(self, n):
        return self.rows[n - 1]["slug"]

    def rule(self, n):
        return self.rows[n - 1]["trigger_rule"]["save_rule"]

    def write_events(self, events, mode="ab"):
        with (self.dir / "events.jsonl").open(mode) as f:
            for e in events:
                f.write((json.dumps(dict({"appid": 33230, "pid": 123}, **e)) + "\n").encode())

    def save_for(self, r):
        t = r["type"]
        if t == "missions":
            ids = [int(x["id"], 16) for x in r["missions"]]
            return save(missions=ids if r["mode"] == "all" else ids[:1])
        if t == "registry":
            return save(items=[int(x["id"], 16) for x in r["items"][:r["minimum"]]])
        if t == "accomplishments":
            return save(tasks=[(int(x["id"], 16), True, x.get("minimum", 1)) for x in r["tasks"]])
        if t == "glyphs":
            return save(glyphs=[r["mode"] == "solved"] * r["minimum"])
        if t == "scalar":
            return save(stronghold=r["value"])
        if t == "villa_buildings":
            v = list(r["baseline"])
            v[0] += 1
            return save(villa=v)
        self.fail(t)

    def live_for(self, row):
        t = row["trigger_rule"]
        r, live = t["save_rule"], t["live"]
        if live.get("aae_any"):
            return [{"type": "aae", "aae": live["aae_any"][0], "data": 0}]
        if live.get("aae_all"):
            return [{"type": "aae", "aae": e, "data": 0} for e in live["aae_all"]]
        if live.get("no_hitter"):
            return [{"type": "aae", "aae": 3}] + [{"type": "aae", "aae": 0x31}] * 10
        if r["type"] == "missions":
            ids = [int(x["id"], 16) for x in r["missions"]]
            return [{"type": "mission", "id": i} for i in (ids if r["mode"] == "all" else ids[:1])]
        if r["type"] == "registry":
            return [{"type": "item", "id": int(x["id"], 16)} for x in r["items"][:r["minimum"]]]
        if r["type"] == "accomplishments":
            return [{"type": "accomplishment", "id": int(x["id"], 16), "state": 3,
                     "count": x.get("minimum", 1)} for x in r["tasks"]]
        self.fail(row["title"])

    def test_catalog_and_artwork(self):
        self.assertEqual(self.data["appid"], 33230)
        self.assertEqual(self.data["format"], "legacyachievements-library-v1")
        self.assertEqual(len(self.rows), 50)
        self.assertEqual(sum(a["points"] for a in self.rows), 1000)
        self.assertEqual(len({a["slug"] for a in self.rows}), 50)
        self.assertEqual(sum(a["trigger_rule"]["save_rule"] is not None for a in self.rows), 41)
        for i, a in enumerate(self.rows):
            self.assertEqual(a["order"], i)
            self.assertEqual(a["trigger_rule"]["achievement"], a["slug"])
            self.assertEqual(json.loads(json.dumps(a["trigger_rule"])), a["trigger_rule"])
            for key in ("icon", "lockedIcon"):
                p = PLUGIN / "data" / a[key]
                self.assertEqual(p.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        for kind in ("thumb", "hero"):
            self.assertEqual((PLUGIN / "data" / "headers" / f"33230-{kind}.jpg").read_bytes()[:2], b"\xff\xd8")

    def test_all_41_save_rules(self):
        self.assertEqual(self.a.parse_save(save())["unlocked"], [])
        for i, row in enumerate(self.rows):
            r = row["trigger_rule"]["save_rule"]
            if r is None:
                continue
            with self.subTest(title=row["title"]):
                parsed = self.a.parse_save(self.save_for(r))
                self.assertIsNotNone(parsed)
                self.assertIn(row["slug"], parsed["unlocked"])

    def test_save_negative_conditions(self):
        mid = int(self.rule(4)["missions"][0]["id"], 16)
        self.assertNotIn(self.slug(4), self.a.parse_save(save(incomplete=[mid]))["unlocked"])
        task = self.rule(26)["tasks"][0]
        oid = int(task["id"], 16)
        for completed, count in ((False, 1000), (True, 999)):
            self.assertNotIn(self.slug(26), self.a.parse_save(save(tasks=[(oid, completed, count)]))["unlocked"])
        p = self.a.parse_save(save(glyphs=[False], stronghold=119999, villa=self.rule(38)["baseline"]))
        self.assertIn(self.slug(42), p["unlocked"])
        for n in (20, 38, 43, 45):
            self.assertNotIn(self.slug(n), p["unlocked"])
        self.assertIsNone(self.a.parse_save(save(missions=[mid], options=True)))

    def test_invalid_saves(self):
        good = save()
        bad_header = bytearray(good)
        bad_header[40:42] = b"XX"
        for b in (b"", b"x" * 100, good[:-1], good + b"x", bytes(bad_header), good[:0x250]):
            self.assertIsNone(self.a.parse_save(b))

    def test_save_discovery_by_content(self):
        (self.saves / "custom-slot").write_bytes(save())
        (self.saves / "2.save").write_bytes(b"not a save")
        root = self.dir / "savegames"
        (root / "user" / "4").mkdir(parents=True)
        (root / "user" / "26").mkdir(parents=True)
        (root / "user" / "4" / "2.save").write_bytes(save())
        (root / "user" / "26" / "2.save").write_bytes(save())
        files = self.a.list_save_files([root])
        self.assertEqual(set(files), {self.saves / "custom-slot", root / "user" / "4" / "2.save"})

    def test_all_50_live_events(self):
        for i, row in enumerate(self.rows):
            with self.subTest(title=row["title"]):
                for p in (self.dir / "state.json", self.dir / "events.jsonl"):
                    if p.exists():
                        p.unlink()
                a = self.adapter()
                self.write_events(self.live_for(row))
                got = [s for s, _ in a.poll_telemetry()]
                self.assertIn(row["slug"], got)
                self.assertEqual(a.poll_telemetry(), [])

    def test_native_achievement_events(self):
        self.write_events([{"type": "achievement", "slug": r["slug"]} for r in self.rows])
        self.assertEqual(len(self.a.poll_telemetry()), 50)

    def test_no_hitter_resets(self):
        def send(events):
            self.write_events([{"type": "aae", "aae": e} for e in events])
            self.a.poll_telemetry()
        send([0x31] * 10)
        send([3] + [0x31] * 9 + [0x32] + [0x31] * 10)
        self.assertNotIn(self.slug(25), self.a.unlocked)
        send([4] + [0x31] * 10 + [3] + [0x31] * 9)
        self.assertNotIn(self.slug(25), self.a.unlocked)
        self.a = self.adapter()
        send([0x31])
        self.assertIn(self.slug(25), self.a.unlocked)

    def test_collection_events_and_exclusions(self):
        cape = self.rows[36]["trigger_rule"]["live"]["aae_all"]
        self.write_events([{"type": "aae", "aae": e} for e in cape[:-1] + [0x47]])
        self.write_events([{"type": "aae", "aae": 0x3D}] * 2)
        self.a.poll_telemetry()
        self.assertNotIn(self.slug(37), self.a.unlocked)
        self.assertNotIn(self.slug(44), self.a.unlocked)
        self.write_events([{"type": "aae", "aae": cape[-1]}, {"type": "aae", "aae": 0x3E}])
        self.write_events([{"type": "glyph", "index": i, "solved": True} for i in range(19)])
        self.write_events([{"type": "glyph", "index": 0, "solved": True}])
        self.a.poll_telemetry()
        self.assertIn(self.slug(37), self.a.unlocked)
        self.assertIn(self.slug(44), self.a.unlocked)
        self.assertNotIn(self.slug(20), self.a.unlocked)
        self.write_events([{"type": "glyph", "index": 19, "solved": True}])
        self.a.poll_telemetry()
        self.assertIn(self.slug(20), self.a.unlocked)

    def test_partial_malformed_and_rotated_log(self):
        path = self.dir / "events.jsonl"
        line = json.dumps({"type": "aae", "aae": 0x2C}).encode()
        path.write_bytes(b"bad json\n[]\n" + line[:8])
        self.assertEqual(self.a.poll_telemetry(), [])
        with path.open("ab") as f:
            f.write(line[8:] + b"\n")
        self.assertEqual([s for s, _ in self.a.poll_telemetry()], [self.slug(22)])
        self.a = self.adapter()
        # Persisted unlocks are offered again after restart; the watcher suppresses duplicates.
        self.assertEqual([s for s, _ in self.a.poll_telemetry()], [self.slug(22)])
        self.write_events([{"type": "aae", "aae": 0x37}], mode="wb")
        self.assertEqual([s for s, _ in self.a.poll_telemetry()], [self.slug(21)])
        path.write_bytes(b"")
        self.a.poll_telemetry()
        self.write_events([{"type": "aae", "aae": 0x3A}])
        self.assertEqual([s for s, _ in self.a.poll_telemetry()], [self.slug(41)])

    def test_invalid_events_ignored(self):
        for e in (
            None, [], {"type": "achievement", "slug": "unknown"},
            {"type": "achievement", "slug": []},
            {"type": "mission", "id": "1"}, {"type": "item", "id": True},
            {"type": "aae", "aae": -1}, {"type": "aae", "aae": 0x2C, "appid": 1},
            {"type": "glyph", "index": 20, "solved": True},
            {"type": "accomplishment", "id": 1, "state": 1, "count": 10},
        ):
            self.assertFalse(self.a.process_event(e))
        self.assertEqual(self.a.unlocked, set())

    def test_monotonic_merging(self):
        feathers = [int(x["id"], 16) for x in self.rule(47)["items"]]
        statues = [int(x["id"], 16) for x in self.rule(19)["items"]]
        old = save(items=feathers[:60] + statues[:4], glyphs=[True] * 5, stronghold=50000)
        self.a.evaluate_save_unlocks(self.a.parse_save(old))
        for i in feathers[60:99]:
            self.a.process_event({"type": "item", "id": i})
        self.a.process_event({"type": "aae", "aae": 0x2C})
        self.a.process_event({"type": "aae", "aae": 0x3D})
        before = self.a.progress
        self.a.evaluate_save_unlocks(self.a.parse_save(save()))
        self.a.evaluate_save_unlocks(self.a.parse_save(old))
        self.assertEqual(self.a.progress, before)
        self.a.process_event({"type": "item", "id": feathers[99]})
        self.assertIn(self.slug(47), self.a.unlocked)

        tasks = self.rule(44)["tasks"]
        first = save(tasks=[(int(tasks[0]["id"], 16), True, 1)])
        self.a.evaluate_save_unlocks(self.a.parse_save(first))
        self.a.evaluate_save_unlocks(self.a.parse_save(save(tasks=[(int(tasks[0]["id"], 16), False, 0)])))
        self.a.process_event({"type": "accomplishment", "id": int(tasks[1]["id"], 16), "state": 3, "count": 1})
        self.assertIn(self.slug(44), self.a.unlocked)

        self.a.close()
        restored = self.adapter()
        self.assertEqual(restored.progress, self.a.progress)
        self.assertEqual(restored.unlocked, self.a.unlocked)
        self.assertIn(self.slug(22), restored.unlocked)

    def test_live_events_precede_save_scan(self):
        (self.saves / "2.save").write_bytes(self.save_for(self.rule(4)))
        self.write_events([{"type": "aae", "aae": 0x2C}])
        first = [s for s, _ in self.a.poll_telemetry()]
        self.assertEqual(first, [self.slug(22)])
        second = [s for s, _ in self.a.poll_telemetry()]
        self.assertIn(self.slug(4), second)
        (self.saves / "2.save").write_bytes(save())
        self.now += 10
        self.a.poll_telemetry()
        self.assertTrue({self.slug(4), self.slug(22)} <= self.a.unlocked)

    def game(self, timestamp=m.TIMESTAMP):
        g = self.dir / "game"
        g.mkdir(exist_ok=True)
        (g / "AssassinsCreedIIGame.exe").write_bytes(exe(timestamp))
        return g

    def test_install_and_update_bridge(self):
        g = self.game()
        (g / "dinput8.dll").write_bytes(b"EaglePatch")
        self.assertEqual(m.install_bridge(g), "installed")
        original = (g / "winmm.dll").read_bytes()
        self.assertEqual(m.install_bridge(g), "current")
        marker = json.loads((g / m.INSTALL_MARKER).read_text())
        self.assertEqual(marker["sha256"], m.sha256(original))
        newer = self.dir / "new.dll"
        newer.write_bytes(original + b"new")
        self.assertEqual(m.install_bridge(g, newer, running=True), "deferred")
        self.assertEqual((g / "winmm.dll").read_bytes(), original)
        self.assertEqual(m.install_bridge(g, newer), "updated")
        self.assertEqual((g / "winmm.dll.legacyachievements.bak").read_bytes(), original)
        self.assertEqual((g / "winmm.dll").read_bytes(), original + b"new")
        self.assertEqual((g / "dinput8.dll").read_bytes(), b"EaglePatch")

    def test_preserve_third_party_and_modified_bridge(self):
        g = self.game()
        target = g / "winmm.dll"
        target.write_bytes(b"third party")
        self.assertEqual(m.install_bridge(g), "conflict")
        self.assertEqual(target.read_bytes(), b"third party")
        target.unlink()
        self.assertEqual(m.install_bridge(g), "installed")
        modified = target.read_bytes() + b"modified"
        target.write_bytes(modified)
        self.assertEqual(m.install_bridge(g), "conflict")
        self.assertEqual(target.read_bytes(), modified)

    def test_unsupported_game_and_auto_install(self):
        g = self.game(timestamp=1)
        self.assertEqual(m.install_bridge(g), "unsupported")
        self.assertFalse((g / "winmm.dll").exists())
        (g / "AssassinsCreedIIGame.exe").write_bytes(exe())
        a = self.adapter(auto_install=True, game_dirs=[g], process_finder=lambda: [])
        a.poll_telemetry()
        self.assertTrue((g / "winmm.dll").is_file())

    def test_bridge_binary(self):
        b = (PLUGIN / "extras" / "ac2_winmm_bridge.dll").read_bytes()
        self.assertEqual(b[:2], b"MZ")
        pe = struct.unpack_from("<I", b, 0x3C)[0]
        self.assertEqual(struct.unpack_from("<H", b, pe + 4)[0], 0x14C)
        self.assertIn(m.BRIDGE_MARKER, b)
        source = (PLUGIN / "extras" / "ac2_winmm_bridge.cpp").read_text()
        for row in self.rows:
            self.assertIn('"' + row["slug"] + '"', source)
        for address in ("0x008FF570", "0x00AE2E70", "0x00AE2EA0"):
            self.assertIn(address, source)

    def test_registration_and_one_time_enable(self):
        self.assertIs(games.ADAPTER_CLASSES[33230], m.AC2Adapter)
        self.assertIn(33230, games.DEFAULT_ACTIVE_APPIDS)
        self.assertIs(games.find_adapter_for_process("AssassinsCreedIIGame.exe", {33230: self.a}), self.a)
        import legacyachievements_watcher as w
        self.assertIn(33230, w.DEFAULT_MULTI_CONFIG["games"])
        self.assertIn(33230, json.loads((PLUGIN / "watcher" / "config.example.json").read_text())["games"])
        path = self.dir / "config.json"
        path.write_text(json.dumps({"games": [22320], "username": "tester"}))
        auto_config.initialize(path, self.dir / "fallback.json", w.DEFAULT_MULTI_CONFIG, explicit=path, log=lambda _: None)
        d = json.loads(path.read_text())
        self.assertIn(33230, d["games"])
        self.assertTrue(d["ac2_33230_added"])
        d["games"] = [22320]
        path.write_text(json.dumps(d))
        auto_config.initialize(path, self.dir / "fallback.json", w.DEFAULT_MULTI_CONFIG, explicit=path, log=lambda _: None)
        self.assertEqual(json.loads(path.read_text())["games"], [22320])


if __name__ == "__main__":
    unittest.main()
