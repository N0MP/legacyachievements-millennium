"""LEGO Batman: The Videogame (Steam AppID 21000) adapter.

Delegates directly to the verified LEGO Batman 1 parser, LiveSplit V4 ASL
memory hooks, and 19-achievement catalog in lego_batman_watcher.py so all
existing LB1 functionality is preserved 100%.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import lego_batman_watcher as lb1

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
    detection_status = "full"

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
