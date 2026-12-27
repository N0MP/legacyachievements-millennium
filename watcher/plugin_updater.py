"""Automatic plugin updates from public GitHub Releases.

Millennium's Lua backend starts this module as an independent hidden process on
every Steam startup. It can stop and restart the watcher without stopping itself.
"""
from __future__ import annotations

import argparse
import atexit
import contextlib
import ctypes
import functools
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = "N0MP/legacyachievements-millennium"
MAX_ZIP = 512 * 1024 * 1024
MAX_EXPANDED = 1024 * 1024 * 1024
TIMEOUT = 15
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SEMVER_RE = re.compile(
    r"[vV]?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
)


@functools.total_ordering
class Version:
    def __init__(self, core, pre, text):
        self.core = core
        self.pre = pre
        self.text = text

    def __iter__(self):
        return iter(self.core)

    def __getitem__(self, index):
        return self.core[index]

    def __eq__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return (self.core, self.pre) == (other.core, other.pre)

    def __hash__(self):
        return hash((self.core, self.pre))

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        if self.core != other.core:
            return self.core < other.core
        if self.pre == other.pre:
            return False
        if not self.pre:
            return False
        if not other.pre:
            return True
        for a, b in zip(self.pre, other.pre):
            if a == b:
                continue
            ad, bd = a.isdigit(), b.isdigit()
            if ad and bd:
                return int(a) < int(b)
            if ad != bd:
                return ad
            return a < b
        return len(self.pre) < len(other.pre)

    def __str__(self):
        return self.text


def parse_version(value):
    if not isinstance(value, str):
        return None
    m = SEMVER_RE.fullmatch(value.strip())
    if not m:
        return None
    pre = tuple(m.group(4).split(".")) if m.group(4) else ()
    if any(p.isdigit() and len(p) > 1 and p.startswith("0") for p in pre):
        return None
    text = value.strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    return Version(tuple(int(m.group(i)) for i in (1, 2, 3)), pre, text)


def is_newer(latest, current) -> bool:
    a, b = parse_version(latest), parse_version(current)
    if a is None or b is None:
        raise ValueError("invalid release version")
    return a > b


def user_data_dir() -> Path:
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser()
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    if not xdg:
        xdg = str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def retry(fn, attempts: int = 6):
    for attempt in range(attempts):
        try:
            return fn()
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(min(0.1 * (2 ** attempt), 1.0))


def atomic_copy(path: Path, source) -> None:
    """Replace one file atomically from bytes or a staged Path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".la-update-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            if isinstance(source, Path):
                with source.open("rb") as src:
                    shutil.copyfileobj(src, f, 1024 * 1024)
            else:
                f.write(source)
            f.flush()
            os.fsync(f.fileno())
        with contextlib.suppress(OSError):
            mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
            os.chmod(name, mode)
        retry(lambda: os.replace(name, path))
    finally:
        with contextlib.suppress(OSError):
            if os.path.exists(name):
                os.unlink(name)


def write_json(path: Path, doc) -> None:
    atomic_copy(Path(path), (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def content_hash(value) -> str:
    return file_hash(value) if isinstance(value, Path) else hashlib.sha256(value).hexdigest()


def default_log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    with contextlib.suppress(Exception):
        if sys.stdout is not None:
            print(line, flush=True)
    with contextlib.suppress(Exception):
        p = user_data_dir() / "updater.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.is_file() and p.stat().st_size > 1024 * 1024:
            os.replace(p, p.with_name("updater.log.1"))
        with p.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def is_disabled(cfg: dict) -> bool:
    for key in ("auto_update", "auto_update_plugin"):
        value = cfg.get(key, True)
        if value is False or (isinstance(value, (int, float)) and value == 0):
            return True
        if isinstance(value, str) and value.strip().lower() in ("0", "false", "no", "off"):
            return True
    return False


def load_config(root: Path = PLUGIN_ROOT, explicit: Path | None = None) -> dict:
    """Read current settings. An unreadable config disables updating (fail safe)."""
    root = Path(root)
    if explicit:
        primary = Path(explicit)
    else:
        primary = user_data_dir() / "config.json"
        if not primary.exists():
            primary = root / "watcher" / "config.json"
    candidates = [primary, root / "config.json", root / "watcher_config.json",
                  root / "watcher" / "watcher_config.json", user_data_dir() / "watcher_config.json"]
    result = {"auto_update": True, "auto_update_plugin": True}
    seen = set()
    for p in candidates:
        key = os.path.normcase(os.path.abspath(str(p)))
        if key in seen:
            continue
        seen.add(key)
        if not p.exists():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"configuration is unreadable: {p.name}") from exc
        if not isinstance(doc, dict):
            raise ValueError(f"configuration is not an object: {p.name}")
        if is_disabled(doc):
            result["auto_update"] = False
            result["auto_update_plugin"] = False
    return result


def allowed_host(url: str, initial: bool = False) -> bool:
    p = urllib.parse.urlsplit(url)
    host = (p.hostname or "").lower()
    if p.scheme != "https" or p.username or p.password:
        return False
    if host in ("api.github.com", "github.com"):
        return True
    return not initial and host.endswith(".githubusercontent.com")


class SafeRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed_host(newurl):
            raise ValueError("unexpected update redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@contextlib.contextmanager
def open_url(url: str, timeout: int = TIMEOUT):
    if not allowed_host(url, initial=True):
        raise ValueError("unexpected update URL")
    plugin = read_json(PLUGIN_ROOT / "plugin.json") or {}
    version = str(plugin.get("version") or "unknown") if isinstance(plugin, dict) else "unknown"
    host = urllib.parse.urlsplit(url).hostname
    req = urllib.request.Request(url, headers={
        "User-Agent": "LegacyAchievementsUpdater/" + version,
        "Accept": "application/vnd.github+json" if host == "api.github.com" else "application/octet-stream",
    })
    opener = urllib.request.build_opener(SafeRedirects())
    with opener.open(req, timeout=timeout) as resp:
        if not allowed_host(resp.geturl()):
            raise ValueError("unexpected update redirect")
        yield resp


def fetch(url: str, limit: int, timeout: int = TIMEOUT) -> bytes:
    with open_url(url, timeout) as resp:
        data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError("update response too large")
    return data


def download(url: str, dest: Path, limit: int, getter=None) -> Path:
    dest = Path(dest)
    if getter is not None:
        data = getter(url, limit)
        if len(data) > limit:
            raise ValueError("update response too large")
        dest.write_bytes(data)
        return dest
    total = 0
    started = time.monotonic()
    with open_url(url) as resp, dest.open("wb") as out:
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ValueError("update response too large")
            if time.monotonic() - started > 900:
                raise TimeoutError("update download timed out")
            out.write(chunk)
    return dest


def select_assets(release: dict, repo: str = DEFAULT_REPO) -> tuple[dict, dict | None]:
    version = parse_version(release.get("tag_name"))
    if version is None:
        raise ValueError("invalid release version")
    name = f"legacyachievements-all-in-one-v{version}.zip"
    assets = release.get("assets") or []
    if not isinstance(assets, list):
        raise ValueError("invalid release assets")
    found = {}
    for a in assets:
        if isinstance(a, dict) and a.get("name") in (name, name + ".sha256"):
            if a["name"] in found:
                raise ValueError("duplicate release asset")
            found[a["name"]] = a
    asset = found.get(name)
    if not asset:
        raise ValueError("release has no plugin zip")
    checksum = found.get(name + ".sha256")
    for a in (asset, checksum):
        if a is not None:
            url = str(a.get("browser_download_url") or "")
            prefix = f"https://github.com/{repo}/releases/download/"
            if not url.startswith(prefix) or not allowed_host(url, initial=True):
                raise ValueError("unexpected release asset URL")
    return asset, checksum


def parse_checksum(data: bytes, asset_name: str) -> str:
    try:
        text = data.decode("utf-8-sig").strip()
    except UnicodeDecodeError as exc:
        raise ValueError("invalid release checksum") from exc
    m = re.fullmatch(r"([0-9a-fA-F]{64})(?:[ \t]+\*?(.+))?", text)
    if m:
        digest, name = m.group(1), m.group(2)
    else:
        m = re.fullmatch(r"SHA256[ \t]*\((.+)\)[ \t]*=[ \t]*([0-9a-fA-F]{64})", text)
        if not m:
            raise ValueError("invalid release checksum")
        name, digest = m.group(1), m.group(2)
    if name is not None and name.strip() != asset_name:
        raise ValueError("checksum file names a different release asset")
    return digest.lower()


def verify_checksum(data, expected: str) -> None:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(expected or "")):
        raise ValueError("invalid release checksum")
    if content_hash(data).lower() != expected.lower():
        raise ValueError("release checksum mismatch")


PROTECTED_DIRS = {
    ".git", "node_modules", "__pycache__", "cache", "caches", ".cache", "logs",
    "library", "calibration", "unlocks", "state", "user", "userdata", "user_data",
    "backups", "updater-transactions", "updater-processes", "saves",
}
PROTECTED_NAMES = {
    "config.json", "watcher_config.json", "metadata.json", "supported_appids.json",
    "watcher.pid", "sync.pid", "watcher.stop", "watcher.heartbeat",
    "updater_state.json", "updater.session", "updater.applying", "updater.managed",
    "updater.no_restart", "watcher.instance.json", "watcher.launching",
    "auth.json", "credentials.json", "secrets.json", "token.json", "tokens.json",
    "unlocks.json", "unlocked.json", "pending_unlocks.json", "latest_summary.json",
    "icons-manifest.json", "catalog.json",
}


def is_protected(rel: str) -> bool:
    p = PurePosixPath(str(rel).replace("\\", "/"))
    parts = [x.lower() for x in p.parts]
    if not parts:
        return True
    name = parts[-1]
    if any(x in PROTECTED_DIRS for x in parts[:-1]):
        return True
    if name in PROTECTED_NAMES:
        return True
    if name == "config.example.json":
        return False
    if name == ".env" or name.startswith(".env.") or name.endswith(".env"):
        return True
    suffix = PurePosixPath(name).suffix
    if suffix in (".log", ".pid", ".lock", ".stop", ".heartbeat", ".db", ".sqlite",
                  ".sqlite3", ".tmp", ".bak", ".pyc", ".pyo", ".sav", ".pem", ".key"):
        return True
    if re.search(r"\.log(?:\.\d+)?$", name) or name.startswith(".la-update-"):
        return True
    if "bypass_secret" in name:
        return True
    if suffix in (".json", ".jsonl", ".txt", ".dat", ".yaml", ".yml", ".ini", ".toml") or not suffix:
        stem = name.rsplit(".", 1)[0]
        if re.search(r"(^|[._-])(config|state|stats|unlocks?|unlocked|pending|cache|auth|credentials?|tokens?|secrets?|password|session|queue)($|[._-])", stem):
            return True
        if name.endswith(".watcher-state.json") or stem.startswith("save_report"):
            return True
    return False


ALLOWED_DIRS = {"backend", "frontend", "data", "icons", "watcher", "extras"}
ALLOWED_ROOT_FILES = {"plugin.json", "README.md", "package.json", "tsconfig.json", ".gitignore", "LICENSE", "LICENSE.md"}


def is_plugin_file(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    if len(parts) == 1:
        return parts[0] in ALLOWED_ROOT_FILES
    if parts[0] in ALLOWED_DIRS:
        return True
    return len(parts) >= 3 and parts[0] == ".millennium" and parts[1] == "Dist"


def validate_relative(name: str) -> PurePosixPath:
    if not name or "\\" in name or name.startswith("/") or ":" in name:
        raise ValueError("unsafe path in update")
    if any(ord(c) < 32 for c in name):
        raise ValueError("unsafe path in update")
    raw = name.split("/")
    if any(x in (".", "..") for x in raw):
        raise ValueError("unsafe path in update")
    parts = PurePosixPath(name).parts
    for part in parts:
        if part.endswith((" ", ".")):
            raise ValueError("unsafe path in update")
        base = part.split(".")[0].upper()
        if base in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(COM|LPT)[1-9]", base):
            raise ValueError("unsafe path in update")
    return PurePosixPath(*parts) if parts else PurePosixPath(".")


def _archive_entries(z: zipfile.ZipFile):
    total = 0
    seen = set()
    for info in z.infolist():
        name = info.orig_filename if hasattr(info, "orig_filename") else info.filename
        if name != info.filename:
            raise ValueError("unsafe path in update")
        validate_relative(name)
        parts = PurePosixPath(name).parts
        if not parts or parts[0] != "legacyachievements":
            raise ValueError("unsafe path in update")
        mode = info.external_attr >> 16
        ftype = stat.S_IFMT(mode)
        if stat.S_ISLNK(mode) or (ftype and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))):
            raise ValueError("symlink or special file in update")
        if info.is_dir():
            continue
        if not parts[1:]:
            raise ValueError("invalid update file")
        rel = PurePosixPath(*parts[1:]).as_posix()
        folded = rel.casefold()
        if folded in seen:
            raise ValueError("duplicate file in update")
        seen.add(folded)
        total += info.file_size
        if total > MAX_EXPANDED:
            raise ValueError("update is too large")
        if is_protected(rel) or not is_plugin_file(rel):
            continue
        yield info, rel


def _validate_manifest(read, keys, expected_version: str) -> None:
    for required in ("plugin.json", "backend/main.lua", "watcher/legacyachievements_watcher.py"):
        if required not in keys:
            raise ValueError("update is missing " + required)
    plugin = json.loads(read("plugin.json").decode("utf-8-sig"))
    expected = parse_version(expected_version)
    if (not isinstance(plugin, dict) or plugin.get("name") != "legacyachievements"
            or expected is None or parse_version(plugin.get("version")) != expected):
        raise ValueError("update manifest does not match release")


def unpack(data: bytes, expected_version: str) -> dict[str, bytes]:
    files = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info, rel in _archive_entries(z):
            files[rel] = z.read(info)
    _validate_manifest(lambda k: files[k], files, expected_version)
    return files


def extract_to_staging(archive: Path, staging: Path, expected_version: str) -> dict[str, Path]:
    staging = Path(staging)
    staging.mkdir(parents=True, exist_ok=True)
    files = {}
    total = 0
    with zipfile.ZipFile(archive) as z:
        for info, rel in _archive_entries(z):
            dest = staging / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, dest.open("xb") as out:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_EXPANDED:
                        raise ValueError("update is too large")
                    out.write(chunk)
            files[rel] = dest
    _validate_manifest(lambda k: files[k].read_bytes(), files, expected_version)
    return files


def destination(root: Path, key: str) -> Path:
    validate_relative(key)
    dest = root / key
    current = root
    for part in PurePosixPath(key).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("unsafe update destination: symbolic link")
    resolved = dest.resolve()
    if root != resolved and root not in resolved.parents:
        raise ValueError("unsafe update destination")
    return dest


def inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def preserve(root: Path, key: str) -> bool:
    if is_protected(key):
        return True
    data = user_data_dir()
    # A user may place the separate data directory inside the plugin folder.
    if inside(data, root) and inside(root / key, data):
        return True
    return False


def transaction_dir(root: Path) -> Path:
    ident = hashlib.sha256(os.path.normcase(str(Path(root).resolve())).encode("utf-8")).hexdigest()[:16]
    return user_data_dir() / "updater-transactions" / ident


def _restore(root: Path, tx: Path, entries: list) -> list[str]:
    failures = []
    for entry in reversed(entries):
        key = entry["path"]
        try:
            dest = destination(root, key)
            if preserve(root, key):
                continue
            if entry["existed"]:
                backup = tx / "backup" / str(entry["index"])
                if dest.is_file() and file_hash(dest) == file_hash(backup):
                    continue
                atomic_copy(dest, backup)
            elif dest.exists():
                retry(lambda d=dest: d.unlink())
        except Exception as exc:
            failures.append(f"{key}: {type(exc).__name__}")
    return failures


def recover(root: Path = PLUGIN_ROOT, log=default_log) -> None:
    root = Path(root).resolve()
    tx = transaction_dir(root)
    journal = tx / "journal.json"
    if not tx.exists():
        return
    if journal.exists():
        doc = read_json(journal)
        if not isinstance(doc, dict) or doc.get("root") != str(root) or not isinstance(doc.get("entries"), list):
            raise RuntimeError("update recovery journal is unreadable")
        failures = _restore(root, tx, doc["entries"])
        if failures:
            raise RuntimeError("could not restore interrupted update: " + ", ".join(failures[:5]))
        journal.unlink()
        log("Restored the previous plugin files after an interrupted update.")
    shutil.rmtree(tx, ignore_errors=True)


def install(root: Path, files: dict) -> None:
    """Install staged files transactionally; never remove unrelated user files."""
    root = Path(root).resolve()
    if "plugin.json" not in files:
        raise ValueError("update is missing plugin.json")
    order = sorted(k for k in files if k != "plugin.json") + ["plugin.json"]
    changes = []
    # Validate every destination before changing anything.
    for key in order:
        dest = destination(root, key)
        if preserve(root, key):
            continue
        if dest.exists() and not dest.is_file():
            raise ValueError("update destination is not a file: " + key)
        for parent in dest.parents:
            if parent == root:
                break
            if parent.exists() and not parent.is_dir():
                raise ValueError("update destination parent is not a directory: " + key)
        if dest.is_file() and file_hash(dest) == content_hash(files[key]):
            continue
        changes.append(key)

    # Detect files held open by Millennium or antivirus before replacing anything.
    for key in changes:
        dest = root / key
        if dest.exists():
            def probe(d=dest):
                fd = os.open(str(d), os.O_WRONLY | getattr(os, "O_BINARY", 0))
                os.close(fd)
            retry(probe)

    tx = transaction_dir(root)
    if (tx / "journal.json").exists():
        raise RuntimeError("a previous update needs recovery")
    if tx.exists():
        shutil.rmtree(tx)
    (tx / "backup").mkdir(parents=True)
    entries = []
    created_dirs = []
    try:
        for index, key in enumerate(changes):
            dest = root / key
            existed = dest.is_file()
            if existed:
                shutil.copy2(dest, tx / "backup" / str(index))
            entries.append({"path": key, "existed": existed, "index": index})
        write_json(tx / "journal.json", {"root": str(root), "entries": entries})
    except BaseException:
        shutil.rmtree(tx, ignore_errors=True)
        raise

    written = []
    try:
        for entry in entries:
            key = entry["path"]
            dest = destination(root, key)
            if preserve(root, key):
                continue
            parent = dest.parent
            missing = []
            while parent != root and not parent.exists():
                missing.append(parent)
                parent = parent.parent
            created_dirs.extend(missing)
            written.append(entry)
            atomic_copy(dest, files[key])
        # Removing the journal commits the update.
        retry(lambda: (tx / "journal.json").unlink())
    except BaseException:
        failures = _restore(root, tx, written)
        for d in sorted(set(created_dirs), key=lambda p: len(p.parts), reverse=True):
            with contextlib.suppress(OSError):
                d.rmdir()
        if failures:
            raise RuntimeError("update failed and rollback is incomplete; recovery will run next startup: "
                               + ", ".join(failures[:5]))
        with contextlib.suppress(OSError):
            (tx / "journal.json").unlink()
        shutil.rmtree(tx, ignore_errors=True)
        raise
    shutil.rmtree(tx, ignore_errors=True)


@contextlib.contextmanager
def update_lock(wait: float = 0.0):
    """Cross-process lock released automatically by the OS if the updater exits."""
    d = user_data_dir()
    d.mkdir(parents=True, exist_ok=True)
    f = (d / "updater.lock").open("a+b")
    acquired = False
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    if f.read(1) == b"":
                        f.seek(0)
                        f.write(b"0")
                        f.flush()
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.2)
        yield acquired
    finally:
        if acquired:
            with contextlib.suppress(OSError):
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        f.close()


def process_info(pid: int):
    """Return (alive, executable or command line). Never sends a signal on Windows."""
    if not isinstance(pid, int) or pid <= 0:
        return False, ""
    if os.name == "nt":
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.WaitForSingleObject.restype = wintypes.DWORD
        k.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        k.QueryFullProcessImageNameW.restype = wintypes.BOOL
        h = k.OpenProcess(0x00100000 | 0x1000, False, pid)
        if not h:
            # Access denied: treat as alive but unknown, so we never kill it.
            return (ctypes.get_last_error() == 5), ""
        try:
            if k.WaitForSingleObject(h, 0) == 0:
                return False, ""
            size = wintypes.DWORD(32768)
            buf = ctypes.create_unicode_buffer(size.value)
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return True, buf.value
            return True, ""
        finally:
            k.CloseHandle(h)
    proc = Path("/proc") / str(pid)
    if Path("/proc").is_dir():
        try:
            raw = (proc / "cmdline").read_bytes()
            status = (proc / "stat").read_text()
            if status.rsplit(")", 1)[1].strip().startswith("Z"):
                return False, ""
            return bool(raw), raw.replace(b"\0", b" ").decode("utf-8", errors="replace")
        except FileNotFoundError:
            return False, ""
        except OSError:
            pass
    try:
        os.kill(pid, 0)
        return True, ""
    except PermissionError:
        return True, ""
    except OSError:
        return False, ""


def applying_active() -> bool:
    p = user_data_dir() / "updater.applying"
    doc = read_json(p)
    if not isinstance(doc, dict):
        return False
    try:
        pid = int(doc.get("pid") or 0)
        updated = float(doc.get("time") or 0)
    except (TypeError, ValueError):
        return False
    if time.time() - updated > 120:
        return False
    alive, _ = process_info(pid)
    return alive


def register_watcher(root: Path, args: list[str], oneshot: bool = False) -> None:
    """Register a watcher before it imports game modules, and wait out an update."""
    d = user_data_dir()
    d.mkdir(parents=True, exist_ok=True)
    pid = os.getpid()
    reg = d / "updater-processes" / f"{pid}.json"
    doc = {"pid": pid, "root": str(Path(root).resolve()), "args": list(args), "oneshot": bool(oneshot)}

    def cleanup():
        current = read_json(reg)
        if isinstance(current, dict) and current.get("pid") == pid:
            with contextlib.suppress(OSError):
                reg.unlink()

    atexit.register(cleanup)
    deadline = time.monotonic() + 120
    while True:
        while applying_active() and time.monotonic() < deadline:
            time.sleep(0.2)
        write_json(reg, doc)
        if not applying_active() or time.monotonic() >= deadline:
            break
        cleanup()

    if oneshot:
        def watch_stop():
            stop = d / "updater-processes" / f"{pid}.stop"
            while True:
                time.sleep(0.5)
                if stop.exists():
                    with contextlib.suppress(OSError):
                        stop.unlink()
                    cleanup()
                    os._exit(0)
        threading.Thread(target=watch_stop, name="legacyachievements-sync-stop", daemon=True).start()


def python_executable() -> str:
    exe = Path(sys.executable)
    if os.name == "nt":
        candidate = exe.with_name("pythonw.exe")
        if candidate.is_file():
            return str(candidate)
    return str(exe)


def spawn_hidden(args: list[str], cwd: Path, env=None):
    kwargs = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL, cwd=str(cwd), close_fds=True)
    if env is not None:
        kwargs["env"] = env
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    flags = kwargs.pop("creationflags", 0)
    return subprocess.Popen(args, creationflags=flags | getattr(subprocess, "CREATE_NO_WINDOW", 0), **kwargs)


class Cancelled(Exception):
    pass


class WatcherController:
    """Stops only registered LegacyAchievements watcher processes, cooperatively."""

    def __init__(self, root: Path, session: str | None = None, watcher_starting: bool = False,
                 log=default_log, stop_timeout: float = 20.0):
        self.root = Path(root).resolve()
        self.session = session
        self.watcher_starting = watcher_starting
        self.log = log
        self.stop_timeout = stop_timeout
        self.stopped = []
        self.restarted = False
        self._heartbeat_end = threading.Event()
        self._heartbeat = None

    def cancelled(self) -> bool:
        if self.session is None:
            return False
        try:
            return (user_data_dir() / "updater.session").read_text(encoding="utf-8").strip() != self.session
        except OSError:
            return True

    def check_cancelled(self):
        if self.cancelled():
            raise Cancelled("Steam or the plugin closed before the update was applied")

    def _is_watcher(self, pid: int, registered: bool) -> bool:
        if pid == os.getpid():
            return False
        alive, command = process_info(pid)
        if not alive:
            return False
        if os.name == "nt":
            name = Path(command.replace("\\", "/")).name.lower()
            if not name.startswith(("python", "py.exe", "pyw.exe")):
                return False
            return registered or self._fresh_heartbeat(pid)
        if command:
            normalized = command.replace("\\", "/")
            script = str(self.root / "watcher" / "legacyachievements_watcher.py").replace("\\", "/")
            return script in normalized
        return False

    def _fresh_heartbeat(self, pid: int) -> bool:
        try:
            raw = (user_data_dir() / "watcher.heartbeat").read_text(encoding="ascii").strip()
            p, ts = raw.split("|", 1)
            return int(p) == pid and abs(time.time() - int(ts)) <= 30
        except (OSError, ValueError):
            return False

    def find(self) -> list[dict]:
        d = user_data_dir()
        found = {}
        folder = d / "updater-processes"
        if folder.is_dir():
            for p in folder.glob("*.json"):
                doc = read_json(p)
                if not isinstance(doc, dict):
                    continue
                try:
                    pid = int(doc.get("pid") or 0)
                except (TypeError, ValueError):
                    continue
                alive, _ = process_info(pid)
                if not alive:
                    with contextlib.suppress(OSError):
                        p.unlink()
                    continue
                if os.path.normcase(str(doc.get("root") or "")) != os.path.normcase(str(self.root)):
                    continue
                if self._is_watcher(pid, True):
                    found[pid] = doc
        # Compatibility with a watcher started by an earlier plugin version.
        pids = []
        with contextlib.suppress(OSError, ValueError):
            pids.append(int((d / "watcher.pid").read_text(encoding="utf-8").strip()))
        with contextlib.suppress(OSError, ValueError):
            pids.append(int((d / "watcher.heartbeat").read_text(encoding="ascii").split("|", 1)[0]))
        for pid in pids:
            if pid not in found and self._is_watcher(pid, False):
                reg = folder / f"{pid}.json"
                if reg.exists():
                    continue
                found[pid] = {"pid": pid, "root": str(self.root), "args": [], "oneshot": False}
        return list(found.values())

    def _mark(self):
        write_json(user_data_dir() / "updater.applying", {"pid": os.getpid(), "time": time.time()})

    def begin(self):
        d = user_data_dir()
        d.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            (d / "updater.no_restart").unlink()
        self._mark()

        def beat():
            while not self._heartbeat_end.wait(5):
                with contextlib.suppress(Exception):
                    self._mark()
        self._heartbeat = threading.Thread(target=beat, daemon=True)
        self._heartbeat.start()

    def end(self):
        self._heartbeat_end.set()
        if self._heartbeat is not None:
            self._heartbeat.join(timeout=1)
        p = user_data_dir() / "updater.applying"
        doc = read_json(p)
        if isinstance(doc, dict) and doc.get("pid") == os.getpid():
            with contextlib.suppress(OSError):
                p.unlink()

    def stop(self):
        d = user_data_dir()
        if self.watcher_starting:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                self.check_cancelled()
                if any(not x.get("oneshot") for x in self.find()):
                    break
                time.sleep(0.2)
            else:
                raise RuntimeError("watcher is still starting; update deferred until next startup")
        self.check_cancelled()
        self.begin()
        deadline = time.monotonic() + self.stop_timeout
        requested = set()
        while True:
            processes = self.find()
            if not processes:
                break
            for doc in processes:
                pid = int(doc["pid"])
                if pid not in requested:
                    requested.add(pid)
                    self.stopped.append(doc)
                    if doc.get("oneshot"):
                        atomic_copy(d / "updater-processes" / f"{pid}.stop", b"stop")
                    else:
                        atomic_copy(d / "watcher.stop", str(pid).encode("ascii"))
                    self.log(f"Requested watcher shutdown for update (PID {pid}).")
            if time.monotonic() >= deadline:
                raise RuntimeError("watcher did not stop in time; update deferred until next startup")
            time.sleep(0.2)
        with contextlib.suppress(OSError):
            (d / "watcher.stop").unlink()

    def restart(self):
        d = user_data_dir()
        main = [x for x in self.stopped if not x.get("oneshot")]
        if not main:
            return
        # If stopping failed, leave the still-running watcher alone.
        if any(process_info(int(x["pid"]))[0] for x in main):
            for x in main:
                pid = int(x["pid"])
                stop = d / "watcher.stop"
                with contextlib.suppress(OSError):
                    if stop.read_text(encoding="ascii").strip() == str(pid):
                        stop.unlink()
            if any(not process_info(int(x["pid"]))[0] for x in main):
                pass
            else:
                return
        if self.cancelled() or (d / "updater.no_restart").exists():
            self.log("Watcher remains stopped because Steam closed or the user stopped it.")
            return
        if any(not x.get("oneshot") for x in self.find()):
            return
        args = list(main[0].get("args") or [])
        env = dict(os.environ)
        env["LEGACYACHIEVEMENTS_UPDATER_MANAGED"] = "1"
        script = self.root / "watcher" / "legacyachievements_watcher.py"
        # The new watcher must not wait for the updater that is starting it.
        self.end()
        proc = spawn_hidden([python_executable(), "-B", str(script)] + [str(a) for a in args],
                            cwd=self.root, env=env)
        self.restarted = True
        self.log(f"Restarted watcher (PID {proc.pid}).")
        # Wait briefly for registration so Steam shutdown can still find the watcher.
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if (d / "watcher.pid").exists():
                with contextlib.suppress(OSError, ValueError):
                    pid = int((d / "watcher.pid").read_text(encoding="utf-8").strip())
                    if self._is_watcher(pid, True):
                        break
            if proc.poll() is not None:
                self.restarted = False
                raise RuntimeError("restarted watcher exited during startup")
            time.sleep(0.2)
        if self.cancelled() or (d / "updater.no_restart").exists():
            for doc in self.find():
                if not doc.get("oneshot"):
                    atomic_copy(d / "watcher.stop", str(doc["pid"]).encode("ascii"))
            self.restarted = False


def record_state(result: dict, root: Path, checked: bool = False, previous: dict | None = None) -> dict:
    path = user_data_dir() / "updater_state.json"
    state = read_json(path)
    if not isinstance(state, dict):
        state = {}
    state.setdefault("last_update_check", None)
    state.setdefault("last_updated_version", None)
    if checked:
        state["last_update_check"] = utc_now()
    plugin = read_json(Path(root) / "plugin.json")
    state["installed_version"] = plugin.get("version") if isinstance(plugin, dict) else None
    state["status"] = result.get("status", "error")
    state["error"] = result.get("error")
    if result.get("status") == "updated":
        state["last_updated_version"] = result["version"]
        state["last_updated_at"] = utc_now()
        state["restart_required"] = True
        state["watcher_restarted"] = bool(result.get("watcher_restarted"))
        state["message"] = result.get("message", "")
    elif result.get("status") in ("up_to_date", "disabled", "development_checkout", "millennium_managed"):
        # A new Steam session has loaded the installed frontend and backend.
        state["restart_required"] = False
        state["message"] = ""
    with contextlib.suppress(Exception):
        write_json(path, state)
    return state


def check_for_update(cfg: dict, log=print, root: Path = PLUGIN_ROOT, getter=None,
                     controller=None, refresh_config=None) -> dict:
    """Check and install a newer release once. Never raises."""
    root = Path(root)
    checked = False
    result = {"status": "error", "error": "unknown error"}

    def safe_log(message):
        with contextlib.suppress(Exception):
            log(message)

    try:
        if is_disabled(cfg):
            result = {"status": "disabled"}
            return result
        if (root / ".git").exists():
            result = {"status": "development_checkout"}
            return result
        # Let Millennium manage copies installed from its own store.
        if (root / "metadata.json").is_file():
            result = {"status": "millennium_managed"}
            return result
        plugin = read_json(root / "plugin.json") or {}
        repo = str(plugin.get("github_repository") or "").strip()
        if not REPO_RE.fullmatch(repo):
            result = {"status": "not_configured"}
            return result
        get = getter or fetch
        checked = True
        try:
            release = json.loads(get(f"https://api.github.com/repos/{repo}/releases/latest",
                                     2 * 1024 * 1024).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                result = {"status": "no_release"}
                return result
            raise
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            result = {"status": "no_release"}
            return result
        latest = parse_version(release.get("tag_name"))
        current = parse_version(plugin.get("version"))
        if not latest or not current:
            raise ValueError("invalid release version")
        if latest <= current:
            result = {"status": "up_to_date"}
            return result
        version = str(latest)
        asset, checksum = select_assets(release, repo)
        expected_hashes = []
        if checksum is not None:
            expected_hashes.append(parse_checksum(get(checksum["browser_download_url"], 4096), asset["name"]))
        digest = asset.get("digest")
        if digest:
            digest = str(digest)
            if not digest.startswith("sha256:") or not re.fullmatch(r"[0-9a-fA-F]{64}", digest[7:]):
                raise ValueError("invalid release checksum")
            expected_hashes.append(digest[7:].lower())
        if not expected_hashes:
            raise ValueError("release has no SHA-256 checksum")

        with tempfile.TemporaryDirectory(prefix="legacyachievements-update-") as tmp:
            tmpdir = Path(tmp)
            archive = download(asset["browser_download_url"], tmpdir / asset["name"], MAX_ZIP, getter=getter)
            for expected in expected_hashes:
                verify_checksum(archive, expected)
            files = extract_to_staging(archive, tmpdir / "staging", version)

            if refresh_config is not None and is_disabled(refresh_config()):
                result = {"status": "disabled"}
                return result
            if controller is None:
                install(root, files)
            else:
                controller.check_cancelled()
                failure = None
                try:
                    controller.stop()
                    controller.check_cancelled()
                    install(root, files)
                except BaseException as exc:
                    failure = exc
                finally:
                    controller.end()
                try:
                    # Do not restart into a partially restored installation.
                    if not (transaction_dir(root) / "journal.json").exists():
                        controller.restart()
                except Exception as exc:
                    safe_log(f"Could not restart watcher after update: {exc}")
                    if failure is None:
                        result = {
                            "status": "updated", "version": version, "watcher_restarted": False,
                            "message": f"LegacyAchievements updated to v{version}. Restart Steam to start the watcher and load all changes.",
                        }
                if failure is not None:
                    raise failure
            if result.get("status") != "updated":
                restarted = bool(controller is not None and controller.restarted)
                if restarted:
                    message = (f"LegacyAchievements updated to v{version}. The watcher has restarted. "
                               "Restart Steam to load the updated Steam interface.")
                else:
                    message = f"LegacyAchievements updated to v{version}. Restart Steam to use the new version."
                result = {"status": "updated", "version": version,
                          "watcher_restarted": restarted, "message": message}
            safe_log(result["message"])
        return result
    except Cancelled as exc:
        result = {"status": "cancelled", "error": str(exc)}
        safe_log(f"Plugin update cancelled: {exc}")
        return result
    except Exception as exc:
        if isinstance(exc, urllib.error.HTTPError):
            reason = f"HTTP {exc.code}"
        elif isinstance(exc, PermissionError):
            reason = f"file is locked or not writable: {exc.filename or 'unknown file'}"
        elif isinstance(exc, (ValueError, RuntimeError, TimeoutError)):
            reason = str(exc)
        else:
            reason = f"{type(exc).__name__}: {exc}"
        status = "deferred" if isinstance(exc, PermissionError) else "error"
        result = {"status": status, "error": reason}
        safe_log(f"Plugin update check skipped ({reason}). Will try again on the next Steam startup.")
        return result
    finally:
        with contextlib.suppress(Exception):
            record_state(result, root, checked=checked)


def run_startup(root: Path = PLUGIN_ROOT, session: str | None = None,
                watcher_starting: bool = False, config: Path | None = None) -> dict:
    root = Path(root).resolve()
    try:
        with update_lock(wait=30.0) as acquired:
            if not acquired:
                default_log("Another plugin update check is already running; skipping this check.")
                return {"status": "busy"}
            controller = WatcherController(root, session=session, watcher_starting=watcher_starting)
            if controller.cancelled():
                return {"status": "cancelled"}
            if not (root / ".git").exists() and (transaction_dir(root) / "journal.json").exists():
                try:
                    controller.stop()
                    recover(root)
                finally:
                    controller.end()
                    controller.restart()
                # Recovery controller has already restarted the watcher.
                controller = WatcherController(root, session=session)
            try:
                cfg = load_config(root, config)
            except ValueError as exc:
                result = {"status": "error", "error": str(exc)}
                default_log(f"Plugin update check skipped ({exc}).")
                record_state(result, root)
                return result
            default_log("Checking GitHub Releases for a LegacyAchievements update.")
            result = check_for_update(cfg, log=default_log, root=root, controller=controller,
                                      refresh_config=lambda: load_config(root, config))
            default_log(f"Plugin update status: {result.get('status')}.")
            return result
    except Exception as exc:
        default_log(f"Plugin updater failed ({type(exc).__name__}: {exc}).")
        result = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
        with contextlib.suppress(Exception):
            record_state(result, root)
        return result


def launch_from_watcher(root: Path = PLUGIN_ROOT, config: str = "") -> None:
    """Fallback for manually started watchers; Millennium starts its own updater."""
    args = [python_executable(), "-B", str(Path(root) / "watcher" / "plugin_updater.py"), "--startup"]
    if config:
        args += ["--config", config]
    session = None
    with contextlib.suppress(OSError):
        session = (user_data_dir() / "updater.session").read_text(encoding="utf-8").strip()
    if session:
        args += ["--session", session]
    spawn_hidden(args, cwd=Path(root))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="LegacyAchievements startup updater")
    parser.add_argument("--startup", action="store_true")
    parser.add_argument("--session", default=None)
    parser.add_argument("--watcher-starting", action="store_true")
    parser.add_argument("--config", default="")
    args = parser.parse_args(argv)
    # Avoid holding the plugin directory as the process working directory on Windows.
    with contextlib.suppress(OSError):
        os.chdir(tempfile.gettempdir())
    run_startup(session=args.session, watcher_starting=args.watcher_starting,
                config=Path(args.config) if args.config else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
