"""Geometry Wars: Retro Evolved (Steam 8400): read-only live memory and leaderboard."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path

from .base import GameAdapter

LOG = logging.getLogger(__name__)
APPID = 8400
ROOT = Path(__file__).resolve().parents[2]
PREFERRED_BASE = 0x00400000
PLAYER_LIST = 0x170094
PLAYER_SENTINEL = 0x170090
PLAYER_VTABLE = 0xE120C
PLAYER_SIZE = 0xE8
GAME_STATE = 0x23C8C4
HIGH_SCORE = 0x23C898
LEADERBOARD = 0x243448
SAVE_SIZE = 320
MAX_NODES = 16
POLL_INTERVAL = 0.075
MAX_SCORE = 10 ** 15

SIGNATURES = {
    0x24AD3: bytes.fromhex("83 86 A0 00 00 00 FF"),
    0x2480C: bytes.fromhex("89 86 8C 00 00 00 F3 0F 11 86"),
    0x11501: bytes.fromhex("01 86 98 00 00 00"),
    0x24BE0: bytes.fromhex("A1 94 00 57 00"),
    0x2443E: bytes.fromhex("C6 86 CC 00 00 00 01"),
}

# slug -> (field, offset, type, minimum, requires no death)
CONDITIONS = {
    "multitastic": ("multiplier", 0xC0, "int32", 10, False),
    "mad-cat-skillz": ("lives", 0xA0, "int32", 9, False),
    "quartermaster": ("bombs", 0x8C, "int32", 9, False),
    "pacifism": ("elapsed", 0xD0, "float32", 60, True),
}
for _threshold in (100000, 250000, 500000, 1000000):
    CONDITIONS[f"score-{_threshold}"] = ("score", 0x98, "int64", _threshold, False)
for _threshold in (100000, 250000, 500000, 1000000):
    CONDITIONS[f"survived-{_threshold}"] = ("score", 0x98, "int64", _threshold, True)
ALL_SLUGS = tuple(CONDITIONS)
SAVE_RELATIVE = r"%LOCALAPPDATA%\Bizarre Creations\Geometry Wars Retro Evolved\data.bin"


class MemoryReadError(ValueError):
    pass


def trigger_rule(slug):
    if slug not in CONDITIONS:
        raise KeyError(slug)
    field, offset, kind, minimum, deathless = CONDITIONS[slug]
    conditions = [{"field": field, "offset": hex(offset), "type": kind, "op": ">=", "value": minimum}]
    if slug == "pacifism":
        conditions.append({"field": "fired", "offset": "0xcc", "type": "uint8", "op": "==", "value": 0})
    if deathless:
        conditions.append({"field": "died", "offset": "0xcd", "type": "uint8", "op": "==", "value": 0})
    rule = {
        "type": "geowars_8400",
        "achievement": slug,
        "read_only": True,
        "memory": {
            "process": "GeometryWars.exe",
            "player_list": hex(PLAYER_LIST),
            "player_vtable": hex(PLAYER_VTABLE),
            "game_state": hex(GAME_STATE),
            "active_states": [2, 3],
            "conditions": conditions,
        },
    }
    if slug.startswith("score-"):
        rule["highscore"] = {"offset": hex(HIGH_SCORE), "leaderboard": hex(LEADERBOARD),
                             "type": "int64", "op": ">=", "value": minimum}
        rule["save"] = {"file": SAVE_RELATIVE, "size": SAVE_SIZE, "entries": 10,
                        "entry_size": 32, "score_offset": 0, "type": "int64",
                        "op": ">=", "value": minimum}
    return rule


def _valid_score(value):
    return isinstance(value, int) and 0 <= value <= MAX_SCORE


def score_unlocks(score):
    if not _valid_score(score):
        return []
    return [s for s in ALL_SLUGS if s.startswith("score-") and score >= CONDITIONS[s][3]]


def parse_leaderboard(data):
    if not isinstance(data, (bytes, bytearray)) or len(data) != SAVE_SIZE:
        return None
    entries = []
    for i in range(10):
        off = i * 32
        score = struct.unpack_from("<q", data, off)[0]
        if not _valid_score(score):
            return None
        name = bytes(data[off + 8:off + 32]).split(b"\0", 1)[0].decode("utf-8", errors="replace")
        entries.append({"score": score, "name": name})
    high = max(e["score"] for e in entries)
    return {"type": "leaderboard", "entries": entries, "high_score": high,
            "unlocked": score_unlocks(high)}


def evaluate_player(player, state=2):
    if state not in (2, 3) or not isinstance(player, dict):
        return []
    out = []
    for slug, (field, _offset, _kind, minimum, deathless) in CONDITIONS.items():
        value = player.get(field)
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < minimum:
            continue
        if deathless and (player.get("died") != 0 or player.get("lives", 0) <= 0):
            continue
        if slug == "pacifism" and player.get("fired") != 0:
            continue
        out.append(slug)
    return out


def _valid_ptr(p):
    return isinstance(p, int) and 0x10000 <= p < 0xFFFF0000


class GeometryWarsReader:
    def __init__(self, backend):
        self.backend = backend
        self.verified_base = 0

    def read(self, addr, size):
        if not _valid_ptr(addr) or size <= 0 or addr + size > 0x100000000:
            raise MemoryReadError("Invalid memory address")
        data = self.backend.read_bytes(addr, size)
        if data is None or len(data) != size:
            raise MemoryReadError("Unreadable game memory")
        return bytes(data)

    def unpack(self, fmt, addr):
        return struct.unpack("<" + fmt, self.read(addr, struct.calcsize("<" + fmt)))[0]

    def verify(self, base):
        if not _valid_ptr(base):
            return False
        if self.verified_base == base:
            return True
        try:
            for offset, expected in SIGNATURES.items():
                actual = self.read(base + offset, len(expected))
                if actual == expected:
                    continue
                if offset == 0x24BE0 and actual == b"\xA1" + struct.pack("<I", base + PLAYER_LIST):
                    continue
                return False
        except (MemoryReadError, OSError):
            return False
        self.verified_base = base
        return True

    def find_player(self, base):
        node = self.unpack("I", base + PLAYER_LIST)
        seen = set()
        for _ in range(MAX_NODES):
            if not node or node == base + PLAYER_SENTINEL:
                return 0
            if node in seen:
                raise MemoryReadError("Cyclic player list")
            seen.add(node)
            player, following = struct.unpack("<II", self.read(node, 8))
            if not player:
                return 0
            flags = self.unpack("I", player + 0x24)
            if flags & 1:
                node = following
                continue
            if self.unpack("I", player) != base + PLAYER_VTABLE:
                raise MemoryReadError("Unexpected player vtable")
            return player
        raise MemoryReadError("Player list is too long")

    @staticmethod
    def decode(base, address, raw):
        def get(fmt, off):
            return struct.unpack_from("<" + fmt, raw, off)[0]

        if get("I", 0) != base + PLAYER_VTABLE:
            raise MemoryReadError("Unexpected player vtable")
        if get("I", 0x24) & 1:
            raise MemoryReadError("Deleted player")
        if get("I", 0x44) != 0 or get("I", 0xD8) != address:
            raise MemoryReadError("Invalid player object")
        p = {
            "address": address,
            "flags": get("I", 0x24),
            "bombs": get("i", 0x8C),
            "score": get("q", 0x98),
            "lives": get("i", 0xA0),
            "weapon": get("i", 0xA4),
            "multiplier": get("i", 0xC0),
            "fired": get("B", 0xCC),
            "died": get("B", 0xCD),
            "elapsed": get("f", 0xD0),
            "bonus": (get("i", 0xAC), get("i", 0xB0), get("i", 0xB4)),
        }
        # The constructor links the player before initializing its fields.
        # Bonus thresholds are among the last fields it initializes.
        if any(v == 0 for v in p["bonus"]):
            raise MemoryReadError("Player is not initialized")
        if (not _valid_score(p["score"]) or p["lives"] < 0 or p["bombs"] < 0
                or p["multiplier"] < 1 or p["fired"] not in (0, 1) or p["died"] not in (0, 1)
                or not math.isfinite(p["elapsed"]) or p["elapsed"] < 0):
            raise MemoryReadError("Invalid player values")
        return p

    def player_snapshot(self):
        try:
            base = self.backend.module_base()
            if not self.verify(base):
                return None
            state = self.unpack("i", base + GAME_STATE)
            if state not in (2, 3):
                return None
            address = self.find_player(base)
            if not address:
                return None
            first = self.decode(base, address, self.read(address, PLAYER_SIZE))
            second = self.decode(base, address, self.read(address, PLAYER_SIZE))
            if self.find_player(base) != address or self.unpack("i", base + GAME_STATE) != state:
                return None
            for key in first:
                if key != "elapsed" and first[key] != second[key]:
                    return None
            if second["elapsed"] < first["elapsed"]:
                return None
            second["state"] = state
            return second
        except (MemoryReadError, OSError, struct.error):
            return None

    def high_score(self):
        try:
            base = self.backend.module_base()
            if not self.verify(base):
                return 0
            state = self.unpack("i", base + GAME_STATE)
            if state not in (0, 1, 2, 3, 4):
                return 0
        except (MemoryReadError, OSError, struct.error):
            return 0
        best = 0
        try:
            a = self.unpack("q", base + HIGH_SCORE)
            b = self.unpack("q", base + HIGH_SCORE)
            if a == b and _valid_score(a):
                best = a
        except (MemoryReadError, OSError, struct.error):
            pass
        try:
            a = self.read(base + LEADERBOARD, SAVE_SIZE)
            b = self.read(base + LEADERBOARD, SAVE_SIZE)
            if a == b:
                parsed = parse_leaderboard(a)
                if parsed:
                    best = max(best, parsed["high_score"])
        except (MemoryReadError, OSError, struct.error):
            pass
        try:
            if self.unpack("i", base + GAME_STATE) not in (0, 1, 2, 3, 4):
                return 0
        except (MemoryReadError, OSError, struct.error):
            return 0
        return best


def _processes():
    if sys.platform != "win32":
        return []
    from . import _running_process_ids
    return _running_process_ids("GeometryWars.exe")


def open_memory(pid):
    from .fallout_3_22370 import WindowsFallout3MemoryBackend
    from .syberia2_46510 import _modules

    backend = WindowsFallout3MemoryBackend(pid)
    pid = int(pid)

    def module_base():
        if not backend._base and backend.handle:
            mod = _modules(pid).get("geometrywars.exe") or {}
            backend._base = int(mod.get("base") or 0)
        return backend._base

    backend._base = 0
    backend.module_base = module_base
    return backend


def data_dir():
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser()
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements"


def _catalog():
    try:
        d = json.loads((ROOT / "data" / "8400.json").read_text(encoding="utf-8"))
        return {a["slug"]: a for a in d.get("achievements", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


class GeometryWarsAdapter(GameAdapter):
    appid = APPID
    title = "Geometry Wars: Retro Evolved"
    short_name = "Geometry Wars"
    process_names = ("geometrywars.exe",)
    default_test_slug = "score-100000"
    detection_status = "verified"

    def __init__(self, memory_backend=None, state_path=None, save_dirs=None, *,
                 background=None, process_finder=None, memory_factory=None, clock=time.monotonic):
        self.catalog = _catalog()
        self._lock = threading.RLock()
        self._clock = clock
        self._fixed = memory_backend is not None
        self._memory = memory_backend
        self._reader = GeometryWarsReader(memory_backend) if memory_backend is not None else None
        self._pid = None
        self._processes = process_finder or _processes
        self._open = memory_factory or open_memory
        self._fixed_dirs = [Path(p) for p in save_dirs] if save_dirs is not None else None
        self._extra = []
        self._background = (sys.platform == "win32" and not self._fixed) if background is None else background
        self._thread = None
        self._stop = threading.Event()
        self._closed = False
        self._last_scan = -100.0
        self._last_save_scan = -100.0
        self._save_cache = {}
        if state_path is not None:
            self.state_path = Path(state_path)
        elif self._fixed:
            self.state_path = None
        else:
            self.state_path = data_dir() / "geowars_8400_state.json"
        self._unlocked = set()
        self._pending = {}
        self._announced = set()
        self._dirty = False
        if self.state_path is not None:
            try:
                d = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(d, dict) and isinstance(d.get("unlocked"), list):
                    self._unlocked = {s for s in d["unlocked"] if isinstance(s, str) and s in CONDITIONS}
            except (OSError, ValueError, TypeError):
                pass
        for s in ALL_SLUGS:
            if s in self._unlocked:
                self._pending[s] = "saved progress"

    def save_dirs(self, extra_dirs=None):
        if extra_dirs:
            for raw in extra_dirs:
                if str(raw) not in self._extra:
                    self._extra.append(str(raw))
        out = super().save_dirs(self._extra)
        if self._fixed_dirs is not None:
            out.extend(self._fixed_dirs)
        elif not self._fixed:
            local = os.environ.get("LOCALAPPDATA", "").strip()
            if local:
                out.append(Path(local) / "Bizarre Creations" / "Geometry Wars Retro Evolved")
        unique = {}
        for p in out:
            unique.setdefault(str(p).lower(), p)
        return list(unique.values())

    def list_save_files(self, extra_dirs=None):
        found = []
        for d in self.save_dirs(extra_dirs):
            try:
                p = d if d.name.lower() == "data.bin" else d / "data.bin"
                if p.is_file() and p.stat().st_size == SAVE_SIZE:
                    found.append(p)
            except OSError:
                continue
        return found

    def file_snapshot(self, path):
        try:
            p = Path(path)
            if p.name.lower() != "data.bin":
                return None
            before = p.stat()
            if before.st_size != SAVE_SIZE:
                return None
            with p.open("rb") as f:
                data = f.read(SAVE_SIZE + 1)
            after = p.stat()
            if len(data) != SAVE_SIZE or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                return None
            return {"path": str(p), "size": len(data), "mtime": after.st_mtime,
                    "sha256": hashlib.sha256(data).hexdigest(), "data": data}
        except OSError:
            return None

    def parse_save(self, data):
        return parse_leaderboard(data)

    def parse_save_path(self, path, data):
        if Path(path).name.lower() != "data.bin":
            return None
        return parse_leaderboard(data)

    def _add(self, slugs, source):
        for s in slugs:
            if s in CONDITIONS and s not in self._unlocked:
                self._unlocked.add(s)
                self._dirty = True
                if s not in self._announced:
                    self._pending[s] = source

    def _store(self):
        if not self._dirty or self.state_path is None:
            self._dirty = False
            return
        tmp = None
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=self.state_path.name + ".", suffix=".tmp",
                                       dir=str(self.state_path.parent))
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"unlocked": [s for s in ALL_SLUGS if s in self._unlocked]}, f)
            os.replace(tmp, self.state_path)
            tmp = None
            self._dirty = False
        except OSError:
            LOG.warning("Could not save Geometry Wars watcher state")
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def _emit(self):
        self._store()
        out = []
        for s in ALL_SLUGS:
            if s in self._pending:
                source = self._pending.pop(s)
                self._announced.add(s)
                title = (self.catalog.get(s) or {}).get("title", s)
                out.append((s, f"{title} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed):
        if not isinstance(parsed, dict) or parsed.get("type") != "leaderboard":
            return []
        with self._lock:
            self._add(score_unlocks(parsed.get("high_score")), "data.bin")
            return self._emit()

    def _poll_saves(self, force=False):
        now = self._clock()
        if not force and now - self._last_save_scan < 2.0:
            return
        self._last_save_scan = now
        for p in self.list_save_files():
            try:
                st = p.stat()
                sig = (st.st_size, st.st_mtime_ns, st.st_ctime_ns)
                key = str(p)
                if self._save_cache.get(key) == sig:
                    continue
                snap = self.file_snapshot(p)
                if snap:
                    parsed = self.parse_save_path(p, snap["data"])
                    if parsed is not None:
                        self._add(parsed["unlocked"], "data.bin")
                        self._save_cache[key] = sig
            except OSError:
                continue

    def _detach(self):
        if self._memory is not None and not self._fixed:
            try:
                self._memory.close()
            except OSError:
                pass
        self._memory = None
        self._reader = None
        self._pid = None

    def _ensure_memory(self):
        if self._fixed:
            return self._reader is not None
        if self._memory is not None:
            if self._memory.attached:
                return True
            self._detach()
            self._last_scan = -100.0
        now = self._clock()
        if now - self._last_scan < 1.0:
            return False
        self._last_scan = now
        for pid in self._processes():
            backend = self._open(pid)
            if backend.attached:
                self._memory = backend
                self._reader = GeometryWarsReader(backend)
                self._pid = pid
                return True
            backend.close()
        return False

    def _sample(self):
        try:
            if not self._ensure_memory():
                return
            player = self._reader.player_snapshot()
            if player is not None:
                self._add(evaluate_player(player, player["state"]), "live memory")
            self._add(score_unlocks(self._reader.high_score()), "high score")
        except (OSError, ValueError, AttributeError, struct.error) as exc:
            LOG.debug("Geometry Wars memory poll skipped: %s", exc)

    def _run_background(self):
        while not self._stop.wait(POLL_INTERVAL):
            with self._lock:
                if self._closed:
                    break
                self._sample()
                self._store()
                if self._memory is None:
                    self._thread = None
                    break
        with self._lock:
            if self._thread is threading.current_thread():
                self._thread = None

    def poll_telemetry(self):
        with self._lock:
            if self._closed:
                return []
            self._poll_saves()
            if self._thread is None or not self._thread.is_alive():
                self._sample()
                if self._background and self._memory is not None and not self._stop.is_set():
                    self._thread = threading.Thread(target=self._run_background,
                                                    name="geometrywars-live", daemon=True)
                    self._thread.start()
            return self._emit()

    def has_pending(self):
        with self._lock:
            return bool(self._pending)

    def close(self):
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=1.0)
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._store()
            if not self._fixed:
                self._detach()

    def format_save(self, parsed):
        return f"[Geometry Wars leaderboard: high score {parsed.get('high_score', 0)}]"


GeometryWarsAdapter.catalog = _catalog()
