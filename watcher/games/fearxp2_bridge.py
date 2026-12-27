"""F.E.A.R.: Perseus Mandate (Steam AppID 21120) winmm.dll live bridge discovery, installation, and state parsing."""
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
APPID = 21120
ROOT = Path(__file__).resolve().parents[2]
BRIDGE_MARKER = b"LegacyAchievements:fearxp2_winmm_bridge:v1"
INSTALL_MARKER = ".legacyachievements-fearxp2-winmm.json"
LIVE_FORMAT = "legacyachievements-fearxp2-live-v1"
MAX_STATE_BYTES = 4 * 1024 * 1024


def live_state_path() -> Path:
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "fearxp2_live_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "fearxp2_live_state.json"


def parse_live_state_doc(raw: bytes | str) -> dict[str, Any] | None:
    """Parse fearxp2_live_state.json and return validated dict, or None if invalid."""
    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8-sig")
        elif isinstance(raw, str):
            raw = raw.lstrip("\ufeff")
        doc = json.loads(raw)
    except (UnicodeError, ValueError, TypeError):
        return None
    if not isinstance(doc, dict):
        return None
    if "appid" in doc and (type(doc["appid"]) is not int or doc["appid"] != APPID):
        return None
    if "bridge" in doc and doc["bridge"] != "fearxp2_winmm_bridge":
        return None
    if "version" in doc and (type(doc["version"]) is not int or doc["version"] != 1):
        return None
    for key in ("bonus_completed", "bonus_completed_extreme"):
        if key in doc and doc[key] is not None and not isinstance(doc[key], list):
            return None
    for key in ("weapon_kills", "level_exit_remaining_hostiles", "hooks"):
        if key in doc and doc[key] is not None and not isinstance(doc[key], dict):
            return None
    if doc.get("world") is not None and not isinstance(doc["world"], str):
        return None
    return doc


def read_live_state_doc(path: Path) -> dict[str, Any] | None:
    try:
        with Path(path).open("rb") as f:
            raw = f.read(MAX_STATE_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_STATE_BYTES:
        return None
    return parse_live_state_doc(raw)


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
        return bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)
    except FileNotFoundError:
        return False


def _exe_in(folder: Path) -> Path | None:
    direct = folder / "FEARXP2.exe"
    if direct.is_file():
        return direct
    try:
        for p in folder.iterdir():
            if p.name.lower() == "fearxp2.exe" and p.is_file():
                return p
    except OSError:
        pass
    return None


def _is_fearxp2_dir(folder: Path) -> bool:
    return _exe_in(folder) is not None


def _steam_libraries() -> list[Path]:
    roots: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            for hive, sub, key in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, sub) as k:
                        val, _ = winreg.QueryValueEx(k, key)
                        if isinstance(val, str) and val.strip():
                            roots.append(Path(val.strip()))
                except OSError:
                    pass
        except Exception:
            pass
    for p in (
        Path(r"C:\Program Files (x86)\Steam"),
        Path(r"C:\Program Files\Steam"),
        Path(r"D:\Steam"),
        Path(r"E:\Steam"),
        Path(r"D:\SteamLibrary"),
        Path(r"E:\SteamLibrary"),
    ):
        roots.append(p)

    libs: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        key = str(p).lower()
        if key not in seen and p.is_dir():
            seen.add(key)
            libs.append(p)

    for root in roots:
        add(root)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                text = vdf.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    add(Path(m.group(1).replace("\\\\", "\\")))
            except OSError:
                pass
    return libs


def discover_game_dirs(extra_dirs: list[str] | None = None) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        if not p.is_dir() or not _is_fearxp2_dir(p):
            return
        key = str(p.resolve()).lower()
        if key not in seen:
            seen.add(key)
            out.append(p)

    for raw in extra_dirs or []:
        if raw:
            add(Path(raw))
    for lib in _steam_libraries():
        common = lib / "steamapps" / "common"
        for rel in (
            Path("FEAR Ultimate Shooter Edition") / "FEARXP2",
            Path("F.E.A.R.") / "FEARXP2",
            Path("FEAR") / "FEARXP2",
            Path("FEAR Perseus Mandate"),
            Path("F.E.A.R. Perseus Mandate"),
            Path("FEARXP2"),
        ):
            add(common / rel)
    return out


def _fearxp2_running() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import subprocess
        res = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq FEARXP2.exe", "/NH"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return "fearxp2.exe" in (res.stdout or "").lower()
    except Exception:
        return False


def install_bridge(
    game_dir: Path,
    source: Path | None = None,
    running: bool | None = None,
) -> str:
    """Install winmm.dll beside FEARXP2.exe without touching EchoPatch dinput8.dll or any foreign winmm.dll."""
    folder = Path(game_dir)
    if not _is_fearxp2_dir(folder):
        return "not-game-dir"
    src = Path(source) if source is not None else ROOT / "extras" / "fearxp2_winmm_bridge.dll"
    if not src.is_file():
        return "missing-source"
    dll_bytes = src.read_bytes()
    if BRIDGE_MARKER not in dll_bytes:
        return "invalid-source"
    target = folder / "winmm.dll"
    if _is_link(target):
        return "refused-link"
    is_running = _fearxp2_running() if running is None else bool(running)
    if target.exists():
        try:
            existing = target.read_bytes()
        except OSError:
            return "busy"
        if existing == dll_bytes:
            return "up-to-date"
        if BRIDGE_MARKER not in existing:
            return "foreign-winmm"
        if is_running:
            return "deferred-running"
    elif is_running:
        return "deferred-running"
    try:
        _atomic_write(target, dll_bytes)
        marker_doc = {
            "appid": APPID,
            "bridge": "fearxp2_winmm_bridge",
            "dll": "winmm.dll",
            "sha256": _sha(dll_bytes),
        }
        _atomic_write(folder / INSTALL_MARKER, (json.dumps(marker_doc, indent=2) + "\n").encode("utf-8"))
        return "installed"
    except OSError:
        return "write-failed"
