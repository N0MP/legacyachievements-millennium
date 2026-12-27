"""Oddworld: Abe's Oddysee (Steam AppID 15700) adapter.

Read-only parser for the original PC game's 8192-byte saves and a read-only
AbeWin.exe memory poller. Layouts follow AliveTeam/alive_reversing AliveLibAO.
"""

from __future__ import annotations

import copy
import ctypes
import hashlib
import json
import os
import re
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .base import GameAdapter

APPID = 15700
SAVE_SIZE = 0x2000
PLATINUM = "its_odd_you_see"
INSTALL_DIR = "Oddworld Abes Oddysee"
LEVELS = {-1: 'None', 0: 'Menu', 1: 'RuptureFarms', 2: 'Lines', 3: 'Forest', 4: 'ForestTemple', 5: 'StockYards', 6: 'StockYardsReturn', 7: 'Removed', 8: 'Desert', 9: 'DesertTemple', 10: 'Credits', 11: 'Removed', 12: 'BoardRoom', 13: 'RuptureFarmsReturn', 14: 'ForestChase', 15: 'DesertEscape'}
FIELDS = (('hash', 512, 'I'), ('zone_number', 516, 'h'), ('clear_from_id', 518, 'h'), ('clear_to_id', 520, 'h'), ('saved_level', 530, 'h'), ('saved_path', 532, 'h'), ('saved_camera', 534, 'h'), ('saved_sprite_scale', 536, 'i'), ('saved_ring_timer', 540, 'i'), ('saved_have_shrykull', 544, 'h'), ('xpos', 548, 'i'), ('ypos', 552, 'i'), ('health', 556, 'i'), ('sprite_scale', 560, 'i'), ('current_level', 564, 'h'), ('current_path', 566, 'H'), ('current_camera', 568, 'h'), ('mode_mask', 570, 'h'), ('flip_x', 572, 'h'), ('current_motion', 574, 'h'), ('last_anim_frame', 576, 'H'), ('stone_state', 580, 'i'), ('frame', 584, 'I'), ('timer', 588, 'i'), ('throwable_count', 592, 'h'), ('paramonia_done', 594, 'b'), ('scrabania_done', 595, 'b'), ('ring_pulse_timer', 596, 'i'), ('have_shrykull', 600, 'h'), ('elum_exists', 602, 'H'), ('controlling_elum', 604, 'h'), ('elum_respawn_on_dead', 606, 'H'), ('elum_level', 608, 'h'), ('elum_path', 610, 'H'), ('infinite_grenades', 612, 'H'), ('continue_zone', 660, 'H'), ('continue_level', 666, 'h'), ('rescued_mudokons', 672, 'H'), ('killed_mudokons', 674, 'H'), ('restart_saved_mudokons', 676, 'H'), ('restart_killed_mudokons', 678, 'H'), ('gas_timer', 680, 'i'), ('alt_save_header', 684, 'h'), ('controller_idx', 686, 'h'))
SLUGS = ('its_odd_you_see', 'first_step_to_freedom', 'moonlit_destiny', 'temple_warmup', 'paramite_scrapper', 'scrab_challenger', 'raider_of_the_scrab_temple', 'employee_of_the_month', 'abes_fate', 'free_to_quit_the_farm', 'freedom_fighter', 'abe_the_hero', 'spiritual_break_in', 'old_habits_die_hard', 'played_and_betrayed', 'echoed_descent', 'its_a_slog_eat_slig_world', 'flash_fried', 'explosive', 'territorial_creatures', 'indiana_abe', 'abe_the_clumsy', 'abe_the_tasty', 'abe_the_flawed', 'zulag_backrooms', 'farming_secrets', 'trickshot', 'devine_retribution', 'selfish_escape', 'heavy_footed', 'find_your_way')
VALID_PATHS = {0: (1,), 1: (15, 16, 18, 19, 20), 2: (1, 2, 3, 5, 6), 3: (1, 2, 5, 6, 7, 8, 9), 4: (1, 2, 3, 4, 5, 6, 7, 8), 5: (1, 2, 3, 4, 6), 6: (2, 3, 4), 8: (1, 2, 3, 4, 6, 7, 8, 9), 9: (1, 2, 3, 4, 5, 6, 7, 8, 9, 10), 10: (1,), 12: (6,), 13: (1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 19, 20), 14: (9,), 15: (11,)}

# Secret-area music switches, scoped to the level that owns them.
# Stockyards switch 66 is excluded because motion detectors also use it.
SECRET_SWITCHES = {
    1: (99, 100, 101, 102),
    5: (100, 101, 110, 121, 225, 255),
    4: (200,),
    9: (99,),
}
LATER_LEVELS = frozenset((6, 10, 12, 13))
CLUMSY = frozenset(("falling", "explosives", "falling_objects", "meat_saw", "electricity"))
TASTY = frozenset(("slog", "paramite", "scrab", "bees", "bats"))


def _load_catalog() -> dict[str, dict[str, Any]]:
    p = Path(__file__).resolve().parents[2] / "data" / "15700.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


CATALOG = _load_catalog()


def checksum(data: bytes) -> int:
    return sum(struct.unpack_from("<1919I", data, 0x204)) & 0xFFFFFFFF


def parse_save_bytes(data: bytes) -> dict[str, Any]:
    if len(data) != SAVE_SIZE:
        raise ValueError(f"Unexpected Abe's Oddysee save size: {len(data)}")
    d: dict[str, Any] = {name: struct.unpack_from("<" + fmt, data, off)[0] for name, off, fmt in FIELDS}
    if checksum(data) != d["hash"]:
        raise ValueError("Abe's Oddysee save checksum mismatch")
    for prefix in ("saved", "current"):
        level, path = d[prefix + "_level"], d[prefix + "_path"]
        if level not in VALID_PATHS or path not in VALID_PATHS[level]:
            raise ValueError("Invalid Abe's Oddysee level or path")
        if not 0 <= d[prefix + "_camera"] <= 255:
            raise ValueError("Invalid Abe's Oddysee camera")
    for key in ("rescued_mudokons", "killed_mudokons", "restart_saved_mudokons", "restart_killed_mudokons"):
        if not 0 <= d[key] <= 99:
            raise ValueError("Invalid Mudokon counter")
    for key in ("paramonia_done", "scrabania_done", "have_shrykull", "saved_have_shrykull"):
        if d[key] not in (0, 1):
            raise ValueError(f"Invalid Abe's Oddysee flag: {key}")
    if d["alt_save_header"] not in (0, 1) or d["controller_idx"] not in (0, 1):
        raise ValueError("Invalid Abe's Oddysee save header")
    # The loader restores current_level/current_path from the file.
    # A directory preview only moves the camera; use the checkpoint instead.
    prefix = "current"
    if d["current_motion"] in (88, 89) and d["stone_state"] in (6, 7, 12, 13):
        prefix = "saved"
    d["level"] = d[prefix + "_level"]
    d["path"] = d[prefix + "_path"]
    d["camera"] = d[prefix + "_camera"]
    d["switches"] = list(data[0x2B0:0x3B0])
    d["checksum_ok"] = True
    return d


def add_platinum(r: dict[str, bool]) -> dict[str, bool]:
    out = {slug: bool(r.get(slug, False)) for slug in SLUGS}
    out[PLATINUM] = all(out[slug] for slug in SLUGS if slug != PLATINUM)
    return out


def evaluate_state(s: dict[str, Any]) -> dict[str, bool]:
    r = {slug: False for slug in SLUGS}
    level = int(s["level"])
    path = int(s["path"])
    camera = int(s.get("camera", 0))
    if level not in VALID_PATHS:
        return r
    rescued = int(s.get("rescued_mudokons", 0))
    sw = s.get("switches") or [0] * 256
    shrykull = bool(s.get("have_shrykull") or s.get("saved_have_shrykull"))
    later = level in LATER_LEVELS

    # 0x252/0x253 are set on entering Paramonia/Scrabania. They only identify
    # which trial was completed once Abe has returned to Monsaic Lines.
    returned = level == 2
    paramonia = later or (shrykull and level in (2, 3, 4, 8, 9, 14, 15) and bool(s.get("paramonia_done")))
    scrabania = later or (shrykull and level in (2, 3, 4, 8, 9, 14, 15) and bool(s.get("scrabania_done")))
    if s.get("paramonia_done"):
        paramonia = paramonia or returned or level in (8, 9, 15)
    if s.get("scrabania_done"):
        scrabania = scrabania or returned or level in (3, 4, 14)

    r["first_step_to_freedom"] = level != 1
    r["moonlit_destiny"] = level not in (1, 5)
    r["temple_warmup"] = level in (4, 14) or (level == 3 and path == 9) or paramonia
    r["paramite_scrapper"] = paramonia
    r["scrab_challenger"] = level in (9, 15) or (level == 8 and path == 9) or scrabania
    r["raider_of_the_scrab_temple"] = scrabania
    r["employee_of_the_month"] = level in (10, 12, 13)
    r["abes_fate"] = level == 10 or (level == 12 and (bool(sw[70]) or camera in (9, 10, 11)))
    r["free_to_quit_the_farm"] = rescued >= 1
    r["freedom_fighter"] = rescued >= 25
    r["abe_the_hero"] = rescued >= 50
    r["selfish_escape"] = level != 1 and rescued == 0

    secret = any(sw[i] for i in SECRET_SWITCHES.get(level, ()))
    if level == 1:
        r["zulag_backrooms"] = secret
    elif level not in (10, 12, 13):
        r["farming_secrets"] = secret

    # Handstone-only states: waiting for input or returning from the preview.
    if s.get("current_motion") == 88 and s.get("stone_state") in (6, 7, 12, 13):
        r["find_your_way"] = True
    return add_platinum(r)


PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
READ_ONLY_ACCESS = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
PREFERRED_IMAGE_BASE = 0x00400000

VA_FRAME = 0x00507670
VA_HERO = 0x00507678
VA_CONTROLLED = 0x0050767C
VA_ATTRACT = 0x00507698
VA_DEMO = 0x00507694
VA_KILLED = 0x005076BC
VA_RESCUED = 0x005076C0
VA_MAP = 0x00507BA8
VA_SWITCHES = 0x00505568
VA_OBJECTS = 0x009F2DF0
VA_MUSIC = 0x00507B98

T_BAT = 6
T_BULLET = 10
T_ELECTRIC = 25
T_ELUM = 26
T_FALLING = 32
T_ENDER = 37
T_GRENADE = 40
T_ABE = 43
T_ORB = 53
T_SAW = 56
T_DETECTOR = 59
T_PARAMITE = 62
T_PORTAL = 65
T_ROLLING = 72
T_EXPLOSION = 74
T_SCRAB = 77
T_SHRYKULL = 85
T_SLIG = 88
T_SLOG = 89
T_BEES = 95
T_ELECTROCUTE = 103

# type -> (vtable, bytes to read)
OBJECT_LAYOUT = {
    T_ABE: (0x4BB158, 0x2B4),
    T_SLIG: (0x4BCA70, 0x200),
    T_SLOG: (0x4BCBC8, 0x180),
    T_SCRAB: (0x4BC710, 0x124),
    T_PARAMITE: (0x4BBBE8, 0x10C),
    T_BAT: (0x4BA0E8, 0x10C),
    T_BEES: (0x4BCEB0, 0x10C),
    T_ELUM: (0x4BA8F8, 0x10C),
    T_GRENADE: (0x4BB0A0, 0x128),
    T_EXPLOSION: (0x4BC218, 0xE8),
    T_ELECTRIC: (0x4BA8C0, 0xD4),
    T_SAW: (0x4BB990, 0xD4),
    T_FALLING: (0x4BABE0, 0xD4),
    T_ELECTROCUTE: (0x4BD7E0, 0x14),
    T_BULLET: (0x4BA328, 0x38),
    T_ORB: (0x4BB7D0, 0x11C),
    T_DETECTOR: (0x4BB878, 0x164),
    T_ROLLING: (0x4BC180, 0x12C),
    T_PORTAL: (0x4BBFE8, 0x6C),
    T_ENDER: (0x4BAEF0, 0x18),
    0: (0x4BBBC0, 0x20),  # MusicTrigger
}
ALIVE_TYPES = frozenset((T_ABE, T_SLIG, T_SLOG, T_SCRAB, T_PARAMITE, T_BAT, T_BEES, T_ELUM, T_GRENADE, T_ORB, T_ROLLING))
PHYSICAL_TYPES = ALIVE_TYPES | frozenset((T_EXPLOSION, T_ELECTRIC, T_SAW, T_FALLING, T_DETECTOR))

# Abe's vtable is static data; these entries are checked only for readability
# and for belonging to the executable image.
SLIG_BRAIN_DROP = 0x46C5A0
SLIG_BRAIN_SLEEP = 0x46B4E0
SLIG_BRAIN_WAKE = 0x46B700

def _valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x00010000 <= addr < 0xFFFE0000


class AbeMemoryBackend:
    def read_bytes(self, addr: int, size: int) -> bytes | None:
        raise NotImplementedError

    def module_base(self) -> int:
        return PREFERRED_IMAGE_BASE

    def close(self) -> None:
        pass

    @property
    def attached(self) -> bool:
        return True


class WindowsAbeMemoryBackend(AbeMemoryBackend):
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
        base = _find_module_base(self.pid, "abewin.exe")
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
            if str(pe.szExeFile).lower() == "abewin.exe":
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



def _v(b: bytes, off: int, fmt: str = "h") -> int:
    return struct.unpack_from("<" + fmt, b, off)[0]


def _decode_object(ptr: int, typ: int, b: bytes, delta: int) -> dict[str, Any]:
    o: dict[str, Any] = {
        "ptr": ptr, "type": typ,
        "dead": bool(_v(b, 6, "H") & 4),
        "x": 0.0, "y": 0.0, "level": 0, "path": 0,
    }
    if typ in PHYSICAL_TYPES:
        o.update(
            x=_v(b, 0xA8, "i") / 65536,
            y=_v(b, 0xAC, "i") / 65536,
            path=_v(b, 0xB0),
            level=_v(b, 0xB2),
            vx=_v(b, 0xB4, "i") / 65536,
            vy=_v(b, 0xB8, "i") / 65536,
            visible=bool(_v(b, 0x14, "I") & 4),
        )
    if typ in ALIVE_TYPES:
        o.update(
            motion=_v(b, 0xFC), next_motion=_v(b, 0xFE),
            health=_v(b, 0x100, "i") / 65536,
            shot=_v(b, 0x106), flags=_v(b, 0x10A, "H"),
        )
    if typ == T_SLIG:
        o.update(brain=_v(b, 0x1F8, "I") - delta, tlv=_v(b, 0x134, "i"))
    elif typ == T_SLOG:
        o.update(target=_v(b, 0x10C, "I"), asleep=_v(b, 0x17E))
    elif typ == T_SCRAB:
        o["fight"] = _v(b, 0x11C, "I")
    elif typ == T_GRENADE:
        o.update(state=_v(b, 0x110), line=_v(b, 0x114, "I"), bounces=_v(b, 0x118), explosion=_v(b, 0x11C, "I"))
    elif typ in (T_ORB,):
        o["state"] = _v(b, 0x110)
    elif typ == T_ROLLING:
        o["state"] = _v(b, 0x112)
    elif typ == T_DETECTOR:
        o["alarm"] = _v(b, 0x160)
    elif typ == T_ELECTROCUTE:
        o["target"] = _v(b, 0x10, "I")
    elif typ == T_BULLET:
        o.update(parent=_v(b, 0x30, "I"), x=_v(b, 0x18, "i") / 65536, y=_v(b, 0x1C, "i") / 65536)
    elif typ == T_PORTAL:
        o.update(portal_type=_v(b, 0x10), state=_v(b, 0x14), x=_v(b, 0x18, "i") / 65536,
                 y=_v(b, 0x1C, "i") / 65536, level=_v(b, 0x64), path=_v(b, 0x66))
    elif typ == T_ENDER:
        o["state"] = _v(b, 0x14)
    return o


class AbeMemoryPoller:
    def __init__(self, backend: AbeMemoryBackend | None = None) -> None:
        self.backend = backend
        self._injected = backend is not None
        self.last_error = ""
        self._next_search = 0.0

    def close(self) -> None:
        if self.backend is not None:
            self.backend.close()
        if not self._injected:
            self.backend = None

    def _ensure_backend(self) -> AbeMemoryBackend | None:
        if self._injected:
            return self.backend
        if self.backend is not None:
            if self.backend.attached and self.backend.read_bytes(self.backend.module_base(), 2) == b"MZ":
                return self.backend
            self.close()
        now = time.monotonic()
        if now < self._next_search:
            return None
        self._next_search = now + 2.0
        pid = _find_abe_pid()
        if pid is None:
            return None
        be = WindowsAbeMemoryBackend(pid)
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
                self.last_error = "AbeWin.exe is not running"
                return None
            base = be.module_base()
            delta = base - PREFERRED_IMAGE_BASE

            def read(addr: int, size: int) -> bytes:
                if not _valid_ptr(addr):
                    raise ValueError("Invalid memory pointer")
                data = be.read_bytes(addr, size)
                if data is None or len(data) != size:
                    raise ValueError(f"Unreadable memory at {addr:#x}")
                return data

            def va(addr: int, size: int) -> bytes:
                return read(addr + delta, size)

            def u32(addr: int) -> int:
                return _v(va(addr, 4), 0, "I")

            dos = read(base, 64)
            if dos[:2] != b"MZ":
                raise ValueError("Invalid executable header")
            pe_off = _v(dos, 0x3C, "I")
            if not 0x40 <= pe_off <= 0x1000 or read(base + pe_off, 6) != b"PE\0\0\x4c\x01":
                raise ValueError("Unsupported executable format")

            g = va(VA_FRAME, 0x60)

            def gv(addr: int, fmt: str = "I") -> int:
                return _v(g, addr - VA_FRAME, fmt)

            frame = gv(VA_FRAME)
            hero = gv(VA_HERO)
            controlled = gv(VA_CONTROLLED)
            if gv(VA_ATTRACT, "h") or gv(VA_DEMO, "h"):
                raise ValueError("Attract mode or demo playback")
            if u32(0x9F2DE0):
                raise ValueError("Main menu is open")
            m = va(VA_MAP, 0x10)
            level, path, camera, map_state = struct.unpack_from("<hhhh", m, 0)
            if map_state != 0:
                raise ValueError("Camera or level transition")
            if level not in VALID_PATHS or level == 0 or path not in VALID_PATHS[level] or not 0 <= camera <= 255:
                raise ValueError("No active gameplay map")
            rescued, killed = gv(VA_RESCUED, "h"), gv(VA_KILLED, "h")
            if not (0 <= rescued <= 99 and 0 <= killed <= 99):
                raise ValueError("Invalid Mudokon counters")

            ab = read(hero, 0x2B4)
            if _v(ab, 0, "I") != 0x4BB158 + delta or _v(ab, 4) != T_ABE:
                raise ValueError("Unsupported Abe object signature")
            vt = va(0x4BB158, 16)
            for fn in struct.unpack("<4I", vt):
                if not 0x401000 <= fn - delta < 0x4B0000:
                    raise ValueError("Invalid Abe virtual table")
            abe = _decode_object(hero, T_ABE, ab, delta)
            flags = _v(ab, 0x2A8, "H")
            shry, saved_shry = _v(ab, 0x16C), _v(ab, 0x154)
            if shry not in (0, 1) or saved_shry not in (0, 1):
                raise ValueError("Invalid Shrykull state")
            if not -1 <= abe["health"] <= 10 or not 0 <= abe["motion"] <= 200:
                raise ValueError("Invalid Abe state")
            stone = _v(ab, 0x110)
            preview = abe["motion"] in (88, 89) and _v(ab, 0x170) == 100 and stone in (6, 7, 12, 13)
            if abe["level"] not in VALID_PATHS or abe["level"] == 0:
                raise ValueError("Invalid Abe location")
            if not preview and level != 10 and (abe["level"], abe["path"]) != (level, path):
                # A possessed Slig can move the camera to another path, but
                # progression is always based on Abe's own location.
                controlled_header = be.read_bytes(controlled, 6) if _valid_ptr(controlled) else None
                if not controlled_header or len(controlled_header) != 6 or _v(controlled_header, 4) not in (T_SLIG, T_ELUM):
                    raise ValueError("Abe and map locations disagree")

            switches = list(va(VA_SWITCHES, 256))
            objects: dict[int, dict[str, Any]] = {}
            arr_ptr = u32(VA_OBJECTS)
            arr = read(arr_ptr, 8)
            data_ptr, used, capacity = struct.unpack("<Ihh", arr)
            if not (0 <= used <= capacity <= 4096):
                raise ValueError("Invalid object list")
            if used:
                pointers = struct.unpack(f"<{used}I", read(data_ptr, used * 4))
                for ptr in pointers:
                    if not _valid_ptr(ptr):
                        continue
                    h = be.read_bytes(ptr, 8)
                    if not h or len(h) != 8:
                        continue
                    typ = _v(h, 4)
                    layout = OBJECT_LAYOUT.get(typ)
                    if layout is None or _v(h, 0, "I") != layout[0] + delta:
                        continue
                    raw = be.read_bytes(ptr, layout[1])
                    if raw and len(raw) == layout[1]:
                        objects[ptr] = _decode_object(ptr, typ, raw, delta)
            objects[hero] = abe

            if va(VA_MAP, 8) != m[:8] or u32(VA_HERO) != hero:
                raise ValueError("Game state changed during read")

            actual_level, actual_path, actual_camera = level, path, camera
            if preview:
                actual_level, actual_path, actual_camera = _v(ab, 0x190), _v(ab, 0x192), _v(ab, 0x194)
                if actual_level not in VALID_PATHS or actual_path not in VALID_PATHS[actual_level]:
                    raise ValueError("Invalid directory-map return location")
            elif (abe["level"], abe["path"]) != (level, path) and level != 10:
                actual_level, actual_path = abe["level"], abe["path"]
                actual_camera = 0

            return {
                "frame": frame, "hero": hero, "controlled": controlled,
                "level": actual_level, "path": actual_path, "camera": actual_camera,
                "camera_level": level, "camera_path": path, "camera_id": camera,
                "preview": preview,
                "rescued_mudokons": rescued, "killed_mudokons": killed,
                "paramonia_done": int(bool(flags & 0x800)),
                "scrabania_done": int(bool(flags & 0x1000)),
                "have_shrykull": shry, "saved_have_shrykull": saved_shry,
                "ring_pulse_timer": _v(ab, 0x168, "i"),
                "current_motion": abe["motion"], "stone_state": stone,
                "switches": switches, "objects": objects, "abe": abe,
                "pid": getattr(be, "pid", None),
            }
        except (ValueError, OSError, struct.error) as exc:
            self.last_error = str(exc)
            return None


def _dist(a: dict[str, Any], b: dict[str, Any]) -> float:
    if a.get("level") and b.get("level") and (a["level"], a["path"]) != (b["level"], b["path"]):
        return float("inf")
    return abs(a["x"] - b["x"]) + abs(a["y"] - b["y"])


def _default_progress() -> dict[str, Any]:
    return {
        "version": 1, "unlocked": [], "deaths": [], "security": [],
        "wakes": 0, "possessions": 0, "death_count": 0,
        "shrykull_portals": [], "last_level": 0,
    }


class AbeLiveTracker:
    def __init__(self, progress: dict[str, Any]) -> None:
        self.p = progress
        self.prev: dict[str, Any] | None = None
        self.recent: list[tuple[float, dict[str, Any]]] = []
        self.grenades: dict[int, dict[str, Any]] = {}
        self.possessed = 0
        self.last_possessed = 0
        self.last_possessed_time = 0.0
        self.sleeping: set[int] = set()

    def unlock(self, slug: str) -> None:
        if slug not in self.p["unlocked"]:
            self.p["unlocked"].append(slug)

    def reset_baseline(self) -> None:
        self.prev = None
        self.recent.clear()
        self.grenades.clear()
        self.possessed = 0
        self.last_possessed = 0
        self.sleeping.clear()

    def _near(self, target: dict[str, Any], types: tuple[int, ...], radius: float, snap: dict[str, Any]) -> list[dict[str, Any]]:
        now = time.monotonic()
        candidates = list(snap["objects"].values()) + [o for t, o in self.recent if now - t <= 1.5]
        return [o for o in candidates if o["type"] in types and _dist(target, o) <= radius]

    def _electric(self, target: dict[str, Any], snap: dict[str, Any]) -> bool:
        if target.get("flags", 0) & 0x10:
            return True
        objs = list(snap["objects"].values()) + [o for _, o in self.recent]
        return any(o["type"] == T_ELECTROCUTE and o.get("target") == target["ptr"] for o in objs)

    def _possessed_shot(self, victim: dict[str, Any], snap: dict[str, Any], prev: dict[str, Any]) -> bool:
        poss = self.possessed or self.last_possessed
        if not poss:
            return False
        if not self.possessed and time.monotonic() - self.last_possessed_time > 1.5:
            return False
        bullets = [o for o in list(snap["objects"].values()) + [o for _, o in self.recent] if o["type"] == T_BULLET]
        if any(b.get("parent") == poss for b in bullets):
            return True
        shooter = snap["objects"].get(poss) or prev["objects"].get(poss)
        if shooter is None:
            return False
        previous = prev["objects"].get(poss, shooter)
        fired = shooter.get("motion") in (6, 13, 14, 43, 44) or previous.get("motion") in (6, 13, 14, 43, 44)
        fired = fired or any(o["type"] == T_SLIG and o["ptr"] == poss and o.get("motion") in (6, 14, 43, 44) for _, o in self.recent)
        if not fired:
            return False
        # Do not attribute another Slig's shot to the possessed one when
        # another Slig was firing and no possessed bullet was observed.
        others = [o for o in list(prev["objects"].values()) + list(snap["objects"].values())
                  if o["type"] == T_SLIG and o["ptr"] not in (poss, victim["ptr"]) and o.get("motion") in (6, 43)]
        return not others

    def _abe_death(self, a: dict[str, Any], old: dict[str, Any], snap: dict[str, Any], prev: dict[str, Any]) -> None:
        self.p["death_count"] += 1
        motions = {a["motion"], a["next_motion"], old["motion"], old["next_motion"]}
        cause = ""
        if self._electric(a, snap):
            cause = "electricity"
        elif motions & {59, 86}:
            cause = "falling"
        elif motions & {164}:
            cause = "gas"
        elif motions & {140, 141, 126}:
            cause = "bees"
        elif self._near(a, (T_EXPLOSION,), 160, snap):
            cause = "explosives"
        elif self._near(a, (T_SAW,), 130, snap):
            cause = "meat_saw"
        elif motions & {147, 148}:
            cause = "shot"
        else:
            choices: list[tuple[float, str]] = []
            for typ, name, radius in (
                (T_SLOG, "slog", 150), (T_PARAMITE, "paramite", 150),
                (T_SCRAB, "scrab", 150), (T_BAT, "bats", 120),
                (T_FALLING, "falling_objects", 130), (T_BEES, "bees", 120),
                (T_ROLLING, "rolling", 130),
            ):
                for o in self._near(a, (typ,), radius, snap):
                    choices.append((_dist(a, o), name))
            if choices:
                cause = min(choices)[1]
            elif a["shot"] or old["shot"]:
                cause = "shot"
        if cause == "shot" and self._possessed_shot(a, snap, prev):
            self.unlock("old_habits_die_hard")
        if cause in CLUMSY or cause in TASTY:
            if cause not in self.p["deaths"]:
                self.p["deaths"].append(cause)

    def update(self, s: dict[str, Any]) -> None:
        now = time.monotonic()
        self.recent = [(t, o) for t, o in self.recent if now - t <= 1.5]
        if s["preview"]:
            self.unlock("find_your_way")
            return

        prev = self.prev
        level = s["level"]
        last_level = self.p.get("last_level", 0)
        # Starting over before the return to RuptureFarms begins a new playthrough.
        if last_level in (6, 10, 12, 13) and level in (1, 2, 3, 4, 5, 8, 9, 14, 15):
            self.p["shrykull_portals"] = []
        self.p["last_level"] = level

        for slug, ok in evaluate_state(s).items():
            if ok and slug != PLATINUM:
                self.unlock(slug)

        objs = s["objects"]
        a = s["abe"]
        controlled = objs.get(s["controlled"])
        possessing = bool(controlled and controlled["type"] == T_SLIG and
                          (controlled["flags"] & 2 or controlled["brain"] == 0x46C190))
        if possessing:
            self.possessed = controlled["ptr"]
            self.last_possessed = controlled["ptr"]
            self.last_possessed_time = now
            self.unlock("spiritual_break_in")
            if not prev or prev.get("controlled") != s["controlled"]:
                self.p["possessions"] += 1
        else:
            self.possessed = 0

        loaded = a["motion"] == 62
        discontinuous = (
            prev is None or prev.get("pid") != s.get("pid") or prev["hero"] != s["hero"]
            or s["frame"] < prev["frame"]
            or (loaded and prev["abe"]["motion"] != 62)
        )
        if discontinuous:
            self.grenades.clear()
            self.recent.clear()
            self.sleeping.clear()
        else:
            po = prev["objects"]
            same_level = prev["level"] == level
            same_camera = (prev["camera_level"], prev["camera_path"], prev["camera_id"]) == (
                s["camera_level"], s["camera_path"], s["camera_id"])
            old_a = prev["abe"]
            if old_a["health"] > 0 and a["health"] <= 0:
                self._abe_death(a, old_a, s, prev)

            for ptr, o in objs.items():
                old = po.get(ptr)
                if old is not None and old["type"] != o["type"]:
                    old = None
                typ = o["type"]
                if typ == T_GRENADE:
                    g = self.grenades.get(ptr)
                    if g is None or (old is None):
                        g = {"touched": False, "seen_air": False}
                        self.grenades[ptr] = g
                    if o["state"] in (3, 4):
                        g["seen_air"] = True
                    if o["state"] == 5 or o["bounces"] > 0:
                        g["touched"] = True
                    if old is not None and old["state"] in (3, 4) and o["state"] in (3, 4):
                        # A horizontal reversal or a floor bounce indicates contact.
                        if old["vx"] * o["vx"] < 0 or (old["vy"] > 0 and o["vy"] < 0):
                            g["touched"] = True
                    if o["state"] in (6, 7) and old is not None and old["state"] in (3, 4):
                        g["exploded"] = now
                        g["x"], g["y"] = o["x"], o["y"]
                        g["level"], g["path"] = o["level"], o["path"]

                if typ in (T_SLIG, T_SLOG):
                    asleep = (o["motion"] == 33 or o.get("brain") == SLIG_BRAIN_SLEEP) if typ == T_SLIG else (
                        o["motion"] == 16 or bool(o.get("asleep")))
                    if asleep and o["health"] > 0:
                        self.sleeping.add(ptr)
                    elif ptr in self.sleeping:
                        self.sleeping.discard(ptr)
                        if o["health"] > 0 and not o["dead"] and not (o["flags"] & 2):
                            self.p["wakes"] += 1

                if typ == T_SLIG and old is not None and old["health"] > 0 and a["health"] > 0:
                    was_possessed = bool(old["flags"] & 2) or ptr == self.last_possessed and (now - self.last_possessed_time <= 1.5)
                    died = o["health"] <= 0
                    if died:
                        electric = self._electric(o, s)
                        explosions = self._near(o, (T_EXPLOSION,), 170, s)
                        saws = self._near(o, (T_SAW,), 100, s)
                        if explosions and not electric and (not saws or min(_dist(o, e) for e in explosions) <= min(_dist(o, e) for e in saws)):
                            self.unlock("explosive")
                        if was_possessed and electric:
                            self.unlock("flash_fried")
                        if was_possessed and (o["motion"] in (35, 45) or o["next_motion"] in (35, 45)):
                            if self._near(o, (T_SLOG,), 180, s):
                                self.unlock("its_a_slog_eat_slig_world")
                        if not was_possessed and o["shot"] and self._possessed_shot(o, s, prev):
                            self.unlock("played_and_betrayed")
                    if was_possessed and (o["brain"] == SLIG_BRAIN_DROP or (died and o["motion"] == 42)):
                        self.unlock("echoed_descent")

                if typ == T_ORB:
                    if o["state"] in (1, 2) and not o["dead"]:
                        if "orb" not in self.p["security"]:
                            self.p["security"].append("orb")

                if typ == T_DETECTOR and o["alarm"]:
                    if self._detector_abe(o, a, s):
                        if "motion_detector" not in self.p["security"]:
                            self.p["security"].append("motion_detector")

                if typ == T_ROLLING and o["state"] in (1, 2, 3):
                    self.unlock("indiana_abe")

                if typ == T_SCRAB and o["fight"]:
                    other = objs.get(o["fight"])
                    if other and other["type"] == T_SCRAB and (o["motion"] == 23 or other["motion"] == 23):
                        if _dist(a, o) <= 700 or (s["controlled"] in objs and _dist(objs[s["controlled"]], o) <= 700):
                            self.unlock("territorial_creatures")

                if typ == T_PORTAL and o["portal_type"] == 2 and level in (12, 13):
                    if o["state"] == 10 and s["have_shrykull"]:
                        self._record_shrykull(s, o)

            # Objects can disappear between polls; retain evidence from the previous snapshot.
            if same_level:
                for ptr, old in po.items():
                    cur = objs.get(ptr)
                    if old["type"] == T_ORB and not old["dead"] and (cur is None or cur["dead"]):
                        if same_camera and a["health"] > 0:
                            for g in self.grenades.values():
                                if "exploded" in g and now - g["exploded"] <= 1.5 and not g["touched"] and g["seen_air"]:
                                    if _dist(old, g) <= 180:
                                        self.unlock("trickshot")
                    if old["type"] == T_SLIG and old["health"] > 0 and cur is None and same_camera and a["health"] > 0:
                        if self._near(old, (T_EXPLOSION,), 120, s) and not self._near(old, (T_SAW,), 100, s):
                            self.unlock("explosive")

                # Fallback for a portal whose collapse state was missed between polls.
                if level in (12, 13) and s["have_shrykull"] and not prev["have_shrykull"]:
                    portals = [o for o in objs.values() if o["type"] == T_PORTAL and o["portal_type"] == 2]
                    if portals:
                        self._record_shrykull(s, min(portals, key=lambda o: _dist(a, o)))

        # Initial attachment can still observe persistent active states.
        if discontinuous:
            for o in objs.values():
                if o["type"] == T_ROLLING and o["state"] in (1, 2, 3):
                    self.unlock("indiana_abe")
                if o["type"] == T_SLIG and o["motion"] == 33:
                    self.sleeping.add(o["ptr"])
                if o["type"] == T_SLOG and (o["motion"] == 16 or o.get("asleep")):
                    self.sleeping.add(o["ptr"])

        for o in objs.values():
            if o["type"] in (T_ENDER,) and level == 12 and o["state"] in (1, 2, 3, 4):
                self.unlock("abes_fate")
            if o["type"] in (T_EXPLOSION, T_ELECTROCUTE, T_BULLET, T_SLOG, T_PARAMITE, T_SCRAB,
                             T_BAT, T_FALLING, T_BEES, T_SAW, T_ROLLING) or (
                                 o["type"] == T_SLIG and o["motion"] in (6, 14, 43, 44)):
                self.recent.append((now, o))
        if len(self.recent) > 1500:
            self.recent = self.recent[-1500:]
        for ptr in list(self.grenades):
            if ptr not in objs and now - self.grenades[ptr].get("exploded", 0) > 1.5:
                del self.grenades[ptr]

        d = set(self.p["deaths"])
        if CLUMSY <= d:
            self.unlock("abe_the_clumsy")
        if TASTY <= d:
            self.unlock("abe_the_tasty")
        if {"orb", "motion_detector"} <= set(self.p["security"]):
            self.unlock("abe_the_flawed")
        if self.p["wakes"] >= 10:
            self.unlock("heavy_footed")
        if len(self.p["shrykull_portals"]) >= 3:
            self.unlock("devine_retribution")
        self.prev = s

    def _detector_abe(self, detector: dict[str, Any], a: dict[str, Any], s: dict[str, Any]) -> bool:
        # The detector stores only a boolean. Require Abe to be moving nearby
        # and controlling himself, rather than counting another creature's alarm.
        if s["controlled"] != s["hero"] or a["health"] <= 0:
            return False
        if a["motion"] in (0, 19, 66, 62, 60):
            return False
        return (detector["level"], detector["path"]) == (a["level"], a["path"]) and _dist(detector, a) <= 700

    def _record_shrykull(self, s: dict[str, Any], portal: dict[str, Any]) -> None:
        key = f"{s['level']}:{s['path']}:{int(portal['x'])}:{int(portal['y'])}"
        if key not in self.p["shrykull_portals"]:
            self.p["shrykull_portals"].append(key)


def default_state_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        return base / "LegacyAchievements" / "abes_oddysee_state.json"
    return Path.home() / ".local" / "share" / "LegacyAchievements" / "abes_oddysee_state.json"


def steam_library_roots() -> list[Path]:
    candidates: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            for root, key, name in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(root, key) as k:
                        candidates.append(Path(winreg.QueryValueEx(k, name)[0]))
                except OSError:
                    pass
        except ImportError:
            pass
        candidates += [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Steam",
            Path(r"C:\Steam"), Path(r"D:\SteamLibrary"), Path(r"E:\SteamLibrary"),
        ]
    else:
        home = Path.home()
        candidates += [home / ".local/share/Steam", home / ".steam/steam", home / ".steam/root"]
    out: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            out.append(p)

    for base in candidates:
        add(base)
        try:
            txt = (base / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', txt):
            value = m.group(1).replace("\\\\", "\\")
            if ":" in value or value.startswith("/"):
                add(Path(value))
    return out


class AbesOddyseeAdapter(GameAdapter):
    """Adapter for Oddworld: Abe's Oddysee (15700)."""

    appid = APPID
    title = "Oddworld: Abe's Oddysee"
    short_name = "Abe's Oddysee"
    process_names = ("abewin.exe",)
    default_test_slug = "first_step_to_freedom"
    catalog = CATALOG
    detection_status = "verified"

    def __init__(self, memory_backend: AbeMemoryBackend | None = None, state_path: Path | str | None = None) -> None:
        self.memory_poller = AbeMemoryPoller(backend=memory_backend)
        self._injected = memory_backend is not None
        if state_path is not None:
            self.state_path: Path | None = Path(state_path)
        elif self._injected:
            self.state_path = None
        else:
            self.state_path = default_state_path()
        self._lock = threading.RLock()
        self.progress = self._load_progress()
        self.tracker = AbeLiveTracker(self.progress)
        self._announced: set[str] = set()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def _load_progress(self) -> dict[str, Any]:
        p = _default_progress()
        if self.state_path is None:
            return p
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return p
        if not isinstance(data, dict) or data.get("version") != 1:
            return p
        for key, default in p.items():
            value = data.get(key, default)
            if type(value) is type(default):
                p[key] = value
        p["unlocked"] = [x for x in p["unlocked"] if isinstance(x, str) and x in SLUGS]
        for key in ("deaths", "security", "shrykull_portals"):
            p[key] = [x for x in p[key] if isinstance(x, str)]
        for key in ("wakes", "possessions", "death_count"):
            p[key] = max(0, p[key])
        return p

    def _persist(self) -> None:
        if self.state_path is None:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.progress, indent=2), encoding="utf-8")
            os.replace(tmp, self.state_path)
        except OSError:
            pass

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = super().save_dirs(extra_dirs)
        seen = {str(p).lower() for p in out}

        def add(p: Path) -> None:
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                out.append(p)

        installs: list[Path] = []
        for lib in steam_library_roots():
            name = INSTALL_DIR
            manifest = lib / "steamapps" / "appmanifest_15700.acf"
            try:
                m = re.search(r'"installdir"\s+"([^"]+)"', manifest.read_text(encoding="utf-8", errors="ignore"), re.I)
                if m and "/" not in m.group(1) and "\\" not in m.group(1) and m.group(1) not in (".", ".."):
                    name = m.group(1)
            except OSError:
                pass
            installs.append(lib / "steamapps" / "common" / name)
            if name != INSTALL_DIR:
                installs.append(lib / "steamapps" / "common" / INSTALL_DIR)
        for p in installs:
            add(p)
        if sys.platform == "win32":
            local = os.environ.get("LOCALAPPDATA", "")
            if local:
                vs = Path(local) / "VirtualStore"
                for p in installs:
                    parts = p.parts[1:] if p.anchor else p.parts
                    if parts:
                        add(vs.joinpath(*parts))
                for pf in ("Program Files (x86)", "Program Files"):
                    add(vs / pf / "Steam" / "steamapps" / "common" / INSTALL_DIR)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[tuple[float, Path]] = []
        seen: set[str] = set()
        for d in self.save_dirs(extra_dirs):
            try:
                entries = list(d.iterdir())
            except OSError:
                continue
            for p in entries:
                if p.suffix.lower() != ".sav":
                    continue
                try:
                    if not p.is_file():
                        continue
                    st = p.stat()
                except OSError:
                    continue
                key = str(p).lower()
                if key not in seen and st.st_size == SAVE_SIZE:
                    seen.add(key)
                    found.append((st.st_mtime, p))
        found.sort(key=lambda t: t[0], reverse=True)
        return [p for _, p in found]

    def load_save_file(self, path: Path) -> dict[str, Any]:
        return parse_save_bytes(Path(path).read_bytes())

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            return parse_save_bytes(data)
        except (ValueError, struct.error):
            return None

    def _finish(self) -> None:
        unlocked = set(self.progress["unlocked"])
        if all(slug in unlocked for slug in SLUGS if slug != PLATINUM):
            self.tracker.unlock(PLATINUM)

    def _drain(self, source: str) -> list[tuple[str, str]]:
        self._finish()
        unlocked = set(self.progress["unlocked"])
        out = []
        for slug in [x for x in SLUGS if x != PLATINUM] + [PLATINUM]:
            if slug in unlocked and slug not in self._announced:
                self._announced.add(slug)
                title = (CATALOG.get(slug) or {}).get("title", slug)
                out.append((slug, f"{title} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        with self._lock:
            before = copy.deepcopy(self.progress)
            for slug, ok in evaluate_state(parsed).items():
                if ok and slug != PLATINUM:
                    self.tracker.unlock(slug)
            out = self._drain("save")
            if before != self.progress:
                self._persist()
            return out

    def sample_live(self) -> bool:
        with self._lock:
            snap = self.memory_poller.read_snapshot()
            if snap is None:
                # Preserve the baseline across brief camera transitions so a
                # death or kill during the transition is not lost.
                if self.memory_poller.backend is None or self.memory_poller.last_error in (
                    "Main menu is open", "Attract mode or demo playback", "AbeWin.exe is not running"):
                    self.tracker.reset_baseline()
                return False
            before = copy.deepcopy(self.progress)
            self.tracker.update(snap)
            self._finish()
            if before != self.progress:
                self._persist()
            return True

    def _run_background(self) -> None:
        while not self._stop.is_set():
            try:
                self.sample_live()
            except Exception:
                pass
            delay = 0.05 if self.memory_poller.backend is not None else 1.0
            self._stop.wait(delay)

    def poll_telemetry(self) -> list[tuple[str, str]]:
        with self._lock:
            if not self._injected and sys.platform == "win32":
                # Sample faster than the main watcher loop to catch short-lived
                # bullets, explosions, and death animations.
                if self._thread is None or not self._thread.is_alive():
                    self._thread = threading.Thread(target=self._run_background, name="AbeOddyseeLive", daemon=True)
                    self._thread.start()
            else:
                self.sample_live()
            return self._drain("live")

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        with self._lock:
            self.memory_poller.close()

    def format_save(self, parsed: dict[str, Any]) -> str:
        level = int(parsed.get("level", 0))
        return f"[Abe's Oddysee save] {LEVELS.get(level, level)}, {parsed.get('rescued_mudokons', 0)} Mudokons saved"
