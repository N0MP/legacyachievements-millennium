"""LEGO Indiana Jones: The Original Adventures live bridge discovery, installation, and state parsing."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

LOG = logging.getLogger(__name__)
APPID = 32330
ROOT = Path(__file__).resolve().parents[2]
BRIDGE_MARKER = b"LegacyAchievements:lindy_dinput8_bridge:v1"
INSTALL_MARKER = ".legacyachievements-lindy-dinput8.json"
LIVE_FORMAT = "legacyachievements-lindy-live-v1"
TIMESTAMP = 0x4821C8D7
MAX_STATE_BYTES = 4 * 1024 * 1024


def live_state_path() -> Path:
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "lindy_live_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "lindy_live_state.json"


def parse_live_state(raw: bytes | str, known: Any) -> list[str] | None:
    """Return known unlocked slugs, or None if the document is invalid or incomplete."""
    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8-sig")
        elif isinstance(raw, str):
            raw = raw.lstrip("\ufeff")
        doc = json.loads(raw)
    except (UnicodeError, ValueError, TypeError):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("unlocked"), list):
        return None
    if "appid" in doc and (type(doc["appid"]) is not int or doc["appid"] != APPID):
        return None
    if "format" in doc and doc["format"] != LIVE_FORMAT:
        return None
    out: list[str] = []
    for slug in doc["unlocked"]:
        if isinstance(slug, str) and slug in known and slug not in out:
            out.append(slug)
    return out


def read_live_state(path: Path, known: Any) -> list[str] | None:
    try:
        with Path(path).open("rb") as f:
            raw = f.read(MAX_STATE_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_STATE_BYTES:
        return None
    return parse_live_state(raw, known)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".legacyachievements-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def _is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    try:
        # Windows junctions and other reparse points.
        return bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)
    except FileNotFoundError:
        return False


def _exe_in(folder: Path) -> Path | None:
    direct = folder / "LEGOIndy.exe"
    if direct.is_file():
        return direct
    try:
        for p in folder.iterdir():
            if p.name.lower() == "legoindy.exe" and p.is_file():
                return p
    except OSError:
        pass
    return None


def _processes() -> list[int]:
    if sys.platform != "win32":
        return []
    from . import _running_process_ids
    return _running_process_ids("LEGOIndy.exe")


def discover_game_dirs(roots: list[Path] | None = None) -> list[Path]:
    from .farcry_13520 import steam_roots

    libraries = [Path(p) for p in (steam_roots() if roots is None else roots)]
    for root in list(libraries):
        try:
            text = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', text):
            libraries.append(Path(m.group(1).replace("\\\\", "\\")))

    candidates: list[Path] = []
    for lib in libraries:
        names = ["LEGO Indiana Jones The Original Adventures", "LEGO Indiana Jones",
                 "LEGO Indiana Jones - The Original Adventures",
                 "LEGO Indiana Jones: The Original Adventures", "LEGOIndy"]
        try:
            text = (lib / "steamapps" / f"appmanifest_{APPID}.acf").read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'"installdir"\s+"([^"]+)"', text, re.IGNORECASE)
            if m:
                names.insert(0, m.group(1))
        except OSError:
            pass
        for name in names:
            if name in (".", "..") or "/" in name or "\\" in name:
                continue
            game = lib / "steamapps" / "common" / name
            candidates.extend([game, game / "PC", game / "bin"])

    if roots is None and sys.platform == "win32":
        try:
            from .syberia2_46510 import _modules
            for pid in _processes():
                exe = (_modules(int(pid)).get("legoindy.exe") or {}).get("path")
                if exe:
                    candidates.append(Path(exe).parent)
        except Exception as exc:
            LOG.debug("Could not locate running LEGO Indiana Jones process: %s", exc)

    out: dict[str, Path] = {}
    for folder in candidates:
        if _exe_in(folder) is not None:
            key = os.path.normcase(str(folder.resolve())).lower()
            out.setdefault(key, folder)
    return list(out.values())


def install_bridge(game_dir: Path | str, source: Path | str | None = None, running: bool = False) -> str:
    """Install beside LEGOIndy.exe without replacing another mod's dinput8.dll."""
    from .farcry2_19900 import pe_timestamp

    folder = Path(game_dir)
    exe = _exe_in(folder)
    src = Path(source) if source is not None else ROOT / "extras" / "lindy_dinput8_bridge.dll"
    target = folder / "dinput8.dll"
    record_path = folder / INSTALL_MARKER
    if exe is None or not src.is_file():
        return "missing"
    try:
        with exe.open("rb") as f:
            if pe_timestamp(f.read(8192)) != TIMESTAMP:
                return "unsupported"
        new = src.read_bytes()
        if BRIDGE_MARKER not in new:
            return "invalid_bridge"

        # Preserve any existing dinput8.dll, including differently cased names.
        for p in folder.iterdir():
            if p.name.lower() == "dinput8.dll":
                target = p
                break
        if _is_link(target):
            return "conflict"

        def record() -> None:
            if _is_link(record_path):
                return
            try:
                data = {"owner": "LegacyAchievements", "appid": APPID, "sha256": _sha(new)}
                _atomic_write(record_path, (json.dumps(data, indent=2) + "\n").encode("utf-8"))
            except OSError as exc:
                LOG.warning("Could not record LEGO Indiana Jones bridge installation: %s", exc)

        if target.exists():
            if not target.is_file():
                return "conflict"
            old = target.read_bytes()
            # Only this game's LegacyAchievements bridge may be replaced.
            if BRIDGE_MARKER not in old:
                return "conflict"
            if old == new:
                return "current"
            if running:
                return "deferred"
            backup = folder / "dinput8.dll.legacyachievements.bak"
            if _is_link(backup):
                return "conflict"
            _atomic_write(backup, old)
            if _is_link(target) or target.read_bytes() != old:
                return "conflict"
            _atomic_write(target, new)
            record()
            return "updated"

        fd, tmp = tempfile.mkstemp(dir=str(folder), prefix=".legacyachievements-", suffix=".tmp")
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
        record()
        return "installed"
    except OSError as exc:
        LOG.warning("LEGO Indiana Jones bridge installation skipped: %s", exc)
        return "error"
