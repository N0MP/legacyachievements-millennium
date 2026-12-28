"""Read-only instrumentation that exposes current adapter state to the central guard."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

from save_protection import FEAR, LEGO, pairs, truth_set, module_of


def _pid(obj):
    if obj is None:
        return None
    for name in ("pid", "_pid", "process_id"):
        value = getattr(obj, name, None)
        if isinstance(value, int):
            return value
    return None


def _install_da2(g, appid, a):
    """Baseline each DA2 profile account independently across loads and restarts."""
    if getattr(g, "_da2_profile_guard", False):
        return
    g._da2_profile_guard = True
    original = g.save
    states = {}

    def save(game_id, path, snap, parsed, result, current, cap=None):
        if game_id != 1238040:
            return original(game_id, path, snap, parsed, result, current, cap)
        with g.lock:
            key = (game_id, str(path))
            accounts = {
                account["name"]: set(account.get("unlocked", []))
                for account in parsed.get("accounts", [])
            }
            active = parsed.get("current_profile")
            process = getattr(g.w, "active_process", None)
            previous = states.get(key)
            tracked = g.files.get(key)
            reset = (
                previous is None
                or tracked is None
                or game_id not in g.scanned
                or game_id in g.reload
                or not g.save_writes_allowed(game_id)
                or previous["active"] != active
                or previous["process"] != process
                or previous.get("generation") != getattr(g, "_da2_generation", 0)
            )
            if not reset:
                before = previous["accounts"].get(active)
                now = accounts.get(active, set())
                if before is None:
                    reset = True
                else:
                    added = now - before
                    removed = before - now
                    # A rollback or a large imported jump establishes a new baseline.
                    if removed or len(added) >= 5:
                        reset = True
                    # Copying another discovered profile must not award its contents.
                    digest = snap.get("sha256")
                    if added and any(
                        k != key and k[0] == game_id and v.get("digest") == digest
                        for k, v in g.files.items()
                    ):
                        reset = True

            # Let the central guard retain its normal bookkeeping, but force a
            # baseline whenever DA2's account or process context changed.
            if reset:
                g.files.pop(key, None)
                was_scanned = game_id in g.scanned
                g.scanned.discard(game_id)
                try:
                    out = original(game_id, path, snap, parsed, result, current, cap)
                finally:
                    if was_scanned:
                        g.scanned.add(game_id)
                # Achievements absent from the new baseline can be earned later.
                if previous is not None:
                    earlier = set().union(*previous["accounts"].values()) if previous["accounts"] else set()
                    g.suppressed[game_id].difference_update(earlier - set(current))
                g.suppressed[game_id].update(current)
            else:
                before = previous["accounts"][active]
                # DA2 compares against this account's own preceding snapshot.
                g.files[key] = dict(tracked, slugs=set(before))
                out = original(game_id, path, snap, parsed, result, current, cap)
                allowed = set(current) - before
                out = [(slug, reason) for slug, reason in out if slug in allowed]

            states[key] = {
                "accounts": accounts,
                "active": active,
                "process": process,
                "generation": getattr(g, "_da2_generation", 0),
            }
            return out

    original_begin = g.begin_saves

    def begin_saves(game_id, files):
        original_begin(game_id, files)
        if game_id != 1238040:
            return
        import hashlib
        with g.lock:
            process = getattr(g.w, "active_process", None)
            generation = getattr(g, "_da2_generation", 0)
            for path in files:
                key = (game_id, str(path))
                state = states.get(key)
                tracked = g.files.get(key)
                if state is None or tracked is None:
                    continue
                if state["process"] == process and state["generation"] == generation:
                    continue
                # If the process changed but the profile did not, carry the
                # existing baseline into the new session. A changed file still
                # establishes a fresh baseline in save().
                try:
                    with Path(path).open("rb") as f:
                        data = f.read(16 * 1024 * 1024 + 1)
                    digest = hashlib.sha256(data).hexdigest()
                except OSError:
                    continue
                if digest == tracked.get("digest") and g.save_writes_allowed(game_id):
                    state["process"] = process
                    state["generation"] = generation

    g.save = save
    g.begin_saves = begin_saves


def install(g, appid, a):
    mod = module_of(a)
    # Only instrument real game adapters; tests may supply simple stand-ins.
    if mod is None or not getattr(mod, "__name__", "").split(".")[-1]:
        return
    real = getattr(mod, "__name__", "").startswith(("games.", "watcher.games."))
    if not real:
        return

    def stack():
        s = getattr(g.local, "scopes", None)
        if s is None:
            s = g.local.scopes = []
        return s

    def scope(obj, name, kind, collect=None):
        def factory(original):
            def wrapped(*args, **kwargs):
                frame = {"appid": appid, "kind": kind, "slugs": set(), "args": args, "kwargs": kwargs}
                stack().append(frame)
                try:
                    result = original(*args, **kwargs)
                finally:
                    stack().pop()
                parent = current_scope()
                if parent is not None:
                    parent["slugs"].update(frame["slugs"])
                if collect is not None:
                    collect(frame, result)
                return result
            return wrapped
        g._hook(obj, name, factory)

    def current_scope():
        for f in reversed(stack()):
            if f["appid"] == appid:
                return f
        return None

    def record(obj, name, extract):
        def factory(original):
            def wrapped(*args, **kwargs):
                try:
                    values = set(extract(*args, **kwargs))
                except Exception:
                    values = set()
                f = current_scope()
                if f is not None:
                    f["slugs"].update(values)
                return original(*args, **kwargs)
            return wrapped
        g._hook(obj, name, factory)

    if appid == 1238040:
        _install_da2(g, appid, a)
        return

    if appid == 47810:
        # Profile.dap is the persisted source. A different active account is
        # a new baseline, even if that account has only one additional unlock.
        def dao_eval_factory(original):
            def wrapped(parsed, *args, **kwargs):
                cap = g._saving(appid)
                if cap is not None and isinstance(parsed, dict):
                    cap["dao"] = parsed
                    cap["seen"] = True
                    cap["slugs"] = set(pairs(original(parsed, *args, **kwargs)))
                return original(parsed, *args, **kwargs)
            return wrapped

        g._hook(a, "evaluate_save_unlocks", dao_eval_factory)

        if not getattr(g, "_dao_save_wrapped", False):
            original_save = g.save

            def dao_save(save_appid, path, snap, parsed, result, current, cap=None):
                if save_appid != 47810:
                    return original_save(save_appid, path, snap, parsed, result, current, cap)
                with g.lock:
                    key = (save_appid, str(path))
                    contexts = getattr(g, "_dao_profiles", None)
                    if contexts is None:
                        contexts = g._dao_profiles = {}
                    account = parsed.get("active_account") if isinstance(parsed, dict) else None
                    prev = g.files.get(key)
                    changed_account = prev is not None and key[1] in contexts and contexts[key[1]] != account
                    invalid = not isinstance(parsed, dict) or parsed.get("source") != "profile_dap"
                    if invalid:
                        return []
                    if changed_account:
                        # Let the central guard record a baseline without awarding.
                        g.files.pop(key, None)
                    try:
                        out = original_save(save_appid, path, snap, parsed, result, current, cap)
                    finally:
                        contexts[key[1]] = account
                    if changed_account:
                        g.suppressed[save_appid].update(current)
                    return out

            g.save = dao_save
            g._dao_save_wrapped = True
        return

    # Capture the unevaluated-by-cache input of adapters that merge and deduplicate.
    simple = {15100, 48190, 19680, 22370, 6850, 6860, 247430, 17410, 8140}
    if appid in simple or appid in (12200, 9480):
        def unlock_factory(original):
            def wrapped(value, source, *args, **kwargs):
                if appid in (12200, 9480):
                    current = truth_set(mod.evaluate_state(value))
                else:
                    value = list(value)
                    current = truth_set(value)
                cap = g._saving(appid)
                if cap is not None:
                    cap["seen"] = True
                    cap["slugs"].update(current)
                elif appid != 8140:
                    if source in ("save", "profile", "saved progress"):
                        if appid == 9480 and source == "profile":
                            # Saints Row 2 also reads profiles directly in telemetry.
                            pass
                    else:
                        live_unlocks(current, source)
                return original(value, source, *args, **kwargs)
            return wrapped

        def live_unlocks(current, source):
            poller = getattr(a, "memory_poller", None)
            reset = False
            session = _pid(getattr(poller, "backend", None))
            channel = "memory"
            if appid in (15100, 19680):
                readers = getattr(poller, "readers", {}) or {}
                active = []
                raw = set()
                contexts = []
                for key, reader in readers.items():
                    if getattr(reader, "status", None) == "live" and getattr(reader, "previous", None) is not None:
                        active.append(key)
                        raw.update(reader.previous)
                        contexts.append((key, repr(getattr(reader, "context", None))))
                if not active:
                    g.invalidate(appid, channel)
                    return
                session = tuple(sorted(map(str, active)))
                ctx = tuple(contexts)
                old = g.context[appid].get("memory_context")
                reset = old is not None and old != ctx
                g.context[appid]["memory_context"] = ctx
                current = raw
                if appid == 19680 and source == "MadnessPatch":
                    # Include the patch file's current flags as observed by the adapter.
                    current |= {s for s in _alice_patch(a, mod)}
            elif appid == 22370:
                if getattr(poller, "snapshot", None) is None:
                    g.invalidate(appid, channel)
                    return
                current = set(getattr(poller, "_previous", current))
            elif appid == 6850:
                cur = getattr(poller, "previous", None)
                ctx = repr(cur.get("context")) if isinstance(cur, dict) else None
                old = g.context[appid].get("memory_context")
                # Mission completion can be emitted as the scene changes.
                if cur is None and not current:
                    g.invalidate(appid, channel)
                    return
                if old is not None and ctx is not None and old != ctx and cur is not None:
                    prev = g.channels.get((appid, channel))
                    if prev is not None:
                        # Keep completion events, but baseline stats restored by a load.
                        added = current - prev["slugs"]
                        if added and (prev["slugs"] - current):
                            reset = True
                g.context[appid]["memory_context"] = ctx
            elif appid == 247430:
                cur = getattr(poller, "previous", None)
                if cur is None:
                    g.invalidate(appid, channel)
                    return
                ctx = repr(cur.get("context"))
                old = g.context[appid].get("memory_context")
                timer = cur.get("timer")
                old_timer = g.context[appid].get("timer")
                reset = old is not None and (old != ctx or (
                    timer is not None and old_timer is not None and timer < old_timer))
                g.context[appid].update(memory_context=ctx, timer=timer)
            elif appid == 6860:
                if getattr(poller, "backend", None) is None:
                    g.invalidate(appid, channel)
                    return
            elif appid == 17410:
                snap = g.context[appid].get("me_snapshot")
                if snap is None:
                    g.invalidate(appid, channel)
                    return
            g.observe(appid, channel, current, session=session, reset=reset, source=source)

        g._hook(a, "_unlocks", unlock_factory)

        # Some polls return before calling _unlocks when memory is unavailable.
        poller = getattr(a, "memory_poller", None)
        if appid in (15100, 19680, 22370):
            def poll_factory(original):
                def wrapped(*args, **kwargs):
                    result = original(*args, **kwargs)
                    if appid == 22370:
                        available = getattr(poller, "snapshot", None) is not None
                        current = set(getattr(poller, "_previous", set()))
                        session = _pid(getattr(poller, "backend", None))
                    else:
                        readers = getattr(poller, "readers", {}) or {}
                        active = [(k, r) for k, r in readers.items()
                                  if getattr(r, "status", None) == "live" and getattr(r, "previous", None) is not None]
                        available = bool(active)
                        current = set().union(*(set(r.previous) for _, r in active)) if active else set()
                        session = tuple(sorted(str(k) for k, _ in active))
                    if not available:
                        g.invalidate(appid, "memory")
                    elif (appid, "memory") not in g.channels:
                        # Establish an empty baseline as well, so the first earned
                        # achievement is a transition.
                        if appid == 19680:
                            current |= _alice_patch(a, mod)
                        g.observe(appid, "memory", current, session=session)
                        if appid in (15100, 19680):
                            g.context[appid]["memory_context"] = tuple(
                                (k, repr(getattr(r, "context", None))) for k, r in active)
                    return result
                return wrapped
            g._hook(poller, "poll", poll_factory)

        if appid == 17410 and poller is not None:
            def me_factory(original):
                def wrapped(snap, *args, **kwargs):
                    before = set(getattr(poller, "latched", set()))
                    old_world = getattr(poller, "_world", None)
                    old_time = getattr(poller, "_last_time", None)
                    result = original(snap, *args, **kwargs)
                    g.context[appid]["me_snapshot"] = True
                    current = set()
                    profile = snap.get("profile")
                    if profile is not None:
                        current.update(truth_set(mod.evaluate_state(mod.summarize(profile, "live"))))
                    # Transient actions are reported by the adapter's process().
                    transient = set(result or ()) - before
                    t = snap.get("time")
                    reset = old_world is not None and (
                        snap.get("world", 0) != old_world or
                        (t is not None and old_time is not None and t < old_time))
                    first = (appid, "me") not in g.channels
                    g.observe(appid, "me", current, session=_pid(getattr(poller, "backend", None)), reset=reset)
                    if not first and transient:
                        # Actions detected by the adapter itself.
                        events = transient - current
                        if events and (not reset or snap.get("completed")):
                            g.queue(appid, events, "live event")
                    return result
                return wrapped
            g._hook(poller, "process", me_factory)

            def me_poll_factory(original):
                def wrapped(*args, **kwargs):
                    g.context[appid].pop("me_snapshot", None)
                    result = original(*args, **kwargs)
                    if not g.context[appid].get("me_snapshot"):
                        g.invalidate(appid, "me")
                    return result
                return wrapped
            g._hook(poller, "poll", me_poll_factory)

            # Mirror's Edge is handled at process(); disable duplicate _unlocks handling.
            # Replace the wrapper installed above with a save-only capture.
            existing = getattr(a, "_unlocks")
            original_unlock = existing.__wrapped__
            def me_unlock(value, source, *args, **kwargs):
                value = list(value)
                cap = g._saving(appid)
                if cap is not None:
                    cap["seen"] = True
                    cap["slugs"].update(truth_set(value))
                return original_unlock(value, source, *args, **kwargs)
            me_unlock._save_protection = True
            a._unlocks = me_unlock

        if appid in (12200, 9480) and poller is not None:
            def snap_factory(original):
                def wrapped(*args, **kwargs):
                    snap = original(*args, **kwargs)
                    if snap is None:
                        g.invalidate(appid, "memory")
                    return snap
                return wrapped
            g._hook(poller, "read_snapshot", snap_factory)

        if appid == 9480:
            # Profile fallback inside Saints Row telemetry is tracked per profile.
            existing = a._unlocks
            base = existing.__wrapped__
            def saints_unlock(value, source, *args, **kwargs):
                if g._saving(appid) is None and source == "profile":
                    current = truth_set(mod.evaluate_state(value))
                    g.observe(appid, "profile", current, source="profile")
                    return base(value, source, *args, **kwargs)
                return existing(value, source, *args, **kwargs)
            saints_unlock._save_protection = True
            a._unlocks = saints_unlock

        if appid == 12200:
            # Bully can finish its perfectionist check after a companion file changes.
            def bully_factory(original):
                def wrapped(*args, **kwargs):
                    before = set(getattr(a, "_announced", set()))
                    result = original(*args, **kwargs)
                    for slug, reason in result or []:
                        if slug == "perfectionist" and slug not in before and "[save]" in reason:
                            if appid in g.initial_telemetry and g.save_writes_allowed(appid):
                                if slug not in g.suppressed[appid]:
                                    g.queue(appid, {slug}, "save", {slug: reason})
                    return result
                return wrapped
            g._hook(a, "poll_telemetry", bully_factory)

    if appid == 32370:
        def kotor_save_factory(original):
            def wrapped(parsed, *args, **kwargs):
                cap = g._saving(appid)
                if cap is not None:
                    cap["seen"] = True
                    cap["slugs"].update(truth_set(mod.evaluate_state(parsed)))
                return original(parsed, *args, **kwargs)
            return wrapped
        g._hook(a, "evaluate_save_unlocks", kotor_save_factory)

        def kotor_live_factory(original):
            def wrapped(snap, *args, **kwargs):
                state = a.build_live_state(snap)
                current = truth_set(mod.evaluate_state(state))
                module = str(snap.get("module") or "").lower()
                booleans = {k.lower(): v for k, v in ((snap.get("globals") or {}).get("booleans") or {}).items()}
                if booleans.get("sta_malak_dead") and module and module != "sta_m45ad":
                    current.difference_update(mod.ENDGAME_SLUGS)
                result = original(snap, *args, **kwargs)
                old = g.context[appid].get("module")
                prev = g.channels.get((appid, "memory"))
                reset = False
                if old and module and old != module and prev is not None:
                    added = current - prev["slugs"]
                    reset = bool(prev["slugs"] - current) or len(added) >= 3
                g.context[appid]["module"] = module
                g.observe(appid, "memory", current, reset=reset, reasons=pairs(result),
                          session=_pid(getattr(getattr(a, "memory_poller", None), "backend", None)))
                return result
            return wrapped
        g._hook(a, "evaluate_live_snapshot", kotor_live_factory)
        _invalidate_missing(g, appid, getattr(a, "memory_poller", None), "read_snapshot", "memory")

    if appid == 7000:
        def legend_factory(original):
            def wrapped(*args, **kwargs):
                parsed = original(*args, **kwargs)
                if parsed is None:
                    g.invalidate(appid, "legend")
                    return parsed
                current = pairs(a.evaluate_save_unlocks(parsed))
                level = parsed.get("active_level_id")
                ctx = g.context[appid]
                prev = g.channels.get((appid, "legend"))
                reset = False
                if prev is not None:
                    added = set(current) - prev["slugs"]
                    removed = prev["slugs"] - set(current)
                    old_level = ctx.get("level")
                    if removed and added:
                        reset = True
                    elif old_level is not None and level != old_level and added:
                        if not isinstance(level, int) or not isinstance(old_level, int) or level < old_level or len(added) > 2:
                            reset = True
                    if parsed.get("in_time_trial") != ctx.get("time_trial", parsed.get("in_time_trial")):
                        reset = True
                ctx.update(level=level, time_trial=parsed.get("in_time_trial"))
                backend = getattr(a, "_backend", None)
                g.observe(appid, "legend", set(current), session=_pid(backend), reset=reset,
                          source="live memory", reasons=current)
                return parsed
            return wrapped
        g._hook(a, "read_live_state", legend_factory)

    if appid == 8140:
        reader = getattr(a, "live_reader", None)
        def tru_read_factory(original):
            def wrapped(*args, **kwargs):
                state = original(*args, **kwargs)
                if state is None:
                    g.invalidate(appid, "tru:ram")
                    return state
                current = truth_set(mod.evaluate_state(state))
                prev = g.channels.get((appid, "tru:ram"))
                reset = False
                ctx = g.context[appid]
                old = ctx.get("ram_state")
                if old is not None and prev is not None:
                    if (int(state.get("treasures_total", 0) or 0) < int(old.get("treasures_total", 0) or 0)
                            or int(state.get("relics_total", 0) or 0) < int(old.get("relics_total", 0) or 0)):
                        reset = True
                    if state.get("level") != old.get("level") and len(current - prev["slugs"]) > 1:
                        reset = True
                ctx["ram_state"] = dict(state)
                backend = getattr(getattr(a, "memory_poller", None), "backend", None)
                g.observe(appid, "tru:ram", current, session=_pid(backend), reset=reset)
                return state
            return wrapped
        g._hook(reader, "read", tru_read_factory)

        poller = getattr(a, "memory_poller", None)
        def tru_process_factory(original):
            def wrapped(snap, *args, **kwargs):
                before = set(getattr(poller, "latched", set()))
                old_level = getattr(poller, "_last_level", "")
                result = original(snap, *args, **kwargs)
                level = str(snap.get("level", "")).lower()
                fresh = set(result or ()) - before
                transition = getattr(mod, "LIVE_TRANSITIONS", {}).get((old_level, level))
                if transition and old_level and old_level != level:
                    fresh.add(transition)
                if fresh and not snap.get("loading"):
                    g.queue(appid, fresh, "live transition")
                return result
            return wrapped
        g._hook(poller, "process", tru_process_factory)

        def tru_bridge_factory(original):
            def wrapped(*args, **kwargs):
                doc = original(*args, **kwargs)
                if doc is None or doc.get("status") != "active":
                    g.invalidate(appid, "tru:bridge")
                    return doc
                session = doc.get("session") or doc.get("pid")
                ctx = g.context[appid]
                st = doc.get("state")
                if isinstance(st, dict):
                    current = truth_set(mod.evaluate_state(st))
                    prev = g.channels.get((appid, "tru:bridge"))
                    reset = False
                    old = ctx.get("bridge_state")
                    if old is not None and prev is not None:
                        if (int(st.get("treasures_total", 0) or 0) < int(old.get("treasures_total", 0) or 0)
                                or int(st.get("relics_total", 0) or 0) < int(old.get("relics_total", 0) or 0)):
                            reset = True
                        if st.get("level") != old.get("level") and len(current - prev["slugs"]) > 1:
                            reset = True
                    ctx["bridge_state"] = dict(st)
                    g.observe(appid, "tru:bridge", current, session=session, reset=reset)
                else:
                    g.invalidate(appid, "tru:bridge")
                counts = doc.get("challenge_counts")
                if isinstance(counts, dict):
                    prev_session = ctx.get("bridge_challenge_session")
                    prev_counts = ctx.get("bridge_challenge_counts")
                    if prev_session != session or not isinstance(prev_counts, dict):
                        ctx["bridge_challenge_session"] = session
                        ctx["bridge_challenge_counts"] = {k: int(v) for k, v in counts.items()}
                    else:
                        fresh = {
                            k for k, v in counts.items()
                            if int(v) > int(prev_counts.get(k, 0))
                        }
                        ctx["bridge_challenge_counts"] = {k: int(v) for k, v in counts.items()}
                        if fresh:
                            g.queue(appid, fresh, "live challenge")
                return doc
            return wrapped
        if hasattr(a, "read_bridge_doc"):
            g._hook(a, "read_bridge_doc", tru_bridge_factory)

    if appid in FEAR:
        tracker = getattr(a, "tracker", None)
        if tracker is not None:
            install_fear(g, appid, a, tracker, scope, record, current_scope)

    if appid == 8400:
        def geo_factory(original):
            def wrapped(*args, **kwargs):
                result = original(*args, **kwargs)
                reader = getattr(a, "_reader", None)
                if reader is None or getattr(a, "_memory", None) is None and not getattr(a, "_fixed", False):
                    g.invalidate(appid, "geo")
                return result
            return wrapped
        # Capture each sample's inputs directly.
        def geo_sample_factory(original):
            def wrapped(*args, **kwargs):
                frame = {"player": None, "high": None, "has_high": False}
                reader_before = getattr(a, "_reader", None)
                result = original(*args, **kwargs)
                return result
            return wrapped

        # Hook the reader lazily because it is created when the game starts.
        def ensure_factory(original):
            def wrapped(*args, **kwargs):
                result = original(*args, **kwargs)
                reader = getattr(a, "_reader", None)
                if reader is not None:
                    attach_geo(reader)
                return result
            return wrapped

        def attach_geo(reader):
            def player_factory(original):
                def wrapped(*args, **kwargs):
                    player = original(*args, **kwargs)
                    if player is None:
                        g.invalidate(appid, "geo:player")
                    else:
                        current = truth_set(mod.evaluate_player(player, player["state"]))
                        g.observe(appid, "geo:player", current, session=getattr(a, "_pid", None))
                    return player
                return wrapped
            def high_factory(original):
                def wrapped(*args, **kwargs):
                    high = original(*args, **kwargs)
                    current = truth_set(mod.score_unlocks(high))
                    g.observe(appid, "geo:high", current, session=getattr(a, "_pid", None), source="high score")
                    return high
                return wrapped
            g._hook(reader, "player_snapshot", player_factory)
            g._hook(reader, "high_score", high_factory)

        if getattr(a, "_reader", None) is not None:
            attach_geo(a._reader)
        g._hook(a, "_ensure_memory", ensure_factory)
        g._hook(a, "_sample", geo_factory)

    if appid == 24880:
        def sab_ensure(original):
            def wrapped(*args, **kwargs):
                reader = original(*args, **kwargs)
                if reader is None:
                    g.invalidate(appid, "memory")
                else:
                    def read_factory(read):
                        def read_wrapped(*rargs, **rkwargs):
                            ids = read(*rargs, **rkwargs)
                            current = {mod.ID_TO_SLUG[i] for i in ids
                                       if i in mod.ID_TO_SLUG and mod.ID_TO_SLUG[i] in a.catalog}
                            g.observe(appid, "memory", current, session=getattr(a, "_pid", None),
                                      source="live RAM")
                            return ids
                        return read_wrapped
                    g._hook(reader, "read_unlocked_ids", read_factory)
                return reader
            return wrapped
        g._hook(a, "_ensure_reader", sab_ensure)

        def sab_file(original):
            def wrapped(*args, **kwargs):
                result = original(*args, **kwargs)
                if appid in g.initial_telemetry:
                    g.queue(appid, set(pairs(result)), "live event", pairs(result))
                return result
            return wrapped
        g._hook(a, "_poll_telemetry_file", sab_file)

    if appid in (33230, 21670, 19900, 13520, 10090):
        install_events(g, appid, a, mod, scope, record, current_scope)

    if appid in (15700, 15710):
        tracker = getattr(a, "tracker", None)
        name = "update" if appid == 15700 else "process_live"
        unlock_name = "unlock" if appid == 15700 else "add"

        def extract(*args, **kwargs):
            if appid == 15700:
                return [args[0]] if args else []
            return list(args[0]) if args else []
        record(tracker, unlock_name, extract)

        def collect(frame, result):
            snap = frame["args"][0] if frame["args"] else {}
            try:
                current = truth_set(mod.evaluate_state(snap))
            except Exception:
                current = set()
            ctx = g.context[appid]
            level = snap.get("level") if isinstance(snap, dict) else None
            prev = g.channels.get((appid, "memory"))
            first = prev is None
            reset = False
            if prev is not None:
                added, removed = current - prev["slugs"], prev["slugs"] - current
                if added and removed:
                    reset = True
                elif level != ctx.get("level") and len(added) >= 3:
                    reset = True
            ctx["level"] = level
            g.observe(appid, "memory", current, session=snap.get("pid") if isinstance(snap, dict) else None,
                      reset=reset)
            if not first and not reset:
                events = frame["slugs"] - current
                if events:
                    g.queue(appid, events, "live event")
        scope(tracker, name, "live", collect)

    if appid == 46500:
        def ending_factory(original):
            def wrapped(*args, **kwargs):
                run = getattr(a, "active_run", None)
                was = bool(run and run.get("completed"))
                before = set(a.progress.get("unlocked", []))
                result = original(*args, **kwargs)
                if not was:
                    run = getattr(a, "active_run", None)
                    fresh = set(a.progress.get("unlocked", [])) - before
                    fresh.add("on_the_way_to_syberia")
                    if run is not None:
                        if run.get("timer_eligible") and 0 < run.get("play_seconds", 0) < mod.TIME_LIMIT:
                            fresh.add("old_school")
                        rule = mod.RULES.get("gossip") or {}
                        if set((rule.get("entries") or {}).keys()) <= set(run.get("gossip", [])):
                            fresh.add("gossip")
                    g.queue(appid, fresh, "live ending")
                return result
            return wrapped
        g._hook(a, "_record_ending", ending_factory)

    if appid == 46510:
        def ingest_factory(original):
            def wrapped(parsed, source, *args, **kwargs):
                result = original(parsed, source, *args, **kwargs)
                if source == "live":
                    current = truth_set(mod.evaluate_state(parsed))
                    prev = g.channels.get((appid, "memory"))
                    reset = bool(prev and (current - prev["slugs"]) and (prev["slugs"] - current))
                    g.observe(appid, "memory", current, session=getattr(a, "_process_key", None), reset=reset)
                return result
            return wrapped
        g._hook(a, "_ingest", ingest_factory)

        def finish_factory(original):
            def wrapped(source, *args, **kwargs):
                timer = dict(a.state.get("timer") or {})
                result = original(source, *args, **kwargs)
                if source != "save" and not timer.get("completed"):
                    fresh = {"among_our_own"}
                    if timer.get("started") and timer.get("eligible") and 0 < timer.get("seconds", 0) < mod.OLD_SCHOOL_LIMIT:
                        fresh.add("old_school")
                    g.queue(appid, fresh & set(a.catalog), "live ending")
                return result
            return wrapped
        g._hook(a, "_finish", finish_factory)

        def cinematic_factory(original):
            def wrapped(*args, **kwargs):
                before = set(a.state.get("unlocked", []))
                result = original(*args, **kwargs)
                fresh = set(pairs(result)) | (set(a.state.get("unlocked", [])) - before)
                if fresh:
                    g.queue(appid, fresh, "live cinematic", pairs(result))
                return result
            return wrapped
        g._hook(a, "_cinematic_started", cinematic_factory)

    if appid == 22320:
        tracker = getattr(a, "live_tracker", None)

        def mw_live_factory(original):
            def wrapped(snap, *args, **kwargs):
                result = original(snap, *args, **kwargs)
                char = str(snap.get("player_name") or "default").lower()
                current = set()
                view = dict(snap)
                rt = tracker._mem_rt.get(char) or tracker._mem_rt.get(str(snap.get("player_name") or "default"))
                if rt:
                    view["visited_cells"] = rt.get("visited_cells", set())
                    view["visited_coords"] = rt.get("visited_coords", set())
                for item in mod.ACHIEVEMENTS_SPEC:
                    if item.get("tracking_mode") == "save":
                        try:
                            if mod._eval_rule(item["rule"], view)[0]:
                                current.add(item["slug"])
                        except Exception:
                            pass
                prev = g.channels.get((appid, "memory"))
                reset = bool(prev and (current - prev["slugs"]) and (prev["slugs"] - current))
                g.observe(appid, "memory", current, session=char, reset=reset, source="Live RAM")
                if prev is not None and not reset:
                    events = {s for s in pairs(result) if s not in current}
                    g.queue(appid, events, "Live RAM", pairs(result))
                return result
            return wrapped
        g._hook(tracker, "observe_live_snapshot", mw_live_factory)

        def mw_files_factory(original):
            def wrapped(*args, **kwargs):
                result = original(*args, **kwargs)
                if appid in g.initial_telemetry:
                    g.queue(appid, set(pairs(result)), "live telemetry", pairs(result))
                return result
            return wrapped
        g._hook(tracker, "poll_telemetry_files", mw_files_factory)


def _alice_patch(a, mod):
    out = set()
    try:
        for p in a.list_save_files(a._extra_dirs):
            if p.name.lower() == "achievements.txt":
                try:
                    out.update(mod.SLUG_BY_ID[i] for i in mod.parse_madnesspatch(p.read_bytes())
                               if i in mod.SLUG_BY_ID)
                except (OSError, ValueError, TypeError):
                    pass
    except Exception:
        pass
    return out


def _invalidate_missing(g, appid, obj, name, channel):
    def factory(original):
        def wrapped(*args, **kwargs):
            result = original(*args, **kwargs)
            if result is None:
                g.invalidate(appid, channel)
            return result
        return wrapped
    g._hook(obj, name, factory)


def install_fear(g, appid, a, tracker, scope, record, current_scope):
    # Capture every condition the tracker detects, even if an older version of
    # the watcher already stored that slug in its persistent cache.
    def mark_factory(original):
        def wrapped(out, slug, reason, *args, **kwargs):
            f = current_scope()
            if f is not None:
                f["slugs"].add(slug)
                f.setdefault("reasons", {})[slug] = reason
            return original(out, slug, reason, *args, **kwargs)
        return wrapped
    g._hook(tracker, "_mark_unlocked", mark_factory)

    def make_scope(name, kind):
        def factory(original):
            def wrapped(*args, **kwargs):
                s = getattr(g.local, "scopes", None)
                if s is None:
                    s = g.local.scopes = []
                frame = {"appid": appid, "kind": kind, "slugs": set(), "reasons": {}}
                migration_state = getattr(tracker, "state", None) if appid == 21090 else None
                track_migration = isinstance(migration_state, dict)

                def explosive_count(values):
                    if not isinstance(values, dict):
                        return 0
                    return sum(
                        int(values.get(k) or 0)
                        for k in ("frag_grenade", "proximity_mine", "remote_bomb")
                        if isinstance(values.get(k) or 0, int)
                    )

                before_explosives = explosive_count(migration_state.get("weapon_kills")) if track_migration else 0
                pending_before = track_migration and migration_state.get("demolitions_threshold_v25") == "pending"
                s.append(frame)
                try:
                    result = original(*args, **kwargs)
                finally:
                    s.pop()
                reasons = dict(frame["reasons"])
                reasons.update(pairs(result))
                current = set(reasons)

                def finish_demolitions_migration(live_kill, baseline):
                    if migration_state.get("demolitions_threshold_v25") != "pending":
                        return
                    slug = "demolitions-expert"
                    # A normal live transition may already have awarded it.
                    if not pending_before and not baseline and slug in reasons:
                        migration_state["demolitions_threshold_v25"] = "done"
                        tracker.save_state()
                        return
                    if live_kill and explosive_count(migration_state.get("weapon_kills")) >= 25:
                        g.queue(appid, {slug}, "F.E.A.R. live bridge" if kind == "bridge" else "F.E.A.R. RAM",
                                {slug: "25 cumulative explosive kills"})
                        migration_state["demolitions_threshold_v25"] = "done"
                        tracker.save_state()

                data = args[0] if args else kwargs.get("doc", kwargs.get("snap"))

                if kind == "bridge":
                    doc = data if isinstance(data, dict) else {}
                    session = (doc.get("pid"), doc.get("session"))
                    ctx = g.context[appid]
                    prev = g.channels.get((appid, "fear:bridge"))
                    reset = False
                    world = str(doc.get("world") or "")
                    old_world = ctx.get("fear_world", "")
                    if doc.get("loading") is True or doc.get("restoring") is True:
                        reset = True
                    if prev is not None and not world and old_world:
                        reset = True
                    # Bridge documents are cumulative event logs. Compare the raw
                    # document as well as the tracker's derived conditions.
                    cumulative = set(current)
                    if prev is not None and prev.get("session") == session and not reset:
                        cumulative |= prev["slugs"]

                    # PM reports some state flags directly; use those to allow a
                    # later clean state to re-arm an achievement.
                    if appid == 21120:
                        hp = doc.get("ram_max_health") or 0
                        sm = doc.get("ram_max_slowmo") or 0
                        try:
                            boosted = 150 <= int(hp) <= 250 and 13.0 <= float(sm) <= 20.0
                        except (TypeError, ValueError):
                            boosted = False
                        if not boosted:
                            cumulative.discard("you-like-the-juice")
                            if reset or prev is None:
                                pass

                    # A new bridge session starts with whatever persisted history
                    # the native bridge restored. Baseline that first document.
                    g.observe(appid, "fear:bridge", cumulative, session=session, reset=reset,
                              source="F.E.A.R. live bridge", reasons=reasons)
                    ctx["fear_world"] = world
                    if track_migration:
                        baseline = prev is None or reset or prev.get("session") != session
                        raw_weapons = doc.get("weapon_kills")
                        previous_raw = ctx.get("fear_demolitions_raw")
                        live_kill = False
                        if isinstance(raw_weapons, dict):
                            raw_now = {
                                k: raw_weapons.get(k, 0) if isinstance(raw_weapons.get(k, 0), int) else 0
                                for k in ("frag_grenade", "proximity_mine", "remote_bomb")
                            }
                            if not baseline and isinstance(previous_raw, dict):
                                live_kill = any(raw_now[k] > previous_raw.get(k, 0) for k in raw_now)
                            ctx["fear_demolitions_raw"] = raw_now
                        finish_demolitions_migration(live_kill, baseline)
                else:
                    snap = data
                    loading = bool(getattr(snap, "loading", False))
                    world = str(getattr(snap, "world", "") or "")
                    ctx = g.context[appid]
                    if loading:
                        ctx["fear_ram_loading"] = True
                        return result
                    prev = g.channels.get((appid, "fear:ram"))
                    reset = bool(ctx.pop("fear_ram_loading", False))
                    player = getattr(snap, "player_ptr", None)
                    old_player = ctx.get("fear_player")
                    if old_player and player and old_player != player:
                        reset = True
                    ctx["fear_player"] = player

                    # RAM trackers return only newly detected events. Maintain a
                    # separate baseline channel for the RAM session.
                    if prev is None:
                        g.observe(appid, "fear:ram", current, source="F.E.A.R. RAM")
                        # The first RAM sample can itself contain a genuine event
                        # only if the tracker had a previous sample; baseline it.
                    else:
                        # State-derived booster achievements must follow current RAM.
                        state_now = set(current)
                        if appid == 21110:
                            hp = getattr(snap, "max_hp", None)
                            sm = getattr(snap, "max_slowmo", None)
                            try:
                                if hp is not None and sm is not None and hp >= 155 and sm >= 12.25:
                                    state_now.add("achievement-boost")
                            except TypeError:
                                pass
                        if reset:
                            # Chapter-completion events can coincide with a world
                            # transition; preserve explicit transition reasons.
                            events = {slug for slug, reason in reasons.items()
                                      if "transition" in reason.lower() or "->" in reason}
                            g.observe(appid, "fear:ram", state_now - events, reset=True)
                            if events:
                                g.queue(appid, events, "F.E.A.R. RAM", reasons)
                        else:
                            # These are incremental events emitted by the RAM tracker.
                            fresh = set(pairs(result))
                            # Also accept a newly detected condition that the old
                            # persistent tracker cache prevented from being emitted.
                            fresh |= state_now - prev["slugs"]
                            if appid == 21110 and "achievement-boost" in prev["slugs"]:
                                fresh.discard("achievement-boost")
                            g.queue(appid, fresh, "F.E.A.R. RAM", reasons)
                            prev["slugs"] = (prev["slugs"] | state_now)
                            if appid == 21110 and "achievement-boost" not in state_now:
                                prev["slugs"].discard("achievement-boost")
                    if track_migration:
                        live_kill = (
                            prev is not None and not reset
                            and explosive_count(migration_state.get("weapon_kills")) > before_explosives
                        )
                        finish_demolitions_migration(live_kill, prev is None or reset)
                return result
            return wrapped
        g._hook(tracker, name, factory)

    make_scope("process_bridge_state" if appid == 21120 else "process_live_bridge_state", "bridge")
    make_scope("process_ram_snapshot", "ram")

    def reset_factory(original):
        def wrapped(*args, **kwargs):
            g.invalidate(appid, "fear:ram")
            return original(*args, **kwargs)
        return wrapped
    g._hook(tracker, "reset_ram_baselines", reset_factory)


def install_events(g, appid, a, mod, scope, record, current_scope):
    def extract(*args, **kwargs):
        if not args:
            return []
        if appid in (33230, 21670):
            return [args[0]]
        return list(args[0] or [])
    record(a, "_add", extract)

    def stored():
        if appid in (13520, 10090):
            return set(a.progress.get("unlocked", []))
        return set(getattr(a, "_unlocked", set()))

    def event_collect(frame, result):
        if appid not in g.initial_telemetry:
            return
        fresh = set(frame["slugs"])
        if appid in (33230, 21670, 19900):
            ev = frame["args"][0] if frame["args"] else None
            if isinstance(ev, dict) and (ev.get("type") in ("load", "restore", "save_loaded")
                                         or ev.get("loading") is True):
                return
            if appid == 19900 and frame["kwargs"].get("live") is False:
                return
        g.queue(appid, fresh, "live event")

    if appid in (33230, 21670, 19900):
        scope(a, "process_event", "event", event_collect)
    if appid in (13520, 10090):
        scope(a, "process_log_line", "event", event_collect)

    if appid == 19900:
        def memory_collect(frame, result):
            # Far Cry 2 merges live memory into persistent progress. Track the
            # conditions reported during this poll independently where possible.
            current = set(frame["slugs"])
            prev = g.channels.get((appid, "fc2"))
            world = getattr(a, "_world", None)
            if world is None:
                g.invalidate(appid, "fc2")
                return
            # Only newly recorded values are visible through _add when the old
            # cache is retained. Treat newly recorded live values as transitions
            # after the first live sample.
            if prev is None:
                g.observe(appid, "fc2", current, session=None)
            else:
                fresh = current - frame.get("before", set())
                # Values already present in persistent storage are ambiguous here;
                # use the adapter's newly stored values.
                fresh = frame.get("new", set())
                if fresh:
                    g.queue(appid, fresh, "live memory")
                prev["slugs"].update(current)
        # Install a custom wrapper below instead.
        pass

    if appid in (19900, 10090):
        def memory_factory(original):
            def wrapped(*args, **kwargs):
                s = getattr(g.local, "scopes", None)
                if s is None:
                    s = g.local.scopes = []
                frame = {"appid": appid, "kind": "memory", "slugs": set()}
                s.append(frame)
                try:
                    result = original(*args, **kwargs)
                finally:
                    s.pop()
                current = set(frame["slugs"])
                if appid == 10090:
                    reader = getattr(a, "_reader", None)
                    if reader is None:
                        g.invalidate(appid, "memory")
                    else:
                        g.observe(appid, "memory", current, session=getattr(a, "_pid", None))
                else:
                    world = getattr(a, "_world", None)
                    if world is None:
                        g.invalidate(appid, "memory")
                    else:
                        prev = g.channels.get((appid, "memory"))
                        combined = current | (prev["slugs"] if prev is not None else set())
                        g.observe(appid, "memory", combined, session=world)
                return result
            return wrapped
        g._hook(a, "_poll_memory", memory_factory)
