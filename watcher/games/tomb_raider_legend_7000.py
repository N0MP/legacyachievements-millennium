r"""Tomb Raider: Legend (Steam AppID 7000) live read-only memory achievement adapter with save-file fallback.

Save format (verified across 106 real PC .dat saves from 0% to 100% + Time Trials):
- Fixed binary size: 100,864 bytes (0x18A00)
- Save locations on Windows:
    %USERPROFILE%\Documents\Tomb Raider - Legend\autosave.dat
    %USERPROFILE%\Documents\Tomb Raider - Legend\Saved Games\*.dat
    %USERPROFILE%\Documents\Eidos\Tomb Raider - Legend\autosave.dat
    %USERPROFILE%\Documents\Eidos\Tomb Raider - Legend\Saved Games\*.dat
  (autosave.dat is updated automatically at every checkpoint, level finish, and Time Trial finish.)
- Header (0x0000..0x005F), mirrored verbatim at 0x0800..0x085F:
    0x0002 (u16): format magic 0x0C26
    0x0008 (u8):  overall completion percentage (0..100)
    0x0010 (str): current main-story level internal name (e.g. "bolivia1", "boliviaredux1")
- Global gameplay state:
    0x0872 (u16): difficulty (0 = Explorer, 1 = Adventurer, 2 = Tomb Raider)
- Per-level stats table at 0x0D40 (18 records x 24 bytes = 0x1B0, ending at 0x0EF0):
    Each 24-byte record at 0x0D40 + slot * 0x18:
      +0x00 (u8): Bronze rewards collected in this level
      +0x01 (u8): Silver rewards collected in this level
      +0x02 (u8): Gold rewards collected in this level
      +0x03 (u8): Level completed flag (0 or 1)
      +0x04 (u8): Time Trial completed flag (0 or 1)
      +0x05 (u8): Auxiliary completion flag (0 or 1)
      +0x08 (u32): Cumulative play time when level started (sec)
      +0x0C (u32): Replay / Time Trial timestamp (sec)
      +0x10 (u32): Level completion time (sec)
      +0x14 (u32): Best Time Trial time (sec)
    Slots:
      1 = Bolivia (0x0D58)       [10B, 5S, 1G]
      2 = Croft Manor (0x0D70)   [16B, 10S, 1G] (no Time Trial)
      3 = Peru (0x0D88)          [8B, 2S, 1G]
      5 = Tokyo (0x0DB8)         [6B, 4S, 1G]
      6 = Ghana (0x0DD0)         [5B, 4S, 1G]
      8 = Kazakhstan (0x0E00)    [5B, 3S, 1G]
      9 = England (0x0E18)       [9B, 5S, 1G]
      11 = Nepal (0x0E48)        [9B, 6S, 1G]
      12 = Bolivia Redux (0x0E60)[0B, 0S, 0G]
- 0x0EF0 (u16): total collected reward ID count (invariant: equals sum of all B+S+G = up to 115).

Live memory (verified from trl.exe disassembly):
    trl.exe + 0xD3F854 -> live gameplay state (VA 0x113F854)
    Live offset = corresponding .dat offset - 0x800.
    trl.exe + 0xD397C4 -> checkpoint copy, which can lag behind live gameplay.
    0xCC0A54 (bool):     isLoading
    0xD59318 (char[12]): current level name
    0xB14A40 (float):    boss health
"""

from __future__ import annotations

import atexit
import ctypes
import os
import struct
import sys
import threading
import time
import weakref
from pathlib import Path
from typing import Any, Callable

try:
    if __package__:
        from .base import GameAdapter
    else:
        from legacyachievements.watcher.games.base import GameAdapter
except ImportError:
    # Standalone staging fallback when imported outside the package
    class GameAdapter:  # type: ignore[no-redef]
        appid: int = 0
        title: str = ""
        short_name: str = ""
        process_names: tuple[str, ...] = ()
        default_test_slug: str = ""
        catalog: dict[str, dict[str, Any]] = {}
        detection_status: str = "scaffold"

        def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
            out: list[Path] = []
            seen: set[str] = set()
            for raw in extra_dirs or []:
                p = Path(os.path.expandvars(str(raw)))
                key = str(p).lower()
                if key not in seen:
                    seen.add(key)
                    out.append(p)
            return out


SAVE_SIZE = 100_864
SAVE_MAGIC = 0x0C26
LEVEL_TABLE_OFFSET = 0x0D40
LEVEL_RECORD_SIZE = 0x18
LEVEL_RECORD_COUNT = 18
DIFFICULTY_OFFSET = 0x0872
REWARD_COUNT_OFFSET = 0x0EF0

DIFFICULTY_NAMES = {
    0: "Explorer",
    1: "Adventurer",
    2: "Tomb Raider",
}

LEVEL_SLOTS: dict[str, int] = {
    "bolivia": 1,
    "croft_manor": 2,
    "peru": 3,
    "tokyo": 5,
    "ghana": 6,
    "kazakhstan": 8,
    "england": 9,
    "nepal": 11,
    "bolivia_redux": 12,
}

TIME_TRIAL_LEVELS: tuple[str, ...] = (
    "bolivia",
    "peru",
    "tokyo",
    "ghana",
    "kazakhstan",
    "england",
    "nepal",
    "bolivia_redux",
)

# Verified trl.exe RAM offsets (Steam / retail PC)
TRL_RAM_OFFSETS = {
    "is_loading": 0xCC0A54,
    "level_name": 0xD59318,
    "boss_health": 0xB14A40,
}

CATALOG: dict[str, dict[str, Any]] = {
    "collected-5-bronze-rewards": {
        "title": "Collected 5 Bronze Rewards",
        "description": "Collect 5 common Bronze Rewards. Rewards can be found at any point in the game.",
        "points": 10,
        "category": "Collectibles",
    },
    "collected-35-bronze-rewards": {
        "title": "Collected 35 Bronze Rewards",
        "description": "Collect 35 common Bronze Rewards. Rewards can be found at any point in the game.",
        "points": 15,
        "category": "Collectibles",
    },
    "collected-60-bronze-rewards": {
        "title": "Collected 60 Bronze Rewards",
        "description": "Collect 60 common Bronze Rewards. Rewards can be found at any point in the game.",
        "points": 20,
        "category": "Collectibles",
    },
    "collected-15-silver-rewards": {
        "title": "Collected 15 Silver Rewards",
        "description": "Collect 15 precious Silver Rewards. Rewards can be found at any point in the game.",
        "points": 25,
        "category": "Collectibles",
    },
    "collected-30-silver-rewards": {
        "title": "Collected 30 Silver Rewards",
        "description": "Collect 30 precious Silver Rewards. Rewards can be found at any point in the game.",
        "points": 35,
        "category": "Collectibles",
    },
    "collected-5-gold-rewards": {
        "title": "Collected 5 Gold Rewards",
        "description": "Collect 5 rare Gold Rewards. Rewards can be found at any point in the game.",
        "points": 50,
        "category": "Collectibles",
    },
    "completed-bolivia": {
        "title": "Completed Bolivia",
        "description": 'Complete the level "Bolivia - Tiwanaku".',
        "points": 50,
        "category": "Progression",
    },
    "completed-peru": {
        "title": "Completed Peru",
        "description": 'Complete the level "Peru - Return to Paraiso".',
        "points": 50,
        "category": "Progression",
    },
    "completed-tokyo": {
        "title": "Completed Tokyo",
        "description": 'Complete the level "Tokyo - Meeting with Takamoto".',
        "points": 50,
        "category": "Progression",
    },
    "completed-ghana": {
        "title": "Completed Ghana",
        "description": 'Complete the level "Ghana - Pursuing James Rutland".',
        "points": 50,
        "category": "Progression",
    },
    "completed-kazakhstan": {
        "title": "Completed Kazakhstan",
        "description": 'Complete the level "Kazakhstan - Project Carbonek".',
        "points": 75,
        "category": "Progression",
    },
    "completed-england": {
        "title": "Completed England",
        "description": 'Complete the level "England - King Arthur\'s Tomb?".',
        "points": 75,
        "category": "Progression",
    },
    "completed-nepal": {
        "title": "Completed Nepal",
        "description": 'Complete the level "Nepal - The Ghalali Key".',
        "points": 75,
        "category": "Progression",
    },
    "complete-the-adventure": {
        "title": "Complete the adventure",
        "description": "Complete the Tomb Raider: Legend adventure, at Explorer or Adventurer difficulty.",
        "points": 125,
        "category": "Completion",
    },
    "complete-the-hard-adventure": {
        "title": "Complete the hard adventure",
        "description": 'Complete the Tomb Raider: Legend adventure with the difficulty level set to "Tomb Raider."',
        "points": 175,
        "category": "Completion",
    },
    "completed-bolivia-time-trial": {
        "title": "Completed Bolivia Time Trial",
        "description": "Complete the Bolivia Level while in Time Trial mode.",
        "points": 10,
        "category": "Challenge",
    },
    "completed-peru-time-trial": {
        "title": "Completed Peru Time Trial",
        "description": "Complete the Peru Level while in Time Trial mode.",
        "points": 10,
        "category": "Challenge",
    },
    "completed-tokyo-time-trial": {
        "title": "Completed Tokyo Time Trial",
        "description": "Complete the Tokyo Level while in Time Trial mode.",
        "points": 10,
        "category": "Challenge",
    },
    "completed-ghana-time-trial": {
        "title": "Completed Ghana Time Trial",
        "description": "Complete the Ghana Level while in Time Trial mode.",
        "points": 10,
        "category": "Challenge",
    },
    "completed-kazakhstan-time-trial": {
        "title": "Completed Kazakhstan Time Trial",
        "description": "Complete the Kazakhstan Level while in Time Trial mode.",
        "points": 10,
        "category": "Challenge",
    },
    "completed-england-time-trial": {
        "title": "Completed England Time Trial",
        "description": "Complete the England Level while in Time Trial mode.",
        "points": 10,
        "category": "Challenge",
    },
    "completed-nepal-time-trial": {
        "title": "Completed Nepal Time Trial",
        "description": "Complete the Nepal Level while in Time Trial mode.",
        "points": 10,
        "category": "Challenge",
    },
    "completed-all-time-trials": {
        "title": "Completed all Time Trials",
        "description": "Complete all levels while in Time Trial mode.",
        "points": 50,
        "category": "Challenge",
    },
}



# ---------------------------------------------------------------------------
# Read-only live memory tracking
# ---------------------------------------------------------------------------

PREFERRED_IMAGE_BASE = 0x400000
PE_TIMESTAMP = 0x446CAB36
PE_IMAGE_SIZE = 0x01176000
TEXT_RVA = 0x1000
TEXT_SIZE = 0x00AFB63C

LIVE_STATE_PTR_RVA = 0xD3F854       # VA 0x113F854: live gameplay state
PRIMARY_STATE_PTR_RVA = 0xD397C0    # VA 0x11397C0: allocation backing live state
CHECKPOINT_STATE_PTR_RVA = 0xD397C4 # VA 0x11397C4: checkpoint copy (not used for live unlocks)
LIVE_STATE_SIZE = 0x18000
LIVE_SENTINEL_OFFSET = 0x17FFC
LIVE_SENTINEL = 0xDEADBEEF
LIVE_PREFIX_SIZE = 0x6F2
LIVE_LEVEL_TABLE_OFFSET = LEVEL_TABLE_OFFSET - 0x800       # 0x540
LIVE_DIFFICULTY_OFFSET = DIFFICULTY_OFFSET - 0x800         # 0x72
LIVE_REWARD_COUNT_OFFSET = REWARD_COUNT_OFFSET - 0x800     # 0x6F0
LIVE_POLL_INTERVAL = 0.025
PROCESS_SCAN_INTERVAL = 1.0
SAVE_FALLBACK_INTERVAL = 1.0
READ_ONLY_ACCESS = 0x0010 | 0x1000  # PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION

# Unique byte patterns verified in the supplied trl.exe. These are read only;
# no instructions in the game are patched.
LIVE_AOBS: dict[str, tuple[int, str]] = {
    "live_pointer": (0x1BDD70, "8B 0D 54 F8 13 01 66 8B 41 0E 66 85 C0 0F BF C0 75 04 0F BF 41 0C C3"),
    "live_pointer_init": (0x1BDDB5, "C7 06 EF BE AD DE 33 DB 89 15 54 F8 13 01 B9 A0 01 00 00 BF 40 91 13 01 F3 AB 8B 0D C4 97 13 01"),
    "bronze_reward": (0x64D80, "51 A1 54 F8 13 01 85 C0 74 74"),
    "bronze_increment": (0x64DAF, "8B 0D 54 F8 13 01 8D 84 76 A8 00 00 00 C1 E0 03 FE 04 08 8B 0D 54 F8 13 01"),
    "silver_reward": (0x64E2F, "8B 0D 54 F8 13 01 8D 04 76 C1 E0 03 FE 84 08 41 05 00 00 8B 0D 54 F8 13 01 0F B6 94 08 41 05 00 00"),
    "gold_reward": (0x64EBF, "8B 0D 54 F8 13 01 8D 04 76 C1 E0 03 FE 84 08 42 05 00 00 8B 0D 54 F8 13 01 0F B6 94 08 42 05 00 00"),
    "level_complete": (0x1C0AC0, "8B 0D 54 F8 13 01 66 83 79 0E 00 53 BB 01 00 00 00 75 27 0F BF 41 0C 8D 04 40 88 9C C1 43 05 00 00"),
    "time_trial_complete": (0x1C0BB1, "A1 54 F8 13 01 66 8B 48 0E 66 85 C9 74 29 0F BF C9 8D 0C 49 88 9C C8 44 05 00 00 8B 15 54 F8 13 01"),
    "difficulty": (0x528B0, "D9 44 24 04 56 8B 35 54 F8 13 01 E8 04 26 A9 00 66 83 7E 0E 00 74 19"),
    "difficulty_write": (0x528E0, "66 89 46 72 A1 54 F8 13 01 66 8B 48 72 8B 15 58 F8 13 01 66 89 4A 72 5E C3"),
    "checkpoint_copy": (0x1C0A37, "A1 C4 97 13 01 56 8B 35 C0 97 13 01 57 B9 00 60 00 00 8B F8 F3 A5"),
    "reward_pickup": (0x654C0, "8B 15 54 F8 13 01 85 D2 8B 4C 24 04 8B 81 C4 01 00 00 0F 84 84 00 00 00 83 38 11 75 7F"),
}

TRL_RAM_OFFSETS.update(
    {
        "live_state_ptr": LIVE_STATE_PTR_RVA,
        "primary_state_ptr": PRIMARY_STATE_PTR_RVA,
        "checkpoint_state_ptr": CHECKPOINT_STATE_PTR_RVA,
    }
)


def _valid_ptr(addr: int, size: int = 1) -> bool:
    return 0x10000 <= addr and size > 0 and addr + size <= 0x100000000


def _read_exact(backend: Any, addr: int, size: int) -> bytes | None:
    if not _valid_ptr(addr, size):
        return None
    data = backend.read_bytes(addr, size)
    if data is None or len(data) != size:
        return None
    return bytes(data)


def verify_live_binary(backend: Any) -> str:
    """Return 'ok', 'unreadable' (retry), or 'mismatch' (do not track this process)."""
    base = int(backend.module_base())
    dos = _read_exact(backend, base, 0x40)
    if dos is None:
        return "unreadable"
    if dos[:2] != b"MZ":
        return "mismatch"
    pe = struct.unpack_from("<I", dos, 0x3C)[0]
    if not 0x40 <= pe <= 0xF00:
        return "mismatch"
    hdr = _read_exact(backend, base + pe, 0x58)
    if hdr is None:
        return "unreadable"
    if hdr[:4] != b"PE\x00\x00":
        return "mismatch"
    machine = struct.unpack_from("<H", hdr, 4)[0]
    timestamp = struct.unpack_from("<I", hdr, 8)[0]
    optional_magic = struct.unpack_from("<H", hdr, 24)[0]
    image_size = struct.unpack_from("<I", hdr, 24 + 56)[0]
    if (machine, timestamp, optional_magic, image_size) != (
        0x14C, PE_TIMESTAMP, 0x10B, PE_IMAGE_SIZE
    ):
        return "mismatch"
    # The executable has no relocations; its code uses absolute addresses.
    if base != PREFERRED_IMAGE_BASE:
        return "mismatch"

    patterns = {name: (rva, bytes.fromhex(aob)) for name, (rva, aob) in LIVE_AOBS.items()}
    for rva, pattern in patterns.values():
        actual = _read_exact(backend, base + rva, len(pattern))
        if actual is None:
            return "unreadable"
        if actual != pattern:
            return "mismatch"

    # Confirm uniqueness in the loaded code section once per attachment.
    counts = {name: 0 for name in patterns}
    overlap = max(len(p) for _, p in patterns.values()) - 1
    chunk_size = 1024 * 1024
    tail = b""
    for offset in range(0, TEXT_SIZE, chunk_size):
        size = min(chunk_size, TEXT_SIZE - offset)
        chunk = _read_exact(backend, base + TEXT_RVA + offset, size)
        if chunk is None:
            return "unreadable"
        block = tail + chunk
        block_start = TEXT_RVA + offset - len(tail)
        for name, (rva, pattern) in patterns.items():
            pos = block.find(pattern)
            while pos >= 0:
                # Ignore matches wholly contained in the previous tail.
                if pos + len(pattern) > len(tail):
                    counts[name] += 1
                    if counts[name] > 1 or block_start + pos != rva:
                        return "mismatch"
                pos = block.find(pattern, pos + 1)
        tail = block[-overlap:]
    return "ok" if all(c == 1 for c in counts.values()) else "mismatch"


def _kernel32() -> Any:
    k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    vp = ctypes.c_void_p
    u32 = ctypes.c_uint32
    k.CreateToolhelp32Snapshot.argtypes = [u32, u32]
    k.CreateToolhelp32Snapshot.restype = vp
    k.OpenProcess.argtypes = [u32, ctypes.c_int, u32]
    k.OpenProcess.restype = vp
    k.ReadProcessMemory.argtypes = [vp, vp, vp, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k.ReadProcessMemory.restype = ctypes.c_int
    k.GetExitCodeProcess.argtypes = [vp, ctypes.POINTER(u32)]
    k.GetExitCodeProcess.restype = ctypes.c_int
    k.CloseHandle.argtypes = [vp]
    k.CloseHandle.restype = ctypes.c_int
    return k


def _snapshot_entries(flags: int, pid: int, entry_type: Any, first: str, following: str) -> list[Any]:
    k = _kernel32()
    snap = None
    for _ in range(3):
        snap = k.CreateToolhelp32Snapshot(flags, pid)
        if snap and snap != ctypes.c_void_p(-1).value:
            break
        snap = None
    if not snap:
        return []
    try:
        first_fn = getattr(k, first)
        next_fn = getattr(k, following)
        for fn in (first_fn, next_fn):
            fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(entry_type)]
            fn.restype = ctypes.c_int
        entry = entry_type()
        entry.dwSize = ctypes.sizeof(entry_type)
        out = []
        ok = first_fn(snap, ctypes.byref(entry))
        while ok:
            copied = entry_type()
            ctypes.memmove(ctypes.byref(copied), ctypes.byref(entry), ctypes.sizeof(entry_type))
            out.append(copied)
            ok = next_fn(snap, ctypes.byref(entry))
        return out
    finally:
        k.CloseHandle(snap)


def find_game_pids() -> list[int]:
    if sys.platform != "win32":
        return []

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32),
            ("cntUsage", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_uint32),
            ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32),
            ("pcPriClassBase", ctypes.c_int32),
            ("dwFlags", ctypes.c_uint32),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    entries = _snapshot_entries(0x2, 0, ProcessEntry, "Process32FirstW", "Process32NextW")
    found: list[int] = []
    for name in ("trl.exe", "tr7.exe"):
        for e in entries:
            if e.szExeFile.lower() == name:
                found.append(int(e.th32ProcessID))
    return found


class WindowsTRLMemoryBackend:
    """Windows process handle opened exclusively for reading."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)
        self.handle = None
        self._base = 0
        if sys.platform != "win32":
            return
        self._k32 = _kernel32()
        self.handle = self._k32.OpenProcess(READ_ONLY_ACCESS, 0, self.pid)
        if not self.handle:
            self.handle = None
            return

        class ModuleEntry(ctypes.Structure):
            _fields_ = [
                ("dwSize", ctypes.c_uint32),
                ("th32ModuleID", ctypes.c_uint32),
                ("th32ProcessID", ctypes.c_uint32),
                ("GlblcntUsage", ctypes.c_uint32),
                ("ProccntUsage", ctypes.c_uint32),
                ("modBaseAddr", ctypes.c_void_p),
                ("modBaseSize", ctypes.c_uint32),
                ("hModule", ctypes.c_void_p),
                ("szModule", ctypes.c_wchar * 256),
                ("szExePath", ctypes.c_wchar * 260),
            ]

        try:
            for m in _snapshot_entries(
                0x8 | 0x10, self.pid, ModuleEntry, "Module32FirstW", "Module32NextW"
            ):
                if m.szModule.lower() in ("trl.exe", "tr7.exe"):
                    self._base = int(m.modBaseAddr or 0)
                    break
        except Exception:
            self.close()
            raise
        if not self._base:
            self.close()

    @property
    def attached(self) -> bool:
        if not self.handle:
            return False
        code = ctypes.c_uint32()
        return bool(self._k32.GetExitCodeProcess(self.handle, ctypes.byref(code))) and code.value == 259

    def module_base(self) -> int:
        return self._base

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        if not self.handle or not _valid_ptr(addr, size):
            return None
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(
            self.handle, ctypes.c_void_p(addr), buf, size, ctypes.byref(n)
        )
        return buf.raw if ok and n.value == size else None

    def close(self) -> None:
        if self.handle:
            self._k32.CloseHandle(self.handle)
        self.handle = None

def _achievement_fields(data: bytes) -> tuple[bytes, ...]:
    fields = [data[2:4], data[8:9], data[0x0C:0x10],
              data[LIVE_DIFFICULTY_OFFSET:LIVE_DIFFICULTY_OFFSET + 2],
              data[LIVE_REWARD_COUNT_OFFSET:LIVE_REWARD_COUNT_OFFSET + 2]]
    for slot in LEVEL_SLOTS.values():
        off = LIVE_LEVEL_TABLE_OFFSET + slot * LEVEL_RECORD_SIZE
        fields.append(data[off:off + 6])
    return tuple(fields)


class TombRaiderLegendAdapter(GameAdapter):
    appid = 7000
    title = "Tomb Raider: Legend"
    short_name = "trl"
    process_names = ("trl.exe", "tr7.exe")
    default_test_slug = "collected-5-bronze-rewards"
    catalog = CATALOG
    detection_status = "verified"

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        candidates: list[Path] = []
        userprofile = os.environ.get("USERPROFILE", "")
        if userprofile:
            docs_roots = [
                Path(userprofile) / "Documents",
                Path(userprofile) / "OneDrive" / "Documents",
            ]
            for docs in docs_roots:
                candidates.extend(
                    [
                        docs / "Tomb Raider - Legend",
                        docs / "Tomb Raider - Legend" / "Saved Games",
                        docs / "Eidos" / "Tomb Raider - Legend",
                        docs / "Eidos" / "Tomb Raider - Legend" / "Saved Games",
                    ]
                )
        for raw in extra_dirs or []:
            candidates.append(Path(os.path.expandvars(str(raw))))

        out: list[Path] = []
        seen: set[str] = set()
        for p in candidates:
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                out.append(p)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        files: list[Path] = []
        seen: set[str] = set()
        for d in self.save_dirs(extra_dirs):
            if not d.is_dir():
                continue
            try:
                for p in sorted(d.glob("*.dat")):
                    if not p.is_file():
                        continue
                    if p.name.lower() == "profile.dat":
                        continue
                    key = str(p.resolve()).lower()
                    if key not in seen:
                        seen.add(key)
                        files.append(p)
            except OSError:
                continue
        return files

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        if len(data) != SAVE_SIZE:
            return None
        magic = struct.unpack_from("<H", data, 0x0002)[0]
        if magic != SAVE_MAGIC:
            return None
        # Header (0x0000..0x005F) is mirrored at 0x0800..0x085F
        if data[:0x60] != data[0x0800:0x0860]:
            return None

        return self._decode_state(data, 0x800)

    def _decode_state(self, data: bytes, shift: int) -> dict[str, Any]:
        completion_pct = data[shift + 0x0008]
        current_level = data[shift + 0x0010 : shift + 0x0024].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
        difficulty = struct.unpack_from("<H", data, shift + DIFFICULTY_OFFSET - 0x800)[0]
        rewards_list_count = struct.unpack_from("<H", data, shift + REWARD_COUNT_OFFSET - 0x800)[0]

        levels: dict[str, dict[str, int | bool]] = {}
        total_bronze = 0
        total_silver = 0
        total_gold = 0

        for name, slot in LEVEL_SLOTS.items():
            off = shift + LEVEL_TABLE_OFFSET - 0x800 + slot * LEVEL_RECORD_SIZE
            bronze, silver, gold, completed, time_trial, flag5 = data[off : off + 6]
            start_time, tt_stamp, level_time, tt_best = struct.unpack_from("<4I", data, off + 8)
            total_bronze += bronze
            total_silver += silver
            total_gold += gold
            levels[name] = {
                "bronze": bronze,
                "silver": silver,
                "gold": gold,
                "completed": completed == 1,
                "time_trial": time_trial == 1,
                "flag5": flag5,
                "start_time_sec": start_time,
                "tt_timestamp_sec": tt_stamp,
                "level_time_sec": level_time,
                "time_trial_sec": tt_best,
            }

        completed_levels = [k for k, v in levels.items() if v["completed"]]
        completed_time_trials = [k for k in TIME_TRIAL_LEVELS if levels[k]["time_trial"]]

        return {
            "completion_pct": completion_pct,
            "current_level": current_level,
            "difficulty": difficulty,
            "difficulty_name": DIFFICULTY_NAMES.get(difficulty, f"Unknown({difficulty})"),
            "total_bronze": total_bronze,
            "total_silver": total_silver,
            "total_gold": total_gold,
            "total_rewards": total_bronze + total_silver + total_gold,
            "rewards_list_count": rewards_list_count,
            "levels": levels,
            "completed_levels": completed_levels,
            "completed_time_trials": completed_time_trials,
            "all_time_trials_completed": len(completed_time_trials) == len(TIME_TRIAL_LEVELS),
        }

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        unlocks: list[tuple[str, str]] = []
        levels: dict[str, dict[str, Any]] = parsed["levels"]
        bronze = int(parsed["total_bronze"])
        silver = int(parsed["total_silver"])
        gold = int(parsed["total_gold"])
        difficulty = int(parsed["difficulty"])

        # Bronze / Silver / Gold Rewards
        for threshold, slug in (
            (5, "collected-5-bronze-rewards"),
            (35, "collected-35-bronze-rewards"),
            (60, "collected-60-bronze-rewards"),
        ):
            if bronze >= threshold:
                unlocks.append((slug, f"Bronze rewards={bronze} (>= {threshold})"))

        for threshold, slug in (
            (15, "collected-15-silver-rewards"),
            (30, "collected-30-silver-rewards"),
        ):
            if silver >= threshold:
                unlocks.append((slug, f"Silver rewards={silver} (>= {threshold})"))

        if gold >= 5:
            unlocks.append(("collected-5-gold-rewards", f"Gold rewards={gold} (>= 5)"))

        # Main level completions
        for level_key, slug in (
            ("bolivia", "completed-bolivia"),
            ("peru", "completed-peru"),
            ("tokyo", "completed-tokyo"),
            ("ghana", "completed-ghana"),
            ("kazakhstan", "completed-kazakhstan"),
            ("england", "completed-england"),
            ("nepal", "completed-nepal"),
        ):
            if levels[level_key]["completed"]:
                unlocks.append((slug, f"Level {level_key} completed flag=1"))

        # Adventure completion (Bolivia Redux completed)
        if levels["bolivia_redux"]["completed"]:
            unlocks.append(
                (
                    "complete-the-adventure",
                    f"Bolivia Redux completed (difficulty={parsed['difficulty_name']})",
                )
            )
            if difficulty >= 2:
                unlocks.append(
                    (
                        "complete-the-hard-adventure",
                        f"Bolivia Redux completed on Tomb Raider difficulty (diff={difficulty})",
                    )
                )

        # Individual Time Trials
        for level_key, slug in (
            ("bolivia", "completed-bolivia-time-trial"),
            ("peru", "completed-peru-time-trial"),
            ("tokyo", "completed-tokyo-time-trial"),
            ("ghana", "completed-ghana-time-trial"),
            ("kazakhstan", "completed-kazakhstan-time-trial"),
            ("england", "completed-england-time-trial"),
            ("nepal", "completed-nepal-time-trial"),
        ):
            if levels[level_key]["time_trial"]:
                unlocks.append((slug, f"Time Trial {level_key} flag=1"))

        # All 8 Time Trials (including Bolivia Redux)
        if parsed["all_time_trials_completed"]:
            unlocks.append(("completed-all-time-trials", "All 8 level Time Trials completed"))

        return unlocks

    def format_save(self, parsed: dict[str, Any]) -> str:
        return (
            f"pct={parsed['completion_pct']}% lvl={parsed['current_level']} "
            f"diff={parsed['difficulty_name']} "
            f"rewards={parsed['total_bronze']}B/{parsed['total_silver']}S/{parsed['total_gold']}G "
            f"completed={len(parsed['completed_levels'])}/9 "
            f"time_trials={len(parsed['completed_time_trials'])}/8"
        )

    # ----- Live tracking and save fallback -----

    def __init__(
        self,
        memory_backend: Any = None,
        *,
        background: bool | None = None,
        extra_save_dirs: list[str] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._backend = memory_backend
        self._fixed_backend = memory_backend is not None
        self._background = (sys.platform == "win32" and memory_backend is None) if background is None else background
        self._extra_save_dirs = list(extra_save_dirs or [])
        self._clock = clock
        self._verification: str | None = None
        self._last_process_scan = float("-inf")
        self._last_verify = float("-inf")
        self._last_save_scan = float("-inf")
        self._save_cache: dict[str, tuple[tuple[int, int, int], list[tuple[str, str]]]] = {}
        self._pending: dict[str, str] = {}
        self._emitted: set[str] = set()
        self.last_live_state: dict[str, Any] | None = None
        self.live_status = "not attached"
        if sys.platform == "win32" and memory_backend is None:
            ref = weakref.ref(self)

            def cleanup() -> None:
                obj = ref()
                if obj is not None:
                    obj.close()

            atexit.register(cleanup)

    def parse_live_state(self, data: bytes) -> dict[str, Any] | None:
        """Decode the first 0x6F2 bytes of the live gameplay structure."""
        if len(data) < LIVE_PREFIX_SIZE:
            return None
        magic = struct.unpack_from("<H", data, 2)[0]
        # A new game has magic 0 until the first checkpoint (0x5BF496).
        if magic not in (0, SAVE_MAGIC):
            return None
        difficulty = struct.unpack_from("<H", data, LIVE_DIFFICULTY_OFFSET)[0]
        if difficulty not in DIFFICULTY_NAMES or data[8] > 100:
            return None
        level_id, time_trial_id = struct.unpack_from("<hh", data, 0x0C)
        if not (-1 <= level_id < LEVEL_RECORD_COUNT and -1 <= time_trial_id < LEVEL_RECORD_COUNT):
            return None
        for slot in LEVEL_SLOTS.values():
            off = LIVE_LEVEL_TABLE_OFFSET + slot * LEVEL_RECORD_SIZE
            if any(flag not in (0, 1) for flag in data[off + 3 : off + 6]):
                return None
        parsed = self._decode_state(data, 0)
        # Pickup registers the reward ID before incrementing its per-level counter.
        # Reject the brief intermediate state and retry on the next sample.
        if parsed["total_rewards"] != parsed["rewards_list_count"]:
            return None
        parsed["level_id"] = level_id
        parsed["time_trial_level_id"] = time_trial_id
        parsed["active_level_id"] = time_trial_id if time_trial_id else level_id
        parsed["in_time_trial"] = time_trial_id != 0
        return parsed

    def _detach(self) -> None:
        if self._backend is not None and not self._fixed_backend:
            self._backend.close()
            self._backend = None
        self._verification = None
        self.last_live_state = None

    def _ensure_live(self) -> bool:
        now = self._clock()
        if self._backend is not None and not self._fixed_backend and not self._backend.attached:
            self._detach()
            self._last_process_scan = float("-inf")
            self.live_status = "game exited"
        if self._backend is None:
            if sys.platform != "win32":
                self.live_status = "not attached"
                return False
            if now - self._last_process_scan < PROCESS_SCAN_INTERVAL:
                return False
            self._last_process_scan = now
            for pid in find_game_pids():
                backend = WindowsTRLMemoryBackend(pid)
                if backend.attached:
                    self._backend = backend
                    self._verification = None
                    break
                backend.close()
            if self._backend is None:
                self.live_status = "not attached"
                return False

        if self._verification != "ok":
            retry = 10.0 if self._verification == "mismatch" else PROCESS_SCAN_INTERVAL
            if self._verification is not None and now - self._last_verify < retry:
                return False
            self._last_verify = now
            self._verification = verify_live_binary(self._backend)
            if self._verification != "ok":
                self.live_status = f"binary {self._verification}"
                self.last_live_state = None
                return False
        return True

    def read_live_state(self) -> dict[str, Any] | None:
        """Read a consistent snapshot of live gameplay without writing to the game."""
        with self._lock:
            if not self._ensure_live():
                return None
            backend = self._backend
            base = int(backend.module_base())

            def pointers() -> tuple[int, int] | None:
                live = _read_exact(backend, base + LIVE_STATE_PTR_RVA, 4)
                primary = _read_exact(backend, base + PRIMARY_STATE_PTR_RVA, 4)
                if live is None or primary is None:
                    return None
                return struct.unpack("<I", live)[0], struct.unpack("<I", primary)[0]

            self.last_live_state = None
            self.live_status = "waiting for live state"
            for _ in range(3):
                ptrs = pointers()
                if ptrs is None:
                    return None
                ptr, primary = ptrs
                if ptr != primary or not _valid_ptr(ptr, LIVE_STATE_SIZE):
                    return None
                first = _read_exact(backend, ptr, LIVE_PREFIX_SIZE)
                second = _read_exact(backend, ptr, LIVE_PREFIX_SIZE)
                sentinel = _read_exact(backend, ptr + LIVE_SENTINEL_OFFSET, 4)
                if first is None or second is None or sentinel is None:
                    return None
                if struct.unpack("<I", sentinel)[0] != LIVE_SENTINEL:
                    return None
                if pointers() != ptrs:
                    continue
                if _achievement_fields(first) != _achievement_fields(second):
                    continue
                parsed = self.parse_live_state(second)
                if parsed is None:
                    continue
                self.last_live_state = parsed
                self.live_status = "live"
                return parsed
            return None

    def _queue(self, unlocks: list[tuple[str, str]], source: str) -> None:
        for slug, reason in unlocks:
            if slug in CATALOG and slug not in self._emitted and slug not in self._pending:
                self._pending[slug] = f"{reason} [{source}]"

    def _sample_live(self) -> dict[str, Any] | None:
        with self._lock:
            parsed = self.read_live_state()
            if parsed is not None:
                self._queue(self.evaluate_save_unlocks(parsed), "live memory")
            return parsed

    def _scan_fallback_saves(self, extra_dirs: list[str] | None = None, force: bool = False) -> None:
        now = self._clock()
        if not force and now - self._last_save_scan < SAVE_FALLBACK_INTERVAL:
            return
        self._last_save_scan = now
        dirs = self._extra_save_dirs + list(extra_dirs or [])
        seen: set[str] = set()
        for path in self.list_save_files(dirs):
            key = str(path)
            seen.add(key)
            try:
                st = path.stat()
                sig = (st.st_size, st.st_mtime_ns, st.st_ctime_ns)
                cached = self._save_cache.get(key)
                if cached is not None and cached[0] == sig:
                    unlocks = cached[1]
                else:
                    if st.st_size != SAVE_SIZE:
                        self._save_cache.pop(key, None)
                        continue
                    parsed = self.parse_save(path.read_bytes())
                    if parsed is None:
                        self._save_cache.pop(key, None)
                        continue
                    unlocks = self.evaluate_save_unlocks(parsed)
                    self._save_cache[key] = (sig, unlocks)
                self._queue(unlocks, f"save fallback: {path.name}")
            except OSError:
                self._save_cache.pop(key, None)
                continue
        for key in list(self._save_cache):
            if key not in seen:
                del self._save_cache[key]

    def _run_background(self) -> None:
        try:
            while not self._stop.wait(LIVE_POLL_INTERVAL):
                with self._lock:
                    if self._stop.is_set():
                        break
                    try:
                        self._sample_live()
                    except (OSError, ValueError, struct.error):
                        self.last_live_state = None
                        self.live_status = "read error"
                    if self._backend is None:
                        break
        finally:
            with self._lock:
                if self._thread is threading.current_thread():
                    self._thread = None

    def poll_telemetry(self) -> list[tuple[str, str]]:
        """Entry point called by the LegacyAchievements watcher."""
        return self.poll()

    def poll(self, extra_dirs: list[str] | None = None) -> list[tuple[str, str]]:
        with self._lock:
            live = self._sample_live()
            if live is None:
                self._scan_fallback_saves(extra_dirs, force=extra_dirs is not None)
            if (
                self._background
                and self._backend is not None
                and (self._thread is None or not self._thread.is_alive())
            ):
                self._stop.clear()
                self._thread = threading.Thread(
                    target=self._run_background, name="trl-live-memory", daemon=True
                )
                self._thread.start()
            out = [(slug, self._pending[slug]) for slug in CATALOG if slug in self._pending]
            self._pending.clear()
            self._emitted.update(slug for slug, _ in out)
            return out

    def has_pending(self) -> bool:
        with self._lock:
            return bool(self._pending)

    def close(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with self._lock:
            self._thread = None
            if self._backend is not None:
                self._backend.close()
            if not self._fixed_backend:
                self._backend = None
            self._verification = None
            self.last_live_state = None
            self.live_status = "closed"


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Watch Tomb Raider: Legend achievements live.")
    parser.add_argument("--save-dir", action="append", default=[])
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    watcher = TombRaiderLegendAdapter(extra_save_dirs=args.save_dir)
    try:
        while True:
            for achievement, why in watcher.poll():
                print(f"{CATALOG[achievement]['title']}: {why}", flush=True)
            if args.once:
                break
            time.sleep(LIVE_POLL_INTERVAL)
    except KeyboardInterrupt:
        pass
    finally:
        watcher.close()
