"""Call of Duty: World at War (Steam 10090): profile, read-only memory, and GSC telemetry."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import struct
import sys
import threading
import time
import zipfile
from pathlib import Path

from .base import GameAdapter
from . import codwaw_bridge as bridge
from .farcry_13520 import child, descend, steam_roots

LOG = logging.getLogger(__name__)
APPID = 10090
ROOT = Path(__file__).resolve().parents[2]
LEVELS = list(bridge.LEVELS)
LEVEL_NAMES = ["Semper Fi", "Little Resistance", "Hard Landing", "Vendetta", "Their Land, Their Blood",
               "Burn 'em Out", "Relentless", "Blood and Iron", "Ring of Steel", "Eviction",
               "Black Cats", "Blowtorch & Corkscrew", "Breaking Point", "Heart of the Reich", "Downfall"]
VETERANS = ["get-your-hands-dirty", "bloody-peleliu", "the-sword-is-broken", "architect",
            "the-hammer-strikes", "scorched-earth", "fearless", "hell-on-wheels", "no-return",
            "when-it-rains-it-pours", "one-bad-gato", "blowtorch-corkscrew", "setting-of-the-sun",
            "for-the-motherland", "bearing-the-burden"]
MISSION_RULES = {slug: {"indices": [i], "minimum": 4} for i, slug in enumerate(VETERANS)}
MISSION_RULES.update({
    "carlsons-raiders": {"indices": [0], "minimum": 1},
    "stormed-peleliu": {"indices": [1, 2, 5, 6], "minimum": 1},
    "the-last-stand": {"indices": [10, 11, 12], "minimum": 1},
    "stabbed-in-the-heart": {"indices": [3, 4, 7, 8, 9, 13, 14], "minimum": 1},
    "war-hero": {"indices": list(range(15)), "minimum": 1},
    "hardened-war-hero": {"indices": list(range(15)), "minimum": 3},
})

EVENTS = {
    "carlsons-raiders": "MAKIN_ACHIEVEMENT",
    "stormed-peleliu": "PELELIU_ACHIEVEMENT",
    "the-last-stand": "OKINAWA_ACHIEVEMENT",
    "stabbed-in-the-heart": "BERLIN_ACHIEVEMENT",
    "get-your-hands-dirty": "MAK_VETERAN_ACHIEVEMENT",
    "saved-private-ryan": "MAK_ACHIEVEMENT_RYAN",
    "bloody-peleliu": "PEL1_VETERAN_ACHIEVEMENT",
    "the-sword-is-broken": "PEL2_VETERAN_ACHIEVEMENT",
    "no-safe-place": "PEL2_ACHIEVEMENT_TREE",
    "architect": "SNIPER_VETERAN_ACHIEVEMENT",
    "the-professional": "SNIPER_ACHIEVEMENT_AMSEL",
    "gunslinger": "SNIPER_ACHIEVEMENT_GUNSLING",
    "the-hammer-strikes": "SEE1_VETERAN_ACHIEVEMENT",
    "scorched-earth": "PEL1A_VETERAN_ACHIEVEMENT",
    "firestarter": "ANY_ACHIEVEMENT_FTONLY",
    "fearless": "PEL1B_VETERAN_ACHIEVEMENT",
    "hell-on-wheels": "SEE2_VETERAN_ACHIEVEMENT",
    "iron-fist": "SEE2_ACHIEVEMENT_TOWER",
    "no-return": "BER1_VETERAN_ACHIEVEMENT",
    "ruthless": "BER1_ACHIEVEMENT_KILL15",
    "when-it-rains-it-pours": "BER2_VETERAN_ACHIEVEMENT",
    "shot-in-the-dark": "BER2_ACHIEVEMENT_KILL10",
    "one-bad-gato": "PBY_FLY_VETERAN_ACHIEVEMENT",
    "the-sum-of-all-zeros": "PBY_ACHIEVEMENT_ZEROS",
    "lights-out": "PBY_ACHIEVEMENT_LIGHTSOUT",
    "blowtorch-corkscrew": "OKI2_VETERAN_ACHIEVEMENT",
    "setting-of-the-sun": "OKI3_VETERAN_ACHIEVEMENT",
    "mortar-dom": "OKI3_ACHIEVEMENT_KILL8",
    "guardian-angel": "OKI3_ACHIEVEMENT_ANGEL",
    "for-the-motherland": "BER3_VETERAN_ACHIEVEMENT",
    "bearing-the-burden": "BER3B_VETERAN_ACHIEVEMENT",
    "close-shave": "ANY_ACHIEVEMENT_BANZAI",
    "snake-in-the-grass": "ANY_ACHIEVEMENT_GRASSJAP",
    "grave-robber": "ANY_ACHIEVEMENT_GRAVEFULL",
    "kamikaze": "ANY_ACHIEVEMENT_NOWEAPS",
    "throw-a-six-and-a-half": "ANY_ACHIEVEMENT_NODEATH",
    "war-hero": "WON_THE_WAR",
    "hardened-war-hero": "WON_THE_WAR_HARDCORE",
    "soul-survivor": "DLC2_ZOMBIE_SURVIVOR",
    "hammer-time": "DLC2_ZOMBIE_REPAIR_BOARDS",
    "weapon-of-minor-destruction": "DLC2_ZOMBIE_NUKE_KILLS",
    "big-baller": "DLC2_ZOMBIE_POINTS",
    "perk-a-holic": "DLC2_ZOMBIE_ALL_PERKS",
    "big-brawler": "DLC2_ZOMBIE_MELEE_KILLS",
    "dead-air": "DLC2_ZOMBIE_SECRET",
    "its-a-trap": "DLC2_ZOMBIE_ALL_TRAPS",
    "fertilizer-man": "DLC2_ZOMBIE_KILLS",
    "deadhead": "DLC2_ZOMBIE_HEADSHOTS",
    "locksmith": "DLC3_ZOMBIE_ALL_DOORS",
    "the-might-of-the-monkey": "DLC3_ZOMBIE_USE_MONKEY",
    "wacker-packer": "DLC3_ZOMBIE_PAP_ONCE",
    "frequent-flyer": "DLC3_ZOMBIE_FIVE_TELEPORTS",
    "40-knives": "DLC3_ZOMBIE_BOWIE_KILLS",
    "der-electrician": "DLC3_ZOMBIE_FAST_LINK",
    "acquire-waffle-weapons": "DLC3_ZOMBIE_RAY_TESLA",
    "perkaholics-anonymous": "DLC3_ZOMBIE_NO_PERKS",
    "pack-addict": "DLC3_ZOMBIE_TWO_UPGRADED",
    "elevate-your-senses": "DLC3_ZOMBIE_ANTI_GRAVITY",
}
ALL_SLUGS = tuple(EVENTS)
EVENT_TO_SLUG = {v.lower(): k for k, v in EVENTS.items()}
TELEMETRY_DVARS = {"la_waw_" + v.lower(): k for k, v in EVENTS.items()}
RELEVANT_DVARS = {"mis_difficulty", "cheat_items_set1"} | set(TELEMETRY_DVARS)

MAX_SAVE_SIZE = 64 * 1024 * 1024
MAX_CONFIG_SIZE = 2 * 1024 * 1024
PREFERRED_BASE = 0x00400000
DVAR_COUNT = 0x021ACF34
DVAR_ARRAY = 0x021ACF48


class SaveError(ValueError):
    pass


def _text(data, limit=MAX_CONFIG_SIZE):
    if isinstance(data, (bytes, bytearray)):
        if len(data) > limit:
            raise SaveError("Input is too large")
        try:
            text = bytes(data).decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = bytes(data).decode("cp1252")
            except UnicodeDecodeError as e:
                raise SaveError("Invalid text encoding") from e
    elif isinstance(data, str):
        text = data.lstrip("\ufeff")
        if len(text) > limit:
            raise SaveError("Input is too large")
    else:
        raise SaveError("Expected text or bytes")
    if any(ord(c) < 32 and c not in "\t\r\n" for c in text):
        raise SaveError("Binary or control characters in text")
    return text


def evaluate_dvars(d):
    if not isinstance(d, dict):
        raise SaveError("Expected a dvar mapping")
    out = {}
    if "mis_difficulty" in d:
        md = d["mis_difficulty"]
        if not isinstance(md, str) or not re.fullmatch(r"[0-4]{15,50}", md):
            raise SaveError("Invalid mis_difficulty")
        vals = [int(c) for c in md[:15]]
        for slug, rule in MISSION_RULES.items():
            out[slug] = all(vals[i] >= rule["minimum"] for i in rule["indices"])
    if "cheat_items_set1" in d:
        raw = d["cheat_items_set1"]
        if isinstance(raw, bool) or not re.fullmatch(r"-?[0-9]{1,10}", str(raw)):
            raise SaveError("Invalid cheat_items_set1")
        mask = int(raw)
        if not -2147483648 <= mask <= 4294967295:
            raise SaveError("Invalid cheat_items_set1")
        out["grave-robber"] = (mask & 8191) == 8191
    for key, slug in TELEMETRY_DVARS.items():
        if key in d:
            value = str(d[key])
            if value not in ("0", "1"):
                raise SaveError(f"Invalid telemetry value for {key}")
            if value == "1":
                out[slug] = True
    return out


def unlocked_from_dvars(d):
    result = evaluate_dvars(d)
    return [s for s in ALL_SLUGS if result.get(s)]


SET_RE = re.compile(
    r'^\s*(seta|set|sets|setu)\s+([A-Za-z_][A-Za-z0-9_]*)\s+'
    r'(?:"([^"]*)"|([^\s";]+))\s*;?\s*(?://.*)?$', re.I)
RELEVANT_LINE = re.compile(r'^\s*(?:seta|set|sets|setu)\s+(mis_difficulty|cheat_items_set1|la_waw_[A-Za-z0-9_]*)\b', re.I)


def parse_config_bytes(data):
    text = _text(data)
    d = {}
    found = False
    for line in text.splitlines():
        m = SET_RE.match(line)
        if m:
            found = True
            key = m.group(2).lower()
            if key in RELEVANT_DVARS or key in ("logfile", "mis_01", "mis_01_unlock", "cheat_points"):
                d[key] = m.group(3) if m.group(3) is not None else m.group(4)
        elif RELEVANT_LINE.match(line):
            raise SaveError("Malformed World at War progress setting")
    if not found:
        raise SaveError("No World at War config settings found")
    unlocked = unlocked_from_dvars(d)
    return {"type": "config", "dvars": d, "unlocked": unlocked}


def _pair(b, i):
    if i < 0 or i + 8 > len(b):
        return None
    n = struct.unpack_from("<I", b, i)[0]
    if not 1 <= n <= 128 or i + 8 + n > len(b):
        return None
    k = b[i + 4:i + 4 + n]
    if not re.fullmatch(rb"[A-Za-z_][A-Za-z0-9_]*", k):
        return None
    j = i + 4 + n
    m = struct.unpack_from("<I", b, j)[0]
    if m > 4096 or j + 4 + m > len(b):
        return None
    v = b[j + 4:j + 4 + m]
    if any(c < 32 and c not in (9, 10, 13) for c in v):
        return None
    return k.decode("ascii"), v.decode("latin1"), j + 4 + m


def parse_svg_bytes(data):
    if not isinstance(data, (bytes, bytearray)):
        raise SaveError("Expected save bytes")
    b = bytes(data)
    if len(b) < 0x400 or len(b) > MAX_SAVE_SIZE:
        raise SaveError("Save is truncated or too large")
    version = struct.unpack_from("<I", b, 0)[0]
    if version not in (0x127, 0x128):
        raise SaveError("Unsupported World at War save version")

    def cstr(a, z):
        end = b.find(b"\0", a, z)
        if end < 0:
            raise SaveError("Unterminated save header")
        return b[a:end].decode("latin1")

    level = cstr(0x20, 0x120)
    if level not in LEVELS:
        raise SaveError("Unknown campaign map")
    build = cstr(0x120, 0x220)
    if "JADAMS2" not in build:
        raise SaveError("Missing World at War build identifier")
    anchor = b"ui_nextMission"
    pos = b.find(struct.pack("<I", len(anchor)) + anchor)
    if pos < 0:
        raise SaveError("Saved dvar table not found")
    start = pos
    while True:
        prev = None
        for j in range(start - 9, max(-1, start - 4300), -1):
            r = _pair(b, j)
            if r and r[2] == start:
                prev = j
                break
        if prev is None:
            break
        start = prev
        if start < 0x400:
            raise SaveError("Invalid saved dvar table")
    d = {}
    j = start
    while len(d) < 32:
        r = _pair(b, j)
        if not r:
            raise SaveError("Truncated saved dvar table")
        if r[0] in d:
            raise SaveError("Duplicate saved dvar")
        d[r[0]] = r[1]
        j = r[2]
    persistent = {k: v for k, v in d.items() if k in RELEVANT_DVARS}
    return {
        "type": "save", "version": version, "map": level,
        "mission": LEVEL_NAMES[LEVELS.index(level)], "mission_index": LEVELS.index(level),
        "build": build, "description": cstr(0x2e0, 0x3e0),
        "saved_dvars": d,
        # A later mission or an achievement identifier in a snapshot is not proof of completion.
        "unlocked": unlocked_from_dvars(persistent),
    }


LOG_RE = re.compile(r"^\s*dvar set ([A-Za-z_][A-Za-z0-9_]*)(?:[ \t]+(.*?))?\s*$", re.I)


def parse_log_line(line, strict=False):
    """Return achievement slugs represented by one console log line."""
    try:
        line = _text(line, 65536)
    except SaveError:
        if strict:
            raise
        return []
    line = re.sub(r"\^[0-9]", "", line)
    m = LOG_RE.match(line)
    if not m:
        return []
    key = m.group(1).lower()
    value = (m.group(2) or "").strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = value[1:-1]
    try:
        if key in RELEVANT_DVARS:
            return unlocked_from_dvars({key: value})
        if key == "la_waw_achievement":
            ev = re.fullmatch(r"[0-9]{1,12}:([A-Za-z0-9_]+)", value)
            if not ev:
                raise SaveError("Malformed telemetry event")
            slug = EVENT_TO_SLUG.get(ev.group(1).lower())
            if not slug:
                raise SaveError("Unknown telemetry achievement")
            return [slug]
    except SaveError:
        if strict:
            raise
        return []
    return []


def trigger_rule(slug):
    if slug not in EVENTS:
        raise KeyError(slug)
    event = EVENTS[slug]
    rule = {
        "type": "codwaw_10090",
        "solo_only": True,
        "gsc": {"event": event, "dvar": "la_waw_" + event, "value": "1"},
        "memory": {"process": "CoDWaW.exe", "dvar": "la_waw_" + event, "value": "1"},
        "log": {"file": "console.log", "dvar": "la_waw_" + event, "value": "1"},
    }
    if slug in MISSION_RULES:
        r = MISSION_RULES[slug]
        rule["config"] = {"file": "config.cfg", "dvar": "mis_difficulty",
                          "indices": list(r["indices"]), "minimum": r["minimum"]}
    elif slug == "grave-robber":
        rule["config"] = {"file": "config.cfg", "dvar": "cheat_items_set1", "mask": 8191}
    return rule


def _valid(p):
    return isinstance(p, int) and 0x10000 <= p < 0xFFFF0000


class DvarReader:
    """Read the Steam single-player dvar pointer table without writing to the process."""

    def __init__(self, backend):
        self.backend = backend
        self.cache = {}
        self.names = {}
        self.last_table = None
        self.last_count = -1
        self.last_scan = -100.0

    def _read(self, addr, size):
        if not _valid(addr) or size <= 0:
            raise SaveError("Invalid memory address")
        b = self.backend.read_bytes(addr, size)
        if b is None or len(b) != size:
            raise SaveError("Unreadable game memory")
        return b

    def _string(self, addr, limit=128):
        if not _valid(addr):
            raise SaveError("Invalid string pointer")
        out = bytearray()
        while len(out) < limit:
            # Avoid crossing into an unreadable page.
            n = min(32, limit - len(out), 4096 - ((addr + len(out)) % 4096))
            b = self._read(addr + len(out), n)
            end = b.find(b"\0")
            if end >= 0:
                out.extend(b[:end])
                try:
                    return out.decode("ascii")
                except UnicodeDecodeError as e:
                    raise SaveError("Invalid memory string") from e
            out.extend(b)
        raise SaveError("Unterminated memory string")

    def read(self):
        base = self.backend.module_base()
        if not base:
            return {}
        delta = base - PREFERRED_BASE
        try:
            count = struct.unpack("<I", self._read(DVAR_COUNT + delta, 4))[0]
            if not 0 < count <= 20000:
                return {}
            now = time.monotonic()
            table = self._read(DVAR_ARRAY + delta, count * 4)
            if table != self.last_table or count != self.last_count or now - self.last_scan >= 5:
                refresh = now - self.last_scan >= 5
                names = {} if refresh else dict(self.names)
                cache = {}
                known = False
                for ptr in struct.unpack(f"<{count}I", table):
                    if not _valid(ptr):
                        continue
                    try:
                        if ptr in names:
                            name_ptr, name = names[ptr]
                        else:
                            name_ptr = struct.unpack("<I", self._read(ptr, 4))[0]
                            name = self._string(name_ptr, 128).lower()
                            names[ptr] = (name_ptr, name)
                    except SaveError:
                        continue
                    if name in ("mapname", "mis_01", "g_gameskill", "fs_game"):
                        known = True
                    if name in RELEVANT_DVARS:
                        cache[name] = (ptr, name_ptr)
                if not known and not ({"mis_difficulty", "cheat_items_set1"} & set(cache)):
                    self.cache = {}
                    return {}
                self.names = names
                self.cache = cache
                self.last_count = count
                self.last_table = table
                if refresh:
                    self.last_scan = now
            out = {}
            for name, (ptr, expected_name) in self.cache.items():
                try:
                    raw = self._read(ptr, 0x14)
                    name_ptr = struct.unpack_from("<I", raw, 0)[0]
                    if name_ptr != expected_name or self._string(name_ptr).lower() != name:
                        self.last_scan = -100
                        continue
                    typ = raw[0x0A]
                    if typ == 5:
                        value = str(struct.unpack_from("<i", raw, 0x10)[0])
                    elif typ == 7:
                        value = self._string(struct.unpack_from("<I", raw, 0x10)[0], 256)
                    else:
                        continue
                    evaluate_dvars({name: value})
                    out[name] = value
                except SaveError:
                    continue
            return out
        except (SaveError, struct.error):
            self.cache = {}
            self.names = {}
            self.last_table = None
            self.last_count = -1
            return {}


def _processes():
    if sys.platform != "win32":
        return []
    from . import _running_process_ids
    return _running_process_ids("CoDWaW.exe")


def game_running():
    if sys.platform != "win32":
        return False
    from . import _running_process_ids
    return bool(_running_process_ids("CoDWaW.exe") or _running_process_ids("CoDWaWmp.exe"))


def open_memory(pid):
    from .fallout_3_22370 import WindowsFallout3MemoryBackend
    from .syberia2_46510 import _modules
    backend = WindowsFallout3MemoryBackend(pid)
    mod = _modules(pid).get("codwaw.exe") or {}
    backend._base = int(mod.get("base") or 0)
    backend.module_base = lambda: backend._base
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


def _unique(paths):
    out, seen = [], set()
    for p in paths:
        p = Path(p)
        k = os.path.normcase(str(p)).lower()
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def _iter(path):
    try:
        return list(Path(path).iterdir())
    except OSError:
        return []


def discover_game_dirs(roots=None):
    roots = list(steam_roots() if roots is None else roots)
    libs = list(roots)
    for root in roots:
        try:
            text = (Path(root) / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', text):
            libs.append(Path(m.group(1).replace("\\\\", "\\")))
    games, homes = [], []
    for lib in _unique(libs):
        manifest = lib / "steamapps" / "appmanifest_10090.acf"
        try:
            text = manifest.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        m = re.search(r'"installdir"\s+"([^"]+)"', text, re.I)
        names = [m.group(1)] if m else ["Call of Duty World at War"]
        for name in names:
            if name in (".", "..") or "/" in name or "\\" in name:
                continue
            game = lib / "steamapps" / "common" / name
            if child(game, "CoDWaW.exe").is_file():
                games.append(game)
        proton = lib / "steamapps" / "compatdata" / "10090" / "pfx" / "drive_c" / "users" / "steamuser" / "AppData" / "Local" / "Activision" / "CoDWaW"
        if proton.is_dir():
            homes.append(proton)
    return _unique(games), _unique(homes)


def enable_logging(config: Path):
    """Enable console logging for fallback telemetry, preserving all other profile settings."""
    config = Path(config)
    raw = config.read_bytes()
    parsed = parse_config_bytes(raw)
    if parsed["dvars"].get("logfile") == "2":
        return False
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    lines = raw.splitlines(keepends=True)
    changed = False
    for i, line in enumerate(lines):
        body = line.rstrip(b"\r\n")
        ending = line[len(body):]
        if re.match(rb'^\s*(?:seta|set|sets|setu)\s+logfile(?:\s|$)', body, re.I):
            lines[i] = b'seta logfile "2"' + ending
            changed = True
    result = b"".join(lines)
    if not changed:
        if result and not result.endswith((b"\n", b"\r")):
            result += newline
        result += b'seta logfile "2"' + newline
    bridge.atomic_write(config, result)
    return True


def _catalog():
    try:
        d = json.loads((ROOT / "data" / "10090.json").read_text(encoding="utf-8"))
        return {a["slug"]: a for a in d.get("achievements", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


class CoDWaWAdapter(GameAdapter):
    appid = APPID
    title = "Call of Duty: World at War"
    short_name = "World at War"
    process_names = ("CoDWaW.exe",)
    default_test_slug = "carlsons-raiders"
    detection_status = "verified"

    def __init__(self, state_path=None, game_dirs=None, home_dirs=None, auto_install=True,
                 memory_backend=None, background_install=True):
        self.catalog = _catalog()
        self.state_path = Path(state_path) if state_path is not None else data_dir() / "codwaw_10090_state.json"
        self._fixed_games = [Path(p) for p in game_dirs] if game_dirs is not None else None
        self._fixed_homes = [Path(p) for p in home_dirs] if home_dirs is not None else None
        self.auto_install = auto_install
        self.background_install = background_install
        self.progress = {"unlocked": [], "logs": {}}
        try:
            d = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                if isinstance(d.get("unlocked"), list):
                    self.progress["unlocked"] = [s for s in ALL_SLUGS if s in d["unlocked"]]
                if isinstance(d.get("logs"), dict):
                    self.progress["logs"] = {k: v for k, v in d["logs"].items() if isinstance(v, dict)}
        except (OSError, ValueError, TypeError):
            pass
        self._stored = json.dumps(self.progress, sort_keys=True)
        self._announced = set()
        self._lock = threading.RLock()
        self._extra = []
        self._discover_time = -100.0
        self._games = []
        self._homes = []
        self._snapshots = {}
        self._memory = memory_backend
        self._fixed_memory = memory_backend is not None
        self._reader = DvarReader(memory_backend) if memory_backend is not None else None
        self._pid = None
        self._install_thread = None
        self._install_time = -100.0
        self._closed = False

    def _discover(self):
        now = time.monotonic()
        if now - self._discover_time < 5:
            return
        if self._fixed_games is None:
            games, homes = discover_game_dirs()
        else:
            games, homes = list(self._fixed_games), []
        if self._fixed_homes is not None:
            homes = list(self._fixed_homes)
        elif self._fixed_games is None:
            local = os.environ.get("LOCALAPPDATA", "").strip()
            if local:
                homes.insert(0, Path(local) / "Activision" / "CoDWaW")
            for g in games:
                if child(g, "players").is_dir():
                    homes.append(g)
        self._games, self._homes = _unique(games), _unique(homes)
        self._discover_time = now

    def game_dirs(self):
        self._discover()
        out = list(self._games)
        if self._memory is not None:
            exe = getattr(self._memory, "exe_path", None)
            if exe:
                p = Path(exe).parent
                if child(p, "CoDWaW.exe").is_file():
                    out.append(p)
        for raw in self._extra:
            p = Path(os.path.expandvars(str(raw)))
            if child(p, "CoDWaW.exe").is_file():
                out.append(p)
        return _unique(out)

    def home_dirs(self):
        self._discover()
        out = list(self._homes)
        for raw in self._extra:
            p = Path(os.path.expandvars(str(raw)))
            if p.suffix:
                p = p.parent
            for candidate in [p, *list(p.parents)[:4]]:
                if child(candidate, "players").is_dir() and (
                    candidate.name.lower() == "codwaw" or child(candidate, "CoDWaW.exe").is_file()
                ):
                    out.append(candidate)
                    break
        return _unique(out)

    def profiles(self):
        out = []
        for home in self.home_dirs():
            out.extend(p for p in _iter(descend(home, "players", "profiles")) if p.is_dir())
        return _unique(out)

    def save_dirs(self, extra_dirs=None):
        if extra_dirs is not None:
            self._extra = list(extra_dirs)
        out = super().save_dirs([os.path.expandvars(str(p)) for p in (extra_dirs or [])])
        for p in self.profiles():
            out.extend([p, child(p, "save")])
        return _unique(out)

    def list_save_files(self, extra_dirs=None):
        found = []
        for d in self.save_dirs(extra_dirs):
            candidates = [d] if d.is_file() else _iter(d)
            for p in candidates:
                try:
                    name = p.name.lower()
                    if not p.is_file():
                        continue
                    if name != "config.cfg" and p.suffix.lower() != ".svg":
                        continue
                    size = p.stat().st_size
                    limit = MAX_CONFIG_SIZE if name == "config.cfg" else MAX_SAVE_SIZE
                    if 0 < size <= limit:
                        found.append(p)
                except OSError:
                    continue
        return sorted(_unique(found), key=lambda p: (p.stat().st_mtime if p.exists() else 0, str(p)))

    def file_snapshot(self, path):
        path = Path(path)
        try:
            st = path.stat()
            sig = (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)
            limit = MAX_CONFIG_SIZE if path.name.lower() == "config.cfg" else MAX_SAVE_SIZE
            if st.st_size > limit:
                return None
            key = str(path)
            cached = self._snapshots.get(key)
            if cached and cached[0] == sig:
                return cached[1]
            data = path.read_bytes()
            after = path.stat()
            if (after.st_size, after.st_mtime_ns, after.st_ctime_ns, after.st_ino) != sig:
                return None
            snap = {"path": key, "size": len(data), "mtime": after.st_mtime,
                    "sha256": hashlib.sha256(data).hexdigest(), "data": data}
            if len(self._snapshots) >= 128:
                self._snapshots.pop(next(iter(self._snapshots)))
            self._snapshots[key] = (sig, snap)
            return snap
        except OSError:
            return None

    def parse_save(self, data):
        try:
            if not isinstance(data, (bytes, bytearray)):
                return None
            b = bytes(data)
            if len(b) >= 4 and struct.unpack_from("<I", b, 0)[0] in (0x127, 0x128):
                return parse_svg_bytes(b)
            return parse_config_bytes(b)
        except (ValueError, TypeError, struct.error, IndexError, OverflowError):
            return None

    def parse_save_path(self, path, data):
        name = Path(path).name.lower()
        try:
            if name == "config.cfg":
                return parse_config_bytes(data)
            if name.endswith(".svg"):
                return parse_svg_bytes(data)
        except (ValueError, TypeError, struct.error, IndexError, OverflowError):
            return None
        return None

    def _add(self, slugs):
        selected = set(self.progress["unlocked"]) | {s for s in slugs if s in EVENTS}
        self.progress["unlocked"] = [s for s in ALL_SLUGS if s in selected]

    def _store(self):
        current = json.dumps(self.progress, sort_keys=True)
        if current == self._stored:
            return
        try:
            bridge.atomic_write(self.state_path, current.encode("utf-8"))
            self._stored = current
        except OSError:
            LOG.warning("Could not save World at War watcher state")

    def _pending(self, source):
        self._store()
        out = []
        for slug in self.progress["unlocked"]:
            if slug not in self._announced:
                self._announced.add(slug)
                title = (self.catalog.get(slug) or {}).get("title", slug)
                out.append((slug, f"{title} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed):
        if not isinstance(parsed, dict):
            return []
        with self._lock:
            self._add(parsed.get("unlocked") or [])
            return self._pending("config" if parsed.get("type") == "config" else "save")

    def process_log_line(self, line):
        with self._lock:
            self._add(parse_log_line(line))

    @staticmethod
    def _signature(fh, offset):
        fh.seek(0)
        head = fh.read(min(offset, 128))
        start = max(0, offset - 128)
        fh.seek(start)
        tail = fh.read(offset - start)
        return hashlib.sha256(head + b"\0" + tail).hexdigest()

    def tail_log(self, path):
        path = Path(path)
        key = str(path)
        with self._lock:
            try:
                with path.open("rb") as fh:
                    size = os.fstat(fh.fileno()).st_size
                    state = self.progress["logs"].get(key) or {}
                    offset = state.get("offset", 0)
                    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
                        offset = 0
                    if offset > size or (offset and state.get("sig") != self._signature(fh, offset)):
                        offset = 0
                    fh.seek(offset)
                    chunk = fh.read(min(size - offset, 16 * 1024 * 1024))
                    end = chunk.rfind(b"\n")
                    if end < 0:
                        if len(chunk) >= 16 * 1024 * 1024:
                            end = len(chunk) - 1
                        else:
                            if offset != state.get("offset", 0):
                                self.progress["logs"][key] = {"offset": offset, "sig": self._signature(fh, offset)}
                            return
                    complete = chunk[:end + 1]
                    for raw in complete.splitlines():
                        self.process_log_line(raw.decode("latin1"))
                    offset += len(complete)
                    self.progress["logs"][key] = {"offset": offset, "sig": self._signature(fh, offset)}
            except OSError:
                return

    def log_files(self):
        out = []
        for base in _unique(self.home_dirs() + self.game_dirs()):
            out.append(descend(base, "main", "console.log"))
            out.append(child(base, "console.log"))
            for mod in _iter(child(base, "mods")):
                if mod.is_dir():
                    out.append(child(mod, "console.log"))
        return _unique(out)

    def install_bridges(self):
        if not self.auto_install or game_running():
            return
        games = self.game_dirs()
        homes = self.home_dirs()
        for game in games:
            try:
                bridge.install_fastfiles(game, self.state_path.parent / "codwaw_10090_backups", running=game_running)
            except (OSError, ValueError) as e:
                LOG.warning("World at War bridge installation failed: %s", e)
        for home in homes:
            for mod in _iter(child(home, "mods")):
                if not mod.is_dir() or game_running():
                    continue
                try:
                    bridge.install_mod_overlay(mod)
                except (OSError, ValueError, zipfile.BadZipFile) as e:
                    LOG.warning("World at War mod telemetry installation failed for %s: %s", mod, e)
        if games:
            for profile in self.profiles():
                config = child(profile, "config.cfg")
                if config.is_file() and not game_running():
                    try:
                        enable_logging(config)
                    except (OSError, ValueError) as e:
                        LOG.warning("Could not enable World at War console logging: %s", e)

    def _ensure_bridges(self):
        if not self.auto_install or self._closed:
            return
        now = time.monotonic()
        if now - self._install_time < 30:
            return
        if self._install_thread and self._install_thread.is_alive():
            return
        if game_running():
            return
        self._install_time = now
        if self.background_install:
            self._install_thread = threading.Thread(target=self.install_bridges, name="codwaw-bridge", daemon=True)
            self._install_thread.start()
        else:
            self.install_bridges()

    def _poll_memory(self):
        if not self._fixed_memory:
            pids = _processes()
            pid = pids[0] if pids else None
            if self._memory is not None and (pid != self._pid or not self._memory.attached):
                self._memory.close()
                self._memory = None
                self._reader = None
                self._pid = None
            if self._memory is None and pid is not None:
                backend = open_memory(pid)
                if backend.attached:
                    self._memory = backend
                    self._reader = DvarReader(backend)
                    self._pid = pid
                else:
                    backend.close()
        if self._reader is not None:
            self._add(unlocked_from_dvars(self._reader.read()))

    def poll_telemetry(self):
        with self._lock:
            if self._closed:
                return []
            self._ensure_bridges()
            for p in self.list_save_files(self._extra):
                if p.name.lower() == "config.cfg":
                    snap = self.file_snapshot(p)
                    if snap:
                        parsed = self.parse_save_path(p, snap["data"])
                        if parsed:
                            self._add(parsed["unlocked"])
            for p in self.log_files():
                self.tail_log(p)
            try:
                self._poll_memory()
            except (OSError, ValueError, AttributeError) as e:
                LOG.debug("World at War memory poll skipped: %s", e)
            return self._pending("live")

    def close(self):
        with self._lock:
            self._closed = True
            self._store()
            if self._memory is not None and not self._fixed_memory:
                self._memory.close()
            self._memory = None
            self._reader = None
            self._snapshots.clear()

    def format_save(self, parsed):
        return f"[World at War: {parsed.get('map', parsed.get('type', '?'))}; {len(parsed.get('unlocked') or [])} achievements]"


CoDWaWAdapter.catalog = _catalog()
