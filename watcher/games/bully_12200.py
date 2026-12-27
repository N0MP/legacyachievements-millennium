r"""Bully: Scholarship Edition (Steam AppID 12200) adapter.

Read-only parser for Documents\Bully Scholarship Edition\BullyFile* saves and
a read-only Bully.exe (v1.200) memory poller for live mid-gameplay unlocks.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import re
import struct
import sys
from pathlib import Path
from typing import Any

from .base import GameAdapter

APPID = 12200
SAVE_SIZE = 0x56F4
SAVE_VERSION = 0x15
MISSION_CAPACITY = 510
LAYOUT = (
    (0x000C, 3, 0x016C), (0x0178, 1, 0x0144), (0x02BC, 1, 0x00BC),
    (0x0378, 1, 0x018C), (0x0504, 1, 0x0028), (0x052C, 1, 0x0C84),
    (0x11B0, 2, 0x1D8C), (0x2F3C, 1, 0x05BC), (0x34F8, 1, 0x021C),
    (0x3714, 2, 0x0D10), (0x4424, 1, 0x0094), (0x44B8, 2, 0x00C0),
    (0x4578, 1, 0x03EC), (0x4964, 1, 0x0078), (0x49DC, 1, 0x0330),
    (0x4D0C, 1, 0x019C), (0x4EA8, 2, 0x004C),
)

BIKE_RACES = tuple(range(50, 64))
GO_KARTS = tuple(range(203, 211))
CARNIVAL = (199, 200, 201, 202)  # High Striker, Strike Out, Shooting Range, Splish Splash
# PC v1.200 and the autosplitter place the six paid lawn jobs at 249-254.
LAWN_JOBS = tuple(range(249, 255))
CLASSES = tuple(
    list(range(128, 133)) + list(range(134, 139)) + list(range(145, 160))
    + list(range(161, 166)) + list(range(172, 177)) + list(range(178, 183))
    + list(range(184, 189)) + list(range(190, 195))
)
CHAPTER_TRANSITIONS = {1: 33, 2: 69, 3: 91, 4: 105}
STORY_MISSIONS = (4, 5, 6, 8, 9, 10, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 26, 30, 31, 32, 39, 40, 43, 44, 45, 46, 47, 48, 49, 64, 65, 66, 67, 68, 72, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 92, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 118, 119, 120, 121, 122, 123, 124, 125,)
FLOAT_STATS = frozenset(range(5, 12))
# The game clock runs 60 times faster than real time; the curfew counter stores
# real milliseconds. Five in-game hours are therefore five real minutes.
CURFEW_MS = 5 * 60 * 1000

STAT_RULES = {
    "after_hours": (156, CURFEW_MS),
    "green_thumbs_up": (38, 50),
    "casanova": (129, 25),
    "eggsellent": (22, 25),
    "kickin_the_balls": (43, 100),
    "watch_your_step": (78, 25),
    "down_for_the_count": (198, 200),
    "soda_licious": (194, 100),
    "skate_pro": (6, 50000),
    "smart_mouth": (197, 100),
    "smell_ya_later": (75, 50),
    "skidmark": (32, 50),
    "glass_dismissed": (238, 300),
    "marathon": (5, 100000),
    "the_wheel_deal": (49, 200),
    "tour_de_bullworth": (7, 100000),
    "over_the_rainbow": (132, 20),
}
ARCADE = {218: 1010, 224: 69900, 221: 333}  # ConSumo, Nut Shots, Monkey Fling


def _load_catalog() -> dict[str, dict[str, Any]]:
    p = Path(__file__).resolve().parents[2] / "data" / "12200.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


CATALOG = _load_catalog()


def checksum(data: bytes) -> int:
    h = 0
    for c in reversed(data[4:]):
        h = ((h << 4) + c) & 0xFFFFFFFF
        g = h & 0x0F000000
        if g:
            h ^= (g >> 24) ^ g
    return h


def decode_stats(raw: bytes) -> list[int | float]:
    out: list[int | float] = []
    for i in range(260):
        if i in FLOAT_STATS:
            v = struct.unpack_from("<f", raw, 4 * i)[0]
            if not math.isfinite(v) or v < 0 or v > 1e9:
                raise ValueError(f"Invalid distance statistic {i}")
            out.append(v)
        else:
            v = struct.unpack_from("<i", raw, 4 * i)[0]
            out.append(v)
    return out


def _validate_stats(stats: list[int | float]) -> None:
    for i in list(v[0] for v in STAT_RULES.values()) + list(ARCADE):
        if stats[i] < 0:
            raise ValueError(f"Negative statistic {i}")


def parse_save_bytes(data: bytes) -> dict[str, Any]:
    if len(data) != SAVE_SIZE:
        raise ValueError(f"Unexpected Bully save size: {len(data)}")
    stored, version, size = struct.unpack_from("<III", data, 0)
    if version != SAVE_VERSION or size != SAVE_SIZE:
        raise ValueError("Unsupported Bully save header")
    if checksum(data) != stored:
        raise ValueError("Bully save checksum mismatch")
    for off, typ, length in LAYOUT:
        if struct.unpack_from("<II", data, off) != (typ, length):
            raise ValueError(f"Unexpected Bully save block at {off:#x}")
    if struct.unpack_from("<I", data, 0x534)[0] != MISSION_CAPACITY:
        raise ValueError("Unexpected mission capacity")
    if struct.unpack_from("<II", data, 0x2F44) != (260, 38):
        raise ValueError("Unexpected statistics layout")
    if struct.unpack_from("<I", data, 0x4D14)[0] != 50:
        raise ValueError("Unexpected errand layout")
    if struct.unpack_from("<I", data, 0x4EB0)[0] != 21:
        raise ValueError("Unexpected mini-objective layout")
    if struct.unpack_from("<I", data, 0x11BC)[0] != 375:
        raise ValueError("Unexpected clothing layout")
    chapter = data[0x75]
    if chapter > 5:
        raise ValueError("Invalid chapter")
    stats = decode_stats(data[0x2F4C:0x2F4C + 260 * 4])
    _validate_stats(stats)
    clothing = struct.unpack_from("<I", data, 0x1DC8)[0]
    if clothing > 375:
        raise ValueError("Invalid clothing count")
    return {
        "checksum_ok": True,
        "chapter": chapter,
        "missions": [struct.unpack_from("<HHH", data, 0x53C + 6 * i) for i in range(MISSION_CAPACITY)],
        "stats": stats,
        "errands": [struct.unpack_from("<HH", data, 0x4D18 + 4 * i) for i in range(50)],
        "clothing": clothing,
        "objectives": list(data[0x4EB4:0x4EB4 + 21]),
        "completion": None,
        "playtime": data[0x68:0x70].hex(),
    }


def read_file_table(path: Path) -> bytes | None:
    try:
        p = path.parent / "FileTableBully"
        if p.is_file() and p.stat().st_size <= 65536:
            return p.read_bytes()
    except OSError:
        pass
    return None


def apply_file_table(state: dict[str, Any], path: Path, table: bytes | None = None) -> dict[str, Any]:
    """Attach the load-menu completion percentage if it belongs to this save."""
    state["completion"] = None
    m = re.fullmatch(r"BullyFile(\d+)", path.name, re.I)
    if not m:
        return state
    if table is None:
        table = read_file_table(path)
    if not table or len(table) < 4 or struct.unpack_from("<I", table, 0)[0] != 1:
        return state
    slot = int(m.group(1))
    off = 4 + 56 * (slot - 1)
    if slot < 1 or off + 56 > len(table):
        return state
    completion, chapter = struct.unpack_from("<fI", table, off)
    if table[off + 16:off + 24].hex() != state.get("playtime") or chapter != state.get("chapter"):
        return state
    if math.isfinite(completion) and 0 <= completion <= 100.01:
        state["completion"] = float(completion)
    return state


def evaluate_state(s: dict[str, Any]) -> dict[str, bool]:
    missions = s["missions"]
    stats = s["stats"]

    def done(i: int) -> bool:
        return i < len(missions) and missions[i][1] > 0

    def count(ids: tuple[int, ...]) -> int:
        return sum(1 for i in ids if done(i))

    def all_done(ids: tuple[int, ...]) -> bool:
        return all(done(i) for i in ids)

    r: dict[str, bool] = {slug: stats[i] >= threshold for slug, (i, threshold) in STAT_RULES.items()}
    r["dual_nebula"] = all(stats[i] >= threshold for i, threshold in ARCADE.items())
    karts = count(GO_KARTS)
    r["speed_freak"] = karts >= 4
    r["pole_position"] = karts == 8
    errands = sum(1 for _, success in s["errands"] if success > 0)
    r["helping_hand"] = errands >= 10
    r["little_angel"] = errands >= 20
    r["mommas_boy"] = errands >= 30
    classes = count(CLASSES)
    r["keener"] = classes >= 3
    r["teachers_pet"] = classes >= 6
    r["boy_genius"] = classes >= 9
    # The official requirement is only to play each carnival game once.
    r["its_all_in_the_wrists"] = all(
        i < len(missions) and (missions[i][0] > 0 or missions[i][1] > 0) for i in CARNIVAL
    )
    r["the_champion"] = all_done(BIKE_RACES)
    r["green_thumb"] = all_done(LAWN_JOBS)
    r["black_white_read_all_over"] = done(41) and missions[42][1] >= 4
    chapter = s.get("chapter", 0)
    for n, slug in enumerate(("freshman", "sophomore", "junior", "senior"), 1):
        r[slug] = chapter >= n or done(CHAPTER_TRANSITIONS[n])
    r["sharp_dressed_man"] = s["clothing"] >= 250
    r["graduate"] = done(125) or done(126)
    r["mission_accomplished"] = r["graduate"] and all_done(STORY_MISSIONS)

    completion = s.get("completion")
    if completion is not None:
        r["perfectionist"] = completion >= 100.0
    else:
        # Completion is calculated by the game and is not stored in the save body.
        # Without matching load-menu metadata, require every major completion category.
        obj = s.get("objectives") or [0] * 21
        r["perfectionist"] = bool(
            r["mission_accomplished"]
            and all_done(CLASSES)
            and r["the_champion"] and r["pole_position"]
            and r["green_thumb"] and r["black_white_read_all_over"]
            and errands >= 30
            and s["clothing"] >= 330
            and all_done(CARNIVAL)
            and all_done((196, 197, 198))
            and all_done((34, 35, 36, 37))
            and all(obj[i] for i in (5, 6, 13, 14, 18))
            and r["dual_nebula"]
        )
    order = list(CATALOG) if CATALOG else list(r)
    return {slug: bool(r[slug]) for slug in order}


# ---------------------------------------------------------------------------
# Read-only live memory (Bully.exe v1.200)
# ---------------------------------------------------------------------------
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
READ_ONLY_ACCESS = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
PREFERRED_IMAGE_BASE = 0x00400000

VA_MISSION_MANAGER = 0x020C3CA0
VA_MISSION_POINTER = VA_MISSION_MANAGER + 0x688   # 0x020C4328
VA_MISSION_COUNT = VA_MISSION_MANAGER + 0x744     # 0x020C43E4
VA_STATS = 0x00C1A338
VA_ERRANDS = 0x00C1B094
VA_OBJECTIVES = 0x00C1B15C
VA_CLOTHING_MANAGER = 0x020C5F70
VA_CLOTHING_COUNT = VA_CLOTHING_MANAGER + 0xC00
VA_LOADING = 0x00BF3E34

# SilentPatchBully uses this instruction to identify v1.200.
VERSION_SIGNATURES = (
    (0x00860C6B, bytes.fromhex("c745fcfeffffff")),
)
VA_TIME_CODE = 0x0045A6CC
TIME_CODE_ORIGINAL = bytes.fromhex("013540a3c100")


def _valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x00010000 <= addr < 0xFFFE0000


class BullyMemoryBackend:
    def read_bytes(self, addr: int, size: int) -> bytes | None:
        raise NotImplementedError

    def module_base(self) -> int:
        return PREFERRED_IMAGE_BASE

    def close(self) -> None:
        pass

    @property
    def attached(self) -> bool:
        return True


class WindowsBullyMemoryBackend(BullyMemoryBackend):
    """Strictly read-only Windows backend (access mask 0x0410)."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)
        self.handle: int | None = None
        self._base = PREFERRED_IMAGE_BASE
        if sys.platform != "win32":
            return
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.ReadProcessMemory.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k32.ReadProcessMemory.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        self._k32 = k32
        h = k32.OpenProcess(READ_ONLY_ACCESS, 0, self.pid)
        self.handle = int(h) if h else None
        base = _find_module_base(self.pid, "bully.exe")
        if base:
            self._base = base

    @property
    def attached(self) -> bool:
        return bool(self.handle)

    def module_base(self) -> int:
        return self._base

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        if not self.handle or size <= 0 or not _valid_ptr(addr):
            return None
        buf = ctypes.create_string_buffer(size)
        nread = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(ctypes.c_void_p(self.handle), ctypes.c_void_p(addr), buf, ctypes.c_size_t(size), ctypes.byref(nread))
        if not ok or nread.value != size:
            return None
        return buf.raw

    def close(self) -> None:
        if self.handle and sys.platform == "win32":
            try:
                self._k32.CloseHandle(ctypes.c_void_p(self.handle))
            except Exception:
                pass
            self.handle = None


def _find_bully_pid() -> int | None:
    if sys.platform != "win32":
        return None
    k32 = ctypes.windll.kernel32

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
            ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", ctypes.c_uint32), ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32), ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if str(pe.szExeFile).lower() == "bully.exe":
                return int(pe.th32ProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return None


def _find_module_base(pid: int, module_name: str) -> int | None:
    if sys.platform != "win32":
        return None
    k32 = ctypes.windll.kernel32

    class MODULEENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("th32ModuleID", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
            ("GlblcntUsage", ctypes.c_uint32), ("ProccntUsage", ctypes.c_uint32), ("modBaseAddr", ctypes.c_void_p),
            ("modBaseSize", ctypes.c_uint32), ("hModule", ctypes.c_void_p), ("szModule", ctypes.c_wchar * 256),
            ("szExePath", ctypes.c_wchar * 260),
        ]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        me = MODULEENTRY32W()
        me.dwSize = ctypes.sizeof(MODULEENTRY32W)
        ok = k32.Module32FirstW(snap, ctypes.byref(me))
        while ok:
            if str(me.szModule).lower() == module_name:
                return int(me.modBaseAddr or 0) or None
            ok = k32.Module32NextW(snap, ctypes.byref(me))
    finally:
        k32.CloseHandle(snap)
    return None


class BullyMemoryPoller:
    def __init__(self, backend: BullyMemoryBackend | None = None) -> None:
        self.backend = backend
        self._injected = backend is not None
        self.last_error = ""

    def close(self) -> None:
        if self.backend is not None:
            self.backend.close()
        if not self._injected:
            self.backend = None

    def _ensure_backend(self) -> BullyMemoryBackend | None:
        if self._injected:
            return self.backend
        if self.backend is not None:
            if self.backend.attached and self.backend.read_bytes(self.backend.module_base(), 2) == b"MZ":
                return self.backend
            self.close()
        pid = _find_bully_pid()
        if pid is None:
            return None
        be = WindowsBullyMemoryBackend(pid)
        if not be.attached:
            be.close()
            return None
        self.backend = be
        return be

    def read_snapshot(self) -> dict[str, Any] | None:
        self.last_error = ""
        try:
            be = self._ensure_backend()
            if be is None:
                self.last_error = "Bully.exe is not running"
                return None
            delta = be.module_base() - PREFERRED_IMAGE_BASE

            def read(addr: int, size: int) -> bytes:
                data = be.read_bytes(addr, size)
                if data is None or len(data) != size:
                    raise ValueError(f"Unreadable memory at {addr:#x}")
                return data

            def va(addr: int, size: int) -> bytes:
                return read(addr + delta, size)

            def u32(addr: int) -> int:
                return struct.unpack("<I", va(addr, 4))[0]

            base = be.module_base()
            dos = read(base, 64)
            if dos[:2] != b"MZ":
                raise ValueError("Invalid executable header")
            pe_off = struct.unpack_from("<I", dos, 0x3C)[0]
            if not 0x40 <= pe_off <= 0x1000:
                raise ValueError("Invalid PE offset")
            pe = read(base + pe_off, 6)
            if pe != b"PE\0\0\x4c\x01":
                raise ValueError("Unsupported executable format")
            for addr, expected in VERSION_SIGNATURES:
                if va(addr, len(expected)) != expected:
                    raise ValueError("Unsupported Bully.exe version")
            # LiveSplit may patch the timer instruction with a jump; both are known.
            timer = va(VA_TIME_CODE, 6)
            if timer != TIME_CODE_ORIGINAL and timer[:1] != b"\xe9":
                raise ValueError("Unexpected Bully.exe timer code")
            if va(VA_LOADING, 1)[0] != 0:
                raise ValueError("Game is loading")

            ptr = u32(VA_MISSION_POINTER)
            count = u32(VA_MISSION_COUNT)
            if not _valid_ptr(ptr) or not 263 <= count <= MISSION_CAPACITY:
                raise ValueError("Mission manager is not initialized")

            raw_missions = read(ptr, count * 6)
            missions = [struct.unpack_from("<HHH", raw_missions, 6 * i) for i in range(count)]
            if any(flags & ~0xFF for _, _, flags in missions):
                raise ValueError("Invalid mission flags")
            stats = decode_stats(va(VA_STATS, 260 * 4))
            _validate_stats(stats)
            if stats[2] <= 0:
                raise ValueError("No active game")
            err_raw = va(VA_ERRANDS, 200)
            errands = [struct.unpack_from("<HH", err_raw, 4 * i) for i in range(50)]
            clothing = u32(VA_CLOTHING_COUNT)
            if clothing > 375:
                raise ValueError("Invalid clothing count")
            objectives = list(va(VA_OBJECTIVES, 21))
            if any(v > 1 for v in objectives):
                raise ValueError("Invalid mini-objective flags")
            if u32(VA_MISSION_POINTER) != ptr or u32(VA_MISSION_COUNT) != count or va(VA_LOADING, 1)[0] != 0:
                raise ValueError("Game state changed during read")
            return {
                "chapter": 0,
                "missions": missions,
                "stats": stats,
                "errands": errands,
                "clothing": clothing,
                "objectives": objectives,
                "completion": None,
            }
        except (ValueError, OSError, struct.error) as exc:
            self.last_error = str(exc)
            return None


class BullyAdapter(GameAdapter):
    """Adapter for Bully: Scholarship Edition (12200)."""

    appid = APPID
    title = "Bully: Scholarship Edition"
    short_name = "Bully"
    process_names = ("bully.exe",)
    default_test_slug = "freshman"
    catalog = CATALOG
    detection_status = "verified"

    def __init__(self, memory_backend: BullyMemoryBackend | None = None) -> None:
        self.memory_poller = BullyMemoryPoller(backend=memory_backend)
        self._announced: set[str] = set()
        self._paths: dict[str, Path] = {}
        self._cache: dict[str, tuple[tuple[int, int], str, dict[str, Any] | None]] = {}
        self._pending: dict[str, dict[str, Any]] = {}

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = super().save_dirs(extra_dirs)
        home = Path(os.environ.get("USERPROFILE") or Path.home())
        candidates = [home / "Documents" / "Bully Scholarship Edition"]
        for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            od = os.environ.get(key)
            if od:
                candidates.append(Path(od) / "Documents" / "Bully Scholarship Edition")
        candidates.append(home / "OneDrive" / "Documents" / "Bully Scholarship Edition")
        seen = {str(p).lower() for p in out}
        for p in candidates:
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                out.append(p)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[tuple[float, Path]] = []
        seen: set[str] = set()
        for d in self.save_dirs(extra_dirs):
            try:
                if not d.is_dir():
                    continue
                entries = list(d.iterdir())
            except OSError:
                continue
            for p in entries:
                if not re.fullmatch(r"BullyFile\d+", p.name, re.I):
                    continue
                try:
                    if not p.is_file():
                        continue
                    st = p.stat()
                    key = str(p).lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    sig = (st.st_mtime_ns, st.st_size)
                    cached = self._cache.get(str(p))
                    if cached is None or cached[0] != sig:
                        if st.st_size != SAVE_SIZE:
                            cached = (sig, "", None)
                        else:
                            data = p.read_bytes()
                            digest = hashlib.sha256(data).hexdigest()
                            try:
                                parsed = parse_save_bytes(data)
                            except (ValueError, struct.error):
                                parsed = None
                            cached = (sig, digest, parsed)
                        self._cache[str(p)] = cached
                    if cached[1]:
                        self._paths[cached[1]] = p
                    if cached[2] is not None:
                        state = dict(cached[2])
                        apply_file_table(state, p)
                        self._pending[str(p)] = state
                    found.append((st.st_mtime, p))
                except OSError:
                    continue
        found.sort(key=lambda t: t[0], reverse=True)
        return [p for _, p in found]

    def load_save_file(self, path: Path) -> dict[str, Any]:
        path = Path(path)
        return apply_file_table(parse_save_bytes(path.read_bytes()), path)

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            parsed = parse_save_bytes(data)
        except (ValueError, struct.error):
            return None
        p = self._paths.get(hashlib.sha256(data).hexdigest())
        if p is not None:
            apply_file_table(parsed, p)
        return parsed

    def _unlocks(self, state: dict[str, Any], source: str) -> list[tuple[str, str]]:
        out = []
        for slug, ok in evaluate_state(state).items():
            if ok and slug not in self._announced:
                self._announced.add(slug)
                title = (CATALOG.get(slug) or {}).get("title", slug)
                out.append((slug, f"{title} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        return self._unlocks(parsed, "save")

    def poll_telemetry(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        # The game can write FileTableBully after the save itself.
        if "perfectionist" not in self._announced:
            for name, state in list(self._pending.items()):
                p = Path(name)
                table = read_file_table(p)
                if table:
                    refreshed = apply_file_table(dict(state), p, table)
                    if refreshed.get("completion") is not None and refreshed["completion"] >= 100:
                        if evaluate_state(refreshed)["perfectionist"]:
                            self._announced.add("perfectionist")
                            title = (CATALOG.get("perfectionist") or {}).get("title", "Perfectionist")
                            out.append(("perfectionist", f"{title} [save] ({p.name})"))
                            break
        try:
            snap = self.memory_poller.read_snapshot()
        except Exception:
            snap = None
        if snap is not None:
            out.extend(self._unlocks(snap, "live"))
        return out

    def format_save(self, parsed: dict[str, Any]) -> str:
        chapter = int(parsed.get("chapter", 0))
        label = f"Chapter {chapter + 1}" if chapter < 5 else "Endless Summer"
        comp = parsed.get("completion")
        suffix = f", {comp:.1f}% complete" if comp is not None else ""
        return f"[bully save] {label}{suffix}"
