"""Automatic plugin updates from public GitHub Releases.

Millennium's own updater only handles plugins installed through the Steam Homebrew
store. This updater covers installations from GitHub Release zip files.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

import live_sync

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
MAX_ZIP = 100 * 1024 * 1024
MAX_EXPANDED = 250 * 1024 * 1024
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def parse_version(value):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(value or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def fetch(url: str, limit: int, timeout: int = 8) -> bytes:
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or p.hostname not in ("api.github.com", "github.com"):
        raise ValueError("unexpected update URL")
    req = urllib.request.Request(url, headers={
        "User-Agent": "LegacyAchievementsUpdater/" + live_sync.VERSION,
        "Accept": "application/vnd.github+json" if p.hostname == "api.github.com" else "application/octet-stream",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final = urllib.parse.urlsplit(resp.geturl())
        host = final.hostname or ""
        if final.scheme != "https" or not (
            host in ("api.github.com", "github.com") or host.endswith(".githubusercontent.com")
        ):
            raise ValueError("unexpected update redirect")
        data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError("update response too large")
    return data


def unpack(data: bytes, expected_version: str) -> dict[str, bytes]:
    files = {}
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            name = info.filename
            if "\\" in name or name.startswith("/") or ":" in name:
                raise ValueError("unsafe path in update")
            parts = PurePosixPath(name).parts
            if not parts or parts[0] != "legacyachievements" or ".." in parts:
                raise ValueError("unsafe path in update")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("symlink in update")
            if info.is_dir():
                continue
            rel = PurePosixPath(*parts[1:])
            if not parts[1:]:
                raise ValueError("invalid update file")
            if rel.name == "config.json" or rel.name.startswith(".env") or ".git" in rel.parts:
                continue
            total += info.file_size
            if total > MAX_EXPANDED:
                raise ValueError("update is too large")
            key = rel.as_posix()
            if key in files:
                raise ValueError("duplicate file in update")
            files[key] = z.read(info)
    for required in ("plugin.json", "backend/main.lua", "watcher/legacyachievements_watcher.py"):
        if required not in files:
            raise ValueError("update is missing " + required)
    plugin = json.loads(files["plugin.json"].decode("utf-8-sig"))
    if plugin.get("name") != "legacyachievements" or parse_version(plugin.get("version")) != parse_version(expected_version):
        raise ValueError("update manifest does not match release")
    return files


def install(root: Path, files: dict[str, bytes]) -> None:
    root = Path(root).resolve()
    backups = {}
    written = []
    # Write the manifest last so an interrupted update is retried.
    order = sorted(k for k in files if k != "plugin.json") + ["plugin.json"]
    for key in order:
        dest = (root / key).resolve()
        if root != dest and root not in dest.parents:
            raise ValueError("unsafe update destination")
        backups[key] = dest.read_bytes() if dest.is_file() else None
    try:
        for key in order:
            dest = root / key
            if backups[key] == files[key]:
                continue
            live_sync.atomic_write(dest, files[key])
            written.append(key)
    except Exception:
        for key in reversed(written):
            try:
                if backups[key] is None:
                    (root / key).unlink(missing_ok=True)
                else:
                    live_sync.atomic_write(root / key, backups[key])
            except OSError:
                pass
        raise


def check_for_update(cfg: dict, log=print, root: Path = PLUGIN_ROOT, getter=None) -> dict:
    """Check and install a newer release. Never raises."""
    try:
        if (cfg.get("auto_update_plugin", True) in (False, 0, "0", "false")
                or cfg.get("auto_update", True) in (False, 0, "0", "false")):
            return {"status": "disabled"}
        root = Path(root)
        if (root / ".git").exists():
            return {"status": "development_checkout"}
        # Let Millennium manage copies installed from its own store.
        if (root / "metadata.json").is_file():
            return {"status": "millennium_managed"}
        plugin = live_sync.read_json(root / "plugin.json") or {}
        repo = str(plugin.get("github_repository") or "").strip()
        if not REPO_RE.fullmatch(repo):
            return {"status": "not_configured"}
        get = getter or fetch
        try:
            release = json.loads(get(f"https://api.github.com/repos/{repo}/releases/latest", 2 * 1024 * 1024).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return {"status": "no_release"}
            raise
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            return {"status": "no_release"}
        latest = parse_version(release.get("tag_name"))
        current = parse_version(plugin.get("version"))
        if not latest or not current:
            raise ValueError("invalid release version")
        if latest <= current:
            return {"status": "up_to_date"}
        version = ".".join(str(n) for n in latest)
        asset_name = f"legacyachievements-all-in-one-v{version}.zip"
        assets = {a.get("name"): a for a in release.get("assets") or [] if isinstance(a, dict)}
        asset = assets.get(asset_name)
        if not asset:
            raise ValueError("release has no plugin zip")

        def asset_url(a):
            url = str(a.get("browser_download_url") or "")
            prefix = f"https://github.com/{repo}/releases/download/"
            if not url.startswith(prefix):
                raise ValueError("unexpected release asset URL")
            return url

        digest = str(asset.get("digest") or "")
        expected = digest[7:].lower() if digest.startswith("sha256:") else ""
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            checksum = assets.get(asset_name + ".sha256")
            if not checksum:
                raise ValueError("release has no SHA-256 checksum")
            text = get(asset_url(checksum), 4096).decode("ascii", errors="ignore").strip()
            expected = text.split()[0].lower() if text else ""
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError("invalid release checksum")
        data = get(asset_url(asset), MAX_ZIP)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("release checksum mismatch")
        files = unpack(data, version)
        install(root, files)
        log(f"LegacyAchievements updated to v{version}. Restart Steam to use the new version.")
        return {"status": "updated", "version": version}
    except Exception as exc:
        reason = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else (
            str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        )
        log(f"Plugin update check skipped ({reason}).")
        return {"status": "error", "error": reason}
