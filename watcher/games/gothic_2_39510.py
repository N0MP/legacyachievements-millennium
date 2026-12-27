"""Gothic II: Gold Edition (Steam 39510) save adapter for LegacyAchievements.

Reads a Gothic II save slot (SAVEDAT.SAV plus the current world .SAV) and
evaluates the verified save triggers. Loading a save only reports the state
that is already present; the central save-protection guard turns that into a
session baseline and awards only incomplete -> complete transitions.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE / "gothic2") not in sys.path:
    sys.path.insert(0, str(HERE / "gothic2"))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from zen_binsafe import savedat_symbols  # noqa: E402
from world_hero import read_hero  # noqa: E402

APPID = 39510
LOG_SUCCESS = 2
GIL_PAL, GIL_MIL = 1, 2
GIL_KDF, GIL_NOV = 4, 5
GIL_DJG, GIL_SLD = 6, 7
GIL_PIR = 13


def _catalog_path() -> Path:
    for candidate in (
        HERE.parents[1] / "data" / "39510.json",
        HERE / "data" / "39510.json",
        HERE / "39510.json",
    ):
        if candidate.is_file():
            return candidate
    return HERE / "data" / "39510.json"


def load_catalog() -> dict[str, Any]:
    return json.loads(_catalog_path().read_text(encoding="utf-8"))


def _load_rules() -> tuple[tuple[str, ...], dict[str, dict[str, Any]], dict[str, str]]:
    doc = load_catalog()
    slugs = []
    rules = {}
    titles = {}
    for item in doc["achievements"]:
        slugs.append(item["slug"])
        rules[item["slug"]] = item["trigger_rule"]
        titles[item["slug"]] = item["title"]
    return tuple(slugs), rules, titles


ALL_SLUGS, RULES, TITLES = _load_rules()


def _slot_dir(path: Path) -> Path:
    path = Path(path)
    if path.is_dir():
        return path
    return path.parent


def _world_name(slot: Path) -> str | None:
    info = slot / "SAVEINFO.SAV"
    if not info.is_file():
        return None
    text = info.read_text("latin1", errors="replace")
    match = re.search(r"WorldName=string:(.*)", text)
    if not match:
        return None
    return match.group(1).strip()


def _scalar(values: Any) -> int | None:
    if values is None:
        return None
    if isinstance(values, list):
        if not values or values[0] is None:
            return None
        try:
            return int(values[0])
        except (TypeError, ValueError):
            return None
    try:
        return int(values)
    except (TypeError, ValueError):
        return None


def _array(values: Any) -> list[int]:
    if not isinstance(values, list):
        return []
    out = []
    for value in values:
        try:
            out.append(int(value))
        except (TypeError, ValueError):
            out.append(0)
    return out


def parse_save_path(path: str | Path) -> dict[str, Any] | None:
    """Parse a Gothic II save slot directory or a file inside it."""
    try:
        slot = _slot_dir(Path(path))
        savedat = slot / "SAVEDAT.SAV"
        if not savedat.is_file():
            # Allow callers to pass SAVEDAT.SAV directly.
            if Path(path).is_file() and Path(path).name.upper() == "SAVEDAT.SAV":
                savedat = Path(path)
                slot = savedat.parent
            else:
                return None
        symbols = savedat_symbols(savedat)
        world = _world_name(slot)
        hero = None
        if world:
            world_path = slot / f"{world}.SAV"
            if world_path.is_file():
                hero = read_hero(world_path.read_bytes())
        inventory = dict(hero.get("inventory") or {}) if hero else {}
        gold = int(hero.get("gold") or inventory.get("ITMI_GOLD") or 0) if hero else 0
        guild = int(hero["guild"]) if hero and hero.get("guild") is not None else None
        return {
            "kind": "gothic2_slot",
            "slot": str(slot),
            "world": world,
            "symbols": symbols,
            "hero_found": hero is not None,
            "guild": guild,
            "gold": gold,
            "inventory": inventory,
            "addon": any("ADDON" in name for name in symbols),
        }
    except (OSError, ValueError, IndexError, KeyError, struct_error()):
        return None


def struct_error():
    import struct
    return struct.error


def _sym(parsed: dict[str, Any], name: str) -> Any:
    return (parsed.get("symbols") or {}).get(name.upper())


def _cmp(actual: int | None, op: str, expected: Any) -> bool:
    if actual is None:
        return False
    if op == "==":
        return actual == expected
    if op == ">=":
        return actual >= expected
    if op == "in":
        return actual in expected
    if op == ">":
        return actual > expected
    return False


def match_rule(rule: dict[str, Any], parsed: dict[str, Any]) -> bool:
    if "any" in rule:
        return any(match_rule(part, parsed) for part in rule["any"])
    if "all" in rule:
        return all(match_rule(part, parsed) for part in rule["all"])
    if "world" in rule:
        return str(parsed.get("world") or "").upper() == str(rule["world"]).upper()
    if "inventory_any" in rule:
        inv = parsed.get("inventory") or {}
        return any(int(inv.get(name, 0) or 0) > 0 for name in rule["inventory_any"])
    if "hero" in rule:
        field = rule["hero"]
        actual = parsed.get(field)
        if actual is None:
            return False
        return _cmp(int(actual), rule.get("op", "=="), rule.get("value"))
    if "symbol" in rule:
        values = _sym(parsed, rule["symbol"])
        if rule.get("op") == "all_nonzero":
            arr = _array(values)
            indices = rule.get("indices") or []
            if not indices or any(i < 0 or i >= len(arr) for i in indices):
                return False
            return all(arr[i] != 0 for i in indices)
        return _cmp(_scalar(values), rule.get("op", "=="), rule.get("value"))
    return False


def evaluate_parsed(parsed: dict[str, Any] | None) -> dict[str, bool]:
    if not parsed:
        return {slug: False for slug in ALL_SLUGS}
    return {slug: bool(match_rule(RULES[slug], parsed)) for slug in ALL_SLUGS}


def evaluate_save_unlocks(parsed: dict[str, Any] | None) -> list[tuple[str, str]]:
    state = evaluate_parsed(parsed)
    return [(slug, TITLES[slug]) for slug in ALL_SLUGS if state[slug]]


def slot_fingerprint(path: str | Path) -> str:
    slot = _slot_dir(Path(path))
    digest = hashlib.sha256()
    names = ["SAVEDAT.SAV", "SAVEINFO.SAV"]
    world = _world_name(slot)
    if world:
        names.append(f"{world}.SAV")
    for name in names:
        file = slot / name
        digest.update(name.encode())
        try:
            digest.update(hashlib.sha256(file.read_bytes()).digest())
        except OSError:
            digest.update(b"missing")
    return digest.hexdigest()


class Gothic2Adapter:
    appid = APPID
    title = "Gothic II: Gold Edition"
    short_name = "Gothic II"
    process_names = ("gothic2.exe",)
    default_test_slug = "guardian_of_the_law"
    detection_status = "verified"

    def __init__(self, state_path: str | Path | None = None) -> None:
        self.catalog = {item["slug"]: item for item in load_catalog()["achievements"]}
        self.state_path = Path(state_path) if state_path else None

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out: list[Path] = []
        seen: set[str] = set()

        def add(p: Path) -> None:
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                out.append(p)

        for raw in extra_dirs or []:
            add(Path(os.path.expandvars(str(raw))))
        home = Path.home()
        for candidate in (
            home / "Documents" / "Gothic II" / "Saves",
            home / "Documents" / "Gothic II - Night of the Raven" / "Saves",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam" / "steamapps" / "common" / "Gothic II" / "Saves",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam" / "steamapps" / "common" / "Gothic II Gold" / "Saves",
        ):
            add(candidate)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[tuple[float, Path]] = []
        seen: set[str] = set()
        for directory in self.save_dirs(extra_dirs):
            if not directory.is_dir():
                continue
            for savedat in directory.glob("*/SAVEDAT.SAV"):
                key = str(savedat).lower()
                if key in seen:
                    continue
                seen.add(key)
                try:
                    found.append((savedat.stat().st_mtime, savedat))
                except OSError:
                    continue
        found.sort(key=lambda item: item[0], reverse=True)
        return [path for _, path in found]

    def parse_save_path(self, path: Path, data: bytes | None = None) -> dict[str, Any] | None:
        return parse_save_path(path)

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        # Gothic II slots are directories; raw SAVEDAT bytes alone do not include the world.
        return None

    def save_fingerprint(self, path: Path) -> str:
        return slot_fingerprint(path)

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        return evaluate_save_unlocks(parsed)

    def format_save(self, parsed: dict[str, Any]) -> str:
        unlocked = [slug for slug, _ in evaluate_save_unlocks(parsed)]
        world = parsed.get("world") or "?"
        return f"Gothic II {world}: {len(unlocked)}/{len(ALL_SLUGS)} verified achievements present"
