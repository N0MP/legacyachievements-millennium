"""Central live-transition protection for every LegacyAchievements game.

Adapter evaluators remain unchanged. The central watcher installs these guards
on its own adapter instances and awards only transitions observed during play.
"""
from __future__ import annotations

import copy
import functools
import hashlib
import importlib
import json
import os
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

TRA_EVENTS = {
    "iron_raider_peru", "iron_raider_greece", "iron_raider_egypt",
    "iron_raider_lost_island", "slayer_ii", "slayer_iii", "slayer_iv",
    "central_shaft_survivor",
}
TRA_WEAPONS = {
    "has_shotgun": "weapon_master_iii",
    "has_magnums": "weapon_master_i",
    "has_uzis": "weapon_master_ii",
}
LEGO = {
    21000: "lb1_bridge",
    213330: "lb2_bridge",
    32440: "lsw_bridge",
    32330: "lindy_bridge",
}
FEAR = {21090: "fear_bridge", 21110: "fearxp_bridge", 21120: "fearxp2_bridge"}


def truth_set(value: Any) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, dict):
        return {str(k) for k, v in value.items() if v}
    return {str(v) for v in value if isinstance(v, str)}


def pairs(value: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in value or []:
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            out[str(item[0])] = str(item[1])
        elif isinstance(item, str):
            out[item] = item
    return out


def read_doc(path: Any) -> dict | None:
    try:
        p = Path(path)
        if p.stat().st_size > 4 * 1024 * 1024:
            return None
        doc = json.loads(p.read_bytes().decode("utf-8-sig"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError, TypeError, UnicodeError):
        return None


def module_of(adapter: Any):
    return sys.modules.get(type(adapter).__module__)


def write_json(path: Path, doc: Any) -> bool:
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


class SaveProtection:
    def __init__(self, watcher: Any, state_path: Path | None = None, log=None):
        self.w = watcher
        self.lock = threading.RLock()
        self.local = threading.local()
        self.state_path = state_path
        self.log = log or (lambda msg: None)
        self.started = time.time()
        self.files: dict[tuple[int, str], dict[str, Any]] = {}
        self.scanned: set[int] = set()
        self.latest_save: dict[tuple[int, str], set[str]] = {}
        self.channels: dict[tuple[int, str], dict[str, Any]] = {}
        self.context: dict[int, dict[str, Any]] = defaultdict(dict)
        self.pending: dict[int, dict[str, str]] = defaultdict(dict)
        self.suppressed: dict[int, set[str]] = defaultdict(set)
        self.attached: dict[int, Any] = {}
        self.captures: dict[int, list] = {}
        self.initial_telemetry: set[int] = set()
        self.process_seen = False
        self.last_running: dict[int, float] = {}
        self.processes: dict[int, int] = {}
        self.live_active: set[int] = set()
        self.dirty = False
        self.last_persist = 0.0
        self.reload: set[int] = set()

    # ------------------------------------------------------------ processes
    def update_process(self, previous: Any, current: Any) -> None:
        with self.lock:
            self.process_seen = True
            now = time.monotonic()
            if previous is not None:
                self.last_running[previous[0]] = now
            if current is not None:
                self.last_running[current[0]] = now
            if previous != current:
                if previous is not None:
                    self.reset_live(previous[0])
                if current is not None:
                    self.reset_live(current[0])

    def reset_live(self, appid: int) -> None:
        if appid == 1238040:
            self._da2_generation = getattr(self, "_da2_generation", 0) + 1
        # F.E.A.R. bridge documents are cumulative and adapters only process
        # changed files. Keep their baseline so the next event is not mistaken
        # for an initial sample after the process scanner notices the game.
        kept = self.channels.get((appid, "fear:bridge")) if appid in FEAR else None
        old_context = self.context.get(appid, {})
        for key in [k for k in self.channels if k[0] == appid]:
            self.channels.pop(key, None)
        self.context.pop(appid, None)
        if kept is not None:
            self.channels[(appid, "fear:bridge")] = kept
            if "fear_world" in old_context:
                self.context[appid]["fear_world"] = old_context["fear_world"]
        self.live_active.discard(appid)

    def running(self, appid: int) -> bool | None:
        """True/False when process state is known; None on platforms without detection."""
        active = getattr(self.w, "active_process", None)
        if active is not None and active[0] == appid:
            return True
        if appid in self.live_active:
            return True
        if sys.platform == "win32" or self.process_seen and active is not None:
            adapter = getattr(self.w, "adapters", {}).get(appid)
            if sys.platform == "win32" and adapter is not None:
                # The central scanner reports only one game; check this game too.
                try:
                    from games import _running_process_ids
                    for name in getattr(adapter, "process_names", ()) or ():
                        if _running_process_ids(name):
                            return True
                except Exception:
                    pass
            return False
        return None

    def save_writes_allowed(self, appid: int) -> bool:
        state = self.running(appid)
        if state is None or state:
            return True
        # Games often write a final save while shutting down.
        last = self.last_running.get(appid)
        return last is not None and time.monotonic() - last <= 3.0

    # ------------------------------------------------------------ channels
    def title(self, appid: int, slug: str) -> str:
        adapter = getattr(self.w, "adapters", {}).get(appid)
        catalog = getattr(adapter, "catalog", {}) or {}
        try:
            meta = catalog.get(slug) or {}
            return str(meta.get("title") or slug)
        except Exception:
            return slug

    def queue(self, appid: int, slugs, source: str, reasons: dict | None = None) -> None:
        for slug in sorted(slugs):
            reason = (reasons or {}).get(slug) or f"{self.title(appid, slug)} [{source}]"
            self.pending[appid][slug] = reason
            self.suppressed[appid].discard(slug)

    def drain(self, appid: int) -> list[tuple[str, str]]:
        with self.lock:
            out = list(self.pending[appid].items())
            self.pending[appid].clear()
            self.persist()
            return out

    def observe(
        self,
        appid: int,
        channel: str,
        current: Any,
        *,
        session: Any = None,
        reset: bool = False,
        source: str = "live",
        reasons: dict | None = None,
        cumulative: bool = False,
        suppress_only: set[str] | None = None,
    ) -> set[str]:
        """Compare one complete live snapshot with the preceding valid snapshot."""
        with self.lock:
            now = set(current)
            key = (appid, channel)
            prev = self.channels.get(key)
            baseline = prev is None or reset or prev.get("session") != session
            if baseline:
                gained: set[str] = set()
                if appid == 8000 and channel in ("tra:weapons", "tra:profile"):
                    # A clean loaded Anniversary state re-arms its own flags
                    # for subsequent gameplay and save-file fallback.
                    domain = (set(TRA_WEAPONS.values()) if channel == "tra:weapons"
                              else (set(prev["slugs"]) if prev is not None else set()))
                    self.suppressed[appid].difference_update(domain - now)
                self.suppressed[appid].update(now)
            else:
                before = prev["slugs"]
                gained = now - before
                if suppress_only:
                    blocked = gained & suppress_only
                    self.suppressed[appid].update(blocked)
                    gained -= blocked
                # A genuine transition clears an earlier loaded baseline.
                self.suppressed[appid].difference_update(before - now)
            stored = set(now)
            if cumulative and not baseline and prev is not None:
                stored |= prev["slugs"]
            self.channels[key] = {"slugs": stored, "session": session}
            if baseline or prev is None or prev["slugs"] != stored:
                self.dirty = True
            if gained:
                self.queue(appid, gained, source, reasons)
            return gained

    def invalidate(self, appid: int, channel: str | None = None) -> None:
        with self.lock:
            for key in list(self.channels):
                if key[0] == appid and (channel is None or key[1] == channel or key[1].startswith(channel + ":")):
                    self.channels.pop(key, None)
                    self.dirty = True

    def event(self, appid: int, slugs, source: str = "live event", reasons: dict | None = None) -> None:
        with self.lock:
            if appid not in self.initial_telemetry:
                return
            self.queue(appid, set(slugs), source, reasons)

    # ------------------------------------------------------------ saves
    def begin_saves(self, appid: int, files: list) -> None:
        with self.lock:
            present = {str(p) for p in files}
            for key in [k for k in self.files if k[0] == appid and k[1] not in present]:
                # Some adapters temporarily omit empty files while rewriting them.
                try:
                    exists = Path(key[1]).exists()
                except OSError:
                    exists = False
                if not exists:
                    self.files.pop(key, None)
                    self.dirty = True

    def end_saves(self, appid: int) -> None:
        with self.lock:
            self.scanned.add(appid)
            self.reload.discard(appid)
            self.persist()

    def capture_save(self, appid: int, adapter: Any, parsed: dict, evaluate_fn):
        """Evaluate once and recover the snapshot's own conditions before adapter deduplication."""
        self.attach(appid, adapter)
        stack = getattr(self.local, "stack", None)
        if stack is None:
            stack = self.local.stack = []
        cap: dict[str, Any] = {"appid": appid, "seen": False, "slugs": set(), "events": set()}
        stack.append(cap)
        try:
            result = list(evaluate_fn() or [])
        finally:
            stack.pop()
        mod = module_of(adapter)
        current = set(pairs(result))
        try:
            if cap["seen"]:
                current = set(cap["slugs"])
            elif appid in (15700, 15710, 32370, 46500, 46510):
                current = truth_set(mod.evaluate_state(parsed))
                if appid == 46500:
                    for slug in ("gossip", "snoop", "music_box"):
                        rule = mod.RULES.get(slug) or {}
                        entries = rule.get("entries") if slug != "music_box" else rule.get("conditions")
                        if entries:
                            ctx = {"collected_items": {k for k, v in parsed.get("inventory", {}).items() if v},
                                   "events": set()}
                            vals = entries.values() if isinstance(entries, dict) else entries
                            if all(mod.check_rule(c, parsed, ctx) for c in vals):
                                current.add(slug)
            elif appid in (13520, 10090, 33230, 21670, 19900):
                current = truth_set(parsed.get("unlocked") or [])
            elif appid == 8400:
                current = truth_set(mod.score_unlocks(parsed.get("high_score"))) if parsed.get("type") == "leaderboard" else set()
            elif appid == 22320:
                current = {
                    item["slug"] for item in mod.ACHIEVEMENTS_SPEC
                    if item.get("tracking_mode") == "save" and mod._eval_rule(item["rule"], parsed)[0]
                }
        except (AttributeError, KeyError, TypeError, ValueError):
            current = set(pairs(result))
        return result, current, cap

    def save(self, appid: int, path: Path, snap: dict, parsed: dict, result: list,
             current: set[str], cap: dict | None = None) -> list[tuple[str, str]]:
        with self.lock:
            key = (appid, str(path))
            prev = self.files.get(key)
            digest = snap.get("sha256") or hashlib.sha256(snap.get("data", b"")).hexdigest()
            kind = str(parsed.get("kind") or parsed.get("type") or Path(path).suffix.lower())
            reasons = pairs(result)
            allowed = self.save_writes_allowed(appid)
            baseline = prev is None or appid not in self.scanned or appid in self.reload or not allowed
            reference: set[str] = set(prev["slugs"]) if prev is not None else set()

            # A new autosave/quicksave may continue the active session. Imported
            # files, copies, and large jumps in progress only establish a baseline.
            if prev is None and appid in self.scanned and appid not in self.reload and allowed:
                active = self.running(appid)
                latest = self.latest_save.get((appid, kind))
                duplicate = any(
                    k[0] == appid and v.get("digest") == digest
                    for k, v in self.files.items()
                )
                mtime = float(snap.get("mtime") or 0)
                name = Path(path).name.lower()
                autosave = any(token in name for token in ("auto", "quick", "checkpoint", "reload"))
                if active is True and latest is not None and not duplicate and autosave and mtime >= self.started - 2:
                    added = current - latest
                    if added and len(added) <= 2 and latest <= current and not (added & self.suppressed[appid]):
                        baseline = False
                        reference = set(latest)

            if prev is not None and not baseline:
                # Overwriting a tracked slot with the exact contents of another save.
                copied = any(
                    k[0] == appid and k != key and v.get("digest") == digest
                    for k, v in self.files.items()
                )
                added = current - reference
                removed = reference - current
                if copied and added:
                    baseline = True
                elif added and removed and len(added) >= 2:
                    baseline = True
                elif len(added) >= 5:
                    baseline = True

            if appid in FEAR:
                # F.E.A.R. save evaluators emit transitions themselves.
                if baseline:
                    gained = set()
                else:
                    gained = set(reasons)
            elif appid == 22320:
                gained = set() if baseline else (current - reference)
                if not baseline:
                    gained.update(s for s in reasons if s not in current)
            else:
                gained = set() if baseline else current - reference

            if baseline:
                self.suppressed[appid].update(current if prev is not None or appid in self.scanned else ())
            else:
                # The game may persist a state that was just restored by loading.
                blocked = gained & self.suppressed[appid]
                gained -= blocked

            if prev is not None:
                # This slot returned to an incomplete state, so a later
                # incomplete -> complete transition can earn the achievement.
                self.suppressed[appid].difference_update(set(prev["slugs"]) - current)

            self.files[key] = {"slugs": set(current), "digest": digest, "kind": kind}
            self.latest_save[(appid, kind)] = set(current)
            self.dirty = True
            out = []
            for slug in list(reasons) + sorted(gained - set(reasons)):
                if slug in gained:
                    out.append((slug, reasons.get(slug) or f"{self.title(appid, slug)} [save]"))
            return out

    # ------------------------------------------------------------ persistence
    def persist(self, force: bool = False) -> None:
        if self.state_path is None or not self.dirty:
            return
        now = time.monotonic()
        if not force and now - self.last_persist < 2.0:
            return
        self.last_persist = now
        doc = {
            "version": 1,
            "mode": "live-transitions-only",
            "saves": {},
            "live": {},
        }
        for (appid, path), v in self.files.items():
            doc["saves"].setdefault(str(appid), {})[path] = sorted(v["slugs"])
        for (appid, channel), v in self.channels.items():
            doc["live"].setdefault(str(appid), {})[channel] = sorted(v["slugs"])
        # Diagnostic only: every watcher start establishes fresh baselines, so an
        # old cache can never award or permanently block an achievement.
        if write_json(self.state_path, doc):
            self.dirty = False

    # ------------------------------------------------------------ hooks
    def _hook(self, obj: Any, name: str, factory) -> bool:
        if obj is None:
            return False
        try:
            original = getattr(obj, name)
        except AttributeError:
            return False
        if not callable(original):
            return False
        if getattr(original, "_save_protection", False):
            return True
        wrapped = factory(original)
        try:
            functools.update_wrapper(wrapped, original)
        except Exception:
            pass
        wrapped._save_protection = True
        try:
            setattr(obj, name, wrapped)
        except (AttributeError, TypeError):
            return False
        return True

    def _saving(self, appid: int):
        for cap in reversed(getattr(self.local, "stack", []) or []):
            if cap["appid"] == appid:
                return cap
        return None

    def attach(self, appid: int, adapter: Any) -> None:
        with self.lock:
            if self.attached.get(appid) is adapter:
                return
            self.attached[appid] = adapter
            try:
                from save_protection_adapters import install
                install(self, appid, adapter)
            except Exception as exc:
                self.log(f"[{appid}] Save protection adapter setup failed ({type(exc).__name__}: {exc}).")
                raise

    def telemetry(self, appid: int, adapter: Any, fn) -> list[tuple[str, str]]:
        self.attach(appid, adapter)
        with self.lock:
            first = appid not in self.initial_telemetry
            if appid in (8000, 8140, *LEGO, *FEAR):
                # Preserve adapter side effects such as automatic bridge installation.
                raw = list(fn() or [])
                self.bridge(appid, adapter, raw, first)
            else:
                raw = list(fn() or [])
                if appid not in HANDLED:
                    self.generic(appid, raw, first)
            self.initial_telemetry.add(appid)
            return self.drain(appid)

    def generic(self, appid: int, raw: list, first: bool) -> None:
        reasons = pairs(raw)
        prev = self.channels.get((appid, "generic"))
        current = set(reasons)
        if prev is not None:
            current |= prev["slugs"]
        self.observe(appid, "generic", current, cumulative=True, reasons=reasons)

    # ------------------------------------------------------------ bridges
    def bridge(self, appid: int, adapter: Any, raw: list, first: bool) -> None:
        if appid == 8000:
            self.anniversary(adapter, raw)
        elif appid == 8140:
            self.underworld(adapter, raw)
        elif appid in LEGO:
            self.lego(appid, adapter, raw)
        elif appid in FEAR:
            self.fear_bridge(appid, adapter, raw)

    def anniversary(self, adapter: Any, raw: list) -> None:
        from games import tra_bridge
        appid = 8000
        doc = tra_bridge.read_live_state_doc(getattr(adapter, "bridge_path", None))
        if doc is None or doc.get("status") != "active":
            self.invalidate(appid, "tra")
            self.context.pop(appid, None)
            self.live_active.discard(appid)
            return
        self.live_active.add(appid)
        session = (doc.get("pid"), doc.get("session"))
        ctx = self.context[appid]
        diag = doc.get("diagnostics") or {}
        new_session = ctx.get("session") != session
        if new_session:
            ctx.clear()
            ctx["session"] = session
            self.invalidate(appid, "tra")

        area = diag.get("player_area") or diag.get("area") or ""
        global_area = diag.get("area") or ""
        menu_areas = {"pu104", "gr104", "eg104", "lc104"}
        menu = bool(diag.get("menu")) or area.lower() in menu_areas or (
            not diag.get("player_area") and global_area.lower() in menu_areas
        )
        restoring = diag.get("restoring") is True
        dead = diag.get("dead") is True
        region, level = diag.get("region"), diag.get("level")
        load_count = diag.get("load_count")
        deaths = diag.get("observed_deaths", 0)

        load = restoring or menu or dead
        if not new_session:
            if load_count is not None and ctx.get("load_count") is not None and load_count != ctx.get("load_count"):
                load = True
            if deaths != ctx.get("deaths", deaths):
                load = True
            old_region, old_level = ctx.get("region"), ctx.get("level")
            if region is not None and old_region is not None and region != old_region:
                if region != old_region + 1:
                    load = True
            if level is not None and old_level is not None and level != old_level:
                if level != old_level + 1:
                    load = True

        mod = module_of(adapter)
        profile = None
        if isinstance(doc.get("profile_hex"), str):
            try:
                profile = mod.parse_tra_profile(bytes.fromhex(doc["profile_hex"]) + b"&&&&&&&&")
            except (ValueError, AttributeError):
                profile = None

        area_changed = not new_session and bool(ctx.get("area")) and area != ctx.get("area")
        entered_area = not new_session and not ctx.get("area") and bool(area)

        if profile is not None:
            pnow = set(pairs(mod.TombRaiderAnniversaryAdapter.evaluate_save_unlocks(adapter, profile)))
            progress = tuple(
                (e.get("artifacts", 0), e.get("relics", 0), int(bool(e.get("completed"))))
                for e in profile.get("entries", {}).values()
            )
            old_progress = ctx.get("progress")
            regressed = False
            if old_progress is not None and len(old_progress) == len(progress):
                regressed = any(a < b for old, new in zip(old_progress, progress) for b, a in zip(old, new))
            self.observe(appid, "tra:profile", pnow, session=session,
                         reset=load or regressed or entered_area, source="live")
            ctx["progress"] = progress
        else:
            self.invalidate(appid, "tra:profile")
            ctx.pop("progress", None)

        weapons = doc.get("weapons")
        if isinstance(weapons, dict):
            wnow = {slug for field, slug in TRA_WEAPONS.items() if weapons.get(field) is True}
            # Picking up a weapon happens inside an area. A weapon appearing on the
            # same frame as an area change came from loading or streaming a save.
            weapon_load = load or area_changed or entered_area
            prev = self.channels.get((appid, "tra:weapons"))
            if weapon_load and prev is not None and not load:
                # Preserve normal area changes when no weapon was added.
                weapon_load = bool(wnow - prev["slugs"])
            self.observe(appid, "tra:weapons", wnow, session=session, reset=weapon_load, source="live")
        else:
            self.invalidate(appid, "tra:weapons")

        unlocked = set(doc.get("unlocked") or [])
        events = unlocked & TRA_EVENTS
        # New bridges publish a counter for every completed challenge, including
        # challenges already present in the persistent historical unlock list.
        counts = doc.get("challenge_counts")
        if isinstance(counts, dict):
            old_counts = ctx.get("challenge_counts")
            if old_counts is not None and not new_session:
                fresh = {
                    s for s, n in counts.items()
                    if s in TRA_EVENTS and isinstance(n, int) and n > int(old_counts.get(s, 0) or 0)
                }
                if fresh and not restoring and not menu:
                    self.queue(appid, fresh, "live event")
            ctx["challenge_counts"] = dict(counts)
        else:
            old_events = ctx.get("events")
            if old_events is not None and not new_session:
                fresh = events - old_events
                if fresh and not restoring and not menu:
                    self.queue(appid, fresh, "live event")
            ctx["events"] = set(events)

        ctx.update(area=area, region=region if region is not None else ctx.get("region"),
                   level=level if level is not None else ctx.get("level"),
                   load_count=load_count, deaths=deaths)

    def underworld(self, adapter: Any, raw: list) -> None:
        from games import tru_bridge
        appid = 8140
        mod = module_of(adapter)
        doc = None
        if getattr(adapter, "_read_default_bridge", True):
            doc = tru_bridge.read_live_state_doc(getattr(adapter, "bridge_path", None))
        if doc is not None and doc.get("status") == "active" and isinstance(doc.get("state"), dict):
            self.live_active.add(appid)
            state = doc["state"]
            session = (doc.get("pid"), doc.get("session"))
            ctx = self.context[appid]
            current = truth_set(mod.evaluate_state(state))
            old = ctx.get("state") if ctx.get("session") == session else None
            reset = False
            if old is not None:
                for field in ("treasures_total", "relics_total"):
                    if int(state.get(field, 0) or 0) < int(old.get(field, 0) or 0):
                        reset = True
                old_mask = int(old.get("progress_mask", 0) or 0)
                mask = int(state.get("progress_mask", 0) or 0)
                if old_mask & ~mask:
                    reset = True
                level = str(state.get("level") or "")
                old_level = str(old.get("level") or "")
                if level != old_level:
                    transitions = getattr(mod, "LIVE_TRANSITIONS", {})
                    normal = (old_level.lower(), level.lower()) in transitions
                    prev = self.channels.get((appid, "tru:bridge"))
                    added = current - (prev["slugs"] if prev else set())
                    # Completing an expedition naturally advances to the next level.
                    if not normal and added and (
                        not old_level or not level or "menu" in level.lower() or "menu" in old_level.lower()
                        or len(added) > 1
                        or int(state.get("treasures_total", 0) or 0) - int(old.get("treasures_total", 0) or 0) > 1
                    ):
                        reset = True
            self.observe(appid, "tru:bridge", current, session=session, reset=reset)
            ctx.update(session=session, state=dict(state))
        else:
            self.invalidate(appid, "tru:bridge")
            self.live_active.discard(appid)

    def lego(self, appid: int, adapter: Any, raw: list) -> None:
        bridge = importlib.import_module("games." + LEGO[appid])
        path = getattr(adapter, "_live_path", None) or bridge.live_state_path()
        doc = read_doc(path)
        if doc is None:
            if not Path(path).exists():
                self.invalidate(appid, "lego")
                self.live_active.discard(appid)
            return
        parsed = bridge.read_live_state(path, self._lego_known(appid, adapter))
        if parsed is None:
            return
        status = str(doc.get("status") or "active").lower()
        if status in ("starting", "disabled", "stopped", "inactive", "waiting"):
            self.invalidate(appid, "lego")
            self.live_active.discard(appid)
            return
        self.live_active.add(appid)
        session = (doc.get("pid"), doc.get("session"))
        ctx = self.context[appid]
        slot = doc.get("slot")
        loaded = doc.get("save_loaded")
        current_doc = doc.get("current")
        known = set(parsed)
        try:
            known |= set(self._lego_known(appid, adapter))
        except TypeError:
            pass

        if isinstance(current_doc, dict) and isinstance(current_doc.get("unlocked"), dict):
            current = truth_set(current_doc["unlocked"]) & known
        elif loaded is False:
            current = set()
        else:
            current = set(parsed)

        reset = ctx.get("session") != session
        if not reset:
            if slot != ctx.get("slot") or loaded != ctx.get("loaded"):
                reset = True
            if doc.get("loading") is True:
                reset = True
        if loaded is False and not isinstance(current_doc, dict):
            # Menu: remember the session but wait for a loaded slot.
            self.invalidate(appid, "lego")
        else:
            self.observe(appid, "lego", current, session=session, reset=reset,
                         source="LEGO live tracking", cumulative=False)
        ctx.update(session=session, slot=slot, loaded=loaded)

    def _lego_known(self, appid: int, adapter: Any):
        mod = module_of(adapter)
        if appid == 21000:
            return adapter.catalog
        return getattr(mod, "ACHIEVEMENT_CATALOG", adapter.catalog)

    def fear_bridge(self, appid: int, adapter: Any, raw: list) -> None:
        # The tracker hook records bridge documents before persistent deduplication.
        return


HANDLED = {
    47810,
    7000, 8000, 8140, 21000, 213330, 32440, 32330,
    21090, 21110, 21120,
    15100, 48190, 19680, 22370, 6850, 6860, 247430, 17410,
    12200, 9480, 32370, 8400, 24880,
    33230, 21670, 19900, 13520, 10090,
    15700, 15710, 46500, 46510, 22320,
}
