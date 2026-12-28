#!/usr/bin/env python3
r"""Unified multi-game Windows achievement watcher for LegacyAchievements (All-in-One Plugin v0.6.0).

Bundled inside the LegacyAchievements Steam Millennium plugin. Supports:
  - LEGO Batman: The Videogame (Steam AppID 21000) — live bridge tracking (40 achievements) with save-file and memory fallback (19 achievements)
  - LEGO Batman 2: DC Super Heroes (Steam AppID 213330) — live bridge tracking (33 achievements) with save-file fallback (20 achievements)
  - LEGO Star Wars: The Complete Saga (Steam AppID 32440) — live bridge tracking (38 achievements) with save-file fallback (12 achievements)
  - LEGO Indiana Jones: The Original Adventures (Steam AppID 32330) — live bridge tracking (49 achievements) with save-file fallback (24 achievements)
  - F.E.A.R. (Steam AppID 21090) — read-only live RAM + save/profile watcher (15/15 working achievements, 1,000 points)
- F.E.A.R.: Extraction Point (Steam AppID 21110) — live winmm.dll bridge + read-only RAM + save/profile watcher (10/10 working achievements, 1,000 points)
- F.E.A.R.: Perseus Mandate (Steam AppID 21120) — live winmm.dll bridge + RAM + save/profile watcher (26 achievements, 1,000 points)
  - Plus any new game added to LegacyAchievements via automatic live catalog sync (/api/games).

Pure Python 3 standard library.
Reads config from %LOCALAPPDATA%\LegacyAchievements\config.json (fallback: watcher/config.json),
writes logs to %LOCALAPPDATA%\LegacyAchievements\watcher.log,
writes PID to %LOCALAPPDATA%\LegacyAchievements\watcher.pid,
and caches synced catalogs + rarity into %LOCALAPPDATA%\LegacyAchievements\library\<appid>.json
and %LOCALAPPDATA%\LegacyAchievements\supported_appids.json.
"""

from __future__ import annotations

import argparse
import atexit
import ctypes
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

if __name__ == "__main__":
    # Register before loading game modules so an independent updater can stop us safely.
    try:
        import plugin_updater as _startup_updater
        _startup_updater.register_watcher(
            APP_DIR.parent, sys.argv[1:],
            oneshot=any(a in sys.argv[1:] for a in (
                "--sync-library", "--list-saves", "--test-unlock", "--inspect-save", "--diff-saves", "--help", "-h"
            )) or any(a.startswith(("--inspect-save=", "--diff-saves=")) for a in sys.argv[1:]),
        )
    except Exception:
        pass

import lego_batman_watcher as lb1
import fear_watcher as fw
from games.fear_ep_21110 import EpMemoryReader
from games.fear_pm_21120 import PmMemoryReader
import calibration
from save_protection import SaveProtection
import live_sync
from games import (
    ADAPTER_CLASSES,
    DEFAULT_ACTIVE_APPIDS,
    GameAdapter,
    create_adapters,
    diff_binary_saves,
    find_adapter_for_process,
    get_adapter,
)

PLUGIN_ROOT = APP_DIR.parent
WATCHER_VERSION = "0.49.0"
BUNDLED_DATA_DIR = PLUGIN_ROOT / "data"
MAX_LOG_BYTES = 2 * 1024 * 1024

DEFAULT_MULTI_CONFIG: dict[str, Any] = {
    "site_url": "https://legacyachievements.vercel.app",
    "username": "",
    "steam_id": "",
    "steam_persona_name": "",
    "password": "",
    "api_token": "",
    "vercel_bypass_token": "",
    "auto_start": True,
    "auto_sync": True,
    "games": [21000, 213330, 32440, 32330, 21090, 21110, 21120, 16450, 22320, 32370, 12200, 15700, 15710, 9480, 46500, 46510, 17410, 6860, 6850, 247430, 22370, 48190, 15100, 19680, 13520, 10090, 8400, 24880, 19900, 33230, 21670, 7000, 8140, 8000, 39510, 47810, 1238040],
    "poll_seconds": 0.4,
    "catalog_sync_interval_seconds": 1800,
    "sync_timeout_seconds": 6,
    "auto_update": True,
    "auto_update_plugin": True,
    "test_unlock_slug": "theatrical-pursuits",
    "steam_library_export": True,
    "toast_sound_enabled": True,
    "toast_sound_path": "",
    "save_dirs": {},
}

_log_lock = threading.Lock()
_stop_requested = False


# ------------------------------------------------------------------ paths

def user_data_dir() -> Path:
    r"""Return %LOCALAPPDATA%\LegacyAchievements on Windows, XDG data dir on Unix."""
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


def user_library_dir(cfg: dict[str, Any] | None = None) -> Path:
    cfg = cfg or {}
    override = str(cfg.get("steam_library_dir") or os.environ.get("LEGACYACHIEVEMENTS_LIBRARY_DIR") or "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser()
    return user_data_dir() / "library"


def primary_config_path() -> Path:
    return user_data_dir() / "config.json"


def fallback_config_path() -> Path:
    return APP_DIR / "config.json"


def resolve_config_path() -> Path:
    primary = primary_config_path()
    if primary.is_file():
        return primary
    fallback = fallback_config_path()
    if fallback.is_file():
        return fallback
    return primary


def log_file_path() -> Path:
    return user_data_dir() / "watcher.log"


def pid_file_path() -> Path:
    return user_data_dir() / "watcher.pid"


def supported_appids_path() -> Path:
    return user_data_dir() / "supported_appids.json"


# ------------------------------------------------------------------ logging & PID

def log(msg: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {msg}"
    with _log_lock:
        try:
            if sys.stdout is not None:
                print(line, flush=True)
        except Exception:
            pass
        try:
            lp = log_file_path()
            lp.parent.mkdir(parents=True, exist_ok=True)
            if lp.is_file() and lp.stat().st_size > MAX_LOG_BYTES:
                backup = lp.with_name(lp.name + ".1")
                try:
                    os.replace(lp, backup)
                except OSError:
                    pass
            with lp.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:
            pass


# Route lego_batman_watcher logs through our file-backed logger and share plugin icons.
lb1.log = log
fw.log = log
if (BUNDLED_DATA_DIR / "icons").is_dir():
    lb1.ICON_ROOT = BUNDLED_DATA_DIR / "icons"


def write_pid_file() -> Path:
    p = pid_file_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(f"{os.getpid()}\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def heartbeat_file_path() -> Path:
    return user_data_dir() / "watcher.heartbeat"


def write_heartbeat() -> None:
    p = heartbeat_file_path()
    tmp = p.with_name(f"watcher.heartbeat.{os.getpid()}.tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(f"{os.getpid()}|{int(time.time())}\n", encoding="ascii")
        os.replace(tmp, p)
    except OSError:
        # Windows may briefly lock the file while Lua reads it; retry on the next beat.
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def remove_heartbeat() -> None:
    p = heartbeat_file_path()
    try:
        raw = p.read_text(encoding="ascii").strip()
        if raw.split("|", 1)[0] == str(os.getpid()):
            p.unlink(missing_ok=True)
    except OSError:
        pass


def stop_requested_by_file() -> bool:
    p = user_data_dir() / "watcher.stop"
    try:
        if p.read_text(encoding="ascii").strip() == str(os.getpid()):
            p.unlink(missing_ok=True)
            return True
    except OSError:
        pass
    return False


def remove_pid_file() -> None:
    p = pid_file_path()
    try:
        if not p.is_file():
            return
        raw = p.read_text(encoding="utf-8").strip()
        if raw == str(os.getpid()):
            p.unlink(missing_ok=True)
    except OSError:
        pass


def _handle_stop_signal(signum: int, _frame: Any) -> None:
    global _stop_requested
    _stop_requested = True
    log(f"Received stop signal ({signum}); shutting down cleanly.")


# ------------------------------------------------------------------ config

def load_multi_config(config_path: Path | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULT_MULTI_CONFIG)
    path = config_path or resolve_config_path()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception as exc:
            log(f"Could not read {path}: {exc}")
    # Support env var overrides (never hardcoded)
    if not cfg.get("vercel_bypass_token"):
        cfg["vercel_bypass_token"] = os.environ.get("VERCEL_BYPASS_TOKEN", "")
    if not cfg.get("api_token"):
        cfg["api_token"] = os.environ.get("LEGACYACHIEVEMENTS_API_TOKEN", "")
    live_sync.migrate_site(cfg)
    cfg["_config_path"] = str(path)
    return cfg


def resolve_target_appids(cfg: dict[str, Any], appid_arg: str | int | None = None) -> list[int]:
    if appid_arg is not None and str(appid_arg).strip().lower() not in ("", "auto", "all"):
        aid = int(str(appid_arg).strip())
        if aid not in ADAPTER_CLASSES:
            raise ValueError(f"Unsupported Steam AppID: {aid}. Supported: {sorted(ADAPTER_CLASSES)}")
        return [aid]

    configured = cfg.get("games")
    ids: list[int] = []
    if isinstance(configured, list) and configured:
        for item in configured:
            try:
                aid = int(item)
                if aid in ADAPTER_CLASSES and aid not in ids:
                    ids.append(aid)
            except (TypeError, ValueError):
                pass
    if not ids:
        ids = list(DEFAULT_ACTIVE_APPIDS)

    # Also auto-include any other supported game whose save directory exists on this PC
    for aid, cls in ADAPTER_CLASSES.items():
        if aid in ids:
            continue
        adapter = cls()
        if adapter.list_save_files(_extra_save_dirs(cfg, aid)):
            ids.append(aid)
    return ids


def _extra_save_dirs(cfg: dict[str, Any], appid: int) -> list[str]:
    raw = cfg.get("save_dirs")
    if isinstance(raw, dict):
        vals = raw.get(str(appid)) or raw.get(appid)
        if isinstance(vals, list):
            return [str(v) for v in vals if v]
        if isinstance(vals, str) and vals.strip():
            return [vals.strip()]
    return []


# ------------------------------------------------------------------ site client & catalog sync

class MultiGameSiteClient(lb1.SiteClient):
    """SiteClient that supports unlocking and querying any Steam AppID."""

    def __init__(self, cfg: dict[str, Any], default_appid: int = 213330):
        merged = dict(cfg)
        merged["appid"] = default_appid
        super().__init__(merged)

    def unlock_for(self, appid: int, slug: str) -> dict | None:
        prev = self.appid
        self.appid = int(appid)
        try:
            return self.unlock(slug)
        finally:
            self.appid = prev

    def fetch_achievement_for(self, appid: int, slug: str) -> dict | None:
        prev = self.appid
        self.appid = int(appid)
        try:
            return self.fetch_achievement(slug)
        finally:
            self.appid = prev

    def fetch_games_list(self) -> list[dict[str, Any]] | None:
        """Fetch GET /api/games to discover all games supported by the site."""
        base = str(self.cfg.get("api_base_url") or self.cfg.get("site_url") or "").strip()
        if not base:
            return None
        try:
            if (self.api_token or self.password) and not self.api_token and not self.cookie:
                self.login()
            status, payload, _ = self.request("GET", "/api/games")
            if status != 200 or payload is None:
                return None
            if isinstance(payload, list):
                return [g for g in payload if isinstance(g, dict)]
            if isinstance(payload, dict):
                games = payload.get("games") or payload.get("data") or payload.get("items")
                if isinstance(games, list):
                    return [g for g in games if isinstance(g, dict)]
        except Exception as exc:
            log(f"Catalog sync: /api/games unavailable ({exc}).")
        return None

    def fetch_game_detail(self, appid: int) -> dict[str, Any] | None:
        """Fetch GET /api/games/<appid> returning the normalized game dict."""
        base = str(self.cfg.get("api_base_url") or self.cfg.get("site_url") or "").strip()
        if not base:
            return None
        try:
            if (self.api_token or self.password) and not self.api_token and not self.cookie:
                self.login()
            status, payload, _ = self.request("GET", f"/api/games/{int(appid)}")
            if status != 200 or not isinstance(payload, dict):
                return None
            game = payload.get("game")
            if isinstance(game, dict):
                merged = dict(game)
                if "achievements" not in merged and isinstance(payload.get("achievements"), list):
                    merged["achievements"] = payload["achievements"]
                if "unlockedSlugs" not in merged and isinstance(payload.get("unlockedSlugs"), list):
                    merged["unlockedSlugs"] = payload["unlockedSlugs"]
                return merged
            return payload
        except Exception as exc:
            log(f"[{appid}] Catalog sync: /api/games/{appid} unavailable ({exc}).")
            return None


def _extract_appid(obj: dict[str, Any]) -> int | None:
    for key in ("steamAppId", "steam_app_id", "appid", "appId", "steam_appid"):
        val = obj.get(key)
        if val is not None:
            try:
                aid = int(val)
                if aid > 0:
                    return aid
            except (TypeError, ValueError):
                pass
    return None


def _bundled_appids() -> list[int]:
    ids: list[int] = []
    if BUNDLED_DATA_DIR.is_dir():
        for p in sorted(BUNDLED_DATA_DIR.glob("*.json")):
            if p.stem.isdigit():
                ids.append(int(p.stem))
    return ids


def _atomic_write_json(path: Path, doc: Any) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError as exc:
        log(f"Could not write {path}: {exc}")
        return False


def _merge_remote_game_to_library(
    cfg: dict[str, Any],
    appid: int,
    game_doc: dict[str, Any],
    fallback_title: str = "",
) -> dict[str, Any] | None:
    """Convert a /api/games/<appid> payload into library/<appid>.json while preserving local unlocks."""
    items = game_doc.get("achievements")
    if not isinstance(items, list) or not items:
        return None

    lib_path = user_library_dir(cfg) / f"{int(appid)}.json"
    local_unlocked: dict[str, int] = {}
    if lib_path.is_file():
        local_unlocked.update(lb1._unlocked_from_library_doc(lb1._read_json_file(lib_path)))
    state_path = lib_path.with_name(f"{int(appid)}.watcher-state.json")
    if state_path.is_file():
        st = lb1._read_json_file(state_path)
        if isinstance(st, dict) and isinstance(st.get("unlocked"), dict):
            for k, v in st["unlocked"].items():
                local_unlocked.setdefault(str(k), lb1._to_unix_seconds(v))

    site_unlocked_slugs = {str(s) for s in (game_doc.get("unlockedSlugs") or []) if s}
    achievements: list[dict[str, Any]] = []
    for order, item in enumerate(items):
        if not isinstance(item, dict) or not item.get("slug"):
            continue
        slug = str(item["slug"])
        flag = item.get("unlocked", item.get("achieved"))
        site_unlocked = (
            flag in (True, 1, "1", "true")
            or bool(item.get("unlockedAt") or item.get("unlocked_at"))
            or slug in site_unlocked_slugs
        )
        site_when = lb1._to_unix_seconds(item.get("unlocked_at", item.get("unlockedAt")))
        is_unlocked = site_unlocked or (slug in local_unlocked)
        unlocked_at = site_when or local_unlocked.get(slug, 0) if is_unlocked else 0

        raw_pct = item.get("unlockPercent", item.get("rarity", item.get("global_pct", 0.0)))
        try:
            pct = max(0.0, min(100.0, float(raw_pct)))
        except (TypeError, ValueError):
            pct = 0.0
        if pct != pct:
            pct = 0.0
        pct = round(pct, 1)

        count = item.get("unlockCount")
        unlock_count = int(count) if isinstance(count, (int, float)) and not isinstance(count, bool) else None

        icon = str(item.get("iconUrl") or item.get("icon_url") or item.get("icon") or f"{slug}.png")
        icon_locked = str(item.get("lockedIconUrl") or item.get("icon_locked") or f"locked/{slug}.png")

        achievements.append({
            "slug": slug,
            "title": str(item.get("title") or item.get("name") or slug),
            "description": str(item.get("description") or ""),
            "points": int(item.get("points") or item.get("gamerscore") or 0),
            "category": str(item.get("category") or "Progression"),
            "order": int(item.get("displayOrder", item.get("order", order)) or order),
            "hidden": bool(item.get("hidden", item.get("isSecret", False))),
            "unlocked": is_unlocked,
            "unlocked_at": int(unlocked_at or 0),
            "global_pct": pct,
            "unlockPercent": pct,
            "unlockCount": unlock_count,
            "icon": icon,
            "icon_locked": icon_locked,
        })

    if not achievements:
        return None

    doc = {
        "format": "legacyachievements-library-v1",
        "appid": int(appid),
        "game": str(game_doc.get("title") or game_doc.get("name") or fallback_title or f"App {appid}"),
        "generated_by": "legacyachievements_watcher.py",
        "updated_at": int(time.time()),
        "achievements": achievements,
    }
    _atomic_write_json(lib_path, doc)
    return doc



# ------------------------------------------------------------------ automatic icon sync

ICON_MAX_BYTES = 512 * 1024
ICON_TIMEOUT_SECONDS = 6.0
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,180}$")
_icon_thread: threading.Thread | None = None
_icon_lock = threading.Lock()
_icon_failed: dict[str, float] = {}
ICON_RETRY_SECONDS = 600.0


def _safe_icon_slug(slug: Any) -> str | None:
    s = str(slug or "").strip()
    if not s or ".." in s or "/" in s or "\\" in s:
        return None
    if not _SLUG_RE.match(s):
        return None
    return s


def _image_kind(head: bytes, size: int) -> str | None:
    """Return a short image kind if bytes look like a raster image within the size limit."""
    if size <= 0 or size > ICON_MAX_BYTES or not head:
        return None
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return "gif"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def _icon_file_ok(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        size = path.stat().st_size
        with path.open("rb") as fh:
            head = fh.read(16)
        return _image_kind(head, size) is not None
    except OSError:
        return False


def _site_base(cfg: dict[str, Any]) -> str:
    return str(cfg.get("api_base_url") or cfg.get("site_url") or "").strip().rstrip("/")


def _icon_headers(cfg: dict[str, Any], url: str) -> dict[str, str]:
    headers = {
        "Accept": "image/png,image/*;q=0.8,*/*;q=0.1",
        "User-Agent": "LegacyAchievementsWatcher/0.6.0",
    }
    bypass = str(cfg.get("vercel_bypass_token") or "").strip()
    base = _site_base(cfg)
    if bypass and base:
        try:
            if urllib.parse.urlparse(url).netloc.lower() == urllib.parse.urlparse(base).netloc.lower():
                headers["x-vercel-protection-bypass"] = bypass
        except Exception:
            pass
    return headers


def _absolute_icon_url(cfg: dict[str, Any], ref: str) -> str | None:
    ref = str(ref or "").strip()
    if not ref:
        return None
    if ref.startswith("https://") or ref.startswith("http://"):
        return ref
    if ref.startswith("/") and not ref.startswith("//"):
        base = _site_base(cfg)
        if not base:
            return None
        return base + ref
    return None


def _download_icon_bytes(cfg: dict[str, Any], url: str) -> bytes | None:
    req = urllib.request.Request(url, headers=_icon_headers(cfg, url), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=ICON_TIMEOUT_SECONDS) as resp:
            status = getattr(resp, "status", 200)
            if status != 200:
                return None
            data = resp.read(ICON_MAX_BYTES + 1)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
        return None
    except Exception:
        return None
    if len(data) > ICON_MAX_BYTES:
        return None
    if _image_kind(data[:16], len(data)) is None:
        return None
    return data


def _atomic_write_bytes(path: Path, data: bytes) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return True
    except OSError as exc:
        log(f"Could not save icon {path}: {exc}")
        try:
            tmp = path.with_name(path.name + ".tmp")
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return False


def _bundled_icon_path(appid: int, rel: str) -> Path:
    return BUNDLED_DATA_DIR / "icons" / str(int(appid)) / rel


def _library_icon_path(cfg: dict[str, Any], appid: int, rel: str) -> Path:
    return user_library_dir(cfg) / "icons" / str(int(appid)) / rel


def _catalog_icon_jobs(cfg: dict[str, Any], appid: int) -> list[tuple[str, str, str | None]]:
    """Return (slug, rel, optional custom url) for unlocked and locked icons."""
    jobs: list[tuple[str, str, str | None]] = []
    doc = None
    lib_path = user_library_dir(cfg) / f"{int(appid)}.json"
    if lib_path.is_file():
        doc = lb1._read_json_file(lib_path)
    if not isinstance(doc, dict):
        bundled = BUNDLED_DATA_DIR / f"{int(appid)}.json"
        if bundled.is_file():
            doc = lb1._read_json_file(bundled)
    items = doc.get("achievements") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        return jobs
    for item in items:
        if not isinstance(item, dict):
            continue
        slug = _safe_icon_slug(item.get("slug"))
        if not slug:
            continue
        icon_ref = item.get("icon") or item.get("iconUrl") or item.get("icon_url")
        locked_ref = item.get("icon_locked") or item.get("lockedIconUrl") or item.get("iconLockedUrl")
        jobs.append((slug, f"{slug}.png", str(icon_ref) if icon_ref else None))
        jobs.append((slug, f"locked/{slug}.png", str(locked_ref) if locked_ref else None))
    return jobs


def sync_game_icons(cfg: dict[str, Any], appids: list[int] | None = None) -> dict[str, int]:
    """Download missing achievement icons into library/icons/<appid>/.

    Skips icons already bundled in the plugin or already cached locally.
    Never raises: a missing or invalid icon is logged and skipped.
    """
    stats = {"checked": 0, "present": 0, "downloaded": 0, "failed": 0, "skipped": 0}
    base = _site_base(cfg)
    if not base:
        return stats
    if appids is None:
        appids = []
        lib = user_library_dir(cfg)
        if lib.is_dir():
            for pth in lib.glob("*.json"):
                if pth.stem.isdigit():
                    appids.append(int(pth.stem))
        for aid in _bundled_appids():
            if aid not in appids:
                appids.append(aid)
    now = time.monotonic()
    for appid in appids:
        try:
            jobs = _catalog_icon_jobs(cfg, int(appid))
        except Exception as exc:
            log(f"[{appid}] Icon sync skipped ({exc}).")
            continue
        for slug, rel, custom in jobs:
            stats["checked"] += 1
            try:
                dest = _library_icon_path(cfg, int(appid), rel)
                bundled = _bundled_icon_path(int(appid), rel)
                if _icon_file_ok(dest) or _icon_file_ok(bundled):
                    stats["present"] += 1
                    continue
                fail_key = f"{int(appid)}/{rel}"
                last_fail = _icon_failed.get(fail_key)
                if last_fail is not None and (now - last_fail) < ICON_RETRY_SECONDS:
                    stats["skipped"] += 1
                    continue
                urls: list[str] = []
                std = f"{base}/icons/{int(appid)}/{rel}"
                urls.append(std)
                custom_url = _absolute_icon_url(cfg, custom or "")
                if custom_url and custom_url not in urls and "/api/badges/" not in custom_url:
                    urls.append(custom_url)
                data = None
                for url in urls:
                    data = _download_icon_bytes(cfg, url)
                    if data:
                        break
                if data and _atomic_write_bytes(dest, data):
                    stats["downloaded"] += 1
                    _icon_failed.pop(fail_key, None)
                else:
                    stats["failed"] += 1
                    _icon_failed[fail_key] = time.monotonic()
            except Exception as exc:
                stats["failed"] += 1
                log(f"[{appid}] Icon {rel} skipped ({exc}).")
    if stats["downloaded"] or stats["failed"]:
        log(
            "Icon sync: "
            f"{stats['downloaded']} downloaded, {stats['present']} already present, "
            f"{stats['failed']} unavailable, {stats['skipped']} waiting to retry."
        )
    return stats


def schedule_icon_sync(cfg: dict[str, Any], appids: list[int] | None = None, background: bool = True) -> None:
    """Start icon sync without blocking catalog sync or achievement watching."""
    global _icon_thread
    ids = list(appids) if appids is not None else None

    def run() -> None:
        try:
            sync_game_icons(cfg, ids)
        except Exception as exc:
            log(f"Icon sync failed ({exc}).")

    if not background:
        with _icon_lock:
            existing = _icon_thread
        if existing is not None and existing.is_alive():
            existing.join(timeout=120)
        run()
        return
    with _icon_lock:
        if _icon_thread is not None and _icon_thread.is_alive():
            return
        _icon_thread = threading.Thread(target=run, name="legacyachievements-icons", daemon=True)
        _icon_thread.start()


def apply_live_catalog(exp: "MultiGameSteamLibraryExport") -> bool:
    """Apply the last live catalog to one adapter instance. Returns True if changed."""
    lib = user_library_dir(exp.cfg)
    doc = live_sync.load_cached(lib, exp.appid)
    adapter = exp.adapter
    if not hasattr(adapter, "_bundled_catalog"):
        adapter._bundled_catalog = dict(adapter.catalog)
        adapter._bundled_title = adapter.title
    if doc is None:
        if getattr(adapter, "_live_catalog", None) is not None:
            adapter.catalog = dict(adapter._bundled_catalog)
            adapter.title = adapter._bundled_title
            adapter._live_catalog = None
            return True
        return False
    signature = json.dumps({k: v for k, v in doc.items() if k != "updated_at"}, sort_keys=True)
    if getattr(adapter, "_live_signature", None) == signature and getattr(adapter, "_live_catalog", None) is not None:
        return False
    catalog = {}
    rarity = {}
    for a in doc["achievements"]:
        slug = a["slug"]
        meta = dict(adapter._bundled_catalog.get(slug) or {})
        for key in ("title", "description", "points", "category", "order", "hidden"):
            meta[key] = a.get(key)
        catalog[slug] = meta
        rarity[slug] = {"global_pct": float(a.get("global_pct") or 0), "unlock_count": a.get("unlockCount")}
        if a.get("unlocked"):
            old = exp.unlocked.get(slug)
            if old is None or (not old and a.get("unlocked_at")):
                exp.unlocked[slug] = int(a.get("unlocked_at") or 0)
    if exp.appid in (21000, 32440, 213330, 32330, 21110):
        # Older cached catalogs may contain only part of the current achievement set.
        # Keep all bundled achievements and the redistributed point values.
        merged = {}
        for slug, base in adapter._bundled_catalog.items():
            meta = dict(catalog.get(slug) or {})
            meta.update(base)
            merged[slug] = meta
        catalog = merged
    adapter.catalog = catalog
    adapter.title = str(doc.get("game") or adapter.title)
    adapter._live_catalog = doc
    adapter._live_signature = signature
    exp.rarity = rarity
    exp.rarity_from_site = True
    return True


def sync_live_catalogs(
    cfg: dict[str, Any],
    client: MultiGameSiteClient | None,
    exports: dict[int, "MultiGameSteamLibraryExport"] | None = None,
    sync_remote: bool = True,
) -> dict[str, Any]:
    """Synchronous one-shot sync. The running watcher uses a background thread."""
    exports = exports or {}
    result = {"ok": False, "source": "fallback"}
    if sync_remote and client is not None:
        result = live_sync.sync(
            cfg, user_library_dir(cfg), supported_appids_path(), log=log,
            watcher_appids=ADAPTER_CLASSES.keys(),
        )
    for aid, exp in exports.items():
        exp.load_local()
        apply_live_catalog(exp)
        exp.write("catalog sync")
        if sync_remote and result.get("ok"):
            try:
                exp.register_ownership()
            except Exception as exc:
                log(f"[{aid}] Ownership registration skipped ({type(exc).__name__}).")
    index = live_sync.read_json(supported_appids_path())
    if not isinstance(index, dict):
        ids = sorted(set(_bundled_appids()) | set(ADAPTER_CLASSES))
        index = {
            "format": "legacyachievements-supported-v1",
            "updated_at": int(time.time()),
            "source": "fallback",
            "appids": ids,
            "games": [
                {"appid": aid, "title": ADAPTER_CLASSES[aid].title if aid in ADAPTER_CLASSES else f"App {aid}",
                 "has_watcher": aid in ADAPTER_CLASSES}
                for aid in ids
            ],
        }
        _atomic_write_json(supported_appids_path(), index)
    return index


class MultiGameSteamLibraryExport:
    r"""Keeps %LOCALAPPDATA%LegacyAchievementslibrary<appid>.json in sync for any game."""

    def __init__(self, cfg: dict[str, Any], adapter: GameAdapter, client: MultiGameSiteClient | None = None):
        self.cfg = cfg
        self.adapter = adapter
        self.appid = adapter.appid
        self.client = client
        self.path = user_library_dir(cfg) / f"{int(self.appid)}.json"
        self.unlocked: dict[str, int] = {}
        self.enabled = lb1.config_flag(cfg, "steam_library_export", True)
        self._last_written: str | None = None
        self.rarity: dict[str, dict[str, Any]] = {}
        self.rarity_from_site = False

    @property
    def state_path(self) -> Path:
        return self.path.with_name(f"{self.appid}.watcher-state.json")

    def _merge(self, found: dict[str, int]) -> None:
        for slug, when in found.items():
            if slug not in self.adapter.catalog:
                continue
            old = self.unlocked.get(slug)
            if old is None or (not old and when):
                self.unlocked[slug] = int(when or 0)

    def _load_previous_rarity(self, doc: Any) -> None:
        if not isinstance(doc, dict):
            return
        for it in doc.get("achievements") or []:
            if not isinstance(it, dict):
                continue
            slug = str(it.get("slug") or "")
            pct = it.get("global_pct", it.get("unlockPercent"))
            if slug in self.adapter.catalog and isinstance(pct, (int, float)) and not isinstance(pct, bool):
                count = it.get("unlockCount")
                self.rarity[slug] = {
                    "global_pct": float(pct),
                    "unlock_count": int(count) if isinstance(count, (int, float)) and not isinstance(count, bool) else None,
                }

    def load_local(self) -> None:
        if self.path.is_file():
            doc = lb1._read_json_file(self.path)
            self._merge(lb1._unlocked_from_library_doc(doc))
            if not self.rarity:
                self._load_previous_rarity(doc)
        sp = self.state_path
        if sp.is_file():
            doc = lb1._read_json_file(sp)
            if isinstance(doc, dict) and isinstance(doc.get("unlocked"), dict):
                self._merge({str(k): lb1._to_unix_seconds(v) for k, v in doc["unlocked"].items()})

    def site_base_configured(self) -> bool:
        base = str(self.cfg.get("api_base_url") or self.cfg.get("site_url") or "").strip()
        return bool(base) and self.client is not None

    def register_ownership(self) -> bool:
        username = str(self.cfg.get("username") or "").strip()
        if not username or not self.site_base_configured():
            return False
        client = self.client
        assert client is not None
        if not (client.api_token or client.password or client.cookie):
            return False
        try:
            if not client.api_token and not client.cookie and client.password:
                client.login()
            status, _payload, _ = client.request("POST", f"/api/games/{self.appid}/ownership", {"username": username})
            if status == 401 and not client.api_token and client.password:
                client.cookie = ""
                if client.login():
                    status, _payload, _ = client.request("POST", f"/api/games/{self.appid}/ownership", {"username": username})
            if status in (200, 201, 204):
                log(f"[{self.appid}] Ownership registered for {username}.")
                return True
        except Exception as exc:
            log(f"[{self.appid}] Ownership registration skipped ({exc}).")
        return False

    def fetch_site(self) -> dict[str, int]:
        found: dict[str, int] = {}
        client = self.client
        if client is None:
            return found
        try:
            if (client.api_token or client.password) and not client.api_token and not client.cookie:
                client.login()
            status, payload, _ = client.request("GET", f"/api/games/{self.appid}")
            if status == 200 and isinstance(payload, dict):
                game = payload.get("game") or payload
                for item in game.get("achievements") or []:
                    if isinstance(item, dict) and item.get("slug"):
                        flag = item.get("unlocked", item.get("achieved"))
                        if flag in (True, 1, "1", "true") or item.get("unlockedAt") or item.get("unlocked_at"):
                            found[str(item["slug"])] = lb1._to_unix_seconds(item.get("unlocked_at", item.get("unlockedAt")))
                for slug in game.get("unlockedSlugs") or []:
                    found.setdefault(str(slug), 0)
        except Exception as exc:
            log(f"[{self.appid}] Steam export: site game API unavailable ({exc}).")
        return found

    def fetch_rarity(self) -> bool:
        if not self.site_base_configured():
            return False
        assert self.client is not None
        try:
            status, payload, _ = self.client.request("GET", f"/api/games/{self.appid}")
        except Exception as exc:
            log(f"[{self.appid}] Rarity fetch skipped ({exc}).")
            return False
        if status != 200 or not isinstance(payload, dict):
            return False
        game = payload.get("game") if isinstance(payload.get("game"), dict) else payload
        items = game.get("achievements")
        if not isinstance(items, list):
            return False
        fresh: dict[str, dict[str, Any]] = {}
        for it in items:
            if not isinstance(it, dict) or not it.get("slug"):
                continue
            slug = str(it["slug"])
            pct = it.get("unlockPercent", it.get("rarity", it.get("global_pct")))
            try:
                pct = float(pct)
            except (TypeError, ValueError):
                continue
            if pct != pct:
                continue
            pct = max(0.0, min(100.0, pct))
            count = it.get("unlockCount")
            fresh[slug] = {
                "global_pct": round(pct, 1),
                "unlock_count": int(count) if isinstance(count, (int, float)) and not isinstance(count, bool) else None,
            }
        if not fresh:
            return False
        self.rarity = fresh
        self.rarity_from_site = True
        return True

    def build_doc(self) -> dict[str, Any]:
        achievements = []
        for order, (slug, meta) in enumerate(self.adapter.catalog.items()):
            unlocked = slug in self.unlocked
            pct = float(self.rarity.get(slug, {}).get("global_pct", 0.0))
            achievements.append({
                "slug": slug,
                "title": meta.get("title") or slug,
                "description": meta.get("description") or "",
                "points": int(meta.get("points") or 0),
                "category": meta.get("category") or "Progression",
                "order": int(meta.get("order", order)),
                "hidden": bool(meta.get("hidden", False)),
                "unlocked": unlocked,
                "unlocked_at": int(self.unlocked.get(slug) or 0) if unlocked else 0,
                "global_pct": pct,
                "unlockPercent": pct,
                "unlockCount": self.rarity.get(slug, {}).get("unlock_count"),
                "icon": f"{slug}.png",
                "icon_locked": f"locked/{slug}.png",
            })
        return {
            "format": "legacyachievements-library-v1",
            "appid": self.appid,
            "game": self.adapter.title,
            "generated_by": "legacyachievements_watcher.py",
            "updated_at": int(time.time()),
            "achievements": achievements,
        }

    def write(self, reason: str = "") -> bool:
        if not self.enabled:
            return False
        doc = self.build_doc()
        comparable = json.dumps({k: v for k, v in doc.items() if k != "updated_at"}, sort_keys=True)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self._last_written == comparable and self.path.is_file():
                return True
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
            previous_state = live_sync.read_json(self.state_path)
            saved_unlocks = {}
            if isinstance(previous_state, dict) and isinstance(previous_state.get("unlocked"), dict):
                saved_unlocks.update(previous_state["unlocked"])
            saved_unlocks.update(self.unlocked)
            live_sync.write_json(self.state_path, {"unlocked": saved_unlocks})
            self._last_written = comparable
            count = sum(1 for a in doc["achievements"] if a["unlocked"])
            log(f"[{self.appid}] Steam library updated ({count}/{len(doc['achievements'])} unlocked{', ' + reason if reason else ''}): {self.path}")
            return True
        except OSError as exc:
            log(f"[{self.appid}] Could not write Steam library file {self.path}: {exc}")
            return False

    def startup(self, sync: bool = True) -> None:
        if sync:
            self.register_ownership()
        if not self.enabled:
            return
        self.load_local()
        if sync:
            self._merge(self.fetch_site())
            self.fetch_rarity()
        self.write("startup")

    def mark_unlocked(self, slug: str, when: int | None = None) -> None:
        if slug not in self.adapter.catalog:
            return
        if slug not in self.unlocked or (when and not self.unlocked.get(slug)):
            self.unlocked[slug] = int(when or time.time())
        if self.enabled:
            self.fetch_rarity()
        self.write(f"unlocked {slug}")


class WatcherProcessEntry(ctypes.Structure):
    """PROCESSENTRY32W, matching the wide-character Toolhelp APIs."""

    _fields_ = [
        ("dwSize", ctypes.c_uint32),
        ("cntUsage", ctypes.c_uint32),
        ("th32ProcessID", ctypes.c_uint32),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_uint32),
        ("cntThreads", ctypes.c_uint32),
        ("th32ParentProcessID", ctypes.c_uint32),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_uint32),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def find_running_supported_game(adapters: dict[int, GameAdapter]) -> tuple[GameAdapter | None, int | None, str | None]:
    """Scan Windows processes for any supported game executable."""
    if sys.platform != "win32":
        return None, None, None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    snap = kernel32.CreateToolhelp32Snapshot(lb1.TH32CS_SNAPPROCESS, 0)
    if snap == lb1.INVALID_HANDLE_VALUE:
        return None, None, None
    try:
        entry = WatcherProcessEntry()
        entry.dwSize = ctypes.sizeof(WatcherProcessEntry)
        if not kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            return None, None, None
        while True:
            adapter = find_adapter_for_process(entry.szExeFile, adapters, pid=int(entry.th32ProcessID))
            if adapter is not None:
                return adapter, int(entry.th32ProcessID), entry.szExeFile
            if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snap)
    return None, None, None


def _protection(w) -> SaveProtection:
    guard = getattr(w, "_save_protection", None)
    if guard is None:
        path = None
        if getattr(w, "_persist_save_protection", False):
            path = user_data_dir() / "save_protection.json"
        guard = w._save_protection = SaveProtection(w, state_path=path, log=log)
    return guard

def _protected_telemetry(w, appid: int, adapter: Any, fn: Any) -> bool:
    announced = False
    for slug, reason in _protection(w).telemetry(appid, adapter, fn):
        w.announce(appid, slug, reason, sync=not w.args.no_sync)
        announced = True
    return announced


class MultiGameWatcher:
    """Monitors save files and running processes across all enabled LegacyAchievements games."""

    def __init__(self, cfg: dict[str, Any], args: argparse.Namespace, appids: list[int]):
        self.cfg = cfg
        self.args = args
        self.adapters = create_adapters(appids)
        if 32440 in self.adapters and getattr(args, "dry_run", False):
            self.adapters[32440].auto_install = False
        if 213330 in self.adapters and getattr(args, "dry_run", False):
            self.adapters[213330].auto_install = False
        if 21000 in self.adapters and getattr(args, "dry_run", False):
            self.adapters[21000].auto_install = False
        if 32330 in self.adapters and getattr(args, "dry_run", False):
            self.adapters[32330].auto_install = False
        self.client = MultiGameSiteClient(cfg, default_appid=appids[0] if appids else 213330)
        self.toasts = lb1.ToastQueue(enabled=not args.no_toast, cfg=cfg)
        self.exports: dict[int, MultiGameSteamLibraryExport] = {
            aid: MultiGameSteamLibraryExport(cfg, adapter, self.client)
            for aid, adapter in self.adapters.items()
        }
        self.save_state: dict[tuple[int, str], dict[str, Any]] = {}
        self.unlocked_slugs: dict[int, set[str]] = {aid: set() for aid in self.adapters}
        self.active_process: tuple[int, int, str] | None = None

        # v0.3.3: synced unlock rules + silent background save-diff calibration capture
        self.rules_library_dir = user_library_dir(cfg)
        for aid, adapter in self.adapters.items():
            setter = getattr(adapter, "set_cached_rules_path", None)
            if callable(setter):
                try:
                    setter(calibration.cached_rules_path(self.rules_library_dir, aid))
                except Exception:
                    pass
        self.calibration = calibration.CalibrationCapture(user_data_dir(), log=log)
        self._rules_state: dict[int, tuple[str, bool]] = {}

        # Dedicated LB1 live-memory watcher helper (100% preserved LB1 RAM hooks)
        self.lb1_memory = lb1.MemoryReader() if 21000 in self.adapters else None
        self.lb1_shift: int | None = None
        self.lb1_attached = False
        self.lb1_last_mem_summary: str | None = None
        self.lb1_prev_status = None
        self.lb1_level_attempt: str | None = None
        self.lb1_coop_seen = False
        self.lb1_death_seen = False

        # Dedicated F.E.A.R. trilogy (21090, 21110, 21120) read-only live-memory watcher helpers
        self.fear_memory = fw.FearMemoryReader() if 21090 in self.adapters else None
        self.fear_attached = False
        self.fear_ep_memory = EpMemoryReader() if 21110 in self.adapters else None
        self.fear_ep_attached = False
        self.fear_pm_memory = PmMemoryReader() if 21120 in self.adapters else None
        self.fear_pm_attached = False
        self._persist_save_protection = not getattr(args, "dry_run", False)

    def announce(self, appid: int, slug: str, reason: str, sync: bool) -> None:
        if slug in self.unlocked_slugs.setdefault(appid, set()):
            return
        adapter = self.adapters[appid]
        if appid in (21000, 32440, 213330, 32330, 21110) and slug not in adapter.catalog:
            return
        if getattr(adapter, "_live_catalog", None) is not None and slug not in adapter.catalog:
            return
        meta = None
        if sync and not self.args.dry_run:
            meta = self.client.unlock_for(appid, slug)
        meta_ach = (meta or {}).get("achievement") if isinstance(meta, dict) else None
        if not meta_ach:
            meta_ach = self.client.fetch_achievement_for(appid, slug) or {}
        cat_ach = adapter.catalog.get(slug) or {}
        title = meta_ach.get("title") or cat_ach.get("title") or slug
        description = meta_ach.get("description") or cat_ach.get("description") or reason
        synced_icon = user_library_dir(self.cfg) / "icons" / str(appid) / f"{slug}.png"
        if live_sync.SLUG.fullmatch(slug) and live_sync.valid_png(live_sync.file_bytes(synced_icon)):
            icon_path = str(synced_icon)
        else:
            icon_path = lb1.resolve_achievement_icon(slug, meta_ach, appid)
        self.toasts.show(title, description, icon_path)
        self.unlocked_slugs[appid].add(slug)
        if appid in self.exports:
            self.exports[appid].mark_unlocked(slug)
        if self.args.dry_run:
            log(f"[{appid}] Dry run: detected '{slug}' ({reason}), did not POST unlock.")
        elif not sync:
            log(f"[{appid}] Detected '{slug}' ({reason}), site sync skipped.")

    def reload_rules(self) -> None:
        """Hot-reload unlock rules if the bundled or cached rules file changed."""
        for aid, adapter in self.adapters.items():
            reload_fn = getattr(adapter, "reload_rules_if_changed", None)
            if not callable(reload_fn):
                continue
            try:
                changed = reload_fn()
            except Exception:
                continue
            verified_fn = getattr(adapter, "rules_verified", None)
            verified = bool(verified_fn()) if callable(verified_fn) else True
            source = str(getattr(adapter, "rules_source", "bundled"))
            prev = self._rules_state.get(aid)
            if prev is None or changed or prev != (source, verified):
                if callable(verified_fn) and (prev is None or changed or prev != (source, verified)):
                    needs_fn = getattr(adapter, "needs_calibration", None)
                    needs_cal = bool(needs_fn()) if callable(needs_fn) else (not verified)
                    if verified and needs_cal:
                        cnt_fn = getattr(adapter, "verified_rule_counts", None)
                        if callable(cnt_fn):
                            v_cnt, u_cnt = cnt_fn()
                            status_txt = f"verified ({v_cnt} live, {u_cnt} unverified — save-diff calibration capture active)"
                        else:
                            status_txt = "verified (partial — save-diff calibration capture active)"
                    elif verified:
                        status_txt = "verified"
                    else:
                        status_txt = "not verified yet (save-diff calibration capture active)"
                    log(f"[{aid}] Unlock rules loaded from {source} file: {status_txt}")
                self._rules_state[aid] = (source, verified)
            if changed:
                # Re-evaluate current saves against the new rules on the next poll.
                # Changed rules establish a new baseline rather than awarding unlocks.
                _protection(self).reload.add(aid)
                for key in [k for k in self.save_state if k[0] == aid]:
                    self.save_state.pop(key, None)

    def sync_rules(self, sync_remote: bool = True) -> None:
        if sync_remote:
            try:
                calibration.sync_remote_rules(
                    self.cfg,
                    self.rules_library_dir,
                    sorted(self.adapters.keys()),
                    log=log,
                )
            except Exception as exc:
                log(f"Unlock rule sync skipped ({exc}).")
        self.reload_rules()

    def poll_telemetry(self) -> None:
        for appid, adapter in self.adapters.items():
            fn = getattr(adapter, "poll_telemetry", None)
            if callable(fn):
                try:
                    _protected_telemetry(self, appid, adapter, fn)
                except Exception as exc:
                    log(f"[{appid}] Telemetry poll skipped ({type(exc).__name__}).")

    def poll_underworld_live(self) -> bool:
        """Collect Tomb Raider: Underworld live bridge/RAM unlocks between normal polls."""
        adapter = self.adapters.get(8140)
        fn = getattr(adapter, "poll_telemetry", None)
        if not callable(fn):
            return False
        announced = False
        try:
            announced = _protected_telemetry(self, 8140, adapter, fn)
        except Exception as exc:
            log(f"[8140] Live poll skipped ({type(exc).__name__}).")
        return announced

    def poll_anniversary_live(self) -> bool:
        """Collect Tomb Raider: Anniversary live bridge unlocks between normal polls."""
        adapter = self.adapters.get(8000)
        fn = getattr(adapter, "poll_telemetry", None)
        if not callable(fn):
            return False
        announced = False
        try:
            announced = _protected_telemetry(self, 8000, adapter, fn)
        except Exception as exc:
            log(f"[8000] Live poll skipped ({type(exc).__name__}).")
        return announced

    def poll_fear_live_bridges(self) -> None:
        """Install F.E.A.R. bridges before launch and collect live unlocks outside RAM polling."""
        polled = getattr(self, "_fear_live_polled", set())
        self._fear_live_polled = set()
        if getattr(self.args, "dry_run", False):
            return
        now = time.monotonic()
        active = self.active_process[0] if self.active_process else None
        previous = getattr(self, "_fear_live_previous", None)
        if previous is None:
            previous = self._fear_live_previous = {}
        for appid in (21090, 21110, 21120):
            adapter = self.adapters.get(appid)
            if adapter is None or not hasattr(adapter, "poll_live"):
                continue
            last = previous.get(appid)
            is_active = active == appid
            if appid in polled:
                previous[appid] = (now, is_active)
                continue
            if not is_active and last is not None and not last[1] and now - last[0] < 10.0:
                continue
            previous[appid] = (now, is_active)
            try:
                _protected_telemetry(self, appid, adapter, adapter.poll_live)
            except Exception as exc:
                log(f"[{appid}] Live bridge poll skipped ({type(exc).__name__}).")

    def capture_calibration(self) -> None:
        try:
            self.calibration.poll(self.adapters, lambda aid: _extra_save_dirs(self.cfg, aid))
        except Exception as exc:
            log(f"Calibration capture skipped ({exc}).")

    def poll_saves(self, announce_missing: bool = False) -> None:
        for appid, adapter in self.adapters.items():
            extra = _extra_save_dirs(self.cfg, appid)
            files = adapter.list_save_files(extra)
            guard = _protection(self)
            guard.begin_saves(appid, files)
            if not files:
                guard.end_saves(appid)
                if announce_missing:
                    checked = ", ".join(str(p) for p in adapter.save_dirs(extra)) or "(none)"
                    log(f"[{appid}] {adapter.title}: no save files found yet. Checked: {checked}")
                continue
            for path in files:
                snapshot = getattr(adapter, "file_snapshot", None)
                snap = snapshot(path) if callable(snapshot) else lb1.file_snapshot(path)
                if not snap:
                    continue
                key = (appid, str(path))
                prev = self.save_state.get(key)
                fingerprint = getattr(adapter, "save_fingerprint", None)
                if callable(fingerprint):
                    snap = dict(snap)
                    snap["sha256"] = fingerprint(path)
                changed = prev is None or prev["sha256"] != snap["sha256"]
                if prev is None:
                    log(f"[{appid}] Save detected: {path} ({snap['size']} bytes, sha256 {snap['sha256'][:12]})")
                elif changed:
                    diff = diff_binary_saves(prev["data"], snap["data"], limit=16)
                    log(f"[{appid}] Save changed: {path.name} ({diff['changed_byte_count']} byte(s) changed)")
                    if diff["word_diffs"]:
                        preview = ", ".join(
                            f"{w['offset']}:{w['old_u32']}->{w['new_u32']}" for w in diff["word_diffs"][:8]
                        )
                        log(f"[{appid}]   u32 diffs: {preview}")
                if changed:
                    parse_path = getattr(adapter, "parse_save_path", None)
                    if callable(parse_path):
                        parsed = parse_path(path, snap["data"])
                    else:
                        parsed = adapter.parse_save(snap["data"])
                    if parsed is not None:
                        log(f"[{appid}]   Save: {adapter.format_save(parsed)}")
                        if parsed.get("checksum_ok") is False:
                            log(f"[{appid}]   Checksum mismatch; skipping unlocks for {path.name}.")
                        else:
                            def evaluate_current():
                                if appid in (21090, 21110, 21120):
                                    return adapter.evaluate_save_unlocks(
                                        parsed,
                                        is_reload_sav=(path.name.lower() == "reload.sav"),
                                        is_initial_scan=(key not in guard.files),
                                    )
                                if appid == 22320:
                                    return adapter.evaluate_save_unlocks(
                                        parsed,
                                        timestamp=snap.get("mtime"),
                                    )
                                return adapter.evaluate_save_unlocks(parsed)
                            unlocks, current_slugs, captured = guard.capture_save(
                                appid, adapter, parsed, evaluate_current)
                            unlocks = guard.save(appid, path, snap, parsed, unlocks, current_slugs, captured)
                            for slug, reason in unlocks:
                                self.announce(appid, slug, f"{reason} ({path.name})", sync=not self.args.no_sync)
                self.save_state[key] = snap
            guard.end_saves(appid)

    def _poll_lb1_memory(self, pid: int, exe_name: str, inspect: bool) -> None:
        if self.lb1_memory is None:
            return
        if not self.lb1_attached:
            if self.lb1_memory.attach(pid, exe_name):
                self.lb1_attached = True
                if self.lb1_memory.read_save_block(lb1.DATA_SHIFT_UPDATED) is not None:
                    self.lb1_shift = lb1.DATA_SHIFT_UPDATED
                elif self.lb1_memory.read_save_block(0) is not None:
                    self.lb1_shift = 0
                else:
                    self.lb1_shift = lb1.DATA_SHIFT_UPDATED
                log(f"[21000] Attached to {exe_name} (PID {pid}, shift +0x{self.lb1_shift:X}).")
            else:
                return
        shift = self.lb1_shift or 0
        block = self.lb1_memory.read_save_block(shift)
        if block is not None:
            parsed = lb1.parse_save_block(block)
            if parsed and parsed.get("checksum_ok") is not False:
                summary = lb1.format_save(parsed)
                if summary != self.lb1_last_mem_summary:
                    log("[21000] Memory save: " + summary)
                    self.lb1_last_mem_summary = summary
                guard = _protection(self)
                memory_unlocks = dict(lb1.save_unlocks(parsed))
                guard.observe(21000, "lb1:memory", set(memory_unlocks), session=pid,
                              source="in-memory save",
                              reasons={k: f"{v} (in-memory save)" for k, v in memory_unlocks.items()})
                for slug, reason in guard.drain(21000):
                    self.announce(21000, slug, reason, sync=not self.args.no_sync)
        values = self.lb1_memory.read_asl(shift)
        if values is None:
            self.lb1_memory.close()
            self.lb1_attached = False
            log("[21000] Detached from LEGOBatman.exe.")
            return
        if inspect:
            room = values.get("room_id")
            status = values.get("status")
            if status != self.lb1_prev_status:
                log(f"[21000] status={status} room={room}")
                self.lb1_prev_status = status

    def _poll_fear_memory(self, pid: int, exe_name: str, inspect: bool) -> None:
        if self.fear_memory is None or 21090 not in self.adapters:
            return
        adapter = self.adapters[21090]
        tracker = getattr(adapter, "tracker", None)
        if tracker is None:
            return
        if not self.fear_attached:
            if self.fear_memory.attach(pid):
                self.fear_attached = True
                log(f"[21090] Attached read-only to {exe_name} (PID {pid}).")
            else:
                return
        snap = self.fear_memory.read_snapshot()
        if snap is None:
            self.fear_memory.close()
            self.fear_attached = False
            tracker.reset_ram_baselines()
            log("[21090] Detached from FEAR.exe.")
            return
        guard = _protection(self)
        guard.attach(21090, adapter)
        tracker.process_ram_snapshot(snap)
        guard.initial_telemetry.add(21090)
        for slug, reason in guard.drain(21090):
            self.announce(21090, slug, reason, sync=not self.args.no_sync)
        if hasattr(adapter, "poll_live"):
            self._fear_live_polled = getattr(self, "_fear_live_polled", set())
            self._fear_live_polled.add(21090)
            _protected_telemetry(self, 21090, adapter, adapter.poll_live)

    def _poll_fear_ep_memory(self, pid: int, exe_name: str, inspect: bool) -> None:
        if self.fear_ep_memory is None or 21110 not in self.adapters:
            return
        adapter = self.adapters[21110]
        tracker = getattr(adapter, "tracker", None)
        if tracker is None:
            return
        if not self.fear_ep_attached:
            if self.fear_ep_memory.attach(pid):
                self.fear_ep_attached = True
                log(f"[21110] Attached read-only to {exe_name} (PID {pid}).")
            else:
                return
        snap = self.fear_ep_memory.read_snapshot()
        if snap is None:
            self.fear_ep_memory.close()
            self.fear_ep_attached = False
            tracker.reset_ram_baselines()
            log("[21110] Detached from FEARXP.exe.")
            return
        guard = _protection(self)
        guard.attach(21110, adapter)
        tracker.process_ram_snapshot(snap)
        guard.initial_telemetry.add(21110)
        for slug, reason in guard.drain(21110):
            self.announce(21110, slug, reason, sync=not self.args.no_sync)
        if hasattr(adapter, "poll_live"):
            self._fear_live_polled = getattr(self, "_fear_live_polled", set())
            self._fear_live_polled.add(21110)
            _protected_telemetry(self, 21110, adapter, adapter.poll_live)


    def _poll_fear_pm_memory(self, pid: int, exe_name: str, inspect: bool) -> None:
        if self.fear_pm_memory is None or 21120 not in self.adapters:
            return
        adapter = self.adapters[21120]
        tracker = getattr(adapter, "tracker", None)
        if tracker is None:
            return
        if not self.fear_pm_attached:
            if self.fear_pm_memory.attach(pid):
                self.fear_pm_attached = True
                log(f"[21120] Attached read-only to {exe_name} (PID {pid}).")
            else:
                return
        snap = self.fear_pm_memory.read_snapshot()
        if snap is None:
            self.fear_pm_memory.close()
            self.fear_pm_attached = False
            tracker.reset_ram_baselines()
            log("[21120] Detached from FEARXP2.exe.")
            return
        live_unlocks: list[tuple[str, str]] = []
        if hasattr(adapter, "poll_live"):
            # Read the bridge first so RAM weapon tracking can act only as a fallback.
            tracker.active_game_pid = pid
            self._fear_live_polled = getattr(self, "_fear_live_polled", set())
            self._fear_live_polled.add(21120)
            _protected_telemetry(self, 21120, adapter, adapter.poll_live)
        guard = _protection(self)
        guard.attach(21120, adapter)
        tracker.process_ram_snapshot(snap)
        guard.initial_telemetry.add(21120)
        for slug, reason in guard.drain(21120):
            self.announce(21120, slug, reason, sync=not self.args.no_sync)

    def poll_processes(self, inspect: bool = False) -> None:
        adapter, pid, exe_name = find_running_supported_game(self.adapters)
        detected = (adapter.appid, pid, exe_name) if adapter is not None and pid is not None and exe_name is not None else None
        _protection(self).update_process(self.active_process, detected)
        if adapter is None or pid is None or exe_name is None:
            if self.active_process is not None:
                log(f"[{self.active_process[0]}] Process exited: {self.active_process[2]} (PID {self.active_process[1]})")
                self.active_process = None
            if self.lb1_attached and self.lb1_memory is not None:
                self.lb1_memory.close()
                self.lb1_attached = False
            if self.fear_attached and self.fear_memory is not None:
                self.fear_memory.close()
                self.fear_attached = False
                fear_adapter = self.adapters.get(21090)
                if fear_adapter is not None and hasattr(fear_adapter, "tracker"):
                    fear_adapter.tracker.reset_ram_baselines()
            if self.fear_ep_attached and self.fear_ep_memory is not None:
                self.fear_ep_memory.close()
                self.fear_ep_attached = False
                ep_adapter = self.adapters.get(21110)
                if ep_adapter is not None and hasattr(ep_adapter, "tracker"):
                    ep_adapter.tracker.reset_ram_baselines()
            if self.fear_pm_attached and self.fear_pm_memory is not None:
                self.fear_pm_memory.close()
                self.fear_pm_attached = False
                pm_adapter = self.adapters.get(21120)
                if pm_adapter is not None and hasattr(pm_adapter, "tracker"):
                    pm_adapter.tracker.reset_ram_baselines()
            return

        current = (adapter.appid, pid, exe_name)
        if self.active_process != current:
            log(f"[{adapter.appid}] Detected running game: {adapter.title} ({exe_name}, PID {pid})")
            self.active_process = current

        if adapter.appid == 21000:
            self._poll_lb1_memory(pid, exe_name, inspect)
        elif adapter.appid == 21090:
            self._poll_fear_memory(pid, exe_name, inspect)
        elif adapter.appid == 21110:
            self._poll_fear_ep_memory(pid, exe_name, inspect)
        elif adapter.appid == 21120:
            self._poll_fear_pm_memory(pid, exe_name, inspect)

    def loop(self, inspect: bool = False) -> None:
        global _stop_requested
        write_pid_file()
        write_heartbeat()
        atexit.register(remove_pid_file)
        atexit.register(remove_heartbeat)
        heartbeat_stop = threading.Event()

        def heartbeat_worker() -> None:
            global _stop_requested
            while not heartbeat_stop.wait(2.0):
                if stop_requested_by_file():
                    _stop_requested = True
                if not heartbeat_stop.is_set():
                    write_heartbeat()

        heartbeat_thread = threading.Thread(target=heartbeat_worker, name="legacyachievements-heartbeat", daemon=True)
        heartbeat_thread.start()
        for sig_name in ("SIGTERM", "SIGINT"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    signal.signal(sig, _handle_stop_signal)
                except (ValueError, OSError):
                    pass

        names = ", ".join(f"{a.title} ({aid})" for aid, a in self.adapters.items())
        log(f"LegacyAchievements multi-game watcher started (PID {os.getpid()}) for: {names}")

        sync_remote = not (self.args.dry_run or self.args.no_sync)
        # Local data only: Steam and save watching start without waiting for HTTP.
        sync_live_catalogs(self.cfg, self.client, self.exports, sync_remote=False)
        self.sync_rules(sync_remote=False)
        for aid, exp in self.exports.items():
            for slug in exp.unlocked:
                self.unlocked_slugs[aid].add(slug)

        completed = threading.Event()
        worker: threading.Thread | None = None

        def launch_update_check() -> None:
            # Millennium's on_load starts an independent updater on every Steam startup.
            if not sync_remote or inspect:
                return
            if os.environ.get("LEGACYACHIEVEMENTS_UPDATER_MANAGED") == "1":
                return
            try:
                import plugin_updater
                managed = user_data_dir() / "updater.managed"
                if managed.is_file():
                    return
                if plugin_updater.is_disabled(dict(self.cfg)):
                    return
                if (PLUGIN_ROOT / ".git").exists() or (PLUGIN_ROOT / "metadata.json").is_file():
                    return
                plugin_updater.launch_from_watcher(PLUGIN_ROOT, config=self.args.config)
            except Exception as exc:
                log(f"Plugin update check skipped ({type(exc).__name__}).")

        def background_sync() -> None:
            try:
                result = live_sync.sync(
                    dict(self.cfg), user_library_dir(self.cfg), supported_appids_path(),
                    log=log, watcher_appids=ADAPTER_CLASSES.keys(),
                )
                if result.get("ok"):
                    for aid, exp in self.exports.items():
                        if _stop_requested:
                            break
                        try:
                            exp.register_ownership()
                        except Exception:
                            pass
            except Exception as exc:
                log(f"Background sync skipped ({type(exc).__name__}).")
            finally:
                completed.set()

        def launch_sync() -> None:
            nonlocal worker
            if sync_remote and lb1.config_flag(self.cfg, "auto_sync", True) and (worker is None or not worker.is_alive()):
                worker = threading.Thread(target=background_sync, name="legacyachievements-live-sync", daemon=True)
                worker.start()

        launch_sync()
        launch_update_check()
        self.poll_saves(announce_missing=True)
        self.capture_calibration()
        poll_s = max(0.1, float(self.cfg.get("poll_seconds") or 0.4))
        try:
            sync_interval = max(60.0, float(self.cfg.get("catalog_sync_interval_seconds") or 1800.0))
        except (TypeError, ValueError):
            sync_interval = 1800.0
        last_sync = time.monotonic()
        last_local_check = 0.0

        try:
            while not _stop_requested:
                now = time.monotonic()
                if completed.is_set() or now - last_local_check >= 2.0:
                    completed.clear()
                    last_local_check = now
                    for aid, exp in self.exports.items():
                        try:
                            if apply_live_catalog(exp):
                                exp.load_local()
                                exp.write("live catalog")
                                for slug in exp.unlocked:
                                    self.unlocked_slugs[aid].add(slug)
                                # Re-evaluate saves so restored or newly added achievements
                                # can unlock without requiring another save change.
                                _protection(self).reload.add(aid)
                                for key in [k for k in self.save_state if k[0] == aid]:
                                    self.save_state.pop(key, None)
                                reload_fn = getattr(exp.adapter, "reload_rules_if_changed", None)
                                if callable(reload_fn):
                                    reload_fn()
                        except Exception as exc:
                            log(f"[{aid}] Could not apply live catalog ({type(exc).__name__}).")
                self.reload_rules()
                self.poll_processes(inspect=inspect)
                self.poll_fear_live_bridges()
                self.poll_saves(announce_missing=False)
                self.poll_telemetry()
                self.capture_calibration()
                if sync_remote and (time.monotonic() - last_sync) >= sync_interval:
                    launch_sync()
                    last_sync = time.monotonic()
                geometry = self.adapters.get(8400)
                fast_adapters = []
                if geometry is not None and getattr(geometry, "_memory", None) is not None:
                    fast_adapters.append(geometry)
                legend = self.adapters.get(7000)
                if legend is not None and (
                    getattr(legend, "_backend", None) is not None or legend.has_pending()
                ):
                    fast_adapters.append(legend)
                underworld = self.adapters.get(8140)
                anniversary = self.adapters.get(8000)
                if fast_adapters or underworld is not None or anniversary is not None:
                    # Deliver unlocks captured by the fast memory samplers promptly.
                    deadline = time.monotonic() + poll_s
                    while not _stop_requested:
                        if any(fast.has_pending() for fast in fast_adapters):
                            break
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        if underworld is not None or anniversary is not None:
                            step = 0.02
                        else:
                            step = 0.025 if legend in fast_adapters else 0.05
                        time.sleep(min(step, remaining))
                        if underworld is not None and self.poll_underworld_live():
                            break
                        if anniversary is not None and self.poll_anniversary_live():
                            break
                        if any(fast.has_pending() for fast in fast_adapters):
                            break
                else:
                    time.sleep(poll_s)
        except KeyboardInterrupt:
            log("Stopped.")
        finally:
            for close_aid in (8400, 24880, 19900, 33230, 21670, 7000, 8140, 8000, 39510, 47810, 1238040):
                adapter_to_close = self.adapters.get(close_aid)
                if adapter_to_close is not None and hasattr(adapter_to_close, "close"):
                    adapter_to_close.close()
            heartbeat_stop.set()
            heartbeat_thread.join(timeout=1.0)
            if self.lb1_memory is not None:
                self.lb1_memory.close()
            self.toasts.wait(1.0)
            remove_heartbeat()
            remove_pid_file()
            log("Watcher exited cleanly.")


def run_test_unlock(cfg: dict[str, Any], args: argparse.Namespace, appid: int) -> int:
    adapter = get_adapter(appid)
    slug = args.slug or adapter.default_test_slug
    if slug not in adapter.catalog:
        log(f"Unknown slug '{slug}' for {adapter.title} ({appid}).")
        log("Example valid slugs: " + ", ".join(list(adapter.catalog.keys())[:8]))
        return 2
    client = MultiGameSiteClient(cfg, default_appid=appid)
    toasts = lb1.ToastQueue(enabled=not args.no_toast, cfg=cfg)
    log(f"[{appid}] Test unlock for '{slug}' ({adapter.catalog[slug]['title']}).")
    meta = None
    if args.dry_run or args.no_sync:
        log("Skipping site sync.")
        meta_ach = client.fetch_achievement_for(appid, slug) or {}
    else:
        meta = client.unlock_for(appid, slug)
        meta_ach = (meta or {}).get("achievement") or client.fetch_achievement_for(appid, slug) or {}
    cat_ach = adapter.catalog[slug]
    title = meta_ach.get("title") or cat_ach["title"]
    description = meta_ach.get("description") or cat_ach["description"]
    toasts.show(title, description, lb1.resolve_achievement_icon(slug, meta_ach, appid))
    exp = MultiGameSteamLibraryExport(cfg, adapter, client)
    exp.startup(sync=not (args.dry_run or args.no_sync))
    exp.mark_unlocked(slug)
    toasts.wait(8.0)
    if args.dry_run or args.no_sync:
        return 0
    return 0 if meta else 2


def run_inspect_save(cfg: dict[str, Any], args: argparse.Namespace, appid: int) -> int:
    adapter = get_adapter(appid)
    paths: list[Path] = []
    if args.inspect_save and args.inspect_save != "AUTO":
        p = Path(args.inspect_save)
        if not p.is_file():
            log(f"Save file not found: {p}")
            return 2
        paths = [p]
    else:
        paths = adapter.list_save_files(_extra_save_dirs(cfg, appid))
        if not paths:
            log(f"[{appid}] No save files found for {adapter.title}.")
            for d in adapter.save_dirs(_extra_save_dirs(cfg, appid)):
                log(f"  checked: {d}")
            return 1

    reports = []
    for p in paths:
        rep = adapter.inspect_save(
            p,
            search_studs=args.studs,
            search_gold_bricks=args.gold_bricks,
        )
        reports.append(rep)
        log(f"=== {adapter.title} ({appid}) Save Inspection ===")
        log(f"File: {rep['path']}")
        log(f"Size: {rep['size']} bytes | SHA-256: {rep['sha256'][:16]}...")
        log(f"Header (64B): {rep['header_hex'][:95]}")
        log(f"ASCII strings found: {len(rep['ascii_strings'])}")
        for s in rep["ascii_strings"][:10]:
            log(f"  {s['offset']}: {s['text']}")
        if rep["stud_matches"]:
            log(f"Stud matches ({args.studs}): " + ", ".join(f"{m['offset']}({m['type']})" for m in rep["stud_matches"][:10]))
        if rep["gold_brick_matches"]:
            log(f"Gold brick matches ({args.gold_bricks}): " + ", ".join(m["offset"] for m in rep["gold_brick_matches"][:10]))
        if rep["candidate_percentages"]:
            log("Candidate completion % floats: " + ", ".join(f"{c['offset']}={c['f32']}%" for c in rep["candidate_percentages"][:10]))

    out_path = Path(args.out) if args.out else (user_data_dir() / f"save_report_{appid}.json")
    _atomic_write_json(out_path, {"appid": appid, "game": adapter.title, "saves": reports})
    log(f"Wrote diagnostic report (secret-free) to: {out_path}")
    return 0


def run_diff_saves(old_path: str, new_path: str, out_file: str | None = None) -> int:
    p1, p2 = Path(old_path), Path(new_path)
    if not p1.is_file() or not p2.is_file():
        log(f"Both files must exist: {p1}, {p2}")
        return 2
    diff = diff_binary_saves(p1.read_bytes(), p2.read_bytes(), limit=100)
    log(f"Diff {p1.name} -> {p2.name}: {diff['changed_byte_count']} changed byte(s) ({diff['old_size']}B -> {diff['new_size']}B)")
    for w in diff["word_diffs"][:24]:
        extra = f" | f32 {w['old_f32']}->{w['new_f32']}" if "old_f32" in w else ""
        log(f"  {w['offset']}: u32 {w['old_u32']} -> {w['new_u32']} (delta {w['delta']:+d}){extra}")
    if out_file:
        _atomic_write_json(Path(out_file), diff)
        log(f"Wrote diff JSON to: {out_file}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="LegacyAchievements unified multi-game watcher")
    p.add_argument("--appid", default="auto", help="Steam AppID (21000, 213330, 32440, 32330, 21090, 21110, 21120, 16450, 22320, 32370, 12200, 15700, 15710, 9480, 46500, 46510, 17410, 6860, 6850, 247430, 22370, 48190, 15100, 19680, 13520, 10090, 8400, 24880, 19900, 33230, 21670, 7000, 8140, 8000, 39510, 47810, 1238040) or 'auto'")
    p.add_argument("--config", default="", help="Optional explicit path to config.json")
    p.add_argument("--test-unlock", action="store_true", help="Show toast and sync one test achievement")
    p.add_argument("--slug", default="", help="Achievement slug for --test-unlock")
    p.add_argument("--list-saves", action="store_true", help="List detected save files for enabled games and exit")
    p.add_argument("--inspect-save", nargs="?", const="AUTO", default=None, help="Inspect binary save structure")
    p.add_argument("--studs", type=int, default=None, help="Optional stud count to search for during --inspect-save")
    p.add_argument("--gold-bricks", type=int, default=None, help="Optional Gold Brick count during --inspect-save")
    p.add_argument("--out", default="", help="Output JSON path for --inspect-save or --diff-saves")
    p.add_argument("--diff-saves", nargs=2, metavar=("OLD", "NEW"), help="Compare two binary save snapshots")
    p.add_argument("--sync-library", action="store_true", help="Sync live site catalogs, Steam library JSON + rarity and exit")
    p.add_argument("--inspect", action="store_true", help="Verbose live memory/save logging")
    p.add_argument("--dry-run", action="store_true", help="Detect unlocks without POSTing to the site")
    p.add_argument("--no-sync", action="store_true", help="Skip site API calls")
    p.add_argument("--no-toast", action="store_true", help="Disable desktop toast popup")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    explicit = Path(args.config) if args.config else None
    if not args.diff_saves:
        try:
            import auto_config
            auto_config.initialize(primary_config_path(), fallback_config_path(), DEFAULT_MULTI_CONFIG,
                                   explicit=explicit, log=log)
        except Exception as exc:
            log(f"Automatic configuration skipped ({type(exc).__name__}).")
    cfg = load_multi_config(explicit)

    if args.diff_saves:
        return run_diff_saves(args.diff_saves[0], args.diff_saves[1], args.out or None)

    appids = resolve_target_appids(cfg, args.appid)
    log(f"Config: {cfg.get('_config_path')} | Data dir: {user_data_dir()}")
    log(f"Site: {cfg.get('site_url')} | Profile: {cfg.get('username')}")
    log(f"Games: {', '.join(str(a) for a in appids)}")

    if args.inspect_save is not None:
        target = appids[0] if args.appid != "auto" else 213330
        return run_inspect_save(cfg, args, target)

    if args.list_saves:
        for aid in appids:
            adapter = get_adapter(aid)
            extra = _extra_save_dirs(cfg, aid)
            files = adapter.list_save_files(extra)
            log(f"=== {adapter.title} ({aid}) ===")
            if not files:
                log("  No save files found.")
                for d in adapter.save_dirs(extra):
                    log(f"    checked: {d}")
            for path in files:
                snap = lb1.file_snapshot(path)
                if snap:
                    log(f"  {path} ({snap['size']} bytes, sha256 {snap['sha256'][:12]})")
                    parsed = adapter.parse_save(snap["data"])
                    if parsed:
                        log(f"    {adapter.format_save(parsed)}")
        return 0

    if args.sync_library:
        client = MultiGameSiteClient(cfg, default_appid=appids[0] if appids else 213330)
        adapters = create_adapters(appids)
        exports = {aid: MultiGameSteamLibraryExport(cfg, ad, client) for aid, ad in adapters.items()}
        sync_live_catalogs(cfg, client, exports, sync_remote=not (args.dry_run or args.no_sync))
        return 0

    if args.test_unlock:
        target = appids[0] if args.appid != "auto" else 213330
        return run_test_unlock(cfg, args, target)

    watcher = MultiGameWatcher(cfg, args, appids)
    watcher.loop(inspect=args.inspect or args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
