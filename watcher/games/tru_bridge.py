"""Install, remove, and read the Tomb Raider: Underworld WINMM bridge."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any

APPID = 8140
BRIDGE_MARKER = b"LegacyAchievements:tru_winmm_bridge:v1"
SUPPORTED_SHA256 = "d554ee8bd38985f08092c8a0d0f7192b0ac583b38d93083326901cae0d1f8507"
SUPPORTED_PE_TIMESTAMP = 0x4947E5D6
SUPPORTED_PE_IMAGE_SIZE = 0x00E8A000
MAX_STATE_BYTES = 1024 * 1024

_LOG = logging.getLogger("legacyachievements.tru_bridge")


def live_state_path() -> Path:
    local = os.environ.get("LOCALAPPDATA", "").strip()
    root = Path(local) if local else Path(os.environ.get("XDG_DATA_HOME", "").strip() or Path.home() / ".local" / "share")
    return root / "LegacyAchievements" / "tru_live_state.json"


def _is_supported_tru_exe(data: bytes) -> tuple[bool, str]:
    sha = hashlib.sha256(data).hexdigest()
    if sha == SUPPORTED_SHA256:
        return True, f"sha256={sha[:12]}"
    if len(data) >= 0x200 and data[:2] == b"MZ":
        lfanew = struct.unpack_from("<I", data, 0x3C)[0]
        if 0 < lfanew <= 0x1000 and lfanew + 0x60 <= len(data) and data[lfanew : lfanew + 4] == b"PE\x00\x00":
            machine = struct.unpack_from("<H", data, lfanew + 4)[0]
            timestamp = struct.unpack_from("<I", data, lfanew + 8)[0]
            opt_magic = struct.unpack_from("<H", data, lfanew + 24)[0]
            image_size = struct.unpack_from("<I", data, lfanew + 24 + 56)[0]
            if (
                machine == 0x014C
                and opt_magic == 0x010B
                and timestamp == SUPPORTED_PE_TIMESTAMP
                and image_size == SUPPORTED_PE_IMAGE_SIZE
            ):
                return True, f"pe_timestamp=0x{timestamp:08x},image_size=0x{image_size:08x},sha256={sha[:12]}"
            return False, (
                f"machine=0x{machine:04x},timestamp=0x{timestamp:08x},"
                f"image_size=0x{image_size:08x},sha256={sha[:12]}"
            )
    return False, f"not_pe_or_short(len={len(data)},sha256={sha[:12]})"


def read_live_state_doc(path: Path | None = None) -> dict[str, Any] | None:
    try:
        with Path(path or live_state_path()).open("rb") as f:
            raw = f.read(MAX_STATE_BYTES + 1)
        if len(raw) > MAX_STATE_BYTES:
            return None
        doc = json.loads(raw.decode("utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    if type(doc.get("appid")) is not int or doc["appid"] != APPID:
        return None
    if doc.get("bridge") != "tru_winmm_bridge" or type(doc.get("version")) is not int or doc["version"] != 1:
        return None
    unlocked = doc.get("unlocked")
    if not isinstance(unlocked, list) or any(not isinstance(x, str) for x in unlocked):
        return None
    if doc.get("status") not in ("starting", "active", "disabled"):
        return None
    if type(doc.get("pid")) is not int or doc["pid"] <= 0:
        return None
    state = doc.get("state")
    if state is not None:
        if not isinstance(state, dict):
            return None
        for key, limit in (("treasures_total", 179), ("relics_total", 6),
                           ("progress_mask", 0xFFFFFFFF), ("progress_mask_hi", 0xFFFFFFFF),
                           ("difficulty_assists", 0xFFFFFFFF)):
            v = state.get(key)
            if type(v) is not int or not 0 <= v <= limit:
                return None
        if not isinstance(state.get("level"), str) or type(state.get("is_hardest_settings")) is not bool:
            return None
    counts = doc.get("challenge_counts")
    if counts is not None:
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
        game = lib / "steamapps" / "common" / "Tomb Raider Underworld"
        key = str(game).lower()
        if key not in seen and _child(game, "tru.exe"):
            seen.add(key)
            out.append(game)
    return out


def _game_dir(game_dir: str | Path | None) -> Path:
    if game_dir is None:
        found = discover_game_dirs()
        if not found:
            raise FileNotFoundError("Tomb Raider: Underworld installation not found")
        return found[0]
    p = Path(game_dir)
    return p.parent if p.name.lower() == "tru.exe" else p


def _source() -> Path:
    here = Path(__file__).resolve().parent
    candidates = [here / "tru_winmm_bridge.dll"]
    # watcher/games -> plugin root extras (also accept a sibling extras directory).
    for depth in (2, 1):
        if len(here.parents) > depth:
            candidates.append(here.parents[depth] / "extras" / "tru_winmm_bridge.dll")
    for p in candidates:
        if p.is_file():
            return p
    raise FileNotFoundError(f"tru_winmm_bridge.dll not found in {[str(c) for c in candidates]}")


def _owned(p: Path) -> bool:
    if _is_link(p) or not p.is_file():
        return False
    try:
        return BRIDGE_MARKER in p.read_bytes()
    except OSError:
        return False


def install_bridge(game_dir: str | Path | None = None, source: str | Path | None = None) -> Path:
    game = _game_dir(game_dir)
    exe = _child(game, "tru.exe")
    if exe is None or not exe.is_file():
        raise FileNotFoundError(f"tru.exe not found in {game}")
    ok_exe, detail = _is_supported_tru_exe(exe.read_bytes())
    if not ok_exe:
        raise RuntimeError(f"Unsupported tru.exe ({detail}); bridge was not installed")
    src = Path(source) if source is not None else _source()
    data = src.read_bytes()
    if data[:2] != b"MZ" or BRIDGE_MARKER not in data:
        raise RuntimeError(f"Source is not the LegacyAchievements Underworld bridge: {src}")
    dest = _child(game, "winmm.dll") or game / "winmm.dll"
    if dest.exists() or _is_link(dest):
        if not _owned(dest):
            raise FileExistsError(f"Refusing to overwrite another mod's file: {dest}")
        if dest.read_bytes() == data:
            _LOG.info("TRU bridge already up to date at %s (%s)", dest, detail)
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
    _LOG.info("Installed TRU bridge to %s (%d bytes, %s)", dest, len(data), detail)
    return dest


def uninstall_bridge(game_dir: str | Path | None = None) -> bool:
    game = _game_dir(game_dir)
    dest = _child(game, "winmm.dll")
    if dest is None:
        return False
    if not _owned(dest):
        raise FileExistsError(f"Refusing to remove another mod's file: {dest}")
    dest.unlink()
    _LOG.info("Uninstalled TRU bridge from %s", dest)
    return True


def ensure_bridge(game_dir: str | Path | None = None) -> Path | None:
    """Install before launch; leave conflicting mods untouched and log outcome."""
    try:
        dest = install_bridge(game_dir)
        return dest
    except (OSError, RuntimeError) as exc:
        _LOG.warning("TRU bridge install skipped/failed (game_dir=%s): %s", game_dir, exc)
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
