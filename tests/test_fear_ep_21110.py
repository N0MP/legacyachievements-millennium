"""Unit tests for F.E.A.R.: Extraction Point (21110) watcher & winmm.dll bridge."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
REPO_WATCHER = PLUGIN / "watcher"
if str(REPO_WATCHER) not in sys.path:
    sys.path.insert(0, str(REPO_WATCHER))

from games import fearxp_bridge  # noqa: E402
from games import fear_ep_21110 as ep  # noqa: E402


OFFICIAL_ACHIEVEMENTS = {
    "entering-desolation": ("Entering Desolation", 85, "Complete the Extraction Point campaign through \"Holiday\"."),
    "confronting-the-leviathans": ("Confronting the Leviathans", 85, "Complete the Extraction Point campaign through \"The L\"."),
    "living-in-fear": ("Living in Fear", 170, "Complete the Extraction Point campaign."),
    "mastery-of-fear": ("Mastery of Fear", 210, "Complete the Extraction Point campaign on Extreme."),
    "achievement-boost": ("Achievement Boost", 115, "Find all the health and slo-mo boosters in the Extraction Point campaign."),
    "no-batteries": ("No Batteries", 45, "Complete the Extraction Point campaign without letting the flashlight run down."),
    "fear-my-wrath": ("Fear My Wrath", 155, "Kill every enemy in the Extraction Point campaign."),
    "take-a-message": ("Take a Message", 45, "Answer all phone messages in the Extraction Point campaign."),
    "laser-showoff-ep": ("Laser Showoff", 45, "Kill 30 enemies with the Type-12 Laser Carbine in the Extraction Point campaign."),
    "minigun-marauder-ep": ("Minigun Marauder", 45, "Kill 30 enemies with the TG-2A Minigun in the Extraction Point campaign."),
}

REMOVED_SLUGS = [
    "church-of-fear",
    "survivalist-ep",
    "real-time-ep",
    "no-juice-ep",
    "slow-jo-ep",
    "explosives-expert-ep",
    "dead-eye-ep",
    "environmentalist-ep",
    "brawler-ep",
    "black-belt-ep",
    "turret-master-ep",
    "heavy-metal-ep",
    "ghost-buster-ep",
    "boomstick-ep",
    "nail-gunner-ep",
]


def test_catalog_integrity_and_1000_points():
    cat = ep.ACHIEVEMENT_CATALOG
    assert list(cat) == list(OFFICIAL_ACHIEVEMENTS)
    assert len(cat) == 10
    assert not set(REMOVED_SLUGS).intersection(cat)
    total_pts = sum(int(v["points"]) for v in cat.values())
    assert total_pts == 1000, f"Expected 1000 pts, got {total_pts}"
    for order, (slug, meta) in enumerate(cat.items()):
        assert (meta["title"], meta["points"], meta["description"]) == OFFICIAL_ACHIEVEMENTS[slug]
        assert meta["category"] in ("Progression", "Completion", "Collection", "Challenge", "Combat")
        assert ep.FearExtractionPointAdapter.catalog[slug]["order"] == order


def test_removed_achievements_ignored_from_saved_state_and_old_bridge(tmp_path: Path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"unlocked": {**{slug: 1 for slug in REMOVED_SLUGS}, "entering-desolation": 2}}))
    tracker = ep.EpAchievementTracker(state_path=state)
    assert tracker.state["unlocked"] == {"entering-desolation": 2}
    assert tracker.process_live_bridge_state({"unlocked": REMOVED_SLUGS}) == []
    tracker.save_state()
    assert json.loads(state.read_text())["unlocked"] == {"entering-desolation": 2}


def test_bridge_install_and_safety(tmp_path: Path):
    game_dir = tmp_path / "FEARXP"
    game_dir.mkdir()
    (game_dir / "FEARXP.exe").write_bytes(b"MZ")
    (game_dir / "dinput8.dll").write_bytes(b"ECHOPATCH")
    dll_src = PLUGIN / "extras" / "fearxp_winmm_bridge.dll"
    assert dll_src.is_file()

    # Deferred while running
    assert fearxp_bridge.install_bridge(game_dir, source=dll_src, running=True) == "deferred-running"
    assert not (game_dir / "winmm.dll").exists()

    # Clean install when not running
    assert fearxp_bridge.install_bridge(game_dir, source=dll_src, running=False) == "installed"
    assert (game_dir / "winmm.dll").read_bytes() == dll_src.read_bytes()
    assert (game_dir / "dinput8.dll").read_bytes() == b"ECHOPATCH"  # EchoPatch untouched!
    assert (game_dir / fearxp_bridge.INSTALL_MARKER).is_file()

    # Up-to-date on second call
    assert fearxp_bridge.install_bridge(game_dir, source=dll_src, running=False) == "up-to-date"

    # Refuse foreign winmm.dll
    (game_dir / "winmm.dll").write_bytes(b"FOREIGN_WINMM")
    assert fearxp_bridge.install_bridge(game_dir, source=dll_src, running=False) == "foreign-winmm"
    assert (game_dir / "winmm.dll").read_bytes() == b"FOREIGN_WINMM"


def test_live_bridge_doc_validation():
    good = json.dumps({
        "format": "legacyachievements-fearxp-live-v1",
        "appid": 21110,
        "unlocked": ["laser-showoff-ep"],
        "stats": {"headshot_kills": 75},
    })
    assert fearxp_bridge.parse_live_state_doc(good) is not None
    # Wrong appid rejected
    bad_app = json.dumps({"format": "legacyachievements-fearxp-live-v1", "appid": 21090, "unlocked": []})
    assert fearxp_bridge.parse_live_state_doc(bad_app) is None
    # Wrong format rejected
    bad_fmt = json.dumps({"format": "legacyachievements-fear-live-v1", "appid": 21110, "unlocked": []})
    assert fearxp_bridge.parse_live_state_doc(bad_fmt) is None


def test_live_bridge_combat_and_weapon_unlocks(tmp_path: Path):
    live_file = tmp_path / "fearxp_live_state.json"
    adapter = ep.FearExtractionPointAdapter(
        state_path=tmp_path / "fearxp_state.json",
        live_path=live_file,
        game_dirs=[],
    )
    doc = {
        "format": "legacyachievements-fearxp-live-v1",
        "appid": 21110,
        "bridge": "fearxp_winmm_bridge",
        "world": "Warehouse_02.World00p",
        "unlocked": [],
        "stats": {
            "headshot_kills": 75,
            "punch_melee_kills": 20,
            "kick_melee_kills": 20,
            "turret_kills": 15,
            "rev6_kills": 3,
            "phantom_kills": 10,
            "environmental_kills": 10,
            "max_slowmo_kills": 5,
            "max_explosive_multikill": 3,
            "campaign_kills": 185,
            "total_kills": 185,
            "slowmo_used_in_run": False,
            "player_died_in_run": False,
        },
        "weapon_kills": {
            "laser_carbine": 30,
            "minigun": 30,
            "shotgun": 40,
            "penetrator": 30,
        },
    }
    live_file.write_text(json.dumps(doc), encoding="utf-8")
    unlocked = {slug for slug, _ in adapter.poll_live()}
    assert unlocked == {"laser-showoff-ep", "minigun-marauder-ep"}
    # Second poll with unchanged file should return empty (mtime/size cached)
    assert adapter.poll_live() == []


def test_perfect_challenge_run_completion(tmp_path: Path):
    tracker = ep.EpAchievementTracker(state_path=tmp_path / "state.json")
    tracker.set_profile_difficulty(3)  # Extreme

    # Start run at xp_intro -> church_01 -> church_02 -> warehouse_01 -> warehouse_02 -> warehouse_03 -> subway_03 -> office_01 -> hospital_03
    out_all = []
    for w in ("xp_intro", "church_01", "church_02", "warehouse_01", "warehouse_02", "warehouse_03", "subway_03", "office_01"):
        out_all.extend(tracker.process_ram_snapshot(ep.EpRamSnapshot(
            world=f"{w}.World00p", player_ptr=0x1000, player_state=1, max_hp=100.0, max_slowmo=10.0, flashlight_charge=18.0
        )))
    slugs_mid = {s for s, _ in out_all}
    assert slugs_mid == {"entering-desolation", "confronting-the-leviathans"}

    # Bridge reports 195 campaign kills, no deaths, no SlowMo
    tracker.process_live_bridge_state({
        "unlocked": [],
        "stats": {"campaign_kills": 195, "slowmo_used_in_run": False, "player_died_in_run": False},
    })

    # Hospital_03 active gameplay then end cutscene
    tracker.process_ram_snapshot(ep.EpRamSnapshot(
        world="Hospital_03.World00p", cutscene=0, player_ptr=0x1000, player_state=1, max_hp=100.0, max_slowmo=10.0, flashlight_charge=15.0
    ))
    end_unlocks = {s for s, _ in tracker.process_ram_snapshot(ep.EpRamSnapshot(
        world="Hospital_03.World00p", cutscene=1, player_ptr=0x1000, player_state=1, max_hp=100.0, max_slowmo=10.0, flashlight_charge=15.0
    ))}
    assert {
        "living-in-fear",
        "mastery-of-fear",
        "no-batteries",
        "fear-my-wrath",
    } == end_unlocks


def test_failed_challenges_blocked_on_completion(tmp_path: Path):
    tracker = ep.EpAchievementTracker(state_path=tmp_path / "state.json")
    tracker.set_profile_difficulty(1)  # Moderate

    tracker.process_ram_snapshot(ep.EpRamSnapshot(
        world="xp_intro.World00p", player_ptr=0x1000, player_state=1, max_hp=100.0, max_slowmo=10.0, flashlight_charge=20.0
    ))
    # Fail every challenge: die, use SlowMo, pick up booster, drain flashlight, low kills
    tracker.process_ram_snapshot(ep.EpRamSnapshot(
        world="Church_01.World00p", player_ptr=0x1000, player_state=2, destructible_flags=0x02,
        max_hp=120.0, max_slowmo=11.0, slowmo_controlled=True, flashlight_charge=0.0
    ))
    tracker.process_ram_snapshot(ep.EpRamSnapshot(
        world="Church_01.World00p", player_ptr=0x1000, player_state=1, destructible_flags=0x00,
        max_hp=120.0, max_slowmo=11.0, flashlight_charge=0.0
    ))
    end_unlocks = {s for s, _ in tracker.process_game_ini_event({"end_game": True}, is_initial_scan=False)}
    assert "living-in-fear" in end_unlocks
    for blocked in ("mastery-of-fear", "no-batteries", "fear-my-wrath", *REMOVED_SLUGS):
        assert blocked not in end_unlocks


def test_phones_and_boosters(tmp_path: Path):
    tracker = ep.EpAchievementTracker(state_path=tmp_path / "state.json")
    u1 = {s for s, _ in tracker.process_save_event({"collected_phones": list(ep.EP_INTEL_PHONES), "max_health": 155, "max_slowmo": 12.25})}
    assert "take-a-message" in u1
    assert "achievement-boost" in u1


def test_bundled_catalog_and_icons():
    cat = json.loads((PLUGIN / "data" / "21110.json").read_text())["achievements"]
    assert {a["slug"] for a in cat} == set(ep.ACHIEVEMENT_CATALOG)
    assert len(cat) == 10
    assert [a["slug"] for a in cat] == list(OFFICIAL_ACHIEVEMENTS)
    assert sum(a["points"] for a in cat) == 1000
    for a in cat:
        assert (a["title"], a["points"], a["description"]) == OFFICIAL_ACHIEVEMENTS[a["slug"]]
        assert a["order"] == list(OFFICIAL_ACHIEVEMENTS).index(a["slug"])
        for key in ("icon", "lockedIcon"):
            raw = (PLUGIN / "data" / a[key]).read_bytes()
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            assert int.from_bytes(raw[16:20], "big") == 256
            assert int.from_bytes(raw[20:24], "big") == 256
    icon_dir = PLUGIN / "data" / "icons" / "21110"
    expected_icons = {icon_dir / sub / f"{slug}.png" for slug in OFFICIAL_ACHIEVEMENTS for sub in ("", "locked")}
    assert set(icon_dir.rglob("*.png")) == expected_icons


def test_watcher_deploys_before_launch_and_reads_live_unlocks(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import legacyachievements_watcher as w

    game = tmp_path / "FEARXP"
    game.mkdir()
    (game / "FEARXP.exe").write_bytes(b"MZ")
    live = tmp_path / "fearxp_live_state.json"
    adapter = ep.FearExtractionPointAdapter(
        state_path=tmp_path / "state.json", live_path=live, game_dirs=[game]
    )
    running = {"value": False}
    monkeypatch.setattr(fearxp_bridge, "_fearxp_running", lambda: running["value"])
    announced = []
    fake = SimpleNamespace(
        adapters={21110: adapter},
        active_process=None,
        args=SimpleNamespace(no_sync=True, dry_run=False),
        announce=lambda appid, slug, reason, sync=True: announced.append((appid, slug)),
    )

    w.MultiGameWatcher.poll_fear_live_bridges(fake)
    assert (game / "winmm.dll").read_bytes() == (PLUGIN / "extras" / "fearxp_winmm_bridge.dll").read_bytes()

    running["value"] = True
    fake.active_process = (21110, 1234, "FEARXP.exe")
    live.write_text(json.dumps({
        "format": fearxp_bridge.LIVE_FORMAT,
        "appid": 21110,
        "unlocked": [],
    }))
    w.MultiGameWatcher.poll_fear_live_bridges(fake)
    assert announced == []

    live.write_text(json.dumps({
        "format": fearxp_bridge.LIVE_FORMAT,
        "appid": 21110,
        "unlocked": ["laser-showoff-ep", *REMOVED_SLUGS],
    }))
    w.MultiGameWatcher.poll_fear_live_bridges(fake)
    assert announced == [(21110, "laser-showoff-ep")]

    live.write_text(json.dumps({
        "format": fearxp_bridge.LIVE_FORMAT,
        "appid": 21110,
        "unlocked": ["laser-showoff-ep", "fear-my-wrath", *REMOVED_SLUGS],
    }))
    running["value"] = False
    fake.active_process = None
    w.MultiGameWatcher.poll_fear_live_bridges(fake)
    assert announced == [(21110, "laser-showoff-ep"), (21110, "fear-my-wrath")]


def test_stale_live_catalog_cannot_restore_removed_achievements(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace
    import legacyachievements_watcher as w

    adapter = ep.FearExtractionPointAdapter(state_path=tmp_path / "state.json", game_dirs=[])
    stale = [{"slug": slug, "title": slug, "points": 20} for slug in REMOVED_SLUGS]
    stale += [{"slug": slug, "title": title + " - EP", "points": 30} for slug, (title, _, _) in OFFICIAL_ACHIEVEMENTS.items()]
    monkeypatch.setattr(w, "user_library_dir", lambda cfg: tmp_path)
    monkeypatch.setattr(w.live_sync, "load_cached", lambda lib, appid: {"appid": 21110, "achievements": stale})
    exp = SimpleNamespace(cfg={}, appid=21110, adapter=adapter, unlocked={}, rarity={}, rarity_from_site=False)
    assert w.apply_live_catalog(exp)
    assert list(adapter.catalog) == list(OFFICIAL_ACHIEVEMENTS)
    assert sum(a["points"] for a in adapter.catalog.values()) == 1000
    assert adapter.catalog["laser-showoff-ep"]["title"] == "Laser Showoff"
