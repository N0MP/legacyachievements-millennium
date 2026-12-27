"""Tests for Anniversary v0.44.0 live challenges, executed against the C++ bridge core."""
from __future__ import annotations

import json
import shutil
import struct
from pathlib import Path

import pytest

import test_tra_live_bridge as live
from tra_emulation import Machine, Tracker, compile_dll, load_unicorn

tra = live.tra
bridge = live.bridge
PLUGIN = live.PLUGIN
EXTRAS = live.EXTRAS
STORE = Path("/cursor/stores/store-4dc6ceae-aacd-4042-8bf2-bf902d9be616/tr-anniversary-8000")

ORIGINAL = (
    "croft_manor", "weapon_master_iii", "weapon_master_i", "weapon_master_ii",
    "peruvian_tomb_raider", "greek_tomb_raider", "egyptian_tomb_raider", "lost_island_tomb_raider",
    "easy_game", "medium_game", "hard_game",
    "croft_manor_speed_run", "peruvian_speed_run", "greek_speed_run", "egyptian_speed_run", "lost_island_speed_run",
)
NEW = (
    "iron_raider_peru", "iron_raider_greece", "iron_raider_egypt", "iron_raider_lost_island",
    "slayer_ii", "slayer_iii", "slayer_iv", "central_shaft_survivor",
)
REGIONS = {
    1: ("iron_raider_peru", [(1, "pu1"), (2, "pu7"), (3, "pu11"), (4, "pu16")], (2, 5, "cn4")),
    2: ("iron_raider_greece", [(5, "gr1"), (6, "gr31"), (7, "gr18"), (8, "gr18")], (3, 9, "cn9")),
    3: ("iron_raider_egypt", [(9, "eg1"), (10, "eg10"), (11, "eg20")], (4, 12, "cn8")),
    4: ("iron_raider_lost_island", [(12, "lc1"), (13, "lc10"), (14, "lc16")], (4, 16, "cn8")),
}
BOSSES = {
    "slayer_ii": [(2, 8, "gr18"), (2, 8, "gr27"), (2, 8, "gr29"), (2, 8, "gr30"),
                  (2, 8, "gr29"), (3, 9, "cn9")],
    "slayer_iii": [(4, 14, "lc16"), (4, 14, "lc17"), (4, 14, "lc18")],
    "slayer_iv": [(4, 14, "lc19"), (4, 14, "lc20"), (4, 16, "cn8")],
    "central_shaft_survivor": [(4, 13, "lc12"), (4, 13, "lc13"), (4, 13, "lc14")],
}


@pytest.fixture(scope="module")
def compiled(tmp_path_factory):
    compiler = shutil.which("i686-w64-mingw32-g++")
    assert compiler, "MinGW C++ compiler is required"
    unicorn = load_unicorn()
    assert unicorn is not None, "Unicorn is required to execute the bridge core"
    d = tmp_path_factory.mktemp("tra_challenges")
    core = compile_dll(compiler, d, Path(__file__).with_name("test_tra_challenges_emulated.cpp"), "core.dll")
    return compiler, unicorn, d, core


@pytest.fixture
def tracker(compiled):
    _, unicorn, _, core = compiled
    return Tracker(core, unicorn)


def region_run(t, region):
    slug, steps, end = REGIONS[region]
    out = []
    for level, area in steps:
        out += t.step(region, level, area)
    r, l, a = end
    out += t.step(r, l, a, flags=0x55 if region == 4 else 4)
    return out


def boss_step(t, item, **kw):
    r, l, a = item
    if r == 4 and l == 16:
        kw.setdefault("flags", 0x55)
    return t.step(r, l, a, **kw)


def boss_run(t, slug):
    out = []
    for item in BOSSES[slug]:
        out += boss_step(t, item)
    return out


@pytest.mark.parametrize("region", [1, 2, 3, 4])
def test_iron_raider_unlocks_after_complete_deathless_region(tracker, region):
    slug, steps, end = REGIONS[region]
    for level, area in steps:
        assert tracker.step(region, level, area) == []
        assert tracker.last["iron"]
    r, l, a = end
    assert tracker.step(r, l, a, flags=0x55 if region == 4 else 4) == [slug]
    assert tracker.step(r, l, a, flags=0x55 if region == 4 else 4) == []


@pytest.mark.parametrize("region,area", [(2, "cn4"), (3, "cn9"), (4, "cn8")])
def test_iron_raider_accepts_regional_connecting_start(tracker, region, area):
    slug, steps, end = REGIONS[region]
    tracker.step(region, steps[0][0], area)
    out = []
    for level, a in steps:
        out += tracker.step(region, level, a)
    out += tracker.step(*end, flags=0x55 if region == 4 else 4)
    assert out == [slug]


@pytest.mark.parametrize("region", [1, 2, 3, 4])
def test_death_invalidates_each_iron_raider_even_after_restore(tracker, region):
    slug, steps, end = REGIONS[region]
    tracker.step(region, *steps[0])
    level, area = steps[1]
    tracker.step(region, level, area)
    assert tracker.step(region, level, area, dead=True) == []
    assert tracker.last["dead"] and not tracker.last["iron"]
    tracker.step(region, level, area, restoring=True)
    out = []
    for l, a in steps[1:]:
        out += tracker.step(region, l, a)
    out += tracker.step(*end, flags=0x55 if region == 4 else 4)
    assert slug not in out
    # Starting again from the beginning allows a new, successful attempt.
    tracker.reset()
    assert region_run(tracker, region) == [slug]


@pytest.mark.parametrize("region", [1, 2, 3, 4])
def test_loading_mid_region_or_skipping_level_does_not_award_iron(tracker, region):
    slug, steps, end = REGIONS[region]
    out = []
    for level, area in steps[1:]:
        out += tracker.step(region, level, area)
    out += tracker.step(*end, flags=0x55 if region == 4 else 4)
    assert slug not in out

    tracker.reset()
    tracker.step(region, *steps[0])
    tracker.step(region, *steps[2])
    out = []
    for level, area in steps[3:]:
        out += tracker.step(region, level, area)
    out += tracker.step(*end, flags=0x55 if region == 4 else 4)
    assert slug not in out


@pytest.mark.parametrize("slug", list(BOSSES))
def test_boss_and_central_shaft_unlock_on_verified_exit(tracker, slug):
    steps = BOSSES[slug]
    for item in steps[:-1]:
        assert boss_step(tracker, item) == []
    assert boss_step(tracker, steps[-1]) == [slug]
    assert boss_step(tracker, steps[-1]) == []


@pytest.mark.parametrize("slug", list(BOSSES))
@pytest.mark.parametrize("restore", [True, False])
def test_boss_and_shaft_death_prevents_unlock(tracker, slug, restore):
    steps = BOSSES[slug]
    fight = 2 if slug == "slayer_ii" else 1
    for item in steps[:fight + 1]:
        boss_step(tracker, item)
    assert boss_step(tracker, steps[fight], dead=True) == []
    if restore:
        boss_step(tracker, steps[fight], restoring=True)
    out = []
    for item in steps[fight:]:
        out += boss_step(tracker, item)
    assert slug not in out


@pytest.mark.parametrize("slug", list(BOSSES))
def test_loading_inside_boss_or_shaft_does_not_award(tracker, slug):
    steps = BOSSES[slug]
    fight = 2 if slug == "slayer_ii" else 1
    out = []
    for item in steps[fight:]:
        out += boss_step(tracker, item)
    assert slug not in out


@pytest.mark.parametrize("slug", list(BOSSES))
@pytest.mark.parametrize("interruption", ["restore", "menu", "menu_area", "time_trial"])
def test_interruptions_cancel_active_challenges(tracker, slug, interruption):
    steps = BOSSES[slug]
    fight = 2 if slug == "slayer_ii" else 1
    for item in steps[:fight + 1]:
        boss_step(tracker, item)
    r, l, a = steps[fight]
    if interruption == "restore":
        tracker.step(r, l, a, restoring=True)
    elif interruption == "menu":
        tracker.step(r, l, a, main=6)
    elif interruption == "menu_area":
        tracker.step(r, l, a, global_area="Pu104")
    else:
        tracker.step(r, l, a, time_trial=True)
    out = []
    for item in steps[fight:]:
        out += boss_step(tracker, item)
    assert slug not in out


@pytest.mark.parametrize("interruption", ["restore", "menu", "time_trial"])
def test_interruptions_cancel_regional_run(tracker, interruption):
    tracker.step(1, 1, "pu1")
    tracker.step(1, 2, "pu7")
    kw = {"restore": {"restoring": True}, "menu": {"main": 6},
          "time_trial": {"time_trial": True}}[interruption]
    tracker.step(1, 2, "pu7", **kw)
    out = []
    for level, area in REGIONS[1][1][1:]:
        out += tracker.step(1, level, area)
    out += tracker.step(2, 5, "gr1")
    assert "iron_raider_peru" not in out


@pytest.mark.parametrize("slug,wrong", [
    ("slayer_iii", (4, 14, "lc6")),
    ("central_shaft_survivor", (4, 13, "lc12")),
    ("slayer_iv", (4, 14, "lc6")),
])
def test_wrong_area_exit_does_not_complete_challenge(tracker, slug, wrong):
    steps = BOSSES[slug]
    boss_step(tracker, steps[0])
    boss_step(tracker, steps[1])
    assert boss_step(tracker, wrong) == []
    assert slug not in boss_step(tracker, steps[-1])


def test_shaft_can_restart_after_returning_to_entrance(tracker):
    tracker.step(4, 13, "lc12")
    tracker.step(4, 13, "lc13")
    assert tracker.step(4, 13, "lc12") == []
    assert tracker.step(4, 13, "lc13") == []
    assert tracker.step(4, 13, "lc14") == ["central_shaft_survivor"]


def test_final_conflict_level_change_into_torso_arena(tracker):
    tracker.step(4, 13, "lc16")
    assert tracker.step(4, 14, "lc17") == []
    assert tracker.step(4, 14, "lc18") == ["slayer_iii"]


def test_streaming_gaps_and_preloaded_global_area(tracker):
    tracker.step(4, 13, "lc12")
    # A preloaded global area is not Lara's actual location.
    assert tracker.step(4, 13, "lc12", global_area="lc13") == []
    assert tracker.step(4, 13, "", player=False, global_area="lc14") == []
    assert tracker.step(4, 13, "lc13") == []
    assert tracker.step(4, 13, "", player=False) == []
    assert tracker.step(4, 13, "lc14") == ["central_shaft_survivor"]


@pytest.mark.parametrize("intermediate", [(2, 4, "cn3"), (2, -1, ""), (1, -1, ""), (1, 5, "cn3")])
def test_split_region_transition_preserves_completion(tracker, intermediate):
    for level, area in REGIONS[1][1]:
        tracker.step(1, level, area)
    assert tracker.step(*intermediate) == []
    assert tracker.step(2, 5, "gr1") == ["iron_raider_peru"]
    assert tracker.last["iron"]


def test_delayed_area_at_next_region_starts_next_iron_run(tracker):
    for level, area in REGIONS[1][1]:
        tracker.step(1, level, area)
    assert tracker.step(2, 5, "", player=False) == ["iron_raider_peru"]
    tracker.step(2, 5, "gr1")
    assert tracker.last["iron"]


def test_full_campaign_unlocks_all_new_challenges_once(tracker):
    out = []
    out += region_run(tracker, 1)
    for level, area in [(5, "gr1"), (6, "gr31"), (7, "gr18"), (8, "gr18"),
                        (8, "gr27"), (8, "gr29"), (8, "gr30"), (8, "gr32")]:
        out += tracker.step(2, level, area)
    out += tracker.step(3, 9, "cn9")
    for level, area in [(9, "eg1"), (10, "eg10"), (11, "eg20")]:
        out += tracker.step(3, level, area)
    out += tracker.step(4, 12, "cn8")
    for level, area in [(12, "lc1"), (13, "lc10"), (13, "lc12"), (13, "lc13"),
                        (13, "lc14"), (13, "lc16"), (14, "lc16"), (14, "lc17"),
                        (14, "lc18"), (14, "lc6"), (14, "lc19"), (14, "lc20")]:
        out += tracker.step(4, level, area)
    out += tracker.step(4, 16, "cn8", flags=0x55)
    assert sorted(out) == sorted(NEW)
    assert tracker.step(4, 16, "cn8", flags=0x55) == []


def test_existing_completed_save_does_not_award_final_challenges(tracker):
    assert tracker.step(4, 14, "lc19", flags=0x55) == []
    assert tracker.step(4, 14, "lc20", flags=0x55) == []
    assert tracker.step(4, 16, "cn8", flags=0x55) == []


def test_death_on_completion_sample_takes_priority(tracker):
    tracker.step(4, 14, "lc19")
    tracker.step(4, 14, "lc20")
    assert tracker.step(4, 16, "cn8", flags=0x55, dead=True) == []


@pytest.mark.parametrize("bad", [
    {"valid": False}, {"sentinel": False}, {"root_matches": False},
])
def test_invalid_memory_is_not_used_for_challenges(tracker, bad):
    assert tracker.step(4, 13, "lc12", **bad) == []
    assert not tracker.last["valid"]
    assert tracker.step(4, 13, "lc13", **bad) == []
    assert tracker.step(4, 13, "lc14", **bad) == []


def test_disabled_challenge_signatures_prevent_new_unlocks(tracker):
    out = []
    for item in BOSSES["central_shaft_survivor"]:
        out += boss_step(tracker, item, enabled=False)
    assert out == []


def test_unknown_death_state_defers_completion_and_long_gap_cancels(tracker):
    tracker.step(4, 13, "lc12")
    tracker.step(4, 13, "lc13")
    assert tracker.step(4, 13, "lc14", death_valid=False) == []
    assert tracker.step(4, 13, "lc14") == ["central_shaft_survivor"]

    tracker.reset()
    tracker.step(4, 13, "lc12")
    tracker.step(4, 13, "lc13")
    for _ in range(250):
        tracker.step(4, 13, "lc13", death_valid=False)
    assert tracker.step(4, 13, "lc14") == []


def test_trex_and_super_actions_do_not_trigger_unverified_achievements(tracker):
    out = []
    for area in ["pu94", "pu15", "pu95", "pu15", "pu94"]:
        out += tracker.step(1, 3, area)
    assert out == []
    assert not any(s.startswith("good_show") or s == "slayer_i" for s in tra.CATALOG)


def test_public_save_sequence_matches_tracker_boundaries(tracker):
    rows_path = Path("/workspace/tr-research/anniversary/live_diag/public/rows.json")
    assert rows_path.is_file()
    rows = json.loads(rows_path.read_text())
    # Replay the first collection's checkpoints in their natural order.
    by_name = {Path(r["name"]).stem: r for r in rows}
    selected = ["Great Pyramid 2", "Great Pyramid 3", "Great Pyramid 9",
                "Great Pyramid completed", "Final Conflict 2", "Final Conflict 4",
                "Final Conflict 10", "Final Conflict 11", "Final Conflict completed"]
    out = []
    for name in selected:
        r = by_name[name]
        out += tracker.step(r["region"], r["level"], r["area"], flags=r["flags"])
    assert out == ["central_shaft_survivor", "slayer_iii", "slayer_iv"]


def test_challenge_signatures_match_unpacked_game(compiled):
    _, unicorn, _, core = compiled
    m = Machine(core, unicorn)
    image = Path("/workspace/tr-research/anniversary/live/unpacked-image.bin").read_bytes()
    m.uc.mem_map(0x50000000, 0x860000)
    m.uc.mem_write(0x50000000, image[:0x860000])
    m.call("tra_test_verify")
    ok, total = struct.unpack("<II", m.uc.mem_read(m.pe.exports["tra_test_output"], 8))
    sigs = json.loads((EXTRAS / "tra_signatures.json").read_text())
    assert ok == total == len(sigs) == 28
    for s in sigs:
        b = bytes.fromhex(s["bytes"])
        assert image[0x1000:0x1000 + 0x85A000].count(b) == 1, s["name"]
        assert image[s["rva"]:s["rva"] + len(b)] == b


# ----- catalog, persistence, and live-state parsing -----

def test_catalog_points_original_slugs_and_both_manifests():
    cat = tra.CATALOG
    assert tuple(cat) == ORIGINAL + NEW == bridge.SLUGS
    assert len(cat) == 24
    assert sum(a["points"] for a in cat.values()) == 1000
    store = json.loads((STORE / "manifest.json").read_text())
    data = json.loads((PLUGIN / "data/8000.json").read_text())
    assert store["achievement_count"] == 24 and store["total_points"] == 1000
    assert [a["slug"] for a in store["achievements"]] == list(cat)
    assert [a["slug"] for a in data["achievements"]] == list(cat)
    for a, b in zip(store["achievements"], data["achievements"]):
        c = cat[a["slug"]]
        assert type(c["points"]) is int and c["points"] > 0 and c["points"] % 5 == 0
        for k in ("title", "description", "points", "hidden", "trigger_rule"):
            assert a[k] == b[k] == c[k]
        assert a["category"].lower() == b["category"].lower() == c["category"]
        rule = json.loads(json.dumps(c["trigger_rule"]))
        assert isinstance(rule, dict) and rule["type"]
        for sp, dp in ((a["icon"], b["icon"]), (a["locked_icon"], b["lockedIcon"])):
            raw = (STORE / sp).read_bytes()
            assert raw == (PLUGIN / "data" / dp).read_bytes()
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            assert struct.unpack(">II", raw[16:24]) == (256, 256)


def test_new_icons_are_color_and_locked_icons_are_grayscale():
    from PIL import Image, ImageChops
    for slug in NEW:
        with Image.open(STORE / "icons" / f"{slug}.png") as im:
            color = im.convert("RGB")
        with Image.open(STORE / "icons/locked" / f"{slug}.png") as im:
            locked = im.convert("RGB")
        r, g, b = locked.split()
        assert ImageChops.difference(r, g).getbbox() is None
        assert ImageChops.difference(g, b).getbbox() is None
        r, g, b = color.split()
        assert (ImageChops.difference(r, g).getbbox() is not None or
                ImageChops.difference(g, b).getbbox() is not None)


@pytest.mark.parametrize("slug", NEW)
def test_each_new_challenge_is_published_once_by_watcher(tmp_path, slug):
    doc = live.bridge_doc(unlocked=[slug], hooks={
        "profile": True, "weapons": True, "diagnostics": True, "challenges": True})
    doc["diagnostics"].update(level=13, player_area="lc14", restoring=False, time_trial=False)
    live.write_doc(tmp_path / "tra_live_state.json", doc)
    a = live.adapter(tmp_path)
    assert [s for s, _ in a.poll_telemetry()] == [slug]
    assert a.poll_telemetry() == []


def test_upgrade_preserves_existing_unlocks_and_accepts_old_bridge(tmp_path):
    p = tmp_path / "tra_live_state.json"
    a = live.adapter(tmp_path)
    live.write_doc(p, live.bridge_doc(unlocked=list(ORIGINAL)))
    assert {s for s, _ in a.poll_telemetry()} == set(ORIGINAL)
    live.write_doc(p, live.bridge_doc(unlocked=list(ORIGINAL + NEW)))
    assert {s for s, _ in a.poll_telemetry()} == set(NEW)


@pytest.mark.parametrize("key,value", [
    ("level", "13"), ("level", True), ("player_area", None), ("player_area", 4),
    ("restoring", 1), ("time_trial", "false"),
])
def test_invalid_challenge_diagnostics_rejected(tmp_path, key, value):
    doc = live.bridge_doc()
    doc["diagnostics"][key] = value
    p = tmp_path / "tra_live_state.json"
    live.write_doc(p, doc)
    assert bridge.read_live_state_doc(p) is None


def test_invalid_challenge_hook_rejected(tmp_path):
    doc = live.bridge_doc()
    doc["hooks"]["challenges"] = "yes"
    p = tmp_path / "tra_live_state.json"
    live.write_doc(p, doc)
    assert bridge.read_live_state_doc(p) is None


def test_watcher_retries_transient_permission_error(tmp_path, monkeypatch):
    p = tmp_path / "tra_live_state.json"
    live.write_doc(p, live.bridge_doc(unlocked=["slayer_ii"]))
    original = Path.open
    calls = []
    sleeps = []

    def flaky(self, *args, **kwargs):
        if self == p:
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError("sharing violation")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", flaky)
    monkeypatch.setattr(bridge.time, "sleep", sleeps.append)
    assert bridge.read_live_state_doc(p)["unlocked"] == ["slayer_ii"]
    assert len(calls) == 3 and sleeps == [0.002, 0.002]

    def blocked(self, *args, **kwargs):
        if self == p:
            raise PermissionError("sharing violation")
        return original(self, *args, **kwargs)

    sleeps.clear()
    monkeypatch.setattr(Path, "open", blocked)
    assert bridge.read_live_state_doc(p) is None
    assert sleeps == [0.002] * 4


def test_saves_never_infer_new_no_death_challenges():
    for p in (live.FINAL_PROFILE, live.FINAL_SAVE):
        parsed = tra.ADAPTER.parse_save(p.read_bytes())
        assert parsed is not None
        assert not (set(NEW) & {s for s, _ in tra.ADAPTER.evaluate_save_unlocks(parsed)})


# ----- execute the actual AtomicWrite function with simulated Windows APIs -----

@pytest.fixture(scope="module")
def writer_dll(compiled):
    compiler, unicorn, d, _ = compiled
    source = (EXTRAS / "tra_winmm_bridge.cpp").read_text()
    start = source.index("static bool AtomicWrite(")
    end = source.index("struct Diagnostics", start)
    function = source[start:end]
    harness = r"""
#include <windows.h>
#include <string>
#include <cstdint>

static std::wstring g_dir = L"C:\\LegacyAchievements";
extern "C" {
__declspec(dllexport) uint32_t writer_control[32];
}
// control: 0 move failures, 1 move calls, 2 sleep calls, 3 sleep total,
// 4 sharing flags, 5 create calls, 6 deletes, 7 closes, 8 write failure,
// 9 create failures, 10 result, 11 move flags, 12 create error.
static HANDLE WINAPI FakeCreate(LPCWSTR, DWORD, DWORD share, LPSECURITY_ATTRIBUTES,
                                DWORD, DWORD, HANDLE) {
    writer_control[4] = share;
    ++writer_control[5];
    if (writer_control[9]) { --writer_control[9]; return INVALID_HANDLE_VALUE; }
    return reinterpret_cast<HANDLE>(1);
}
static BOOL WINAPI FakeWrite(HANDLE, LPCVOID, DWORD n, LPDWORD written, LPOVERLAPPED) {
    *written = writer_control[8] ? 0 : n;
    return writer_control[8] ? FALSE : TRUE;
}
static BOOL WINAPI FakeClose(HANDLE) { ++writer_control[7]; return TRUE; }
static BOOL WINAPI FakeMove(LPCWSTR, LPCWSTR, DWORD flags) {
    ++writer_control[1];
    writer_control[11] = flags;
    if (writer_control[0]) { --writer_control[0]; return FALSE; }
    return TRUE;
}
static BOOL WINAPI FakeDelete(LPCWSTR) { ++writer_control[6]; return TRUE; }
static void WINAPI FakeSleep(DWORD ms) { ++writer_control[2]; writer_control[3] += ms; }
static DWORD WINAPI FakePid() { return 1234; }
static DWORD WINAPI FakeError() { return writer_control[12]; }

#define CreateFileW FakeCreate
#define WriteFile FakeWrite
#define CloseHandle FakeClose
#define MoveFileExW FakeMove
#define DeleteFileW FakeDelete
#define Sleep FakeSleep
#define GetCurrentProcessId FakePid
#define GetLastError FakeError
""" + function + r"""
extern "C" __declspec(dllexport) void writer_run() {
    writer_control[10] = AtomicWrite(L"tra_live_state.json", std::string("{}")) ? 1 : 0;
}
"""
    p = d / "writer.cpp"
    p.write_text(harness)
    return compile_dll(compiler, d, p, "writer.dll"), unicorn


def writer_machine(writer_dll):
    path, unicorn = writer_dll
    m = Machine(path, unicorn)

    def wcslen():
        ptr = m.arg(0)
        n = 0
        while bytes(m.uc.mem_read(ptr + 2*n, 2)) != b"\0\0":
            n += 1
        return n, 1, False

    heap = [0x44000000]
    m.uc.mem_map(heap[0], 0x100000)

    def malloc():
        size = (m.arg(0) + 15) & ~15
        ptr = heap[0]
        heap[0] += max(size, 16)
        assert heap[0] <= 0x44100000
        return ptr, 1, False

    m.handlers["wcslen"] = wcslen
    def copy():
        dst, src, n = m.arg(0), m.arg(1), m.arg(2)
        if n:
            m.uc.mem_write(dst, bytes(m.uc.mem_read(src, n)))
        return dst, 3, False

    def fill():
        dst, value, n = m.arg(0), m.arg(1), m.arg(2)
        if n:
            m.uc.mem_write(dst, bytes([value & 255]) * n)
        return dst, 3, False

    def wmemcpy():
        dst, src, n = m.arg(0), m.arg(1), m.arg(2)
        if n:
            m.uc.mem_write(dst, bytes(m.uc.mem_read(src, 2*n)))
        return dst, 3, False

    m.handlers.update(memcpy=copy, memmove=copy, memset=fill, wmemcpy=wmemcpy, wmemmove=wmemcpy)
    m.handlers["malloc"] = malloc
    m.handlers["free"] = lambda: (0, 1, False)
    return m


@pytest.mark.parametrize("failures,expected_ok,calls,sleeps", [
    (0, True, 1, 0),
    (1, True, 2, 1),
    (4, True, 5, 4),
    (5, False, 5, 4),
    (20, False, 5, 4),
])
def test_movefileex_retries_and_sharing(writer_dll, failures, expected_ok, calls, sleeps):
    m = writer_machine(writer_dll)
    addr = m.pe.exports["writer_control"]
    control = [0] * 32
    control[0] = failures
    m.uc.mem_write(addr, struct.pack("<32I", *control))
    m.call("writer_run")
    c = struct.unpack("<32I", m.uc.mem_read(addr, 128))
    assert bool(c[10]) is expected_ok
    assert c[1] == calls
    assert c[2] == sleeps and c[3] == sleeps * 2
    assert c[4] == 0x1 | 0x2 | 0x4
    assert c[6] == (0 if expected_ok else 1)
    assert c[7] == 1
    assert c[11] == 0x1 | 0x8  # MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH


@pytest.mark.parametrize("write_failure,create_failures,error,expected_ok,creates", [
    (1, 0, 0, False, 1),
    (0, 2, 32, True, 3),
    (0, 9, 32, False, 5),
    (0, 1, 3, False, 1),
])
def test_atomic_write_handles_write_and_create_failures(
        writer_dll, write_failure, create_failures, error, expected_ok, creates):
    m = writer_machine(writer_dll)
    addr = m.pe.exports["writer_control"]
    control = [0] * 32
    control[8], control[9], control[12] = write_failure, create_failures, error
    m.uc.mem_write(addr, struct.pack("<32I", *control))
    m.call("writer_run")
    c = struct.unpack("<32I", m.uc.mem_read(addr, 128))
    assert bool(c[10]) is expected_ok
    assert c[5] == creates
    if write_failure:
        assert c[1] == 0 and c[6] == 1


def test_dll_exports_exactly_match_definition():
    import re
    from tra_emulation import PEImage
    definition = (EXTRAS / "tra_winmm_bridge.def").read_text()
    body = definition.split("EXPORTS", 1)[1]
    expected = set()
    for line in body.splitlines():
        line = line.split(";", 1)[0].strip()
        if line:
            expected.add(re.split(r"[\s=]", line)[0])
    actual = set(PEImage(EXTRAS / "tra_winmm_bridge.dll").exports)
    assert len(expected) == 190
    assert actual == expected
