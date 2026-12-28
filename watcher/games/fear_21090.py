"""F.E.A.R. (Steam AppID 21090) save/profile + live RAM adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import fear_watcher as fw

from . import fear_bridge
from .base import GameAdapter


def _build_catalog() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for order, (slug, meta) in enumerate(fw.ACHIEVEMENT_CATALOG.items()):
        out[slug] = {
            "title": meta["title"],
            "description": meta["description"],
            "points": int(meta["points"]),
            "category": meta["category"],
            "order": order,
            "hidden": bool(meta.get("hidden", False)),
        }
    return out


class FearAdapter(GameAdapter):
    appid = fw.APPID
    title = fw.GAME_TITLE
    short_name = "fear"
    process_names = fw.PROCESS_NAMES
    default_test_slug = "initiation"
    catalog = _build_catalog()
    detection_status = "full"

    def __init__(
        self,
        state_path: Path | None = None,
        live_path: Path | None = None,
        game_dirs: list[Path] | None = None,
    ) -> None:
        self.tracker = fw.FearAchievementTracker(state_path=state_path)
        self._seen_files: set[str] = set()
        self._live_path = live_path
        self._game_dirs = game_dirs
        self._live_cache_key: tuple[Any, ...] | None = None
        self._bridge_status: dict[str, str] = {}

    def _ensure_bridges(self) -> None:
        try:
            dirs = self._game_dirs if self._game_dirs is not None else fear_bridge.discover_game_dirs()
            running = fear_bridge._fear_running() if dirs else False
            for game in dirs:
                status = fear_bridge.install_bridge(game, running=running)
                if self._bridge_status.get(str(game)) != status:
                    fear_bridge.LOG.info("F.E.A.R. winmm bridge %s: %s", game, status)
                    self._bridge_status[str(game)] = status
        except Exception as exc:
            fear_bridge.LOG.warning("F.E.A.R. bridge discovery skipped: %s", exc)

    def poll_live(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        self._ensure_bridges()
        path = self._live_path or fear_bridge.live_state_path()
        try:
            # Compare content as well: consecutive kills can produce same-sized
            # files within one filesystem timestamp tick.
            with path.open("rb") as f:
                raw = f.read(fear_bridge.MAX_STATE_BYTES + 1)
            if len(raw) > fear_bridge.MAX_STATE_BYTES:
                return out
            key = (str(path), raw)
            if key != self._live_cache_key:
                doc = fear_bridge.parse_live_state_doc(raw)
                if doc is not None:
                    out.extend(self.tracker.process_live_bridge_state(doc))
                    self._live_cache_key = key
        except OSError:
            pass
        return out

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        dirs = fw.default_fear_roots(extra_dirs)
        seen = {str(p).lower() for p in dirs}
        for p in super().save_dirs(extra_dirs):
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                dirs.append(p)
        return dirs

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        files: list[Path] = []
        seen: set[str] = set()
        for root in self.save_dirs(extra_dirs):
            if not root.is_dir():
                continue
            # Profile*.gdb (difficulty)
            profiles_dir = root / "Profiles"
            if profiles_dir.is_dir():
                for p in sorted(profiles_dir.glob("Profile*.gdb")):
                    key = str(p).lower()
                    if p.is_file() and key not in seen:
                        seen.add(key)
                        files.append(p)
            # Game.ini (EndGame=1)
            game_ini = root / "Game.ini"
            if game_ini.is_file():
                key = str(game_ini).lower()
                if key not in seen:
                    seen.add(key)
                    files.append(game_ini)
            # Save/Profile*/SinglePlayer/Reload/Reload.sav, Reload.sav, Save1001.ini
            save_root = root / "Save" if (root / "Save").is_dir() else root
            for p in sorted(save_root.rglob("*")):
                if not p.is_file():
                    continue
                low_parts = [part.lower() for part in p.parts]
                if "working" in low_parts:
                    continue
                lname = p.name.lower()
                if lname == "save1001.ini" or (lname.endswith(".sav") and lname != "kpalv.sav"):
                    key = str(p).lower()
                    if key not in seen:
                        seen.add(key)
                        files.append(p)
        return files

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        # Handle GADB v3 Profile*.gdb
        if len(data) >= 4 and data[:4] == b"GADB":
            gdb = fw.parse_gdb_bytes(data)
            if gdb is None:
                return None
            diff = fw.extract_profile_difficulty(gdb)
            return {"kind": "gdb", "difficulty": diff}
        # Handle uncompressed F.E.A.R. .sav bitstream
        if len(data) >= 8 and data[:8] == fw._SAV_HEADER:
            sav = fw.parse_fear_sav(data)
            if sav is not None:
                sav["kind"] = "sav"
            return sav
        # Handle Game.ini / Save1001.ini
        text = data.decode("latin1", errors="ignore")
        if "[Game]" in text and "EndGame" in text:
            ini = fw.parse_game_ini(text)
            ini["kind"] = "game_ini"
            return ini
        if "[FEAR]" in text and ("Reload_World" in text or "Continue" in text):
            ini = fw.parse_save_ini(text)
            ini["kind"] = "save_ini"
            return ini
        return None

    def evaluate_save_unlocks(
        self,
        parsed: dict[str, Any],
        is_reload_sav: bool = True,
        is_initial_scan: bool = False,
    ) -> list[tuple[str, str]]:
        if not parsed:
            return []
        kind = parsed.get("kind")
        if kind == "gdb":
            self.tracker.set_profile_difficulty(parsed.get("difficulty"))
            return []
        if kind == "game_ini":
            return self.tracker.process_game_ini_event(parsed, is_initial_scan=is_initial_scan)
        if kind == "sav":
            return self.tracker.process_save_event(
                parsed,
                is_reload_sav=is_reload_sav,
                is_initial_scan=is_initial_scan,
            )
        return []

    def format_save(self, parsed: dict[str, Any]) -> str:
        kind = parsed.get("kind")
        if kind == "gdb":
            return f"Profile difficulty={parsed.get('difficulty')}"
        if kind == "game_ini":
            return f"Game.ini EndGame={parsed.get('end_game')}"
        if kind == "save_ini":
            return f"Save1001.ini Reload_World={parsed.get('reload_world_norm') or parsed.get('Reload_World')}"
        return (
            f"mission={parsed.get('mission')} max_hp={parsed.get('max_health')} "
            f"max_slowmo={parsed.get('max_slowmo')}"
        )
