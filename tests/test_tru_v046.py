"""Comprehensive v0.46.0 verification suite for Tomb Raider: Underworld (8140)."""
from __future__ import annotations

import json
import logging
import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

# Repo-relative so the suite runs from any checkout (CI included).
ROOT = Path(__file__).resolve().parents[1]
# The unpacked runtime dump is a local research artifact; it is not shipped with the repo.
RUNTIME_BIN = Path("/workspace/tr-research/underworld/runtime_dump/tru_mem.bin")

sys.path.insert(0, str(ROOT / "watcher"))
sys.path.insert(0, str(ROOT))
from watcher.games import tomb_raider_underworld_8140 as tru_mod
from watcher.games import tru_bridge
from watcher.save_protection import SaveProtection
from watcher.save_protection_adapters import install as install_adapter_guards


# ---------------------------------------------------------------------------
# 1. Signature verification directly against unpacked runtime tru_mem.bin
# ---------------------------------------------------------------------------
def _parse_header_signatures() -> list[tuple[str, str, int, bytes, bool]]:
    text = (ROOT / "extras" / "tru_live_core.h").read_text(encoding="utf-8")
    out: list[tuple[str, str, int, bytes, bool]] = []
    for group in ("kSignatures", "kChallengeSignatures", "kCombatSignatures"):
        m = re.search(rf"{group}\[\]\s*=\s*\{{(.*?)\}};", text, re.S)
        assert m, f"Missing signature table {group}"
        for name, rva_s, hex_s, code_s in re.findall(
            r'\{"([^"]+)",\s*(0x[0-9a-fA-F]+),\s*"([0-9a-fA-F]+)",\s*(true|false)\}',
            m.group(1),
        ):
            out.append((group, name, int(rva_s, 16), bytes.fromhex(hex_s), code_s == "true"))
    return out


ALL_SIGS = _parse_header_signatures()


def test_signature_count():
    assert len(ALL_SIGS) == 13, f"Expected 13 signatures (5 core + 5 climb + 3 combat), got {len(ALL_SIGS)}"


@pytest.mark.parametrize("group,name,rva,pat,is_code", ALL_SIGS, ids=[f"{g}:{n}" for g, n, _, _, _ in ALL_SIGS])
def test_signature_matches_runtime_dump_uniquely(group: str, name: str, rva: int, pat: bytes, is_code: bool):
    if not RUNTIME_BIN.is_file():
        pytest.skip(f"runtime dump not available at {RUNTIME_BIN}")
    data = RUNTIME_BIN.read_bytes()
    assert data[rva : rva + len(pat)] == pat, f"{group}.{name} bytes mismatch at RVA 0x{rva:x}"
    if is_code:
        text_sec = data[0x1000 : 0x1000 + 0x43CC5F]
        hits = []
        pos = text_sec.find(pat)
        while pos != -1:
            hits.append(0x1000 + pos)
            pos = text_sec.find(pat, pos + 1)
        assert hits == [rva], f"{group}.{name} expected 1x match at 0x{rva:x}, got {[hex(h) for h in hits]}"


# ---------------------------------------------------------------------------
# 2. Native C++ unit test for tru_live_core.h (ClimbEvents & CombatTracker)
# ---------------------------------------------------------------------------
def test_cpp_live_core_climb_and_combat_tracker(tmp_path: Path):
    """Compile-time constexpr execution of ClimbEvents & CombatTracker via i686-w64-mingw32-g++."""
    harness = tmp_path / "test_core.cpp"
    harness.write_text(
        r'''
#include <cstdint>
#include "tru_live_core.h"

constexpr bool verify_all() {
    // ClimbEvents
    if (tru::ClimbEvents(0, 1, true) != 0) return false;
    if (tru::ClimbEvents(1, 2, true) != (1u << 16)) return false;
    if (tru::ClimbEvents(2, 3, true) != (1u << 16)) return false;
    if (tru::ClimbEvents(3, 4, true) != ((1u << 16) | (1u << 17))) return false;
    if (tru::ClimbEvents(3, 4, false) != 0) return false;  // inactive player ignored
    if (tru::ClimbEvents(1, 4, true) != 0) return false;   // non-sequential jump ignored

    // CombatTracker: Weapons Expert (1) & Weapons Master (10)
    tru::CombatTracker ct{};
    for (uint32_t i = 0; i < 10; ++i) {
        uint32_t ev = ct.OnEnemyKilled(0x100000 + i * 0x100, 1, true, 1000 + i * 3000, true);
        if (i < 9) {
            if (ev != (1u << 18)) return false;
        } else {
            if (ev != ((1u << 18) | (1u << 19))) return false;
        }
    }
    if (ct.headshotKills != 10) return false;

    // Duplicate enemy within 2000ms must not double-count
    if (ct.OnEnemyKilled(0x100000 + 9 * 0x100, 1, true, 1000 + 9 * 3000 + 500, true) != 0) return false;
    if (ct.headshotKills != 10) return false;

    // Inactive player must not count
    if (ct.OnEnemyKilled(0x200000, 14, false, 50000, false) != 0) return false;
    if (ct.roadkillKills != 0) return false;

    // Grenadier (2) & Master Grenadier (3) in a single 250ms detonation burst
    if (ct.OnEnemyKilled(0x300000, 4, false, 60000, true) != 0) return false;
    if (ct.OnEnemyKilled(0x300100, 4, false, 60020, true) != (1u << 20)) return false;
    if (ct.OnEnemyKilled(0x300200, 4, false, 60040, true) != ((1u << 20) | (1u << 21))) return false;
    if (ct.maxGrenadeMultikill != 3) return false;

    // Separate explosions > 250ms apart must NOT combine into a multi-kill
    tru::CombatTracker ct2{};
    if (ct2.OnEnemyKilled(0x400000, 4, false, 10000, true) != 0) return false;
    if (ct2.OnEnemyKilled(0x400100, 4, false, 10500, true) != 0) return false;
    if (ct2.maxGrenadeMultikill != 1) return false;

    // Roadkiller (1) & Master Roadkiller (5) via damageType == 14 (0xE)
    for (uint32_t i = 0; i < 5; ++i) {
        uint32_t ev = ct.OnEnemyKilled(0x500000 + i * 0x100, 14, false, 90000 + i * 3000, true);
        if (i < 4) {
            if (ev != (1u << 22)) return false;
        } else {
            if (ev != ((1u << 22) | (1u << 23))) return false;
        }
    }
    if (ct.roadkillKills != 5) return false;

    // Non-headshot bullet kill must not unlock any combat achievement
    if (ct.OnEnemyKilled(0x600000, 1, false, 120000, true) != 0) return false;
    return true;
}

static_assert(verify_all(), "tru_live_core ClimbEvents & CombatTracker verification failed");

int main() { return 0; }
''',
        encoding="utf-8",
    )
    exe = tmp_path / "test_core.exe"
    subprocess.run(
        [
            "i686-w64-mingw32-g++",
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{ROOT / 'extras'}",
            str(harness),
            "-o",
            str(exe),
        ],
        check=True,
    )
    assert exe.exists() and exe.stat().st_size > 0


# ---------------------------------------------------------------------------
# 3. DLL exports == 190 matching tru_winmm_bridge.def + marker present
# ---------------------------------------------------------------------------
def test_dll_exports_match_def_and_marker():
    dll = ROOT / "extras" / "tru_winmm_bridge.dll"
    def_file = ROOT / "extras" / "tru_winmm_bridge.def"
    assert dll.is_file()
    raw = dll.read_bytes()
    assert raw[:2] == b"MZ"
    assert tru_bridge.BRIDGE_MARKER in raw

    def_exports = []
    in_exports = False
    for line in def_file.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.upper() == "EXPORTS":
            in_exports = True
            continue
        if in_exports and s and not s.startswith(";"):
            def_exports.append(s.split("=")[0].split()[0])
    assert len(def_exports) == 190

    out = subprocess.check_output(["i686-w64-mingw32-objdump", "-p", str(dll)], text=True)
    dll_exports = set()
    in_tbl = False
    for line in out.splitlines():
        if "[Ordinal/Name Pointer] Table" in line:
            in_tbl = True
            continue
        if in_tbl:
            if not line.strip():
                break
            m = re.search(r"\]\s+[0-9a-fA-F]+\s+(\S+)\s*$", line)
            if m:
                dll_exports.add(m.group(1))
    missing = set(def_exports) - dll_exports
    assert not missing, f"Missing DLL exports: {sorted(missing)[:10]}"


# ---------------------------------------------------------------------------
# 4. Catalog / Manifest validation (exact 24 achievements, 1000 pts, 48 icons)
# ---------------------------------------------------------------------------
def test_manifest_24_achievements_1000_points_and_icons():
    json_path = ROOT / "data" / "8140.json"
    doc = json.loads(json_path.read_text(encoding="utf-8"))
    achs = doc["achievements"]
    assert len(achs) == 24
    assert doc["count"] == 24
    assert doc["totalPoints"] == 1000
    assert sum(a["points"] for a in achs) == 1000
    assert all(a["points"] > 0 and a["points"] % 5 == 0 for a in achs)
    slugs = [a["slug"] for a in achs]
    assert tuple(slugs) == tru_mod.ALL_SLUGS
    for a in achs:
        assert isinstance(a["trigger_rule"], dict)
        assert a["trigger_rule"].get("type")
        json.dumps(a["trigger_rule"])
        u = ROOT / "data" / "icons" / "8140" / f"{a['slug']}.png"
        l = ROOT / "data" / "icons" / "8140" / "locked" / f"{a['slug']}.png"
        assert u.is_file(), f"Missing unlocked icon {u}"
        assert l.is_file(), f"Missing locked icon {l}"
        with Image.open(u) as im:
            assert im.size == (256, 256)
        with Image.open(l) as im:
            assert im.size == (256, 256)


# ---------------------------------------------------------------------------
# 5. tru_bridge.py PE acceptance & clear diagnostics
# ---------------------------------------------------------------------------
def _make_fake_pe(timestamp: int, image_size: int) -> bytes:
    buf = bytearray(0x400)
    buf[0:2] = b"MZ"
    lfanew = 0x80
    struct.pack_into("<I", buf, 0x3C, lfanew)
    buf[lfanew : lfanew + 4] = b"PE\x00\x00"
    struct.pack_into("<H", buf, lfanew + 4, 0x014C)       # i386
    struct.pack_into("<I", buf, lfanew + 8, timestamp)
    struct.pack_into("<H", buf, lfanew + 24, 0x010B)      # PE32
    struct.pack_into("<I", buf, lfanew + 24 + 56, image_size)
    return bytes(buf)


def test_tru_bridge_accepts_steam_pe_and_logs_failures(tmp_path: Path, caplog):
    game_dir = tmp_path / "Tomb Raider Underworld"
    game_dir.mkdir()
    (game_dir / "tru.exe").write_bytes(_make_fake_pe(0x4947E5D6, 0x00E8A000))
    dll = ROOT / "extras" / "tru_winmm_bridge.dll"

    with caplog.at_level(logging.INFO, logger="legacyachievements.tru_bridge"):
        dest = tru_bridge.install_bridge(game_dir, source=dll)
    assert dest == game_dir / "winmm.dll"
    assert dest.is_file()
    assert any("Installed TRU bridge" in r.message for r in caplog.records)

    # Unsupported PE must fail and log clearly via ensure_bridge
    bad_dir = tmp_path / "BadTRU"
    bad_dir.mkdir()
    (bad_dir / "tru.exe").write_bytes(_make_fake_pe(0x11111111, 0x00100000))
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="legacyachievements.tru_bridge"):
        res = tru_bridge.ensure_bridge(bad_dir)
    assert res is None
    assert any("Unsupported tru.exe" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# 6. Live-transition save protection for all 8 newly added challenge hooks
# ---------------------------------------------------------------------------
def _bridge_doc(session: int, treasures: int, mask: int, counts: dict[str, int]) -> dict:
    return {
        "appid": 8140,
        "bridge": "tru_winmm_bridge",
        "version": 1,
        "status": "active",
        "pid": 1234,
        "session": session,
        "unlocked": [],
        "state": {
            "level": "l1_seatop",
            "progress_mask": mask,
            "progress_mask_hi": 0,
            "treasures_total": treasures,
            "relics_total": 0,
            "difficulty_assists": 0,
            "is_hardest_settings": False,
        },
        "challenge_counts": counts,
    }


def test_save_protection_baseline_and_live_challenge_transitions(tmp_path: Path):
    state_file = tmp_path / "tru_live_state.json"
    adapter = tru_mod.TombRaiderUnderworldAdapter(bridge_path=state_file)
    # Disable external RAM poller in unit test
    adapter.memory_poller.poll = lambda: []
    adapter.live_reader.read = lambda _b: None

    guard = SaveProtection(watcher=None, state_path=tmp_path / "guard_state.json")
    install_adapter_guards(guard, 8140, adapter)

    def drain() -> list[str]:
        popped = list(guard.pending[8140].keys())
        guard.pending[8140].clear()
        return popped

    zero_counts = {s: 0 for s in tru_mod.CHALLENGE_SLUGS}
    # Step 1: Load an existing save with 15 treasures & Prologue already complete -> BASELINE ONLY (0 unlocks!)
    state_file.write_text(json.dumps(_bridge_doc(100, treasures=15, mask=tru_mod.BIT_PROLOGUE, counts=zero_counts)), encoding="utf-8")
    adapter.poll_telemetry()
    assert drain() == []

    # Step 2: Live gameplay earns a new progression achievement (Mediterranean Sea) -> pops immediately!
    state_file.write_text(
        json.dumps(_bridge_doc(100, treasures=15, mask=tru_mod.BIT_PROLOGUE | tru_mod.BIT_MEDITERRANEAN_SEA, counts=zero_counts)),
        encoding="utf-8",
    )
    adapter.poll_telemetry()
    assert drain() == ["mediterranean-sea-expedition"]

    # Step 3: Live gameplay earns each of the 8 new challenge/combat achievements one by one!
    counts = dict(zero_counts)
    for slug in tru_mod.CHALLENGE_SLUGS:
        counts[slug] += 1
        state_file.write_text(
            json.dumps(_bridge_doc(100, treasures=15, mask=tru_mod.BIT_PROLOGUE | tru_mod.BIT_MEDITERRANEAN_SEA, counts=counts)),
            encoding="utf-8",
        )
        adapter.poll_telemetry()
        popped = drain()
        assert popped == [slug], f"Expected live pop for {slug}, got {popped}"

    # Step 4: Starting a new session with pre-existing counts (e.g., watcher reattach) sets baseline -> 0 false pops!
    state_file.write_text(
        json.dumps(_bridge_doc(200, treasures=50, mask=tru_mod.BIT_PROLOGUE | tru_mod.BIT_MEDITERRANEAN_SEA, counts=counts)),
        encoding="utf-8",
    )
    adapter.poll_telemetry()
    assert drain() == []
