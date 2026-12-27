"""Unit tests for upgraded F.E.A.R.: Perseus Mandate (21120) 26-achievement adapter & winmm bridge."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
REPO_WATCHER = PLUGIN / "watcher"
if str(REPO_WATCHER) not in sys.path:
    sys.path.insert(0, str(REPO_WATCHER))

from games import fearxp2_bridge  # noqa: E402
from games import fear_pm_21120 as pm  # noqa: E402


EXISTING_16_SLUGS = {
    "arrival-at-the-scene",
    "understanding-the-enemy",
    "beginning-of-the-end",
    "former-foes",
    "a-darker-place",
    "you-like-the-juice",
    "detective",
    "an-end-to-fear",
    "nothing-to-fear",
    "mastered-your-fear",
    "laser-showoff-pm",
    "minigun-marauder-pm",
    "high-tech-hitman",
    "an-advanced-arsenal",
    "the-bouncing-boom",
    "arms-master",
}

NEW_10_SLUGS = {
    "first-encounter",
    "a-friend-in-need",
    "cutting-off-the-head",
    "more-assault-than-recon",
    "while-youre-down-there",
    "you-must-be-on-the-team",
    "action-initiate",
    "instant-gratification",
    "action-veteran",
    "glutton-for-punishment",
}


def test_catalog_count_points_and_slugs() -> None:
    cat = pm.ACHIEVEMENT_CATALOG
    assert len(cat) == 26
    assert set(cat.keys()) == (EXISTING_16_SLUGS | NEW_10_SLUGS)
    total_pts = sum(m["points"] for m in cat.values())
    assert total_pts == 1000
    for slug, meta in cat.items():
        assert meta["points"] > 0, f"{slug} must have positive points"
        assert meta["title"] and meta["description"]


def test_bridge_boss_chen_credits_and_critters(tmp_path: Path) -> None:
    tracker = pm.PmAchievementTracker(state_path=tmp_path / "state.json")

    unlocked = dict(tracker.process_bridge_state({
        "pid": 1001,
        "world": "w09_underground",
        "nightcrawler_elite_killed": True,
        "tried_save_chen": True,
        "cutting_off": False,
        "critter_kills": 6,
    }))
    assert "first-encounter" in unlocked
    assert "a-friend-in-need" in unlocked
    assert "while-youre-down-there" not in unlocked

    # Same PID: critter count reaches 10, Commander defeated, Credits watched
    unlocked2 = dict(tracker.process_bridge_state({
        "pid": 1001,
        "world": "w17_escape",
        "nightcrawler_commander_killed": True,
        "credits_completed": True,
        "critter_kills": 10,
    }))
    assert "cutting-off-the-head" in unlocked2
    assert "you-must-be-on-the-team" in unlocked2
    assert "while-youre-down-there" in unlocked2


def test_bridge_critter_accumulation_across_sessions(tmp_path: Path) -> None:
    tracker = pm.PmAchievementTracker(state_path=tmp_path / "state.json")
    assert tracker.process_bridge_state({"pid": 101, "critter_kills": 4}) == []
    # Re-reading same PID same count must not double-count
    assert tracker.process_bridge_state({"pid": 101, "critter_kills": 4}) == []
    # New session PID 202 kills 6 more -> total 10
    res = dict(tracker.process_bridge_state({"pid": 202, "critter_kills": 6}))
    assert "while-youre-down-there" in res


def test_bridge_bonus_missions_normal_and_extreme(tmp_path: Path) -> None:
    tracker = pm.PmAchievementTracker(state_path=tmp_path / "state.json")

    u1 = dict(tracker.process_bridge_state({
        "pid": 500,
        "bonus_completed": ["Worlds\\ReleaseXP2\\IA_06_Clinic"],
        "bonus_completed_extreme": [],
    }))
    assert "action-initiate" in u1
    assert "instant-gratification" not in u1
    assert "action-veteran" not in u1

    u2 = dict(tracker.process_bridge_state({
        "pid": 500,
        "bonus_completed": ["IA_06_Clinic", "IA_07_Arena", "IA_08_Sprint"],
        "bonus_completed_extreme": ["IA_07_Arena"],
    }))
    assert "instant-gratification" in u2
    assert "action-veteran" in u2
    assert "glutton-for-punishment" not in u2

    u3 = dict(tracker.process_bridge_state({
        "pid": 500,
        "bonus_completed": ["IA_06_Clinic", "IA_07_Arena", "IA_08_Sprint"],
        "bonus_completed_extreme": ["IA_06_Clinic", "IA_07_Arena", "IA_08_Sprint"],
    }))
    assert "glutton-for-punishment" in u3


def test_bridge_exact_weapon_kills_and_arms_master(tmp_path: Path) -> None:
    tracker = pm.PmAchievementTracker(state_path=tmp_path / "state.json")
    u1 = dict(tracker.process_bridge_state({
        "pid": 777,
        "weapon_kills": {
            "LaserCarbine": 30,
            "Minigun": 30,
            "LightningArc": 20,
            "AdvancedRifle": 30,
            "GrenadeLauncher": 20,
        },
    }))
    assert "laser-showoff-pm" in u1
    assert "minigun-marauder-pm" in u1
    assert "high-tech-hitman" in u1
    assert "an-advanced-arsenal" in u1
    assert "the-bouncing-boom" in u1
    assert "arms-master" not in u1

    # Complete remaining 13 weapons for Arms Master
    all_ammo = {w: 1 for w in pm.PM_ARMS_MASTER_WEAPONS}
    u2 = dict(tracker.process_bridge_state({"pid": 778, "weapon_kills": all_ammo}))
    assert "arms-master" in u2


def test_more_assault_than_recon_clean_vs_missed(tmp_path: Path) -> None:
    # Clean run -> unlocks More Assault Than Recon + Mastered Your FEAR + Nothing to FEAR
    t_clean = pm.PmAchievementTracker(state_path=tmp_path / "clean.json")
    t_clean.process_profile_event(3, False, is_initial_scan=True)
    t_clean.process_bridge_state({
        "pid": 900,
        "world": "w01_introduction",
        "difficulty": 3,
        "level_exit_remaining_hostiles": {"w01_introduction": 0, "w02_sewer": 0},
    })
    res = dict(t_clean.process_profile_event(3, True, is_initial_scan=False))
    assert "an-end-to-fear" in res
    assert "nothing-to-fear" in res
    assert "mastered-your-fear" in res
    assert "more-assault-than-recon" in res

    # Missed enemy run -> does NOT unlock More Assault Than Recon
    t_miss = pm.PmAchievementTracker(state_path=tmp_path / "miss.json")
    t_miss.process_profile_event(1, False, is_initial_scan=True)
    t_miss.process_bridge_state({
        "pid": 901,
        "world": "w01_introduction",
        "difficulty": 1,
        "level_exit_remaining_hostiles": {"w01_introduction": 0, "w02_sewer": 2},
    })
    res_miss = dict(t_miss.process_profile_event(1, True, is_initial_scan=False))
    assert "an-end-to-fear" in res_miss
    assert "more-assault-than-recon" not in res_miss


def test_adapter_poll_bridge_state_file(tmp_path: Path) -> None:
    bpath = tmp_path / "fearxp2_live_state.json"
    bpath.write_text(json.dumps({
        "pid": 1234,
        "world": "w09_underground",
        "credits_completed": True,
        "ram_max_health": 150,
        "ram_max_slowmo": 13.0,
    }), encoding="utf-8")
    adapter = pm.FearPerseusMandateAdapter(
        state_path=tmp_path / "pm_state.json",
        bridge_state_path=bpath,
    )
    res = dict(adapter.poll_bridge_state())
    assert "you-must-be-on-the-team" in res
    assert "you-like-the-juice" in res


def test_bundled_catalog_and_icons() -> None:
    cat = json.loads((PLUGIN / "data" / "21120.json").read_text())["achievements"]
    assert {a["slug"] for a in cat} == set(pm.ACHIEVEMENT_CATALOG)
    assert len(cat) == 26
    assert sum(a["points"] for a in cat) == 1000
    for a in cat:
        assert a["points"] == pm.ACHIEVEMENT_CATALOG[a["slug"]]["points"]
        for key in ("icon", "lockedIcon"):
            raw = (PLUGIN / "data" / a[key]).read_bytes()
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            assert int.from_bytes(raw[16:20], "big") == 256
            assert int.from_bytes(raw[20:24], "big") == 256


def test_bridge_install_preserves_echopatch_and_foreign_dll(tmp_path: Path) -> None:
    game = tmp_path / "FEARXP2"
    game.mkdir()
    dll = PLUGIN / "extras" / "fearxp2_winmm_bridge.dll"
    assert fearxp2_bridge.install_bridge(game, running=False) == "not-game-dir"
    (game / "FEARXP.exe").write_bytes(b"MZ")
    assert fearxp2_bridge.install_bridge(game, running=False) == "not-game-dir"
    (game / "FEARXP2.exe").write_bytes(b"MZ")
    echo = game / "dinput8.dll"
    echo.write_bytes(b"EchoPatch")
    assert fearxp2_bridge.install_bridge(game, running=True) == "deferred-running"
    assert not (game / "winmm.dll").exists()
    assert fearxp2_bridge.install_bridge(game, running=False) == "installed"
    assert (game / "winmm.dll").read_bytes() == dll.read_bytes()
    assert fearxp2_bridge.install_bridge(game, running=False) == "up-to-date"
    (game / "winmm.dll").write_bytes(b"FOREIGN_WINMM")
    assert fearxp2_bridge.install_bridge(game, running=False) == "foreign-winmm"
    assert (game / "winmm.dll").read_bytes() == b"FOREIGN_WINMM"
    assert echo.read_bytes() == b"EchoPatch"


def test_bridge_discovery_and_validation(tmp_path: Path, monkeypatch) -> None:
    game = tmp_path / "steamapps" / "common" / "FEAR Ultimate Shooter Edition" / "FEARXP2"
    game.mkdir(parents=True)
    (game / "FEARXP2.exe").write_bytes(b"MZ")
    monkeypatch.setattr(fearxp2_bridge, "_steam_libraries", lambda: [tmp_path])
    assert fearxp2_bridge.discover_game_dirs() == [game]
    good = {"bridge": "fearxp2_winmm_bridge", "version": 1, "pid": 1}
    assert fearxp2_bridge.parse_live_state_doc(json.dumps(good)) == good
    assert fearxp2_bridge.parse_live_state_doc(json.dumps({**good, "bridge": "fearxp_winmm_bridge"})) is None
    assert fearxp2_bridge.parse_live_state_doc(json.dumps({**good, "appid": 21110})) is None
    assert fearxp2_bridge.parse_live_state_doc(b"{") is None


def test_watcher_deploys_before_launch_and_reads_live_unlocks(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace
    import legacyachievements_watcher as w

    game = tmp_path / "FEARXP2"
    game.mkdir()
    (game / "FEARXP2.exe").write_bytes(b"MZ")
    (game / "dinput8.dll").write_bytes(b"EchoPatch")
    live = tmp_path / "fearxp2_live_state.json"
    adapter = pm.FearPerseusMandateAdapter(
        state_path=tmp_path / "state.json", bridge_state_path=live, game_dirs=[game]
    )
    running = {"value": False}
    monkeypatch.setattr(fearxp2_bridge, "_fearxp2_running", lambda: running["value"])
    announced = []
    fake = SimpleNamespace(
        adapters={21120: adapter},
        active_process=None,
        args=SimpleNamespace(no_sync=True, dry_run=False),
        announce=lambda appid, slug, reason, sync=True: announced.append((appid, slug)),
    )

    w.MultiGameWatcher.poll_fear_live_bridges(fake)
    assert (game / "winmm.dll").read_bytes() == (PLUGIN / "extras" / "fearxp2_winmm_bridge.dll").read_bytes()
    assert (game / "dinput8.dll").read_bytes() == b"EchoPatch"

    running["value"] = True
    fake.active_process = (21120, 1234, "FEARXP2.exe")
    doc = {"bridge": "fearxp2_winmm_bridge", "version": 1, "pid": 1234}
    live.write_text(json.dumps(doc))
    w.MultiGameWatcher.poll_fear_live_bridges(fake)
    assert announced == []
    doc["nightcrawler_elite_killed"] = True
    live.write_text(json.dumps(doc))
    w.MultiGameWatcher.poll_fear_live_bridges(fake)
    assert (21120, "first-encounter") in announced

    doc["credits_completed"] = True
    live.write_text(json.dumps(doc))
    running["value"] = False
    fake.active_process = None
    w.MultiGameWatcher.poll_fear_live_bridges(fake)
    assert (21120, "you-must-be-on-the-team") in announced


def test_bridge_counters_survive_watcher_restart_and_do_not_duplicate_ram(tmp_path: Path, monkeypatch) -> None:
    state = tmp_path / "state.json"
    live = tmp_path / "live.json"
    doc = {
        "bridge": "fearxp2_winmm_bridge", "version": 1, "pid": 42,
        "critter_kills": 4, "weapon_kills": {"LaserCarbine": 3},
        "hooks": {"handle_destruction": True},
    }
    live.write_text(json.dumps(doc))
    a = pm.FearPerseusMandateAdapter(state_path=state, bridge_state_path=live, game_dirs=[])
    a.poll_live()
    restarted = pm.FearPerseusMandateAdapter(state_path=state, bridge_state_path=live, game_dirs=[])
    restarted.poll_live()
    assert restarted.tracker.state["critter_kills"] == 4
    assert restarted.tracker.state["weapon_kills"]["laser_carbine"] == 3

    monkeypatch.setattr(restarted.tracker._weapon_attributor, "process_sample", lambda **kw: [("laser_carbine", 1)])
    snap = pm.PmRamSnapshot(world="w02_sewer", player_ptr=1)
    restarted.tracker.active_game_pid = 42
    restarted.tracker.process_ram_snapshot(snap)
    assert restarted.tracker.state["weapon_kills"]["laser_carbine"] == 3

    # A different game process without the bridge falls back to RAM tracking.
    restarted.tracker.active_game_pid = 43
    restarted.tracker.process_ram_snapshot(snap)
    assert restarted.tracker.state["weapon_kills"]["laser_carbine"] == 4

    doc["pid"] = 43
    doc["critter_kills"] = 6
    doc["weapon_kills"] = {}
    live.write_text(json.dumps(doc))
    assert "while-youre-down-there" in dict(restarted.poll_live())


def test_existing_save_and_profile_formats_remain_supported(tmp_path: Path) -> None:
    root = tmp_path / "user"
    (root / "Profiles").mkdir(parents=True)
    profile = root / "Profiles" / "Profile000.gdb"
    profile.write_bytes(b"GADB")
    (root / "Save").mkdir()
    save = root / "Save" / "Reload.sav"
    save.write_bytes(b"save")
    (root / "Save" / "kpalv.sav").write_bytes(b"ignored")
    adapter = pm.FearPerseusMandateAdapter(state_path=tmp_path / "state.json", game_dirs=[])
    files = adapter.list_save_files([str(root)])
    assert profile in files and save in files
    assert root / "Save" / "kpalv.sav" not in files
    assert adapter.parse_save(b"GADB") is None
    assert adapter.parse_save(pm.fw._SAV_HEADER) is None
    ini = adapter.parse_save(b"[FEARXP2]\nReload_World=W03_Streets\n")
    assert ini is not None and ini["kind"] == "save_ini"
