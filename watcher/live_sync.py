"""Background live catalog, icon and unlock-rule synchronization (v0.4.2)."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import calibration
import lego_batman_watcher as lb1

VERSION = "0.4.2"
MIN_CACHE_VERSION = "0.4.0"
DEFAULT_SITE_URL = "https://legacyachievements.vercel.app"
LEGACY_SITE_URL = "https://legacyachievements-git-main-legacy-achievements.vercel.app"
FORMAT = "legacyachievements-live-v1"
PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,180}$")
PNG = b"\x89PNG\r\n\x1a\n"
ICON_LIMIT = 512 * 1024
JSON_LIMIT = 2 * 1024 * 1024
_lock = threading.RLock()


def read_json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def atomic_write(path: Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        # Windows readers (Steam) can briefly hold the destination open.
        for attempt in range(5):
            try:
                os.replace(name, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05)
    finally:
        try:
            if os.path.exists(name):
                os.unlink(name)
        except OSError:
            pass


def write_json(path: Path, doc: Any) -> None:
    atomic_write(path, (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def migrate_site(cfg: dict) -> dict:
    """Move saved copies of the former protected preview default to the public site."""
    for key in ("site_url", "api_base_url"):
        value = cfg.get(key)
        if isinstance(value, str) and value.strip().rstrip("/") == LEGACY_SITE_URL:
            # Keep the preview only if the user explicitly configured access to it.
            if not str(cfg.get("vercel_bypass_token") or "").strip():
                cfg[key] = DEFAULT_SITE_URL
    return cfg


def site_url(cfg: dict) -> str:
    return str(cfg.get("api_base_url") or cfg.get("site_url") or DEFAULT_SITE_URL).strip().rstrip("/")


def version_tuple(value: Any) -> tuple:
    try:
        return tuple(int(x) for x in str(value).split("."))
    except (TypeError, ValueError):
        return (0,)


def load_cached(lib: Path, appid: int) -> dict | None:
    doc = read_json(Path(lib) / "games" / f"{int(appid)}.json")
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        return None
    if doc.get("appid") != int(appid) or not isinstance(doc.get("achievements"), list):
        return None
    # A newer plugin installation supersedes catalogs cached by an older release.
    if version_tuple(doc.get("plugin_version")) < version_tuple(MIN_CACHE_VERSION):
        return None
    seen = set()
    for a in doc["achievements"]:
        if not isinstance(a, dict) or not isinstance(a.get("slug"), str) or not SLUG.fullmatch(a["slug"]):
            return None
        if a["slug"] in seen:
            return None
        seen.add(a["slug"])
    return doc


def appid_of(obj: Any) -> int | None:
    if not isinstance(obj, dict):
        return None
    for key in ("appid", "steamAppId", "steam_app_id", "appId", "steam_appid"):
        if obj.get(key) is not None:
            try:
                n = int(obj[key])
                return n if 0 < n <= 4294967295 else None
            except (TypeError, ValueError):
                return None
    return None


def origin(url: str) -> tuple:
    p = urllib.parse.urlsplit(url)
    return p.scheme.lower(), p.hostname, p.port or (443 if p.scheme == "https" else 80)


class SyncError(Exception):
    pass


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme not in ("http", "https"):
            raise SyncError("unsupported redirect")
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and origin(req.full_url) != origin(newurl):
            for h in list(new.headers):
                if h.lower() in ("authorization", "cookie", "x-vercel-protection-bypass"):
                    del new.headers[h]
            for h in list(new.unredirected_hdrs):
                if h.lower() in ("authorization", "cookie", "x-vercel-protection-bypass"):
                    del new.unredirected_hdrs[h]
        return new


class Client:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.base = site_url(cfg)
        p = urllib.parse.urlsplit(self.base)
        if p.scheme not in ("http", "https") or not p.hostname:
            raise SyncError("invalid site_url")
        try:
            timeout = float(cfg.get("sync_timeout_seconds") or 6)
        except (TypeError, ValueError):
            timeout = 6.0
        self.timeout = min(8.0, max(0.1, timeout))
        self.cookie = ""
        self.opener = urllib.request.build_opener(Redirects())
        self.offline = threading.Event()
        self.network_failures = 0
        self.failure_lock = threading.Lock()

    def url(self, path: str) -> str:
        return urllib.parse.urljoin(self.base + "/", path)

    def request(self, url: str, limit: int = JSON_LIMIT, extra: dict | None = None,
                body: dict | None = None, icon: bool = False):
        if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
            raise SyncError("unsupported URL")
        headers = {
            "Accept": "image/png" if icon else "application/json",
            "User-Agent": "LegacyAchievementsWatcher/" + VERSION,
        }
        if origin(url) == origin(self.base):
            bypass = str(self.cfg.get("vercel_bypass_token") or "").strip()
            token = str(self.cfg.get("api_token") or "").strip()
            if bypass:
                headers["x-vercel-protection-bypass"] = bypass
            if token:
                headers["Authorization"] = "Bearer " + token
            elif self.cookie:
                headers["Cookie"] = self.cookie
        headers.update(extra or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if body is not None else "GET")
        start = time.monotonic()
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                chunks = []
                size = 0
                while True:
                    chunk = resp.read1(min(65536, limit + 1 - size)) if hasattr(resp, "read1") else resp.read(min(65536, limit + 1 - size))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > limit:
                        raise SyncError("response too large")
                    if time.monotonic() - start > self.timeout:
                        raise TimeoutError("request deadline exceeded")
                return int(resp.status), b"".join(chunks), resp.headers
        except urllib.error.HTTPError as exc:
            code = exc.code
            hdrs = exc.headers
            exc.close()
            if code == 304:
                return 304, b"", hdrs
            raise SyncError(f"HTTP {code}") from None

    def json(self, path: str, body: dict | None = None):
        status, raw, headers = self.request(self.base + path, body=body)
        if status != 200:
            raise SyncError(f"HTTP {status}")
        try:
            return json.loads(raw.decode("utf-8-sig")), headers
        except (ValueError, UnicodeError):
            raise SyncError("site did not return JSON") from None

    def login(self) -> None:
        if self.cfg.get("api_token") or not self.cfg.get("username") or not self.cfg.get("password"):
            return
        try:
            _, headers = self.json("/api/auth/login", {
                "login": str(self.cfg["username"]),
                "password": str(self.cfg["password"]),
            })
            cookies = headers.get_all("Set-Cookie") if hasattr(headers, "get_all") else []
            for c in cookies or []:
                m = re.search(r"(?:^|[\s,])la_session=([^;,\s]+)", c)
                if m:
                    self.cookie = "la_session=" + m.group(1)
        except Exception:
            pass


def valid_png(data: bytes | None) -> bool:
    if not data or len(data) < 45 or len(data) > ICON_LIMIT:
        return False
    if data[:8] != PNG or data[12:16] != b"IHDR":
        return False
    if struct.unpack(">II", data[16:24]) != (256, 256):
        return False
    return data[-8:-4] == b"IEND"


def file_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def truth(v: Any) -> bool:
    return v in (True, 1, "1", "true")


def local_unlocks(lib: Path, appid: int) -> dict[str, int]:
    out: dict[str, int] = {}
    for path in (
        Path(lib) / f"{appid}.json",
        Path(lib) / "games" / f"{appid}.json",
    ):
        doc = read_json(path)
        if isinstance(doc, (dict, list)):
            try:
                for slug, when in lb1._unlocked_from_library_doc(doc).items():
                    out[slug] = when or out.get(slug, 0)
            except Exception:
                pass
    state = read_json(Path(lib) / f"{appid}.watcher-state.json")
    if isinstance(state, dict) and isinstance(state.get("unlocked"), dict):
        for slug, when in state["unlocked"].items():
            out[str(slug)] = lb1._to_unix_seconds(when) or out.get(str(slug), 0)
    return out


def first(item: dict, *keys, default=None):
    for key in keys:
        if key in item and item[key] is not None:
            return item[key]
    return default


def number(value: Any, default: float = 0) -> float:
    try:
        n = float(value)
        return n if math.isfinite(n) else default
    except (TypeError, ValueError):
        return default


def normalize_game(lib: Path, appid: int, game: dict, base: str) -> dict:
    items = game.get("achievements")
    if not isinstance(items, list):
        raise SyncError("achievement list missing")
    remote_id = appid_of(game)
    if remote_id is not None and remote_id != appid:
        raise SyncError("game AppID mismatch")
    bundled = read_json(PLUGIN_ROOT / "data" / f"{appid}.json")
    bundled = bundled if isinstance(bundled, dict) else {}
    base_items = {a["slug"]: a for a in bundled.get("achievements", []) if isinstance(a, dict) and a.get("slug")}
    unlocked = local_unlocks(lib, appid)
    site_unlocked = {str(s) for s in (game.get("unlockedSlugs") or []) if s}
    achievements = []
    seen = set()
    for order, item in enumerate(items):
        if not isinstance(item, dict):
            raise SyncError("invalid achievement")
        slug = str(item.get("slug") or "")
        if not SLUG.fullmatch(slug) or ".." in slug or slug in seen:
            raise SyncError("invalid or duplicate achievement slug")
        seen.add(slug)
        old = base_items.get(slug, {})
        is_unlocked = (
            truth(item.get("unlocked", item.get("achieved")))
            or bool(item.get("unlockedAt") or item.get("unlocked_at"))
            or slug in site_unlocked
            or slug in unlocked
        )
        when = lb1._to_unix_seconds(first(item, "unlocked_at", "unlockedAt")) or unlocked.get(slug, 0)
        pct = round(max(0.0, min(100.0, number(first(item, "unlockPercent", "global_pct", "rarity", default=0)))), 1)
        count = item.get("unlockCount")
        icon = first(item, "customIconUrl", "custom_icon_url") or first(item, "iconUrl", "icon_url", "icon") or f"/icons/{appid}/{slug}.png"
        locked = first(item, "customIconLockedUrl", "custom_icon_locked_url") or first(
            item, "iconLockedUrl", "lockedIconUrl", "locked_icon_url", "icon_locked_url", "iconLocked", "icon_locked"
        ) or f"/icons/{appid}/locked/{slug}.png"
        achievements.append({
            "slug": slug,
            "title": str(first(item, "title", "name", default=slug)),
            "description": str(first(item, "description", default="")),
            "points": int(number(first(item, "points", "gamerscore", default=0))),
            "category": str(first(item, "category", default=old.get("category", "Progression"))),
            "order": int(number(first(item, "displayOrder", "display_order", "order", default=order), order)),
            "hidden": truth(first(item, "hidden", "isSecret", "is_secret", default=old.get("hidden", False))),
            "unlocked": bool(is_unlocked),
            "unlocked_at": int(when or 0) if is_unlocked else 0,
            "global_pct": pct,
            "unlockPercent": pct,
            "unlockCount": int(count) if isinstance(count, (int, float)) and not isinstance(count, bool) else None,
            "icon": f"{slug}.png",
            "icon_locked": f"locked/{slug}.png",
            "icon_url": str(icon),
            "locked_icon_url": str(locked),
        })
    achievements.sort(key=lambda a: (a["order"], a["slug"]))
    return {
        "format": FORMAT,
        "plugin_version": VERSION,
        "appid": appid,
        "game": str(game.get("title") or game.get("name") or game.get("game") or bundled.get("game") or f"App {appid}"),
        "site_url": base,
        "generated_by": "legacyachievements_watcher.py",
        "updated_at": int(time.time()),
        "achievement_count": len(achievements),
        "total_points": sum(a["points"] for a in achievements),
        "achievements": achievements,
    }


def icon_candidates(client: Client, appid: int, a: dict, locked: bool) -> list[str]:
    slug = a["slug"]
    ref = str(a.get("locked_icon_url" if locked else "icon_url") or "").strip()
    standard = f"{client.base}/icons/{appid}/" + (f"locked/{slug}.png" if locked else f"{slug}.png")
    urls = []
    if ref and "/api/badges/" not in ref:
        p = urllib.parse.urlsplit(ref)
        if p.scheme in ("http", "https"):
            urls.append(ref)
        elif ref.startswith("/") and not ref.startswith("//"):
            urls.append(urllib.parse.urljoin(client.base + "/", ref))
        elif not p.scheme and not ref.startswith("//") and ".." not in ref:
            urls.append(f"{client.base}/icons/{appid}/{ref}")
    if standard not in urls:
        urls.append(standard)
    return urls


def sync_icon(client: Client, lib: Path, appid: int, a: dict, locked: bool, previous: dict) -> tuple:
    slug = a["slug"]
    rel = f"{slug}_locked.png" if locked else f"{slug}.png"
    dest = lib / "icons" / str(appid) / rel
    key = f"{appid}/{rel}"
    current = file_bytes(dest)
    exists = valid_png(current)
    for url in icon_candidates(client, appid, a, locked):
        if client.offline.is_set():
            break
        try:
            headers = {}
            if exists and previous.get("url") == url:
                if previous.get("etag"):
                    headers["If-None-Match"] = previous["etag"]
                elif previous.get("last_modified"):
                    headers["If-Modified-Since"] = previous["last_modified"]
            status, data, hdrs = client.request(url, limit=ICON_LIMIT, extra=headers, icon=True)
            if status == 304 and exists:
                return key, "unchanged", previous
            if status != 200 or not valid_png(data):
                continue
            digest = hashlib.sha256(data).hexdigest()
            changed = current != data
            if changed:
                atomic_write(dest, data)
            meta = {
                "url": url,
                "sha256": digest,
                "etag": hdrs.get("ETag", "") if hdrs else "",
                "last_modified": hdrs.get("Last-Modified", "") if hdrs else "",
            }
            return key, "downloaded" if changed else "unchanged", meta
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            with client.failure_lock:
                client.network_failures += 1
                if client.network_failures >= 8:
                    client.offline.set()
            break
        except Exception:
            continue
    return key, "failed", previous


def prune_icons(lib: Path, appid: int, doc: dict, previous: dict | None) -> None:
    """Remove only cached icon files known to belong to removed achievements."""
    active = {a["slug"] for a in doc["achievements"]}
    known = set()
    for old in (
        previous,
        read_json(lib / f"{appid}.json"),
        read_json(PLUGIN_ROOT / "data" / f"{appid}.json"),
    ):
        if isinstance(old, dict) and isinstance(old.get("achievements"), list):
            for a in old["achievements"]:
                if isinstance(a, dict) and isinstance(a.get("slug"), str):
                    known.add(a["slug"])
    folder = lib / "icons" / str(appid)
    keep = set()
    for slug in active:
        keep.update({folder / f"{slug}.png", folder / f"{slug}_locked.png", folder / "locked" / f"{slug}.png"})
    for slug in known - active:
        if not SLUG.fullmatch(slug) or ".." in slug:
            continue
        for path in (folder / f"{slug}.png", folder / f"{slug}_locked.png", folder / "locked" / f"{slug}.png"):
            if path not in keep:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass


def sync(cfg: dict, lib: Path, supported_path: Path, log=print, watcher_appids=(), sync_rules: bool = True) -> dict:
    """Synchronize once. Failures preserve the last good cache and never escape."""
    with _lock:
        try:
            return _sync(cfg, Path(lib), Path(supported_path), log, set(watcher_appids), sync_rules)
        except Exception as exc:
            log(f"Live catalog sync skipped ({type(exc).__name__}); using cached or bundled data.")
            return {"ok": False, "source": "fallback", "error": type(exc).__name__, "games": [], "icons": {}}


def _sync(cfg, lib, supported_path, log, watcher_appids, sync_rules):
    try:
        client = Client(cfg)
        client.login()
        payload, _ = client.json("/api/games")
        games = payload if isinstance(payload, list) else first(payload, "games", "data", "items") if isinstance(payload, dict) else None
        if not isinstance(games, list):
            raise SyncError("invalid games response")
    except Exception as exc:
        reason = str(exc) if isinstance(exc, SyncError) else type(exc).__name__
        log(f"Live catalog sync unavailable ({reason}); using cached or bundled data.")
        return {"ok": False, "source": "fallback", "error": reason, "games": [], "icons": {}}

    listed: dict[int, dict] = {}
    for g in games:
        aid = appid_of(g)
        if aid and aid not in listed:
            listed[aid] = g
    if games and not listed:
        log("Live catalog sync returned no valid games; using cached or bundled data.")
        return {"ok": False, "source": "fallback", "error": "invalid games", "games": [], "icons": {}}

    def fetch(aid: int):
        g = listed[aid]
        try:
            if isinstance(g.get("achievements"), list):
                detail = g
            else:
                payload, _ = client.json(f"/api/games/{aid}")
                if not isinstance(payload, dict):
                    raise SyncError("invalid game response")
                detail = payload.get("game") if isinstance(payload.get("game"), dict) else payload
                detail = dict(detail)
                if "achievements" not in detail and isinstance(payload.get("achievements"), list):
                    detail["achievements"] = payload["achievements"]
                if "unlockedSlugs" not in detail and isinstance(payload.get("unlockedSlugs"), list):
                    detail["unlockedSlugs"] = payload["unlockedSlugs"]
            return aid, normalize_game(lib, aid, detail, client.base), None
        except Exception as exc:
            return aid, None, str(exc) if isinstance(exc, SyncError) else type(exc).__name__

    fresh: dict[int, dict] = {}
    errors: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="la-catalog") as pool:
        for aid, doc, err in pool.map(fetch, listed):
            if doc is None:
                errors[str(aid)] = err or "unknown"
                log(f"[{aid}] Live catalog unavailable ({err}); keeping previous data.")
                continue
            path = lib / "games" / f"{aid}.json"
            previous = read_json(path)
            try:
                prune_icons(lib, aid, doc, previous if isinstance(previous, dict) else None)
                write_json(path, doc)
                fresh[aid] = doc
                log(f"[{aid}] Live catalog synced: {len(doc['achievements'])} achievements, {doc['total_points']} points.")
            except OSError as exc:
                errors[str(aid)] = type(exc).__name__

    # Games removed from the site lose their live cache. Built-in games remain
    # available through the bundled fallback.
    games_dir = lib / "games"
    if games_dir.is_dir():
        for path in games_dir.glob("*.json"):
            if path.stem.isdigit() and int(path.stem) not in listed:
                try:
                    old = read_json(path)
                    if isinstance(old, dict):
                        prune_icons(lib, int(path.stem), {"achievements": []}, old)
                    path.unlink()
                except OSError:
                    pass

    index_games = []
    for aid, g in sorted(listed.items()):
        doc = load_cached(lib, aid)
        bundled = read_json(PLUGIN_ROOT / "data" / f"{aid}.json")
        fallback = bundled if isinstance(bundled, dict) else {}
        entries = (doc or fallback).get("achievements") or []
        index_games.append({
            "appid": aid,
            "title": str((doc or {}).get("game") or g.get("title") or fallback.get("game") or f"App {aid}"),
            "achievement_count": len(entries),
            "total_points": sum(int(number(a.get("points"))) for a in entries if isinstance(a, dict)),
            "has_watcher": aid in watcher_appids,
            "source": "live" if doc else "bundled" if fallback else "none",
            "path": f"games/{aid}.json" if doc else "",
        })
    index = {
        "format": "legacyachievements-catalog-v1",
        "plugin_version": VERSION,
        "site_url": client.base,
        "updated_at": int(time.time()),
        "source": "site",
        "appids": [g["appid"] for g in index_games],
        "games": index_games,
    }
    write_json(lib / "catalog.json", index)

    # Keep built-in fallback games discoverable even if absent from the site.
    supported = {g["appid"]: g for g in index_games}
    for path in sorted((PLUGIN_ROOT / "data").glob("*.json")):
        if path.stem.isdigit() and int(path.stem) not in supported:
            aid = int(path.stem)
            b = read_json(path) or {}
            supported[aid] = {
                "appid": aid, "title": b.get("game") or f"App {aid}",
                "achievement_count": len(b.get("achievements") or []),
                "has_watcher": aid in watcher_appids,
            }
    write_json(supported_path, {
        "format": "legacyachievements-supported-v1",
        "updated_at": int(time.time()),
        "source": "site",
        "appids": sorted(supported),
        "games": [supported[a] for a in sorted(supported)],
    })

    rules = {}
    if sync_rules:
        rule_cfg = dict(cfg)
        rule_cfg["api_base_url"] = client.base
        rule_cfg["site_url"] = client.base

        def fetch_rule(aid):
            try:
                return aid, calibration.sync_remote_rules(rule_cfg, lib, [aid], log=log).get(aid)
            except Exception as exc:
                return aid, type(exc).__name__

        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="la-rules") as pool:
            rules = dict(pool.map(fetch_rule, sorted(listed)))

    manifest_path = lib / "icons-manifest.json"
    manifest = read_json(manifest_path)
    manifest = manifest if isinstance(manifest, dict) else {}
    jobs = [(aid, a, locked) for aid, doc in fresh.items() for a in doc["achievements"] for locked in (False, True)]

    def run_icon(job):
        aid, a, locked = job
        rel = f"{a['slug']}_locked.png" if locked else f"{a['slug']}.png"
        prev = manifest.get(f"{aid}/{rel}")
        return sync_icon(client, lib, aid, a, locked, prev if isinstance(prev, dict) else {})

    stats = {"checked": len(jobs), "downloaded": 0, "unchanged": 0, "failed": 0}
    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="la-icons") as pool:
        for key, status, meta in pool.map(run_icon, jobs):
            stats[status] += 1
            if meta:
                manifest[key] = meta

    # Drop manifest entries for removed games and achievements.
    active_keys = set()
    for aid in listed:
        doc = load_cached(lib, aid)
        if doc:
            for a in doc["achievements"]:
                active_keys.add(f"{aid}/{a['slug']}.png")
                active_keys.add(f"{aid}/{a['slug']}_locked.png")
    manifest = {k: v for k, v in manifest.items() if k in active_keys}
    write_json(manifest_path, manifest)
    log(f"Live icon sync: {stats['downloaded']} downloaded or updated, {stats['unchanged']} unchanged, {stats['failed']} unavailable.")
    return {
        "ok": bool(fresh) or not listed,
        "source": "site" if fresh or not listed else "fallback",
        "games": sorted(fresh),
        "errors": errors,
        "rules": rules,
        "icons": stats,
    }
