"""Automatic first-run configuration and local Steam user detection."""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any

import lego_batman_watcher as lb1
import live_sync

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def parse_vdf(text: str) -> dict:
    tokens = []
    pattern = re.compile(r'\s+|//[^\r\n]*|"((?:\\.|[^"\\])*)"|([{}])|([^\s{}"]+)')
    pos = 0
    text = text.lstrip("\ufeff")
    while pos < len(text):
        m = pattern.match(text, pos)
        if not m:
            raise ValueError("invalid VDF")
        pos = m.end()
        if m.group(1) is not None:
            tokens.append(("s", re.sub(r'\\(["\\])', r'\1', m.group(1))))
        elif m.group(2):
            tokens.append((m.group(2), m.group(2)))
        elif m.group(3) is not None:
            tokens.append(("s", m.group(3)))

    index = 0

    def parse(nested: bool) -> dict:
        nonlocal index
        out = {}
        while index < len(tokens):
            kind, value = tokens[index]
            index += 1
            if kind == "}":
                if not nested:
                    raise ValueError("unexpected closing brace")
                return out
            if kind != "s" or index >= len(tokens):
                raise ValueError("invalid VDF entry")
            next_kind, next_value = tokens[index]
            index += 1
            if next_kind == "{":
                out[value] = parse(True)
            elif next_kind == "s":
                out[value] = next_value
            else:
                raise ValueError("invalid VDF value")
        if nested:
            raise ValueError("unterminated VDF")
        return out

    return parse(False)


def steam_candidates() -> list[Path]:
    override = os.environ.get("LEGACYACHIEVEMENTS_STEAM_DIR", "").strip()
    if override:
        return [Path(override)]
    candidates = []
    # Installed layout: <Steam>/millennium/plugins/legacyachievements
    if len(PLUGIN_ROOT.parents) >= 3:
        candidates.append(PLUGIN_ROOT.parents[2])
    try:
        candidates.extend(lb1.steam_install_dirs())
    except Exception:
        pass
    home = Path.home()
    candidates.extend([home / ".steam/steam", home / ".local/share/Steam"])
    return candidates


def select_user(doc: Any) -> dict[str, str] | None:
    if not isinstance(doc, dict):
        return None
    users = next((v for k, v in doc.items() if str(k).lower() == "users"), None)
    if not isinstance(users, dict):
        return None
    valid = []
    for steam_id, info in users.items():
        if re.fullmatch(r"\d{17}", str(steam_id)) and isinstance(info, dict):
            fields = {str(k).lower(): v for k, v in info.items()}
            valid.append((str(steam_id), fields))
    if not valid:
        return None

    chosen = next((u for u in valid if str(u[1].get("mostrecent", "")).lower() in ("1", "true")), None)
    if chosen is None:
        def timestamp(u):
            try:
                return int(u[1].get("timestamp") or 0)
            except (TypeError, ValueError):
                return 0
        chosen = max(valid, key=timestamp)
    steam_id, fields = chosen
    persona = str(fields.get("personaname") or "").strip()
    return {"steam_id": steam_id, "persona_name": persona or steam_id}


def detect_steam_user() -> dict[str, str] | None:
    seen = set()
    for root in steam_candidates():
        path = Path(root) / "config" / "loginusers.vdf"
        key = os.path.normcase(str(path))
        if key in seen:
            continue
        seen.add(key)
        try:
            if path.is_file():
                user = select_user(parse_vdf(path.read_text(encoding="utf-8-sig", errors="replace")))
                if user:
                    return user
        except (OSError, ValueError):
            continue
    return None


def blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def initialize(primary: Path, fallback: Path, defaults: dict, explicit: Path | None = None, log=print) -> Path:
    """Create or complete the config file without replacing saved user values."""
    target = Path(explicit) if explicit else Path(primary)
    source = target
    if not explicit and not target.exists() and Path(fallback).is_file():
        source = Path(fallback)

    saved: dict[str, Any] = {}
    if source.exists():
        try:
            loaded = json.loads(source.read_text(encoding="utf-8-sig"))
            if not isinstance(loaded, dict):
                raise ValueError("config is not an object")
            saved = loaded
        except (OSError, ValueError):
            # Preserve an unreadable file so the user can recover its contents.
            log(f"Could not initialize {source}: existing configuration is unreadable; leaving it unchanged.")
            return target

    result = copy.deepcopy(saved)
    for key, value in defaults.items():
        if key not in result or result[key] is None:
            result[key] = copy.deepcopy(value)

    # Keep compatibility with the setting used by earlier releases.
    if "auto_update" not in saved or saved.get("auto_update") is None:
        if "auto_update_plugin" in saved and saved["auto_update_plugin"] is not None:
            result["auto_update"] = saved["auto_update_plugin"]
    elif "auto_update_plugin" not in saved or saved.get("auto_update_plugin") is None:
        result["auto_update_plugin"] = saved["auto_update"]

    if blank(result.get("site_url")):
        result["site_url"] = defaults["site_url"]

    if blank(result.get("username")) or blank(result.get("steam_id")):
        user = detect_steam_user()
        if user:
            if blank(result.get("steam_id")):
                result["steam_id"] = user["steam_id"]
            if blank(result.get("steam_persona_name")) and str(result.get("steam_id")) == user["steam_id"]:
                result["steam_persona_name"] = user["persona_name"]
            if blank(result.get("username")):
                result["username"] = user["persona_name"]

    # Enable Geometry Wars once for existing installations, including before
    # the game has written its first leaderboard. Later user choices are kept.
    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 8400 in (defaults.get("games") or [])
            and not result.get("geowars_8400_added")):
        if not any(str(g) == "8400" for g in result["games"]):
            result["games"].append(8400)
        result["geowars_8400_added"] = True
    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 24880 in (defaults.get("games") or [])
            and not result.get("saboteur_24880_added")):
        if not any(str(g) == "24880" for g in result["games"]):
            result["games"].append(24880)
        result["saboteur_24880_added"] = True
    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 19900 in (defaults.get("games") or [])
            and not result.get("farcry2_19900_added")):
        if not any(str(g) == "19900" for g in result["games"]):
            result["games"].append(19900)
        result["farcry2_19900_added"] = True
    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 33230 in (defaults.get("games") or [])
            and not result.get("ac2_33230_added")):
        if not any(str(g) == "33230" for g in result["games"]):
            result["games"].append(33230)
        result["ac2_33230_added"] = True

    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 21670 in (defaults.get("games") or [])
            and not result.get("bionic_21670_added")):
        if not any(str(g) == "21670" for g in result["games"]):
            result["games"].append(21670)
        result["bionic_21670_added"] = True

    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 7000 in (defaults.get("games") or [])
            and not result.get("tomb_raider_legend_7000_added")):
        if not any(str(g) == "7000" for g in result["games"]):
            result["games"].append(7000)
        result["tomb_raider_legend_7000_added"] = True

    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 8140 in (defaults.get("games") or [])
            and not result.get("tomb_raider_underworld_8140_added")):
        if not any(str(g) == "8140" for g in result["games"]):
            result["games"].append(8140)
        result["tomb_raider_underworld_8140_added"] = True

    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 8000 in (defaults.get("games") or [])
            and not result.get("tomb_raider_anniversary_8000_added")):
        if not any(str(g) == "8000" for g in result["games"]):
            result["games"].append(8000)
        result["tomb_raider_anniversary_8000_added"] = True

    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 39510 in (defaults.get("games") or [])
            and not result.get("gothic_2_39510_added")):
        if not any(str(g) == "39510" for g in result["games"]):
            result["games"].append(39510)
        result["gothic_2_39510_added"] = True

    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 47810 in (defaults.get("games") or [])
            and not result.get("dragon_age_origins_47810_added")):
        if not any(str(g) == "47810" for g in result["games"]):
            result["games"].append(47810)
        result["dragon_age_origins_47810_added"] = True

    if (saved and isinstance(result.get("games"), list) and result["games"]
            and 1238040 in (defaults.get("games") or [])
            and not result.get("dragon_age_2_1238040_added")):
        if not any(str(g) == "1238040" for g in result["games"]):
            result["games"].append(1238040)
        result["dragon_age_2_1238040_added"] = True

    if result != saved or not target.exists():
        try:
            live_sync.write_json(target, result)
        except OSError as exc:
            log(f"Could not write {target}: {type(exc).__name__}")
    return target
