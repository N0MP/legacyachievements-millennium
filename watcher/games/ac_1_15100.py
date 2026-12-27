"""Assassin's Creed: Director's Cut Edition (Steam AppID 15100) adapter.

Read-only tracking of big-endian .sav files and live DX9/DX10 process memory.
Format and memory references: TpRedNinja/ACSaveLib and
TpRedNinja/Assassins-Creed-1-Achievement-mod (MIT).

MIT License

Copyright (c) 2026 TpRedNinja (also known as TpRedninja, TopRedNinja, NotTpRedNinja and NotTopRedNinja)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import struct
import sys
import time
import zlib
from pathlib import Path

from .base import GameAdapter
from .saints_row_2_9480 import _find_module_base

APPID = 15100
MAX_SAVE_SIZE = 32 * 1024 * 1024
PREFERRED_IMAGE_BASE = 0x00400000
READ_ONLY_ACCESS = 0x0010 | 0x0400  # PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
RESOLVED_HANDLE = 0x10000000

RULES = {'the-eagle-and-the-apple-1191': {'slot': 0, 'points': 100},
 'visions-of-the-future': {'slot': 1, 'points': 50},
 'personal-vendetta': {'slot': 2, 'points': 40},
 'keeper-of-the-lions-passant': {'slot': 3, 'points': 25},
 'keeper-of-the-creed': {'slot': 4, 'points': 10},
 'keeper-of-the-four-gospels': {'slot': 5, 'points': 20},
 'keeper-of-the-crescent': {'slot': 6, 'points': 20},
 'absolute-symbiosis': {'slot': 7, 'points': 45},
 'the-blood-of-a-corrupt-merchant': {'slot': 8, 'points': 25},
 'the-blood-of-a-doctor': {'slot': 9, 'points': 25},
 'the-blood-of-a-slave-trader': {'slot': 10, 'points': 25},
 'the-blood-of-the-merchant-king': {'slot': 11, 'points': 25},
 'the-blood-of-a-regent': {'slot': 12, 'points': 25},
 'the-blood-of-a-liege-lord': {'slot': 13, 'points': 25},
 'the-blood-of-a-teutonic-leader': {'slot': 14, 'points': 25},
 'the-blood-of-a-scribe': {'slot': 15, 'points': 25},
 'the-blood-of-a-nemesis': {'slot': 16, 'points': 25},
 'fearless': {'slot': 17, 'points': 25},
 'hungerer-of-knowledge': {'slot': 18, 'points': 20},
 'defender-of-the-people-acre': {'slot': 19, 'points': 20},
 'defender-of-the-people-jerusalem': {'slot': 20, 'points': 20},
 'defender-of-the-people-damascus': {'slot': 21, 'points': 20},
 'conversationalist': {'slot': 22, 'points': 20},
 'disciple-of-the-creed': {'slot': 23, 'points': 30},
 'eagles-will': {'slot': 24, 'points': 20},
 'eagles-flight': {'slot': 25, 'points': 20},
 'eagles-prey': {'slot': 26, 'points': 20},
 'blade-in-the-crowd': {'slot': 27, 'points': 30},
 'eagles-challenge': {'slot': 28, 'points': 20},
 'eagles-swiftness': {'slot': 29, 'points': 20},
 'eagles-dive': {'slot': 30, 'points': 20},
 'eagles-talon': {'slot': 31, 'points': 15},
 'eagles-dance': {'slot': 32, 'points': 10},
 'the-hands-of-a-thief': {'slot': 33, 'points': 15},
 'march-of-the-pious': {'slot': 34, 'points': 5},
 'eagles-eye': {'slot': 35, 'points': 15},
 'enemy-of-the-poor': {'slot': 36, 'points': 5},
 'gifted-escapist': {'slot': 37, 'points': 5},
 'keeper-of-the-black-cross': {'slot': 38, 'points': 10},
 'keeper-of-the-order': {'slot': 39, 'points': 10},
 'keeper-of-the-8-virtues': {'slot': 40, 'points': 10},
 'welcome-to-the-animus': {'slot': 41, 'points': 20},
 'hero-of-masyaf': {'slot': 42, 'points': 20},
 'the-punishment-for-treason': {'slot': 43, 'points': 20}}
POINTS = {slug: r["points"] for slug, r in RULES.items()}
ALL_SLUGS = list(RULES)

DEFENDERS = {
    19: ("Acre", 0x1A394504),
    20: ("Jerusalem", 0x1AB6F345),
    21: ("Damascus", 0x1A0D49D6),
}

BUILDS = {
    "assassinscreed_dx9.exe": {
        "verify_address": 0x016FE938, "verify_value": 0x00D47110,
        "manager": 0x01A11A68, "world": 0x01A29F58, "save": 0x01A1E2CC,
        "transition": 0x01A11BF0, "player": 0x01A12FB0,
    },
    "assassinscreed_dx10.exe": {
        "verify_address": 0x0174719C, "verify_value": 0x00F19F50,
        "manager": 0x0199EA18, "world": 0x029C2EE8, "save": 0x029A335C,
        "transition": 0x0199EC00, "player": 0x0199FE30,
    },
}

SIZES = {**{i: 1 for i in range(4)}, 4: 2, 5: 2,
         **{i: 4 for i in (6, 7, 10, 17, 18, 20, 21, 25, 26, 27, 28)},
         8: 8, 9: 8, 11: 8, 12: 12, 13: 16, 14: 16, 15: 36, 16: 64,
         30: 257, 31: 257, 32: 514, 33: 1028, 34: 2056, 35: 1028,
         36: 4100, 37: 1040, 38: 1040}
PROPS = {zlib.crc32(n.encode()): n for n in
         ("Configs", "Accomplishments", "State", "Monitor", "UsedEvents", "Count")}
H_CONFIGS, H_ACCOMPLISHMENTS, H_STATE = (zlib.crc32(n) for n in
                                        (b"Configs", b"Accomplishments", b"State"))
ACCOMPLISHMENT_ENUM = 0xEACDC2B9


class SaveError(ValueError):
    pass


def size(t):
    if t not in SIZES:
        raise SaveError(f"Unknown AC1 field type {t}")
    return SIZES[t]


class Reader:
    def __init__(self, data):
        self.data = data
        self.p = 0

    def take(self, n):
        if n < 0 or self.p + n > len(self.data):
            raise SaveError(f"Truncated save at offset {self.p}, need {n} bytes")
        b = self.data[self.p:self.p + n]
        self.p += n
        return b

    def u(self, n):
        return int.from_bytes(self.take(n), "big")

    def count(self, minimum=1):
        n = self.u(4)
        if n * minimum > len(self.data) - self.p:
            raise SaveError(f"Invalid count {n} at offset {self.p - 4}")
        return n


def parse_container(data):
    """Parse the unencrypted, uncompressed big-endian AC1 container."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise SaveError("Save data must be bytes")
    data = bytes(data)
    if len(data) > MAX_SAVE_SIZE:
        raise SaveError("Save file is too large")
    r = Reader(data)
    declared = r.u(4)
    if declared != len(data):
        raise SaveError(f"Declared size {declared} != actual size {len(data)}")
    if r.u(4) != 0x1234FEDC:
        raise SaveError("Not an AC1 save (bad magic)")
    version = r.u(2)
    if version != 15:
        raise SaveError(f"Unsupported AC1 save version {version}")
    objects = []
    for _ in range(r.count(16)):
        cid = r.u(4)
        fc = r.count(17)
        fields = []
        for _ in range(fc):
            is_array = r.u(1)
            if is_array not in (0, 1):
                raise SaveError(f"Invalid array flag {is_array}")
            path = [(r.u(4), r.u(2)) for _ in range(r.count(6))]
            fields.append({"is_array": is_array, "path": path})
        if r.u(4) != fc:
            raise SaveError(f"Metadata count mismatch in object {cid}")
        for f in fields:
            f["type_word"] = r.u(4)
            f["enum_type"] = r.u(4)
        area = r.u(4)
        for f in fields:
            tw = f["type_word"]
            t = (tw >> 16) & 0x3F
            if t in (24, 29):
                n = r.count()
                raw = struct.pack(">I", n) + r.take(n * size((tw >> 23) & 0x3F))
            elif t == 23:
                raw = r.take((tw & 0x7FFF) * size((tw >> 23) & 0x3F))
            else:
                raw = r.take(size(t))
            f["raw"] = raw
        objects.append({"class_id": cid, "value_area_size": area, "fields": fields})
    if r.p != len(data):
        raise SaveError("Trailing bytes in save")
    return {"version": version, "objects": objects}


def serialize(save):
    out = bytearray(b"\0" * 4)

    def u(v, n=4):
        out.extend(int(v).to_bytes(n, "big"))

    u(0x1234FEDC)
    u(save["version"], 2)
    u(len(save["objects"]))
    for o in save["objects"]:
        u(o["class_id"])
        u(len(o["fields"]))
        for f in o["fields"]:
            u(f["is_array"], 1)
            u(len(f["path"]))
            for h, i in f["path"]:
                u(h)
                u(i, 2)
        u(len(o["fields"]))
        for f in o["fields"]:
            u(f["type_word"])
            u(f["enum_type"])
        u(o["value_area_size"])
        for f in o["fields"]:
            out.extend(f["raw"])
    out[:4] = len(out).to_bytes(4, "big")
    return bytes(out)


def parse_bytes(raw):
    save = parse_container(raw)
    managers = [o for o in save["objects"] if o["class_id"] == 3010]
    if len(managers) != 1:
        raise SaveError("Expected one AC1 accomplishment manager")
    states = {}
    for f in managers[0]["fields"]:
        p = f["path"]
        if (len(p) == 3 and p[0] == (H_CONFIGS, 1)
                and p[1][0] == H_ACCOMPLISHMENTS and p[1][1] < 44
                and p[2] == (H_STATE, 65535)):
            slot = p[1][1]
            if slot in states:
                raise SaveError(f"Duplicate achievement slot {slot}")
            if (f["is_array"] != 0 or ((f["type_word"] >> 16) & 0x3F) != 25
                    or f["enum_type"] != ACCOMPLISHMENT_ENUM or len(f["raw"]) != 4):
                raise SaveError(f"Invalid achievement state field in slot {slot}")
            state = int.from_bytes(f["raw"], "big")
            if state not in (0, 1, 2):
                raise SaveError(f"Invalid achievement state {state} in slot {slot}")
            states[slot] = state
    if len(states) != 44:
        missing = sorted(set(range(44)) - set(states))
        raise SaveError(f"Missing achievement slots: {missing}")
    data = bytes(raw)
    result = {
        "kind": "save", "version": save["version"],
        "object_count": len(save["objects"]),
        "states": [states[i] for i in range(44)],
        "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
        "checksum_ok": True,
    }
    result["unlocked"] = evaluate(result)
    return result


def parse(path):
    with Path(path).open("rb") as f:
        return parse_bytes(f.read(MAX_SAVE_SIZE + 1))


def evaluate(parsed):
    states = parsed.get("states", [])
    if len(states) != 44:
        return []
    return [slug for slug, r in RULES.items() if states[r["slot"]] == 2]


def trigger_rule(slug):
    r = RULES[slug]
    slot = r["slot"]
    out = {
        "type": "ac_1",
        "save": {"object_class_id": 3010, "config": 1, "slot": slot,
                 "path": f"Configs[1].Accomplishments[{slot}].State",
                 "completed_value": 2},
        "live": {"pointer": "AccomplishmentManager", "slot": slot,
                 "state_offset": 8, "completed_value": 2},
    }
    if slot in DEFENDERS:
        city, world = DEFENDERS[slot]
        out["city_rescues"] = {
            "city": city, "world_id": f"0x{world:08X}",
            "monitor_offset": 0x14, "event": 0xF4,
            "mission_state_offset": 0x44, "completed_value": 3,
        }
    return out


# ---------------------------------------------------------------- live memory

class MemoryReadError(ValueError):
    pass


def _valid_ptr(addr):
    return isinstance(addr, int) and 0x00010000 <= addr < 0xFFFE0000


def _disk_value(path, address):
    """Read an original 32-bit value from the executable on disk (read-only)."""
    try:
        with open(path, "rb") as f:
            dos = f.read(64)
            if len(dos) != 64 or dos[:2] != b"MZ":
                return None
            pe = struct.unpack_from("<I", dos, 0x3C)[0]
            if not 64 <= pe <= 4096:
                return None
            f.seek(pe)
            head = f.read(24)
            if len(head) != 24 or head[:4] != b"PE\0\0":
                return None
            machine, sections = struct.unpack_from("<HH", head, 4)
            opt_size = struct.unpack_from("<H", head, 20)[0]
            if machine != 0x14C or not 1 <= sections <= 96 or not 32 <= opt_size <= 4096:
                return None
            opt = f.read(opt_size)
            if len(opt) != opt_size or struct.unpack_from("<H", opt, 0)[0] != 0x10B:
                return None
            image_base = struct.unpack_from("<I", opt, 28)[0]
            rva = address - image_base
            table = f.read(40 * sections)
            for i in range(sections):
                if len(table) < (i + 1) * 40:
                    return None
                _, va, raw_size, raw_ptr = struct.unpack_from("<4I", table, i * 40 + 8)
                if va <= rva and rva + 4 <= va + raw_size:
                    f.seek(raw_ptr + rva - va)
                    b = f.read(4)
                    return struct.unpack("<I", b)[0] if len(b) == 4 else None
    except (OSError, ValueError, TypeError, struct.error):
        pass
    return None


class WindowsAC1MemoryBackend:
    """Strictly read-only Windows process access."""

    def __init__(self, pid, exe_name):
        self.pid = int(pid)
        self.exe_name = exe_name.lower()
        self.handle = None
        self._base = 0
        self.exe_path = None
        if sys.platform != "win32":
            return
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.ReadProcessMemory.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k32.ReadProcessMemory.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.GetExitCodeProcess.restype = ctypes.c_int
        k32.QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.QueryFullProcessImageNameW.restype = ctypes.c_int
        self._k32 = k32
        self.handle = k32.OpenProcess(READ_ONLY_ACCESS, 0, self.pid)
        if self.handle:
            buf = ctypes.create_unicode_buffer(32768)
            n = ctypes.c_uint32(len(buf))
            if k32.QueryFullProcessImageNameW(self.handle, 0, buf, ctypes.byref(n)):
                self.exe_path = buf.value
            self._base = _find_module_base(self.pid, self.exe_name) or 0

    @property
    def attached(self):
        if not self.handle:
            return False
        code = ctypes.c_uint32()
        return bool(self._k32.GetExitCodeProcess(self.handle, ctypes.byref(code))) and code.value == 259

    def module_base(self):
        if not self._base and self.handle:
            self._base = _find_module_base(self.pid, self.exe_name) or 0
        return self._base

    def read_bytes(self, addr, size):
        if not self.handle or size <= 0 or not _valid_ptr(addr) or addr + size > 0x100000000:
            return None
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(self.handle, addr, buf, size, ctypes.byref(n))
        return buf.raw if ok and n.value == size else None

    def close(self):
        if self.handle and sys.platform == "win32":
            self._k32.CloseHandle(self.handle)
        self.handle = None

class AC1ProcessReader:
    def __init__(self, backend):
        self.backend = backend
        self.status = "inactive"
        self.previous = set()
        self.context = None
        self.snapshot = None
        self._disk_verified = None

    def reset(self):
        self.previous = set()
        self.context = None
        self.snapshot = None

    def _read(self, addr, n):
        if n <= 0 or n > 65536 or not _valid_ptr(addr) or addr + n > 0x100000000:
            raise MemoryReadError("invalid memory range")
        b = self.backend.read_bytes(addr, n)
        if b is None or len(b) != n:
            raise MemoryReadError("unreadable memory")
        return b

    def _u32(self, addr):
        return struct.unpack("<I", self._read(addr, 4))[0]

    def _ptr(self, addr):
        p = self._u32(addr)
        if not _valid_ptr(p):
            raise MemoryReadError("null or invalid pointer")
        return p

    def _check_build(self):
        exe = str(getattr(self.backend, "exe_name", "")).lower()
        build = BUILDS.get(exe)
        if build is None:
            raise MemoryReadError("unsupported executable")
        base = self.backend.module_base()
        if not base:
            raise MemoryReadError("module base unavailable")
        dos = self._read(base, 64)
        if dos[:2] != b"MZ":
            raise MemoryReadError("invalid module header")
        pe = struct.unpack_from("<I", dos, 0x3C)[0]
        if not 64 <= pe <= 4096:
            raise MemoryReadError("invalid PE offset")
        hdr = self._read(base + pe, 26)
        if (hdr[:4] != b"PE" + bytes(2) or struct.unpack_from("<H", hdr, 4)[0] != 0x14C
                or struct.unpack_from("<H", hdr, 24)[0] != 0x10B):
            raise MemoryReadError("unsupported executable format")
        delta = base - PREFERRED_IMAGE_BASE
        actual = self._u32(build["verify_address"] + delta)
        if actual != build["verify_value"] + delta:
            # ASI mods such as AC1Ach hook this vtable entry. Accept the hook only
            # when the executable on disk still contains the original build value.
            path = getattr(self.backend, "exe_path", None)
            if self._disk_verified is None and path:
                self._disk_verified = (
                    _disk_value(path, build["verify_address"]) == build["verify_value"])
            if not self._disk_verified or not _valid_ptr(actual):
                raise MemoryReadError("unsupported build signature")
        return build, delta

    def _context(self, build, delta):
        world_obj = self._ptr(build["world"] + delta)
        world = self._u32(world_obj + 0xFC)
        if world in (0, 0x1E3889FE, 0x1A06968B):
            raise MemoryReadError("menu or loading")
        transition = self._ptr(build["transition"] + delta)
        loading = self._u32(transition + 0x12C)
        if loading and self._u32(loading + 0x0C) != 0:
            raise MemoryReadError("world is loading")
        player = self._ptr(build["player"] + delta)
        player_id = self._read(player + 0xA8, 1)[0]
        if player_id not in (1, 9):
            raise MemoryReadError("player unavailable")
        save_name = b""
        try:
            save_mgr = self._ptr(build["save"] + delta)
            writer = self._ptr(save_mgr + 0x9C)
            save_name = self._read(writer + 0x1C, 39).split(bytes(1), 1)[0]
        except MemoryReadError:
            pass
        return (world_obj, world, player_id, save_name)

    def _array(self, build, delta):
        manager = self._ptr(build["manager"] + delta)
        configs = self._ptr(manager + 8)
        config = self._ptr(configs + 4)
        return self._ptr(config + 8)

    def _city_rescues(self, accomplishment, slot, context):
        """Return (completed, total), or None if the city list is unavailable."""
        _, world, player_id, _ = context
        if player_id != 1 or world != DEFENDERS[slot][1]:
            return None
        try:
            monitor = self._ptr(accomplishment + 0x14)
            if self._u32(monitor + 8) != 0xF4:
                return None
            table = self._ptr(monitor + 0x18)
            entries = self._ptr(table + 0x0C)
            if (self._u32(table + 0x10) & 0x3FFF) != 1:
                return None
            world_ref, listing, header = struct.unpack("<3I", self._read(entries, 12))
            count = header & 0x3FFF
            if not 1 <= count <= 255 or not _valid_ptr(listing):
                return None
            world_obj = self._ptr(world_ref)
            if not (self._u32(world_ref + 8) & RESOLVED_HANDLE):
                return None
            handles = self._read(listing, count * 4)
            completed = 0
            seen = set()
            for handle in struct.unpack(f"<{count}I", handles):
                if not _valid_ptr(handle):
                    return None
                if not (self._u32(handle + 8) & RESOLVED_HANDLE):
                    return None
                item = self._ptr(handle)
                if item in seen:
                    return None
                seen.add(item)
                state = self._u32(item + 0x44)
                if state > 3:
                    return None
                if state == 3:
                    completed += 1
            # Reject a list that changed while it was being read.
            if (self._ptr(accomplishment + 0x14) != monitor
                    or self._ptr(monitor + 0x18) != table
                    or self._ptr(table + 0x0C) != entries
                    or (self._u32(table + 0x10) & 0x3FFF) != 1
                    or struct.unpack("<3I", self._read(entries, 12)) != (world_ref, listing, header)
                    or self._read(listing, count * 4) != handles
                    or self._ptr(world_ref) != world_obj
                    or not (self._u32(world_ref + 8) & RESOLVED_HANDLE)):
                return None
            return completed, count
        except MemoryReadError:
            return None

    def poll(self):
        try:
            build, delta = self._check_build()
            context = self._context(build, delta)
            array = self._array(build, delta)
            holders = struct.unpack("<44I", self._read(array, 44 * 4))
            objects = [self._ptr(h) for h in holders]
            if len(set(objects)) != 44:
                raise MemoryReadError("duplicate accomplishment objects")
            states = [self._u32(o + 8) for o in objects]
            if any(s not in (0, 1, 2) for s in states):
                raise MemoryReadError("invalid accomplishment state")
            found = set(evaluate({"states": states}))
            rescues = {}
            for slot, (city, world) in DEFENDERS.items():
                slug = ALL_SLUGS[slot]
                if slug in found:
                    continue
                progress = self._city_rescues(objects[slot], slot, context)
                if progress is not None:
                    rescues[city] = progress
                    if progress[0] == progress[1]:
                        found.add(slug)
            if (self._context(build, delta) != context
                    or self._array(build, delta) != array
                    or struct.unpack("<44I", self._read(array, 44 * 4)) != holders
                    or [self._ptr(h) for h in holders] != objects):
                raise MemoryReadError("game state changed during read")
            key = (context, array, tuple(objects))
            if key != self.context:
                self.previous = set()
            self.context = key
            stable = found & self.previous
            self.previous = found
            self.snapshot = {"states": states, "world": context[1], "rescues": rescues}
            self.status = "live"
            return stable
        except (MemoryReadError, OSError, ValueError, struct.error, TypeError, AttributeError) as exc:
            self.reset()
            self.status = "unsupported" if str(exc).startswith("unsupported") else "waiting"
            return set()


class AC1MemoryPoller:
    """Watch both renderer executables; Steam starts them through a launcher."""

    def __init__(self, backend=None):
        self._injected = backend is not None
        self.readers = {}
        self.status = "inactive"
        self._last_scan = -10.0
        if backend is not None:
            backends = backend if isinstance(backend, (list, tuple)) else [backend]
            for i, b in enumerate(backends):
                self.readers[i] = AC1ProcessReader(b)

    @property
    def snapshots(self):
        return [r.snapshot for r in self.readers.values() if r.snapshot is not None]

    def close(self):
        if not self._injected:
            for r in self.readers.values():
                r.backend.close()
            self.readers.clear()
        else:
            for r in self.readers.values():
                r.reset()
        self.status = "inactive"

    def _scan(self):
        for key, r in list(self.readers.items()):
            if not r.backend.attached:
                r.backend.close()
                del self.readers[key]
        now = time.monotonic()
        if now - self._last_scan < 2.0:
            return
        self._last_scan = now
        if sys.platform != "win32":
            return
        from . import _running_process_ids
        for exe in BUILDS:
            for pid in _running_process_ids(exe):
                key = (exe, pid)
                if key in self.readers:
                    continue
                b = WindowsAC1MemoryBackend(pid, exe)
                if b.attached:
                    self.readers[key] = AC1ProcessReader(b)
                else:
                    b.close()

    def poll(self):
        if not self._injected:
            try:
                self._scan()
            except (OSError, ValueError, AttributeError):
                pass
        found = set()
        for r in self.readers.values():
            found.update(r.poll())
        statuses = {r.status for r in self.readers.values()}
        self.status = next((s for s in ("live", "waiting", "unsupported") if s in statuses), "inactive")
        return found


# ---------------------------------------------------------------- save discovery

def default_state_path():
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser() / "ac_1_15100_state.json"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "ac_1_15100_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "ac_1_15100_state.json"


def _expand(value):
    def repl(match):
        return os.environ.get(match.group(1), match.group(0))
    return os.path.expandvars(re.sub(r"%([^%]+)%", repl, str(value)))


def discover_save_dirs():
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    roaming = []
    if os.environ.get("APPDATA", "").strip():
        roaming.append(Path(_expand(os.environ["APPDATA"].strip())))
    roaming.append(home / "AppData" / "Roaming")
    if sys.platform != "win32":
        for steam in (home / ".steam" / "steam", home / ".local" / "share" / "Steam",
                      home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam"):
            users = steam / "steamapps" / "compatdata" / str(APPID) / "pfx" / "drive_c" / "users"
            for user in ("steamuser", home.name):
                roaming.append(users / user / "AppData" / "Roaming")
    out, seen = [], set()
    for base in roaming:
        p = base / "Ubisoft" / "Assassin's Creed" / "Saved Games"
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def _load_catalog():
    p = Path(__file__).resolve().parents[2] / "data" / "15100.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


class AC1Adapter(GameAdapter):
    appid = APPID
    title = "Assassin's Creed: Director's Cut Edition"
    short_name = "Assassin's Creed"
    process_names = ("assassinscreed_dx9.exe", "assassinscreed_dx10.exe")
    default_test_slug = "welcome-to-the-animus"
    detection_status = "verified"

    def __init__(self, memory_backend=None, state_path=None):
        self._announced = set()
        self.catalog = _load_catalog()
        self.state_path = Path(state_path) if state_path is not None else default_state_path()
        self.progress = {"unlocked": []}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("unlocked"), list):
                saved = {s for s in data["unlocked"] if isinstance(s, str)}
                self.progress["unlocked"] = [s for s in ALL_SLUGS if s in saved]
        except (OSError, ValueError, TypeError):
            pass
        self._stored = json.dumps(self.progress, sort_keys=True)
        self.memory_poller = AC1MemoryPoller(memory_backend)
        self._discovery_cache = None
        self._discovery_time = -100.0
        self._snapshots = {}

    def save_dirs(self, extra_dirs=None):
        out = super().save_dirs([_expand(p) for p in (extra_dirs or [])])
        now = time.monotonic()
        if self._discovery_cache is None or now - self._discovery_time > 5:
            self._discovery_cache = discover_save_dirs()
            self._discovery_time = now
        seen = {str(p).lower() for p in out}
        for p in self._discovery_cache:
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                out.append(p)
        return out

    def list_save_files(self, extra_dirs=None):
        found, seen = [], set()

        def add(p):
            try:
                if p.suffix.lower() != ".sav" or not p.is_file():
                    return
                st = p.stat()
                key = str(p).lower()
                if st.st_size == 0 or st.st_size > MAX_SAVE_SIZE or key in seen:
                    return
                seen.add(key)
                found.append((-st.st_mtime, str(p), p))
            except OSError:
                return

        def scan(d, depth):
            try:
                entries = list(d.iterdir())
            except OSError:
                return
            for p in entries:
                try:
                    if p.is_dir():
                        if depth > 0 and not p.is_symlink():
                            scan(p, depth - 1)
                    else:
                        add(p)
                except OSError:
                    continue

        for d in self.save_dirs(extra_dirs):
            try:
                if d.is_file():
                    add(d)
                elif d.is_dir():
                    scan(d, 1)
            except OSError:
                continue
        found.sort(key=lambda x: x[:2])
        return [p for _, _, p in found]
    def file_snapshot(self, path):
        """Read saves each poll, including updates that preserve the file size."""
        path = Path(path)
        try:
            before = path.stat()
            sig = (before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_ino)
            if before.st_size > MAX_SAVE_SIZE:
                return None
            with path.open("rb") as f:
                data = f.read(MAX_SAVE_SIZE + 1)
            after = path.stat()
            if len(data) > MAX_SAVE_SIZE:
                return None
            if (after.st_size, after.st_mtime_ns, after.st_ctime_ns, after.st_ino) != sig:
                return None
            key = str(path)
            cached = self._snapshots.get(key)
            if cached and cached[1]["data"] == data:
                return cached[1]
            snap = {"path": str(path), "size": len(data), "mtime": after.st_mtime,
                    "sha256": hashlib.sha256(data).hexdigest(), "data": data}
            if len(self._snapshots) >= 256 and key not in self._snapshots:
                self._snapshots.pop(next(iter(self._snapshots)))
            self._snapshots[key] = (sig, snap)
            return snap
        except OSError:
            return None

    def parse_save(self, data):
        try:
            return parse_bytes(data)
        except (ValueError, struct.error, IndexError, TypeError, OverflowError, KeyError):
            return None

    def parse_save_path(self, path, data):
        if Path(path).suffix.lower() != ".sav":
            return None
        return self.parse_save(data)

    def _store(self):
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self.progress), encoding="utf-8")
            os.replace(tmp, self.state_path)
            self._stored = json.dumps(self.progress, sort_keys=True)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _unlocks(self, slugs, source):
        selected = set(slugs) | set(self.progress["unlocked"])
        self.progress["unlocked"] = [s for s in ALL_SLUGS if s in selected]
        if json.dumps(self.progress, sort_keys=True) != self._stored:
            self._store()
        out = []
        for slug in ALL_SLUGS:
            if slug in selected and slug not in self._announced:
                self._announced.add(slug)
                title = (self.catalog.get(slug) or {}).get("title", slug)
                out.append((slug, f"{title} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed):
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        try:
            found = evaluate(parsed)
        except (ValueError, KeyError, TypeError):
            return []
        return self._unlocks(found, "save")

    def poll_telemetry(self):
        live = self.memory_poller.poll()
        if not live and not self.progress["unlocked"]:
            return []
        return self._unlocks(live, "live" if live else "saved progress")

    def close(self):
        self.memory_poller.close()
        self._snapshots.clear()

    def format_save(self, parsed):
        return (f"[Assassin's Creed: save version {parsed['version']}; "
                f"{len(parsed['unlocked'])} achievements]")


AC1Adapter.catalog = _load_catalog()
