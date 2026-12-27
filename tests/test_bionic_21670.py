"""Bionic Commando catalog, saves, live events, monotonic merging, and patch.bundle installation."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))

import auto_config
import games
from games import bionic_21670 as m
from games import bionic_install_bridge as bridge
from games import bionic_patch_bundle as pb


def encode(v):
    if isinstance(v, dict):
        return m.TABLE + struct.pack("<I", len(v)) + b"".join(encode(k) + encode(x) for k, x in v.items())
    if isinstance(v, bool):
        return m.BOOL + bytes([int(v)])
    if isinstance(v, (int, float)):
        return m.NUM + struct.pack("<f", v)
    if isinstance(v, str):
        return m.STR + v.encode("utf-8") + b"\0"
    raise TypeError(type(v))


def save(done=(), difficulty="normal", objectives=(), count=0):
    return encode({
        "version": 3,
        "difficulty": difficulty,
        "ChallengeManager": {
            "challenges": {k: {"done": True} for k in done},
            "counter_initializers": {"grunt_killed": count},
        },
        "ObjectivesManager": {"objective_map": {k: {"complete": True} for k in objectives}},
    }) + m.END


def event(key, **kw):
    e = {"v": 1, "game": 21670, "type": "achievement", "key": key, "source": "test"}
    e.update(kw)
    return (json.dumps(e) + "\n").encode()


MOCKS = {
    "challenge": b"""
ChallengeManager = {Challenge = {}}
local C = ChallengeManager.Challenge
C.__index = C
function C:check_done(silent) self._done = true; return "ok", nil, 3 end
return "loaded", nil, "challenge"
""",
    "objectives": b"""
ObjectivesManager = {_completed_objectives = {}}
function ObjectivesManager:complete_objective(id, force)
 if force then self._completed_objectives[id] = true end
end
""",
    "ending": b"""
Terracotta = {}
function Terracotta:clbk_cutscene_3_exit() return 42 end
""",
    "zones": b"""
ZonesManager = {total = 149}
function ZonesManager:pick_up_collectable() self.total = self.total + 1 end
function ZonesManager:get_total_collectables_taken() return self.total end
""",
}


def write_archives(game, scripts):
    import zlib
    bundles = game / "bundles"
    bundles.mkdir(parents=True, exist_ok=True)
    strings = ["", "boot"]
    records = []
    payload = bytearray()
    offsets = []
    for target, content in scripts.items():
        d, f = target.rsplit("/", 1)
        for s in (d, f):
            if s not in strings:
                strings.append(s)
        records.append((strings.index(d), strings.index(f), len(content), 0))
        offsets.append(len(payload))
        payload.extend(content)
    idx = bytearray(struct.pack("<i", len(strings)))
    for s in strings:
        idx.extend(s.encode() + b"\0")
    idx.extend(struct.pack("<i", len(records)))
    for r in records:
        idx.extend(struct.pack("<iiii", *r))
    idx.extend(struct.pack("<iii", 1, 1, len(records)))
    idx.extend(struct.pack("<%di" % len(records), *range(len(records))))
    idx.extend(struct.pack("<%di" % len(records), *offsets))
    (bundles / "game.lhd").write_bytes(idx)
    payload.extend(b"\0" * max(0, 65536 - len(payload)))
    chunks = [bytes(payload[i:i + 65536]) for i in range(0, len(payload), 65536)]
    stored = [chunks[0]] + [zlib.compress(c) for c in chunks[1:]]
    header = bytearray(struct.pack("<ii", len(stored), 0))
    start = 8 + 8 * len(stored)
    for c in stored:
        header.extend(struct.pack("<Ii", start, len(c)))
        start += len(c)
    (bundles / "boot.fcl").write_bytes(header + b"".join(stored))


def mod_bundle(extra=None):
    root = {"dirs": {}, "files": {}}
    pb.put(root, "compiled/win32/data/mod/menu.luc", b"existing mod")
    root["dirs"]["compiled"]["flag"] = 0
    root["dirs"]["empty"] = {"dirs": {}, "files": {}, "flag": 1}
    for path, content in (extra or {}).items():
        pb.put(root, path, content)
    return pb.build(root, 7)


class BionicCommandoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.local = self.dir / "Local"
        self.la = self.local / "LegacyAchievements"
        self.events = self.la / "bionic_21670_events.jsonl"
        self.game = self.dir / "Bionic Commando"
        self.bundle = self.game / "bundles" / "patch.bundle"
        self.bridge_state = self.la / "bionic_21670" / "state.json"
        self.saves = self.local / "BC" / "saves"
        self.saves.mkdir(parents=True)
        self.now = 100.0
        self.running = False
        self.scripts = {bridge.MODULES[k]: v for k, v in MOCKS.items()}
        # Force the later scripts into compressed blocks across a block boundary.
        self.scripts[bridge.MODULES["challenge"]] += b"--" + b"x" * 65500 + b"\n"
        write_archives(self.game, self.scripts)
        self.doc = json.loads((PLUGIN / "data" / "21670.json").read_text())
        self.rows = self.doc["achievements"]
        self.by_slug = {a["slug"]: a for a in self.rows}
        self.a = self.adapter()

    def adapter(self, install=False):
        return m.BionicCommandoAdapter(
            state_path=self.la / "bionic_21670_state.json",
            telemetry_path=self.events,
            save_dirs=[self.saves],
            game_dirs=[self.game],
            auto_install=install,
            process_finder=lambda: [123] if self.running else [],
            clock=lambda: self.now,
        )

    def poll(self, a=None, advance=6):
        self.now += advance
        return [s for s, _ in (a or self.a).poll_telemetry()]

    def append(self, data):
        self.la.mkdir(parents=True, exist_ok=True)
        with self.events.open("ab") as f:
            f.write(data)

    def files(self):
        return pb.flatten(pb.parse(self.bundle.read_bytes())[0])

    def install(self):
        self.la.mkdir(parents=True, exist_ok=True)
        bridge.install(self.bundle, self.bridge_state, str(self.events), self.scripts)

    def saved(self, data):
        parsed = self.a.parse_save(data)
        self.assertIsNotNone(parsed)
        return set(parsed["unlocked"])

    def test_catalog_and_artwork(self):
        ref = json.loads((PLUGIN / "data" / "33230.json").read_text())
        self.assertEqual(list(self.doc), list(ref))
        self.assertEqual((self.doc["appid"], self.doc["game"]), (21670, "Bionic Commando"))
        self.assertEqual(len(self.rows), 49)
        self.assertEqual(len(self.by_slug), 49)
        self.assertEqual(sum(a["points"] for a in self.rows), 1000)
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        for i, a in enumerate(self.rows):
            self.assertEqual(list(a), list(ref["achievements"][0]))
            self.assertEqual(a["order"], i)
            rule = a["trigger_rule"]
            self.assertEqual(rule["type"], "bionic_21670")
            self.assertEqual(rule["achievement"], a["slug"])
            self.assertEqual(rule["live"]["event"], {"type": "achievement", "key": a["slug"]})
            self.assertEqual(db.execute("select json_valid(?)", (json.dumps(rule),)).fetchone()[0], 1)
            for key in ("icon", "lockedIcon"):
                p = PLUGIN / "data" / a[key]
                self.assertEqual(p.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(len(list((PLUGIN / "data/icons/21670").rglob("*.png"))), 98)
        for kind in ("thumb", "hero"):
            self.assertEqual((PLUGIN / f"data/headers/21670-{kind}.jpg").read_bytes()[:2], b"\xff\xd8")

    def test_parse_binary_types(self):
        value = {"text": "héllo", "yes": True, "no": False, "number": 1.5, "nested": {1: "one"}}
        self.assertEqual(m.parse_bytes(encode(value) + m.END), value)

    def test_each_save_rule(self):
        self.assertEqual(self.saved(save()), set())
        for a in self.rows:
            rule = a["trigger_rule"]["save_rule"]
            if rule["type"] == "challenge_done":
                key = rule["path"].split(".")[2]
                with self.subTest(slug=a["slug"]):
                    self.assertEqual(self.saved(save([key])), {a["slug"]})

    def test_objective_ending_and_difficulty_saves(self):
        self.assertNotIn("choke-on-that", self.saved(save(["boss_constructor"])))
        self.assertEqual(self.saved(save(objectives=["mission_groeder"])), {"choke-on-that"})
        self.assertEqual(self.saved(save(difficulty="commando")), set())
        self.assertEqual(self.saved(save(["game_completed"])), {"end-game"})
        self.assertEqual(self.saved(save(["game_completed"], "hard")), {"end-game", "i-got-hard"})
        self.assertEqual(self.saved(save(["game_completed"], "commando")),
                         {"end-game", "i-got-hard", "i-went-commando"})

    def test_all_challenges_requires_one_complete_save(self):
        required = self.by_slug["bionically-challenged"]["trigger_rule"]["save_rule"]["required_keys"]
        self.assertEqual(len(required), 60)
        self.assertIn("bionically-challenged", self.saved(save(required)))
        extra = m.parse_bytes(save(required))
        extra["ChallengeManager"]["challenges"]["unexpected_challenge"] = {"active": True}
        self.assertNotIn("bionically-challenged", self.saved(encode(extra) + m.END))
        for key in required:
            self.assertNotIn("bionically-challenged", self.saved(save([k for k in required if k != key])))
        for part in (required[:30], required[30:]):
            self.a.evaluate_save_unlocks(self.a.parse_save(save(part)))
        self.assertNotIn("bionically-challenged", self.a.unlocked)

    def test_nested_done_does_not_complete_challenge(self):
        data = encode({"ChallengeManager": {"challenges": {
            "blood_trial": {"grunt_killed": {"done": True, "count": 10}},
            "close_up": {"done": 1},
        }}, "RewardManager": {"achieved_list": {1: "kaboom"}}}) + m.END
        self.assertEqual(self.saved(data), set())

    def test_malformed_and_profile_saves(self):
        good = save(["blood_trial"])
        bad = [b"", good[:5], good[:-1], good[:-8], good + b"x", b"xxxx" + good[4:],
               m.TABLE + struct.pack("<I", 100001) + m.END,
               m.STR + b"unterminated",
               encode("root") + m.END,
               encode({"ChallengeManager": {"challenges": {}}, "n": float("nan")}) + m.END,
               encode({1: "profile", 22: 150}) + m.END,
               m.TABLE + struct.pack("<I", 2) + encode("a") + encode(True) + encode("a") + encode(False) + m.END,
               m.TABLE + struct.pack("<I", 1) + encode("a") + m.BOOL + b"\x02" + m.END]
        for data in bad:
            with self.subTest(data=data[:30]):
                self.assertIsNone(self.a.parse_save(data))
        deep = m.BOOL + b"\x01"
        for _ in range(66):
            deep = m.TABLE + struct.pack("<I", 1) + encode("a") + deep
        self.assertIsNone(self.a.parse_save(deep + m.END))

    def test_save_discovery_and_profile_exclusion(self):
        (self.saves / "save1.sav").write_bytes(save(["blood_trial"]))
        (self.saves / "save4.sav").write_bytes(save(["kaboom"]))
        (self.saves / "settings.xml").write_text("<settings/>")
        cloud = self.dir / "Steam" / "userdata" / "123" / "21670" / "remote"
        cloud.mkdir(parents=True)
        (cloud / "save2.sav").write_bytes(save(["close_up"]))
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.local)}), \
             mock.patch.object(m, "steam_roots", return_value=[self.dir / "Steam"]):
            a = m.BionicCommandoAdapter(state_path=self.dir / "s.json", telemetry_path=self.events, auto_install=False)
            self.assertEqual({p.name for p in a.list_save_files()}, {"save1.sav", "save2.sav"})
            self.assertEqual(set(self.poll(a)), {"blood-trial", "close-up"})
        self.assertEqual([p.name for p in self.a.list_save_files()], ["save1.sav"])

    def test_partial_save_is_retried(self):
        p = self.saves / "save1.sav"
        good = save(["blood_trial"])
        p.write_bytes(good[:20])
        self.assertEqual(self.poll(), [])
        p.write_bytes(good)
        self.assertEqual(self.poll(), ["blood-trial"])
        self.assertEqual(p.read_bytes(), good)

    def test_all_49_live_events_without_saves(self):
        self.append(b"".join(event(a["slug"]) for a in self.rows))
        self.assertEqual(self.poll(), [a["slug"] for a in self.rows])
        self.assertEqual(self.poll(), [])
        self.assertEqual(list(self.saves.iterdir()), [])

    def test_partial_jsonl_lines_and_restart(self):
        first = event("blood-trial")
        self.append(first[:15])
        self.assertEqual(self.poll(), [])
        self.append(first[15:])
        self.assertEqual(self.poll(), ["blood-trial"])
        second = event("close-up")
        self.append(second[:-1])
        self.assertEqual(self.poll(), [])
        b = self.adapter()
        self.append(b"\n" + event("blood-trial"))
        got = set(self.poll(b))
        # A restarted watcher may reannounce persisted unlocks; the main watcher deduplicates them.
        self.assertEqual(got, {"blood-trial", "close-up"})
        self.assertEqual(json.loads(b.state_path.read_text())["telemetry_offset"], self.events.stat().st_size)
        self.assertEqual(self.poll(b), [])

    def test_invalid_events_ignored(self):
        bad = [b"not json\n", b"\xff\n", b"[]\n", b"null\n", b"\n",
               event("unknown"), event(["blood-trial"]), event("blood-trial", game=19900),
               event("blood-trial", v=2), event("blood-trial", v=True),
               event("blood-trial", type="progress"), event("blood-trial", game="21670")]
        self.append(b"".join(bad))
        self.assertEqual(self.poll(), [])
        self.append(event("kaboom"))
        self.assertEqual(self.poll(), ["kaboom"])

    def test_truncated_replaced_and_deleted_event_log(self):
        self.append(event("blood-trial") + event("close-up"))
        self.poll()
        self.events.write_bytes(event("kaboom"))
        self.assertEqual(self.poll(), ["kaboom"])
        self.events.write_bytes(event("swinger") + event("pull") + event("barrage"))
        self.assertEqual(set(self.poll()), {"swinger", "pull", "barrage"})
        self.events.unlink()
        self.assertEqual(self.poll(), [])
        self.events.write_bytes(event("slayer"))
        self.assertEqual(self.poll(), ["slayer"])

    def test_monotonic_merge_across_saves_and_restart(self):
        p = self.saves / "save1.sav"
        p.write_bytes(save(["blood_trial"], objectives=["mission_groeder"], count=12))
        self.assertEqual(set(self.poll()), {"blood-trial", "choke-on-that"})
        self.append(event("end-game") + event("i-got-hard") + event("i-went-commando"))
        self.assertEqual(set(self.poll(advance=0)), {"end-game", "i-got-hard", "i-went-commando"})
        p.write_bytes(save(["close_up"], count=2))
        self.assertEqual(self.poll(), ["close-up"])
        expected = {"blood-trial", "choke-on-that", "end-game", "i-got-hard", "i-went-commando", "close-up"}
        self.assertEqual(self.a.unlocked, expected)
        self.assertEqual(self.a.progress["counters"]["total.grunt_killed"], 12)
        self.assertEqual(self.a.progress["challenges"], ["blood_trial", "close_up"])
        self.assertEqual(self.a.progress["objectives"], ["mission_groeder"])
        p.write_bytes(b"broken")
        self.poll()
        p.unlink()
        self.poll()
        b = self.adapter()
        self.poll(b)
        self.assertEqual(b.unlocked, expected)
        self.assertEqual(b.progress, self.a.progress)

    def test_fresh_auto_install(self):
        a = self.adapter(install=True)
        self.assertFalse(self.la.exists())
        self.poll(a)
        self.assertTrue(self.la.is_dir())
        files = self.files()
        self.assertEqual(len(files), 8)
        for kind, target in bridge.MODULES.items():
            self.assertEqual(files[bridge.ALIASES[kind]], self.scripts[target])
            self.assertIn(bridge.lua_string(str(self.events.absolute())).encode("latin1"), files[target])
        state = json.loads(self.bridge_state.read_text())
        self.assertFalse(state["base_existed"])
        self.assertIsNone(state["backup"])
        before = self.bundle.read_bytes()
        sig = m.signature(self.bundle)
        self.poll(a, advance=61)
        self.assertEqual(self.bundle.read_bytes(), before)
        self.assertEqual(m.signature(self.bundle), sig)
        pb.uninstall(self.bundle, self.bridge_state)
        self.assertFalse(self.bundle.exists())

    def test_merge_existing_mods_and_backup(self):
        mod = b"-- user modification\n" + MOCKS["objectives"]
        original = mod_bundle({bridge.MODULES["objectives"].upper(): mod})
        self.bundle.write_bytes(original)
        self.poll(self.adapter(install=True))
        root, reserved = pb.parse(self.bundle.read_bytes())
        files = pb.flatten(root)
        self.assertEqual(reserved, 7)
        self.assertEqual(root["dirs"]["compiled"]["flag"], 0)
        self.assertIn("empty", root["dirs"])
        self.assertEqual(files["compiled/win32/data/mod/menu.luc"], b"existing mod")
        self.assertEqual(files[bridge.ALIASES["objectives"]], mod)
        self.assertEqual(len(files), 9)
        state = json.loads(self.bridge_state.read_text())
        self.assertEqual(Path(state["backup"]).read_bytes(), original)
        self.install()
        self.assertEqual(len(self.files()), 9)
        pb.uninstall(self.bundle, self.bridge_state)
        self.assertEqual(self.bundle.read_bytes(), original)

    def test_mods_added_after_installation(self):
        self.install()
        root, reserved = pb.parse(self.bundle.read_bytes())
        pb.put(root, "mods/later.luc", b"later mod")
        replacement = b"-- replacement mod\n" + MOCKS["zones"]
        pb.put(root, bridge.MODULES["zones"], replacement)
        changed = pb.build(root, reserved)
        self.bundle.write_bytes(changed)
        updated = dict(self.scripts)
        updated[bridge.MODULES["ending"]] = b"-- updated game\n" + MOCKS["ending"]
        bridge.install(self.bundle, self.bridge_state, str(self.events), updated)
        files = self.files()
        self.assertEqual(files["mods/later.luc"], b"later mod")
        self.assertEqual(files[bridge.ALIASES["zones"]], replacement)
        self.assertEqual(files[bridge.ALIASES["ending"]], updated[bridge.MODULES["ending"]])
        state = json.loads(self.bridge_state.read_text())
        backups = [p.read_bytes() for p in self.bridge_state.parent.glob("*.backup")]
        self.assertIn(changed, backups)
        pb.uninstall(self.bundle, self.bridge_state)
        restored = self.files()
        self.assertEqual(restored, {"mods/later.luc": b"later mod", bridge.MODULES["zones"]: replacement})

    def test_replaced_mod_bundle_keeps_new_backup(self):
        first = mod_bundle()
        self.bundle.write_bytes(first)
        self.install()
        second = mod_bundle({"mods/new.luc": b"new"})
        self.bundle.write_bytes(second)
        self.install()
        self.assertIn(b"new", self.files()["mods/new.luc"])
        backups = [p.read_bytes() for p in self.bridge_state.parent.glob("*.backup")]
        self.assertIn(first, backups)
        self.assertIn(second, backups)

    def test_invalid_or_unknown_bundle_left_unchanged(self):
        for data in (b"not a bundle", mod_bundle({bridge.ALIASES["challenge"]: b"unknown"})):
            self.bundle.write_bytes(data)
            with self.assertRaises((ValueError, RuntimeError)):
                self.install()
            self.assertEqual(self.bundle.read_bytes(), data)

    def test_modified_wrapper_is_not_overwritten(self):
        self.install()
        root, reserved = pb.parse(self.bundle.read_bytes())
        target = bridge.MODULES["challenge"]
        pb.put(root, target, pb.find(root, target) + b"-- user edit\n")
        changed = pb.build(root, reserved)
        self.bundle.write_bytes(changed)
        with self.assertRaises(RuntimeError):
            self.install()
        self.assertEqual(self.bundle.read_bytes(), changed)

    def test_defer_install_while_game_running(self):
        self.running = True
        a = self.adapter(install=True)
        self.poll(a)
        self.assertFalse(self.bundle.exists())
        self.assertEqual(a._install_status[str(self.game)], "deferred")
        self.running = False
        self.poll(a)
        self.assertTrue(self.bundle.exists())

    def test_game_update_refreshes_originals(self):
        a = self.adapter(install=True)
        self.poll(a)
        self.scripts[bridge.MODULES["ending"]] = b"-- new version\n" + MOCKS["ending"]
        write_archives(self.game, self.scripts)
        self.poll(a)
        self.assertEqual(self.files()[bridge.ALIASES["ending"]], self.scripts[bridge.MODULES["ending"]])

    def test_interrupted_install_recovery(self):
        original = mod_bundle()
        self.bundle.write_bytes(original)
        real = pb.atomic

        def fail(path, data):
            if Path(path) == self.bundle:
                raise OSError("interrupted")
            return real(path, data)

        with mock.patch.object(pb, "atomic", side_effect=fail):
            with self.assertRaises(OSError):
                self.install()
        self.assertEqual(self.bundle.read_bytes(), original)
        self.install()
        self.assertEqual(self.files()["compiled/win32/data/mod/menu.luc"], b"existing mod")
        self.assertNotIn("pending", json.loads(self.bridge_state.read_text()))

    def test_archive_extraction_and_conflicts(self):
        self.assertEqual(bridge.read_game_scripts(self.game, bridge.MODULES.values()), self.scripts)
        p = self.game / "bundles" / "boot.fcl"
        p.write_bytes(p.read_bytes()[:100])
        with self.assertRaises(ValueError):
            bridge.read_game_scripts(self.game, bridge.MODULES.values())

    def test_steam_library_discovery(self):
        steam = self.dir / "Steam"
        lib = self.dir / "Library"
        (steam / "steamapps").mkdir(parents=True)
        game = lib / "steamapps" / "common" / "Custom Bionic"
        (game / "bundles").mkdir(parents=True)
        (game / "bundles" / "game.lhd").write_bytes(b"index")
        (steam / "steamapps" / "libraryfolders.vdf").write_text('"libraryfolders" { "1" { "path" "' + str(lib) + '" } }')
        (lib / "steamapps" / "appmanifest_21670.acf").write_text('"AppState" { "installdir" "Custom Bionic" }')
        with mock.patch.object(m, "steam_roots", return_value=[steam]):
            self.assertEqual(m.discover_game_dirs(), [game])

    def run_lua(self, body):
        lua = shutil.which("lua5.1") or shutil.which("lua")
        if not lua:
            self.skipTest("Lua is not installed")
        case = self.dir / "lua"
        case.mkdir(exist_ok=True)
        for name, content in self.files().items():
            p = case / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content)
        keys = self.by_slug["bionically-challenged"]["trigger_rule"]["save_rule"]["required_keys"]
        loads = "\n".join('dofile("%s")' % t for t in bridge.MODULES.values())
        script = """
local multiplayer = false
Network = {multiplayer = function() return multiplayer end}
Global = {difficulty = "normal", zone_data = {}}
""" + loads + """
local cm = {_challenge_list = {}, _challenge_map = {}}
managers = {challenge = cm}
for _, id in ipairs({""" + ",".join(json.dumps(k) for k in keys + ["total_collectables", "current_area_collectables"]) + """}) do
 local c = setmetatable({_id=id,_done=false,_challenge_manager=cm}, ChallengeManager.Challenge)
 table.insert(cm._challenge_list,c); cm._challenge_map[id]=c
end
""" + body
        path = case / "run.lua"
        path.write_text(script)
        subprocess.run([lua, str(path)], cwd=case, check=True, capture_output=True)

    def test_lua_bridge_end_to_end_all_achievements(self):
        a = self.adapter(install=True)
        self.poll(a)
        self.run_lua("""
for _, c in ipairs(cm._challenge_list) do
 if c._id ~= "game_completed" then c:check_done(false) end
end
ObjectivesManager:complete_objective("mission_groeder", true)
Global.difficulty = "commando"
assert(Terracotta:clbk_cutscene_3_exit() == 42)
cm._challenge_map.game_completed:check_done(false)
""")
        self.assertEqual(set(self.poll(a)), set(self.by_slug))

    def test_lua_bridge_exclusions_and_alternate_collector(self):
        self.install()
        self.run_lua("""
cm._challenge_map.close_up:check_done(true)
multiplayer = true
cm._challenge_map.leap_up:check_done(false)
multiplayer = false
Global.zone_data = {jumped_to_level=true, unlocked_level_jump=true}
cm._challenge_map.kaboom:check_done(false)
Global.zone_data = {}
local x,y,z = cm._challenge_map.blood_trial:check_done(false)
assert(x == "ok" and y == nil and z == 3)
ZonesManager:pick_up_collectable()
Global.difficulty = "hard"
Terracotta:clbk_cutscene_3_exit()
""")
        self.assertEqual(set(self.poll()), {"blood-trial", "the-collector", "end-game", "i-got-hard"})

    def test_registration_and_one_time_enable(self):
        self.assertIs(games.ADAPTER_CLASSES[21670], m.BionicCommandoAdapter)
        self.assertIn(21670, games.DEFAULT_ACTIVE_APPIDS)
        self.assertIs(games.find_adapter_for_process("bionic_commando.exe", {21670: self.a}), self.a)
        import legacyachievements_watcher as w
        self.assertIn(21670, w.DEFAULT_MULTI_CONFIG["games"])
        self.assertIn(21670, json.loads((PLUGIN / "watcher" / "config.example.json").read_text())["games"])
        path = self.dir / "config.json"
        path.write_text(json.dumps({"games": [22320], "username": "tester"}))
        auto_config.initialize(path, self.dir / "fallback.json", w.DEFAULT_MULTI_CONFIG, explicit=path, log=lambda _: None)
        d = json.loads(path.read_text())
        self.assertIn(21670, d["games"])
        self.assertTrue(d["bionic_21670_added"])
        d["games"] = [22320]
        path.write_text(json.dumps(d))
        auto_config.initialize(path, self.dir / "fallback.json", w.DEFAULT_MULTI_CONFIG, explicit=path, log=lambda _: None)
        self.assertEqual(json.loads(path.read_text())["games"], [22320])
        lua = (PLUGIN / "backend" / "main.lua").read_text()
        self.assertRegex(lua, r"local SUPPORTED_DEFAULT = \{[^}]*\b21670\b")
        self.assertIn("appid == 21670", lua)


if __name__ == "__main__":
    unittest.main()
