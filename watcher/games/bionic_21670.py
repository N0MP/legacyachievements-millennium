"""Bionic Commando (Steam 21670): live Lua bridge and read-only campaign saves."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import os
import re
import struct
import sys
import threading
import time
import zlib
from pathlib import Path
from typing import Any

from .base import GameAdapter, find_steam_userdata_dirs
from . import bionic_install_bridge as bridge
from . import bionic_patch_bundle as pb

LOG = logging.getLogger(__name__)
APPID = 21670
ROOT = Path(__file__).resolve().parents[2]
MAX_SAVE_SIZE = 32 * 1024 * 1024
TABLE = bytes.fromhex("dee1b9aa")
STR = bytes.fromhex("e0ff5cb4")
NUM = bytes.fromhex("8a24bcb1")
BOOL = bytes.fromhex("4fc6e284")
END = bytes.fromhex("00000000266b84f2")


def parse_bytes(b: bytes) -> dict:
    """Decode a complete Diesel serialized save."""
    i = 0

    def take(n):
        nonlocal i
        if i + n > len(b):
            raise ValueError("truncated save")
        v = b[i:i + n]
        i += n
        return v

    def val(depth=0):
        nonlocal i
        if depth > 64:
            raise ValueError("nesting too deep")
        t = take(4)
        if t == TABLE:
            n = struct.unpack("<I", take(4))[0]
            if n > 100000:
                raise ValueError("bad table count")
            d = {}
            for _ in range(n):
                k = val(depth + 1)
                v = val(depth + 1)
                if isinstance(k, bool) or not isinstance(k, (str, float)):
                    raise ValueError("bad key")
                if isinstance(k, float) and k.is_integer():
                    k = int(k)
                if k in d:
                    raise ValueError("duplicate key")
                d[k] = v
            return d
        if t == STR:
            e = b.find(b"\0", i)
            if e < 0:
                raise ValueError("unterminated string")
            return take(e - i + 1)[:-1].decode("utf8", "replace")
        if t == NUM:
            v = struct.unpack("<f", take(4))[0]
            if not math.isfinite(v):
                raise ValueError("nonfinite number")
            return v
        if t == BOOL:
            v = take(1)[0]
            if v not in (0, 1):
                raise ValueError("bad boolean")
            return bool(v)
        raise ValueError("unknown tag")

    d = val()
    if not isinstance(d, dict):
        raise ValueError("root is not a table")
    if b[i:] != END:
        raise ValueError("bad trailer")
    return d


def obj(v: Any) -> dict:
    return v if isinstance(v, dict) else {}


def get(d: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(d, dict):
            return None
        d = d.get(part)
    return d


def satisfied(rule: dict, save: dict) -> bool:
    kind = rule.get("type")
    if kind in ("challenge_done", "objective_complete"):
        return get(save, rule["path"]) is True
    if kind == "campaign_complete":
        if get(save, rule["path"]) is not True:
            return False
        if "difficulties" in rule:
            return get(save, rule.get("difficulty_path", "difficulty")) in rule["difficulties"]
        return True
    if kind == "all_challenges_done":
        ch = obj(get(save, rule["path"]))
        excluded = set(rule.get("excluded_keys", []))
        return (bool(ch)
                and all(obj(ch.get(k)).get("done") is True for k in rule["required_keys"])
                and all(obj(v).get("done") is True for k, v in ch.items() if k not in excluded))
    return False


def default_progress() -> dict:
    return {"challenges": [], "objectives": [], "counters": {}}


def number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0


def extract_progress(save: dict) -> dict:
    p = default_progress()
    cm = obj(save.get("ChallengeManager"))
    ch = obj(cm.get("challenges"))
    om = obj(obj(save.get("ObjectivesManager")).get("objective_map"))
    p["challenges"] = sorted(k for k, v in ch.items() if isinstance(k, str) and obj(v).get("done") is True)
    p["objectives"] = sorted(k for k, v in om.items() if isinstance(k, str) and obj(v).get("complete") is True)
    counters = p["counters"]
    for k, v in obj(cm.get("counter_initializers")).items():
        if isinstance(k, str) and number(v):
            counters["total." + k] = v
    for k, v in ch.items():
        if not isinstance(k, str):
            continue
        for name, sub in obj(v).items():
            count = obj(sub).get("count")
            if isinstance(name, str) and number(count):
                counters[f"challenge.{k}.{name}"] = count
    total = 0
    for zone in obj(save.get("ZonesManager")).values():
        count = obj(zone).get("collectables_taken")
        if number(count):
            total += count
    if total:
        counters["collectables"] = total
    return p


def merge_progress(dst: dict, src: dict) -> None:
    for key in ("challenges", "objectives"):
        values = src.get(key, [])
        if isinstance(values, list):
            dst[key] = sorted(set(dst[key]) | {v for v in values if isinstance(v, str)})
    for k, v in obj(src.get("counters")).items():
        if isinstance(k, str) and number(v):
            dst["counters"][k] = max(dst["counters"].get(k, 0), v)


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


def read_json(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def steam_roots() -> list[Path]:
    from .farcry_13520 import steam_roots as roots
    out = []
    override = os.environ.get("LEGACYACHIEVEMENTS_STEAM_DIR", "").strip()
    if override:
        out.append(Path(override))
    out.extend(Path(p) for p in roots())
    if sys.platform == "win32" and len(ROOT.parents) >= 3:
        candidate = ROOT.parents[2]
        if (candidate / "steamapps").is_dir():
            out.append(candidate)
    return list(dict.fromkeys(out))


def discover_game_dirs() -> list[Path]:
    libraries = steam_roots()
    for root in list(libraries):
        try:
            text = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', text):
            libraries.append(Path(m.group(1).replace("\\\\", "\\")))
    out: dict[str, Path] = {}
    for lib in libraries:
        names = ["Bionic Commando"]
        try:
            text = (lib / "steamapps" / "appmanifest_21670.acf").read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'"installdir"\s+"([^"]+)"', text, re.IGNORECASE)
            if m:
                names.insert(0, m.group(1))
        except OSError:
            pass
        for name in names:
            if name in (".", "..") or "/" in name or "\\" in name:
                continue
            game = lib / "steamapps" / "common" / name
            if (game / "bundles" / "game.lhd").is_file():
                out.setdefault(str(game).lower(), game)
    return list(out.values())


def discover_save_dirs() -> list[Path]:
    out = []
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        out.append(Path(local) / "BC" / "saves")
    roots = steam_roots()
    out.extend(find_steam_userdata_dirs(APPID, roots))
    if sys.platform != "win32":
        for root in roots:
            out.append(root / "steamapps" / "compatdata" / str(APPID) / "pfx" / "drive_c"
                       / "users" / "steamuser" / "AppData" / "Local" / "BC" / "saves")
    return out


def _processes() -> list[int]:
    if sys.platform != "win32":
        return []
    from . import _running_process_ids
    return _running_process_ids("bionic_commando.exe")


def signature(path: Path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size, st.st_ctime_ns, st.st_ino)
    except OSError:
        return None


class BionicCommandoAdapter(GameAdapter):
    appid = APPID
    title = "Bionic Commando"
    short_name = "Bionic Commando"
    process_names = ("bionic_commando.exe",)
    default_test_slug = "blood-trial"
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
        d = read_json(ROOT / "data" / "21670.json")
        self.catalog = {a["slug"]: a for a in d.get("achievements", [])}
        self._lock = threading.RLock()
        self._clock = clock
        self._processes = process_finder or _processes
        self._fixed_dirs = [Path(p) for p in save_dirs] if save_dirs is not None else None
        self._game_dirs = [Path(p) for p in game_dirs] if game_dirs is not None else None
        self._auto_install = (sys.platform == "win32" or game_dirs is not None) if auto_install is None else auto_install
        self.state_path = Path(state_path) if state_path is not None else data_dir() / "bionic_21670_state.json"
        self.telemetry_path = Path(telemetry_path) if telemetry_path is not None else telemetry_dir() / "bionic_21670_events.jsonl"
        self._last_install = -100.0
        self._last_save_scan = -100.0
        self._last_discovery = -100.0
        self._discovered: list[Path] = []
        self._install_status: dict[str, str] = {}
        self._install_cache: dict[str, tuple] = {}
        self._save_cache: dict[str, tuple] = {}
        self._announced: set[str] = set()
        self._reasons: dict[str, str] = {}

        st = read_json(self.state_path)
        unlocked = st.get("unlocked", [])
        self._unlocked: set[str] = {s for s in unlocked if isinstance(s, str) and s in self.catalog} if isinstance(unlocked, list) else set()
        self._progress = default_progress()
        merge_progress(self._progress, obj(st.get("progress")))
        offset = st.get("telemetry_offset", 0)
        self._offset = offset if isinstance(offset, int) and not isinstance(offset, bool) and offset >= 0 else 0
        self._anchor = st.get("telemetry_anchor", "") if isinstance(st.get("telemetry_anchor", ""), str) else ""
        self._discarding = st.get("telemetry_discarding", False) is True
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
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            pb.atomic(self.state_path, (json.dumps({
                "appid": APPID,
                "unlocked": sorted(self._unlocked),
                "progress": self._progress,
                "telemetry_offset": self._offset,
                "telemetry_anchor": self._anchor,
                "telemetry_discarding": self._discarding,
            }, indent=2, sort_keys=True) + "\n").encode("utf-8"))
            self._dirty = False
        except OSError as exc:
            LOG.warning("Could not save Bionic Commando tracking state: %s", exc)

    def _add(self, slug: str, reason: str) -> None:
        if slug in self.catalog and slug not in self._unlocked:
            self._unlocked.add(slug)
            self._reasons[slug] = reason
            self._dirty = True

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
        for d in self.save_dirs(extra_dirs):
            try:
                entries = [d] if d.is_file() else list(d.iterdir())
            except OSError:
                continue
            for p in entries:
                try:
                    if p.is_file() and p.suffix.lower() == ".sav" and p.name.lower() != "save4.sav":
                        found.setdefault(str(p).lower(), p)
                except OSError:
                    continue
        return sorted(found.values(), key=lambda p: str(p).lower())

    def parse_save(self, data: bytes) -> dict | None:
        try:
            if len(data) > MAX_SAVE_SIZE:
                return None
            save = parse_bytes(bytes(data))
            cm = save.get("ChallengeManager")
            if not isinstance(cm, dict) or not isinstance(cm.get("challenges"), dict):
                return None  # Global profile/settings, not a campaign save.
            unlocked = [s for s, a in self.catalog.items() if satisfied(a["trigger_rule"]["save_rule"], save)]
            return {"progress": extract_progress(save), "unlocked": unlocked, "difficulty": save.get("difficulty")}
        except (ValueError, TypeError, KeyError, IndexError, struct.error, RecursionError, OverflowError):
            return None

    def format_save(self, parsed: dict) -> str:
        return f"Bionic Commando save: {len(parsed.get('unlocked', []))} achievements"

    def evaluate_save_unlocks(self, parsed: dict) -> list[tuple[str, str]]:
        with self._lock:
            progress = parsed.get("progress")
            if not isinstance(progress, dict):
                return []
            before = copy.deepcopy(self._progress)
            merge_progress(self._progress, progress)
            if before != self._progress:
                self._dirty = True
            reason = "Bionic Commando campaign save"
            result = []
            # Composite and difficulty achievements are evaluated within one save.
            for slug in parsed.get("unlocked", []):
                if isinstance(slug, str) and slug in self.catalog:
                    self._add(slug, reason)
                    result.append((slug, reason))
            self._store()
            return result

    def parse_save_path(self, path: Path, data: bytes) -> dict | None:
        path = Path(path)
        if path.name.lower() == "save4.sav":
            return None
        key = str(path)
        digest = sha256(data)
        cached = self._save_cache.get(key)
        if cached and cached[1] == digest:
            self._save_cache[key] = (signature(path), digest, cached[2])
            return cached[2]
        parsed = self.parse_save(data)
        if parsed is not None:
            self._save_cache[key] = (signature(path), digest, parsed)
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
                cached = self._save_cache.get(str(path))
                if cached and cached[0] == signature(path):
                    continue
                if st.st_size > MAX_SAVE_SIZE:
                    continue
                self.evaluate_save(path, path.read_bytes())
            except OSError:
                continue

    def process_event(self, ev: Any) -> bool:
        with self._lock:
            if not isinstance(ev, dict):
                return False
            if type(ev.get("v")) is not int or ev["v"] != 1:
                return False
            if type(ev.get("game")) is not int or ev["game"] != APPID:
                return False
            slug = ev.get("key")
            if ev.get("type") != "achievement" or not isinstance(slug, str) or slug not in self.catalog:
                return False
            self._add(slug, "Bionic Commando live gameplay")
            return True

    def _file_anchor(self, f) -> str:
        if not self._offset:
            return ""
        f.seek(0)
        prefix = f.read(min(self._offset, 64))
        start = max(0, self._offset - 64)
        f.seek(start)
        suffix = f.read(self._offset - start)
        return sha256(prefix + suffix)

    def _tail(self) -> None:
        try:
            with self.telemetry_path.open("rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                if size < self._offset or (self._offset and self._anchor and self._file_anchor(f) != self._anchor):
                    self._offset = 0
                    self._anchor = ""
                    self._discarding = False
                    self._dirty = True
                f.seek(self._offset)
                chunk = f.read(4 * 1024 * 1024)
                end = chunk.rfind(b"\n")
                if end < 0:
                    if len(chunk) == 4 * 1024 * 1024:
                        self._offset += len(chunk)
                        self._discarding = True
                        self._anchor = self._file_anchor(f)
                        self._dirty = True
                    return
                complete = chunk[:end + 1]
                lines = complete.split(b"\n")[:-1]
                for line in lines:
                    if self._discarding:
                        self._discarding = False
                        continue
                    try:
                        ev = json.loads(line.decode("utf-8"))
                    except (ValueError, UnicodeError, RecursionError):
                        continue
                    self.process_event(ev)
                self._offset += len(complete)
                self._anchor = self._file_anchor(f)
                self._dirty = True
        except FileNotFoundError:
            if self._offset:
                self._offset = 0
                self._anchor = ""
                self._discarding = False
                self._dirty = True
        except OSError:
            return

    def _bridge_state(self, game: Path) -> Path:
        base = self.telemetry_path.parent / "bionic_21670"
        primary = base / "state.json"
        bundle = str((game / "bundles" / "patch.bundle").resolve())
        alternate = base / sha256(os.path.normcase(bundle).encode("utf-8"))[:16] / "state.json"
        if alternate.exists():
            return alternate
        if primary.exists():
            recorded = read_json(primary).get("bundle")
            if recorded and os.path.normcase(recorded) != os.path.normcase(bundle):
                return alternate
        return primary

    def _bridge_signature(self, game: Path, state: Path) -> tuple:
        bundles = game / "bundles"
        paths = [bundles / "patch.bundle", bundles / "game.lhd", state, bridge.HERE / "wrapper.lua"]
        try:
            paths.extend(sorted(bundles.glob("*.fcl")))
        except OSError:
            pass
        return tuple((str(p), signature(p)) for p in paths)

    def _ensure_bridges(self) -> None:
        if not self._auto_install:
            return
        now = self._clock()
        if now - self._last_install < 5.0:
            return
        self._last_install = now
        try:
            dirs = self._game_dirs if self._game_dirs is not None else discover_game_dirs()
            for game in dirs:
                key = str(game)
                try:
                    state = self._bridge_state(game)
                    sig = self._bridge_signature(game, state)
                    cached = self._install_cache.get(key)
                    if cached and cached[0] == sig and now - cached[1] < 60.0:
                        continue
                    bundle = game / "bundles" / "patch.bundle"
                    if self._processes():
                        info = read_json(state)
                        current = bundle.is_file() and info.get("installed_sha256") == sha256(bundle.read_bytes())
                        status = "current" if current else "deferred"
                        if not current:
                            self._set_install_status(key, status)
                            continue
                        # Check again after the game exits, including for game updates.
                        self._install_cache.pop(key, None)
                        self._set_install_status(key, status)
                        continue
                    existed = bundle.exists()
                    before = bundle.read_bytes() if existed else None
                    info = read_json(state)
                    archive_error = None
                    try:
                        originals = bridge.read_game_scripts(game, bridge.MODULES.values())
                    except (OSError, ValueError, RuntimeError, IndexError, KeyError, struct.error, zlib.error) as exc:
                        # Existing mods may supply the target scripts themselves.
                        originals = {}
                        archive_error = exc
                    if self._processes():
                        self._set_install_status(key, "deferred")
                        continue
                    try:
                        bridge.install(bundle, state, str(self.telemetry_path.absolute()), originals)
                    except FileNotFoundError:
                        if archive_error is not None:
                            raise archive_error
                        raise
                    after = bundle.read_bytes()
                    status = "current" if before == after else ("updated" if info else ("merged" if existed else "installed"))
                    self._install_cache[key] = (self._bridge_signature(game, state), now)
                except Exception as exc:
                    status = f"error: {type(exc).__name__}: {exc}"
                self._set_install_status(key, status)
        except Exception as exc:
            LOG.warning("Bionic Commando bridge discovery skipped: %s", exc)

    def _set_install_status(self, key: str, status: str) -> None:
        if self._install_status.get(key) != status:
            level = logging.WARNING if status.startswith("error:") else logging.INFO
            LOG.log(level, "Bionic Commando bridge %s: %s", key, status)
            self._install_status[key] = status

    def _pending(self) -> list[tuple[str, str]]:
        out = []
        for slug in self.catalog:
            if slug in self._unlocked and slug not in self._announced:
                self._announced.add(slug)
                out.append((slug, self._reasons.get(slug, "Bionic Commando progress")))
        return out

    def poll_telemetry(self) -> list[tuple[str, str]]:
        with self._lock:
            try:
                if self._auto_install or sys.platform == "win32":
                    self.telemetry_path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                LOG.warning("Could not create Bionic Commando event directory: %s", exc)
            self._tail()
            self._store()
            pending = self._pending()
            if pending:
                return pending
            self._ensure_bridges()
            self._scan_saves()
            self._tail()
            self._store()
            return self._pending()

    def close(self) -> None:
        with self._lock:
            self._tail()
            self._store()
