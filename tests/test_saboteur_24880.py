"""The Saboteur (24880) catalog, .profile save parser, live read-only RAM, telemetry, and auto_config tests."""
from __future__ import annotations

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
from games import saboteur_24880 as m


class FakeMemory:
    def __init__(self, base=0x00400000, table_ptr=0x0F10DF80, valid_sigs=True):
        self._base = base
        self._table_ptr = table_ptr
        self.slots = [0] * m.ACH_SLOT_COUNT
        self.valid_sigs = valid_sigs
        self.closed = False

    def module_base(self):
        return self._base

    def read(self, address, size):
        for rva, sig in m.SIGNATURES.items():
            if address == self._base + rva and size == len(sig):
                return sig if self.valid_sigs else b"\x00" * size
        if address == self._base + m.ACH_TABLE_PTR_RVA and size == 4:
            return struct.pack("<I", self._table_ptr)
        if address == self._table_ptr + m.ACH_TABLE_OFFSET and size == m.ACH_SLOT_COUNT * 4:
            return struct.pack(f"<{m.ACH_SLOT_COUNT}i", *self.slots)
        return b""

    def close(self):
        self.closed = True


class TestSaboteur24880(unittest.TestCase):
    def test_catalog_schema_points_icons_and_headers(self):
        data = json.loads((PLUGIN / "data" / "24880.json").read_text(encoding="utf-8"))
        self.assertEqual(data["appid"], 24880)
        self.assertEqual(data["game"], "The Saboteur")
        achs = data["achievements"]
        self.assertEqual(len(achs), 45)
        self.assertEqual(sum(a["points"] for a in achs), 1000)
        self.assertEqual(len({a["slug"] for a in achs}), 45)
        self.assertEqual(m.ID_TO_SLUG, {a["trigger_rule"]["internal_id"]: a["slug"] for a in achs})
        self.assertTrue((PLUGIN / "data" / "headers" / "24880-hero.jpg").is_file())
        self.assertTrue((PLUGIN / "data" / "headers" / "24880-thumb.jpg").is_file())
        for a in achs:
            self.assertIsInstance(a["trigger_rule"], dict)
            self.assertEqual(a["trigger_rule"]["type"], "saboteur_24880")
            self.assertTrue((PLUGIN / "data" / a["icon"]).is_file(), a["icon"])
            self.assertTrue((PLUGIN / "data" / a["lockedIcon"]).is_file(), a["lockedIcon"])

    def test_adapter_registration(self):
        self.assertIn(24880, games.ADAPTER_CLASSES)
        self.assertIn(24880, games.DEFAULT_ACTIVE_APPIDS)
        adapter = games.get_adapter(24880)
        self.assertIsInstance(adapter, m.SaboteurAdapter)
        self.assertEqual(len(adapter.catalog), 45)

    def test_live_ram_rejects_bad_signature(self):
        mem = FakeMemory(valid_sigs=False)
        mem.slots[38] = 1
        adapter = m.SaboteurAdapter(memory_backend=mem)
        self.assertEqual(adapter.poll_telemetry(), [])

    def test_live_ram_unlocks_one_offs_and_weapon_master(self):
        mem = FakeMemory()
        for aid in (11, 38, 39, 40, 41, 42):
            mem.slots[aid] = 1
        with tempfile.TemporaryDirectory() as td:
            adapter = m.SaboteurAdapter(
                memory_backend=mem,
                state_path=Path(td) / "state.json",
                telemetry_path=Path(td) / "events.jsonl",
            )
            got = dict(adapter.poll_telemetry())
            self.assertEqual(
                set(got.keys()),
                {"weapon-master", "pigeon-parfait", "no-witnesses", "master-of-disguise", "trick-or-treat", "high-diver"},
            )
            # Second poll does not duplicate already-announced unlocks
            self.assertEqual(adapter.poll_telemetry(), [])

    def test_telemetry_jsonl_bridge_for_freeplay(self):
        mem = FakeMemory()
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td) / "events.jsonl"
            tpath.write_text(
                json.dumps({"key": "EIFFEL", "id": 16}) + "\n"
                + json.dumps({"slug": "wrecking-crew", "key": "AFP_PARIS1", "id": 32}) + "\n",
                encoding="utf-8",
            )
            adapter = m.SaboteurAdapter(
                memory_backend=mem,
                state_path=Path(td) / "state.json",
                telemetry_path=tpath,
            )
            got = dict(adapter.poll_telemetry())
            self.assertEqual(set(got.keys()), {"top-o-the-world", "wrecking-crew"})
            self.assertEqual(adapter.poll_telemetry(), [])

    def test_auto_config_enables_24880_once(self):
        import legacyachievements_watcher as w
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            cfg_path = td_p / "config.json"
            cfg_path.write_text(json.dumps({"games": [21000, 8400], "username": "tester", "site_url": "https://example.com"}), encoding="utf-8")
            auto_config.initialize(cfg_path, td_p / "fallback.json", w.DEFAULT_MULTI_CONFIG, explicit=cfg_path, log=lambda _: None)
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertIn(24880, saved["games"])
            self.assertTrue(saved["saboteur_24880_added"])
            # User removes 24880 later -> must NOT be re-added
            saved["games"] = [21000, 8400]
            cfg_path.write_text(json.dumps(saved), encoding="utf-8")
            auto_config.initialize(cfg_path, td_p / "fallback.json", w.DEFAULT_MULTI_CONFIG, explicit=cfg_path, log=lambda _: None)
            saved2 = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertNotIn(24880, saved2["games"])

    def test_public_saves_if_available(self):
        saves_dir = Path("/workspace/saboteur-research/saves")
        if not saves_dir.is_dir():
            return
        adapter = m.SaboteurAdapter(memory_backend=FakeMemory())
        files = sorted(saves_dir.rglob("*.profile"))
        self.assertGreater(len(files), 50)
        parsed_ok = 0
        unlocked_union = set()
        for f in files:
            res = adapter.evaluate_save(f, f.read_bytes())
            parsed_ok += 1
            for slug, _ in res:
                unlocked_union.add(slug)
        self.assertEqual(parsed_ok, len(files))
        self.assertGreaterEqual(len(unlocked_union), 34)


if __name__ == "__main__":
    unittest.main()
