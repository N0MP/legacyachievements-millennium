"""Live-transition protection: loading saves baselines state; gameplay unlocks."""
from __future__ import annotations

import json
import os
import shutil
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))

import legacyachievements_watcher as w
import lego_batman_watcher as legacy
from games import ADAPTER_CLASSES, fear_bridge, fearxp_bridge
from games import fear2_16450 as fear2
from games import tomb_raider_anniversary_8000 as tra
from games.fear_21090 import FearAdapter
from games.fear_ep_21110 import FearExtractionPointAdapter
from games.fear_pm_21120 import FearPerseusMandateAdapter

PUBLIC = Path("/workspace/tr-research/anniversary/saves/extracted/03_lostvalley/Lost Valley 14.TRASave")


def save_bytes(shotgun=False, magnums=False, uzis=False, area="pu15", marker=0):
    data = bytearray(max(tra.SAVE_MIN_SIZE, 0xA00))
    struct.pack_into("<H", data, 0x02, tra.MAGIC_U16)
    struct.pack_into("<H", data, 0x802, tra.MAGIC_U16)
    data[0x30:0x38] = b"&&&&&&&&"
    data[0x10:0x10 + len(area)] = area.encode("ascii")
    data[0x9C8] = (0x04 if magnums else 0) | (0x08 if uzis else 0)
    data[0x9CA] = 0x00 if shotgun else 0xFF
    data[0x9D8] = marker
    return bytes(data)


def profile_bytes(full=False, manor=False):
    data = bytearray(max(tra.PROFILE_MIN_SIZE, 0x360))
    struct.pack_into("<H", data, 0x02, tra.MAGIC_U16)
    data[0x34C:0x354] = b"&&&&&&&&"
    struct.pack_into("<I", data, 0x20, 2)
    if manor or full:
        data[tra.PROFILE_LEVEL_TABLE_OFFSET + 3] = 1
    if full:
        data[0] = 0x40
        data[0x347] = 1
        for i in range(len(tra.PROFILE_LEVEL_NAMES)):
            off = tra.PROFILE_LEVEL_TABLE_OFFSET + i * tra.PROFILE_LEVEL_STRIDE
            struct.pack_into("<BBBBI", data, off, 0, 50, 5, 1, 100)
    return bytes(data)


class Harness:
    def __init__(self, root: Path, monkeypatch):
        self.root = root
        self.monkeypatch = monkeypatch
        self.saves = root / "saves"
        self.saves.mkdir(exist_ok=True)
        self.live = root / "live.json"
        self.announced = []
        self.logs = []
        monkeypatch.setattr(w, "log", lambda msg: self.logs.append(str(msg)))

    def start(self, appid=8000, adapter=None):
        if adapter is None:
            adapter = tra.TombRaiderAnniversaryAdapter(bridge_path=self.live)
        adapter.list_save_files = lambda extra=None: sorted(p for p in self.saves.iterdir() if p.is_file())
        self.appid = appid
        self.adapter = adapter
        watcher = w.MultiGameWatcher.__new__(w.MultiGameWatcher)
        watcher.cfg = {}
        watcher.args = SimpleNamespace(no_sync=True, dry_run=False)
        watcher.adapters = {appid: adapter}
        watcher.save_state = {}
        watcher.active_process = (appid, 4242, "game.exe")
        watcher.unlocked_slugs = {appid: set()}

        def announce(aid, slug, reason, sync=True):
            if slug not in watcher.unlocked_slugs[aid]:
                watcher.unlocked_slugs[aid].add(slug)
                self.announced.append(slug)

        watcher.announce = announce
        self.w = watcher
        return self

    def poll(self):
        self.w.poll_saves()
        if self.appid == 8000:
            self.w.poll_anniversary_live()
        elif self.appid in (21090, 21110, 21120):
            w.MultiGameWatcher.poll_fear_live_bridges(self.w)
        else:
            self.w.poll_telemetry()
        assert not [m for m in self.logs if "skipped" in m.lower() or "failed" in m.lower()], self.logs
        return list(self.announced)

    def put(self, name, data):
        path = self.saves / name
        path.write_bytes(data)
        return path

    def frame(self, shotgun=False, magnums=False, uzis=False, area="pu15", region=1, level=3,
              profile=None, unlocked=(), counts=None, session=1, weapons=True, **diag):
        diagnostics = {
            "region": region, "level": level, "area": area, "player_area": area,
            "dead": False, "super_action": False, "observed_deaths": 0,
            "observed_super_actions": 0, "restoring": False, "time_trial": False,
        }
        diagnostics.update(diag)
        doc = {
            "appid": 8000, "bridge": "tra_winmm_bridge", "version": 1,
            "pid": 4242, "session": session, "updated_at_ms": 1798380000000,
            "status": "active",
            "hooks": {"profile": True, "weapons": True, "diagnostics": True, "challenges": True},
            "unlocked": list(unlocked),
            "profile_hex": None if profile is None else profile[:0x34C].hex(),
            "weapons": {"has_shotgun": shotgun, "has_magnums": magnums, "has_uzis": uzis} if weapons else None,
            "diagnostics": diagnostics,
        }
        if counts is not None:
            doc["challenge_counts"] = counts
        self.live.write_text(json.dumps(doc), encoding="utf-8")
        return self.poll()


@pytest.fixture
def h(tmp_path, monkeypatch):
    return Harness(tmp_path, monkeypatch)


def test_startup_with_completed_saves_unlocks_nothing(h):
    full = profile_bytes(full=True)
    parsed = tra.ADAPTER.parse_save(full)
    assert parsed is not None
    assert len(tra.ADAPTER.evaluate_save_unlocks(parsed)) == 13
    h.put("Profile.TRAProfile", full)
    h.put("Complete.TRASave", save_bytes(True, True, True))
    h.start()
    assert h.poll() == []
    assert h.poll() == []
    assert h.frame(True, True, True, profile=full,
                   unlocked=["weapon_master_iii", "iron_raider_peru", "slayer_ii"]) == []
    assert h.poll() == []
    # Restarting the watcher also starts with a fresh baseline.
    h.start()
    assert h.poll() == []


@pytest.mark.parametrize("fresh", [True, False])
@pytest.mark.parametrize("load_mode", ["menu", "other_area", "restore", "latched_restore"])
def test_downloaded_anniversary_save_never_unlocks_on_load(h, fresh, load_mode):
    h.start()
    if not fresh:
        h.put("Clean.TRASave", save_bytes(area="pu1"))
        assert h.frame(area="pu1", level=1) == []

    downloaded = PUBLIC.read_bytes() if PUBLIC.is_file() else save_bytes(True)
    parsed = tra.ADAPTER.parse_save(downloaded)
    assert parsed["has_shotgun"] is True
    path = h.put("Lost Valley 14.TRASave", downloaded)
    assert h.poll() == []

    if fresh:
        assert h.frame(True) == []
    elif load_mode == "menu":
        assert h.frame(area="pu104", level=1, menu=True) == []
        assert h.frame(True) == []
    elif load_mode == "other_area":
        assert h.frame(True, area="pu15", level=3) == []
    elif load_mode == "restore":
        assert h.frame(area="pu1", level=1, restoring=True) == []
        assert h.frame(True, area="pu1", level=1, restoring=True) == []
        assert h.frame(True, area="pu1", level=1) == []
    else:
        # The native bridge saw a restore that began and ended between polls.
        assert h.frame(area="pu1", level=1, load_count=0) == []
        assert h.frame(True, area="pu1", level=1, load_count=2) == []

    assert h.poll() == []
    # The game writing the loaded inventory back to disk must not award it.
    h.put("Clean.TRASave", downloaded + b"\x00")
    assert h.poll() == []
    h.put("Autosave.TRASave", save_bytes(True, marker=3))
    assert h.poll() == []
    assert path.read_bytes() == downloaded


def test_latched_restore_in_same_area(h):
    h.start()
    assert h.frame(load_count=0) == []
    assert h.frame(True, load_count=2) == []
    assert h.frame(True, load_count=2) == []
    # A different weapon picked up afterwards is still immediate.
    assert h.frame(True, uzis=True, load_count=2) == ["weapon_master_ii"]


@pytest.mark.parametrize("field,slug", [
    ("shotgun", "weapon_master_iii"),
    ("magnums", "weapon_master_i"),
    ("uzis", "weapon_master_ii"),
])
def test_weapon_pickup_unlocks_immediately(h, field, slug):
    h.start()
    assert h.frame() == []
    assert h.frame(**{field: True}) == [slug]
    assert h.frame(**{field: True}) == [slug]


def test_live_profile_completion_unlocks_immediately(h):
    h.start()
    assert h.frame(profile=profile_bytes()) == []
    assert h.frame(profile=profile_bytes(manor=True)) == ["croft_manor"]


def test_loaded_profile_is_rebaselined(h):
    h.start()
    assert h.frame(profile=profile_bytes(), load_count=0) == []
    assert h.frame(profile=profile_bytes(full=True), load_count=2) == []
    assert h.frame(profile=profile_bytes(full=True), load_count=2) == []


def test_reearn_after_switching_from_downloaded_to_clean_save(h):
    h.start()
    assert h.frame() == []
    assert h.frame(True, restoring=True) == []
    assert h.frame(True) == []
    assert h.frame(False, restoring=True) == []
    assert h.frame(False) == []
    assert h.frame(True) == ["weapon_master_iii"]


def test_new_game_session_and_missing_player_rebaseline(h):
    h.start()
    assert h.frame() == []
    assert h.frame(weapons=False) == []
    assert h.frame(True) == []
    assert h.frame(True, uzis=True, session=2) == []
    assert h.frame(True, uzis=True, magnums=True, session=2) == ["weapon_master_i"]


@pytest.mark.parametrize("slug", ["iron_raider_peru", "slayer_ii"])
@pytest.mark.parametrize("counted", [False, True])
def test_anniversary_challenge_events_unlock_immediately(h, slug, counted):
    h.start()
    initial = {slug: 0} if counted else None
    if slug == "iron_raider_peru":
        before = dict(area="pu20", region=1, level=4)
        after = dict(area="gr1", region=2, level=5)
    else:
        before = dict(area="gr27", region=2, level=8)
        after = dict(area="eg1", region=3, level=9)
    assert h.frame(counts=initial, **before) == []
    assert h.frame(unlocked=[slug], counts={slug: 1} if counted else None, **after) == [slug]
    assert h.poll() == [slug]


def test_challenge_counter_allows_event_already_in_bridge_history(h):
    h.start()
    history = ["iron_raider_peru"]
    assert h.frame(unlocked=history, counts={"iron_raider_peru": 0}) == []
    assert h.frame(unlocked=history, counts={"iron_raider_peru": 1}) == ["iron_raider_peru"]


def test_save_fallback_transitions_and_imported_files(h):
    clean = h.put("Slot.TRASave", save_bytes())
    h.start()
    assert h.poll() == []
    h.put("Downloaded.TRASave", save_bytes(True))
    assert h.poll() == []

    # A clean slot written during gameplay can earn the weapon.
    clean.write_bytes(save_bytes(magnums=True))
    assert h.poll() == ["weapon_master_i"]

    # Switching the same slot back to clean state re-arms later progression.
    clean.write_bytes(save_bytes(marker=1))
    assert h.poll() == ["weapon_master_i"]
    clean.write_bytes(save_bytes(uzis=True, marker=1))
    assert h.poll() == ["weapon_master_i", "weapon_master_ii"]


def test_save_fallback_rearms_after_clean_save(h):
    slot = h.put("Slot.TRASave", save_bytes())
    h.start()
    assert h.poll() == []
    # Imported downloaded save overwrites the slot with a different known file.
    downloaded = save_bytes(True)
    h.put("Downloaded.TRASave", downloaded)
    assert h.poll() == []
    shutil.copyfile(h.saves / "Downloaded.TRASave", slot)
    assert h.poll() == []
    slot.write_bytes(save_bytes(marker=2))
    assert h.poll() == []
    slot.write_bytes(save_bytes(True, marker=2))
    assert h.poll() == ["weapon_master_iii"]


def test_offline_save_replacement_does_not_unlock(h):
    slot = h.put("Slot.TRASave", save_bytes())
    h.start()
    assert h.poll() == []
    h.w.active_process = (7000, 1111, "trl.exe")
    w._protection(h.w).process_seen = True
    slot.write_bytes(save_bytes(True))
    assert h.poll() == []


def fear_adapter(h, appid):
    state = h.root / f"fear-{appid}.json"
    if appid == 21090:
        return FearAdapter(state_path=state, live_path=h.live, game_dirs=[])
    if appid == 21110:
        return FearExtractionPointAdapter(state_path=state, live_path=h.live, game_dirs=[])
    return FearPerseusMandateAdapter(state_path=state, bridge_state_path=h.live, game_dirs=[])


def fear_doc(appid, earned=False):
    if appid == 21090:
        return {"format": fear_bridge.LIVE_FORMAT, "appid": 21090, "bridge": "fear_winmm_bridge",
                "world": "Aftermath", "unlocked": ["exterminator"] if earned else []}
    if appid == 21110:
        return {"format": fearxp_bridge.LIVE_FORMAT, "appid": 21110,
                "unlocked": ["laser-showoff-ep"] if earned else []}
    return {"bridge": "fearxp2_winmm_bridge", "version": 1, "pid": 4242,
            "nightcrawler_elite_killed": earned}


FEAR_CASES = [(21090, "exterminator"), (21110, "laser-showoff-ep"), (21120, "first-encounter")]


@pytest.mark.parametrize("appid,slug", FEAR_CASES)
def test_fear_live_bridge_events_unlock_immediately(h, appid, slug):
    h.live.write_text(json.dumps(fear_doc(appid)), encoding="utf-8")
    h.start(appid, fear_adapter(h, appid))
    assert h.poll() == []
    h.live.write_text(json.dumps(fear_doc(appid, True)), encoding="utf-8")
    assert h.poll() == [slug]
    assert h.poll() == [slug]


@pytest.mark.parametrize("appid,slug", FEAR_CASES)
def test_fear_existing_bridge_state_is_baseline(h, appid, slug):
    h.live.write_text(json.dumps(fear_doc(appid, True)), encoding="utf-8")
    h.start(appid, fear_adapter(h, appid))
    assert h.poll() == []
    assert h.poll() == []


@pytest.mark.parametrize("appid,slug", FEAR_CASES)
def test_fear_event_survives_process_detection(h, appid, slug):
    h.live.write_text(json.dumps(fear_doc(appid)), encoding="utf-8")
    h.start(appid, fear_adapter(h, appid))
    assert h.poll() == []
    guard = w._protection(h.w)
    guard.update_process(None, (appid, 4242, "game.exe"))
    assert h.poll() == []
    h.live.write_text(json.dumps(fear_doc(appid, True)), encoding="utf-8")
    assert h.poll() == [slug]


def gps(*slugs):
    records = []
    for slug, _storage, flag, _counter, _dlc in fear2.AWARD_DEFINITIONS:
        records.append(struct.pack("<II", flag, 1) + bytes([1 if slug in slugs else 0]))
    return struct.pack("<III", 1, 0, len(records)) + b"".join(records)


def test_fear2_profile_protection(h):
    path = h.put("Profile000.gps", gps("complete-sanctuary"))
    h.start(16450, fear2.Fear2Adapter())
    assert h.poll() == []
    h.put("Profile001.gps", gps("complete-sanctuary", "complete-awakening"))
    assert h.poll() == []
    path.write_bytes(gps("complete-sanctuary", "complete-discovery"))
    assert h.poll() == ["complete-discovery"]


def test_all_registered_live_adapters_install_protection(h):
    from save_protection import HANDLED
    for appid, cls in ADAPTER_CLASSES.items():
        if appid in HANDLED:
            assert callable(getattr(cls, "poll_telemetry", None)) or callable(getattr(cls, "poll_live", None))
        else:
            # Save-only games are covered by the central save scanner.
            assert not callable(getattr(cls, "poll_telemetry", None)), appid
            assert not callable(getattr(cls, "poll_live", None)), appid


def test_standalone_lego_watcher_baselines_saves_and_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy, "log", lambda msg: None)
    path = tmp_path / "SaveGame.dat"
    empty = bytes(legacy.SAVE_BLOCK_SIZE)
    data = bytearray(empty)
    struct.pack_into("<I", data, legacy.SAVE_HOSTAGES, (1 << legacy.HOSTAGE_TOTAL) - 1)
    parsed = legacy.parse_save_block(bytes(data))
    expected = [slug for slug, _ in legacy.save_unlocks(parsed)]
    assert expected and len(expected) < 5

    announced = []
    watcher = legacy.Watcher.__new__(legacy.Watcher)
    watcher.live_adapter = None
    watcher.attached = True
    watcher.save_state = {}
    watcher.unlocked_slugs = set()
    watcher.args = SimpleNamespace(no_sync=True, dry_run=True)
    watcher.last_mem_save_summary = None

    def announce(slug, reason, sync):
        announced.append(slug)
        watcher.unlocked_slugs.add(slug)

    watcher.announce = announce
    monkeypatch.setattr(legacy, "list_save_files", lambda: sorted(tmp_path.glob("*.dat")))
    path.write_bytes(data)
    watcher.inspect_saves()
    assert announced == []

    memory = {"block": bytes(data)}
    watcher.memory = SimpleNamespace(read_save_block=lambda shift: memory["block"])
    watcher.mem_save_missing_logged = False
    watcher.inspect_memory_save(0, False)
    assert announced == []

    path.write_bytes(empty)
    watcher.inspect_saves()
    memory["block"] = empty
    watcher.inspect_memory_save(0, False)
    assert announced == []

    memory["block"] = bytes(data)
    watcher.inspect_memory_save(0, False)
    assert announced == expected

    announced.clear()
    watcher.unlocked_slugs.clear()
    path.write_bytes(data)
    watcher.inspect_saves()
    assert announced == expected
