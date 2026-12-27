"""Unit tests for Tomb Raider: Legend (AppID 7000) save-file achievement adapter."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))

from games.tomb_raider_legend_7000 import (
    CATALOG,
    DIFFICULTY_OFFSET,
    LEVEL_RECORD_SIZE,
    LEVEL_SLOTS,
    LEVEL_TABLE_OFFSET,
    SAVE_SIZE,
    TombRaiderLegendAdapter,
)

SAVES_ROOT = Path("/workspace/tr-research/legend/saves/all_saves")
MANIFEST_PATH = PLUGIN / "data" / "7000.json"


@pytest.fixture
def adapter() -> TombRaiderLegendAdapter:
    return TombRaiderLegendAdapter()


def _unlock_slugs(adapter: TombRaiderLegendAdapter, rel_path: str) -> set[str]:
    data = (SAVES_ROOT / rel_path).read_bytes()
    parsed = adapter.parse_save(data)
    assert parsed is not None
    return {slug for slug, _ in adapter.evaluate_save_unlocks(parsed)}


def test_catalog_and_manifest_integrity():
    assert len(CATALOG) == 23
    assert sum(a["points"] for a in CATALOG.values()) == 1000

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert manifest["appid"] == 7000
    assert len(manifest["achievements"]) == 23
    assert sum(a["points"] for a in manifest["achievements"]) == 1000
    assert {a["slug"] for a in manifest["achievements"]} == set(CATALOG.keys())


def test_rejects_invalid_saves(adapter: TombRaiderLegendAdapter):
    assert adapter.parse_save(b"") is None
    assert adapter.parse_save(b"\x00" * 1024) is None
    bad_magic = bytearray(SAVE_SIZE)
    assert adapter.parse_save(bytes(bad_magic)) is None

    # Valid save with corrupted header mirror must be rejected
    valid = bytearray((SAVES_ROOT / "TRL_Bolivia/Bolivia - checkpoint 4 - 0%.dat").read_bytes())
    valid[0x0808] ^= 0xFF
    assert adapter.parse_save(bytes(valid)) is None


def test_early_bolivia_save_unlocks_nothing(adapter: TombRaiderLegendAdapter):
    slugs = _unlock_slugs(adapter, "TRL_Bolivia/Bolivia - checkpoint 4 - 0%.dat")
    assert slugs == set()


def test_bolivia_mid_save_unlocks_5_bronze(adapter: TombRaiderLegendAdapter):
    slugs = _unlock_slugs(adapter, "TRL_Bolivia/Bolivia - checkpoint 17 - 2%.dat")
    assert slugs == {"collected-5-bronze-rewards"}


def test_progression_across_all_levels(adapter: TombRaiderLegendAdapter):
    # Peru start: Bolivia completed, 31B/16S/2G -> 5B + 15S + Completed Bolivia
    assert _unlock_slugs(adapter, "TRL_Peru/Peru - checkpoint 11 - 18%.dat") == {
        "collected-5-bronze-rewards",
        "collected-15-silver-rewards",
        "completed-bolivia",
    }

    # Japan start: + Peru completed
    assert _unlock_slugs(adapter, "TRL_Japan/Japan - checkpoint 1 - 29%.dat") == {
        "collected-5-bronze-rewards",
        "collected-15-silver-rewards",
        "completed-bolivia",
        "completed-peru",
    }

    # Ghana start: + Tokyo completed + 35 Bronze
    assert _unlock_slugs(adapter, "TRL_Ghana/West Africa - checkpoint 1 - 41%.dat") == {
        "collected-5-bronze-rewards",
        "collected-35-bronze-rewards",
        "collected-15-silver-rewards",
        "completed-bolivia",
        "completed-peru",
        "completed-tokyo",
    }

    # Kazakhstan start: + Ghana completed + 5 Gold
    assert _unlock_slugs(adapter, "TRL_Kazakhstan/Kazakhstan - checkpoint 1 - 53%.dat") == {
        "collected-5-bronze-rewards",
        "collected-35-bronze-rewards",
        "collected-15-silver-rewards",
        "collected-5-gold-rewards",
        "completed-bolivia",
        "completed-peru",
        "completed-tokyo",
        "completed-ghana",
    }

    # England start: + Kazakhstan completed
    assert _unlock_slugs(adapter, "TRL_England/England - checkpoint 1 - 64%.dat") == {
        "collected-5-bronze-rewards",
        "collected-35-bronze-rewards",
        "collected-15-silver-rewards",
        "collected-5-gold-rewards",
        "completed-bolivia",
        "completed-peru",
        "completed-tokyo",
        "completed-ghana",
        "completed-kazakhstan",
    }

    # Nepal start: + England completed + 30 Silver
    assert _unlock_slugs(adapter, "TRL_Nepal/Nepal - checkpoint 1 - 77%.dat") == {
        "collected-5-bronze-rewards",
        "collected-35-bronze-rewards",
        "collected-15-silver-rewards",
        "collected-30-silver-rewards",
        "collected-5-gold-rewards",
        "completed-bolivia",
        "completed-peru",
        "completed-tokyo",
        "completed-ghana",
        "completed-kazakhstan",
        "completed-england",
    }

    # Bolivia Redux start: + Nepal completed + 60 Bronze (adventure not yet complete!)
    assert _unlock_slugs(adapter, "TRL_Bolivia_Redux/Bolivia Redux - checkpoint 1 - 90%.dat") == {
        "collected-5-bronze-rewards",
        "collected-35-bronze-rewards",
        "collected-60-bronze-rewards",
        "collected-15-silver-rewards",
        "collected-30-silver-rewards",
        "collected-5-gold-rewards",
        "completed-bolivia",
        "completed-peru",
        "completed-tokyo",
        "completed-ghana",
        "completed-kazakhstan",
        "completed-england",
        "completed-nepal",
    }


def test_complete_100_adventurer_no_time_trials(adapter: TombRaiderLegendAdapter):
    slugs = _unlock_slugs(adapter, "TRL_100%_Complete/Complete - 100%.dat")
    assert len(slugs) == 14
    assert "complete-the-adventure" in slugs
    assert "complete-the-hard-adventure" not in slugs
    assert "completed-all-time-trials" not in slugs
    assert not any(s.endswith("-time-trial") for s in slugs)


def test_all_complete_100_unlocks_all_23_achievements(adapter: TombRaiderLegendAdapter):
    slugs = _unlock_slugs(adapter, "TRL_100%_Complete/ALL - Complete - 100%.dat")
    assert slugs == set(CATALOG.keys())
    assert len(slugs) == 23


def test_all_106_public_pc_saves_parse_cleanly(adapter: TombRaiderLegendAdapter):
    dat_files = sorted(SAVES_ROOT.rglob("*.dat"))
    assert len(dat_files) == 106
    for f in dat_files:
        parsed = adapter.parse_save(f.read_bytes())
        assert parsed is not None, f"Failed to parse {f}"
        assert parsed["total_rewards"] == parsed["rewards_list_count"], f"Reward invariant failed on {f}"
        unlocks = adapter.evaluate_save_unlocks(parsed)
        assert all(slug in CATALOG for slug, _ in unlocks)


def test_synthetic_time_trial_and_difficulty_boundaries(adapter: TombRaiderLegendAdapter):
    # Start from Complete - 100%.dat (Adventurer, 0 Time Trials)
    raw = bytearray((SAVES_ROOT / "TRL_100%_Complete/Complete - 100%.dat").read_bytes())

    # Flip ONLY Bolivia Time Trial
    raw[LEVEL_TABLE_OFFSET + LEVEL_SLOTS["bolivia"] * LEVEL_RECORD_SIZE + 4] = 1
    slugs = {s for s, _ in adapter.evaluate_save_unlocks(adapter.parse_save(bytes(raw)))}
    assert "completed-bolivia-time-trial" in slugs
    assert "completed-peru-time-trial" not in slugs
    assert "completed-all-time-trials" not in slugs

    # Flip 6 more Time Trials (7/8 total, leaving Bolivia Redux = 0) -> still NOT all Time Trials
    for lvl in ("peru", "tokyo", "ghana", "kazakhstan", "england", "nepal"):
        raw[LEVEL_TABLE_OFFSET + LEVEL_SLOTS[lvl] * LEVEL_RECORD_SIZE + 4] = 1
    slugs = {s for s, _ in adapter.evaluate_save_unlocks(adapter.parse_save(bytes(raw)))}
    assert "completed-all-time-trials" not in slugs

    # Flip Bolivia Redux Time Trial -> 8/8 unlocks completed-all-time-trials
    raw[LEVEL_TABLE_OFFSET + LEVEL_SLOTS["bolivia_redux"] * LEVEL_RECORD_SIZE + 4] = 1
    slugs = {s for s, _ in adapter.evaluate_save_unlocks(adapter.parse_save(bytes(raw)))}
    assert "completed-all-time-trials" in slugs
    assert "complete-the-hard-adventure" not in slugs

    # Set difficulty to 2 (Tomb Raider) -> unlocks complete-the-hard-adventure
    struct.pack_into("<H", raw, DIFFICULTY_OFFSET, 2)
    slugs = {s for s, _ in adapter.evaluate_save_unlocks(adapter.parse_save(bytes(raw)))}
    assert slugs == set(CATALOG.keys())


def test_plugin_registration_and_bundled_assets():
    import games
    import legacyachievements_watcher as w
    from games.base import GameAdapter

    assert games.ADAPTER_CLASSES[7000] is TombRaiderLegendAdapter
    assert issubclass(TombRaiderLegendAdapter, GameAdapter)
    assert 7000 in games.DEFAULT_ACTIVE_APPIDS
    assert 7000 in w.DEFAULT_MULTI_CONFIG["games"]
    assert 7000 in json.loads((PLUGIN / "watcher/config.example.json").read_text())["games"]
    a = TombRaiderLegendAdapter(background=False)
    assert games.find_adapter_for_process("trl.exe", {7000: a}) is a
    lua = (PLUGIN / "backend/main.lua").read_text()
    import re
    assert re.search(r"local SUPPORTED_DEFAULT = \{[^}]*\b7000\b", lua)
    assert "appid == 7000" in lua
    manifest = json.loads(MANIFEST_PATH.read_text())
    for entry in manifest["achievements"]:
        slug = entry["slug"]
        for key in ("title", "description", "points", "category"):
            assert entry[key] == CATALOG[slug][key]
        for key, expected in (("icon", f"icons/7000/{slug}.png"), ("lockedIcon", f"icons/7000/locked/{slug}.png")):
            assert entry[key] == expected
            raw = (PLUGIN / "data" / expected).read_bytes()
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            assert struct.unpack(">II", raw[16:24]) == (256, 256)
    for kind in ("hero", "thumb"):
        assert (PLUGIN / f"data/headers/7000-{kind}.jpg").is_file()


def test_existing_config_adds_tomb_raider_legend(tmp_path):
    import auto_config
    import legacyachievements_watcher as w

    primary = tmp_path / "config.json"
    primary.write_text(json.dumps({"games": [21000], "bionic_21670_added": True}))
    auto_config.initialize(primary, tmp_path / "fallback.json", dict(w.DEFAULT_MULTI_CONFIG), None)
    saved = json.loads(primary.read_text())
    assert 7000 in saved["games"]
    assert saved["tomb_raider_legend_7000_added"] is True
    saved["games"].remove(7000)
    primary.write_text(json.dumps(saved))
    auto_config.initialize(primary, tmp_path / "fallback.json", dict(w.DEFAULT_MULTI_CONFIG), None)
    assert 7000 not in json.loads(primary.read_text())["games"]
