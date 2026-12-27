r"""Syberia II (Steam AppID 46510) adapter.

Read-only PC save parser, persistent cumulative tracking, a play-session timer,
and signature-checked read-only live memory polling.
"""
from __future__ import annotations

import atexit
import copy
import ctypes
import hashlib
import json
import math
import os
import re
import struct
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

try:
    from .base import GameAdapter
except ImportError:
    class GameAdapter:  # Standalone use outside the watcher package.
        appid = 0
        title = ""
        short_name = ""
        process_names: tuple[str, ...] = ()
        default_test_slug = ""
        catalog: dict[str, dict[str, Any]] = {}
        detection_status = "scaffold"

        def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
            out: list[Path] = []
            seen: set[str] = set()
            for raw in extra_dirs or []:
                p = Path(os.path.expandvars(str(raw)))
                if str(p).lower() not in seen:
                    seen.add(str(p).lower())
                    out.append(p)
            return out

        def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
            return []

        def parse_save(self, data: bytes) -> dict[str, Any] | None:
            return None

        def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
            return []

        def format_save(self, parsed: dict[str, Any]) -> str:
            return str(parsed)

        def inspect_save(self, path: Path, search_studs: int | None = None,
                         search_gold_bricks: int | None = None) -> dict[str, Any]:
            data = Path(path).read_bytes()
            parsed = self.parse_save(data)
            return {"path": str(path), "size": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "parsed_summary": self.format_save(parsed) if parsed else None}


APPID = 46510
SAVE_VERSION = 10001
HEADER_SIZE = 100
THUMBNAIL_SIZE = 65536
MAX_SAVE_SIZE = 16 * 1024 * 1024
BLOCKS = (("dialogues", 32), ("states", 28), ("items", 28), ("scenes", 12), ("history", 28))
OLD_SCHOOL_LIMIT = 6 * 60 * 60
ENDING_CINEMATIC = "cin40003"

_BUILTIN_CATALOG: dict[str, dict[str, Any]] = {'doctor_walker': {'title': 'Doctor Walker', 'description': 'Take Hans to the Patriarch', 'points': 60, 'hidden': True}, 'beastmaster': {'title': 'Beastmaster', 'description': 'Get a Youki friend', 'points': 60, 'hidden': True}, 'flying_kate': {'title': 'Flying Kate', 'description': "Use Boris's plane", 'points': 60, 'hidden': True}, 'hansception': {'title': 'Hansception', 'description': 'Enter the dream', 'points': 60, 'hidden': True}, 'heartless': {'title': 'Heartless', 'description': "Witness Oscar's sacrifice", 'points': 60, 'hidden': True}, 'at_the_edge_of_the_world': {'title': 'At the edge of the world', 'description': 'Find Syberia', 'points': 60, 'hidden': True}, 'memory_from_aralbad': {'title': 'Memory from Aralbad', 'description': 'Read what happened to Helena Romanski', 'points': 60, 'hidden': False}, 'trick_or_treat': {'title': 'Trick or Treat', 'description': 'Get Candyroff phone number', 'points': 60, 'hidden': False}, 'among_our_own': {'title': 'Among our own', 'description': 'Finish the game', 'points': 120, 'hidden': False}, 'gossip': {'title': 'Gossip', 'description': 'Talk with every character', 'points': 120, 'hidden': False}, 'snoop': {'title': 'Snoop', 'description': 'Find all the game items', 'points': 120, 'hidden': False}, 'old_school': {'title': 'Old School', 'description': 'Finish the game in difficult mode in less than 6 hours', 'points': 160, 'hidden': False}}


def _load_catalog() -> dict[str, dict[str, Any]]:
    catalog = copy.deepcopy(_BUILTIN_CATALOG)
    parents = Path(__file__).resolve().parents
    if len(parents) > 2:
        p = parents[2] / "data" / "46510.json"
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            for a in data.get("achievements", []):
                if a.get("slug") in catalog:
                    catalog[a["slug"]].update(a)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    return catalog


CATALOG = _load_catalog()


def parse_save_bytes(data: bytes) -> dict[str, Any]:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("Save data must be bytes")
    data = bytes(data)
    if len(data) < HEADER_SIZE + THUMBNAIL_SIZE or len(data) > MAX_SAVE_SIZE:
        raise ValueError("Invalid Syberia II save size")
    header = struct.unpack_from("<6i", data, 0)
    if header[0] != SAVE_VERSION:
        raise ValueError("Unsupported Syberia II save version")
    counts = header[1:]
    if any(n < 0 or n > 65536 for n in counts):
        raise ValueError("Invalid Syberia II record counts")
    expected = HEADER_SIZE + sum(n * size for n, (_, size) in zip(counts, BLOCKS)) + THUMBNAIL_SIZE
    if expected != len(data):
        raise ValueError("Syberia II save length does not match its record counts")
    date = struct.unpack_from("<5i", data, 24)
    year, month, day, hour, minute = date
    if not (1990 <= year <= 2200 and 1 <= month <= 12 and 1 <= day <= 31
            and 0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Invalid Syberia II save date")
    scene = struct.unpack_from("<i", data, 68)[0]
    out: dict[str, Any] = {
        "checksum_ok": True, "version": SAVE_VERSION, "counts": list(counts),
        "date": list(date), "scene": scene,
        "extra": list(struct.unpack_from("<7i", data, 72)),
    }
    o = HEADER_SIZE
    for (key, size), n in zip(BLOCKS, counts):
        rows = []
        for _ in range(n):
            c = data[o:o + size]
            o += size
            if key == "scenes":
                rows.append(list(struct.unpack("<3i", c)))
                continue
            field = c[:24]
            if b"\0" not in field:
                raise ValueError(f"Unterminated name in {key}")
            raw = field.split(b"\0", 1)[0]
            if not raw or any(ch < 32 for ch in raw):
                raise ValueError(f"Invalid name in {key}")
            name = raw.decode("cp1252", errors="replace").lower()
            if key == "dialogues":
                rows.append([name, *struct.unpack("<2i", c[24:])])
            else:
                rows.append([name, struct.unpack("<i", c[24:])[0]])
        out[key] = rows
    if not any(r[0] == "g_gameinit" for r in out["states"]):
        raise ValueError("Save does not contain Syberia II game state")
    return out


def encode_save(state: dict[str, Any]) -> bytes:
    """Build a save envelope; used for synthetic tests."""
    counts = [len(state.get(k, [])) for k, _ in BLOCKS]
    header = bytearray(HEADER_SIZE)
    struct.pack_into("<6i", header, 0, SAVE_VERSION, *counts)
    struct.pack_into("<5i", header, 24, *state.get("date", [2026, 1, 1, 0, 0]))
    struct.pack_into("<i", header, 68, int(state.get("scene", 10020)))
    out = bytearray(header)
    for key, size in BLOCKS:
        for row in state.get(key, []):
            if key == "scenes":
                out += struct.pack("<3i", *row)
            else:
                name = str(row[0]).encode("cp1252")
                if len(name) >= 24:
                    raise ValueError("Name too long")
                out += name.ljust(24, b"\0")
                out += struct.pack("<2i" if key == "dialogues" else "<i", *row[1:])
    return bytes(out) + bytes(THUMBNAIL_SIZE)


def _c(block: str, name: str | int, op: str = "nonzero", value: int = 0, field: int = 1) -> dict[str, Any]:
    return {"block": block, "name": name, "op": op, "value": value, "field": field}


def _cin(name: str) -> dict[str, Any]:
    return _c("history", name)


def _scene_range(lo: int, hi: int) -> dict[str, Any]:
    return {"block": "visited_scene_range", "min": lo, "max": hi}


# Each story trophy unlocks when any listed condition is true.
STORY_RULES: dict[str, list[dict[str, Any]]] = {
    "doctor_walker": [_cin("cin10002")],
    "beastmaster": [_c("states", "g_youkisuit", "eq", 1), _c("states", "g1_traineau", "eq", 2)],
    "flying_kate": [_cin("cin20003")],
    "hansception": [_cin("cin30003"), _scene_range(50000, 59999)],
    "heartless": [_cin("cin30002")],
    "at_the_edge_of_the_world": [_cin("cin40002")],
    "memory_from_aralbad": [_c("items", "obj_docjournal")],
    "trick_or_treat": [_c("states", "g1_clebonbon", "in", 0), _c("items", "obj_clefbonbon")],
    "among_our_own": [_cin(ENDING_CINEMATIC)],
}
STORY_RULES["trick_or_treat"][0]["values"] = [1, 2]

# Dialogue concept prefixes. The second dialogue value means "has been said".
CHARACTERS: dict[str, dict[str, str]] = {
    "hans": {"name": "Hans Voralberg", "prefix": "ha"},
    "oscar": {"name": "Oscar", "prefix": "os"},
    "emeliov": {"name": "Colonel Emeliov", "prefix": "em"},
    "malka": {"name": "Malka", "prefix": "ga"},
    "cirkos": {"name": "Cirkos", "prefix": "ci"},
    "dimitri": {"name": "Dimitri", "prefix": "di"},
    "monk": {"name": "Laundry monk", "prefix": "mf"},
    "patriarch": {"name": "Patriarch", "prefix": "pa"},
    "boris": {"name": "Boris", "prefix": "bo"},
    "igor": {"name": "Igor", "prefix": "ig"},
    "spirit_woman": {"name": "Spirit Woman", "prefix": "sh"},
    "youkol": {"name": "Youkol villager", "prefix": "yo"},
    "youkol_chief": {"name": "Youkol Chief", "prefix": "yc"},
    "anna": {"name": "Anna Voralberg", "prefix": "an"},
    "rodolphe": {"name": "Rodolphe Voralberg", "prefix": "pe"},
}

OPTIONAL_ITEMS = (
    "obj_brosse", "obj_bougiesansronce", "obj_docjournal", "obj_livrepeche",
    "obj_plantrain", "obj_medaillon",
)
ITEMS = (
    "obj_amphoreplein", "obj_amphorevide", "obj_appeau1", "obj_appeau2", "obj_appeau3",
    "obj_arete", "obj_bidonvide", "obj_boisrenne", "obj_boite_allumettes",
    "obj_bonbonpoisson", "obj_bonbonrond", "obj_bouchonpetit", "obj_bougieavecronce",
    "obj_bougiesansronce", "obj_brosse", "obj_carillon", "obj_cisaille", "obj_clefbonbon",
    "obj_clefivoire", "obj_cleftrain", "obj_coeurmec", "obj_docjournal", "obj_fleurbleue",
    "obj_fronde", "obj_fruitonirique", "obj_hachette", "obj_herbe", "obj_jeton",
    "obj_livreconfess", "obj_livrepeche", "obj_medaillon", "obj_monnaie", "obj_plantrain",
    "obj_plaque01", "obj_plaque02", "obj_plaque03", "obj_plaque04", "obj_poupeemammouth",
    "obj_pourusse", "obj_relique", "obj_rouleau0", "obj_stencil", "obj_suaire",
    "obj_vetpliekate",
)

# Persistent evidence for mandatory items that are often consumed between saves.
# Optional items are never inferred.
ITEM_EVIDENCE: dict[str, list[dict[str, Any]]] = {
    "obj_clefbonbon": [_c("states", "g1_clebonbon")],
    "obj_bidonvide": [_c("states", "g1_bidon")],
    "obj_boisrenne": [_c("items", "obj_fronde"), _c("states", "g3_fruits")],
    "obj_stencil": [_c("states", "g1_stencil")],
    "obj_herbe": [_c("states", "g1_herbes")],
    "obj_relique": [_c("states", "g1_relique")],
    "obj_livreconfess": [_c("states", "g1_livreconfess")],
    "obj_coeurmec": [_c("states", "g1_coeurmec")],
    "obj_bougieavecronce": [_c("states", "g1_chandelle", "eq", 2)],
    "obj_carillon": [_c("states", "g3_pickcarillon"), _c("states", "g3_carillon")],
    "obj_clefivoire": [_c("states", "g4_clefivoire", "ge", 2)],
    "obj_plaque01": [_c("states", "g4_tile01")],
    "obj_plaque02": [_c("states", "g4_tile02")],
    "obj_plaque03": [_c("states", "g4_tile03")],
    "obj_plaque04": [_c("states", "g4_tile04")],
}

# Mandatory items consumed during each chapter. A later chapter proves the
# mandatory story items of earlier chapters were obtained.
CHAPTER_MANDATORY_ITEMS: list[tuple[dict[str, Any], tuple[str, ...]]] = [
    (_cin("cin20000"), (
        "obj_bonbonpoisson", "obj_clefbonbon", "obj_monnaie", "obj_bidonvide",
        "obj_bonbonrond", "obj_jeton", "obj_vetpliekate", "obj_appeau1", "obj_appeau2",
        "obj_appeau3", "obj_suaire", "obj_boite_allumettes", "obj_rouleau0",
        "obj_stencil", "obj_cisaille", "obj_herbe", "obj_bougieavecronce",
        "obj_livreconfess", "obj_relique", "obj_coeurmec",
    )),
    (_cin("cin30000"), ("obj_hachette", "obj_pourusse")),
    (_cin("cin40000"), (
        "obj_amphoreplein", "obj_amphorevide", "obj_arete", "obj_boisrenne",
        "obj_bouchonpetit", "obj_fronde", "obj_carillon", "obj_fruitonirique",
        "obj_poupeemammouth", "obj_cleftrain",
    )),
    (_c("states", "g4_clefivoire", "ge", 2), (
        "obj_fleurbleue", "obj_plaque01", "obj_plaque02", "obj_plaque03", "obj_plaque04",
        "obj_clefivoire",
    )),
]

class _Index:
    def __init__(self, s: dict[str, Any]):
        self.s = s
        self.blocks: dict[str, dict[Any, list[Any]]] = {}
        for key, _ in BLOCKS:
            d: dict[Any, list[Any]] = {}
            for row in s.get(key, []) or []:
                k = row[0].lower() if isinstance(row[0], str) else row[0]
                d.setdefault(k, row)
            self.blocks[key] = d

    def match(self, c: dict[str, Any]) -> bool:
        block = c["block"]
        if block == "visited_scene_range":
            lo, hi = c["min"], c["max"]
            cur = self.s.get("scene", -1)
            if isinstance(cur, int) and lo <= cur <= hi:
                return True
            return any(lo <= r[0] <= hi and r[1] for r in self.s.get("scenes", []))
        row = self.blocks[block].get(c["name"])
        if row is None:
            return False
        v = row[c.get("field", 1)]
        op = c["op"]
        if op == "nonzero":
            return v != 0
        if op == "eq":
            return v == c["value"]
        if op == "ge":
            return v >= c["value"]
        if op == "in":
            return v in c["values"]
        raise ValueError(f"Unknown operator {op}")

    def any(self, conditions: list[dict[str, Any]] | tuple[dict[str, Any], ...]) -> bool:
        return any(self.match(c) for c in conditions)


def extract_progress(s: dict[str, Any]) -> dict[str, set[str]]:
    idx = _Index(s)
    story = {slug for slug, conds in STORY_RULES.items() if idx.any(conds)}
    spoken = set()
    for row in s.get("dialogues", []):
        if len(row) >= 3 and row[2] and "_" in row[0]:
            spoken.add(row[0].lower().split("_", 1)[0])
    characters = {key for key, info in CHARACTERS.items() if info["prefix"] in spoken}
    items = {str(r[0]).lower() for r in s.get("items", []) if r[1] != 0 and str(r[0]).lower() in ITEMS}
    for item, conds in ITEM_EVIDENCE.items():
        if idx.any(conds):
            items.add(item)
    for cond, chapter_items in CHAPTER_MANDATORY_ITEMS:
        if idx.match(cond):
            items.update(chapter_items)
    return {"story": story, "characters": characters, "items": items}


def is_initial_state(s: dict[str, Any]) -> bool:
    """True for the opening of a new game, before leaving the first train."""
    idx = _Index(s)
    return (s.get("scene") == 10020 and not s.get("items")
            and not idx.match(_c("states", "g1_sortietrain"))
            and not any(str(r[0]).lower().startswith("cin") for r in s.get("history", []))
            and idx.match(_c("states", "g_gameinit")))


def is_early_state(s: dict[str, Any]) -> bool:
    idx = _Index(s)
    return (10000 <= int(s.get("scene", -1)) < 12000
            and not any(str(r[0]).lower().startswith("cin") for r in s.get("history", []))
            and not idx.match(_c("states", "g1_clebonbon"))
            and idx.match(_c("states", "g_gameinit")))


def is_final_context(s: dict[str, Any] | None) -> bool:
    if not s:
        return False
    idx = _Index(s)
    scene = s.get("scene", -1)
    return (isinstance(scene, int) and 45000 <= scene < 46000
            and idx.match(_cin("cin40002"))
            and (idx.match(_c("states", "g4_clefivoire", "ge", 2))
                 or idx.match(_c("items", "obj_clefivoire"))))


def normalize_cinematic(name: str | None) -> str:
    if not name:
        return ""
    n = name.replace("\\", "/").rsplit("/", 1)[-1].strip().lower()
    if n.endswith(".bik"):
        n = n[:-4]
    m = re.match(r"^(cin\d{5})(?:_|$)", n)
    return m.group(1) if m else n


def new_tracker_state() -> dict[str, Any]:
    return {
        "version": 1,
        "story": [], "characters": [], "items": [], "phone": [],
        "unlocked": [],
        "timer": {"started": False, "eligible": False, "seconds": 0.0,
                  "completed": False, "run": 0},
    }


def evaluate_state(s: dict[str, Any]) -> dict[str, bool]:
    """Evaluate one snapshot without mutating persistent state."""
    p = extract_progress(s)
    r = {slug: slug in p["story"] for slug in CATALOG}
    r["gossip"] = set(CHARACTERS) <= p["characters"]
    r["snoop"] = set(ITEMS) <= p["items"]
    r["old_school"] = False
    return r


# ---------------------------------------------------------------------------
# Windows process discovery and read-only memory
# ---------------------------------------------------------------------------
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
READ_ONLY_ACCESS = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010


def _valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x00010000 <= addr < 0xFFFE0000


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    k.CloseHandle.restype = ctypes.c_int
    k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k.OpenProcess.restype = ctypes.c_void_p
    k.ReadProcessMemory.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k.ReadProcessMemory.restype = ctypes.c_int
    return k


def _modules(pid: int) -> dict[str, dict[str, Any]]:
    if sys.platform != "win32":
        return {}
    k = _kernel32()

    class MODULEENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("th32ModuleID", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32), ("GlblcntUsage", ctypes.c_uint32),
            ("ProccntUsage", ctypes.c_uint32), ("modBaseAddr", ctypes.c_void_p),
            ("modBaseSize", ctypes.c_uint32), ("hModule", ctypes.c_void_p),
            ("szModule", ctypes.c_wchar * 256), ("szExePath", ctypes.c_wchar * 260),
        ]

    k.Module32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MODULEENTRY32W)]
    k.Module32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MODULEENTRY32W)]
    snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return {}
    out: dict[str, dict[str, Any]] = {}
    try:
        me = MODULEENTRY32W()
        me.dwSize = ctypes.sizeof(MODULEENTRY32W)
        ok = k.Module32FirstW(snap, ctypes.byref(me))
        while ok:
            out[str(me.szModule).lower()] = {
                "base": int(me.modBaseAddr or 0), "size": int(me.modBaseSize),
                "path": str(me.szExePath),
            }
            ok = k.Module32NextW(snap, ctypes.byref(me))
    finally:
        k.CloseHandle(snap)
    return out


def _process_created(pid: int) -> float | None:
    """Return process creation time as a Unix timestamp."""
    if sys.platform != "win32":
        return None
    k = _kernel32()
    h = k.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        times = [ctypes.c_uint64() for _ in range(4)]
        k.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(ctypes.c_uint64)] * 4
        k.GetProcessTimes.restype = ctypes.c_int
        if not k.GetProcessTimes(h, *[ctypes.byref(t) for t in times]):
            return None
        return times[0].value / 10_000_000 - 11644473600
    finally:
        k.CloseHandle(h)


def find_syberia2_process() -> dict[str, Any] | None:
    """Find Game.exe only when it has Syberia2.dll loaded."""
    if sys.platform != "win32":
        return None
    k = _kernel32()

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32), ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", ctypes.c_uint32), ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32), ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260),
        ]

    k.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    k.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    pids: list[int] = []
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if str(pe.szExeFile).lower() == "game.exe":
                pids.append(int(pe.th32ProcessID))
            ok = k.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k.CloseHandle(snap)
    for pid in pids:
        mods = _modules(pid)
        if "syberia2.dll" in mods:
            exe = mods.get("game.exe", {}).get("path", "")
            return {"pid": pid, "created": _process_created(pid), "exe": exe, "modules": mods}
    return None


class WindowsMemoryBackend:
    """Strictly read-only Windows backend."""

    def __init__(self, pid: int):
        self.pid = int(pid)
        self.handle = None
        self._k = None
        if sys.platform == "win32":
            self._k = _kernel32()
            self.handle = self._k.OpenProcess(READ_ONLY_ACCESS, 0, self.pid) or None

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        if not self.handle or size <= 0 or not _valid_ptr(addr):
            return None
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_size_t(0)
        ok = self._k.ReadProcessMemory(self.handle, ctypes.c_void_p(addr), buf, size, ctypes.byref(n))
        if not ok or n.value != size:
            return None
        return buf.raw

    def close(self) -> None:
        if self.handle and self._k:
            self._k.CloseHandle(self.handle)
        self.handle = None


class PEImage:
    def __init__(self, data: bytes):
        self.b = data
        if len(data) < 64 or data[:2] != b"MZ":
            raise ValueError("Not a PE image")
        p = struct.unpack_from("<I", data, 0x3C)[0]
        if data[p:p + 4] != b"PE\0\0":
            raise ValueError("Not a PE image")
        machine, n = struct.unpack_from("<HH", data, p + 4)
        opt = struct.unpack_from("<H", data, p + 20)[0]
        if machine != 0x14C or struct.unpack_from("<H", data, p + 24)[0] != 0x10B:
            raise ValueError("Expected a 32-bit PE image")
        self.base = struct.unpack_from("<I", data, p + 24 + 28)[0]
        self.image_size = struct.unpack_from("<I", data, p + 24 + 56)[0]
        self.export_dir = struct.unpack_from("<II", data, p + 24 + 96)
        self.sections = []
        for i in range(n):
            o = p + 24 + opt + i * 40
            name = data[o:o + 8].split(b"\0")[0].decode("ascii", "replace")
            vs, va, rs, rp = struct.unpack_from("<IIII", data, o + 8)
            ch = struct.unpack_from("<I", data, o + 36)[0]
            self.sections.append({"name": name, "va": va, "vs": vs, "rs": rs, "rp": rp, "ch": ch})

    def off(self, rva: int) -> int:
        for s in self.sections:
            if s["va"] <= rva < s["va"] + s["rs"]:
                return s["rp"] + rva - s["va"]
        raise ValueError("Invalid PE RVA")

    def rva(self, off: int) -> int:
        for s in self.sections:
            if s["rp"] <= off < s["rp"] + s["rs"]:
                return s["va"] + off - s["rp"]
        raise ValueError("Invalid PE offset")

    def writable(self, va: int, size: int = 4) -> bool:
        rva = va - self.base
        return any(s["ch"] & 0x80000000 and s["va"] <= rva
                   and rva + size <= s["va"] + max(s["vs"], s["rs"]) for s in self.sections)

    def code(self) -> list[tuple[int, bytes]]:
        return [(s["rp"], self.b[s["rp"]:s["rp"] + s["rs"]])
                for s in self.sections if s["ch"] & 0x20000000]

    def string_va(self, text: bytes) -> int:
        hits = [m.start() + 1 for m in re.finditer(re.escape(b"\0" + text + b"\0"), self.b)]
        if len(hits) != 1:
            raise ValueError(f"Missing or ambiguous engine string: {text!r}")
        return self.base + self.rva(hits[0])

    def exports(self) -> dict[str, int]:
        e, _ = self.export_dir
        if not e:
            return {}
        o = self.off(e)
        vals = struct.unpack_from("<IIHHIIIIIII", self.b, o)
        _, nn, af, an, ao = vals[6:]
        out = {}
        for i in range(nn):
            nr = struct.unpack_from("<I", self.b, self.off(an) + 4 * i)[0]
            no = self.off(nr)
            name = self.b[no:self.b.index(b"\0", no)].decode("latin1")
            idx = struct.unpack_from("<H", self.b, self.off(ao) + 2 * i)[0]
            out[name] = struct.unpack_from("<I", self.b, self.off(af) + 4 * idx)[0]
        return out


def _unique(matches: list[Any], what: str) -> Any:
    unique = list(dict.fromkeys(matches))
    if len(unique) != 1:
        raise ValueError(f"Could not uniquely locate {what}")
    return unique[0]


def discover_layout(game_dll: bytes, ck2_dll: bytes | None = None) -> dict[str, Any]:
    """Locate engine globals by instruction patterns derived from the 2003 demo.

    Addresses are extracted from the supplied DLL; demo addresses are never
    reused. A retail DLL that does not contain these patterns is rejected.
    """
    pe = PEImage(game_dll)
    layout: dict[str, Any] = {"preferred_base": pe.base, "image_size": pe.image_size,
                              "signatures": [], "errors": {}}

    def add_sig(file_off: int, length: int) -> None:
        layout["signatures"].append((pe.rva(file_off), pe.b[file_off:file_off + length].hex()))

    # Save writer: read current scene, then reference the global array manager.
    try:
        hits = []
        pat = re.compile(rb"\x8b\x15(....)\x83\xc4\x10\xb9(....)\x89\x93....\xe8", re.S)
        for base, code in pe.code():
            for m in pat.finditer(code):
                scene, manager = struct.unpack("<II", m.group(1) + m.group(2))
                if pe.writable(scene) and pe.writable(manager, 0x3C):
                    hits.append((scene, manager, base + m.start(), len(m.group(0))))
        if len(hits) != 1:
            raise ValueError("Could not uniquely locate scene and array manager")
        scene, manager, fo, ln = hits[0]
        layout.update(scene=scene - pe.base, manager=manager - pe.base)
        add_sig(fo, ln)
    except (ValueError, struct.error) as exc:
        layout["errors"]["scene"] = str(exc)

    # Cinematic request: set request flag, log the name, copy it into a buffer.
    try:
        text = pe.string_va(b"  Starting cinematic playback '%s'...")
        hits = []
        pat = re.compile(
            rb"\x89\x0d(....).{0,40}?\x68" + re.escape(struct.pack("<I", text))
            + rb".{0,60}?\xbf(....)\x88\x44\x24.\xc1\xe9\x02\xf3\xa5", re.S)
        for base, code in pe.code():
            for m in pat.finditer(code):
                flag, name = struct.unpack("<I", m.group(1))[0], struct.unpack("<I", m.group(2))[0]
                if pe.writable(flag) and pe.writable(name, 64) and name == flag + 8:
                    hits.append((flag, name, base + m.start(), len(m.group(0))))
        if len(hits) != 1:
            raise ValueError("Could not uniquely locate cinematic playback state")
        flag, name, fo, ln = hits[0]
        layout.update(cinematic_flag=flag - pe.base, cinematic_name=name - pe.base)
        add_sig(fo, ln)
    except (ValueError, struct.error) as exc:
        layout["errors"]["cinematic"] = str(exc)

    # Verify the array-manager field offsets against its initialization code.
    try:
        expected = {b"GameStateArray": 0x04, b"ConceptArray": 0x0C, b"ItemArray": 0x10,
                    b"SceneArray": 0x1C, b"CinematicArray": 0x38}
        for name, field in expected.items():
            sva = pe.string_va(name)
            found = []
            pat = re.compile(rb"\x6a\x34\x68" + re.escape(struct.pack("<I", sva))
                             + rb"\xe8....(?:\x6a\x00)?\x89\x46" + re.escape(bytes([field])), re.S)
            for base, code in pe.code():
                for m in pat.finditer(code):
                    found.append((base + m.start(), len(m.group(0))))
            if len(found) != 1:
                raise ValueError(f"Unsupported array layout for {name.decode()}")
            add_sig(*found[0])
        if ck2_dll is None:
            raise ValueError("CK2.dll is unavailable")
        ck = PEImage(ck2_dll)
        exports = ck.exports()

        def export_code(name: str, length: int) -> tuple[int, bytes]:
            if name not in exports:
                raise ValueError(f"CK2 export missing: {name}")
            rva = exports[name]
            o = ck.off(rva)
            return rva, ck.b[o:o + length]

        count_rva, count_code = export_code("?GetRowCount@CKDataArray@@QAEHXZ", 10)
        row_rva, row_code = export_code("?GetRow@CKDataArray@@QAEPAV?$XSArray@I@@H@Z", 34)
        name_rva, name_code = export_code("?GetName@CKObject@@QAEPADXZ", 4)
        if count_code != bytes.fromhex("8b41442b4140c1f802c3"):
            raise ValueError("Unsupported CKDataArray row-count layout")
        if row_code != bytes.fromhex("8b44240485c07c158b51442b5140c1fa023bc27d088b49408b0481eb0233c0c20400"):
            raise ValueError("Unsupported CKDataArray row layout")
        if name_code != bytes.fromhex("8b4108c3"):
            raise ValueError("Unsupported CKObject name layout")
        layout["ck2_signatures"] = [(count_rva, count_code.hex()), (row_rva, row_code.hex()),
                                    (name_rva, name_code.hex())]
        layout["arrays"] = "manager" in layout
    except (ValueError, struct.error) as exc:
        layout["arrays"] = False
        layout["errors"]["arrays"] = str(exc)
    return layout


class Syberia2MemoryPoller:
    def __init__(self, backend: Any = None, process: dict[str, Any] | None = None,
                 layout: dict[str, Any] | None = None):
        self.backend = backend
        self.process = process
        self.layout = layout
        self.last_error = ""

    def close(self) -> None:
        if self.backend is not None:
            self.backend.close()
        self.backend = None
        self.process = None
        self.layout = None

    def attach(self, process: dict[str, Any]) -> None:
        self.close()
        self.process = process
        try:
            mods = process["modules"]
            game = Path(mods["syberia2.dll"]["path"]).read_bytes()
            ck = None
            if "ck2.dll" in mods:
                ck = Path(mods["ck2.dll"]["path"]).read_bytes()
            self.layout = discover_layout(game, ck)
            self.backend = WindowsMemoryBackend(process["pid"])
        except (OSError, ValueError, KeyError, struct.error) as exc:
            self.last_error = str(exc)
            self.layout = None

    def read_snapshot(self) -> dict[str, Any] | None:
        self.last_error = ""
        if self.backend is None or self.process is None or self.layout is None:
            self.last_error = "Live memory is unavailable"
            return None
        try:
            return self._read()
        except (ValueError, OSError, struct.error, KeyError, UnicodeError) as exc:
            self.last_error = str(exc)
            return None

    def _read(self) -> dict[str, Any]:
        be, layout = self.backend, self.layout
        mods = self.process["modules"]
        base = int(mods["syberia2.dll"]["base"])
        delta = base - layout["preferred_base"]

        def read(addr: int, size: int) -> bytes:
            data = be.read_bytes(addr, size)
            if data is None or len(data) != size:
                raise ValueError(f"Unreadable memory at {addr:#x}")
            return data

        def u32(addr: int) -> int:
            return struct.unpack("<I", read(addr, 4))[0]

        def cstr(addr: int, limit: int = 128) -> str:
            if not _valid_ptr(addr):
                raise ValueError("Invalid string pointer")
            out = bytearray()
            while len(out) < limit:
                # Do not cross a page boundary into unreadable memory.
                cur = addr + len(out)
                n = min(32, limit - len(out), 4096 - (cur % 4096))
                chunk = read(cur, n)
                end = chunk.find(b"\0")
                if end >= 0:
                    out += chunk[:end]
                    return out.decode("cp1252", errors="replace")
                out += chunk
            raise ValueError("Unterminated memory string")

        def verify(module_base: int, signatures: list[Any]) -> None:
            for rva, hx in signatures:
                expected = bytearray.fromhex(hx)
                actual = read(module_base + rva, len(expected))
                if actual == bytes(expected):
                    continue
                # Relocated DLLs change absolute addresses. Compare with the
                # relocation applied to aligned and unaligned 32-bit operands.
                relocated = bytearray(expected)
                d = module_base - (layout["preferred_base"] if module_base == base else layout.get("ck2_base", module_base))
                if d:
                    # The loaded image is checked below using a tolerant scan.
                    pass
                raise ValueError("Live code signature mismatch")

        # Signature bytes containing absolute addresses are relocated when the
        # module is not loaded at its preferred base.
        def verify_reloc(module_base: int, preferred: int, signatures: list[Any]) -> None:
            d = module_base - preferred
            for rva, hx in signatures:
                expected = bytes.fromhex(hx)
                actual = read(module_base + rva, len(expected))
                if actual == expected:
                    continue
                if not d or not _relocated_equal(expected, actual, d, preferred):
                    raise ValueError("Live code signature mismatch")

        if read(base, 2) != b"MZ":
            raise ValueError("Invalid Syberia2.dll header")
        verify_reloc(base, layout["preferred_base"], layout.get("signatures", []))

        out: dict[str, Any] = {"scene": None, "cinematic": None, "cinematic_active": False,
                               "state": None}
        if "scene" in layout:
            scene = struct.unpack("<i", read(base + layout["scene"], 4))[0]
            if scene not in (-1, -2, -3, -4, -5) and not (0 <= scene < 100000):
                raise ValueError("Invalid active scene")
            out["scene"] = scene
        if "cinematic_flag" in layout:
            flag = u32(base + layout["cinematic_flag"])
            if flag not in (0, 1, 2):
                raise ValueError("Invalid cinematic playback flag")
            if flag:
                raw = read(base + layout["cinematic_name"], 64)
                if b"\0" not in raw:
                    raise ValueError("Invalid cinematic name")
                name = raw.split(b"\0", 1)[0].decode("ascii", errors="strict")
                if not name or any(ord(ch) < 32 for ch in name):
                    raise ValueError("Invalid cinematic name")
                out["cinematic"] = normalize_cinematic(name)
                out["cinematic_active"] = True

        if layout.get("arrays") and "ck2.dll" in mods:
            ckbase = int(mods["ck2.dll"]["base"])
            ckpref = layout.get("ck2_base")
            if ckpref is None:
                # CK2 accessor code used here contains no absolute addresses.
                ckpref = ckbase
            verify_reloc(ckbase, ckpref, layout["ck2_signatures"])
            manager = base + layout["manager"]
            specs = {
                "dialogues": (0x0C, "ConceptArray", 3),
                "states": (0x04, "GameStateArray", 2),
                "items": (0x10, "ItemArray", 2),
                "scenes": (0x1C, "SceneArray", 4),
                "history": (0x38, "CinematicArray", 3),
            }
            state: dict[str, Any] = {"scene": out["scene"] if out["scene"] is not None else -1,
                                     "checksum_ok": True, "live": True}
            checks = []
            for key, (field, expected_name, width) in specs.items():
                arr = u32(manager + field)
                if not _valid_ptr(arr):
                    raise ValueError(f"{expected_name} is not initialized")
                if cstr(u32(arr + 8)) != expected_name:
                    raise ValueError(f"Unexpected array; expected {expected_name}")
                begin, end = struct.unpack("<II", read(arr + 0x40, 8))
                if end < begin or (end - begin) % 4 or (end - begin) // 4 > 10000:
                    raise ValueError(f"Invalid {expected_name} bounds")
                checks.append((arr, begin, end))
                count = (end - begin) // 4
                ptrs = struct.unpack(f"<{count}I", read(begin, count * 4)) if count else ()
                rows = []
                for ptr in ptrs:
                    if not _valid_ptr(ptr):
                        raise ValueError("Invalid array row")
                    rb, re_ = struct.unpack("<II", read(ptr, 8))
                    if re_ < rb or re_ - rb < width * 4:
                        raise ValueError("Invalid array row bounds")
                    vals = struct.unpack(f"<{width}i", read(rb, width * 4))
                    if key == "scenes":
                        if vals[1] or vals[3]:
                            rows.append([vals[0], vals[1], vals[3]])
                        continue
                    if key == "dialogues":
                        active = vals[1] != 0 or vals[2] != 0
                    elif key == "history":
                        active = vals[2] != 0
                    else:
                        active = vals[1] != 0
                    if not active:
                        continue
                    name = cstr(vals[0] & 0xFFFFFFFF, 128).lower()
                    if not name:
                        raise ValueError("Empty live record name")
                    if key == "dialogues":
                        rows.append([name, vals[1], vals[2]])
                    elif key == "history":
                        rows.append([name, vals[2]])
                    else:
                        rows.append([name, vals[1]])
                state[key] = rows
            for arr, begin, end in checks:
                if struct.unpack("<II", read(arr + 0x40, 8)) != (begin, end):
                    raise ValueError("Game state changed during read")
            if not any(r[0] == "g_gameinit" and r[1] for r in state["states"]):
                # Main menu or a reset game: retain scene/cinematic information only.
                state = None
            out["state"] = state
        if "scene" in layout:
            scene2 = struct.unpack("<i", read(base + layout["scene"], 4))[0]
            if scene2 != out["scene"]:
                raise ValueError("Scene changed during read")
        return out


def _relocated_equal(expected: bytes, actual: bytes, delta: int, preferred: int) -> bool:
    i = 0
    while i < len(expected):
        if expected[i] == actual[i]:
            i += 1
            continue
        matched = False
        for start in range(max(0, i - 3), i + 1):
            if start + 4 <= len(expected):
                a = struct.unpack_from("<I", expected, start)[0]
                b = struct.unpack_from("<I", actual, start)[0]
                if preferred <= a < preferred + 0x1000000 and (a + delta) & 0xFFFFFFFF == b:
                    if expected[start:i] == actual[start:i]:
                        i = start + 4
                        matched = True
                        break
        if not matched:
            return False
    return True


# ---------------------------------------------------------------------------
# Persistent adapter
# ---------------------------------------------------------------------------
def default_state_path() -> Path:
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser() / "syberia2_46510_state.json"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "syberia2_46510_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "syberia2_46510_state.json"


def _registry_value(root_name: str, key: str, value: str) -> str | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg
        root = getattr(winreg, root_name)
        with winreg.OpenKey(root, key) as k:
            v, _ = winreg.QueryValueEx(k, value)
            return os.path.expandvars(str(v)) if v else None
    except (OSError, ImportError, AttributeError):
        return None


class Syberia2Adapter(GameAdapter):
    """Adapter for Syberia II (46510)."""

    appid = APPID
    title = "Syberia II"
    short_name = "Syberia II"
    process_names = ("game.exe",)
    required_module = "syberia2.dll"
    default_test_slug = "doctor_walker"
    catalog = CATALOG
    detection_status = "partial"

    def __init__(self, memory_backend: Any = None, state_path: str | Path | None = None,
                 process_provider: Any = None, clock: Any = None, wall_clock: Any = None):
        self.memory_poller = Syberia2MemoryPoller(backend=memory_backend)
        self._injected_memory = memory_backend is not None
        self.state_path = Path(state_path) if state_path is not None else default_state_path()
        self._process_provider = process_provider or find_syberia2_process
        self._clock = clock or time.monotonic
        self._wall = wall_clock or time.time
        self._state: dict[str, Any] | None = None
        self._dirty = False
        self._last_flush = 0.0
        self._cache: dict[str, tuple[tuple[int, int], str, dict[str, Any] | None]] = {}
        self._paths: dict[str, Path] = {}
        self._seen_saves: set[str] = set()
        self._initial_scan_done = False
        self._extra_dirs: list[str] = []
        self._process: dict[str, Any] | None = None
        self._process_key: tuple[Any, ...] | None = None
        self._last_tick: float | None = None
        self._session_seconds = 0.0
        self._latest_save: dict[str, Any] | None = None
        self._latest_save_time: float = 0.0
        self._live_state: dict[str, Any] | None = None
        self._last_scene: int | None = None
        self._final_context = False
        self._ending_active = False
        self._live_was_initial = False
        self._logs: dict[str, dict[str, Any]] = {}
        self._queue: list[tuple[str, str]] = []
        self._attach_attempted = False
        self._last_array_poll = -1e9
        atexit.register(self.flush)

    # ----- persistence -----
    @property
    def state(self) -> dict[str, Any]:
        if self._state is None:
            self._state = new_tracker_state()
            try:
                raw = json.loads(self.state_path.read_text(encoding="utf-8"))
                self._validate_state(raw)
                self._state = raw
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, KeyError):
                try:
                    if self.state_path.exists():
                        os.replace(self.state_path, self.state_path.with_suffix(".corrupt"))
                except OSError:
                    pass
            # If the previous watcher stopped while the game was running, time
            # may have been missed. Do not award a speedrun on incomplete timing.
            if self._state.get("timer", {}).get("running"):
                self._state["timer"]["eligible"] = False
                self._state["timer"]["running"] = False
                self._dirty = True
        return self._state

    @staticmethod
    def _validate_state(raw: Any) -> None:
        if not isinstance(raw, dict) or raw.get("version") != 1:
            raise ValueError("Invalid tracker state")
        for key in ("story", "characters", "items", "phone", "unlocked"):
            if not isinstance(raw.get(key), list) or not all(isinstance(x, str) for x in raw[key]):
                raise ValueError("Invalid tracker collection")
        t = raw.get("timer")
        if not isinstance(t, dict):
            raise ValueError("Invalid timer")
        sec = t.get("seconds")
        if not isinstance(sec, (int, float)) or not math.isfinite(sec) or sec < 0:
            raise ValueError("Invalid timer value")
        for key in ("started", "eligible", "completed", "run"):
            if key not in t:
                raise ValueError("Invalid timer fields")

    def flush(self) -> None:
        if not self._dirty or self._state is None:
            return
        tmp = None
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=self.state_path.name + ".", suffix=".tmp",
                                       dir=str(self.state_path.parent))
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._state, f, indent=2, sort_keys=True)
                f.write("\n")
            os.replace(tmp, self.state_path)
            self._dirty = False
            self._last_flush = self._clock()
        except OSError:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def close(self) -> None:
        if self._state is not None:
            # A clean shutdown while the game is still running can also miss
            # later play time, so leave the running marker for the next start.
            self.flush()
        self.memory_poller.close()

    # ----- save locations -----
    def _steam_roots(self) -> list[Path]:
        roots: list[Path] = []
        for args in (
            ("HKEY_CURRENT_USER", r"Software\Valve\Steam", "SteamPath"),
            ("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            ("HKEY_LOCAL_MACHINE", r"SOFTWARE\Valve\Steam", "InstallPath"),
        ):
            v = _registry_value(*args)
            if v:
                roots.append(Path(v))
        for env, default in (("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                             ("PROGRAMFILES", r"C:\Program Files")):
            if sys.platform == "win32" or os.environ.get(env):
                roots.append(Path(os.environ.get(env, default)) / "Steam")
        libraries = list(roots)
        for root in roots:
            vdf = root / "steamapps" / "libraryfolders.vdf"
            try:
                text = vdf.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for m in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', text):
                value = m.group(1).replace("\\\\", "\\")
                if value:
                    libraries.append(Path(value))
        return libraries

    def _install_dirs(self) -> list[Path]:
        out = [lib / "steamapps" / "common" / "Syberia 2" for lib in self._steam_roots()]
        if self._process:
            exe = self._process.get("exe")
            if exe:
                out.append(Path(exe).parent)
            dll = self._process.get("modules", {}).get("syberia2.dll", {}).get("path")
            if dll:
                p = Path(dll).parent
                out.append(p)
                if p.name.lower() == "dlls":
                    out.append(p.parent)
        for args in (
            ("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\GOG.com\Games\1207658691", "path"),
        ):
            v = _registry_value(*args)
            if v:
                out.append(Path(v))
        if sys.platform == "win32":
            out.append(Path(r"C:\GOG Games\Syberia 2"))
            out.append(Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microids" / "Syberia II")
        return out

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        if extra_dirs is not None:
            self._extra_dirs = list(extra_dirs)
        out = super().save_dirs(extra_dirs)
        home = Path(os.environ.get("USERPROFILE") or Path.home())
        candidates = [home / "Documents" / "Syberia 2 Saves"]
        personal = _registry_value("HKEY_CURRENT_USER",
                                   r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
                                   "Personal")
        if personal:
            candidates.append(Path(personal) / "Syberia 2 Saves")
        for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            od = os.environ.get(key)
            if od:
                candidates.append(Path(od) / "Documents" / "Syberia 2 Saves")
        candidates.append(home / "OneDrive" / "Documents" / "Syberia 2 Saves")

        local = os.environ.get("LOCALAPPDATA", "").strip()
        virtual = (Path(local) if local else home / "AppData" / "Local") / "VirtualStore"
        for install in self._install_dirs():
            candidates.extend([install / "Saves", install])
            # VirtualStore mirrors the installation path without its drive.
            parts = [p for p in re.split(r"[\\/]+", str(install)) if p and not re.fullmatch(r"[A-Za-z]:", p)]
            if parts:
                mirrored = virtual.joinpath(*parts)
                candidates.extend([mirrored / "Saves", mirrored])
        for pf in ("Program Files", "Program Files (x86)"):
            for rel in (("Steam", "steamapps", "common", "Syberia 2"),
                        ("Steam", "SteamApps", "common", "Syberia 2"),
                        ("Microids", "Syberia II"), ("GOG Galaxy", "Games", "Syberia 2")):
                base = virtual.joinpath(pf, *rel)
                candidates.extend([base / "Saves", base])
        vs_syberia = virtual / "Syberia 2 Saves"
        candidates.append(vs_syberia)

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
                if not re.fullmatch(r"save\d{4}\.sav", p.name, re.I):
                    continue
                try:
                    if not p.is_file():
                        continue
                    key = str(p).lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    st = p.stat()
                    sig = (st.st_mtime_ns, st.st_size)
                    cached = self._cache.get(str(p))
                    if cached is None or cached[0] != sig or cached[2] is None:
                        parsed = None
                        digest = ""
                        if HEADER_SIZE + THUMBNAIL_SIZE <= st.st_size <= MAX_SAVE_SIZE:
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
                    found.append((st.st_mtime, p))
                except OSError:
                    continue
        found.sort(key=lambda t: t[0], reverse=True)
        return [p for _, p in found]

    def load_save_file(self, path: Path) -> dict[str, Any]:
        return parse_save_bytes(Path(path).read_bytes())

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            parsed = parse_save_bytes(data)
        except (ValueError, struct.error, TypeError):
            return None
        digest = hashlib.sha256(bytes(data)).hexdigest()
        parsed["_sha256"] = digest
        p = self._paths.get(digest)
        if p is not None:
            try:
                parsed["_mtime"] = p.stat().st_mtime
            except OSError:
                pass
        return parsed

    def format_save(self, parsed: dict[str, Any]) -> str:
        return (f"[syberia2 save] scene {parsed.get('scene')}, "
                f"{len(parsed.get('items', []))} inventory items, "
                f"{len(parsed.get('history', []))} recorded cinematics")

    # ----- cumulative tracking -----
    def _merge(self, key: str, values: Any) -> None:
        old = set(self.state[key])
        new = old | set(values)
        if new != old:
            self.state[key] = sorted(new)
            self._dirty = True

    def _collect(self, source: str) -> list[tuple[str, str]]:
        s = self.state
        ready = set(s["story"])
        if set(CHARACTERS) <= set(s["characters"]):
            ready.add("gossip")
        if set(ITEMS) <= set(s["items"]):
            ready.add("snoop")
        out = []
        for slug in CATALOG:
            if slug in ready and slug not in s["unlocked"]:
                s["unlocked"].append(slug)
                self._dirty = True
                out.append((slug, f"{CATALOG[slug]['title']} [{source}]"))
        return out

    def _start_run(self, eligible: bool, seconds: float = 0.0) -> None:
        t = self.state["timer"]
        self.state["timer"] = {
            "started": True, "eligible": bool(eligible), "seconds": float(seconds),
            "completed": False, "run": int(t.get("run", 0)) + 1,
            "running": self._process is not None,
        }
        self._dirty = True

    def _finish(self, source: str) -> list[tuple[str, str]]:
        t = self.state["timer"]
        self._merge("story", ["among_our_own"])
        if (t["started"] and t["eligible"] and not t["completed"]
                and 0 < t["seconds"] < OLD_SCHOOL_LIMIT):
            if "old_school" not in self.state["unlocked"]:
                self.state["unlocked"].append("old_school")
                self._dirty = True
                self._queue.append(("old_school", f"{CATALOG['old_school']['title']} [{source}]"))
        if t["started"] and not t["completed"]:
            t["completed"] = True
            self._dirty = True
        return self._collect(source)

    def _ingest(self, parsed: dict[str, Any], source: str) -> list[tuple[str, str]]:
        p = extract_progress(parsed)
        ending = "among_our_own" in p["story"]
        p["story"].discard("among_our_own")
        self._merge("story", p["story"])
        self._merge("characters", p["characters"])
        self._merge("items", p["items"])
        out = self._collect(source)
        if ending:
            out.extend(self._finish(source))
        return out

    def _observe_process(self) -> dict[str, Any] | None:
        """Detect Game.exe with Syberia2.dll loaded and advance the session timer."""
        try:
            process = self._process_provider()
        except Exception:
            process = None
        self._tick(process)
        return process

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        # Observe the running game before judging this save, so a first save
        # written during the current session can start an eligible timed run.
        self._observe_process()
        digest = parsed.get("_sha256")
        duplicate = bool(digest and digest in self._seen_saves)
        if digest:
            self._seen_saves.add(digest)
        mtime = float(parsed.get("_mtime") or 0)
        if not duplicate:
            if mtime >= self._latest_save_time or self._latest_save is None:
                self._latest_save = parsed
                self._latest_save_time = mtime

            # Only a newly written save during an active game session can start
            # a timed run. Historical saves remain useful for retroactive unlocks.
            created = (self._process or {}).get("created")
            fresh = (self._process is not None and mtime > 0
                     and (created is None or mtime + 2 >= float(created))
                     and self._wall() - mtime < 300)
            if fresh:
                t = self.state["timer"]
                if is_initial_state(parsed) or is_early_state(parsed):
                    # Do not reset an already eligible run merely because the
                    # player saved again during the opening.
                    if not (t["started"] and t["eligible"] and not t["completed"]
                            and t.get("early", True)):
                        self._start_run(True, self._session_seconds)
                    self.state["timer"]["early"] = True
                else:
                    if not t["started"]:
                        self._start_run(False)
                    elif (t["eligible"] and not t["completed"] and t.get("presumed_new")
                          and not t.get("early", False)):
                        # The process started with no saves, but the first save of
                        # this session is already past the opening: a saved game
                        # was loaded, so this is not a run from the beginning.
                        t["eligible"] = False
                        t["presumed_new"] = False
                        self._dirty = True
                    if not t.get("completed"):
                        if self.state["timer"].get("early", False):
                            self.state["timer"]["early"] = False
                            self._dirty = True
                if self._live_state is None:
                    self._final_context = is_final_context(parsed)
        out = self._ingest(parsed, "save")
        out = self._drain(out)
        self.flush()
        return out

    def _drain(self, out: list[tuple[str, str]]) -> list[tuple[str, str]]:
        if self._queue:
            out = out + self._queue
            self._queue = []
        return out

    # ----- live polling -----
    def matches_modules(self, exe_name: str, modules: dict[str, Any]) -> bool:
        mods = {str(k).lower() for k in modules}
        return exe_name.lower() in self.process_names and "syberia2.dll" in mods and "syberia.dll" not in mods

    def matches_process(self, pid: int) -> bool:
        return "syberia2.dll" in _modules(int(pid))

    def _tick(self, process: dict[str, Any] | None) -> None:
        now = float(self._clock())
        key = (process.get("pid"), process.get("created")) if process else None
        previous = self._process_key
        t = self.state["timer"]

        if previous is not None and self._last_tick is not None and key == previous:
            delta = max(0.0, now - self._last_tick)
            self._session_seconds += delta
            if t["started"] and not t["completed"]:
                t["seconds"] += delta
                self._dirty = True

        if key != previous:
            if previous is not None:
                self._ending_active = False
                self._final_context = False
                self._live_state = None
                self._last_scene = None
                self._live_was_initial = False
                self._logs.clear()
                if not self._injected_memory:
                    self.memory_poller.close()
                self._attach_attempted = False
            self._process = process
            self._process_key = key
            self._session_seconds = 0.0
            t = self.state["timer"]
            if process:
                created = process.get("created")
                missed = 0.0
                if isinstance(created, (int, float)):
                    missed = max(0.0, float(self._wall()) - float(created))
                self._session_seconds = missed
                if not t["started"]:
                    saves = self.list_save_files(self._extra_dirs)
                    no_saves = not any(self._is_valid_cached(p) for p in saves)
                    self._start_run(no_saves, missed)
                    self.state["timer"]["presumed_new"] = no_saves
                elif t["started"] and not t["completed"] and missed:
                    t["seconds"] += missed
                self.state["timer"]["running"] = True
                self._baseline_logs()
            else:
                t["running"] = False
            self._dirty = True
        self._last_tick = now

    def _is_valid_cached(self, p: Path) -> bool:
        c = self._cache.get(str(p))
        return bool(c and c[2] is not None)

    def _log_paths(self) -> list[Path]:
        if not self._process:
            return []
        dirs: list[Path] = []
        exe = self._process.get("exe")
        if exe:
            dirs.append(Path(exe).parent)
        dll = self._process.get("modules", {}).get("syberia2.dll", {}).get("path")
        if dll:
            p = Path(dll).parent
            dirs.extend([p, p.parent] if p.name.lower() == "dlls" else [p])
        local = os.environ.get("LOCALAPPDATA", "").strip()
        if local:
            for d in list(dirs):
                parts = [x for x in re.split(r"[\\/]+", str(d)) if x and not re.fullmatch(r"[A-Za-z]:", x)]
                dirs.append(Path(local).joinpath("VirtualStore", *parts))
        out = []
        for d in dirs:
            p = d / "debug.log"
            if p not in out:
                out.append(p)
        return out

    def _baseline_logs(self) -> None:
        self._logs = {}
        for p in self._log_paths():
            try:
                st = p.stat()
                self._logs[str(p)] = {"offset": st.st_size, "inode": st.st_ino, "tail": b""}
            except OSError:
                self._logs[str(p)] = {"offset": 0, "inode": None, "tail": b""}

    def _read_log_cinematics(self) -> list[str]:
        events: list[str] = []
        for p in self._log_paths():
            key = str(p)
            cur = self._logs.setdefault(key, {"offset": 0, "inode": None, "tail": b""})
            try:
                st = p.stat()
                if st.st_size < cur["offset"] or (cur["inode"] is not None and st.st_ino != cur["inode"]):
                    cur.update(offset=0, tail=b"")
                if st.st_size == cur["offset"]:
                    continue
                with p.open("rb") as f:
                    f.seek(cur["offset"])
                    data = f.read(1024 * 1024)
                cur["offset"] += len(data)
                cur["inode"] = st.st_ino
            except OSError:
                continue
            data = cur["tail"] + data
            lines = data.split(b"\n")
            cur["tail"] = lines.pop()[-4096:]
            for line in lines:
                m = re.search(rb"(?:Playing cinematic|Starting cinematic playback)\s+'([^']+)'", line)
                if m:
                    events.append(normalize_cinematic(m.group(1).decode("latin1")))
        return events

    def _cinematic_started(self, name: str) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        name = normalize_cinematic(name)
        if name == ENDING_CINEMATIC:
            if self._final_context:
                self._ending_active = True
            return out
        # Other cinematics unlock their story achievements as they begin.
        for slug, conds in STORY_RULES.items():
            if slug == "among_our_own":
                continue
            if any(c.get("block") == "history" and c.get("name") == name for c in conds):
                # Require the same cinematic to be associated with plausible
                # progress; menu replays of earlier cinematics are harmless only
                # if the player has already seen them, but the gallery may differ.
                if self._last_scene is not None and self._last_scene >= 10000:
                    self._merge("story", [slug])
        out.extend(self._collect("live"))
        return out

    def _ending_context(self) -> bool:
        """True when the player is in the final area, from live state or the latest save."""
        if self._final_context:
            return True
        if self._live_state is not None:
            return is_final_context(self._live_state)
        return is_final_context(self._latest_save)

    def poll_telemetry(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        self._poll_serial = getattr(self, "_poll_serial", 0) + 1
        # _tick clears the in-memory ending flags when the process disappears,
        # so remember whether the ending cinematic was playing beforehand.
        ending_before = bool(self._ending_active or getattr(self, "_log_ending_pending", False))
        process = self._observe_process()

        if process:
            if not self._injected_memory:
                if not self._attach_attempted:
                    self._attach_attempted = True
                    self.memory_poller.attach(process)
            snap = None
            if self.memory_poller.backend is not None:
                snap = self.memory_poller.read_snapshot()

            if snap is not None:
                scene = snap.get("scene")
                live = snap.get("state")
                if live is not None:
                    initial = is_initial_state(live)
                    if initial and not self._live_was_initial:
                        t = self.state["timer"]
                        if not (t["started"] and t["eligible"] and not t["completed"]
                                and t.get("early", True)):
                            self._start_run(True, self._session_seconds if not t["started"] else 0.0)
                        self.state["timer"]["early"] = True
                    self._live_was_initial = initial
                    if not initial and not is_early_state(live):
                        t = self.state["timer"]
                        if t.get("early"):
                            t["early"] = False
                            self._dirty = True
                    self._live_state = live
                    if scene is not None and scene >= 10000:
                        self._final_context = is_final_context(live)
                    out.extend(self._ingest(live, "live"))

                if scene is not None:
                    if scene >= 10000:
                        self._last_scene = scene
                        if live is None and self._latest_save is not None:
                            # Without live arrays, use a save only when it places
                            # the player in the same final scene.
                            candidate = dict(self._latest_save)
                            candidate["scene"] = scene
                            self._final_context = is_final_context(candidate)
                    elif not snap.get("cinematic_active") and not self._ending_active:
                        self._last_scene = scene
                        self._final_context = False

                cinematic = normalize_cinematic(snap.get("cinematic")) if snap.get("cinematic_active") else None
                if cinematic:
                    if cinematic != getattr(self, "_memory_cinematic", None):
                        out.extend(self._cinematic_started(cinematic))
                    self._memory_cinematic = cinematic
                else:
                    previous_cinematic = getattr(self, "_memory_cinematic", None)
                    self._memory_cinematic = None
                    if previous_cinematic == ENDING_CINEMATIC and self._ending_active:
                        self._ending_active = False
                        out.extend(self._finish("live"))

            # Log fallback: only newly appended lines during this process count.
            # Used when live cinematic memory is unavailable.
            memory_cinematics = snap is not None and "cinematic_flag" in (self.memory_poller.layout or {})
            for name in self._read_log_cinematics():
                if memory_cinematics:
                    continue
                if name == ENDING_CINEMATIC:
                    if self._ending_context():
                        # The log records the start of the ending cinematic.
                        # Award on the next poll while this process is still
                        # running, which is during the credits.
                        self._ending_active = True
                        self._log_ending_pending = True
                        self._log_ending_poll = getattr(self, "_poll_serial", 0)
                else:
                    out.extend(self._cinematic_started(name))

            if getattr(self, "_log_ending_pending", False) and not memory_cinematics:
                live = self._live_state
                confirmed = bool(live and _Index(live).match(_cin(ENDING_CINEMATIC)))
                later_poll = getattr(self, "_poll_serial", 0) > getattr(self, "_log_ending_poll", 0)
                if confirmed or later_poll:
                    self._log_ending_pending = False
                    self._ending_active = False
                    out.extend(self._finish("log"))
        else:
            # The game closed. If the ending cinematic had already started in
            # the final area, the player finished the game.
            if ending_before or getattr(self, "_log_ending_pending", False):
                self._log_ending_pending = False
                self._ending_active = False
                out.extend(self._finish("log"))
            self._memory_cinematic = None
            self._log_ending_pending = False

        out = self._drain(out)
        now = float(self._clock())
        if out or now - self._last_flush >= 10:
            self.flush()
        return out

    def poll(self, extra_dirs: list[str] | None = None) -> list[tuple[str, str]]:
        """Convenience polling loop for standalone use.

        The running process is polled before saves are read so the session
        timer sees the game before the first save of that session is imported.
        """
        out: list[tuple[str, str]] = []
        out.extend(self.poll_telemetry())
        files = self.list_save_files(extra_dirs if extra_dirs is not None else self._extra_dirs)
        for p in reversed(files):
            cached = self._cache.get(str(p))
            if not cached or cached[2] is None or cached[1] in self._seen_saves:
                continue
            try:
                parsed = self.parse_save(p.read_bytes())
            except OSError:
                continue
            if parsed:
                out.extend(self.evaluate_save_unlocks(parsed))
        return self._drain(out)


ADAPTER = Syberia2Adapter
