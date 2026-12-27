"""Far Cry 2 (19900) catalog, campaign saves, live events, sectors, and bridge installation."""
from __future__ import annotations

import copy
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(HERE.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))

import auto_config
import games
from games import farcry2_19900 as m


def u32(n):
    return struct.pack("<I", n)


def text(s):
    b = s.encode()
    return u32(len(b)) + b


def node(name, values=None, children=()):
    return (name, values or {}, list(children))


def save_bytes(children=(), world="world1", position=(1500.0, 3500.0, 10.0)):
    objects = 0
    slots = 0

    def count(n):
        return bytes([n]) if n < 254 else bytes([255]) + u32(n)

    def encode(n):
        nonlocal objects, slots
        name, values, kids = n
        objects += 1
        slots += len(kids)
        out = count(len(kids)) + u32(m.crc(name)) + count(len(values))
        for k, v in values.items():
            if isinstance(v, str):
                v = v.encode() + b"\0"
            elif isinstance(v, int):
                v = bytes([v]) if v < 256 else u32(v)
            key = k if isinstance(k, int) else m.crc(k)
            out += u32(key) + count(len(v)) + v
        for k in kids:
            out += encode(k)
        return out

    children = list(children)
    if not any(c[0] == "MissionManagement" for c in children):
        children.append(node("MissionManagement", children=[node("SideMissions")]))
    body = encode(node("Root", children=children))
    return (
        u32(10) + u32(m.crc("CCampaignGameFile")) + struct.pack("<3f", *position)
        + text(world) + text("Player") + u32(1) + u32(0) + u32(1)
        + struct.pack("<4I", 0, 0, 0, 0) + u32(0) + u32(0) + u32(0)
        + b"nbCF" + struct.pack("<HHII", 2, 0, objects, slots) + body
    )


def mission(name, subverted=0, faction="Blue"):
    return node("Mission", {"Id": name, "Completed": 1, "Subverted": subverted, "Faction": faction})


def header(timestamp=m.TIMESTAMP):
    b = bytearray(4096)
    b[:2] = b"MZ"
    struct.pack_into("<I", b, 0x3C, 0x80)
    b[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", b, 0x84, 0x14C)
    struct.pack_into("<I", b, 0x88, timestamp)
    return bytes(b)


class FakeMemory:
    def __init__(self):
        self.mem = {}
        self.put(m.PREFERRED_BASE, header())
        for rva, sig in m.SIGNATURES.items():
            self.put(m.PREFERRED_BASE + rva, sig)
        self.closed = False

    def put(self, address, data):
        for i, b in enumerate(data):
            self.mem[address + i] = b

    def word(self, address, value):
        self.put(address, u32(value))

    def string(self, address, value):
        b = value.encode()
        if len(b) < 16:
            self.put(address, b.ljust(16, b"\0") + u32(len(b)) + u32(15))
        else:
            ptr = address + 0x1000
            self.put(ptr, b)
            self.put(address, (u32(ptr) + b"\0" * 12) + u32(len(b)) + u32(len(b)))

    def module_base(self):
        return m.PREFERRED_BASE

    def read_bytes(self, address, size):
        return bytes(self.mem.get(address + i, 0) for i in range(size))

    def close(self):
        self.closed = True

    def player(self, world, x, y):
        self.word(0x116066A0, 0x02000000)
        self.string(0x020000C8, world)
        self.word(0x11645578, 0x02100000)
        self.word(0x02100004, 0x02200000)
        self.word(0x02100008, 1)
        self.word(0x02200000, 0x02300000)
        self.word(0x02300004, 0x02400000)
        self.word(0x02400010, 0x02500000)
        self.put(0x02500008, struct.pack("<3f", x, y, 10.0))

    def missions(self, grin=0, convoys=0, assassinations=0, library=()):
        self.word(0x11644D74, 0x03000000)
        self.put(0x0300009C, b"\1")
        self.word(0x03000098, 0x03100000)
        self.word(0x03100008, 0x03200000)
        self.word(0x0310000C, 1)
        self.put(0x03200000, u32(0) + u32(0x03300000))
        mgr = 0x03300000
        self.word(mgr, 0x10E9F6A0)
        self.put(mgr + 0x128, bytes([grin, 0, convoys, 0, assassinations]))
        lib = 0x03400000
        self.word(mgr + 0x5C, lib)
        self.word(mgr + 0x60, len(library))
        for i, (name, subverted) in enumerate(library):
            rec = lib + i * 0x54
            self.string(rec + 0x0C, name)
            self.put(rec + 0x40, b"\1")
            self.put(rec + 0x4E, bytes([subverted]))


def event(eid, **params):
    keys = {
        "world": m.K_WORLD, "script": m.K_DOMINO, "item": m.K_ITEM,
        "mission": m.K_MISSION, "diamonds": m.K_DIAMONDS, "subverted": m.K_SUBVERTED,
    }
    out = []
    for k, v in params.items():
        if k == "safehouse":
            lo, hi = struct.unpack("<II", v)
            out.append({"key": m.K_SAFEHOUSE, "value": lo, "value_hi": hi})
        else:
            out.append({"key": keys[k], "value": m.crc(v.lower()) if isinstance(v, str) else v})
    return {"ev_id": eid, "pid": 1234, "params": out}


def parse_public_save(path):
    try:
        _, results, _ = m.evaluate_bytes(Path(path).read_bytes())
        return [k for k, v in results.items() if v]
    except Exception:
        return None


class FarCry2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.saves = self.dir / "saves"
        self.saves.mkdir()
        self.mem = FakeMemory()
        self.now = 100.0
        self.adapter = self.make()

    def tearDown(self):
        self.tmp.cleanup()

    def make(self):
        return m.FarCry2Adapter(
            memory_backend=self.mem,
            state_path=self.dir / "farcry2_19900_state.json",
            telemetry_path=self.dir / "farcry2_19900_events.jsonl",
            save_dirs=[self.saves],
            auto_install=False,
            clock=lambda: self.now,
        )

    def poll(self, adapter=None):
        self.now += 6
        return set(dict((adapter or self.adapter).poll_telemetry()))

    def append(self, *events):
        with self.adapter.telemetry_path.open("ab") as f:
            for e in events:
                f.write((json.dumps(e) + "\n").encode())

    def write_save(self, name, data, mtime):
        p = self.saves / name
        p.write_bytes(data)
        os.utime(p, (mtime, mtime))
        return p

    def test_catalog_schema_points_icons_and_headers(self):
        d = json.loads((PLUGIN / "data/19900.json").read_text())
        ref = json.loads((PLUGIN / "data/24880.json").read_text())
        self.assertEqual(set(d), set(ref))
        self.assertEqual((d["appid"], d["game"]), (19900, "Far Cry 2"))
        achs = d["achievements"]
        self.assertEqual(len(achs), 33)
        self.assertEqual(sum(a["points"] for a in achs), 1000)
        self.assertEqual(len({a["slug"] for a in achs}), 33)
        for a in achs:
            self.assertEqual(set(a), set(ref["achievements"][0]))
            self.assertEqual(a["trigger_rule"]["type"], "farcry2_19900")
            self.assertEqual(a["trigger_rule"]["achievement"], a["slug"])
            for key in ("icon", "lockedIcon"):
                self.assertEqual((PLUGIN / "data" / a[key]).read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        for kind in ("hero", "thumb"):
            self.assertTrue((PLUGIN / f"data/headers/19900-{kind}.jpg").is_file())

    def test_registration_and_one_time_auto_enable(self):
        import legacyachievements_watcher as w
        self.assertIs(games.ADAPTER_CLASSES[19900], m.FarCry2Adapter)
        self.assertIn(19900, games.DEFAULT_ACTIVE_APPIDS)
        self.assertIn(19900, w.DEFAULT_MULTI_CONFIG["games"])
        self.assertIn(19900, json.loads((PLUGIN / "watcher/config.example.json").read_text())["games"])
        self.assertIn("appid == 19900", (PLUGIN / "backend/main.lua").read_text())
        cfg = self.dir / "config.json"
        cfg.write_text(json.dumps({"games": [21000], "username": "tester", "site_url": "https://example.com"}))
        def init():
            auto_config.initialize(cfg, self.dir / "fallback.json", w.DEFAULT_MULTI_CONFIG, explicit=cfg, log=lambda _: None)
            return json.loads(cfg.read_text())
        saved = init()
        self.assertIn(19900, saved["games"])
        self.assertTrue(saved["farcry2_19900_added"])
        saved["games"].remove(19900)
        cfg.write_text(json.dumps(saved))
        self.assertNotIn(19900, init()["games"])

    def test_parse_campaign_save(self):
        houses = [
            node("House", {"Id": struct.pack("<II", i + 1, 7)}, [node("CSafeHouseComponent", {"bLocked": 0})])
            for i in range(27)
        ]
        data = save_bytes([
            node("MissionManagement", children=[
                node("StoryMission", children=[mission("A1SM01"), mission("A1SM02")]),
                node("LibraryMission", children=[mission("A1LM01", 1, "Blue"), mission("A1LM04", 0, "Red")]),
                node("SideMissions", {"CompletedConvoyMissions": 8, "CompletedAssassinationMissions": 1}),
            ]),
            node("PlayerStats", children=[
                node("Names", children=[node("Name", {"Name": u32(m.crc("diamond_found"))})]),
                node("Values", children=[node("Value", {"Value": u32(1000)})]),
            ]),
            node("PersistenceDB", {"World": u32(m.crc("world2"))}, [node("Container", children=houses)]),
            node("Item", {"Item": "Makarov operation manual"}),
            node("Item", {"Item": "Makarov repair manual"}),
            node("Item", {"Item": "Pistol belt"}),
            node("hidVariables", {0xB2DDED49: "Number_of_tape_groups_found", "Value": 1}),
        ], world="world2", position=(3500, 1500, 20))
        parsed = self.adapter.parse_save(data)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["world"], "world2")
        self.assertEqual(len(parsed["progress"]["safehouse_ids"]["world2"]), 27)
        self.assertEqual(set(parsed["unlocked"]), {
            "on-the-run", "stickin-it-to-the-man", "the-best-laid-plans", "playing-both-sides",
            "supply", "and-demand", "lineman", "wages-of-conflict", "orienteer",
            "weapon-specialist", "investigative-reporter", "down-but-not-out",
        })
        p = self.write_save("campaign.sav", data, 1000)
        self.assertEqual(set(dict(self.adapter.evaluate_save(p, data))), set(parsed["unlocked"]))
        self.assertEqual(self.adapter.visited, {"w2_d_4"})

    def test_reject_invalid_saves(self):
        data = save_bytes()
        self.assertEqual(self.adapter.parse_save(data)["unlocked"], [])
        for bad in (b"", data[:30], data[:-1], data + b"\0", b"\x0b" + data[1:]):
            self.assertIsNone(self.adapter.parse_save(bad))

    def test_public_saves_match_research(self):
        root = Path("/workspace/farcry2-research")
        report = root / "save_evaluation.json"
        if not report.is_file():
            self.skipTest("Public research saves are not available")
        rows = json.loads(report.read_text())["saves"]
        union = set()
        paths = [str(root / row["file"]) for row in rows]
        from multiprocessing import get_context
        with get_context("fork").Pool(min(6, os.cpu_count() or 1)) as pool:
            results = pool.map(parse_public_save, paths)
        for row, unlocked in zip(rows, results):
            self.assertIsNotNone(unlocked, row["file"])
            self.assertEqual(unlocked, row["unlocked"], row["file"])
            union.update(unlocked)
        self.assertEqual(len(rows), 123)
        self.assertEqual(len(union), 28)  # 27 verified save rules plus the partial Investigative Reporter rule

    def test_jsonl_live_events_partial_lines_and_restart(self):
        self.append({"bridge": "start", "pid": 1234}, event(6))
        self.assertEqual(self.poll(), {"into-the-fire"})
        line = (json.dumps(event(1)) + "\n").encode()
        with self.adapter.telemetry_path.open("ab") as f:
            f.write(b"not json\n")
            f.write((json.dumps(event(12)) + "\n").encode())
            f.write(line[:8])
        self.assertEqual(self.poll(), set())
        with self.adapter.telemetry_path.open("ab") as f:
            f.write(line[8:])
        self.assertEqual(self.poll(), {"good-night-sweet-prince"})
        restarted = self.make()
        self.assertEqual(self.poll(restarted), {"into-the-fire", "good-night-sweet-prince"})
        self.assertEqual(self.poll(restarted), set())
        self.assertEqual(restarted._offset, self.adapter.telemetry_path.stat().st_size)
        # A replaced or truncated log is read again from the beginning.
        self.adapter.telemetry_path.write_text(json.dumps(event(5)) + "\n")
        self.assertEqual(self.poll(restarted), {"out-of-the-frying-pan"})

    def test_all_32_event_achievements(self):
        events = [{"bridge": "start"}, event(0), event(1), event(2, world="world2"),
                  event(3, diamonds=1000), event(5), event(6)]
        events += [event(4, script=name) for name in (
            "escapetown", "killcaptain", "buddyunlocked", "assassination", "assassination_all",
            "buddysidequest", "breakceasefire", "escapetorture", "killleader", "heartofdarkness",
            "jackalaudio_all", "resolveconflict", "undergroundlocation_all")]
        events += [event(7, mission=n, subverted=1) for n in m.NORTH + m.SOUTH + m.CONVOYS[:8]]
        events.append(event(7, mission="GRIN"))
        for band, weapons in m.WEAPONS.items():
            events.append(event(8, item=band, world="world1"))
            for weapon in weapons:
                for kind in ("operation manual", "repair manual"):
                    events.append(event(10, item=f"{weapon} {kind}", world="world1"))
        for world, count in (("world1", 37), ("world2", 27)):
            # Distinct high dwords must remain distinct 64-bit safehouse IDs.
            events += [event(11, world=world, safehouse=struct.pack("<II", 1, i + 1)) for i in range(count)]
        self.append(*events)
        got = self.poll()
        self.assertEqual(got, set(self.adapter.catalog) - {"dr-livingston-i-presume"})

    def test_thresholds_and_malformed_events(self):
        bad = [None, [], {"ev_id": True}, {"ev_id": 6, "params": "x"},
               {"ev_id": 6, "params": [{"key": -1, "value": 1}]}, event(4, script="unknown")]
        for e in bad:
            self.adapter.process_event(e)
        self.append(event(3, diamonds=999))
        for i in range(36):
            self.append(event(11, world="world1", safehouse=struct.pack("<II", i + 1, 0)))
        self.append(event(11, world="world1", safehouse=struct.pack("<II", 1, 0)))
        self.assertEqual(self.poll(), set())
        self.append(event(11, world="world1", safehouse=struct.pack("<II", 37, 0)),
                  event(3, diamonds=1000), event(9, mission="A1BU01"))
        self.assertEqual(self.poll(), {"wanderer", "wages-of-conflict", "making-friends"})

    def test_live_mission_manager(self):
        self.mem.player("world1", 1500, 3500)
        self.mem.missions(grin=8, convoys=8, assassinations=12,
                          library=[(n, 1) for n in m.NORTH])
        got = self.poll()
        self.assertTrue({"bagman", "messenger", "supply", "and-demand", "lineman", "utility-man",
                         "ruthless", "the-best-laid-plans", "playing-both-sides"} <= got)
        self.mem.missions()
        self.poll()
        self.assertEqual(self.adapter._progress["grin"], 8)

    def test_region_boundaries(self):
        self.assertEqual(len(m.REGIONS), 18)
        self.assertEqual(m.region_for("world1", 1024, 4095.9), "w1_b_2")
        self.assertEqual(m.region_for("world1", 4095.9, 1024), "w1_d_4")
        self.assertEqual(m.region_for("world2", 2048, 2048), "w2_c_3")
        for world, x, y in (
            ("world1", 1023.9, 2000), ("world1", 4096, 2000), ("world1", 2000, 1023),
            ("world1", 2000, 4096), ("world3", 2000, 2000), (None, 2000, 2000),
            ("world1", float("nan"), 2000), ("world1", 2000, float("inf")),
        ):
            self.assertIsNone(m.region_for(world, x, y))

    def test_eighteen_sectors_with_world_changes_and_persistence(self):
        for w in (1, 2):
            world = f"world{w}"
            self.append(event(2, world=world))
            for row in range(3):
                for col in range(3):
                    if (w, row, col) == (2, 2, 2):
                        continue
                    self.mem.player(world, 1536 + col * 1024 + w, 3584 - row * 1024)
                    got = self.poll()
                    self.assertNotIn("dr-livingston-i-presume", got)
            if w == 1:
                self.adapter = self.make()
                self.poll()
        self.assertEqual(len(self.adapter.visited), 17)
        stored = json.loads((self.dir / "farcry2_visited_regions.json").read_text())
        self.assertEqual(len(stored["visited"]), 17)
        self.mem.player("world2", 3600, 1500)
        self.assertIn("dr-livingston-i-presume", self.poll())
        self.assertEqual(self.adapter.visited, set(m.REGIONS))
        self.assertEqual(self.poll(), set())

    def test_world_change_event_fallback_and_stale_transition(self):
        self.mem.player("world1", 1500, 3500)
        self.mem.word(0x116066A0, 0)
        self.append(event(2, world="world1"))
        self.poll()
        self.assertEqual(self.adapter.visited, {"w1_b_2"})
        self.append(event(2, world="world2"))
        self.poll()
        self.assertEqual(self.adapter.visited, {"w1_b_2"})
        self.mem.player("world2", 2500, 2500)
        self.mem.word(0x116066A0, 0)
        self.poll()
        self.assertEqual(self.adapter.visited, {"w1_b_2", "w2_c_3"})

    def test_unsupported_memory_is_ignored(self):
        self.mem.player("world2", 1500, 3500)
        self.mem.put(m.PREFERRED_BASE, header(0x12345678))
        self.assertEqual(self.poll(), set())
        self.assertEqual(self.adapter.visited, set())
        self.mem.put(m.PREFERRED_BASE, header())
        rva = next(iter(m.SIGNATURES))
        self.mem.put(m.PREFERRED_BASE + rva, b"\0")
        self.assertEqual(self.poll(), set())

    def test_monotonic_merge_preserves_live_progress(self):
        old = save_bytes([
            node("MissionManagement", {"CompletedGrinMissions": 1}, [
                node("LibraryMission", children=[mission("A1LM01", 0)]),
            ]),
            node("Item", {"Item": "Makarov operation manual"}),
        ])
        p = self.write_save("old.sav", old, 1000)
        self.poll()
        self.append(
            event(7, mission="A1LM01", subverted=1),
            event(7, mission="A1LM04"),
            event(8, item="Pistol belt"),
            event(11, world="world1", safehouse=struct.pack("<II", 5, 9)),
            event(3, diamonds=900),
        )
        self.poll()
        self.adapter._progress["convoys"] = 3
        live = copy.deepcopy(self.adapter._progress)

        # The main watcher evaluates the same save that the adapter already scanned.
        self.adapter.evaluate_save(p, old)
        self.adapter.evaluate_save(p, old)
        self.assertEqual(self.adapter._progress, live)

        newer = save_bytes([
            node("Item", {"Item": "Makarov repair manual"}),
        ])
        q = self.write_save("new.sav", newer, 2000)
        got = set(dict(self.adapter.evaluate_save(q, newer)))
        self.assertEqual(got, set())
        merged = copy.deepcopy(self.adapter._progress)
        self.assertEqual(set(merged["items"]), {
            "makarov operation manual", "makarov repair manual", "pistol belt"})
        self.assertEqual(merged["diamonds"], 900)
        self.assertEqual(merged["convoys"], 3)
        self.assertEqual(merged["grin"], 1)
        self.assertEqual(merged["missions"]["A1LM01"]["Subverted"], 1)
        self.assertEqual(merged["safehouses"], live["safehouses"])
        self.assertIn("weapon-specialist", self.poll())
        self.adapter.evaluate_save(q, newer)
        self.adapter.evaluate_save(p, old)
        self.assertEqual(self.adapter._progress, merged)
        self.assertEqual(self.adapter._save_mtime, 2000)

        restarted = self.make()
        self.poll(restarted)
        restarted.evaluate_save(q, newer)
        self.assertEqual(restarted._progress, merged)

    def test_bridge_install_preserves_third_party_dll(self):
        game = self.dir / "Far Cry 2"
        bindir = game / "bin"
        bindir.mkdir(parents=True)
        (bindir / "Dunia.dll").write_bytes(header())
        source = self.dir / "bridge.dll"
        source.write_bytes(m.BRIDGE_MARKER + b"one")
        target = bindir / "dinput8.dll"
        target.write_bytes(b"third party")
        self.assertEqual(m.install_bridge(game, source), "conflict")
        self.assertEqual(target.read_bytes(), b"third party")
        target.unlink()
        self.assertEqual(m.install_bridge(game, source), "installed")
        self.assertEqual(m.install_bridge(game, source), "current")
        source.write_bytes(m.BRIDGE_MARKER + b"two")
        self.assertEqual(m.install_bridge(game, source, running=True), "deferred")
        self.assertEqual(m.install_bridge(game, source), "updated")
        self.assertEqual((bindir / "dinput8.dll.legacyachievements.bak").read_bytes(), m.BRIDGE_MARKER + b"one")
        self.assertEqual(target.read_bytes(), source.read_bytes())
        target.write_bytes(b"replacement mod")
        self.assertEqual(m.install_bridge(game, source), "conflict")
        self.assertEqual(target.read_bytes(), b"replacement mod")
        (bindir / "Dunia.dll").write_bytes(header(1))
        self.assertEqual(m.install_bridge(game, source), "unsupported")

    def test_bundled_bridges_are_32_bit(self):
        for name in ("farcry2_dinput8_bridge.dll", "saboteur_dinput8_bridge.dll"):
            data = (PLUGIN / "extras" / name).read_bytes()
            self.assertIsNotNone(m.pe_timestamp(data), name)
        self.assertIn(m.BRIDGE_MARKER, (PLUGIN / "extras/farcry2_dinput8_bridge.dll").read_bytes())


if __name__ == "__main__":
    unittest.main()
