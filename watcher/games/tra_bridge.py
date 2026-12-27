"""Install, remove, and read the Tomb Raider: Anniversary WINMM bridge."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
import sys
import tempfile
from pathlib import Path
from typing import Any

APPID = 8000
BRIDGE_MARKER = b"LegacyAchievements:tra_winmm_bridge:v1"
SUPPORTED_SHA256 = "7461663a67bc3b9e7324afbd1e0ac8d4e092bd7083ddf147231a42a790814b0e"
MAX_STATE_BYTES = 1024 * 1024


def live_state_path() -> Path:
    local = os.environ.get("LOCALAPPDATA", "").strip()
    root = Path(local) if local else Path(os.environ.get("XDG_DATA_HOME", "").strip() or Path.home() / ".local" / "share")
    return root / "LegacyAchievements" / "tra_live_state.json"


SLUGS = (
    "croft_manor", "weapon_master_iii", "weapon_master_i", "weapon_master_ii",
    "peruvian_tomb_raider", "greek_tomb_raider", "egyptian_tomb_raider", "lost_island_tomb_raider",
    "easy_game", "medium_game", "hard_game",
    "croft_manor_speed_run", "peruvian_speed_run", "greek_speed_run", "egyptian_speed_run", "lost_island_speed_run",    "iron_raider_peru",
    "iron_raider_greece",
    "iron_raider_egypt",
    "iron_raider_lost_island",
    "slayer_ii",
    "slayer_iii",
    "slayer_iv",
    "central_shaft_survivor",
)
PROFILE_BYTES = 0x34C
_HEX = set("0123456789abcdefABCDEF")


def _read_shared_windows(path: Path) -> bytes:
    """Open the live file without preventing the bridge from replacing it."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel32.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    close = kernel32.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    # GENERIC_READ; FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE; OPEN_EXISTING
    handle = create(str(path), 0x80000000, 0x1 | 0x2 | 0x4, None, 3, 0x80, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        close(handle)
        raise
    with os.fdopen(fd, "rb") as f:
        return f.read(MAX_STATE_BYTES + 1)


def _read_live_bytes(path: Path) -> bytes:
    for attempt in range(5):
        try:
            if sys.platform == "win32":
                return _read_shared_windows(path)
            with path.open("rb") as f:
                return f.read(MAX_STATE_BYTES + 1)
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.002)
    raise OSError("Unable to read live state")


def read_live_state_doc(path: Path | None = None) -> dict[str, Any] | None:
    """Read and validate tra_live_state.json exactly as tra_winmm_bridge.cpp writes it."""
    try:
        raw = _read_live_bytes(Path(path or live_state_path()))
        if len(raw) > MAX_STATE_BYTES:
            return None
        doc = json.loads(raw.decode("utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    if type(doc.get("appid")) is not int or doc["appid"] != APPID:
        return None
    if doc.get("bridge") != "tra_winmm_bridge" or type(doc.get("version")) is not int or doc["version"] != 1:
        return None
    if type(doc.get("pid")) is not int or doc["pid"] <= 0:
        return None
    for key in ("session", "updated_at_ms"):
        if type(doc.get(key)) is not int or doc[key] < 0:
            return None
    if doc.get("status") not in ("starting", "active", "disabled"):
        return None
    hooks = doc.get("hooks")
    if not isinstance(hooks, dict) or any(type(hooks.get(k)) is not bool for k in ("profile", "weapons", "diagnostics")):
        return None
    if "challenges" in hooks and type(hooks["challenges"]) is not bool:
        return None
    unlocked = doc.get("unlocked")
    if not isinstance(unlocked, list) or any(not isinstance(x, str) for x in unlocked):
        return None
    profile_hex = doc.get("profile_hex")
    if profile_hex is not None:
        if (not isinstance(profile_hex, str) or len(profile_hex) != PROFILE_BYTES * 2
                or any(c not in _HEX for c in profile_hex)):
            return None
    weapons = doc.get("weapons")
    if weapons is not None:
        if not isinstance(weapons, dict):
            return None
        if any(type(weapons.get(k)) is not bool for k in ("has_magnums", "has_uzis", "has_shotgun")):
            return None
    diag = doc.get("diagnostics")
    if not isinstance(diag, dict):
        return None
    region = diag.get("region")
    if region is not None and type(region) is not int:
        return None
    if not isinstance(diag.get("area"), str):
        return None
    for key in ("dead", "super_action"):
        if diag.get(key) is not None and type(diag.get(key)) is not bool:
            return None
    for key in ("observed_deaths", "observed_super_actions"):
        if type(diag.get(key)) is not int or diag[key] < 0:
            return None
    # Optional fields added in v0.44.0; older v1 bridge documents remain valid.
    if diag.get("level") is not None and type(diag["level"]) is not int:
        return None
    if "player_area" in diag and not isinstance(diag["player_area"], str):
        return None
    for key in ("restoring", "time_trial", "menu"):
        if diag.get(key) is not None and type(diag[key]) is not bool:
            return None
    if "load_count" in diag and (type(diag["load_count"]) is not int or diag["load_count"] < 0):
        return None
    if "challenge_counts" in doc:
        counts = doc["challenge_counts"]
        if not isinstance(counts, dict) or any(
            not isinstance(k, str) or type(v) is not int or v < 0 for k, v in counts.items()
        ):
            return None
    return doc


def _is_link(p: Path) -> bool:
    try:
        return p.is_symlink() or bool(getattr(p.lstat(), "st_file_attributes", 0) & 0x400)
    except FileNotFoundError:
        return False


def _child(folder: Path, name: str) -> Path | None:
    try:
        for p in folder.iterdir():
            if p.name.lower() == name.lower():
                return p
    except OSError:
        pass
    return None


def discover_game_dirs() -> list[Path]:
    roots: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        for value in ("SteamPath", "InstallPath"):
                            try:
                                roots.append(Path(winreg.QueryValueEx(k, value)[0]))
                            except OSError:
                                pass
                except OSError:
                    pass
        except ImportError:
            pass
    roots.extend(Path(p) for p in (
        r"C:\Program Files (x86)\Steam", r"C:\Steam", r"D:\Steam", r"D:\SteamLibrary",
        r"E:\Steam", r"E:\SteamLibrary", r"F:\Steam", r"F:\SteamLibrary"))
    libs = list(roots)
    for root in roots:
        try:
            text = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            libs.append(Path(m.group(1).replace("\\\\", "\\")))
    out: list[Path] = []
    seen: set[str] = set()
    for lib in libs:
        game = lib / "steamapps" / "common" / "Tomb Raider Anniversary"
        key = str(game).lower()
        if key not in seen and _child(game, "tra.exe"):
            seen.add(key)
            out.append(game)
    return out


def _game_dir(game_dir: str | Path | None) -> Path:
    if game_dir is None:
        found = discover_game_dirs()
        if not found:
            raise FileNotFoundError("Tomb Raider: Anniversary installation not found")
        return found[0]
    p = Path(game_dir)
    return p.parent if p.name.lower() == "tra.exe" else p


def _source() -> Path:
    here = Path(__file__).resolve().parent
    candidates = [here / "tra_winmm_bridge.dll"]
    # watcher/games -> plugin root extras (also accept a sibling extras directory).
    for depth in (2, 1):
        if len(here.parents) > depth:
            candidates.append(here.parents[depth] / "extras" / "tra_winmm_bridge.dll")
    for p in candidates:
        if p.is_file():
            return p
    raise FileNotFoundError("tra_winmm_bridge.dll not found")


def _owned(p: Path) -> bool:
    if _is_link(p) or not p.is_file():
        return False
    try:
        return BRIDGE_MARKER in p.read_bytes()
    except OSError:
        return False


def install_bridge(game_dir: str | Path | None = None, source: str | Path | None = None) -> Path:
    game = _game_dir(game_dir)
    exe = _child(game, "tra.exe")
    if exe is None or not exe.is_file():
        raise FileNotFoundError(f"tra.exe not found in {game}")
    if hashlib.sha256(exe.read_bytes()).hexdigest() != SUPPORTED_SHA256:
        raise RuntimeError("Unsupported tra.exe; bridge was not installed")
    src = Path(source) if source is not None else _source()
    data = src.read_bytes()
    if data[:2] != b"MZ" or BRIDGE_MARKER not in data:
        raise RuntimeError("Source is not the LegacyAchievements Anniversary bridge")
    dest = _child(game, "winmm.dll") or game / "winmm.dll"
    if dest.exists() or _is_link(dest):
        if not _owned(dest):
            raise FileExistsError(f"Refusing to overwrite another mod's file: {dest}")
        if dest.read_bytes() == data:
            return dest
    fd, tmp = tempfile.mkstemp(dir=str(game), prefix=".legacyachievements-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if dest.exists():
            if not _owned(dest):
                raise FileExistsError(f"Refusing to overwrite another mod's file: {dest}")
            os.replace(tmp, dest)
        else:
            # Exclusive creation avoids replacing a file that appeared concurrently.
            with dest.open("xb") as f:
                try:
                    f.write(data)
                except BaseException:
                    f.close()
                    dest.unlink(missing_ok=True)
                    raise
    finally:
        Path(tmp).unlink(missing_ok=True)
    return dest


def uninstall_bridge(game_dir: str | Path | None = None) -> bool:
    game = _game_dir(game_dir)
    dest = _child(game, "winmm.dll")
    if dest is None:
        return False
    if not _owned(dest):
        raise FileExistsError(f"Refusing to remove another mod's file: {dest}")
    dest.unlink()
    return True


def ensure_bridge(game_dir: str | Path | None = None) -> Path | None:
    """Install before launch; leave conflicting mods untouched."""
    try:
        return install_bridge(game_dir)
    except (OSError, RuntimeError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("install", "uninstall"))
    ap.add_argument("game_dir", nargs="?")
    args = ap.parse_args()
    try:
        if args.action == "install":
            print(install_bridge(args.game_dir))
        else:
            print("removed" if uninstall_bridge(args.game_dir) else "not installed")
    except (OSError, RuntimeError) as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
