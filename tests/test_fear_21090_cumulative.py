"""F.E.A.R. (21090) cumulative kill progress across playthroughs, reloads, and restarts."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "watcher"))

import fear_watcher as fw
from games import fear_bridge
from games.fear_21090 import FearAdapter
from test_save_protection import h, fear_adapter  # noqa: F401

COMBAT = [
    ("environmentalist", "environmental_kills", 10),
    ("vermin-badge", "vermin_kills", 5),
    ("dead-eye", "headshot_kills", 150),
    ("brawler", "punch_melee_kills", 50),
    ("black-belt", "kick_melee_kills", 50),
    ("belly-gunner", "turret_kills", 20),
]

WEAPON_NAMES = {
    "pistol": "Pistol",
    "submachine_gun": "SubmachineGun",
    "assault_rifle": "Assault Rifle",
    "shotgun": "Shotgun",
    "penetrator": "Nail Gun",
    "asp_rifle": "Semi-Auto Rifle",
    "repeating_cannon": "Cannon",
    "particle_weapon": "Plasma Weapon",
    "rocket_launcher": "Missile Launcher",
    "frag_grenade": "Frag Grenade",
    "proximity_mine": "Proximity",
    "remote_bomb": "Remote Charge",
}
AMMO = {weapon: idx for idx, weapon in fw.BASE_AMMO_INDEX_TO_WEAPON.items()}


def slugs(result):
    return {slug for slug, _ in result}


def doc(weapons=None, stats=None, world="Intro", legacy=False):
    d = {
        "format": fear_bridge.LIVE_FORMAT,
        "appid": 21090,
        "bridge": "fear_winmm_bridge",
        "world": world,
        "unlocked": [],
        "stats": dict(stats or {}),
        "weapon_kills": dict(weapons or {}),
    }
    if not legacy:
        d["counter_version"] = 2
    return d


def snap(weapon, kills, world="docks", **kwargs):
    ammo = [200] * fw.AMMO_ARRAY_COUNT
    ammo[AMMO[weapon]] -= kills
    throwable = weapon in fw.BASE_THROWABLE_EXPLOSIVES
    values = dict(
        world=world,
        player_ptr=0x100000,
        m_hobject=1,
        ammo_ptr=0x200000,
        weapons_ptr=0x300000,
        ammo=tuple(ammo),
        cur_weapon_handle=0x400000,
        cur_weapon_name=WEAPON_NAMES[weapon],
        shots_fired=0 if throwable else kills,
        enemy_kills=kills,
    )
    values.update(kwargs)
    return fw.FearRamSnapshot(**values)


def ram_kills(tracker, weapon, start, count, world="docks"):
    out = set()
    for k in range(start + 1, start + count + 1):
        out |= slugs(tracker.process_ram_snapshot(snap(weapon, k, world)))
    return out


def test_demolitions_catalog_requires_25():
    data = json.loads((PLUGIN / "data" / "21090.json").read_text(encoding="utf-8"))
    achievements = data["achievements"]
    item = next(a for a in achievements if a["slug"] == "demolitions-expert")
    assert item["description"] == "Kill 25 enemies with the N6A3, AT-S, or M77 in the campaign."
    assert item["trigger_rule"]["condition"] == "weapon_kills:frag_grenade+proximity_mine+remote_bomb>=25"
    assert fw.ACHIEVEMENT_CATALOG["demolitions-expert"]["description"] == item["description"]
    assert ("demolitions-expert", "explosives", 25) in fw.BASE_WEAPON_KILL_TARGETS
    assert sum(a["points"] for a in achievements) == 1000
    assert all(a["points"] % 5 == 0 for a in achievements)
    for a in achievements:
        if "trigger_rule" in a:
            rule = a["trigger_rule"]
            assert isinstance(json.loads(rule) if isinstance(rule, str) else rule, dict)


def test_demolitions_15_plus_10_across_new_playthrough(tmp_path):
    path = tmp_path / "fear_state.json"
    t = fw.FearAchievementTracker(path)
    first = {"frag_grenade": 5, "proximity_mine": 5, "remote_bomb": 5}
    assert "demolitions-expert" not in slugs(t.process_live_bridge_state(doc(first, world="Alma")))

    # Quit, restart, and begin a new campaign.
    t = fw.FearAchievementTracker(path)
    t.process_save_event({"valid": True, "world": "intro"}, is_reload_sav=True)
    assert t.process_ram_snapshot(snap("frag_grenade", 0, "intro")) == []
    assert "demolitions-expert" not in slugs(t.process_live_bridge_state(doc(first)))

    before = dict(first, frag_grenade=14)
    assert "demolitions-expert" not in slugs(t.process_live_bridge_state(doc(before)))
    after = dict(first, frag_grenade=15)
    assert "demolitions-expert" in slugs(t.process_live_bridge_state(doc(after)))
    assert sum(fw.FearAchievementTracker(path).state["weapon_kills"].values()) == 25


def test_demolitions_ram_new_playthrough_and_checkpoint(tmp_path):
    path = tmp_path / "fear_state.json"
    t = fw.FearAchievementTracker(path)
    t.process_ram_snapshot(snap("frag_grenade", 0, "docks"))
    assert "demolitions-expert" not in ram_kills(t, "frag_grenade", 0, 15)
    assert t.state["weapon_kills"]["frag_grenade"] == 15

    t.process_ram_snapshot(fw.FearRamSnapshot(world="docks", loading=True))
    t.process_ram_snapshot(snap("frag_grenade", 0, "intro"))
    assert t.state["weapon_kills"]["frag_grenade"] == 15
    assert "demolitions-expert" not in ram_kills(t, "frag_grenade", 0, 4, "intro")

    # Death followed by reloading a checkpoint.
    t.process_ram_snapshot(snap("frag_grenade", 4, "intro", hp=0, player_state=3))
    t.process_ram_snapshot(snap("frag_grenade", 0, "intro"))
    assert t.state["weapon_kills"]["frag_grenade"] == 19

    t = fw.FearAchievementTracker(path)
    t.process_ram_snapshot(snap("frag_grenade", 100, "intro"))  # loaded save is only a baseline
    assert t.state["weapon_kills"]["frag_grenade"] == 19
    assert "demolitions-expert" not in ram_kills(t, "frag_grenade", 100, 5, "intro")
    assert "demolitions-expert" in ram_kills(t, "frag_grenade", 105, 1, "intro")
    assert t.state["weapon_kills"]["frag_grenade"] == 25


@pytest.mark.parametrize("slug,weapon,target", [x for x in fw.BASE_WEAPON_KILL_TARGETS if x[1] != "explosives"])
def test_every_weapon_accumulates_across_playthroughs(tmp_path, slug, weapon, target):
    path = tmp_path / "fear_state.json"
    t = fw.FearAchievementTracker(path)
    first = target // 2

    t.process_ram_snapshot(snap(weapon, 0, "docks"))
    assert slug not in ram_kills(t, weapon, 0, first)
    assert t.state["weapon_kills"][weapon] == first

    # New campaign in the same session resets the game's own counters.
    t.process_ram_snapshot(snap(weapon, 0, "intro"))
    assert slug not in ram_kills(t, weapon, 0, 1, "intro")

    # Death and checkpoint reload.
    t.process_ram_snapshot(snap(weapon, 1, "intro", hp=0, player_state=3))
    t.process_ram_snapshot(snap(weapon, 0, "intro"))
    t.process_save_event({"valid": True, "world": "intro"}, is_reload_sav=True, is_initial_scan=True)

    t = fw.FearAchievementTracker(path)
    t.process_ram_snapshot(snap(weapon, 0, "docks"))
    remaining = target - first - 1
    assert slug not in ram_kills(t, weapon, 0, remaining - 1)
    assert slug in ram_kills(t, weapon, remaining - 1, 1)
    assert fw.FearAchievementTracker(path).state["weapon_kills"][weapon] == target


@pytest.mark.parametrize("slug,key,target", fw.BASE_WEAPON_KILL_TARGETS)
def test_every_bridge_weapon_counter_survives_restart_and_legacy_reset(tmp_path, slug, key, target):
    weapon = "frag_grenade" if key == "explosives" else key
    path = tmp_path / "fear_state.json"
    t = fw.FearAchievementTracker(path)
    first = target - 3

    assert slug not in slugs(t.process_live_bridge_state(doc({weapon: first}, world="Alma", legacy=True)))
    # Repeated polling never double-counts.
    t.process_live_bridge_state(doc({weapon: first}, world="Alma", legacy=True))
    assert t.state["weapon_kills"][weapon] == first

    t = fw.FearAchievementTracker(path)
    # An older bridge erased its weapon map on restart.
    assert slug not in slugs(t.process_live_bridge_state(doc({}, legacy=True)))
    assert t.state["weapon_kills"][weapon] == first
    assert slug not in slugs(t.process_live_bridge_state(doc({weapon: 1}, legacy=True)))
    assert t.state["weapon_kills"][weapon] == first + 1

    # Upgrading to the fixed bridge recovers the retained total.
    t = fw.FearAchievementTracker(path)
    t.process_live_bridge_state(doc({weapon: first + 1}))
    assert t.state["weapon_kills"][weapon] == first + 1
    assert slug not in slugs(t.process_live_bridge_state(doc({weapon: first + 2})))
    assert slug in slugs(t.process_live_bridge_state(doc({weapon: first + 3})))
    assert fw.FearAchievementTracker(path).state["weapon_kills"][weapon] == target


@pytest.mark.parametrize("slug,stat,target", COMBAT)
def test_every_combat_counter_accumulates_across_playthroughs(tmp_path, slug, stat, target):
    path = tmp_path / "fear_state.json"
    t = fw.FearAchievementTracker(path)
    first = target // 2
    assert slug not in slugs(t.process_live_bridge_state(doc(stats={stat: first}, world="Alma")))

    t = fw.FearAchievementTracker(path)
    t.process_ram_snapshot(snap("pistol", 0, "intro"))
    t.process_save_event({"valid": True, "world": "intro"}, is_reload_sav=True)
    # A lower or reset snapshot cannot remove persisted progress.
    t.process_live_bridge_state(doc(stats={stat: 0}, world="Intro"))
    assert t.state["bridge_stats"][stat] == first
    t.process_live_bridge_state(doc(stats={stat: first}, world="Intro"))
    assert t.state["bridge_stats"][stat] == first

    assert slug not in slugs(t.process_live_bridge_state(doc(stats={stat: target - 1})))
    assert slug in slugs(t.process_live_bridge_state(doc(stats={stat: target})))
    assert fw.FearAchievementTracker(path).state["bridge_stats"][stat] == target


def test_suicides_persist_across_new_campaigns(tmp_path):
    path = tmp_path / "fear_state.json"
    t = fw.FearAchievementTracker(path)
    for i in range(5):
        t = fw.FearAchievementTracker(path)
        t.process_ram_snapshot(snap("pistol", 0, "docks"))
        t.process_ram_snapshot(snap("pistol", 0, "intro"))
        t.process_ram_snapshot(snap("pistol", 0, "intro"))
        out = slugs(t.process_ram_snapshot(
            snap("pistol", 0, "intro", hp=0, player_state=3, m_hlast_damager=1, num_times_killed=1)
        ))
        assert ("suicide-king" in out) == (i == 4)
    assert fw.FearAchievementTracker(path).state["suicides"] == 5


def test_single_action_and_campaign_challenges_remain_separate():
    t_targets = {slug for slug, _, _ in fw.BASE_WEAPON_KILL_TARGETS}
    cumulative = t_targets | {slug for slug, _, _ in COMBAT} | {"suicide-king"}
    kill_achievements = {
        slug for slug, meta in fw.ACHIEVEMENT_CATALOG.items()
        if meta["description"].lower().startswith("kill ")
    }
    assert kill_achievements - cumulative == {"explosives-expert", "slow-jo", "exterminator"}


def write_live(h, d):
    h.live.write_text(json.dumps(d), encoding="utf-8")


def test_protected_demolitions_unlocks_live_across_playthroughs(h):
    a = fear_adapter(h, 21090)
    write_live(h, doc())
    h.start(21090, a)
    assert h.poll() == []

    write_live(h, doc({"frag_grenade": 15}, world="Alma"))
    assert h.poll() == []

    # Restart watcher; loading a downloaded save must not award anything.
    a = FearAdapter(state_path=a.tracker.state_path, live_path=h.live, game_dirs=[])
    h.put("Downloaded.sav", b"downloaded save")
    h.start(21090, a)
    assert h.poll() == []
    a.evaluate_save_unlocks(
        {"valid": True, "world": "intro", "weapon_kills": {"frag_grenade": 500}, "enemy_kills": 500},
        is_reload_sav=True,
        is_initial_scan=True,
    )
    assert a.tracker.state["weapon_kills"]["frag_grenade"] == 15

    write_live(h, doc({"frag_grenade": 15}, world="Intro"))
    assert h.poll() == []
    write_live(h, doc({"frag_grenade": 15, "proximity_mine": 9}, world="Intro"))
    assert h.poll() == []
    write_live(h, doc({"frag_grenade": 15, "proximity_mine": 10}, world="Intro"))
    assert h.poll() == ["demolitions-expert"]
    assert h.poll() == ["demolitions-expert"]


@pytest.mark.parametrize("stored_in_watcher", [True, False])
def test_existing_progress_under_old_threshold_unlocks_on_next_live_kill(h, stored_in_watcher):
    a = fear_adapter(h, 21090)
    if stored_in_watcher:
        a.tracker.state["weapon_kills"] = {"frag_grenade": 30}
        state = dict(a.tracker.state)
        state.pop("demolitions_threshold_v25", None)
        a.tracker.state_path.write_text(json.dumps(state), encoding="utf-8")
        a = FearAdapter(state_path=a.tracker.state_path, live_path=h.live, game_dirs=[])

    write_live(h, doc({"frag_grenade": 30}))
    h.start(21090, a)
    assert h.poll() == []

    # Restarting again before another kill must not lose the pending achievement.
    a = FearAdapter(state_path=a.tracker.state_path, live_path=h.live, game_dirs=[])
    h.start(21090, a)
    assert h.poll() == []

    write_live(h, doc({"frag_grenade": 30, "pistol": 1}))
    assert h.poll() == []
    write_live(h, doc({"frag_grenade": 31, "pistol": 1}))
    assert h.poll() == ["demolitions-expert"]


def test_existing_completed_bridge_state_does_not_unlock_on_load(h):
    a = fear_adapter(h, 21090)
    write_live(h, doc({"pistol": 80}, stats={"headshot_kills": 200}))
    h.start(21090, a)
    assert h.poll() == []
    write_live(h, doc({"pistol": 80}, stats={"headshot_kills": 200}, world="Docks"))
    assert h.poll() == []


def test_native_bridge_restores_and_immediately_persists_kill_counters():
    source = (PLUGIN / "extras" / "fear_winmm_bridge.cpp").read_text(encoding="utf-8")
    load = source[source.index("static void LoadExistingState()"):source.index("static void RecoverWatcherProgress()")]
    assert 'g_state->weapon_kills = ParseJsonCounters(text, "weapon_kills");' in load
    for _, stat, _ in COMBAT:
        assert f'ParseJsonU32(text, "{stat}")' in load
    worker = source[source.index("static DWORD WINAPI Worker(void*)"):]
    assert worker.index("LoadExistingState();") < worker.index("RecoverWatcherProgress();") < worker.index("FlushStateLocked(true);")
    hook = source[source.index("static void __fastcall Hook_HandleDestruction"):source.index("// ---- Detour installation ----")]
    assert "FlushStateLocked(true);" in hook
    poll = source[source.index("static void PollRuntime()"):source.index("static DWORD WINAPI Worker(void*)")]
    assert "weapon_kills" not in poll
    assert b'"counter_version"' in (PLUGIN / "extras" / "fear_winmm_bridge.dll").read_bytes()
