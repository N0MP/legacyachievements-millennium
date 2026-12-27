from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

import test_tomb_raider_underworld_8140 as old
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from games import tomb_raider_underworld_8140 as tru
from games import tru_bridge as bridge

HERE = Path(__file__).resolve().parent
EXTRAS = HERE.parent / "extras"
BLOCK = 0x20000000
ARENA = 0x21000000


def payload(path: Path) -> bytes:
    d = path.read_bytes()
    off = struct.unpack_from("<I", d, 8)[0] + struct.unpack_from("<I", d, 20)[0]
    return d[off:off + tru.PAYLOAD_SIZE]


def game_block(path: Path) -> bytes:
    return payload(path)[0x28:0x28 + 0x41028]


SAVES = sorted(old.SAVES_ROOT.glob("*/*.TRUSave"))
FINAL = old.SAVES_ROOT / "TRU_Treasure_Hunt" / "Treasure Hunt - Rewards.TRUSave"
START = old.SAVES_ROOT / "TRU_1_Avalon" / "Avalon 1.TRUSave"


class LiveMemory(old.FakeMemoryBackend):
    def __init__(self):
        super().__init__()
        self.regions: dict[int, bytearray] = {}
        b = self._base
        dos = bytearray(64)
        dos[:2] = b"MZ"
        struct.pack_into("<I", dos, 0x3C, 0x80)
        nt = bytearray(0x58)
        nt[:4] = b"PE\0\0"
        struct.pack_into("<H", nt, 4, 0x14C)
        struct.pack_into("<I", nt, 8, tru.LIVE_TIMESTAMP)
        struct.pack_into("<H", nt, 24, 0x10B)
        struct.pack_into("<I", nt, 0x50, tru.LIVE_IMAGE_SIZE)
        self.regions[b] = dos
        self.regions[b + 0x80] = nt
        self.regions[b + tru.LIVE_TEXT_RVA] = bytearray(tru.LIVE_TEXT_SIZE)
        for rva, hx, code in tru.LIVE_SIGNATURES.values():
            data = bytes.fromhex(hx)
            if code:
                off = rva - tru.LIVE_TEXT_RVA
                self.regions[b + tru.LIVE_TEXT_RVA][off:off + len(data)] = data
            else:
                self.regions[b + rva] = bytearray(data)
        self.regions[b + tru.LIVE_ARENA_RVA] = bytearray(struct.pack("<I", ARENA))
        self.regions[b + tru.LIVE_GAME_BLOCK_RVA] = bytearray(struct.pack("<I", BLOCK))
        self.regions[ARENA + 0x140000] = bytearray(struct.pack("<I", 0xDEADBEEF))
        self.load(START)

    def load(self, path):
        self.regions[BLOCK] = bytearray(game_block(path))

    def read_bytes(self, addr, size):
        for start, data in self.regions.items():
            if start <= addr and addr + size <= start + len(data):
                return bytes(data[addr - start:addr - start + size])
        return super().read_bytes(addr, size)


def decode(g):
    return tru.parse_live_game_block(g[:0x90], g[0x1A4:0x1A8], g[0x3EE10:0x3EE10 + 0x1A4])


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    directory = tmp_path_factory.mktemp("native")
    compiler = shutil.which("g++")
    if compiler:
        out = directory / "tru_core"
        subprocess.run([compiler, "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
                        str(HERE / "test_tru_live_core.cpp"), "-o", str(out)], check=True)

        def run(args):
            return subprocess.run([str(out), *args], check=True, capture_output=True, text=True).stdout.splitlines()
        return run
    cross = shutil.which("i686-w64-mingw32-g++")
    import tru_emulation
    unicorn = tru_emulation.load_unicorn()
    if cross and unicorn:
        return tru_emulation.EmulatedDecoder(cross, directory, unicorn)
    pytest.skip("requires native g++, or MinGW and Unicorn")


def test_all_public_saves_match_live_decoder(native, tmp_path):
    files = []
    expected = []
    for i, p in enumerate(SAVES):
        g = game_block(p)
        live = decode(g)
        saved = tru.parse_save_bytes(p.read_bytes())
        assert live is not None
        for key in ("progress_mask", "progress_mask_hi", "treasures_total", "treasures_regions",
                    "relics_total", "relics_regions", "difficulty_sliders", "difficulty_assists",
                    "is_hardest_settings"):
            assert live[key] == saved[key], (p, key)
        assert tru.evaluate_state(live) == tru.evaluate_state(saved)
        f = tmp_path / f"{i}.bin"
        # C++ Snapshot has no padding: 0x90 + 4 + 0x1a4.
        f.write_bytes(g[:0x90] + g[0x1A4:0x1A8] + g[0x3EE10:0x3EE10 + 0x1A4])
        files.append(str(f))
        mask = sum(1 << j for j, slug in enumerate(tru.ALL_SLUGS) if tru.evaluate_state(saved)[slug])
        expected.append(f"{mask} {saved['treasures_total']} {saved['relics_total']} {int(saved['is_hardest_settings'])}")
    assert len(files) == 83
    assert native(files) == expected
    native(["--scan"])


@pytest.mark.parametrize("offset,value", [
    (0, 0), (8, 0), (0x1A4, 0x200), (0x3EED0, 180), (0x3EF10, 7), (0x3EED4, 0),
])
def test_invalid_live_blocks_rejected(native, tmp_path, offset, value):
    g = bytearray(game_block(FINAL))
    struct.pack_into("<I", g, offset, value)
    assert decode(bytes(g)) is None
    f = tmp_path / "bad.bin"
    f.write_bytes(g[:0x90] + g[0x1A4:0x1A8] + g[0x3EE10:0x3EE10 + 0x1A4])
    assert native([str(f)]) == ["invalid"]


def test_external_live_memory_updates_without_saving():
    mem = LiveMemory()
    adapter = tru.TombRaiderUnderworldAdapter(memory_backend=mem)
    first = {s for s, _ in adapter.poll_telemetry()}
    assert first == {s for s, v in tru.evaluate_state(tru.parse_save_bytes(START.read_bytes())).items() if v}
    mem.load(FINAL)
    second = {s for s, _ in adapter.poll_telemetry()}
    # Save/story state only; challenge achievements come from live bridge hooks.
    assert first | second == set(tru.ALL_SLUGS) - set(tru.CHALLENGE_SLUGS)
    assert not first & second
    assert adapter.poll_telemetry() == []


@pytest.mark.parametrize("mode", ["changed", "duplicate", "version", "sentinel", "null"])
def test_external_memory_skips_mismatch(mode):
    mem = LiveMemory()
    mem.load(FINAL)
    b = mem._base
    rva, hx, _ = tru.LIVE_SIGNATURES["reward_pickup"]
    text = mem.regions[b + tru.LIVE_TEXT_RVA]
    if mode == "changed":
        text[rva - tru.LIVE_TEXT_RVA] ^= 0xFF
    elif mode == "duplicate":
        data = bytes.fromhex(hx)
        text[0x100:0x100 + len(data)] = data
    elif mode == "version":
        struct.pack_into("<I", mem.regions[b + 0x80], 8, 1)
    elif mode == "sentinel":
        mem.regions[ARENA + 0x140000][:] = b"\0" * 4
    elif mode == "null":
        mem.regions[b + tru.LIVE_GAME_BLOCK_RVA][:] = b"\0" * 4
    assert tru.TombRaiderUnderworldLiveStateReader().read(mem) is None


def bridge_doc(unlocked, state=None, status="active"):
    return {"appid": 8140, "bridge": "tru_winmm_bridge", "version": 1, "pid": 1234,
            "session": 1, "updated_at_ms": 1, "status": status, "unlocked": unlocked, "state": state}


def test_bridge_unlocks_and_deduplication(tmp_path):
    p = tmp_path / "tru_live_state.json"
    mem = old.FakeMemoryBackend()
    adapter = tru.TombRaiderUnderworldAdapter(memory_backend=mem, bridge_path=p)
    assert adapter.poll_telemetry() == []
    p.write_text(json.dumps(bridge_doc(["treasure-collector", "unknown"])))
    assert [s for s, _ in adapter.poll_telemetry()] == ["treasure-collector"]
    p.write_text(json.dumps(bridge_doc([], decode(game_block(FINAL)))))
    got = {s for s, _ in adapter.poll_telemetry()}
    assert got == set(tru.ALL_SLUGS) - set(tru.CHALLENGE_SLUGS) - {"treasure-collector"}
    assert adapter.evaluate_save_unlocks(tru.parse_save_bytes(FINAL.read_bytes())) == []


@pytest.mark.parametrize("content", [
    b"", b"{", b"\xff", b"[]",
    json.dumps({**bridge_doc([]), "appid": 7000}).encode(),
    json.dumps({**bridge_doc([]), "bridge": "other"}).encode(),
    json.dumps(bridge_doc([1])).encode(),
    json.dumps(bridge_doc([], {"treasures_total": 999})).encode(),
])
def test_bad_bridge_file_falls_back_to_save(tmp_path, content):
    p = tmp_path / "tru_live_state.json"
    p.write_bytes(content)
    adapter = tru.TombRaiderUnderworldAdapter(memory_backend=old.FakeMemoryBackend(), bridge_path=p)
    assert bridge.read_live_state_doc(p) is None
    assert adapter.poll_telemetry() == []
    got = adapter.evaluate_save_unlocks(adapter.parse_save(FINAL.read_bytes()))
    assert len(got) == 16


@pytest.fixture
def game(tmp_path, monkeypatch):
    d = tmp_path / "game"
    d.mkdir()
    (d / "tru.exe").write_bytes(b"test executable")
    monkeypatch.setattr(bridge, "SUPPORTED_SHA256", hashlib.sha256(b"test executable").hexdigest())
    return d


def test_installer_install_update_uninstall(game, tmp_path):
    dest = bridge.install_bridge(game)
    assert dest == game / "winmm.dll"
    assert dest.read_bytes() == (EXTRAS / "tru_winmm_bridge.dll").read_bytes()
    assert bridge.install_bridge(game / "tru.exe") == dest
    updated = tmp_path / "updated.dll"
    updated.write_bytes(dest.read_bytes() + b"update")
    bridge.install_bridge(game, updated)
    assert dest.read_bytes() == updated.read_bytes()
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


def test_installer_rejects_unsupported_game_and_symlink(game, tmp_path):
    target = tmp_path / "target.dll"
    target.write_bytes((EXTRAS / "tru_winmm_bridge.dll").read_bytes())
    (game / "winmm.dll").symlink_to(target)
    with pytest.raises(FileExistsError):
        bridge.install_bridge(game)
    with pytest.raises(FileExistsError):
        bridge.uninstall_bridge(game)
    (game / "winmm.dll").unlink()
    (game / "tru.exe").write_bytes(b"different")
    with pytest.raises(RuntimeError):
        bridge.install_bridge(game)
    assert not (game / "winmm.dll").exists()


def test_dll_exports_cover_game_imports():
    objdump = shutil.which("i686-w64-mingw32-objdump")
    if not objdump:
        pytest.skip("MinGW objdump unavailable")
    dll = EXTRAS / "tru_winmm_bridge.dll"
    data = dll.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    assert struct.unpack_from("<H", data, pe + 4)[0] == 0x14C
    assert struct.unpack_from("<H", data, pe + 22)[0] & 0x2000
    assert bridge.BRIDGE_MARKER in data
    out = subprocess.run([objdump, "-p", str(dll)], check=True, capture_output=True, text=True).stdout
    names = out.split("[Ordinal/Name Pointer] Table", 1)[1].split("PE File Base Relocations", 1)[0]
    exports = set(re.findall(r"\[\s*\d+\]\s+\+base\[\s*\d+\]\s+[0-9a-fA-F]+\s+(\w+)\s*$", names, re.M))
    defined = set(re.findall(r"^\s*(\w+)\s*=\s*Proxy_", (EXTRAS / "tru_winmm_bridge.def").read_text(), re.M))
    assert defined and defined <= exports
    assert "DLL Name: winmm.dll" not in out.lower().replace("dll name:", "DLL Name:")
    exe = Path("/workspace/tr-research/binaries/Underworld/tru.exe")
    if exe.exists():
        imp = subprocess.run([objdump, "-p", str(exe)], check=True, capture_output=True, text=True).stdout
        section = imp.split("DLL Name: WINMM.dll", 1)[1].split("DLL Name:", 1)[0]
        needed = set(re.findall(r"^\s*[0-9a-f]+\s+\S+\s+[0-9a-f]+\s+(\w+)\s*$", section, re.M))
        assert len(needed) == 21
        assert needed <= exports


def test_signature_tables_agree_and_readable_binary_matches():
    core = (EXTRAS / "tru_live_core.h").read_text()
    core_table = re.search(r"kSignatures\[\]\s*=\s*\{(.*?)\};", core, re.S).group(1)
    found = re.findall(r'\{"(\w+)", (0x[0-9a-f]+), "([0-9a-f]+)", (true|false)\}', core_table)
    assert {n: [int(r, 16), h, c == "true"] for n, r, h, c in found} == tru.LIVE_SIGNATURES
    exe = Path("/workspace/tr-research/binaries/Underworld/tru.exe")
    if exe.exists():
        d = exe.read_bytes()
        assert hashlib.sha256(d).hexdigest() == bridge.SUPPORTED_SHA256
        rva, hx, code = tru.LIVE_SIGNATURES["achievement_vtable"]
        assert not code
        assert d[rva:rva + len(bytes.fromhex(hx))] == bytes.fromhex(hx)
        assert d.count(bytes.fromhex(hx)) >= 1
    slugs = re.search(r"kSlugs\[kCount\]\s*=\s*\{(.*?)\};", core, re.S).group(1)
    assert tuple(re.findall(r'"([^"]+)"', slugs)) == tru.ALL_SLUGS
