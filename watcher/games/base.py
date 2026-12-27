"""Base interface and binary inspection helpers for LegacyAchievements game adapters."""

from __future__ import annotations

import hashlib
import os
import re
import struct
import sys
from pathlib import Path
from typing import Any


def _windows_env_dirs() -> tuple[str, str]:
    appdata = os.environ.get("APPDATA", "")
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    return appdata, local_appdata


def find_steam_userdata_dirs(appid: int, steam_dirs: list[Path] | None = None) -> list[Path]:
    """Return any existing Steam userdata/<uid>/<appid>/remote directories."""
    out: list[Path] = []
    seen: set[str] = set()
    candidates = list(steam_dirs or [])
    if not candidates and sys.platform == "win32":
        for root in (
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Steam",
        ):
            if root.is_dir():
                candidates.append(root)
    for steam_root in candidates:
        ud = steam_root / "userdata"
        if not ud.is_dir():
            continue
        try:
            for user_dir in sorted(ud.iterdir()):
                if not user_dir.is_dir():
                    continue
                for sub in (user_dir / str(appid) / "remote", user_dir / str(appid)):
                    key = str(sub).lower()
                    if sub.is_dir() and key not in seen:
                        seen.add(key)
                        out.append(sub)
        except OSError:
            pass
    return out


def inspect_binary_save(
    data: bytes,
    path_label: str = "<memory>",
    search_studs: int | None = None,
    search_gold_bricks: int | None = None,
) -> dict[str, Any]:
    """Inspect an arbitrary binary save file for structure, strings, and candidate values."""
    size = len(data)
    sha256 = hashlib.sha256(data).hexdigest()
    header_hex = data[:64].hex(" ")
    header_ascii = "".join(chr(b) if 32 <= b < 127 else "." for b in data[:64])

    # Printable ASCII strings (len >= 4)
    ascii_strings: list[dict[str, Any]] = []
    for m in re.finditer(rb"[ -~]{4,64}", data):
        ascii_strings.append({"offset": f"0x{m.start():X}", "text": m.group().decode("ascii", errors="ignore")})
        if len(ascii_strings) >= 40:
            break

    # Candidate completion percentage floats (f32 in 0.1..100.0, 4-byte aligned, reasonable precision)
    pct_candidates: list[dict[str, Any]] = []
    for off in range(0, size - 3, 4):
        val = struct.unpack_from("<f", data, off)[0]
        if 0.1 <= val <= 100.0 and abs(val * 10 - round(val * 10)) < 1e-3:
            pct_candidates.append({"offset": f"0x{off:X}", "f32": round(val, 2)})
            if len(pct_candidates) >= 32:
                break

    stud_matches: list[dict[str, Any]] = []
    if search_studs is not None and search_studs >= 0:
        for off in range(0, size - 3, 4):
            if struct.unpack_from("<I", data, off)[0] == (search_studs & 0xFFFFFFFF):
                stud_matches.append({"offset": f"0x{off:X}", "type": "u32", "value": search_studs})
            if off <= size - 8 and struct.unpack_from("<Q", data, off)[0] == search_studs:
                stud_matches.append({"offset": f"0x{off:X}", "type": "u64", "value": search_studs})
            if len(stud_matches) >= 32:
                break

    gold_matches: list[dict[str, Any]] = []
    if search_gold_bricks is not None and 0 <= search_gold_bricks <= 250:
        for off in range(0, size - 3, 4):
            if struct.unpack_from("<I", data, off)[0] == search_gold_bricks:
                gold_matches.append({"offset": f"0x{off:X}", "type": "u32", "value": search_gold_bricks})
                if len(gold_matches) >= 32:
                    break

    return {
        "path": path_label,
        "size": size,
        "sha256": sha256,
        "header_hex": header_hex,
        "header_ascii": header_ascii,
        "ascii_strings": ascii_strings,
        "candidate_percentages": pct_candidates,
        "stud_matches": stud_matches,
        "gold_brick_matches": gold_matches,
    }


def diff_binary_saves(old: bytes, new: bytes, limit: int = 48) -> dict[str, Any]:
    """Compare two binary save snapshots at byte and 4-byte aligned u32/f32 granularity."""
    common = min(len(old), len(new))
    byte_diffs: list[dict[str, Any]] = []
    for i in range(common):
        if old[i] != new[i]:
            byte_diffs.append({"offset": f"0x{i:X}", "old": f"0x{old[i]:02X}", "new": f"0x{new[i]:02X}"})
            if len(byte_diffs) >= limit:
                break

    word_diffs: list[dict[str, Any]] = []
    for off in range(0, common - 3, 4):
        if old[off : off + 4] != new[off : off + 4]:
            o_u32 = struct.unpack_from("<I", old, off)[0]
            n_u32 = struct.unpack_from("<I", new, off)[0]
            o_f32 = struct.unpack_from("<f", old, off)[0]
            n_f32 = struct.unpack_from("<f", new, off)[0]
            entry: dict[str, Any] = {
                "offset": f"0x{off:X}",
                "old_u32": o_u32,
                "new_u32": n_u32,
                "delta": n_u32 - o_u32,
            }
            if 0.0 <= o_f32 <= 100.0 and 0.0 <= n_f32 <= 100.0:
                entry["old_f32"] = round(o_f32, 3)
                entry["new_f32"] = round(n_f32, 3)
            word_diffs.append(entry)
            if len(word_diffs) >= limit:
                break

    return {
        "old_size": len(old),
        "new_size": len(new),
        "changed_byte_count": sum(1 for i in range(common) if old[i] != new[i]) + abs(len(old) - len(new)),
        "byte_diffs": byte_diffs,
        "word_diffs": word_diffs,
    }


class GameAdapter:
    """Base adapter for a LegacyAchievements-supported game."""

    appid: int = 0
    title: str = ""
    short_name: str = ""
    process_names: tuple[str, ...] = ()
    default_test_slug: str = ""
    catalog: dict[str, dict[str, Any]] = {}
    detection_status: str = "scaffold"

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out: list[Path] = []
        seen: set[str] = set()
        for raw in extra_dirs or []:
            p = Path(os.path.expandvars(str(raw)))
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                out.append(p)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        return []

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        return None

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        return []

    def format_save(self, parsed: dict[str, Any]) -> str:
        return str(parsed)

    def inspect_save(
        self,
        path: Path,
        search_studs: int | None = None,
        search_gold_bricks: int | None = None,
    ) -> dict[str, Any]:
        data = path.read_bytes()
        info = inspect_binary_save(
            data,
            path_label=str(path),
            search_studs=search_studs,
            search_gold_bricks=search_gold_bricks,
        )
        parsed = self.parse_save(data)
        if parsed is not None:
            info["parsed_summary"] = self.format_save(parsed)
        return info
