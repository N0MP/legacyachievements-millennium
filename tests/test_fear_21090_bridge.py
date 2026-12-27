"""Tests for F.E.A.R. (21090) 38-achievement upgrade, winmm.dll bridge, and multi-Gam*.tmp resolution."""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
WATCHER_DIR = PLUGIN / "watcher"
if str(WATCHER_DIR) not in sys.path:
    sys.path.insert(0, str(WATCHER_DIR))

import fear_watcher as fw
from games import fear_bridge
from games.fear_21090 import FearAdapter


class _FakeMemoryBackend(fw.MemoryBackend):
    """Simulates GameClient.dll (Gam9EA4.tmp) appearing BEFORE GameServer.dll (Gam5F7F.tmp)."""

    def __init__(self, modules, mem_map):
        self._modules = modules
        self._mem = mem_map

    def list_modules(self):
        return list(self._modules)

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        blob = self._mem.get(addr)
        if blob is not None and len(blob) >= size:
            return blob[:size]
        return None


class TestFear21090Upgrade(unittest.TestCase):
    def test_catalog_38_achievements_1000_points_and_icons(self):
        self.assertEqual(len(fw.ACHIEVEMENT_CATALOG), 38)
        self.assertEqual(sum(m["points"] for m in fw.ACHIEVEMENT_CATALOG.values()), 1000)
        self.assertEqual(fw.ACHIEVEMENT_CATALOG["suicide-king"]["points"], 0)
        data = json.loads((PLUGIN / "data" / "21090.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["achievements"]), 38)
        self.assertEqual(sum(a["points"] for a in data["achievements"]), 1000)
        for slug in fw.ACHIEVEMENT_CATALOG:
            self.assertTrue((PLUGIN / "data" / "icons" / "21090" / f"{slug}.png").is_file(), slug)
            self.assertTrue((PLUGIN / "data" / "icons" / "21090" / "locked" / f"{slug}.png").is_file(), slug)

    def test_resolve_modules_skips_gameclient_and_finds_gameserver(self):
        # Build synthetic GameClient (no AOB) before GameServer (contains PLAYER_OBJ_LIST_AOB)
        gc_base, gc_size = 0x10000000, 0x200000
        gs_base, gs_size = 0x20000000, 0x250000
        gc_img = b"\x90" * gc_size
        begin_ptr, end_ptr = 0x20210000, 0x20210004
        aob_inst = (
            b"\x8b\x35" + struct.pack("<I", begin_ptr)
            + b"\x3b\x35" + struct.pack("<I", end_ptr)
            + b"\x74\x2d\x8b\x06\x85\xc0\x74\x1b\x8b\x88\x10\x00\x00\x00\x85\xc9\x74\x11"
        )
        gs_img = b"\x90" * 0x1000 + aob_inst + b"\x90" * (gs_size - 0x1000 - len(aob_inst))
        backend = _FakeMemoryBackend(
            modules=[
                ("FEAR.exe", 0x00400000, 0x19C000),
                ("Gam9EA4.tmp", gc_base, gc_size),
                ("Gam5F7F.tmp", gs_base, gs_size),
            ],
            mem_map={gc_base: gc_img, gs_base: gs_img},
        )
        reader = fw.FearMemoryReader(backend=backend)
        self.assertTrue(reader._resolve_modules())
        self.assertEqual(reader.server_base, gs_base)
        self.assertEqual(reader.begin_global, begin_ptr)
        self.assertEqual(reader.end_global, end_ptr)

    def test_bridge_dll_exists_with_marker_and_safe_install(self):
        dll = PLUGIN / "extras" / "fear_winmm_bridge.dll"
        self.assertTrue(dll.is_file())
        dll_bytes = dll.read_bytes()
        self.assertIn(fear_bridge.BRIDGE_MARKER, dll_bytes)

        with tempfile.TemporaryDirectory() as td:
            game = Path(td)
            (game / "FEAR.exe").write_bytes(b"MZ")
            # Existing EchoPatch dinput8.dll must remain untouched!
            echo_bytes = b"MZ EchoPatch dinput8.dll"
            (game / "dinput8.dll").write_bytes(echo_bytes)

            self.assertEqual(fear_bridge.install_bridge(game, running=True), "deferred-running")
            self.assertFalse((game / "winmm.dll").exists())

            self.assertEqual(fear_bridge.install_bridge(game, running=False), "installed")
            self.assertEqual((game / "winmm.dll").read_bytes(), dll_bytes)
            self.assertEqual((game / "dinput8.dll").read_bytes(), echo_bytes)
            self.assertEqual(fear_bridge.install_bridge(game, running=False), "up-to-date")

            # Foreign winmm.dll must never be overwritten
            (game / "winmm.dll").write_bytes(b"MZ third-party winmm")
            self.assertEqual(fear_bridge.install_bridge(game, running=False), "foreign-winmm")

    def test_live_bridge_state_unlocks_all_9_new_achievements(self):
        with tempfile.TemporaryDirectory() as td:
            state_path = Path(td) / "fear_state.json"
            live_path = Path(td) / "fear_live_state.json"
            adapter = FearAdapter(state_path=state_path, live_path=live_path, game_dirs=[])
            doc = {
                "format": fear_bridge.LIVE_FORMAT,
                "appid": 21090,
                "bridge": "fear_winmm_bridge",
                "world": "Aftermath",
                "unlocked": ["exterminator"],
                "stats": {
                    "headshot_kills": 150,
                    "punch_melee_kills": 50,
                    "kick_melee_kills": 50,
                    "turret_kills": 20,
                    "environmental_kills": 10,
                    "vermin_kills": 5,
                    "max_slowmo_kills": 5,
                    "max_explosive_multikill": 3,
                    "campaign_kills": 380,
                    "total_kills": 380,
                },
                "weapon_kills": {"pistol": 50},
            }
            live_path.write_text(json.dumps(doc), encoding="utf-8")
            unlocked = {slug for slug, _ in adapter.poll_live()}
            expected = {
                "explosives-expert",
                "environmentalist",
                "slow-jo",
                "vermin-badge",
                "dead-eye",
                "brawler",
                "black-belt",
                "belly-gunner",
                "exterminator",
                "pistoleer",
            }
            self.assertTrue(expected.issubset(unlocked), f"Missing: {expected - unlocked}")


if __name__ == "__main__":
    unittest.main()
