r"""Tomb Raider: Underworld (Steam AppID 8140) adapter.

Live WINMM bridge and read-only tru.exe memory tracking,
with Documents\Eidos\Tomb Raider - Underworld\*.TRUSave fallback.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import struct
import sys
import time
from pathlib import Path
from typing import Any

try:
    from .base import GameAdapter, find_steam_userdata_dirs
    from .saints_row_2_9480 import _find_module_base
except ImportError:  # pragma: no cover - standalone staging import fallback
    import importlib.util as _ilu
    _base_path = Path("/workspace/legacyachievements-millennium/legacyachievements/watcher/games/base.py")
    _spec = _ilu.spec_from_file_location("_la_games_base", _base_path)
    _mod = _ilu.module_from_spec(_spec)
    assert _spec and _spec.loader
    _spec.loader.exec_module(_mod)
    GameAdapter = _mod.GameAdapter
    find_steam_userdata_dirs = _mod.find_steam_userdata_dirs
    def _find_module_base(pid: int, module_name: str) -> int:
        return 0x00400000

try:
    from . import tru_bridge
except ImportError:  # standalone staging
    import importlib.util as _bridge_ilu
    _bridge_spec = _bridge_ilu.spec_from_file_location("_tru_bridge", Path(__file__).with_name("tru_bridge.py"))
    tru_bridge = _bridge_ilu.module_from_spec(_bridge_spec)
    assert _bridge_spec and _bridge_spec.loader
    _bridge_spec.loader.exec_module(tru_bridge)

APPID = 8140
RGMH_MAGIC = b"RGMH"
PAYLOAD_SIZE = 0x140028  # 1,310,760 bytes uncompressed save payload
PREFERRED_IMAGE_BASE = 0x00400000
READ_ONLY_ACCESS = 0x0010 | 0x0400

# Verified payload offsets inside the 0x140028-byte TRUSave payload
OFF_LEVEL_NAME = 0x000038
OFF_PROGRESS_MASK = 0x03EE38
OFF_PROGRESS_MASK_HI = 0x03EE3C
OFF_TREASURES_TOTAL = 0x03EEF8
OFF_TREASURES_REGIONS = 0x03EEFC  # 7 region u32s (Med, Thai, Manor, Mex, JanMayen, Andaman, Arctic)
OFF_TREASURES_MIRROR = 0x03EF34
OFF_RELICS_TOTAL = 0x03EF38
OFF_RELICS_REGIONS = 0x03EF3C     # 7 region u32s
OFF_RELICS_MIRROR = 0x03EF74
OFF_DIFFICULTY_SLIDERS = 0x03EFC0  # 6 u32 sliders (0=Easy, 1=Normal, 2=Master Survivalist)
OFF_DIFFICULTY_ASSISTS = 0x03EFD8  # u32 assist flags (0 on Master Survivalist, 257 on Normal)

# Verified completion bits in u32 @ 0x03EE38
BIT_MEDITERRANEAN_SEA = 1 << 3   # 0x0008
BIT_PROLOGUE = 1 << 4            # 0x0010
BIT_COASTAL_THAILAND = 1 << 5    # 0x0020
BIT_CROFT_MANOR = 1 << 6         # 0x0040
BIT_SOUTHERN_MEXICO = 1 << 7     # 0x0080
BIT_JAN_MAYEN = 1 << 8           # 0x0100
BIT_ANDAMAN_SEA = 1 << 9         # 0x0200
BIT_ARCTIC_SEA = 1 << 10         # 0x0400
BIT_MASTER_SURVIVALIST = 1 << 11 # 0x0800

ALL_SLUGS = (
    "prologue",
    "mediterranean-sea-expedition",
    "coastal-thailand-expedition",
    "croft-manor-expedition",
    "southern-mexico-expedition",
    "jan-mayen-island-expedition",
    "andaman-sea-expedition",
    "arctic-sea-expedition",
    "master-survivalist",
    "treasure-collector",
    "skilled-treasure-collector",
    "dedicated-treasure-collector",
    "master-treasure-collector",
    "relic-collector",
    "dedicated-relic-collector",
    "master-relic-collector",
    "climber",
    "master-climber",
    "weapons-expert",
    "weapons-master",
    "grenadier",
    "master-grenadier",
    "roadkiller",
    "master-roadkiller",
)

CHALLENGE_SLUGS = (
    "climber",
    "master-climber",
    "weapons-expert",
    "weapons-master",
    "grenadier",
    "master-grenadier",
    "roadkiller",
    "master-roadkiller",
)

# Steam tru.exe module-relative offsets (verified via TombRunners / Cadarev ASL v1.1.1)
STEAM_OFFSETS = {
    "loading": 0x00A7EE48,     # bool (u8)
    "level": 0x00A7F0C0,       # char[32]
    "control": 0x004AA838,     # bool (u8)
    "final_split": 0x005FCD78, # int32 (0 when smashing final stone plate)
    "x_coord": 0x006E4E24,     # float32
    "y_coord": 0x006E4E20,     # float32
}

LIVE_TRANSITIONS: dict[tuple[str, str], str] = {
    ("l3_main_hall", "l1_seatop"): "prologue",
    ("l1_cine_ship_sinking", "l2_cliffclimb"): "mediterranean-sea-expedition",
    ("l2_cliffclimb", "l3_caverns_start"): "coastal-thailand-expedition",
    ("l3_mansion_exterior_afterburn", "l4_trailstart"): "croft-manor-expedition",
    ("l4_ballcourt", "l5_startsnow"): "southern-mexico-expedition",
    ("l5_valaskjalf", "l6_ship_exterior"): "jan-mayen-island-expedition",
    ("l6_ship_natla_room", "l7_thin_ice"): "andaman-sea-expedition",
}


def parse_save_bytes(data: bytes) -> dict[str, Any]:
    """Decode a Tomb Raider: Underworld .TRUSave file (RGMH + 0x140028 payload)."""
    if len(data) < 0x2028 or data[:4] != RGMH_MAGIC:
        raise ValueError("not a valid RGMH TRUSave file")
    hdr_size = struct.unpack_from("<I", data, 0x08)[0]
    thumb_size = struct.unpack_from("<I", data, 0x14)[0]
    payload_offset = hdr_size + thumb_size
    if payload_offset < 0x28 or payload_offset + PAYLOAD_SIZE > len(data):
        raise ValueError(f"unexpected TRUSave payload bounds (offset={payload_offset:#x}, len={len(data)})")

    payload = data[payload_offset:payload_offset + PAYLOAD_SIZE]
    if len(payload) != PAYLOAD_SIZE:
        raise ValueError("truncated TRUSave payload")

    level_raw = payload[OFF_LEVEL_NAME:OFF_LEVEL_NAME + 48].split(b"\x00", 1)[0]
    level = level_raw.decode("ascii", errors="replace").strip()

    progress_mask, progress_mask_hi = struct.unpack_from("<II", payload, OFF_PROGRESS_MASK)
    treasures_total = struct.unpack_from("<I", payload, OFF_TREASURES_TOTAL)[0]
    treasures_regions = list(struct.unpack_from("<7I", payload, OFF_TREASURES_REGIONS))
    relics_total = struct.unpack_from("<I", payload, OFF_RELICS_TOTAL)[0]
    relics_regions = list(struct.unpack_from("<7I", payload, OFF_RELICS_REGIONS))
    difficulty_sliders = list(struct.unpack_from("<6I", payload, OFF_DIFFICULTY_SLIDERS))
    difficulty_assists = struct.unpack_from("<I", payload, OFF_DIFFICULTY_ASSISTS)[0]

    # Sanity bounds against corrupt / unrelated files
    if treasures_total > 179 or relics_total > 6:
        raise ValueError(f"out-of-range collectibles: treasures={treasures_total}, relics={relics_total}")

    is_hardest_settings = all(v == 2 for v in difficulty_sliders) and difficulty_assists == 0

    return {
        "level": level,
        "progress_mask": progress_mask,
        "progress_mask_hi": progress_mask_hi,
        "treasures_total": treasures_total,
        "treasures_regions": treasures_regions,
        "relics_total": relics_total,
        "relics_regions": relics_regions,
        "difficulty_sliders": difficulty_sliders,
        "difficulty_assists": difficulty_assists,
        "is_hardest_settings": is_hardest_settings,
    }


def evaluate_state(state: dict[str, Any]) -> dict[str, bool]:
    """Evaluate all 16 trackable achievements from a parsed TRUSave dict."""
    result = {slug: False for slug in ALL_SLUGS}
    if not state:
        return result

    mask = int(state.get("progress_mask", 0))
    treasures = int(state.get("treasures_total", 0))
    relics = int(state.get("relics_total", 0))
    hardest = bool(state.get("is_hardest_settings", False))

    result["prologue"] = bool(mask & BIT_PROLOGUE)
    result["mediterranean-sea-expedition"] = bool(mask & BIT_MEDITERRANEAN_SEA)
    result["coastal-thailand-expedition"] = bool(mask & BIT_COASTAL_THAILAND)
    result["croft-manor-expedition"] = bool(mask & BIT_CROFT_MANOR)
    result["southern-mexico-expedition"] = bool(mask & BIT_SOUTHERN_MEXICO)
    result["jan-mayen-island-expedition"] = bool(mask & BIT_JAN_MAYEN)
    result["andaman-sea-expedition"] = bool(mask & BIT_ANDAMAN_SEA)
    result["arctic-sea-expedition"] = bool(mask & BIT_ARCTIC_SEA)
    result["master-survivalist"] = bool(mask & BIT_MASTER_SURVIVALIST) or (
        bool(mask & BIT_ARCTIC_SEA) and hardest
    )

    result["treasure-collector"] = treasures >= 10
    result["skilled-treasure-collector"] = treasures >= 50
    result["dedicated-treasure-collector"] = treasures >= 100
    result["master-treasure-collector"] = treasures >= 179

    result["relic-collector"] = relics >= 1
    result["dedicated-relic-collector"] = relics >= 3
    result["master-relic-collector"] = relics >= 6
    return result


class MemoryReadError(RuntimeError):
    pass


def _valid_ptr(addr: int) -> bool:
    return 0x10000 <= addr < 0xFFF00000


def _find_pid(names: tuple[str, ...] = ("tru.exe",)) -> int | None:
    if sys.platform != "win32":
        return None
    k32 = ctypes.windll.kernel32
    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", ctypes.c_uint32),
                ("cntUsage", ctypes.c_uint32),
                ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32),
                ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_int32),
                ("dwFlags", ctypes.c_uint32),
                ("szExeFile", ctypes.c_wchar * 260),
            ]
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        wanted = {n.lower() for n in names}
        if k32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                if pe.szExeFile.lower() in wanted:
                    return int(pe.th32ProcessID)
                if not k32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        k32.CloseHandle(snap)
    return None


class WindowsTRUMemoryBackend:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.handle = None
        self._base = PREFERRED_IMAGE_BASE
        if sys.platform != "win32":
            return
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.ReadProcessMemory.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
        ]
        k32.ReadProcessMemory.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        self._k32 = k32
        self.handle = k32.OpenProcess(READ_ONLY_ACCESS, 0, self.pid)
        base = _find_module_base(self.pid, "tru.exe")
        if base:
            self._base = base

    @property
    def attached(self) -> bool:
        return bool(self.handle)

    def module_base(self) -> int:
        return self._base

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        if not self.handle or size <= 0 or not _valid_ptr(addr) or addr + size > 0x100000000:
            return None
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(
            ctypes.c_void_p(self.handle), ctypes.c_void_p(addr), buf,
            ctypes.c_size_t(size), ctypes.byref(n),
        )
        return buf.raw if ok and n.value == size else None

    def close(self) -> None:
        if self.handle and sys.platform == "win32":
            self._k32.CloseHandle(ctypes.c_void_p(self.handle))
        self.handle = None


class TombRaiderUnderworldMemoryPoller:
    """Read-only Steam tru.exe RAM poller for live expedition completion unlocks."""

    def __init__(self, backend: Any = None) -> None:
        self.backend = backend
        self._injected = backend is not None
        self._last_scan = -10.0
        self.reset()

    def reset(self) -> None:
        self._last_level: str = ""
        self._last_final_split: int | None = None
        self.latched: set[str] = set()

    def close(self) -> None:
        if self.backend is not None and not self._injected:
            self.backend.close()
        if not self._injected:
            self.backend = None
        self.reset()

    def _ensure(self) -> bool:
        if self.backend is not None:
            if self._injected or self.backend.attached:
                return True
            self.close()
        if sys.platform != "win32":
            return False
        now = time.monotonic()
        if now - self._last_scan < 2.0:
            return False
        self._last_scan = now
        pid = _find_pid()
        if pid is None:
            return False
        b = WindowsTRUMemoryBackend(pid)
        if not b.attached:
            b.close()
            return False
        self.backend = b
        return True

    def _read(self, addr: int, size: int) -> bytes:
        b = self.backend.read_bytes(addr, size)
        if b is None or len(b) != size:
            raise MemoryReadError(f"failed reading {size} bytes at {addr:#x}")
        return b

    def read_snapshot(self) -> dict[str, Any] | None:
        if not self._ensure():
            return None
        try:
            base = int(self.backend.module_base())
            lvl_bytes = self._read(base + STEAM_OFFSETS["level"], 32)
            level = lvl_bytes.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip().lower()
            loading = bool(self._read(base + STEAM_OFFSETS["loading"], 1)[0])
            final_split = struct.unpack("<i", self._read(base + STEAM_OFFSETS["final_split"], 4))[0]
            x_coord = struct.unpack("<f", self._read(base + STEAM_OFFSETS["x_coord"], 4))[0]
            y_coord = struct.unpack("<f", self._read(base + STEAM_OFFSETS["y_coord"], 4))[0]
            if not (math.isfinite(x_coord) and math.isfinite(y_coord)):
                return None
            return {
                "level": level,
                "loading": loading,
                "final_split": final_split,
                "x": x_coord,
                "y": y_coord,
            }
        except (MemoryReadError, struct.error, OSError):
            return None

    def process(self, snap: dict[str, Any]) -> set[str]:
        found: set[str] = set()
        level = str(snap.get("level", "")).lower()
        final_split = int(snap.get("final_split", 0))
        x = float(snap.get("x", 0.0))
        y = float(snap.get("y", 0.0))

        if self._last_level and level and level != self._last_level:
            slug = LIVE_TRANSITIONS.get((self._last_level, level))
            if slug:
                found.add(slug)

        if (
            level == "l7_yggdrasil_end"
            and -6300.0 < y < -4800.0
            and -4100.0 < x < -2200.0
            and final_split == 0
            and self._last_final_split is not None
            and self._last_final_split != 0
        ):
            found.add("arctic-sea-expedition")

        if level:
            self._last_level = level
        self._last_final_split = final_split
        self.latched.update(found)
        return set(self.latched)

    def poll(self) -> set[str]:
        snap = self.read_snapshot()
        if snap is None:
            return set()
        return self.process(snap)


LIVE_GAME_BLOCK_RVA = 0x00859264
LIVE_ARENA_RVA = 0x00859258
LIVE_TIMESTAMP = 0x4947E5D6
LIVE_IMAGE_SIZE = 0x00E8A000
LIVE_TEXT_RVA = 0x1000
LIVE_TEXT_SIZE = 0x43CC5F
LIVE_SIGNATURES = {
    "game_block_placement": [
        1917407,
        "a16492c5008b88900000008b90140100000fb780f4010000",
        True
    ],
    "reward_pickup": [
        1947329,
        "8b0d6492c50083c40c85948190ed03000f85a301000009948190ed0300",
        True
    ],
    "reward_kind": [
        1947440,
        "8b0e8b156492c500c1e104",
        True
    ],
    "difficulty": [
        3045136,
        "a16492c5008b8098ef0300c3",
        True
    ],
    "achievement_vtable": [
        4595948,
        "80bb7a00",
        False
    ]
}


def parse_live_game_block(head: bytes, dlc: bytes, stats: bytes) -> dict[str, Any] | None:
    """Decode the live game block. Its fields are save-payload offsets minus 0x28."""
    if len(head) != 0x90 or len(dlc) != 4 or len(stats) != 0x1A4:
        return None
    if struct.unpack_from("<I", head, 0)[0] != 0x01040A06:
        return None
    if struct.unpack_from("<H", head, 10)[0] != 0x0C2C or struct.unpack("<I", dlc)[0] != 0:
        return None
    raw_level = head[0x10:0x90].split(b"\x00", 1)[0]
    if any(c < 0x20 or c > 0x7E for c in raw_level):
        return None

    def at(off: int) -> int:
        return struct.unpack_from("<I", stats, off - 0x3EE10)[0]

    treasures, relics = at(0x3EED0), at(0x3EF10)
    tr = [at(0x3EED4 + 4 * i) for i in range(7)]
    rr = [at(0x3EF14 + 4 * i) for i in range(7)]
    if treasures > 179 or relics > 6:
        return None
    if sum(tr) != treasures or sum(rr) != relics:
        return None
    if at(0x3EF0C) != treasures or at(0x3EF4C) != relics:
        return None
    difficulty = [at(0x3EF98 + 4 * i) for i in range(6)]
    assists = at(0x3EFB0)
    return {
        "level": raw_level.decode("ascii"),
        "progress_mask": at(0x3EE10),
        "progress_mask_hi": at(0x3EE14),
        "treasures_total": treasures,
        "treasures_regions": tr,
        "relics_total": relics,
        "relics_regions": rr,
        "difficulty_sliders": difficulty,
        "difficulty_assists": assists,
        "is_hardest_settings": all(v == 2 for v in difficulty) and assists == 0,
    }


class TombRaiderUnderworldLiveStateReader:
    """Verified, read-only fallback for the live game block when the bridge is absent."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._backend: Any = None
        self._verified = False
        self._disabled = False
        self._last_check = -10.0

    def _verify(self, backend: Any) -> bool:
        base = int(backend.module_base())
        if base != PREFERRED_IMAGE_BASE:
            self._disabled = True
            return False
        dos = backend.read_bytes(base, 64)
        if not dos or len(dos) != 64 or dos[:2] != b"MZ":
            return False
        pe = struct.unpack_from("<I", dos, 0x3C)[0]
        if not 0 < pe <= 0x1000:
            self._disabled = True
            return False
        nt = backend.read_bytes(base + pe, 0x58)
        if not nt or len(nt) != 0x58:
            return False
        if (nt[:4] != b"PE\x00\x00" or struct.unpack_from("<H", nt, 4)[0] != 0x14C
                or struct.unpack_from("<I", nt, 8)[0] != LIVE_TIMESTAMP
                or struct.unpack_from("<H", nt, 24)[0] != 0x10B
                or struct.unpack_from("<I", nt, 0x50)[0] != LIVE_IMAGE_SIZE):
            self._disabled = True
            return False
        for rva, hx, _ in LIVE_SIGNATURES.values():
            want = bytes.fromhex(hx)
            if backend.read_bytes(base + rva, len(want)) != want:
                return False  # Steam may still be initializing the executable.
        text = backend.read_bytes(base + LIVE_TEXT_RVA, LIVE_TEXT_SIZE)
        if text is None or len(text) != LIVE_TEXT_SIZE:
            return False
        for rva, hx, code in LIVE_SIGNATURES.values():
            if not code:
                continue
            want = bytes.fromhex(hx)
            first = text.find(want)
            if first != rva - LIVE_TEXT_RVA or text.find(want, first + 1) != -1:
                self._disabled = True
                return False
        return True

    def read(self, backend: Any) -> dict[str, Any] | None:
        if backend is None:
            self.reset()
            return None
        if backend is not self._backend:
            self.reset()
            self._backend = backend
        try:
            if not self._verified:
                if self._disabled:
                    return None
                now = time.monotonic()
                if now - self._last_check < 2.0:
                    return None
                self._last_check = now
                self._verified = self._verify(backend)
                if not self._verified:
                    return None
            base = int(backend.module_base())

            def rd(addr: int, size: int) -> bytes:
                data = backend.read_bytes(addr, size)
                if data is None or len(data) != size:
                    raise MemoryReadError("live game state unavailable")
                return data

            block = struct.unpack("<I", rd(base + LIVE_GAME_BLOCK_RVA, 4))[0]
            arena = struct.unpack("<I", rd(base + LIVE_ARENA_RVA, 4))[0]
            if not _valid_ptr(block) or not _valid_ptr(arena) or block & 3:
                return None
            if struct.unpack("<I", rd(arena + 0x140000, 4))[0] != 0xDEADBEEF:
                return None
            a = (rd(block, 0x90), rd(block + 0x1A4, 4), rd(block + 0x3EE10, 0x1A4))
            b = (rd(block, 0x90), rd(block + 0x1A4, 4), rd(block + 0x3EE10, 0x1A4))
            if a != b or struct.unpack("<I", rd(base + LIVE_GAME_BLOCK_RVA, 4))[0] != block:
                return None
            return parse_live_game_block(*a)
        except (MemoryReadError, OSError, struct.error, ValueError):
            return None


def discover_save_dirs() -> list[Path]:
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    docs: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "Personal")
                if value:
                    docs.append(Path(os.path.expandvars(str(value))))
        except OSError:
            pass
    docs.extend([home / "Documents", home / "OneDrive" / "Documents", home / "My Documents"])
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(key):
            docs.append(Path(os.environ[key]) / "Documents")
    out = [d / "Eidos" / "Tomb Raider - Underworld" for d in docs]
    out.extend(find_steam_userdata_dirs(APPID))
    unique: list[Path] = []
    seen: set[str] = set()
    for p in out:
        k = str(p).lower()
        if k not in seen:
            seen.add(k)
            unique.append(p)
    return unique


class TombRaiderUnderworldAdapter(GameAdapter):
    appid = APPID
    title = "Tomb Raider: Underworld"
    short_name = "TR Underworld"
    process_names = ("tru.exe",)
    default_test_slug = "prologue"
    detection_status = "verified"

    def __init__(self, memory_backend: Any = None, bridge_path: str | Path | None = None) -> None:
        self.memory_poller = TombRaiderUnderworldMemoryPoller(memory_backend)
        self.live_reader = TombRaiderUnderworldLiveStateReader()
        self.bridge_path = Path(bridge_path) if bridge_path is not None else None
        self._read_default_bridge = memory_backend is None or bridge_path is not None
        self._announced: set[str] = set()
        self._auto_install_started = memory_backend is not None
        self.catalog = _load_catalog()

    def install_bridge(self, game_dir: str | Path | None = None) -> Path | None:
        return tru_bridge.ensure_bridge(game_dir)

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = super().save_dirs(extra_dirs)
        seen = {str(p).lower() for p in out}
        for p in discover_save_dirs():
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                out.append(p)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[tuple[float, Path]] = []
        seen: set[str] = set()
        for d in self.save_dirs(extra_dirs):
            try:
                if d.is_file():
                    entries = [d]
                elif d.is_dir():
                    entries = list(d.iterdir())
                else:
                    continue
            except OSError:
                continue
            for p in entries:
                try:
                    if p.suffix.lower() != ".trusave" or not p.is_file():
                        continue
                    st = p.stat()
                    key = str(p).lower()
                    if st.st_size < PAYLOAD_SIZE or key in seen:
                        continue
                    seen.add(key)
                    found.append((st.st_mtime, p))
                except OSError:
                    continue
        found.sort(key=lambda x: x[0], reverse=True)
        return [p for _, p in found]

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            return parse_save_bytes(data)
        except (ValueError, struct.error, IndexError):
            return None

    def _unlocks(self, slugs: Any, source: str) -> list[tuple[str, str]]:
        selected = set(slugs)
        out: list[tuple[str, str]] = []
        for slug in ALL_SLUGS:
            if slug in selected and slug not in self._announced:
                self._announced.add(slug)
                title = (self.catalog.get(slug) or {}).get("title", slug)
                out.append((slug, f"{title} [{source}]"))
        return out

    def read_bridge_doc(self) -> dict[str, Any] | None:
        return tru_bridge.read_live_state_doc(self.bridge_path)

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed:
            return []
        return self._unlocks((k for k, v in evaluate_state(parsed).items() if v), "save")

    def poll_telemetry(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        if sys.platform == "win32" and not self._auto_install_started:
            self._auto_install_started = True
            import threading
            threading.Thread(target=self.install_bridge, name="tru-bridge-install", daemon=True).start()
        if self._read_default_bridge:
            doc = self.read_bridge_doc()
            if doc is not None:
                found = set(doc["unlocked"]) & set(ALL_SLUGS)
                if doc["status"] == "active" and doc.get("state") is not None:
                    found.update(k for k, v in evaluate_state(doc["state"]).items() if v)
                out.extend(self._unlocks(found, "live"))
        transitions = self.memory_poller.poll()
        state = self.live_reader.read(self.memory_poller.backend)
        if state is not None:
            out.extend(self._unlocks((k for k, v in evaluate_state(state).items() if v), "live"))
        out.extend(self._unlocks(transitions, "live"))
        return out

    def close(self) -> None:
        self.memory_poller.close()
        self.live_reader.reset()

    def format_save(self, parsed: dict[str, Any]) -> str:
        return (
            f"[TR Underworld: level={parsed.get('level', '?')}, "
            f"{parsed.get('treasures_total', 0)}/179 treasures, "
            f"{parsed.get('relics_total', 0)}/6 relics, "
            f"mask={parsed.get('progress_mask', 0):#x}]"
        )


def _load_catalog() -> dict[str, dict[str, Any]]:
    candidates = [
        Path(__file__).resolve().parents[2] / "data" / "8140.json",
        Path("/cursor/stores/store-4dc6ceae-aacd-4042-8bf2-bf902d9be616/tr-underworld-8140/manifest.json"),
    ]
    for p in candidates:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return {a["slug"]: a for a in data.get("achievements", [])}
        except (OSError, ValueError, KeyError):
            continue
    return {}


TombRaiderUnderworldAdapter.catalog = _load_catalog()
