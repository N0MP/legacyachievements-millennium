r"""Mirror's Edge (Steam AppID 17410) adapter.

Read-only parser for Documents\EA Games\Mirror's Edge\TdGame\Savefiles\*.dat,
plus a read-only MirrorsEdge.exe memory poller for live mid-gameplay unlocks.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import struct
import sys
import time
from pathlib import Path
from typing import Any

from .base import GameAdapter, find_steam_userdata_dirs
from .saints_row_2_9480 import _find_module_base

APPID = 17410
SAVE_SIZE = 0x8B60B0
PROFILE_DESC = 0x530
PROFILE_OFFSET = 0x8B5010
PROFILE_CAPACITY = 4000
PREFERRED_IMAGE_BASE = 0x00400000
READ_ONLY_ACCESS = 0x0010 | 0x0400

STORY_MAPS = (
    "tutorial_p", "edge_p", "escape_p", "stormdrain_p", "cranes_p", "subway_p",
    "mall_p", "factory_p", "boat_p", "convoy_p", "scraper_p",
)
STORY_SLUGS = (
    "back-on-the-job", "prologue-complete",
    *(f"chapter-{i}-complete" for i in range(1, 9)),
    "thats-a-wrap",
)
SPEEDRUN_SLUGS = ("prologue-speedrun", *(f"chapter-{i}-speedrun" for i in range(1, 10)))
# DefaultGame.ini [LR_STRETCH0..9 UIDataProvider_TdLevelRaceStretch]
SPEEDRUN_TARGETS = (180, 360, 660, 480, 540, 540, 420, 480, 480, 360)

PROFILE_IDS = (
    250, 251, 252, 253, 255, 256, 257, 300, 302, 303, 350, 351, 352, 353,
    400, 401, 402, *range(501, 550), 700, 701, 900, 901, 1000, 1001, 1002, 1003,
    *range(902, 909), 1020, 1150, 1151, 1152, *range(1200, 1234),
    1260, 1261, 1262, 1263, 1300, 26,
)
PROFILE_ID_SET = frozenset(PROFILE_IDS)
PRIVATE_IDS = frozenset((700, 701))


def _expected_type(sid: int) -> int:
    if sid in (700, 701, 900, 901):
        return 4
    if 1200 <= sid <= 1233:
        return 6
    return 1


def lzo1x_decompress(src: bytes, expected_len: int) -> bytes:
    """Decompress a raw LZO1X stream using only the Python standard library."""
    if not isinstance(expected_len, int) or not 0 <= expected_len <= 1024 * 1024:
        raise ValueError("invalid LZO1X output size")
    src = bytes(src)
    n = len(src)
    out = bytearray()
    ip = 0

    def byte() -> int:
        nonlocal ip
        if ip >= n:
            raise ValueError("truncated LZO1X stream")
        v = src[ip]
        ip += 1
        return v

    def extend(base: int) -> int:
        total = base
        while True:
            v = byte()
            if v:
                return total + v
            total += 255
            if total > expected_len + 255:
                raise ValueError("LZO1X length exceeds output size")

    def literals(count: int) -> None:
        nonlocal ip
        if ip + count > n or len(out) + count > expected_len:
            raise ValueError("LZO1X literal run out of bounds")
        out.extend(src[ip:ip + count])
        ip += count

    # state 0: next token starts a literal run or a match
    # state 1-3: that many trailing literals followed the previous match
    # state 4: previous token was a literal run of 4 or more
    state = 0
    first = byte()
    if first > 17:
        count = first - 17
        literals(count)
        state = count if count < 4 else 4
    else:
        ip = 0

    while True:
        t = byte()
        if t < 16:
            if state == 0:
                count = (extend(15) if t == 0 else t) + 3
                literals(count)
                state = 4
                continue
            if state < 4:
                dist = 1 + (t >> 2) + (byte() << 2)
                length = 2
            else:
                dist = 1 + 2048 + (t >> 2) + (byte() << 2)
                length = 3
            trailing = t & 3
        elif t < 32:
            length = t & 7
            if length == 0:
                length = extend(7)
            length += 2
            v = byte() | (byte() << 8)
            dist = 16384 + ((t & 8) << 11) + (v >> 2)
            trailing = v & 3
            if dist == 16384:
                if len(out) != expected_len:
                    raise ValueError("LZO1X output size mismatch")
                if ip != n:
                    raise ValueError("trailing data after LZO1X stream")
                return bytes(out)
        elif t < 64:
            length = t & 31
            if length == 0:
                length = extend(31)
            length += 2
            v = byte() | (byte() << 8)
            dist = 1 + (v >> 2)
            trailing = v & 3
        else:
            length = (t >> 5) + 1
            dist = 1 + ((t >> 2) & 7) + (byte() << 3)
            trailing = t & 3

        if dist <= 0 or dist > len(out) or len(out) + length > expected_len:
            raise ValueError("LZO1X match out of bounds")
        start = len(out) - dist
        if dist >= length:
            out.extend(out[start:start + length])
        else:
            for _ in range(length):
                out.append(out[-dist])
        literals(trailing)
        state = trailing


def parse_profile_records(data: bytes) -> dict[int, Any]:
    """Parse the 125 big-endian TdProfileSettings records."""
    p = 0

    def take(n: int) -> bytes:
        nonlocal p
        if n < 0 or p + n > len(data):
            raise ValueError("truncated Mirror's Edge profile")
        v = data[p:p + n]
        p += n
        return v

    def u32() -> int:
        return int.from_bytes(take(4), "big")

    count = u32()
    if count != len(PROFILE_IDS):
        raise ValueError(f"unexpected Mirror's Edge profile setting count: {count}")
    out: dict[int, Any] = {}
    for _ in range(count):
        owner = take(1)[0]
        sid = u32()
        typ = take(1)[0]
        if owner > 2 or sid not in PROFILE_ID_SET or sid in out:
            raise ValueError(f"invalid Mirror's Edge profile setting: {sid}")
        if typ == 0:
            val: Any = None
        elif typ != _expected_type(sid):
            raise ValueError(f"invalid type for Mirror's Edge setting {sid}")
        elif typ == 1:
            val = int.from_bytes(take(4), "big", signed=True)
        elif typ == 4:
            raw = take(u32())
            val = "" if sid in PRIVATE_IDS else raw.split(b"\x00", 1)[0].decode("utf-8", "replace")
        else:
            val = take(u32())
        take(1)  # advertisement type
        out[sid] = val
    if p != len(data):
        raise ValueError("trailing data in Mirror's Edge profile")
    if set(out) != PROFILE_ID_SET:
        raise ValueError("incomplete Mirror's Edge profile")
    return out


def _int(s: dict[int, Any], sid: int) -> int:
    v = s.get(sid, 0)
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def _mask(s: dict[int, Any], sid: int) -> int:
    return _int(s, sid) & 0xFFFFFFFF


def _time(v: Any) -> float | None:
    if not isinstance(v, (bytes, bytearray)) or len(v) < 4:
        return None
    t = struct.unpack_from("<f", v, 0)[0]
    if not math.isfinite(t) or t <= 0 or t >= 3599.98:
        return None
    return float(t)


def _popcount(v: int) -> int:
    return bin(v).count("1")


def summarize(s: dict[int, Any], kind: str = "save") -> dict[str, Any]:
    levels = (_mask(s, 1001) | _mask(s, 1002)) & 0x7FF
    bags = _mask(s, 1020) & 0x3FFFFFFF
    last_map = s.get(900) or ""
    checkpoint = s.get(901) or ""
    last_map = last_map.lower() if isinstance(last_map, str) else ""
    checkpoint = checkpoint.lower() if isinstance(checkpoint, str) else ""
    return {
        "kind": kind,
        "checksum_ok": True,
        "empty": False,
        "setting_count": len(s),
        "settings": s,
        "levels": levels,
        "bags": bags,
        "bag_count": _popcount(bags),
        "time_trials": _mask(s, 1150) & 0xFFFFFF,
        "time_trial_count": _popcount(_mask(s, 1150) & 0xFFFFFF),
        "last_map": last_map,
        "last_checkpoint": checkpoint,
    }


def parse_save_bytes(data: bytes) -> dict[str, Any]:
    if len(data) != SAVE_SIZE:
        raise ValueError("invalid Mirror's Edge save size")
    version = struct.unpack_from("<I", data, 0)[0]
    if version != 3:
        raise ValueError("invalid Mirror's Edge save header")
    capacity, occupied, used = struct.unpack_from("<III", data, PROFILE_DESC + 4)
    if capacity != PROFILE_CAPACITY or occupied not in (0, 1):
        raise ValueError("invalid Mirror's Edge profile descriptor")
    if not occupied:
        if used:
            raise ValueError("inconsistent empty Mirror's Edge profile")
        state = summarize({}, "save")
        state["empty"] = True
        return state
    if not 24 < used <= PROFILE_CAPACITY:
        raise ValueError("invalid Mirror's Edge profile length")
    payload = data[PROFILE_OFFSET:PROFILE_OFFSET + used]
    if hashlib.md5(payload).digest() != data[PROFILE_DESC + 20:PROFILE_DESC + 36]:
        raise ValueError("Mirror's Edge profile MD5 mismatch")
    if hashlib.sha1(payload[20:]).digest() != payload[:20]:
        raise ValueError("Mirror's Edge profile SHA-1 mismatch")
    size = int.from_bytes(payload[20:24], "big")
    if not 0 < size <= 65536:
        raise ValueError("invalid Mirror's Edge decompressed size")
    records = parse_profile_records(lzo1x_decompress(payload[24:], size))
    return summarize(records)


def completed_levels(state: dict[str, Any]) -> set[int]:
    """Story levels completed according to the profile.

    LevelUnlockedMask bit i means map i is unlocked. Completing a map unlocks
    the following map; the final map is recorded by its End_game checkpoint.
    """
    if not state or state.get("empty"):
        return set()
    levels = int(state.get("levels", 0))
    done: set[int] = set()
    for i in range(1, 10):
        if levels & (1 << (i + 1)):
            done.add(i)
    last_map = state.get("last_map", "")
    if last_map in STORY_MAPS:
        idx = STORY_MAPS.index(last_map)
        for i in range(1, idx):
            done.add(i)
        if idx == 10 and state.get("last_checkpoint") == "end_game":
            done.add(10)
    # Bit 0 marks the separate training area. Completing any story chapter
    # does not by itself prove that the optional tutorial was completed.
    if levels & 1 and (levels & 2):
        done.add(0)
    return done


ALL_SLUGS = ('access-all-areas',
 'tango-down',
 'mine',
 'packrat',
 'back-on-the-job',
 'prologue-complete',
 'chapter-1-complete',
 'chapter-2-complete',
 'chapter-3-complete',
 'chapter-4-complete',
 'chapter-5-complete',
 'chapter-6-complete',
 'chapter-7-complete',
 'chapter-8-complete',
 'thats-a-wrap',
 'bag-lady',
 'pro-runner',
 'ran-out-of-fingers',
 'on-the-clock',
 'baby-steps',
 'a-for-effort',
 'still-counting',
 'prologue-speedrun',
 'chapter-1-speedrun',
 'chapter-2-speedrun',
 'chapter-3-speedrun',
 'chapter-4-speedrun',
 'chapter-5-speedrun',
 'chapter-6-speedrun',
 'chapter-7-speedrun',
 'chapter-8-speedrun',
 'chapter-9-speedrun',
 'vrooom',
 'up-over-under-onwards',
 'free-flowing',
 'may-i-have-this-dance',
 'aaaand-safe',
 'head-over-heels',
 'untouchable',
 'pacifist',
 'test-of-faith',
 'martial-artist',
 'hey-its-a-me',
 'sweet-goodbye')

def evaluate_state(state: dict[str, Any]) -> dict[str, bool]:
    result = {slug: False for slug in ALL_SLUGS}
    if not state or state.get("empty"):
        return result
    s = state.get("settings") or {}
    done = completed_levels(state)
    for i in done:
        result[STORY_SLUGS[i]] = True

    bags = int(state.get("bags", 0))
    count = _popcount(bags)
    result["packrat"] = bags == 0x3FFFFFFF
    result["ran-out-of-fingers"] = count >= 11
    result["bag-lady"] = any(((bags >> (3 * i)) & 7) == 7 for i in range(10))

    result["access-all-areas"] = (_mask(s, 1150) & 0xFFFFFF) == 0xFFFFFF
    result["on-the-clock"] = bool(_mask(s, 1151) & 0xFFFFFF)
    rating = _int(s, 1152)
    result["baby-steps"] = rating >= 20
    result["a-for-effort"] = rating >= 35
    result["still-counting"] = rating >= 50

    result["tango-down"] = _int(s, 907) >= 20
    result["mine"] = _int(s, 906) >= 15
    result["martial-artist"] = _int(s, 908) >= 1

    # 24 base-game time trials occupy 1200-1223; the ten chapter speedruns follow.
    for i, target in enumerate(SPEEDRUN_TARGETS):
        t = _time(s.get(1224 + i))
        result[SPEEDRUN_SLUGS[i]] = t is not None and t < target

    if state.get("last_map") == "scraper_p" and state.get("last_checkpoint") == "end_game":
        result["pro-runner"] = _int(s, 1003) == 1 and _int(s, 252) == 2
        result["test-of-faith"] = s.get(905) == 0
        result["head-over-heels"] = s.get(902) == 0
        result["untouchable"] = s.get(903) == 0
        result["pacifist"] = s.get(904) == 0
    return result

# LiveSplit.MirrorsEdge and medge_bags.asl module-relative pointers.
VERSIONS = (
    {"name": "Steam", "world": 0x1BFBCA4, "names": 0x1C4E7D8, "profile_root": 0x1BFBB54},
    {"name": "Retail 1.0.1", "world": 0x1C14D64, "names": 0x1C67898, "profile_root": None},
    {"name": "Retail 1.0.0", "world": 0x1C14D5C, "names": 0x1C67898, "profile_root": None},
)
PROFILE_CHAIN = (0x0, 0xC, 0x74, 0x3C, 0x5C)

COMBOS = {
    "up-over-under-onwards": ("TdMove_Jump", "TdMove_Coil", "TdMove_Slide"),
    "free-flowing": ("TdMove_WallRun", "TdMove_WallrunJump", "TdMove_VaultOver"),
    "may-i-have-this-dance": (
        "TdMove_WallRun", "TdMove_WallrunJump", "TdMove_WallClimb",
        "TdMove_WallClimb180TurnJump", "TdMove_WallClimb180TurnJump",
    ),
    "aaaand-safe": ("TdMove_WallRun", "TdMove_WallrunJump", "TdMove_Coil", "TdMove_SkillRoll"),
}
MOVE_NAMES = {
    4: "TdMove_WallRun", 5: "TdMove_WallRun", 40: "TdMove_WallRun",
    6: "TdMove_WallClimb", 9: "TdMove_VaultOver", 11: "TdMove_Jump",
    12: "TdMove_WallrunJump", 16: "TdMove_Slide",
    50: "TdMove_WallClimb180TurnJump", 61: "TdMove_Coil", 91: "TdMove_SkillRoll",
}
STORY_GAMES = {"TdSPStoryGame"}
SP_GAMES = {"TdSPGame", "TdSPStoryGame", "TdSPLevelRace", "TdSPTimeTrialGame", "TdSPTutorialGame"}


class MemoryReadError(ValueError):
    pass


def _valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x00010000 <= addr < 0xFFFE0000


def _find_pid() -> int | None:
    if sys.platform != "win32":
        return None
    from . import _running_process_ids
    pids = _running_process_ids("MirrorsEdge.exe")
    return pids[0] if pids else None


class WindowsMirrorsEdgeMemoryBackend:
    """Strictly read-only Windows process access."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)
        self.handle = None
        self._base = PREFERRED_IMAGE_BASE
        if sys.platform != "win32":
            return
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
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
        base = _find_module_base(self.pid, "mirrorsedge.exe")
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


class MirrorsEdgeMemoryPoller:
    def __init__(self, backend: Any = None) -> None:
        self.backend = backend
        self._injected = backend is not None
        self._last_scan = -10.0
        self._names: dict[int, str] = {}
        self._name_table = 0
        self.reset()

    def reset(self) -> None:
        self._names.clear()
        self._name_table = 0
        self._world = 0
        self._pawn = 0
        self._last_time: float | None = None
        self._last_move: int | None = None
        self._last_move_time: float | None = None
        self._combo: list[str] = []
        self._combo_time = 0.0
        self._sprint_start: float | None = None
        self._completed = False
        self.latched: set[str] = set()

    def close(self) -> None:
        if self.backend is not None and not self._injected:
            self.backend.close()
        if not self._injected:
            self.backend = None
        self.reset()

    def _read(self, addr: int, size: int) -> bytes:
        if size <= 0 or size > 65536 or not _valid_ptr(addr) or addr + size > 0x100000000:
            raise MemoryReadError("invalid memory range")
        b = self.backend.read_bytes(addr, size)
        if b is None or len(b) != size:
            raise MemoryReadError("unreadable memory")
        return b

    def _u32(self, addr: int) -> int:
        return struct.unpack("<I", self._read(addr, 4))[0]

    def _ptr(self, addr: int) -> int:
        p = self._u32(addr)
        if not _valid_ptr(p):
            raise MemoryReadError("invalid pointer")
        return p

    def _array(self, addr: int, limit: int) -> tuple[int, int]:
        ptr, count, cap = struct.unpack("<Iii", self._read(addr, 12))
        if count < 0 or cap < count or cap > 1000000 or count > limit:
            raise MemoryReadError("invalid array bounds")
        if count and not _valid_ptr(ptr):
            raise MemoryReadError("invalid array pointer")
        return ptr, count

    def _wide(self, addr: int, limit: int = 128) -> str:
        out = bytearray()
        while len(out) < limit * 2:
            # Stay within the current page so a name near its end remains readable.
            cur = addr + len(out)
            size = min(32, 4096 - (cur % 4096), limit * 2 - len(out))
            try:
                chunk = self._read(cur, size)
            except MemoryReadError:
                chunk = self._read(cur, 2)
            for i in range(0, len(chunk) - 1, 2):
                if chunk[i:i + 2] == b"\x00\x00":
                    return out.decode("utf-16-le", "strict")
                out.extend(chunk[i:i + 2])
        raise MemoryReadError("unterminated name")

    def _name(self, index: int) -> str:
        if index in self._names:
            return self._names[index]
        table, count = self._name_array
        if not 0 <= index < count:
            raise MemoryReadError("invalid name index")
        entry = self._ptr(table + index * 4)
        name = self._wide(entry + 0x10)
        if len(self._names) > 4096:
            self._names.clear()
        self._names[index] = name
        return name

    def _obj_name(self, obj: int) -> str:
        return self._name(self._u32(obj + 0x2C))

    def _class(self, obj: int) -> str:
        return self._obj_name(self._ptr(obj + 0x34))

    def _require(self, obj: int, classes: set[str] | tuple[str, ...]) -> str:
        c = self._class(obj)
        if c not in classes:
            raise MemoryReadError(f"unexpected object class {c}")
        return c

    def _fstring(self, addr: int) -> str:
        ptr, count = self._array(addr, 256)
        if not count:
            return ""
        return self._read(ptr, count * 2).decode("utf-16-le", "replace").split("\x00", 1)[0]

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
        b = WindowsMirrorsEdgeMemoryBackend(pid)
        if not b.attached:
            b.close()
            return False
        self.backend = b
        return True

    def _version(self, base: int) -> dict[str, Any]:
        dos = self._read(base, 64)
        if dos[:2] != b"MZ":
            raise MemoryReadError("invalid executable header")
        pe = struct.unpack_from("<I", dos, 0x3C)[0]
        if not 64 <= pe <= 4096:
            raise MemoryReadError("invalid PE offset")
        hdr = self._read(base + pe, 6)
        if hdr[:4] != b"PE\x00\x00" or struct.unpack_from("<H", hdr, 4)[0] != 0x14C:
            raise MemoryReadError("unsupported executable")
        for v in VERSIONS:
            try:
                arr = self._array(base + v["names"], 2000000)
                if arr[1] < 2:
                    continue
                self._name_array = arr
                if arr[0] != self._name_table:
                    self._names.clear()
                    self._name_table = arr[0]
                if self._name(0) == "None" and self._name(1) == "ByteProperty":
                    world = self._ptr(base + v["world"])
                    self._require(world, ("World",))
                    return v
            except (MemoryReadError, UnicodeError):
                continue
        raise MemoryReadError("Mirror's Edge name table signature not found")

    def _dynamic(self, typ: int, v1: int, v2: int) -> Any:
        # UE3 FSettingsData stores dynamic values as a length and a data pointer.
        if typ == 6:
            if v1 == 0 and v2 == 0:
                return b""
            if 0 < v1 <= 4096 and _valid_ptr(v2):
                return self._read(v2, v1)
            if 0 < v2 <= 4096 and _valid_ptr(v1):
                return self._read(v1, v2)
            if v1 == 0 or v2 == 0:
                return b""
            raise MemoryReadError("invalid live blob")
        if v1 == 0 and v2 == 0:
            return ""
        if 0 < v1 <= 512 and _valid_ptr(v2):
            return self._read(v2, v1 * 2).decode("utf-16-le", "replace").split("\x00", 1)[0]
        if _valid_ptr(v1) and 0 < v2 <= 512:
            return self._read(v1, v2 * 2).decode("utf-16-le", "replace").split("\x00", 1)[0]
        if _valid_ptr(v1):
            return self._fstring(v1)
        if _valid_ptr(v2):
            return self._fstring(v2)
        raise MemoryReadError("invalid live string")

    def _profile(self, obj: int) -> dict[int, Any]:
        self._require(obj, ("TdProfileSettings",))
        ptr, count = self._array(obj + 0x4C, 125)
        if count != 125:
            raise MemoryReadError("live profile is not initialized")
        raw = self._read(ptr, count * 24)
        out: dict[int, Any] = {}
        for i in range(count):
            off = i * 24
            sid = struct.unpack_from("<I", raw, off + 4)[0]
            typ = raw[off + 8]
            v1, v2 = struct.unpack_from("<II", raw, off + 12)
            if sid not in PROFILE_ID_SET or sid in out:
                raise MemoryReadError("invalid live profile setting")
            if sid in PRIVATE_IDS:
                out[sid] = ""
                continue
            if typ == 0:
                out[sid] = None
                continue
            if typ != _expected_type(sid):
                raise MemoryReadError("invalid live profile type")
            if typ == 1:
                out[sid] = struct.unpack("<i", struct.pack("<I", v1))[0]
            else:
                try:
                    out[sid] = self._dynamic(typ, v1, v2)
                except MemoryReadError:
                    # Keep validated integer progress if an optional dynamic value
                    # cannot be read during a transition.
                    out[sid] = None
        if self._array(obj + 0x4C, 125) != (ptr, count):
            raise MemoryReadError("live profile changed during read")
        return out

    def _controller(self, world_info: int) -> int:
        c = self._u32(world_info + 0xCE0)
        seen: set[int] = set()
        while c and len(seen) < 512:
            if not _valid_ptr(c) or c in seen:
                raise MemoryReadError("invalid controller list")
            seen.add(c)
            if self._class(c) == "TdPlayerController":
                return c
            c = self._u32(c + 0x1CC)
        return 0

    def read_snapshot(self) -> dict[str, Any] | None:
        if not self._ensure():
            return None
        try:
            return self._snapshot()
        except (MemoryReadError, UnicodeError, struct.error, OSError):
            return None

    def _snapshot(self) -> dict[str, Any]:
        base = int(self.backend.module_base())
        version = self._version(base)
        world = self._ptr(base + version["world"])
        self._require(world, ("World",))
        level = self._ptr(world + 0x50)
        actors = self._ptr(level + 0x3C)
        wi = self._ptr(actors)
        self._require(wi, ("WorldInfo",))

        map_name = ""
        outer = level
        for _ in range(4):
            nxt = self._u32(outer + 0x28)
            if not nxt:
                break
            if not _valid_ptr(nxt):
                raise MemoryReadError("invalid object outer")
            outer = nxt
        map_name = self._obj_name(outer).lower()

        controller = self._controller(wi)
        profile = None
        profile_obj = 0
        if controller:
            try:
                online = self._ptr(controller + 0x484)
                provider = self._ptr(online + 0xB0)
                candidate = self._ptr(provider + 0x5C)
                profile = self._profile(candidate)
                profile_obj = candidate
            except MemoryReadError:
                profile = None
        if profile is None and version["profile_root"] is not None:
            try:
                p = self._ptr(base + version["profile_root"])
                for off in PROFILE_CHAIN:
                    p = self._ptr(p + off)
                profile = self._profile(p)
                profile_obj = p
            except MemoryReadError:
                profile = None

        snap: dict[str, Any] = {
            "version": version["name"], "world": world, "map": map_name,
            "profile": profile, "profile_obj": profile_obj,
            "game_class": "", "controller": controller, "pawn": 0,
        }
        game = self._u32(wi + 0xCC4)
        if not game or not controller:
            return snap
        gc = self._class(game)
        snap["game_class"] = gc
        if gc not in SP_GAMES:
            return snap

        t = struct.unpack("<f", self._read(wi + 0xC34, 4))[0]
        if not math.isfinite(t) or t < 0:
            raise MemoryReadError("invalid world time")
        flags = self._u32(game + 0x380)
        snap.update({
            "time": t,
            "paused": bool(self._u32(wi + 0xC54)),
            "save_progress": bool(flags & 1),
            "allow_level_achievements": bool(flags & 2),
            "completed": self._u32(game + 0x388 + 0x1C) == controller,
        })

        stats = None
        sm = self._u32(controller + 0x660)
        if sm:
            self._require(sm, ("TdStatsManager",))
            ptr, count = self._array(sm + 0x3C, 128)
            if count:
                stats = list(struct.unpack(f"<{count}i", self._read(ptr, count * 4)))
        snap["stats"] = stats

        pawn = self._u32(controller + 0x624)
        if pawn:
            self._require(pawn, ("TdPlayerPawn", "TdTutorialPawn"))
            if self._u32(pawn + 0x1CC) != controller:
                raise MemoryReadError("pawn/controller mismatch")
            move = self._read(pawn + 0x4FE, 1)[0]
            walk = self._read(pawn + 0x503, 1)[0]
            if move >= 94 or walk > 7:
                raise MemoryReadError("invalid movement state")
            snap.update({
                "pawn": pawn,
                "move": move,
                "walk": walk,
                "uncontrolled_slide": bool(self._u32(pawn + 0x41C) & 0x10000),
                "health": struct.unpack("<i", self._read(pawn + 0x2B8, 4))[0],
            })
            history: list[str] = []
            try:
                hp, hc = self._array(pawn + 0x990, 64)
                if hc:
                    for c in struct.unpack(f"<{hc}I", self._read(hp, hc * 4)):
                        history.append(self._obj_name(c))
            except MemoryReadError:
                history = []
            snap["history"] = history
            if move in MOVE_NAMES:
                try:
                    mp, mc = self._array(pawn + 0x5FC, 128)
                    if move < mc:
                        current = self._ptr(mp + move * 4)
                        if self._u32(current + 0x3C) == pawn:
                            active = struct.unpack("<f", self._read(current + 0x88, 4))[0]
                            if math.isfinite(active) and active >= 0:
                                snap["move_time"] = active
                except MemoryReadError:
                    pass
            if move in (62, 82):
                try:
                    mp, mc = self._array(pawn + 0x5FC, 128)
                    if move < mc:
                        m = self._ptr(mp + move * 4)
                        expected = "TdMove_MeleeWallrun" if move == 62 else "TdMove_MeleeAirAbove"
                        self._require(m, (expected,))
                        if self._u32(m + 0x3C) == pawn:
                            snap["melee_hit"] = self._read(m + 0x18C, 1)[0] in (3, 4)
                except MemoryReadError:
                    pass

        if gc == "TdSPLevelRace" and self._u32(game + 0x3C8) & 1:
            try:
                tt = self._ptr(game + 0x3CC)
                self._require(tt, ("UIDataStore_TdTimeTrialData",))
                idx = struct.unpack("<i", self._read(tt + 0xFC, 4))[0]
                beat = False
                for off in (0x124, 0x128):
                    res = self._u32(tt + off)
                    if res:
                        self._require(res, ("TdTTResult",))
                        beat = beat or bool(self._u32(res + 0x3C) & 0x80)
                if 0 <= idx < 10:
                    snap["speedrun"] = (idx, beat)
            except MemoryReadError:
                pass

        if self._u32(base + version["world"]) != world:
            raise MemoryReadError("world changed during read")
        return snap

    def process(self, snap: dict[str, Any]) -> set[str]:
        found: set[str] = set()
        profile = snap.get("profile")
        if profile is not None:
            state = summarize(profile, "live")
            found.update(k for k, v in evaluate_state(state).items() if v)

        world = snap.get("world", 0)
        t = snap.get("time")
        if world != self._world or (t is not None and self._last_time is not None and t < self._last_time):
            self._world = world
            self._pawn = 0
            self._last_move = None
            self._combo = []
            self._sprint_start = None
            self._completed = False
            self._last_time = None

        gc = snap.get("game_class", "")
        stats = snap.get("stats") or []

        def stat(i: int) -> int:
            return stats[i] if i < len(stats) else 0

        if gc in SP_GAMES:
            if stat(1) >= 20:
                found.add("tango-down")
            if stat(3) >= 15:
                found.add("mine")
            if stat(2) >= 1:
                found.add("martial-artist")
            if stat(9) >= 1:
                found.add("hey-its-a-me")
            if stat(10) >= 1:
                found.add("sweet-goodbye")

        map_name = snap.get("map", "")
        if snap.get("completed") and not self._completed:
            self._completed = True
            if gc == "TdSPTutorialGame" or (gc == "TdSPStoryGame" and map_name == "tutorial_p"):
                found.add("back-on-the-job")
            elif gc == "TdSPStoryGame" and map_name in STORY_MAPS:
                idx = STORY_MAPS.index(map_name)
                found.add(STORY_SLUGS[idx])
                p = profile or {}

                def level_stat(i: int, sid: int) -> int | None:
                    if i < len(stats):
                        return stats[i]
                    v = p.get(sid)
                    return v if isinstance(v, int) else None

                if snap.get("allow_level_achievements"):
                    if level_stat(0, 904) == 0:
                        found.add("pacifist")
                    if level_stat(8, 902) == 0:
                        found.add("head-over-heels")
                    if level_stat(4, 903) == 0:
                        found.add("untouchable")
                if idx == 10 and snap.get("save_progress"):
                    if _int(p, 252) == 2 and _int(p, 1003) == 1:
                        found.add("pro-runner")
                    if level_stat(5, 905) == 0:
                        found.add("test-of-faith")

        speedrun = snap.get("speedrun")
        if speedrun and speedrun[1]:
            found.add(SPEEDRUN_SLUGS[speedrun[0]])

        pawn = snap.get("pawn", 0)
        if not pawn or t is None:
            self._sprint_start = None
            self._combo = []
            self._last_move = None
            self.latched.update(found)
            return set(self.latched)

        if pawn != self._pawn:
            self._pawn = pawn
            self._last_move = None
            self._combo = []
            self._sprint_start = None

        move = snap["move"]
        if snap.get("health", 1) <= 0:
            self._combo = []
            self._sprint_start = None
        else:
            if snap.get("walk") == 5 and not snap.get("uncontrolled_slide"):
                if self._sprint_start is None:
                    self._sprint_start = t
                elif t - self._sprint_start >= 30.0:
                    found.add("vrooom")
            else:
                self._sprint_start = None

            history = snap.get("history") or []
            for slug, seq in COMBOS.items():
                if tuple(history[-len(seq):]) == seq:
                    found.add(slug)

            active = snap.get("move_time")
            repeated = (
                move == self._last_move and move in MOVE_NAMES
                and active is not None and self._last_move_time is not None
                and active < self._last_move_time
            )
            self._last_move_time = active
            if move != self._last_move or repeated:
                name = MOVE_NAMES.get(move)
                if name:
                    if self._combo and t - self._combo_time > 5.0:
                        self._combo = []
                    self._combo.append(name)
                    self._combo = self._combo[-8:]
                    self._combo_time = t
                    for slug, seq in COMBOS.items():
                        if tuple(self._combo[-len(seq):]) == seq:
                            found.add(slug)
                            self._combo = []
                            break
                elif move not in (1, 2, 20, 78):
                    # Other actions interrupt a movement string.
                    self._combo = []
                self._last_move = move

            if move == 1 and self._combo and t - self._combo_time > 1.5:
                self._combo = []

            if snap.get("melee_hit"):
                if move == 62:
                    found.add("martial-artist")
                elif move == 82:
                    found.add("hey-its-a-me")

        self._last_time = t
        self.latched.update(found)
        return set(self.latched)

    def poll(self) -> set[str]:
        snap = self.read_snapshot()
        if snap is None:
            if not self._injected and self.backend is not None:
                base = self.backend.module_base()
                if self.backend.read_bytes(base, 2) != b"MZ":
                    self.close()
            return set()
        return self.process(snap)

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
    out = [d / "EA Games" / "Mirror's Edge" / "TdGame" / "Savefiles" for d in docs]
    out.extend(find_steam_userdata_dirs(APPID))
    unique: list[Path] = []
    seen: set[str] = set()
    for p in out:
        k = str(p).lower()
        if k not in seen:
            seen.add(k)
            unique.append(p)
    return unique


class MirrorsEdgeAdapter(GameAdapter):
    appid = APPID
    title = "Mirror's Edge"
    short_name = "Mirror's Edge"
    process_names = ("mirrorsedge.exe",)
    default_test_slug = "prologue-complete"
    detection_status = "verified"

    def __init__(self, memory_backend: Any = None) -> None:
        self.memory_poller = MirrorsEdgeMemoryPoller(memory_backend)
        self._announced: set[str] = set()
        self.catalog = _load_catalog()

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
                    if p.suffix.lower() != ".dat" or not p.is_file():
                        continue
                    st = p.stat()
                    key = str(p).lower()
                    if st.st_size != SAVE_SIZE or key in seen:
                        continue
                    seen.add(key)
                    found.append((st.st_mtime, p))
                except OSError:
                    continue
        found.sort(key=lambda x: x[0], reverse=True)
        return [p for _, p in found]

    def load_save_file(self, path: Path) -> dict[str, Any]:
        return parse_save_bytes(Path(path).read_bytes())

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            return parse_save_bytes(data)
        except (ValueError, struct.error, IndexError):
            return None

    def _unlocks(self, slugs: Any, source: str) -> list[tuple[str, str]]:
        selected = set(slugs)
        out = []
        for slug in ALL_SLUGS:
            if slug in selected and slug not in self._announced:
                self._announced.add(slug)
                title = (self.catalog.get(slug) or {}).get("title", slug)
                out.append((slug, f"{title} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        return self._unlocks((k for k, v in evaluate_state(parsed).items() if v), "save")

    def poll_telemetry(self) -> list[tuple[str, str]]:
        return self._unlocks(self.memory_poller.poll(), "live")

    def close(self) -> None:
        self.memory_poller.close()

    def format_save(self, parsed: dict[str, Any]) -> str:
        if parsed.get("empty"):
            return "[Mirror's Edge: new game]"
        return (
            f"[Mirror's Edge: {len(completed_levels(parsed))} story levels, "
            f"{parsed.get('bag_count', 0)}/30 bags, "
            f"{parsed.get('time_trial_count', 0)}/24 time trials]"
        )

def _load_catalog() -> dict[str, dict[str, Any]]:
    p = Path(__file__).resolve().parents[2] / "data" / "17410.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


MirrorsEdgeAdapter.catalog = _load_catalog()
