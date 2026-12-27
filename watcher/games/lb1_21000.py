"""LEGO Batman: The Videogame (Steam AppID 21000) adapter.

Delegates directly to the verified LEGO Batman 1 parser, LiveSplit V4 ASL
memory hooks in lego_batman_watcher.py, and adds live bridge tracking.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import lego_batman_watcher as lb1

from . import lb1_bridge
from .base import GameAdapter


def _build_catalog() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for order, (slug, meta) in enumerate(lb1.ACHIEVEMENT_CATALOG.items()):
        out[slug] = {
            "title": meta.get("title") or slug,
            "description": meta.get("description") or "",
            "points": int(meta.get("points") or 0),
            "category": lb1.ACHIEVEMENT_CATEGORIES.get(slug, "Progression"),
            "order": order,
            "hidden": False,
        }
    return out


class LegoBatman1Adapter(GameAdapter):
    appid = 21000
    title = "LEGO Batman: The Videogame"
    short_name = "lb1"
    process_names = lb1.PROCESS_NAMES
    default_test_slug = "hero"
    catalog = _build_catalog()
    detection_status = "live_and_save_verified"

    def __init__(
        self,
        *,
        live_path: Path | None = None,
        game_dirs: list[Path] | None = None,
        auto_install: bool | None = None,
    ):
        self._live_path = Path(live_path) if live_path is not None else None
        self._game_dirs = [Path(p) for p in game_dirs] if game_dirs is not None else None
        self.auto_install = (sys.platform == "win32") if auto_install is None else auto_install
        self._last_install: float | None = None
        self._install_status: dict[str, str] = {}
        self._live_cache_key: tuple | None = None
        self._live_cache: list[str] = []

    def _ensure_bridges(self) -> None:
        if not self.auto_install:
            return
        now = time.monotonic()
        if self._last_install is not None and now - self._last_install < 60.0:
            return
        self._last_install = now
        try:
            dirs = self._game_dirs if self._game_dirs is not None else lb1_bridge.discover_game_dirs()
            running = bool(lb1_bridge._processes()) if dirs else False
            for game in dirs:
                status = lb1_bridge.install_bridge(game, running=running)
                if self._install_status.get(str(game)) != status:
                    lb1_bridge.LOG.info("LEGO Batman bridge %s: %s", game, status)
                    self._install_status[str(game)] = status
        except Exception as exc:
            lb1_bridge.LOG.warning("LEGO Batman bridge discovery skipped: %s", exc)

    def poll_telemetry(self) -> list[tuple[str, str]]:
        path = self._live_path or lb1_bridge.live_state_path()
        try:
            st = path.stat()
            key = (str(path), st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
            if key != self._live_cache_key:
                parsed = lb1_bridge.read_live_state(path, self.catalog)
                if parsed is not None:
                    # Never revoke an unlock because a later snapshot omits it.
                    for slug in parsed:
                        if slug not in self._live_cache:
                            self._live_cache.append(slug)
                    self._live_cache_key = key
        except OSError:
            pass
        self._ensure_bridges()
        # The multi-game watcher deduplicates announcements and preserves earlier unlocks.
        return [(slug, "LEGO Batman live tracking") for slug in self._live_cache]

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        dirs = list(lb1.save_dirs())
        seen = {str(p).lower() for p in dirs}
        for p in super().save_dirs(extra_dirs):
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                dirs.append(p)
        return dirs

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        files = list(lb1.list_save_files())
        seen = {str(p).lower() for p in files}
        for folder in super().save_dirs(extra_dirs):
            if not folder.is_dir():
                continue
            for p in sorted(folder.rglob("*")):
                if p.is_file() and str(p).lower() not in seen and "save" in p.name.lower():
                    seen.add(str(p).lower())
                    files.append(p)
        return files

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        return lb1.parse_save_block(data)

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        return lb1.save_unlocks(parsed)

    def format_save(self, parsed: dict[str, Any]) -> str:
        return lb1.format_save(parsed)
