"""Live bridge, installer, deduplication, and save-fallback tests for Tomb Raider: Anniversary (8000)."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

import os
import sys

import test_tomb_raider_anniversary_8000 as base_tests

sys.dont_write_bytecode = True
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from games import tra_bridge as bridge

tra = base_tests.tra_mod
SAVES_ROOT = base_tests.SAVES_ROOT
HERE = Path(__file__).resolve().parent
EXTRAS = HERE.parent / "extras"
EXE = Path("/workspace/tr-research/binaries/Anniversary/tra.exe")
STORE = PLUGIN / "data"

PROFILES = sorted(SAVES_ROOT.rglob("*.TRAProfile"))
TIME_TRIALS = SAVES_ROOT / "time_trials" / "Profile.TRAProfile"
FINAL_PROFILE = SAVES_ROOT / "level_profiles" / "14 Final Conflict (game complete)" / "Profile.TRAProfile"
FINAL_SAVE = SAVES_ROOT / "14_final" / "Final Conflict completed.TRASave"
UZI_SAVE = SAVES_ROOT / "11_sanctuary" / "Sanctuary 11.TRASave"


def slugs_of(path: Path) -> set[str]:
    parsed = tra.ADAPTER.parse_save(path.read_bytes())
    assert parsed is not None
    return {s for s, _ in tra.ADAPTER.evaluate_save_unlocks(parsed)}


def bridge_doc(unlocked=(), profile: bytes | None = None, weapons=None, status="active", hooks=None):
    return {
        "appid": 8000,
        "bridge": "tra_winmm_bridge",
        "version": 1,
        "pid": 4242,
        "session": 133000000000000000,
        "updated_at_ms": 1798380000000,
        "status": status,
        "hooks": hooks or {"profile": True, "weapons": True, "diagnostics": True},
        "unlocked": list(unlocked),
        "profile_hex": None if profile is None else profile[:0x34C].hex(),
        "weapons": weapons,
        "diagnostics": {"region": 3, "area": "LEVEL3A", "dead": False, "super_action": False,
                        "observed_deaths": 0, "observed_super_actions": 0},
    }


def write_doc(path: Path, doc) -> None:
    path.write_text(json.dumps(doc) + "\n", encoding="utf-8")


def adapter(tmp_path: Path, saves: Path | None = None):
    saves = saves or (tmp_path / "no_saves")
    saves.mkdir(exist_ok=True)
    return tra.TombRaiderAnniversaryAdapter(bridge_path=tmp_path / "tra_live_state.json",
                                            extra_save_dirs=[str(saves)])


# ----- catalog / manifest -----

def test_catalog_trigger_rules_points_and_manifest_match():
    manifest = json.loads((STORE / "8000.json").read_text())
    cat = tra.CATALOG
    assert manifest["appid"] == 8000
    assert len(cat) == 24 == len(manifest["achievements"])
    assert sum(a["points"] for a in cat.values()) == 1000 == sum(a["points"] for a in manifest["achievements"])
    assert tuple(cat) == bridge.SLUGS
    by_slug = {a["slug"]: a for a in manifest["achievements"]}
    assert set(by_slug) == set(cat)
    for slug, meta in cat.items():
        assert meta["points"] % 5 == 0
        rule = meta["trigger_rule"]
        assert isinstance(rule, dict) and isinstance(rule.get("type"), str)
        json.loads(json.dumps(rule))
        m = by_slug[slug]
        assert m["trigger_rule"] == rule
        assert m["points"] == meta["points"]
        assert m["title"] == meta["title"]
        assert m["description"] == meta["description"]
        assert m["icon"] == f"icons/8000/{slug}.png"
        assert m["lockedIcon"] == f"icons/8000/locked/{slug}.png"
        for key in ("icon", "lockedIcon"):
            raw = (STORE / m[key]).read_bytes()
            assert raw[:8] == b"\x89PNG\r\n\x1a\n", m[key]
            assert struct.unpack(">II", raw[16:24]) == (256, 256)
    icons = list((STORE / "icons" / "8000").glob("*.png")) + list((STORE / "icons" / "8000" / "locked").glob("*.png"))
    assert len(icons) == 48


def test_bridge_slug_table_matches_catalog():
    core = (EXTRAS / "tra_live_core.h").read_text()
    body = re.search(r"kSlugs\[\]\s*=\s*\{(.*?)\};", core, re.S).group(1)
    assert tuple(re.findall(r'"([^"]+)"', body)) == tuple(tra.CATALOG)


# ----- live-state parsing -----

def test_live_state_path_uses_localappdata(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert bridge.live_state_path() == tmp_path / "LegacyAchievements" / "tra_live_state.json"


@pytest.mark.parametrize("profile", PROFILES, ids=lambda p: p.parent.name)
def test_live_profile_hex_matches_saved_profile(tmp_path, profile):
    p = tmp_path / "tra_live_state.json"
    write_doc(p, bridge_doc(profile=profile.read_bytes()))
    doc = bridge.read_live_state_doc(p)
    assert doc is not None
    a = adapter(tmp_path)
    assert a.evaluate_live_unlocks(doc) == slugs_of(profile)


def test_live_weapons_unlock_weapon_masters(tmp_path):
    p = tmp_path / "tra_live_state.json"
    a = adapter(tmp_path)
    write_doc(p, bridge_doc(weapons={"has_magnums": False, "has_uzis": False, "has_shotgun": True}))
    assert {s for s, _ in a.poll_telemetry()} == {"weapon_master_iii"}
    write_doc(p, bridge_doc(weapons={"has_magnums": True, "has_uzis": False, "has_shotgun": True}))
    assert {s for s, _ in a.poll_telemetry()} == {"weapon_master_i"}
    write_doc(p, bridge_doc(weapons={"has_magnums": True, "has_uzis": True, "has_shotgun": True}))
    got = a.poll_telemetry()
    assert {s for s, _ in got} == {"weapon_master_ii"}
    assert all("[live]" in reason for _, reason in got)


def test_live_unlocked_list_is_honoured_and_unknown_slugs_ignored(tmp_path):
    p = tmp_path / "tra_live_state.json"
    write_doc(p, bridge_doc(unlocked=["greek_speed_run", "not_an_achievement"], status="disabled",
                            hooks={"profile": False, "weapons": False, "diagnostics": False}))
    a = adapter(tmp_path)
    assert [s for s, _ in a.poll_telemetry()] == ["greek_speed_run"]


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(appid=8140),
    lambda d: d.update(bridge="tru_winmm_bridge"),
    lambda d: d.update(version=2),
    lambda d: d.update(status="running"),
    lambda d: d.update(pid=0),
    lambda d: d.update(unlocked="croft_manor"),
    lambda d: d.update(unlocked=[1]),
    lambda d: d.update(profile_hex="abc"),
    lambda d: d.update(profile_hex="zz" * 0x34C),
    lambda d: d.update(weapons={"has_magnums": 1, "has_uzis": False, "has_shotgun": False}),
    lambda d: d.update(weapons=[]),
    lambda d: d.update(hooks={"profile": True}),
    lambda d: d.pop("diagnostics"),
    lambda d: d["diagnostics"].update(observed_deaths=-1),
    lambda d: d.update(updated_at_ms="now"),
])
def test_invalid_live_documents_rejected(tmp_path, mutate):
    doc = bridge_doc(unlocked=["croft_manor"])
    mutate(doc)
    p = tmp_path / "tra_live_state.json"
    write_doc(p, doc)
    assert bridge.read_live_state_doc(p) is None


@pytest.mark.parametrize("content", [b"", b"{", b"\xff\xfe", b"[]", b"null"])
def test_corrupt_live_files_rejected(tmp_path, content):
    p = tmp_path / "tra_live_state.json"
    p.write_bytes(content)
    assert bridge.read_live_state_doc(p) is None
    assert bridge.read_live_state_doc(tmp_path / "missing.json") is None


# ----- deduplication -----

def test_live_unlocks_are_deduplicated_across_polls(tmp_path):
    p = tmp_path / "tra_live_state.json"
    a = adapter(tmp_path)
    assert a.poll_telemetry() == []
    write_doc(p, bridge_doc(profile=FINAL_PROFILE.read_bytes()))
    first = [s for s, _ in a.poll_telemetry()]
    assert set(first) == slugs_of(FINAL_PROFILE)
    assert len(first) == len(set(first))
    assert a.poll_telemetry() == []
    write_doc(p, bridge_doc(profile=TIME_TRIALS.read_bytes(),
                            weapons={"has_magnums": True, "has_uzis": True, "has_shotgun": True}))
    second = [s for s, _ in a.poll_telemetry()]
    expected = slugs_of(TIME_TRIALS) | {"weapon_master_i", "weapon_master_ii", "weapon_master_iii"}
    assert set(second) == expected - set(first)
    assert set(second)
    assert a.poll_telemetry() == []


def test_save_evaluation_stays_repeatable_after_live_polls(tmp_path):
    p = tmp_path / "tra_live_state.json"
    write_doc(p, bridge_doc(profile=TIME_TRIALS.read_bytes()))
    a = adapter(tmp_path)
    a.poll_telemetry()
    assert slugs_of(TIME_TRIALS) == {s for s, _ in a.evaluate_save_unlocks(a.parse_save(TIME_TRIALS.read_bytes()))}


# ----- save fallback -----

def _copy_saves(dest: Path, *sources: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for src in sources:
        shutil.copy(src, dest / src.name)
    return dest


def test_missing_live_state_falls_back_to_saves(tmp_path):
    saves = _copy_saves(tmp_path / "saves", FINAL_PROFILE, UZI_SAVE)
    a = adapter(tmp_path, saves)
    got = a.poll_telemetry()
    assert {s for s, _ in got} == slugs_of(FINAL_PROFILE) | slugs_of(UZI_SAVE)
    assert all("[save fallback]" in reason for _, reason in got)
    assert a.live_status == "unavailable"
    assert a.poll_telemetry() == []


def test_corrupt_live_state_falls_back_to_saves(tmp_path):
    (tmp_path / "tra_live_state.json").write_bytes(b"{not json")
    saves = _copy_saves(tmp_path / "saves", FINAL_SAVE)
    a = adapter(tmp_path, saves)
    assert {s for s, _ in a.poll_telemetry()} == {"weapon_master_iii", "weapon_master_i", "weapon_master_ii"}


def test_disabled_bridge_falls_back_to_saves_without_duplicates(tmp_path):
    write_doc(tmp_path / "tra_live_state.json", bridge_doc(
        unlocked=["croft_manor"], status="disabled",
        hooks={"profile": False, "weapons": False, "diagnostics": False}))
    saves = _copy_saves(tmp_path / "saves", FINAL_PROFILE)
    a = adapter(tmp_path, saves)
    got = a.poll_telemetry()
    names = [s for s, _ in got]
    assert names[0] == "croft_manor" and "[live]" in got[0][1]
    assert len(names) == len(set(names))
    assert set(names) == slugs_of(FINAL_PROFILE)
    assert a.poll_telemetry() == []


def test_active_bridge_is_primary_and_fallback_picks_up_after_exit(tmp_path):
    p = tmp_path / "tra_live_state.json"
    write_doc(p, bridge_doc(weapons={"has_magnums": False, "has_uzis": False, "has_shotgun": True}))
    saves = _copy_saves(tmp_path / "saves", FINAL_PROFILE)
    a = adapter(tmp_path, saves)
    assert {s for s, _ in a.poll_telemetry()} == {"weapon_master_iii"}
    # Bridge stops updating after the game exits with a disabled status: saves fill the gap.
    write_doc(p, bridge_doc(status="disabled", hooks={"profile": False, "weapons": False, "diagnostics": False}))
    assert {s for s, _ in a.poll_telemetry()} == slugs_of(FINAL_PROFILE) - {"weapon_master_iii"}


def test_fallback_detects_new_save_written_later(tmp_path):
    saves = tmp_path / "saves"
    saves.mkdir()
    a = adapter(tmp_path, saves)
    assert a.poll_telemetry() == []
    shutil.copy(UZI_SAVE, saves / UZI_SAVE.name)
    assert {s for s, _ in a.poll_telemetry()} == slugs_of(UZI_SAVE)


# ----- installer -----

@pytest.fixture
def game(tmp_path):
    d = tmp_path / "Tomb Raider Anniversary"
    d.mkdir()
    shutil.copy(EXE, d / "TRA.EXE")
    return d


def test_installer_install_upgrade_uninstall(game, tmp_path):
    dest = bridge.install_bridge(game)
    assert dest == game / "winmm.dll"
    assert dest.read_bytes() == (EXTRAS / "tra_winmm_bridge.dll").read_bytes()
    assert bridge.install_bridge(game / "TRA.EXE") == dest
    old = bytearray(dest.read_bytes())
    old[-1] ^= 0xFF
    dest.write_bytes(bytes(old))  # older build carrying our marker
    assert bridge.BRIDGE_MARKER in dest.read_bytes()
    bridge.install_bridge(game)
    assert dest.read_bytes() == (EXTRAS / "tra_winmm_bridge.dll").read_bytes()
    assert hashlib.sha256(dest.read_bytes()).hexdigest() == hashlib.sha256((EXTRAS / "tra_winmm_bridge.dll").read_bytes()).hexdigest()
    assert not list(game.glob(".legacyachievements-*"))
    assert bridge.uninstall_bridge(game)
    assert not dest.exists()
    assert not bridge.uninstall_bridge(game)


def test_installer_preserves_other_mods(game):
    dest = game / "WINMM.DLL"
    dest.write_bytes(b"MZ other mod")
    with pytest.raises(FileExistsError):
        bridge.install_bridge(game)
    assert bridge.ensure_bridge(game) is None
    with pytest.raises(FileExistsError):
        bridge.uninstall_bridge(game)
    assert dest.read_bytes() == b"MZ other mod"


def test_installer_rejects_symlink_unsupported_exe_and_bad_source(game, tmp_path):
    target = tmp_path / "target.dll"
    target.write_bytes((EXTRAS / "tra_winmm_bridge.dll").read_bytes())
    (game / "winmm.dll").symlink_to(target)
    with pytest.raises(FileExistsError):
        bridge.install_bridge(game)
    with pytest.raises(FileExistsError):
        bridge.uninstall_bridge(game)
    assert target.read_bytes() == (EXTRAS / "tra_winmm_bridge.dll").read_bytes()
    (game / "winmm.dll").unlink()
    bad = tmp_path / "bad.dll"
    bad.write_bytes(b"MZ not ours")
    with pytest.raises(RuntimeError):
        bridge.install_bridge(game, bad)
    (game / "TRA.EXE").write_bytes(b"different build")
    with pytest.raises(RuntimeError):
        bridge.install_bridge(game)
    assert not (game / "winmm.dll").exists()
    with pytest.raises(FileNotFoundError):
        bridge.install_bridge(tmp_path / "empty")


def test_watcher_install_bridge_delegates(game):
    a = tra.TombRaiderAnniversaryAdapter()
    assert a.install_bridge(game) == game / "winmm.dll"


# ----- DLL -----

def test_dll_exports_cover_tra_winmm_imports():
    objdump = shutil.which("i686-w64-mingw32-objdump")
    assert objdump, "MinGW objdump unavailable"
    dll = EXTRAS / "tra_winmm_bridge.dll"
    data = dll.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    assert struct.unpack_from("<H", data, pe + 4)[0] == 0x14C
    assert struct.unpack_from("<H", data, pe + 22)[0] & 0x2000
    assert bridge.BRIDGE_MARKER in data
    out = subprocess.run([objdump, "-p", str(dll)], check=True, capture_output=True, text=True).stdout
    assert "Name \t\t\t0004f794 winmm.dll" in out or re.search(r"Name\s+[0-9a-f]+ winmm\.dll", out)
    names = out.split("[Ordinal/Name Pointer] Table", 1)[1]
    exports = set(re.findall(r"\[\s*\d+\]\s+\+base\[\s*\d+\]\s+[0-9a-fA-F]+\s+(\S+)\s*$", names, re.M))
    assert len(exports) == 190
    imp = subprocess.run([objdump, "-p", str(EXE)], check=True, capture_output=True, text=True).stdout
    section = imp.split("DLL Name: WINMM.dll", 1)[1].split("DLL Name:", 1)[0]
    needed = set(re.findall(r"^\s*[0-9a-f]+\s+\S+\s+[0-9a-f]+\s+(\S+)\s*$", section, re.M))
    assert needed == {"timeGetTime"}
    assert needed <= exports
    assert hashlib.sha256(EXE.read_bytes()).hexdigest() == bridge.SUPPORTED_SHA256
    sigs = json.loads((EXTRAS / "tra_signatures.json").read_text())
    assert len(sigs) == 28 and all(s["matches"] == 1 for s in sigs)


# ----- plugin registration -----

def test_plugin_registration_and_bundled_assets():
    import games
    import legacyachievements_watcher as w
    from games.base import GameAdapter

    assert games.ADAPTER_CLASSES[8000] is tra.TombRaiderAnniversaryAdapter
    assert issubclass(tra.TombRaiderAnniversaryAdapter, GameAdapter)
    assert 8000 in games.DEFAULT_ACTIVE_APPIDS
    assert 8000 in w.DEFAULT_MULTI_CONFIG["games"]
    assert 8000 in json.loads((PLUGIN / "watcher/config.example.json").read_text())["games"]
    a = tra.TombRaiderAnniversaryAdapter()
    assert games.find_adapter_for_process("TRA.EXE", {8000: a}) is a
    lua = (PLUGIN / "backend/main.lua").read_text()
    assert re.search(r"local SUPPORTED_DEFAULT = \{[^}]*\b8000\b", lua)
    assert "appid == 8000" in lua
    for kind in ("hero", "thumb"):
        assert (PLUGIN / f"data/headers/8000-{kind}.jpg").is_file()
    assert (PLUGIN / "extras" / "tra_winmm_bridge.dll").is_file()


def test_bridge_dll_resolves_from_plugin_extras():
    assert bridge._source() == PLUGIN / "extras" / "tra_winmm_bridge.dll"


def test_existing_config_adds_tomb_raider_anniversary(tmp_path):
    import auto_config
    import legacyachievements_watcher as w

    primary = tmp_path / "config.json"
    primary.write_text(json.dumps({"games": [21000], "tomb_raider_underworld_8140_added": True}))
    auto_config.initialize(primary, tmp_path / "fallback.json", dict(w.DEFAULT_MULTI_CONFIG), None)
    saved = json.loads(primary.read_text())
    assert 8000 in saved["games"]
    assert saved["tomb_raider_anniversary_8000_added"] is True
    saved["games"].remove(8000)
    primary.write_text(json.dumps(saved))
    auto_config.initialize(primary, tmp_path / "fallback.json", dict(w.DEFAULT_MULTI_CONFIG), None)
    assert 8000 not in json.loads(primary.read_text())["games"]
