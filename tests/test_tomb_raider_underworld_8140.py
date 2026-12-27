"""Pytest verification suite for Tomb Raider: Underworld (Steam AppID 8140)."""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import pytest
from PIL import Image

import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from games import tomb_raider_underworld_8140 as tru

SAVES_ROOT = Path("/workspace/tr-research/underworld/saves")
STORE_ROOT = PLUGIN / "data"


class FakeMemoryBackend:
    def __init__(self, base: int = 0x00400000) -> None:
        self._base = base
        self.attached = True
        self.mem: dict[int, bytes] = {}
        self.set_state(level="", loading=False, final_split=1, x=0.0, y=0.0)

    def module_base(self) -> int:
        return self._base

    def set_state(self, *, level: str, loading: bool = False, final_split: int = 1, x: float = 0.0, y: float = 0.0) -> None:
        lvl_buf = level.encode("ascii")[:31].ljust(32, b"\x00")
        self.mem[self._base + tru.STEAM_OFFSETS["level"]] = lvl_buf
        self.mem[self._base + tru.STEAM_OFFSETS["loading"]] = bytes([1 if loading else 0])
        self.mem[self._base + tru.STEAM_OFFSETS["final_split"]] = struct.pack("<i", final_split)
        self.mem[self._base + tru.STEAM_OFFSETS["x_coord"]] = struct.pack("<f", x)
        self.mem[self._base + tru.STEAM_OFFSETS["y_coord"]] = struct.pack("<f", y)

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        chunk = self.mem.get(addr)
        if chunk is not None and len(chunk) == size:
            return chunk
        return None

    def close(self) -> None:
        self.attached = False


def test_parse_all_83_public_pc_saves():
    save_files = sorted(SAVES_ROOT.glob("*/*.TRUSave"))
    assert len(save_files) >= 80, f"expected >=80 real TRUSave files, got {len(save_files)}"
    for p in save_files:
        parsed = tru.parse_save_bytes(p.read_bytes())
        assert parsed["level"], f"empty level in {p}"
        assert 0 <= parsed["treasures_total"] <= 179
        assert 0 <= parsed["relics_total"] <= 6


def test_avalon_1_start_of_mediterranean():
    p = SAVES_ROOT / "TRU_1_Avalon" / "Avalon 1.TRUSave"
    parsed = tru.parse_save_bytes(p.read_bytes())
    assert parsed["level"] == "l1_seatop"
    assert parsed["treasures_total"] == 0
    assert parsed["relics_total"] == 0
    res = tru.evaluate_state(parsed)
    assert res["prologue"] is True
    assert res["mediterranean-sea-expedition"] is False
    assert res["treasure-collector"] is False
    assert res["relic-collector"] is False
    assert res["master-survivalist"] is False


def test_avalon_2_six_treasures():
    p = SAVES_ROOT / "TRU_1_Avalon" / "Avalon 2.TRUSave"
    parsed = tru.parse_save_bytes(p.read_bytes())
    assert parsed["treasures_total"] == 6
    assert tru.evaluate_state(parsed)["treasure-collector"] is False


def test_progression_across_all_expedition_autosaves():
    autos = SAVES_ROOT / "TRU_Level_Start_Autosaves"
    checks = [
        ("MEDITERRANEAN SEA - THE PATH TO AVALON.TRUSave", {"prologue"}, 0, 0),
        ("MEDITERRANEAN SEA - NIFLHEIM.TRUSave", {"prologue", "treasure-collector"}, 10, 0),
        ("COASTAL THAILAND - REMNANTS.TRUSave", {"prologue", "mediterranean-sea-expedition", "treasure-collector", "relic-collector"}, 26, 1),
        ("CROFT MANOR - PROTECTED BY THE DEAD.TRUSave", {
            "prologue", "mediterranean-sea-expedition", "coastal-thailand-expedition",
            "treasure-collector", "skilled-treasure-collector", "relic-collector",
        }, 56, 2),
        ("SOUTHERN MEXICO - THE UNNAMED DAYS.TRUSave", {
            "prologue", "mediterranean-sea-expedition", "coastal-thailand-expedition",
            "croft-manor-expedition", "treasure-collector", "skilled-treasure-collector",
            "relic-collector", "dedicated-relic-collector",
        }, 69, 3),
        ("JAN MAYEN ISLAND - GATE OF THE DEAD.TRUSave", {
            "prologue", "mediterranean-sea-expedition", "coastal-thailand-expedition",
            "croft-manor-expedition", "southern-mexico-expedition",
            "treasure-collector", "skilled-treasure-collector", "dedicated-treasure-collector",
            "relic-collector", "dedicated-relic-collector",
        }, 119, 4),
        ("ANDAMAN SEA - RITUALS OLD.TRUSave", {
            "prologue", "mediterranean-sea-expedition", "coastal-thailand-expedition",
            "croft-manor-expedition", "southern-mexico-expedition", "jan-mayen-island-expedition",
            "treasure-collector", "skilled-treasure-collector", "dedicated-treasure-collector",
            "relic-collector", "dedicated-relic-collector",
        }, 149, 5),
        ("ARCTIC SEA - HELHEIM.TRUSave", {
            "prologue", "mediterranean-sea-expedition", "coastal-thailand-expedition",
            "croft-manor-expedition", "southern-mexico-expedition", "jan-mayen-island-expedition",
            "andaman-sea-expedition", "treasure-collector", "skilled-treasure-collector",
            "dedicated-treasure-collector", "relic-collector", "dedicated-relic-collector",
        }, 149, 5),
    ]
    for filename, expected_unlocked, exp_tr, exp_rl in checks:
        parsed = tru.parse_save_bytes((autos / filename).read_bytes())
        assert parsed["treasures_total"] == exp_tr, filename
        assert parsed["relics_total"] == exp_rl, filename
        got = {k for k, v in tru.evaluate_state(parsed).items() if v}
        assert got == expected_unlocked, f"{filename}: got={got}, expected={expected_unlocked}"


def test_normal_completion_excludes_master_survivalist():
    p = SAVES_ROOT / "TRU_Level_Start_Autosaves" / "GAME COMPLETE - TREASURE HUNT.TRUSave"
    parsed = tru.parse_save_bytes(p.read_bytes())
    assert parsed["treasures_total"] == 179
    assert parsed["relics_total"] == 6
    assert parsed["is_hardest_settings"] is False
    res = tru.evaluate_state(parsed)
    assert res["arctic-sea-expedition"] is True
    assert res["master-treasure-collector"] is True
    assert res["master-relic-collector"] is True
    assert res["master-survivalist"] is False
    assert sum(res.values()) == 15


def test_master_survivalist_100_percent_unlocks_all_16():
    p = SAVES_ROOT / "TRU_Treasure_Hunt" / "Treasure Hunt - Rewards.TRUSave"
    adapter = tru.TombRaiderUnderworldAdapter()
    parsed = adapter.parse_save(p.read_bytes())
    assert parsed is not None
    assert parsed["treasures_total"] == 179
    assert parsed["relics_total"] == 6
    assert parsed["is_hardest_settings"] is True
    unlocks = adapter.evaluate_save_unlocks(parsed)
    slugs = [s for s, _ in unlocks]
    # A completed save covers the 16 save/story achievements; the 8 challenge
    # achievements are live bridge hooks and never come from a save file.
    save_slugs = set(tru.ALL_SLUGS) - set(tru.CHALLENGE_SLUGS)
    assert len(save_slugs) == 16
    assert len(slugs) == 16
    assert set(slugs) == save_slugs
    # Second call should not re-announce already unlocked slugs
    assert adapter.evaluate_save_unlocks(parsed) == []


def test_live_ram_poller_all_8_story_expeditions():
    backend = FakeMemoryBackend()
    adapter = tru.TombRaiderUnderworldAdapter(memory_backend=backend)
    sequence = [
        ("l3_main_hall", "l1_seatop", "prologue"),
        ("l1_cine_ship_sinking", "l2_cliffclimb", "mediterranean-sea-expedition"),
        ("l2_cliffclimb", "l3_caverns_start", "coastal-thailand-expedition"),
        ("l3_mansion_exterior_afterburn", "l4_trailstart", "croft-manor-expedition"),
        ("l4_ballcourt", "l5_startsnow", "southern-mexico-expedition"),
        ("l5_valaskjalf", "l6_ship_exterior", "jan-mayen-island-expedition"),
        ("l6_ship_natla_room", "l7_thin_ice", "andaman-sea-expedition"),
    ]
    for old_lvl, new_lvl, expected_slug in sequence:
        backend.set_state(level=old_lvl)
        adapter.poll_telemetry()
        backend.set_state(level=new_lvl)
        got = [s for s, _ in adapter.poll_telemetry()]
        assert got == [expected_slug], f"transition {old_lvl}->{new_lvl}: got {got}"

    # Final Arctic Sea split in l7_yggdrasil_end
    backend.set_state(level="l7_yggdrasil_end", final_split=1, x=-3000.0, y=-5500.0)
    assert adapter.poll_telemetry() == []
    backend.set_state(level="l7_yggdrasil_end", final_split=0, x=-3000.0, y=-5500.0)
    got_final = [s for s, _ in adapter.poll_telemetry()]
    assert got_final == ["arctic-sea-expedition"]


def test_manifest_and_store_assets():
    manifest = json.loads((PLUGIN / "data" / "8140.json").read_text(encoding="utf-8"))
    assert manifest["appid"] == 8140
    assert manifest["appid"] == 8140
    achs = manifest["achievements"]
    assert len(achs) == 24
    assert sum(a["points"] for a in achs) == 1000
    assert [a["slug"] for a in achs] == list(tru.ALL_SLUGS)

    for a in achs:
        assert isinstance(a["trigger_rule"], dict) and a["trigger_rule"]
        icon_p = STORE_ROOT / "icons" / "8140" / f"{a['slug']}.png"
        locked_p = STORE_ROOT / "icons" / "8140" / "locked" / f"{a['slug']}.png"
        assert icon_p.is_file(), f"missing {icon_p}"
        assert locked_p.is_file(), f"missing {locked_p}"
        assert Image.open(icon_p).size == (256, 256)
        assert Image.open(locked_p).size == (256, 256)

    hero_im = Image.open(STORE_ROOT / "headers" / "8140-hero.jpg")
    thumb_im = Image.open(STORE_ROOT / "headers" / "8140-thumb.jpg")
    assert hero_im.width > hero_im.height and hero_im.width >= 1280
    assert thumb_im.width > thumb_im.height and thumb_im.width >= 900


def test_plugin_registration_and_bundled_assets():
    import games
    import legacyachievements_watcher as w
    from games.base import GameAdapter

    assert games.ADAPTER_CLASSES[8140] is tru.TombRaiderUnderworldAdapter
    assert issubclass(tru.TombRaiderUnderworldAdapter, GameAdapter)
    assert 8140 in games.DEFAULT_ACTIVE_APPIDS
    assert 8140 in w.DEFAULT_MULTI_CONFIG["games"]
    assert 8140 in json.loads((PLUGIN / "watcher/config.example.json").read_text())["games"]
    a = tru.TombRaiderUnderworldAdapter(memory_backend=FakeMemoryBackend())
    assert games.find_adapter_for_process("tru.exe", {8140: a}) is a
    lua = (PLUGIN / "backend/main.lua").read_text()
    import re
    assert re.search(r"local SUPPORTED_DEFAULT = \{[^}]*\b8140\b", lua)
    assert "appid == 8140" in lua
    manifest = json.loads((PLUGIN / "data" / "8140.json").read_text())
    assert len(manifest["achievements"]) == 24
    assert sum(x["points"] for x in manifest["achievements"]) == 1000
    for entry in manifest["achievements"]:
        slug = entry["slug"]
        # v0.46.0 catalog uses site-style "/icons/..." refs and the "iconLocked" key;
        # both spellings resolve to the same bundled file.
        locked_ref = entry.get("lockedIcon", entry.get("iconLocked"))
        for ref, expected in ((entry["icon"], f"icons/8140/{slug}.png"), (locked_ref, f"icons/8140/locked/{slug}.png")):
            assert isinstance(ref, str) and ref.lstrip("/") == expected
            raw = (PLUGIN / "data" / expected).read_bytes()
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            assert struct.unpack(">II", raw[16:24]) == (256, 256)
    for kind in ("hero", "thumb"):
        assert (PLUGIN / f"data/headers/8140-{kind}.jpg").is_file()
    assert (PLUGIN / "extras" / "tru_winmm_bridge.dll").is_file()


def test_bridge_dll_resolves_from_plugin_extras():
    from games import tru_bridge
    assert tru_bridge._source() == PLUGIN / "extras" / "tru_winmm_bridge.dll"


def test_existing_config_adds_tomb_raider_underworld(tmp_path):
    import auto_config
    import legacyachievements_watcher as w

    primary = tmp_path / "config.json"
    primary.write_text(json.dumps({"games": [21000], "tomb_raider_legend_7000_added": True}))
    auto_config.initialize(primary, tmp_path / "fallback.json", dict(w.DEFAULT_MULTI_CONFIG), None)
    saved = json.loads(primary.read_text())
    assert 8140 in saved["games"]
    assert saved["tomb_raider_underworld_8140_added"] is True
    saved["games"].remove(8140)
    primary.write_text(json.dumps(saved))
    auto_config.initialize(primary, tmp_path / "fallback.json", dict(w.DEFAULT_MULTI_CONFIG), None)
    assert 8140 not in json.loads(primary.read_text())["games"]
