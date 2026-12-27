"""Live memory tracking and save-fallback tests for Tomb Raider: Legend."""

from __future__ import annotations

import ctypes
import struct
import time
from pathlib import Path

import pytest

import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))

from games import tomb_raider_legend_7000 as trl
from games.tomb_raider_legend_7000 import CATALOG, LEVEL_SLOTS, TombRaiderLegendAdapter

SAVES = Path("/workspace/tr-research/legend/saves/all_saves")
BINARY = Path("/workspace/tr-research/binaries/Legend/trl.exe")
EARLY = SAVES / "TRL_Bolivia/Bolivia - checkpoint 4 - 0%.dat"
FULL = SAVES / "TRL_100%_Complete/ALL - Complete - 100%.dat"
LIVE = 0x20000000
CHECKPOINT = 0x21000000


@pytest.fixture(scope="module")
def image() -> bytearray:
    if not BINARY.is_file():
        pytest.skip("trl.exe research binary is not available")
    raw = BINARY.read_bytes()
    pe = struct.unpack_from("<I", raw, 0x3C)[0]
    count = struct.unpack_from("<H", raw, pe + 6)[0]
    opt = struct.unpack_from("<H", raw, pe + 20)[0]
    mapped = bytearray(trl.PE_IMAGE_SIZE)
    mapped[:0x1000] = raw[:0x1000]
    for i in range(count):
        off = pe + 24 + opt + i * 40
        _, rva, size, pos = struct.unpack_from("<IIII", raw, off + 8)
        mapped[rva:rva + size] = raw[pos:pos + size]
    return mapped


class FakeMemory:
    def __init__(self, image: bytearray, save: Path = EARLY):
        self.base = trl.PREFERRED_IMAGE_BASE
        self.image = image
        self.live = bytearray(save.read_bytes()[0x800:0x18800])
        self.checkpoint = bytearray(self.live)
        self.ptr = LIVE
        self.primary = LIVE
        self.attached = True
        self.closed = False
        self.fail_reads = False
        self.hook = None
        self.reads = 0

    def module_base(self) -> int:
        return self.base

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        self.reads += 1
        if self.fail_reads or self.closed:
            return None
        if self.hook is not None:
            self.hook(addr, size)
        if addr == self.base + trl.LIVE_STATE_PTR_RVA and size == 4:
            return struct.pack("<I", self.ptr)
        if addr == self.base + trl.PRIMARY_STATE_PTR_RVA and size == 4:
            return struct.pack("<I", self.primary)
        for start, buf in ((self.base, self.image), (LIVE, self.live), (CHECKPOINT, self.checkpoint)):
            if start <= addr and addr + size <= start + len(buf):
                return bytes(buf[addr - start:addr - start + size])
        return None

    def close(self) -> None:
        self.closed = True
        self.attached = False

    def set_record(self, level: str, field: int, value: int) -> None:
        self.live[0x540 + LEVEL_SLOTS[level] * 0x18 + field] = value
        total = sum(
            sum(self.live[0x540 + slot * 0x18:0x540 + slot * 0x18 + 3])
            for slot in LEVEL_SLOTS.values()
        )
        struct.pack_into("<H", self.live, 0x6F0, total)

    def clear_progress(self) -> None:
        self.live[0x540:0x6F2] = bytes(0x6F2 - 0x540)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def env(image, tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    mem = FakeMemory(image)
    clock = Clock()
    saves = tmp_path / "saves"
    saves.mkdir()
    adapter = TombRaiderLegendAdapter(mem, background=False, extra_save_dirs=[str(saves)], clock=clock)
    yield adapter, mem, clock, saves
    adapter.close()


def slugs(result):
    return {slug for slug, _ in result}


def test_aobs_are_unique_and_match_binary(image):
    raw = BINARY.read_bytes()
    for name, (rva, aob) in trl.LIVE_AOBS.items():
        pattern = bytes.fromhex(aob)
        assert raw.count(pattern) == 1, name
        assert raw.find(pattern) == rva, name
        assert bytes(image[rva:rva + len(pattern)]) == pattern, name
    assert trl.verify_live_binary(FakeMemory(image)) == "ok"


def test_all_public_saves_match_live_decoding(env):
    adapter, mem, _, _ = env
    files = sorted(SAVES.rglob("*.dat"))
    assert len(files) == 106
    for path in files:
        data = path.read_bytes()
        mem.live[:] = data[0x800:0x18800]
        live = adapter.read_live_state()
        saved = adapter.parse_save(data)
        assert live is not None and saved is not None, path
        for key, value in saved.items():
            assert live[key] == value, (path, key)
        assert adapter.evaluate_save_unlocks(live) == adapter.evaluate_save_unlocks(saved)


@pytest.mark.parametrize(
    "field,threshold,slug",
    [
        (0, 5, "collected-5-bronze-rewards"),
        (0, 35, "collected-35-bronze-rewards"),
        (0, 60, "collected-60-bronze-rewards"),
        (1, 15, "collected-15-silver-rewards"),
        (1, 30, "collected-30-silver-rewards"),
        (2, 5, "collected-5-gold-rewards"),
    ],
)
def test_reward_thresholds_unlock_before_any_save(env, field, threshold, slug):
    adapter, mem, _, saves = env
    mem.clear_progress()
    struct.pack_into("<H", mem.live, 2, 0)  # new game before first checkpoint
    adapter.poll_telemetry()
    remaining = threshold - 1
    for level in LEVEL_SLOTS:
        n = min(remaining, 20)
        mem.set_record(level, field, n)
        remaining -= n
    assert slug not in slugs(adapter.poll_telemetry())
    last = next(level for level in reversed(list(LEVEL_SLOTS))
                if mem.live[0x540 + LEVEL_SLOTS[level] * 24 + field])
    off = 0x540 + LEVEL_SLOTS[last] * 24 + field
    mem.set_record(last, field, mem.live[off] + 1)
    result = adapter.poll_telemetry()
    assert slug in slugs(result)
    assert all("[live memory]" in reason for _, reason in result)
    assert list(saves.iterdir()) == []
    assert adapter.poll_telemetry() == []


@pytest.mark.parametrize("level", ["bolivia", "peru", "tokyo", "ghana", "kazakhstan", "england", "nepal"])
def test_level_completion_is_live(env, level):
    adapter, mem, _, _ = env
    mem.clear_progress()
    assert adapter.poll_telemetry() == []
    mem.set_record(level, 3, 1)
    assert slugs(adapter.poll_telemetry()) == {f"completed-{level}"}


@pytest.mark.parametrize("difficulty", [0, 1, 2])
def test_final_completion_and_difficulty(env, difficulty):
    adapter, mem, _, _ = env
    mem.clear_progress()
    struct.pack_into("<H", mem.live, 0x72, difficulty)
    assert adapter.poll_telemetry() == []
    mem.set_record("bolivia_redux", 3, 1)
    expected = {"complete-the-adventure"}
    if difficulty == 2:
        expected.add("complete-the-hard-adventure")
    assert slugs(adapter.poll_telemetry()) == expected


def test_time_trials_and_current_level(env):
    adapter, mem, _, _ = env
    mem.clear_progress()
    struct.pack_into("<hh", mem.live, 0x0C, 1, 3)
    state = adapter.read_live_state()
    assert state["level_id"] == 1
    assert state["active_level_id"] == 3
    assert state["in_time_trial"] is True

    for level in trl.TIME_TRIAL_LEVELS:
        struct.pack_into("<h", mem.live, 0x0E, LEVEL_SLOTS[level])
        mem.set_record(level, 4, 1)
        got = slugs(adapter.poll_telemetry())
        if level == "bolivia_redux":
            assert got == {"completed-all-time-trials"}
        else:
            assert got == {f"completed-{level}-time-trial"}


def test_all_23_live_unlocks_and_rollback_deduplication(env):
    adapter, mem, _, _ = env
    mem.live[:] = FULL.read_bytes()[0x800:0x18800]
    assert slugs(adapter.poll_telemetry()) == set(CATALOG)
    mem.live[:] = EARLY.read_bytes()[0x800:0x18800]
    assert adapter.poll_telemetry() == []
    mem.live[:] = FULL.read_bytes()[0x800:0x18800]
    assert adapter.poll_telemetry() == []


def test_uses_live_buffer_not_checkpoint(env):
    adapter, mem, _, _ = env
    mem.clear_progress()
    mem.checkpoint[:] = FULL.read_bytes()[0x800:0x18800]
    assert adapter.poll_telemetry() == []
    mem.set_record("bolivia", 3, 1)
    assert slugs(adapter.poll_telemetry()) == {"completed-bolivia"}


@pytest.mark.parametrize("name", list(trl.LIVE_AOBS))
def test_signature_mismatch_skips_live_and_uses_saves(env, name):
    adapter, mem, clock, saves = env
    rva, _ = trl.LIVE_AOBS[name]
    original = mem.image[rva]
    mem.image[rva] ^= 0xFF
    try:
        mem.live[:] = FULL.read_bytes()[0x800:0x18800]
        (saves / "autosave.dat").write_bytes(EARLY.read_bytes())
        mid = bytearray(EARLY.read_bytes())
        mid[0xD40 + 3 * 24 + 3] = 1
        mid[0x840 + 3 * 24 + 3] = 1
        (saves / "manual.dat").write_bytes(mid)
        result = adapter.poll_telemetry()
        assert slugs(result) == {"completed-peru"}
        assert "save fallback" in result[0][1]
        assert adapter.live_status == "binary mismatch"
        assert adapter.read_live_state() is None
    finally:
        mem.image[rva] = original
    clock.now += 11
    assert "complete-the-hard-adventure" in slugs(adapter.poll_telemetry())


def test_duplicate_signature_is_rejected(env):
    adapter, mem, _, _ = env
    _, aob = trl.LIVE_AOBS["level_complete"]
    pattern = bytes.fromhex(aob)
    # Place a duplicate across a scan chunk boundary.
    off = trl.TEXT_RVA + 1024 * 1024 - 5
    original = bytes(mem.image[off:off + len(pattern)])
    mem.image[off:off + len(pattern)] = pattern
    try:
        assert trl.verify_live_binary(mem) == "mismatch"
    finally:
        mem.image[off:off + len(pattern)] = original


@pytest.mark.parametrize("offset", [0, 0x3C, None])
def test_invalid_pe_header_is_rejected(env, offset):
    _, mem, _, _ = env
    pe = struct.unpack_from("<I", mem.image, 0x3C)[0]
    off = pe + 8 if offset is None else offset
    original = mem.image[off]
    mem.image[off] ^= 0xFF
    try:
        assert trl.verify_live_binary(mem) == "mismatch"
    finally:
        mem.image[off] = original


def test_unexpected_module_base_is_rejected(env):
    _, mem, _, _ = env
    mem.base += 0x10000
    assert trl.verify_live_binary(mem) != "ok"


@pytest.mark.parametrize(
    "kind",
    ["null", "different_pointer", "sentinel", "magic", "difficulty", "flag", "level", "read_failure"],
)
def test_invalid_live_state_falls_back(env, kind):
    adapter, mem, _, saves = env
    mem.live[:] = FULL.read_bytes()[0x800:0x18800]
    if kind == "null":
        mem.ptr = mem.primary = 0
    elif kind == "different_pointer":
        mem.ptr = CHECKPOINT
    elif kind == "sentinel":
        mem.live[0x17FFC:0x18000] = bytes(4)
    elif kind == "magic":
        struct.pack_into("<H", mem.live, 2, 0x1234)
    elif kind == "difficulty":
        struct.pack_into("<H", mem.live, 0x72, 9)
    elif kind == "flag":
        mem.live[0x540 + 24 + 3] = 7
    elif kind == "level":
        struct.pack_into("<h", mem.live, 0x0C, 99)
    elif kind == "read_failure":
        mem.fail_reads = True
    save = bytearray(EARLY.read_bytes())
    save[0xD40 + 24 + 3] = 1
    (saves / "autosave.dat").write_bytes(save)
    assert adapter.read_live_state() is None
    assert slugs(adapter.poll_telemetry()) == {"completed-bolivia"}


def test_partial_reward_update_is_retried(env):
    adapter, mem, _, _ = env
    mem.clear_progress()
    mem.set_record("bolivia", 0, 4)
    assert adapter.poll_telemetry() == []
    count = struct.unpack_from("<H", mem.live, 0x6F0)[0]
    struct.pack_into("<H", mem.live, 0x6F0, count + 1)
    assert adapter.read_live_state() is None
    mem.set_record("bolivia", 0, 5)
    assert slugs(adapter.poll_telemetry()) == {"collected-5-bronze-rewards"}


def test_torn_snapshot_is_rejected(env):
    adapter, mem, _, _ = env
    mem.clear_progress()
    assert adapter.read_live_state() is not None

    def toggle(addr, size):
        if addr == LIVE and size == trl.LIVE_PREFIX_SIZE:
            off = 0x540 + 24 + 3
            mem.live[off] ^= 1

    mem.hook = toggle
    assert adapter.read_live_state() is None
    mem.hook = None
    assert adapter.read_live_state() is not None


def test_fallback_ignores_bad_files_and_detects_changes(env):
    adapter, mem, clock, saves = env
    mem.ptr = mem.primary = 0
    (saves / "broken.dat").write_bytes(b"partial")
    (saves / "profile.dat").write_bytes(FULL.read_bytes())
    (saves / "autosave.dat").write_bytes(EARLY.read_bytes())
    assert adapter.poll_telemetry() == []

    save = bytearray(EARLY.read_bytes())
    save[0xD40 + 5 * 24 + 3] = 1
    (saves / "autosave.dat").write_bytes(save)
    clock.now += 2
    assert slugs(adapter.poll_telemetry()) == {"completed-tokyo"}

    # Live memory recovers; previously delivered achievements are not repeated.
    mem.ptr = mem.primary = LIVE
    mem.clear_progress()
    mem.set_record("tokyo", 3, 1)
    mem.set_record("ghana", 3, 1)
    assert slugs(adapter.poll_telemetry()) == {"completed-ghana"}


def test_background_sampler_latches_transient_unlock(env):
    _, mem, _, saves = env
    mem.clear_progress()
    adapter = TombRaiderLegendAdapter(mem, background=True, extra_save_dirs=[str(saves)])
    try:
        assert adapter.poll_telemetry() == []
        mem.set_record("bolivia", 3, 1)
        deadline = time.monotonic() + 2
        while not adapter.has_pending() and time.monotonic() < deadline:
            time.sleep(0.005)
        assert adapter.has_pending()
        mem.set_record("bolivia", 3, 0)  # reload before the main watcher polls
        assert slugs(adapter.poll_telemetry()) == {"completed-bolivia"}
    finally:
        adapter.close()
    assert adapter._thread is None
    assert mem.closed


def test_process_discovery_exit_and_reattach(image, tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    clock = Clock()
    pids: list[int] = []
    opened = []

    class Backend(FakeMemory):
        def __init__(self, pid):
            super().__init__(image, FULL if pid == 2 else EARLY)
            self.pid = pid
            opened.append(self)

    monkeypatch.setattr(trl.sys, "platform", "win32")
    monkeypatch.setattr(trl, "find_game_pids", lambda: list(pids))
    monkeypatch.setattr(trl, "WindowsTRLMemoryBackend", Backend)
    adapter = TombRaiderLegendAdapter(background=False, clock=clock)
    assert adapter.poll_telemetry() == []
    pids.append(1)
    clock.now += 2
    assert adapter.poll_telemetry() == []
    assert adapter.live_status == "live"

    opened[0].attached = False
    pids[:] = [2]
    clock.now += 2
    assert slugs(adapter.poll_telemetry()) == set(CATALOG)
    assert opened[0].closed
    assert [b.pid for b in opened] == [1, 2]
    adapter.close()
    assert opened[1].closed


class Function:
    def __init__(self, fn):
        self.fn = fn

    def __call__(self, *args):
        return self.fn(*args)


def test_windows_backend_uses_read_only_access(monkeypatch):
    calls = {"closed": []}
    memory = {0x400000: b"MZ"}

    def snapshot(flags, pid):
        return 10 if flags == 2 else 11

    def first_process(handle, ref):
        entry = ref._obj
        entry.th32ProcessID = 123
        entry.szExeFile = "TRL.EXE"
        return 1

    def first_module(handle, ref):
        entry = ref._obj
        entry.modBaseAddr = 0x400000
        entry.szModule = "trl.exe"
        return 1

    def open_process(access, inherit, pid):
        calls["open"] = (access, inherit, pid)
        return 99

    def read_memory(handle, addr, buf, size, count):
        data = memory.get(addr.value)
        if data is None or len(data) != size:
            return 0
        ctypes.memmove(buf, data, size)
        count._obj.value = size
        return 1

    def exit_code(handle, ref):
        ref._obj.value = calls.get("exit", 259)
        return 1

    class Kernel:
        pass

    k = Kernel()
    for name, fn in {
        "CreateToolhelp32Snapshot": snapshot,
        "Process32FirstW": first_process,
        "Process32NextW": lambda *a: 0,
        "Module32FirstW": first_module,
        "Module32NextW": lambda *a: 0,
        "OpenProcess": open_process,
        "ReadProcessMemory": read_memory,
        "GetExitCodeProcess": exit_code,
        "CloseHandle": lambda h: calls["closed"].append(h) or 1,
    }.items():
        setattr(k, name, Function(fn))

    monkeypatch.setattr(trl.sys, "platform", "win32")
    monkeypatch.setattr(trl, "_kernel32", lambda: k)
    assert trl.find_game_pids() == [123]
    backend = trl.WindowsTRLMemoryBackend(123)
    assert calls["open"] == (0x1010, 0, 123)
    assert backend.attached and backend.module_base() == 0x400000
    assert backend.read_bytes(0x400000, 2) == b"MZ"
    assert backend.read_bytes(0x400010, 2) is None
    assert backend.read_bytes(0, 2) is None
    calls["exit"] = 0
    assert not backend.attached
    backend.close()
    assert 99 in calls["closed"]


def test_non_windows_without_game_still_reads_saves(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setattr(trl.sys, "platform", "linux")
    (tmp_path / "complete.dat").write_bytes(FULL.read_bytes())
    adapter = TombRaiderLegendAdapter(background=False)
    assert slugs(adapter.poll(extra_dirs=[str(tmp_path)])) == set(CATALOG)
    adapter.close()


@pytest.mark.parametrize("with_geometry", [False, True])
def test_watcher_wakes_early_for_live_unlock(env, monkeypatch, with_geometry):
    from unittest import mock
    import legacyachievements_watcher as w

    adapter, mem, _, _ = env
    adapter.poll_telemetry()
    watcher = w.MultiGameWatcher.__new__(w.MultiGameWatcher)
    watcher.cfg = {"auto_sync": False, "poll_seconds": 0.4}
    watcher.args = mock.Mock(no_sync=True, dry_run=False, config="")
    watcher.adapters = {7000: adapter}
    if with_geometry:
        geometry = mock.Mock()
        geometry._memory = object()
        geometry.has_pending.return_value = False
        geometry.poll_telemetry.return_value = []
        watcher.adapters[8400] = geometry
    watcher.exports = {}
    watcher.client = None
    watcher.sync_rules = mock.Mock()
    monkeypatch.setattr(w, "sync_live_catalogs", mock.Mock())
    watcher.save_state = {}
    for name in ("poll_saves", "capture_calibration", "reload_rules", "poll_processes", "poll_fear_live_bridges"):
        setattr(watcher, name, mock.Mock())
    watcher.lb1_memory = None
    watcher.toasts = mock.Mock()
    announced = []

    def announce(appid, slug, reason, sync=True):
        announced.append((appid, slug))
        w._stop_requested = True

    watcher.announce = announce
    for name in ("write_pid_file", "write_heartbeat", "remove_heartbeat", "remove_pid_file", "log"):
        monkeypatch.setattr(w, name, mock.Mock())
    monkeypatch.setattr(w, "stop_requested_by_file", lambda: False)
    monkeypatch.setattr(w.signal, "signal", lambda *args: None)
    monkeypatch.setattr(w.atexit, "register", lambda *args: None)
    monkeypatch.setattr(w, "_stop_requested", False)

    sleeps = []
    def fake_sleep(seconds):
        sleeps.append(seconds)
        assert seconds <= 0.025, "watcher waited for the normal polling interval"
        mem.set_record("bolivia", 0, 5)
        adapter._sample_live()
        if len(sleeps) > 5:
            w._stop_requested = True

    monkeypatch.setattr(w.time, "sleep", fake_sleep)
    # Keep the heartbeat thread from consuming the mocked sleep.
    class DummyThread:
        def __init__(self, *args, **kwargs):
            pass
        def start(self):
            pass
        def join(self, *args, **kwargs):
            pass
    monkeypatch.setattr(w.threading, "Thread", DummyThread)
    watcher.loop()
    assert announced == [(7000, "collected-5-bronze-rewards")]
    assert len(sleeps) == 1
