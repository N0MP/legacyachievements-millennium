"""Assassin's Creed II (Steam 33230): live achievement bridge and read-only campaign saves."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .base import GameAdapter, find_steam_userdata_dirs

LOG = logging.getLogger(__name__)
APPID = 33230
ROOT = Path(__file__).resolve().parents[2]
TIMESTAMP = 0x5925BA62
IMAGE_SIZE = 0x02190000
BRIDGE_MARKER = b"LegacyAchievements:ac2_winmm_bridge:v1"
INSTALL_MARKER = ".legacyachievements-ac2-winmm.json"
MAX_SAVE_SIZE = 32 * 1024 * 1024
COMPOSITE_TAGS = {bytes.fromhex(x) for x in ("1D0A0B", "9D0A0B", "1D0B0B")}


class SaveError(ValueError):
    pass


def u32(b: bytes, o: int = 0) -> int:
    if o < 0 or o + 4 > len(b):
        raise SaveError(f"truncated uint32 at {o:#x}")
    return struct.unpack_from("<I", b, o)[0]


def decode(tag: str, p: bytes) -> Any:
    if tag in ("07000B", "06000B", "11000B") and len(p) == 4:
        return u32(p)
    if tag == "00000B" and len(p) == 1:
        return bool(p[0])
    if tag == "0A000B" and len(p) == 4:
        return round(struct.unpack("<f", p)[0], 6)
    if tag == "1A000B" and len(p) >= 4:
        n = u32(p)
        if 4 + n <= len(p):
            return p[4:4 + n].decode("utf-8", "replace")
    return p.hex().upper()


def container(b: bytes, start: int, limit: int, depth: int = 0):
    if depth > 64:
        raise SaveError("nesting too deep")
    if start + 12 > limit:
        raise SaveError("truncated container")
    cid = b[start:start + 4].hex().upper()
    size, inner = struct.unpack_from("<II", b, start + 4)
    end = start + 8 + size
    if size != inner + 8 or end > limit:
        raise SaveError("bad container bounds")
    children_end = start + 12 + inner
    if b[children_end:end] != bytes(4):
        raise SaveError("bad container terminator")
    node = {"kind": "container", "id": cid, "children": []}
    pos = start + 12
    while pos < children_end:
        if pos + 4 > children_end:
            raise SaveError("truncated record")
        n = u32(b, pos)
        rend = pos + 4 + n
        if n < 13 or rend > children_end:
            raise SaveError("bad record bounds")
        rid = b[pos + 4:pos + 8].hex().upper()
        tagb = b[pos + 14:pos + 17]
        tag = tagb.hex().upper()
        if tagb[2] != 0x0B:
            raise SaveError(f"bad tag {tag}")
        p = b[pos + 17:rend]
        rec = {"kind": "record", "id": rid}
        count = u32(p, 1) if len(p) >= 5 else None
        nested = None
        if (tagb in COMPOSITE_TAGS and n > 18) or (tag in ("13000B", "16000B") and n > 13):
            nested = parse_children(b, pos + (22 if tagb in COMPOSITE_TAGS else 17), rend, depth + 1)
        if nested is not None:
            rec.update(kind="composite", children=nested)
        elif count and n == 18 + 4 * count and p[0] in (0, 1):
            rec.update(kind="array", values=[u32(p, 5 + 4 * i) for i in range(count)])
        else:
            rec["value"] = decode(tag, p)
        node["children"].append(rec)
        pos = rend
    return node, end


def parse_children(b: bytes, pos: int, end: int, depth: int):
    out = []
    try:
        while pos < end:
            if b[pos] == 0:
                pos += 1
                continue
            c, pos = container(b, pos, end, depth)
            out.append(c)
        return out
    except SaveError:
        return None


def parse_bytes(b: bytes) -> dict:
    if len(b) < 0x240 + 16:
        raise SaveError("file too short")
    if len(b) > MAX_SAVE_SIZE:
        raise SaveError("file too large")
    if u32(b, 0) != 548:
        raise SaveError("not an AC2 PC save header")
    ident = b[40:52].decode("utf-16le", "replace")
    if not ident.startswith("ACII "):
        raise SaveError("unexpected save identifier")
    if b[0x228:0x231] != bytes.fromhex("11000000ACDBFE0001"):
        raise SaveError("unexpected body record")
    root, end = container(b, 0x240, len(b))
    if root["id"] != "523BBEBD":
        raise SaveError("unexpected root container")
    if end != len(b):
        raise SaveError("trailing bytes")
    return {"identifier": ident, "root": root}


def walk(node: dict):
    yield node
    for c in node.get("children", []):
        yield from walk(c)


def is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def default_progress() -> dict:
    return {
        "missions": [],
        "items": [],
        "glyphs_found": [],
        "glyphs_solved": [],
        "glyph_found_count": 0,
        "glyph_solved_count": 0,
        "tasks": {},
        "events": [],
        "stronghold": 0,
        "villa": [],
    }


def extract_progress(d: dict) -> dict | None:
    nodes = list(walk(d["root"]))

    def first(cid):
        for n in nodes:
            if n["id"] == cid and n["kind"] != "container":
                return n.get("values", n.get("value"))
        return None

    def first_container(cid):
        return next((n for n in nodes if n["kind"] == "container" and n["id"] == cid), None)

    if first("6750BD78") == "Options":
        return None
    p = default_progress()
    missions = set()
    for n in nodes:
        if n["kind"] == "container" and n["id"] == "13B2D75E":
            vals = {c["id"]: c.get("value") for c in n["children"]}
            mid = vals.get("A0CBDA5F")
            if isinstance(mid, str) and vals.get("4CB5E544") == 100:
                missions.add(int.from_bytes(bytes.fromhex(mid), "little"))
    p["missions"] = sorted(missions)

    reg = first("3BF0D7EA")
    if isinstance(reg, list):
        p["items"] = sorted(set(v for v in reg if is_int(v)))

    ac = first_container("96CE1357")
    if ac:
        for c in ac["children"]:
            for e in c.get("children", []):
                v = {x["id"]: x.get("value") for x in e.get("children", [])}
                oid = v.get("416F6A5B")
                if is_int(oid):
                    count = v.get("E3A9BFCE")
                    p["tasks"][str(oid)] = {
                        "completed": v.get("CDDE09B8") is True,
                        "count": count if is_int(count) and count >= 0 else 0,
                    }

    adb = first_container("A1DFDF1C")
    if adb:
        idx = 0
        for n in walk(adb):
            if n["kind"] == "container" and n["id"] == "621C6A63":
                v = {c["id"]: c.get("value") for c in n["children"] if c["kind"] == "record"}
                solved = v.get("3AE0FFDA") is True
                ent = v.get("1F5F60AF")
                found = ent not in (None, "00000000")
                key = str(ent) if found else f"index:{idx}"
                if solved or found:
                    p["glyphs_found"].append(key)
                if solved:
                    p["glyphs_solved"].append(key)
                idx += 1
    p["glyphs_found"] = sorted(set(p["glyphs_found"]))
    p["glyphs_solved"] = sorted(set(p["glyphs_solved"]))
    p["glyph_found_count"] = len(p["glyphs_found"])
    p["glyph_solved_count"] = len(p["glyphs_solved"])

    stronghold = first("28539421")
    if isinstance(stronghold, (int, float)) and not isinstance(stronghold, bool):
        p["stronghold"] = stronghold

    villa = first_container("85ABA99F")
    if villa:
        for c in villa["children"]:
            if c["id"] == "B2D6E808" and c["kind"] == "record":
                v = c.get("value")
                if isinstance(v, str):
                    raw = bytes.fromhex(v)
                    if len(raw) >= 5:
                        n = int.from_bytes(raw[1:5], "little")
                        if len(raw) >= 5 + n:
                            p["villa"] = list(raw[5:5 + n])
    return p


def merge_progress(dst: dict, src: dict) -> None:
    """Union sets and keep maximum counters; never replace newer progress with older data."""
    for k in ("missions", "items", "glyphs_found", "glyphs_solved", "events"):
        values = src.get(k, [])
        if isinstance(values, list):
            merged = set(dst[k])
            for v in values:
                if k.startswith("glyphs"):
                    if isinstance(v, str):
                        merged.add(v)
                elif is_int(v):
                    merged.add(v)
            dst[k] = sorted(merged)
    for k in ("glyph_found_count", "glyph_solved_count", "stronghold"):
        v = src.get(k, 0)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > dst[k]:
            dst[k] = v
    tasks = src.get("tasks", {})
    if isinstance(tasks, dict):
        for key, t in tasks.items():
            if not isinstance(t, dict):
                continue
            old = dst["tasks"].setdefault(str(key), {"completed": False, "count": 0})
            old["completed"] = bool(old.get("completed")) or t.get("completed") is True
            count = t.get("count", 0)
            if is_int(count):
                old["count"] = max(old.get("count", 0), count)
    villa = src.get("villa", [])
    if isinstance(villa, list) and villa and all(is_int(v) for v in villa):
        if not dst["villa"]:
            dst["villa"] = list(villa)
        elif len(dst["villa"]) == len(villa):
            dst["villa"] = [max(a, b) for a, b in zip(dst["villa"], villa)]


def satisfied(trigger: dict, p: dict) -> bool:
    live = trigger.get("live") or {}
    events = set(p["events"])
    if any(e in events for e in live.get("aae_any", [])):
        return True
    all_events = live.get("aae_all") or []
    if all_events and all(e in events for e in all_events):
        return True
    r = trigger.get("save_rule")
    if not r:
        return False
    t = r["type"]
    if t == "missions":
        done = set(p["missions"])
        vals = [int(x["id"], 16) in done for x in r["missions"]]
        return bool(vals) and (all(vals) if r["mode"] == "all" else any(vals))
    if t == "registry":
        items = set(p["items"])
        return sum(int(x["id"], 16) in items for x in r["items"]) >= r["minimum"]
    if t == "scalar":
        v = p["stronghold"]
        return v > r["value"] if r["operator"] == ">" else v >= r["value"]
    if t == "accomplishments":
        vals = []
        for task in r["tasks"]:
            e = p["tasks"].get(str(int(task["id"], 16)))
            ok = e is not None
            if ok and task.get("completed"):
                ok = e.get("completed") is True
            if ok and "minimum" in task:
                ok = is_int(e.get("count")) and e["count"] >= task["minimum"]
            vals.append(ok)
        return bool(vals) and (all(vals) if r["mode"] == "all" else any(vals))
    if t == "glyphs":
        key = "glyph_found_count" if r["mode"] == "found_or_solved" else "glyph_solved_count"
        return p[key] >= r["minimum"]
    if t == "villa_buildings":
        levels, base = p["villa"], r["baseline"]
        return len(levels) == len(base) and sum(v > b for v, b in zip(levels, base)) >= r["minimum"]
    raise ValueError(f"unknown AC2 rule type: {t}")


def telemetry_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements"


def data_dir() -> Path:
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser()
    return telemetry_dir()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def write_json(path: Path, value: Any) -> None:
    atomic_write(path, (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def read_json(path: Path | None) -> dict:
    if path is None:
        return {}
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def supported_exe(data: bytes) -> bool:
    try:
        if data[:2] != b"MZ":
            return False
        off = struct.unpack_from("<I", data, 0x3C)[0]
        if data[off:off + 4] != b"PE\0\0":
            return False
        machine = struct.unpack_from("<H", data, off + 4)[0]
        timestamp = struct.unpack_from("<I", data, off + 8)[0]
        magic = struct.unpack_from("<H", data, off + 24)[0]
        base = struct.unpack_from("<I", data, off + 24 + 28)[0]
        size = struct.unpack_from("<I", data, off + 24 + 56)[0]
        return (machine, timestamp, magic, base, size) == (0x14C, TIMESTAMP, 0x10B, 0x400000, IMAGE_SIZE)
    except (struct.error, TypeError):
        return False


def discover_game_dirs() -> list[Path]:
    from .farcry_13520 import steam_roots
    roots = list(steam_roots())
    libraries = list(roots)
    for root in roots:
        try:
            text = (Path(root) / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', text):
            libraries.append(Path(m.group(1).replace("\\\\", "\\")))
    out: dict[str, Path] = {}
    for lib in libraries:
        lib = Path(lib)
        names = ["Assassin's Creed 2", "Assassin's Creed II"]
        try:
            text = (lib / "steamapps" / "appmanifest_33230.acf").read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'"installdir"\s+"([^"]+)"', text, re.IGNORECASE)
            if m:
                names.insert(0, m.group(1))
        except OSError:
            pass
        for name in names:
            if name in (".", "..") or "/" in name or "\\" in name:
                continue
            game = lib / "steamapps" / "common" / name
            if (game / "AssassinsCreedIIGame.exe").is_file():
                out.setdefault(str(game).lower(), game)
    return list(out.values())


def install_bridge(game_dir: Path | str, source: Path | str | None = None, running: bool = False) -> str:
    """Install the proxy without overwriting another mod's winmm.dll."""
    game = Path(game_dir)
    exe = game / "AssassinsCreedIIGame.exe"
    src = Path(source) if source is not None else ROOT / "extras" / "ac2_winmm_bridge.dll"
    target = game / "winmm.dll"
    marker = game / INSTALL_MARKER
    if not exe.is_file() or not src.is_file():
        return "missing"
    try:
        with exe.open("rb") as f:
            header = f.read(8192)
        if not supported_exe(header):
            return "unsupported"
        new = src.read_bytes()
        if BRIDGE_MARKER not in new:
            return "invalid_bridge"
        new_hash = sha256(new)
        if target.is_symlink() or marker.is_symlink():
            return "conflict"
        info = read_json(marker)
        owned = set()
        if info.get("owner") == "LegacyAchievements" and info.get("appid") == APPID:
            owned = {h for h in (info.get("sha256"), info.get("previous_sha256")) if isinstance(h, str)}

        def record(previous: str | None = None) -> None:
            d = {"owner": "LegacyAchievements", "appid": APPID, "sha256": new_hash}
            if previous:
                d["previous_sha256"] = previous
            write_json(marker, d)

        if target.exists():
            if not target.is_file():
                return "conflict"
            old = target.read_bytes()
            old_hash = sha256(old)
            if old_hash not in owned or BRIDGE_MARKER not in old:
                return "conflict"
            if old_hash == new_hash:
                if info.get("sha256") != new_hash or info.get("previous_sha256"):
                    record()
                return "current"
            if running:
                return "deferred"
            backup = game / "winmm.dll.legacyachievements.bak"
            if backup.is_symlink():
                return "conflict"
            atomic_write(backup, old)
            record(previous=old_hash)
            if sha256(target.read_bytes()) != old_hash:
                return "conflict"
            try:
                atomic_write(target, new)
            except OSError:
                write_json(marker, {"owner": "LegacyAchievements", "appid": APPID, "sha256": old_hash})
                raise
            record()
            return "updated"

        record()
        fd, tmp = tempfile.mkstemp(dir=str(game), prefix=".legacyachievements-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(new)
            try:
                if os.name == "nt":
                    os.rename(tmp, target)  # Windows rename fails if the target exists.
                else:
                    os.link(tmp, target)
            except FileExistsError:
                return "conflict"
        finally:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
        return "installed"
    except OSError as exc:
        LOG.warning("Assassin's Creed II bridge installation skipped: %s", exc)
        return "error"


def _processes() -> list[int]:
    if sys.platform != "win32":
        return []
    from . import _running_process_ids
    return _running_process_ids("AssassinsCreedIIGame.exe")


def _children(path: Path) -> list[Path]:
    try:
        return sorted(p for p in Path(path).iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return []


def discover_save_dirs() -> list[Path]:
    launchers: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            views = [0, getattr(winreg, "KEY_WOW64_32KEY", 0), getattr(winreg, "KEY_WOW64_64KEY", 0)]
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                for sub in (r"SOFTWARE\Ubisoft\Launcher", r"SOFTWARE\WOW6432Node\Ubisoft\Launcher"):
                    for view in views:
                        try:
                            with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | view) as k:
                                value, _ = winreg.QueryValueEx(k, "InstallDir")
                                if isinstance(value, str) and value.strip():
                                    launchers.append(Path(os.path.expandvars(value.strip())))
                        except OSError:
                            pass
        except ImportError:
            pass
    program_dirs = []
    for key in ("ProgramFiles(x86)", "PROGRAMFILES(X86)", "ProgramFiles", "PROGRAMFILES", "ProgramW6432"):
        if os.environ.get(key):
            program_dirs.append(Path(os.environ[key]))
    if sys.platform == "win32":
        drive = os.environ.get("SystemDrive", "C:")
        program_dirs.extend([Path(drive + "/Program Files (x86)"), Path(drive + "/Program Files")])
    else:
        from .farcry_13520 import steam_roots
        for steam in steam_roots():
            drive = Path(steam) / "steamapps" / "compatdata" / str(APPID) / "pfx" / "drive_c"
            for pf in ("Program Files (x86)", "Program Files"):
                program_dirs.append(drive / pf)
            launchers.append(drive / "users" / "steamuser" / "AppData" / "Local" / "Ubisoft Game Launcher")
    for pf in program_dirs:
        launchers.append(pf / "Ubisoft" / "Ubisoft Game Launcher")

    roots = [p / "savegames" for p in launchers]
    out: list[Path] = []
    for key in ("LOCALAPPDATA", "APPDATA"):
        if os.environ.get(key):
            base = Path(os.environ[key]) / "Ubisoft Game Launcher"
            roots.append(base / "savegames")
            out.append(base / "savegame_storage")
    for root in roots:
        for account in _children(root):
            out.append(account / "4")
    from .farcry_13520 import steam_roots
    out.extend(find_steam_userdata_dirs(APPID, [Path(p) for p in steam_roots()]))
    unique: dict[str, Path] = {}
    for p in out:
        unique.setdefault(str(p).lower(), p)
    return list(unique.values())


class AC2Adapter(GameAdapter):
    appid = APPID
    title = "Assassin's Creed II"
    short_name = "Assassin's Creed II"
    process_names = ("assassinscreediigame.exe",)
    default_test_slug = "01_the_birth_of_an_assassin"
    detection_status = "verified"

    def __init__(
        self,
        state_path: Path | str | None = None,
        telemetry_path: Path | str | None = None,
        save_dirs: list | None = None,
        *,
        game_dirs: list | None = None,
        auto_install: bool | None = None,
        process_finder: Any = None,
        clock: Any = time.monotonic,
    ):
        d = read_json(ROOT / "data" / "33230.json")
        self.catalog = {a["slug"]: a for a in d.get("achievements", [])}
        self._lock = threading.RLock()
        self._clock = clock
        self._processes = process_finder or _processes
        self._fixed_dirs = [Path(p) for p in save_dirs] if save_dirs is not None else None
        self._game_dirs = [Path(p) for p in game_dirs] if game_dirs is not None else None
        self._auto_install = (sys.platform == "win32" or game_dirs is not None) if auto_install is None else auto_install
        self.state_path = Path(state_path) if state_path is not None else data_dir() / "ac2_33230_state.json"
        self.telemetry_path = Path(telemetry_path) if telemetry_path is not None else telemetry_dir() / "ac2_33230_events.jsonl"
        self._last_install = -100.0
        self._last_save_scan = -100.0
        self._last_discovery = -100.0
        self._discovered: list[Path] = []
        self._install_status: dict[str, str] = {}
        self._save_cache: dict[str, tuple] = {}
        self._announced: set[str] = set()
        self._reasons: dict[str, str] = {}

        st = read_json(self.state_path)
        unlocked = st.get("unlocked", [])
        self._unlocked: set[str] = {s for s in unlocked if isinstance(s, str) and s in self.catalog} if isinstance(unlocked, list) else set()
        self._progress = default_progress()
        if isinstance(st.get("progress"), dict):
            try:
                merge_progress(self._progress, st["progress"])
            except (TypeError, ValueError, AttributeError):
                self._progress = default_progress()
        self._offset = st.get("telemetry_offset", 0)
        if not is_int(self._offset) or self._offset < 0:
            self._offset = 0
        self._prefix = st.get("telemetry_prefix", "") if isinstance(st.get("telemetry_prefix", ""), str) else ""
        combat = st.get("combat")
        self._combat = combat if isinstance(combat, dict) else {}
        self._dirty = False

    @property
    def progress(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._progress)

    @property
    def unlocked(self) -> set[str]:
        with self._lock:
            return set(self._unlocked)

    def _store(self) -> None:
        if not self._dirty:
            return
        try:
            write_json(self.state_path, {
                "appid": APPID,
                "unlocked": sorted(self._unlocked),
                "progress": self._progress,
                "telemetry_offset": self._offset,
                "telemetry_prefix": self._prefix,
                "combat": self._combat,
            })
            self._dirty = False
        except OSError as exc:
            LOG.warning("Could not save Assassin's Creed II tracking state: %s", exc)

    def _add(self, slug: str, reason: str) -> None:
        if slug in self.catalog and slug not in self._unlocked:
            self._unlocked.add(slug)
            self._reasons[slug] = reason
            self._dirty = True

    def _evaluate(self, reason: str) -> None:
        for slug, a in self.catalog.items():
            if slug not in self._unlocked and satisfied(a["trigger_rule"], self._progress):
                self._add(slug, reason)

    def save_dirs(self, extra_dirs: list | None = None) -> list[Path]:
        if self._fixed_dirs is not None:
            out = list(self._fixed_dirs)
        else:
            now = self._clock()
            if now - self._last_discovery >= 5.0:
                self._last_discovery = now
                self._discovered = discover_save_dirs()
            out = list(self._discovered)
        for p in extra_dirs or []:
            out.append(Path(os.path.expandvars(str(p))))
        unique: dict[str, Path] = {}
        for p in out:
            unique.setdefault(str(p).lower(), p)
        return list(unique.values())

    def list_save_files(self, extra_dirs: list | None = None) -> list[Path]:
        found: dict[str, Path] = {}

        def scan(d: Path, depth: int) -> None:
            try:
                if d.is_file():
                    entries = [d]
                else:
                    entries = list(d.iterdir())
            except OSError:
                return
            for p in entries:
                try:
                    if p.is_dir():
                        if depth > 0 and not p.is_symlink():
                            scan(p, depth - 1)
                    elif p.is_file():
                        # Identify saves by content: slot names and legacy storage names vary.
                        with p.open("rb") as f:
                            head = f.read(52)
                        if len(head) == 52 and head[:4] == struct.pack("<I", 548) and head[40:52].decode("utf-16le", "replace").startswith("ACII "):
                            found.setdefault(str(p).lower(), p)
                except OSError:
                    continue

        for d in self.save_dirs(extra_dirs):
            if d.name.lower() == "savegames":
                for account in _children(d):
                    scan(account / "4", 0)
            elif d.name.lower() == "ubisoft game launcher" and (d / "savegames").is_dir():
                for account in _children(d / "savegames"):
                    scan(account / "4", 0)
            else:
                scan(d, 2)

        def mtime(p: Path) -> float:
            try:
                return p.stat().st_mtime
            except OSError:
                return 0
        return sorted(found.values(), key=mtime)

    def parse_save(self, data: bytes) -> dict | None:
        try:
            progress = extract_progress(parse_bytes(bytes(data)))
        except (ValueError, TypeError, KeyError, IndexError, struct.error, RecursionError, OverflowError, AttributeError):
            return None
        if progress is None:
            return None
        unlocked = [s for s, a in self.catalog.items() if satisfied(a["trigger_rule"], progress)]
        return {"progress": progress, "unlocked": unlocked}

    def format_save(self, parsed: dict) -> str:
        return f"Assassin's Creed II save: {len(parsed.get('unlocked', []))} achievements"

    def evaluate_save_unlocks(self, parsed: dict) -> list[tuple[str, str]]:
        with self._lock:
            progress = parsed.get("progress")
            if not isinstance(progress, dict):
                return []
            before = copy.deepcopy(self._progress)
            merge_progress(self._progress, progress)
            if before != self._progress:
                self._dirty = True
            self._evaluate("Assassin's Creed II campaign save")
            self._store()
            return [(s, "Assassin's Creed II campaign save") for s in parsed.get("unlocked", []) if s in self.catalog]

    def parse_save_path(self, path: Path, data: bytes) -> dict | None:
        key = str(path)
        digest = sha256(data)
        cached = self._save_cache.get(key)
        if cached and cached[1] == digest:
            return cached[2]
        parsed = self.parse_save(data)
        if parsed is not None:
            try:
                st = Path(path).stat()
                sig = (st.st_mtime_ns, st.st_size, st.st_ctime_ns)
            except OSError:
                sig = None
            self._save_cache[key] = (sig, digest, parsed)
        return parsed

    def evaluate_save(self, path: Path, data: bytes) -> list[tuple[str, str]]:
        parsed = self.parse_save_path(path, data)
        return self.evaluate_save_unlocks(parsed) if parsed is not None else []

    def _scan_saves(self, force: bool = False) -> None:
        now = self._clock()
        if not force and now - self._last_save_scan < 5.0:
            return
        self._last_save_scan = now
        for path in self.list_save_files():
            try:
                st = path.stat()
                sig = (st.st_mtime_ns, st.st_size, st.st_ctime_ns)
                cached = self._save_cache.get(str(path))
                if cached and cached[0] == sig:
                    continue
                if st.st_size > MAX_SAVE_SIZE:
                    continue
                parsed = self.parse_save_path(path, path.read_bytes())
                if parsed is not None:
                    self.evaluate_save_unlocks(parsed)
            except OSError:
                continue

    def process_event(self, ev: Any) -> bool:
        with self._lock:
            if not isinstance(ev, dict) or ev.get("appid", APPID) != APPID:
                return False
            kind = ev.get("type")
            p = self._progress
            reason = "Assassin's Creed II live gameplay"
            if kind == "achievement":
                slug = ev.get("slug")
                if not isinstance(slug, str) or slug not in self.catalog:
                    return False
                self._add(slug, reason)
                return True
            if kind == "mission" or kind == "item":
                value = ev.get("id")
                if not is_int(value) or not 0 <= value <= 0xFFFFFFFF:
                    return False
                key = "missions" if kind == "mission" else "items"
                if value not in p[key]:
                    p[key] = sorted(p[key] + [value])
            elif kind == "glyph":
                index = ev.get("index")
                if not is_int(index) or not 0 <= index < 20 or ev.get("solved") is not True:
                    return False
                key = f"live:{index}"
                for name in ("glyphs_found", "glyphs_solved"):
                    if key not in p[name]:
                        p[name] = sorted(p[name] + [key])
                live_count = sum(1 for k in p["glyphs_solved"] if k.startswith("live:"))
                p["glyph_solved_count"] = max(p["glyph_solved_count"], live_count)
                p["glyph_found_count"] = max(p["glyph_found_count"], live_count)
            elif kind == "accomplishment":
                oid, count = ev.get("id"), ev.get("count", 0)
                if not is_int(oid) or not 0 <= oid <= 0xFFFFFFFF or ev.get("state") != 3:
                    return False
                if not is_int(count) or count < 0:
                    return False
                merge_progress(p, {"tasks": {str(oid): {"completed": True, "count": count}}})
            elif kind == "aae":
                e = ev.get("aae")
                if not is_int(e) or not 0 <= e <= 0x58:
                    return False
                if e in (0x03, 0x04, 0x31, 0x32):
                    pid = ev.get("pid", 0)
                    c = self._combat
                    if c.get("pid") != pid:
                        c = {"pid": pid, "conflict": False, "hit": False, "streak": 0}
                    if e == 0x03:
                        c.update(conflict=True, hit=False, streak=0)
                    elif e == 0x04:
                        c.update(conflict=False, hit=False, streak=0)
                    elif e == 0x32:
                        c.update(hit=True, streak=0)
                    elif c.get("conflict") and not c.get("hit"):
                        streak = c.get("streak", 0)
                        c["streak"] = (streak if is_int(streak) else 0) + 1
                        if c["streak"] >= 10:
                            for slug, a in self.catalog.items():
                                if a["trigger_rule"]["live"].get("no_hitter"):
                                    self._add(slug, reason)
                    self._combat = c
                elif e not in p["events"]:
                    p["events"] = sorted(p["events"] + [e])
            elif kind == "bridge":
                self._combat = {}
                self._dirty = True
                return True
            else:
                return False
            self._dirty = True
            self._evaluate(reason)
            return True

    def _tail(self) -> None:
        try:
            with self.telemetry_path.open("rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(0)
                prefix_len = min(self._offset, 64)
                prefix = sha256(f.read(prefix_len)) if prefix_len else ""
                if size < self._offset or (self._offset and self._prefix and prefix != self._prefix):
                    self._offset = 0
                    self._prefix = ""
                    self._dirty = True
                f.seek(self._offset)
                chunk = f.read(4 * 1024 * 1024)
                end = chunk.rfind(b"\n")
                if end < 0:
                    if len(chunk) == 4 * 1024 * 1024:
                        # Discard an oversized malformed line fragment.
                        self._offset += len(chunk)
                        f.seek(0)
                        self._prefix = sha256(f.read(min(self._offset, 64)))
                        self._dirty = True
                    return
                complete = chunk[:end + 1]
                for line in complete.splitlines():
                    try:
                        ev = json.loads(line.decode("utf-8"))
                    except (ValueError, UnicodeError):
                        continue
                    self.process_event(ev)
                self._offset += len(complete)
                f.seek(0)
                self._prefix = sha256(f.read(min(self._offset, 64)))
                self._dirty = True
        except OSError:
            return

    def _ensure_bridges(self) -> None:
        if not self._auto_install:
            return
        now = self._clock()
        if now - self._last_install < 60.0:
            return
        self._last_install = now
        try:
            dirs = self._game_dirs if self._game_dirs is not None else discover_game_dirs()
            running = bool(self._processes())
            for game in dirs:
                status = install_bridge(game, running=running)
                if self._install_status.get(str(game)) != status:
                    LOG.info("Assassin's Creed II bridge %s: %s", game, status)
                    self._install_status[str(game)] = status
        except Exception as exc:
            LOG.warning("Assassin's Creed II bridge discovery skipped: %s", exc)

    def _pending(self) -> list[tuple[str, str]]:
        out = []
        for slug in self.catalog:
            if slug in self._unlocked and slug not in self._announced:
                self._announced.add(slug)
                out.append((slug, self._reasons.get(slug, "Assassin's Creed II progress")))
        return out

    def poll_telemetry(self) -> list[tuple[str, str]]:
        with self._lock:
            self._tail()
            self._ensure_bridges()
            pending = self._pending()
            if pending:
                self._store()
                return pending
            self._scan_saves()
            self._store()
            return self._pending()

    def close(self) -> None:
        with self._lock:
            self._store()
