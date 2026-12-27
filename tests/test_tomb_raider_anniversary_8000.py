"""Unit tests for Tomb Raider: Anniversary (AppID 8000) adapter against real PC saves."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

import os

sys.dont_write_bytecode = True
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from games import tomb_raider_anniversary_8000 as tra_mod

SAVES_ROOT = Path("/workspace/tr-research/anniversary/saves/extracted")

ADAPTER = tra_mod.ADAPTER


def unlocked_slugs(path: Path) -> set[str]:
    parsed = ADAPTER.parse_save(path.read_bytes())
    assert parsed is not None, f"Failed to parse {path}"
    return {slug for slug, _ in ADAPTER.evaluate_save_unlocks(parsed)}


def test_catalog_sums_to_1000_points():
    assert len(ADAPTER.catalog) == 16
    assert sum(a["points"] for a in ADAPTER.catalog.values()) == 1000
    for slug, meta in ADAPTER.catalog.items():
        assert meta["points"] > 0
        assert meta["title"]
        assert meta["description"]


def test_invalid_and_corrupt_bytes_return_none():
    assert ADAPTER.parse_save(b"") is None
    assert ADAPTER.parse_save(b"\x00" * 2048) is None
    assert ADAPTER.parse_save(b"NOT_A_TRA_FILE" * 100) is None


def test_sequential_real_profiles_progression():
    lp = SAVES_ROOT / "level_profiles"

    # 00 Croft Manor completed -> only croft_manor
    s00 = unlocked_slugs(lp / "00 Croft Manor completed profile" / "Profile.TRAProfile")
    assert s00 == {"croft_manor"}

    # 03 Lost Valley completed (Peru not yet finished: 6/8 art, 2/2 rel)
    s03 = unlocked_slugs(lp / "03 Lost Valley completed profile" / "Profile.TRAProfile")
    assert s03 == {"croft_manor"}

    # 04 Qualopec completed -> Peruvian Tomb Raider unlocked!
    s04 = unlocked_slugs(lp / "04 Qualopec completed profile" / "Profile.TRAProfile")
    assert s04 == {"croft_manor", "peruvian_tomb_raider"}

    # 08 Tihocan completed -> Greek Tomb Raider unlocked!
    s08 = unlocked_slugs(lp / "08 Tihocan completed profile" / "Profile.TRAProfile")
    assert s08 == {"croft_manor", "peruvian_tomb_raider", "greek_tomb_raider"}

    # 11 Sanctuary completed -> Egyptian Tomb Raider unlocked!
    s11 = unlocked_slugs(lp / "11 Sanctuary completed profile" / "Profile.TRAProfile")
    assert s11 == {
        "croft_manor",
        "peruvian_tomb_raider",
        "greek_tomb_raider",
        "egyptian_tomb_raider",
    }

    # 13 Great Pyramid completed -> game not finished yet, Lost Island missing 4 artifacts
    s13 = unlocked_slugs(lp / "13 Great Pyramid completed profile" / "Profile.TRAProfile")
    assert "lost_island_tomb_raider" not in s13
    assert "easy_game" not in s13

    # 14 Final Conflict completed (Medium difficulty, no time trials)
    s14 = unlocked_slugs(lp / "14 Final Conflict (game complete)" / "Profile.TRAProfile")
    assert s14 == {
        "croft_manor",
        "peruvian_tomb_raider",
        "greek_tomb_raider",
        "egyptian_tomb_raider",
        "lost_island_tomb_raider",
        "easy_game",
        "medium_game",
    }
    assert "hard_game" not in s14
    assert "peruvian_speed_run" not in s14


def test_time_trials_complete_profile():
    tt_path = SAVES_ROOT / "time_trials" / "Profile.TRAProfile"
    stt = unlocked_slugs(tt_path)
    assert stt == {
        "croft_manor",
        "peruvian_tomb_raider",
        "greek_tomb_raider",
        "egyptian_tomb_raider",
        "lost_island_tomb_raider",
        "easy_game",
        "medium_game",
        "croft_manor_speed_run",
        "peruvian_speed_run",
        "greek_speed_run",
        "egyptian_speed_run",
        "lost_island_speed_run",
    }


def test_difficulty_stacking_easy_medium_hard():
    base_bytes = bytearray((SAVES_ROOT / "level_profiles" / "14 Final Conflict (game complete)" / "Profile.TRAProfile").read_bytes())

    # Easy (0)
    struct.pack_into("<I", base_bytes, 0x20, 0)
    p_easy = ADAPTER.parse_save(bytes(base_bytes))
    assert p_easy is not None
    u_easy = {s for s, _ in ADAPTER.evaluate_save_unlocks(p_easy)}
    assert "easy_game" in u_easy
    assert "medium_game" not in u_easy
    assert "hard_game" not in u_easy

    # Medium (1)
    struct.pack_into("<I", base_bytes, 0x20, 1)
    p_med = ADAPTER.parse_save(bytes(base_bytes))
    assert p_med is not None
    u_med = {s for s, _ in ADAPTER.evaluate_save_unlocks(p_med)}
    assert {"easy_game", "medium_game"} <= u_med
    assert "hard_game" not in u_med

    # Hard (2)
    struct.pack_into("<I", base_bytes, 0x20, 2)
    p_hard = ADAPTER.parse_save(bytes(base_bytes))
    assert p_hard is not None
    u_hard = {s for s, _ in ADAPTER.evaluate_save_unlocks(p_hard)}
    assert {"easy_game", "medium_game", "hard_game"} <= u_hard


def test_real_trasave_weapon_progression():
    # Caves: pistols only -> no Weapon Master
    assert unlocked_slugs(SAVES_ROOT / "01_caves" / "Caves 1.TRASave") == set()
    assert unlocked_slugs(SAVES_ROOT / "01_caves" / "Caves completed.TRASave") == set()

    # Lost Valley 5 (before Shotgun) -> none; Lost Valley 6 (after Shotgun) -> Weapon Master III
    assert unlocked_slugs(SAVES_ROOT / "03_lostvalley" / "Lost Valley 5.TRASave") == set()
    assert unlocked_slugs(SAVES_ROOT / "03_lostvalley" / "Lost Valley 6.TRASave") == {"weapon_master_iii"}
    assert unlocked_slugs(SAVES_ROOT / "03_lostvalley" / "Lost Valley completed.TRASave") == {"weapon_master_iii"}

    # Coliseum 8 (before Magnums) -> Shotgun only; Coliseum 9 (after Magnums) -> Shotgun + Magnums
    assert unlocked_slugs(SAVES_ROOT / "06_coliseum" / "Coliseum 8.TRASave") == {"weapon_master_iii"}
    assert unlocked_slugs(SAVES_ROOT / "06_coliseum" / "Coliseum 9.TRASave") == {"weapon_master_iii", "weapon_master_i"}

    # Sanctuary 10 (before Uzis) -> Shotgun + Magnums; Sanctuary 11 (after Uzis) -> all 3 Weapon Masters!
    assert unlocked_slugs(SAVES_ROOT / "11_sanctuary" / "Sanctuary 10.TRASave") == {"weapon_master_iii", "weapon_master_i"}
    assert unlocked_slugs(SAVES_ROOT / "11_sanctuary" / "Sanctuary 11.TRASave") == {
        "weapon_master_iii",
        "weapon_master_i",
        "weapon_master_ii",
    }

    # Final Conflict completed -> all 3 Weapon Masters
    assert unlocked_slugs(SAVES_ROOT / "14_final" / "Final Conflict completed.TRASave") == {
        "weapon_master_iii",
        "weapon_master_i",
        "weapon_master_ii",
    }


def test_list_save_files_discovers_nested_profiles_and_saves():
    files = ADAPTER.list_save_files(extra_dirs=[str(SAVES_ROOT)])
    exts = {p.suffix.lower() for p in files}
    assert exts == {".traprofile", ".trasave"}
    assert len(files) >= 50


def test_format_save_outputs_readable_summaries():
    p = ADAPTER.parse_save((SAVES_ROOT / "time_trials" / "Profile.TRAProfile").read_bytes())
    assert p is not None
    txt = ADAPTER.format_save(p)
    assert "TRAProfile" in txt and "100%" in txt and "time_trials=15/15" in txt

    s = ADAPTER.parse_save((SAVES_ROOT / "14_final" / "Final Conflict completed.TRASave").read_bytes())
    assert s is not None
    stxt = ADAPTER.format_save(s)
    assert "TRASave" in stxt and "Shotgun" in stxt and "Magnums" in stxt and "Uzis" in stxt
