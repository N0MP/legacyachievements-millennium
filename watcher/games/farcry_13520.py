"""Far Cry (2004, Steam AppID 13520): Lua bridge, live log, and save adapter."""
from __future__ import annotations
import hashlib, io, logging, os, re, threading, time, zipfile
import struct, zlib, json, os, sys
from pathlib import Path

FREQ = [
47,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
131,0,0,0,0,0,0,0,0,0,0,0,0,0,2,0,
61,51,19,2,18,15,3,0,0,0,0,0,0,0,0,0,
0,7,0,14,2,0,7,9,0,1,0,0,4,0,0,2,
28,0,26,6,14,4,0,0,7,0,0,0,0,0,0,0,
0,11,0,5,5,6,0,0,0,4,0,0,0,0,6,3,
5,0,10,10,22,6,0,0,0,0,0,0,0,0,0,0,
] + [0]*128

def build_codes():
    freq=FREQ[:]
    for a,b in [('0','9'),('a','z'),('A','Z')]:
        for c in range(ord(a),ord(b)+1): freq[c]+=1
    nodes=[None]*256
    queue=[(freq[i]+1,i,i) for i in range(256)]
    order=256
    while len(queue)>1:
        queue.sort(key=lambda x:(x[0],x[1]))
        a=queue.pop(0); b=queue.pop(0)
        nodes.append((a[2],b[2]))
        queue.append((a[0]+b[0],order,len(nodes)-1)); order+=1
    codes={}
    def walk(i,p):
        if i<256: codes[i]=p; return
        z,o=nodes[i]
        walk(z,p+'0'); walk(o,p+'1')
    walk(queue[0][2],'')
    return codes

CODES=build_codes()
DECODE={v:k for k,v in CODES.items()}

def encode(s):
    return ''.join(CODES[c] for c in s.encode('latin1'))+CODES[0]

class SaveError(ValueError): pass

class Reader:
    def __init__(self,data,limit=None):
        self.bits=''.join(format(x,'08b') for x in data)
        self.limit=len(self.bits) if limit is None else limit
        self.pos=0
    def raw(self,n):
        if n<0 or self.pos+n>self.limit: raise SaveError('Unexpected end of save stream')
        s=self.bits[self.pos:self.pos+n]; self.pos+=n
        return s
    def uint(self,n=32):
        s=self.raw(n)
        return int.from_bytes(int(s,2).to_bytes(n//8,'big'),'little') if n else 0
    def sint(self,n=32):
        v=self.uint(n)
        return v-(1<<n) if v&(1<<(n-1)) else v
    def float(self):
        return struct.unpack('<f',struct.pack('<I',self.uint(32)))[0]
    def string(self):
        out=bytearray(); p=''
        while True:
            p+=self.raw(1)
            if p in DECODE:
                c=DECODE[p]; p=''
                if c==0: return out.decode('latin1')
                out.append(c)
                if len(out)>255: raise SaveError('String too long')
    def cookie(self,c):
        v=self.uint(8)
        if v!=c: raise SaveError(f'Expected cookie {c:#x}, got {v:#x} at bit {self.pos-8}')

def _parse_bytes(raw):
    path=""
    try:
        d=zlib.decompressobj(16+zlib.MAX_WBITS)
        b=d.decompress(raw,64*1024*1024)
        if not d.eof: raise SaveError('Truncated or oversized gzip save')
        if d.unused_data: raise SaveError('Unexpected trailing data after gzip')
    except zlib.error as e:
        raise SaveError(f'Invalid gzip save: {e}') from e
    if len(b)<20: raise SaveError('Save too short')
    nbits=struct.unpack_from('<I',b)[0]
    payload=b[4:]
    if (nbits+7)//8 > len(payload) or len(payload)-(nbits+7)//8>3:
        raise SaveError('Invalid bitstream length')
    r=Reader(payload,nbits)
    magic=r.string()
    if magic!='CRYLEVELSAVE': raise SaveError('Not a Far Cry save')
    version=r.sint()
    if version not in (23,24,36): raise SaveError(f'Unsupported save version {version}')
    level=r.string(); mission=r.string()
    hour,minute,second,day,month=[r.uint(8) for _ in range(5)]
    year=r.uint(16)
    name=r.string()
    entities=r.sint()
    r.cookie(0x22)
    preset=r.sint()
    if preset==-1:
        r.raw(CS_REVERB_BITS)
    r.cookie(0x12)
    count=r.sint()
    if not 0<=count<=1000: raise SaveError('Invalid cvar count')
    cvars={}
    for _ in range(count):
        k=r.string(); cvars[k]=r.string()
    allowed_deaths=None
    dynamic=[]
    if version==36:
        allowed_deaths=r.sint()
        r.cookie(0x3c)
        ndyn=r.sint()
        if not 0<=ndyn<=100000: raise SaveError('Invalid dynamic entity count')
        dynamic=[r.sint() for _ in range(ndyn)]
        r.cookie(61)
    return {
      'file':str(path),'version':version,'level':level,'mission':mission,
      'saved_at':f'{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}',
      'save_name':name,'entity_count':entities,'eax_preset':preset,'cvars':cvars,
      'allowed_deaths':allowed_deaths,'dynamic_entities':dynamic,
      'bit_length':nbits,'header_end_bit':r.pos
    },r

CS_REVERB_BITS=120  # Observed custom-reverb payload in retail 1.4 saves (SDK header differs)


def parse_save(path):
    h, r = _parse_bytes(Path(path).read_bytes())
    h["file"] = str(path)
    return h, r

from .base import GameAdapter

# ---------------------------------------------------------------- installation

APPID = 13520
ROOT = Path(__file__).resolve().parents[2]
BRIDGE_SOURCE = ROOT / "data" / "bridges" / "farcry_13520.lua"
PAK_NAME = "zz_legacyachievements.pak"
MARKER = b"-- LegacyAchievements bridge loader"
LOADER = b"\n" + MARKER + b'\nScript:ReloadScript("Scripts/legacyachievements.lua");\n'
OVERRIDES = (
    "scripts/default/gamerules.lua",
    "scripts/menuscreens/cutsceneplayer.lua",
    "scripts/default/hud/hud.lua",
)

LEVELS = ["training", "carrier", "fort", "pier", "research", "treehouse", "bunker", "steam",
          "regulator", "control", "rebellion", "archive", "cooler", "boat", "catacombs", "river",
          "swamp", "factory", "dam", "volcano"]
MISSIONS = {
    "reenlisted": "training",
    "offline-interaction": "pier",
    "mean-steam-machine": "steam",
    "differing-opinions": "rebellion",
    "operation-we-want-peace": "swamp",
}
ALL_SLUGS = (
    "wildlife-safari", "specops-training", "in-the-zoo", "hot-zone-date", "carver-style",
    "ninja-jack", "contained-evolution", "call-drops", "hurt-who-me", "of-ravens-and-crowes",
    "reenlisted", "offline-interaction", "mean-steam-machine", "differing-opinions",
    "operation-we-want-peace", "unleashed-fury", "uneven-terrain", "flight-simulation",
    "long-distance-correspondence", "oceanic-vista", "bonding-experiences",
)
LOG_LEVEL_RE = re.compile(r"^(?:[\x00-\x20]*)Level ([A-Za-z0-9_]+) loaded in [0-9]+(?:\.[0-9]+)? seconds\s*$")
LA_RE = re.compile(r"\[LA\] (unlock|level_complete|roadkill|vehicle_kill)(?: ([a-z0-9-]+))?\s*$")
MAX_SAVE_SIZE = 64 * 1024 * 1024


def child(parent, name):
    """Case-insensitive child lookup."""
    parent = Path(parent)
    direct = parent / name
    if direct.exists():
        return direct
    try:
        for p in parent.iterdir():
            if p.name.lower() == name.lower():
                return p
    except OSError:
        pass
    return direct


def descend(parent, *names):
    p = Path(parent)
    for n in names:
        p = child(p, n)
    return p


def steam_roots():
    roots = []
    if sys.platform == "win32":
        try:
            import winreg
            for hive, keyname, value_name in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"Software\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, keyname) as k:
                        value, _ = winreg.QueryValueEx(k, value_name)
                        if value:
                            roots.append(Path(str(value)))
                except OSError:
                    pass
        except ImportError:
            pass
        for env, default in (("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                             ("PROGRAMFILES", r"C:\Program Files")):
            roots.append(Path(os.environ.get(env, default)) / "Steam")
    else:
        home = Path.home()
        roots.extend([home / ".steam" / "steam", home / ".local" / "share" / "Steam",
                      home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam"])
    return roots


def discover_game_dirs(roots=None):
    roots = list(steam_roots() if roots is None else roots)
    libraries = list(roots)
    for root in roots:
        try:
            text = (Path(root) / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', text):
            libraries.append(Path(m.group(1).replace("\\\\", "\\")))
    out, seen = [], set()
    for lib in libraries:
        lib = Path(lib)
        manifest = lib / "steamapps" / "appmanifest_13520.acf"
        try:
            text = manifest.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        m = re.search(r'"installdir"\s+"([^"]+)"', text, re.IGNORECASE)
        if not m:
            continue
        name = m.group(1)
        if name in (".", "..") or "/" in name or "\\" in name:
            continue
        game = lib / "steamapps" / "common" / name
        key = str(game).lower()
        if key not in seen and child(game, "FCData").is_dir():
            seen.add(key)
            out.append(game)
    return out


def _zip_write(z, name, data):
    info = zipfile.ZipInfo(name, date_time=(2004, 3, 23, 0, 0, 0))
    info.compress_type = zipfile.ZIP_STORED
    info.create_system = 0
    info.external_attr = 0x10 if name.endswith("/") else 0x20
    z.writestr(info, data)


def build_bridge(game_dir, bridge_source=None):
    """Build an override archive from the user's own scripts, preserving their version."""
    fc = child(Path(game_dir), "FCData")
    scripts = child(fc, "Scripts.pak")
    if not scripts.is_file():
        raise FileNotFoundError(str(scripts))
    bridge = Path(bridge_source or BRIDGE_SOURCE).read_bytes()
    selected = {}
    paks = sorted((p for p in fc.iterdir() if p.is_file() and p.suffix.lower() == ".pak"
                   and p.name.lower() != PAK_NAME), key=lambda p: p.name.lower())
    # Scripts.pak is the base; later archives override earlier ones.
    ordered = [scripts] + [p for p in paks if p.name.lower() > scripts.name.lower()
                           and p.name.lower() < PAK_NAME]
    for pak in ordered:
        try:
            with zipfile.ZipFile(pak) as z:
                for info in z.infolist():
                    key = info.filename.replace("\\", "/").lower()
                    if key in OVERRIDES:
                        selected[key] = (info.filename.replace("\\", "/"), z.read(info))
        except (OSError, zipfile.BadZipFile):
            if pak == scripts:
                raise
    if OVERRIDES[0] not in selected:
        raise ValueError("Scripts.pak does not contain the single-player GameRules.lua")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as z:
        dirs = set()
        entries = [("Scripts/legacyachievements.lua", bridge)]
        for key in OVERRIDES:
            if key in selected:
                name, data = selected[key]
                if MARKER in data:
                    raise ValueError(f"Unexpected existing bridge loader in {name}")
                # Lua 4 scripts must remain source text to append a loader.
                if data.startswith(b"\x1b"):
                    raise ValueError(f"Cannot extend compiled script {name}")
                entries.append((name, data + LOADER))
        for name, _ in entries:
            parts = name.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                d = "/".join(parts[:i]) + "/"
                if d.lower() not in dirs:
                    dirs.add(d.lower())
                    _zip_write(z, d, b"")
        for name, data in entries:
            _zip_write(z, name, data)
    return buf.getvalue()


def install_bridge(game_dir):
    game_dir = Path(game_dir)
    fc = child(game_dir, "FCData")
    target = child(fc, PAK_NAME)
    data = build_bridge(game_dir)
    if target.exists():
        old = target.read_bytes()
        if old == data:
            return False
        try:
            with zipfile.ZipFile(io.BytesIO(old)) as z:
                owned = "Scripts/legacyachievements.lua" in z.namelist()
        except zipfile.BadZipFile:
            owned = False
        if not owned:
            raise FileExistsError(f"Refusing to overwrite unrelated archive {target}")
    tmp = target.with_name(target.name + ".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, target)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return True


# ---------------------------------------------------------------- saves and logs

def from_level(level, mission=None):
    level = (level or "").lower()
    if level not in LEVELS:
        return []
    if mission is not None and mission.lower() != level:
        return []
    idx = LEVELS.index(level)
    return [slug for slug, done in MISSIONS.items() if idx > LEVELS.index(done)]


def _entity_present(r, start, name):
    pattern = format(76, "08b") + encode(name) + format(77, "08b")
    return r.bits.find(pattern, start) >= 0


def parse_save_bytes(data):
    if len(data) > MAX_SAVE_SIZE:
        raise SaveError("Save too large")
    h, r = _parse_bytes(data)
    unlocked = from_level(h["level"], h["mission"])
    krieger = None
    if h["level"].lower() == "volcano" and h["mission"].lower() == "volcano":
        start = h["header_end_bit"]
        krieger = _entity_present(r, start, "KRIEGER") or _entity_present(r, start, "Krieger")
        # Dead NPCs are omitted from saves. Require other story entities so an
        # incomplete or unexpected payload cannot be mistaken for Krieger's death.
        complete = (_entity_present(r, start, "Valerie") and _entity_present(r, start, "Doyle"))
        if not krieger and complete and h["entity_count"] > 0:
            unlocked.append("contained-evolution")
    h["krieger_present"] = krieger
    h["unlocked"] = unlocked
    h["type"] = "save"
    return h


def parse_log_line(line):
    line = line.rstrip("\r\n")
    m = LA_RE.search(line)
    if m:
        kind, arg = m.group(1), m.group(2)
        if kind == "unlock" and arg in ALL_SLUGS:
            return ("unlock", arg)
        if kind == "level_complete" and arg in LEVELS:
            return ("complete", arg)
        if kind == "roadkill" and arg is None:
            return ("roadkill", None)
        if kind == "vehicle_kill" and arg in ("land", "maritime", "aerial"):
            return ("vehicle", arg)
        return None
    m = LOG_LEVEL_RE.match(line)
    if m and m.group(1).lower() in LEVELS:
        return ("level", m.group(1).lower())
    return None


def default_state_path():
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser() / "farcry_13520_state.json"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "farcry_13520_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "farcry_13520_state.json"


def _load_catalog():
    try:
        data = json.loads((ROOT / "data" / "13520.json").read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


def trigger_rule(slug):
    if slug not in ALL_SLUGS:
        raise KeyError(slug)
    rule = {"type": "farcry_2004", "log": {"file": "log.txt", "event": "[LA] unlock " + slug}}
    if slug in MISSIONS:
        rule["save"] = {"after_level": MISSIONS[slug]}
        rule["vanilla_log"] = {"after_level": MISSIONS[slug]}
    elif slug == "contained-evolution":
        rule["save"] = {"level": "volcano", "absent_entity": "KRIEGER"}
    elif slug == "uneven-terrain":
        rule["log"] = {"file": "log.txt", "event": "[LA] roadkill", "count": 5}
    elif slug == "oceanic-vista":
        rule["log"] = {"file": "log.txt", "event": "[LA] vehicle_kill",
                       "required": ["land", "maritime", "aerial"]}
    elif slug == "carver-style":
        rule["difficulty"] = {"cvar": "game_DifficultyLevel", "min": 3}
    return rule


class FarCryAdapter(GameAdapter):
    appid = APPID
    title = "Far Cry"
    short_name = "Far Cry"
    process_names = ("FarCry.exe",)
    default_test_slug = "reenlisted"
    detection_status = "verified"

    def __init__(self, state_path=None, game_dirs=None, auto_install=True):
        self.catalog = _load_catalog()
        self.state_path = Path(state_path) if state_path is not None else default_state_path()
        self._fixed_dirs = [Path(p) for p in game_dirs] if game_dirs is not None else None
        self.auto_install = auto_install
        self.progress = {"unlocked": [], "roadkills": 0, "vehicles": [], "logs": {}}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.progress["unlocked"] = [s for s in ALL_SLUGS if s in data.get("unlocked", [])]
                rk = data.get("roadkills", 0)
                self.progress["roadkills"] = rk if isinstance(rk, int) and rk >= 0 else 0
                self.progress["vehicles"] = [v for v in data.get("vehicles", [])
                                             if v in ("land", "maritime", "aerial")]
                if isinstance(data.get("logs"), dict):
                    self.progress["logs"] = data["logs"]
        except (OSError, ValueError, TypeError):
            pass
        self._stored = json.dumps(self.progress, sort_keys=True)
        self._announced = set()
        self._lock = threading.RLock()
        self._dirs_cache = None
        self._dirs_time = -100.0
        self._install_checks = {}
        self._extra_dirs = []
        self._snapshots = {}

    def game_dirs(self):
        now = time.monotonic()
        if self._dirs_cache is None or now - self._dirs_time > 5:
            dirs = list(self._fixed_dirs) if self._fixed_dirs is not None else discover_game_dirs()
            self._dirs_cache = dirs
            self._dirs_time = now
        out = list(self._dirs_cache)
        for raw in self._extra_dirs:
            p = Path(os.path.expandvars(str(raw)))
            candidates = [p]
            if p.name.lower() == "fcdata":
                candidates.append(p.parent)
            # Profiles/player/<profile>/savegames
            if p.name.lower() == "savegames" and len(p.parents) >= 4:
                candidates.append(p.parents[3])
            for c in candidates:
                if child(c, "FCData").is_dir() and str(c).lower() not in {str(x).lower() for x in out}:
                    out.append(c)
        return out

    def _ensure_bridges(self):
        if not self.auto_install:
            return
        now = time.monotonic()
        for game in self.game_dirs():
            key = str(game)
            last = self._install_checks.get(key)
            fc = child(game, "FCData")
            try:
                sig_parts = []
                for p in sorted(fc.iterdir()):
                    if p.is_file() and p.suffix.lower() == ".pak":
                        st = p.stat()
                        sig_parts.append((p.name.lower(), st.st_size, st.st_mtime_ns))
                sig = tuple(sig_parts)
            except OSError:
                continue
            if last and last[0] == sig and (last[2] or now - last[1] < 30):
                continue
            ok = False
            try:
                install_bridge(game)
                ok = True
            except (OSError, ValueError, zipfile.BadZipFile) as exc:
                logging.getLogger(__name__).warning("Far Cry bridge installation failed: %s", exc)
            try:
                sig_parts = []
                for p in sorted(fc.iterdir()):
                    if p.is_file() and p.suffix.lower() == ".pak":
                        st = p.stat()
                        sig_parts.append((p.name.lower(), st.st_size, st.st_mtime_ns))
                sig = tuple(sig_parts)
            except OSError:
                pass
            self._install_checks[key] = (sig, now, ok)

    def save_dirs(self, extra_dirs=None):
        if extra_dirs:
            self._extra_dirs = list(extra_dirs)
        out = super().save_dirs([os.path.expandvars(str(p)) for p in (extra_dirs or [])])
        for game in self.game_dirs():
            players = descend(game, "Profiles", "player")
            bases = [players]
            local = os.environ.get("LOCALAPPDATA", "").strip()
            if local and sys.platform == "win32" and game.drive:
                bases.append(Path(local) / "VirtualStore" / Path(*game.parts[1:]) / "Profiles" / "player")
            for base in bases:
                try:
                    for profile in base.iterdir():
                        if profile.is_dir():
                            out.append(child(profile, "savegames"))
                except OSError:
                    continue
        unique, seen = [], set()
        for p in out:
            k = str(p).lower()
            if k not in seen:
                seen.add(k)
                unique.append(p)
        return unique

    def list_save_files(self, extra_dirs=None):
        found, seen = [], set()

        def add(p):
            try:
                if p.suffix.lower() != ".sav" or not p.is_file():
                    return
                st = p.stat()
                key = str(p).lower()
                if 0 < st.st_size <= MAX_SAVE_SIZE and key not in seen:
                    seen.add(key)
                    found.append((st.st_mtime, str(p), p))
            except OSError:
                pass

        for d in self.save_dirs(extra_dirs):
            try:
                if d.is_file():
                    add(d)
                elif d.is_dir():
                    # Never recurse through an entire game installation.
                    if child(d, "FCData").is_dir():
                        continue
                    for p in d.iterdir():
                        add(p)
            except OSError:
                continue
        found.sort(key=lambda x: x[:2])
        return [p for _, _, p in found]

    def file_snapshot(self, path):
        path = Path(path)
        try:
            before = path.stat()
            sig = (before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_ino)
            if before.st_size > MAX_SAVE_SIZE:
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
            if len(self._snapshots) >= 512:
                self._snapshots.pop(next(iter(self._snapshots)))
            self._snapshots[key] = (sig, snap)
            return snap
        except OSError:
            return None

    def parse_save(self, data):
        try:
            return parse_save_bytes(bytes(data))
        except (ValueError, struct.error, IndexError, TypeError, OverflowError, KeyError, EOFError, zlib.error):
            return None

    def _add(self, slugs):
        selected = set(self.progress["unlocked"]) | {s for s in slugs if s in ALL_SLUGS}
        self.progress["unlocked"] = [s for s in ALL_SLUGS if s in selected]

    def _store(self):
        current = json.dumps(self.progress, sort_keys=True)
        if current == self._stored:
            return
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(current, encoding="utf-8")
            os.replace(tmp, self.state_path)
            self._stored = current
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass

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
        if not parsed:
            return []
        with self._lock:
            self._add(parsed.get("unlocked") or [])
            return self._pending("save")

    def process_log_line(self, line):
        ev = parse_log_line(line)
        if not ev:
            return
        kind, arg = ev
        if kind == "unlock":
            self._add([arg])
        elif kind == "level":
            self._add(from_level(arg))
        elif kind == "complete":
            self._add([s for s, lv in MISSIONS.items() if lv == arg])
            if arg == "volcano":
                self._add(["unleashed-fury"])
        elif kind == "roadkill":
            self.progress["roadkills"] += 1
            if self.progress["roadkills"] >= 5:
                self._add(["uneven-terrain"])
        elif kind == "vehicle":
            if arg not in self.progress["vehicles"]:
                self.progress["vehicles"].append(arg)
            if set(self.progress["vehicles"]) >= {"land", "maritime", "aerial"}:
                self._add(["oceanic-vista"])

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
                    if not isinstance(offset, int) or offset < 0:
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

    def poll_telemetry(self):
        with self._lock:
            self._ensure_bridges()
            for game in self.game_dirs():
                self.tail_log(child(game, "log.txt"))
            return self._pending("live log")

    def close(self):
        with self._lock:
            self._store()
            self._snapshots.clear()

    def format_save(self, parsed):
        return f"[Far Cry: {parsed.get('level', '?')}; {len(parsed.get('unlocked') or [])} achievements]"


FarCryAdapter.catalog = _load_catalog()
