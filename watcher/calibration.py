r"""Automatic unlock-rule syncing and background save-diff calibration capture.

Added in All-in-One Plugin v0.3.3.

Rule sync
  Fetches verified unlock rules for supported games from
  <site>/api/games/<appid>/rules and caches them at
  %LOCALAPPDATA%\LegacyAchievements\library\rules\<appid>.json.
  A missing endpoint (404), any non-200 response, or a network error is ignored
  silently (logged at most once per appid per watcher run, at debug volume).

Calibration capture
  For save-tracked games whose loaded rules are not verified yet (LEGO Batman 2,
  appid 213330), snapshots every save file the first time it is seen and, after
  each later save (debounced until the file stops changing), writes the new
  snapshot plus a byte / u32 diff into
  %LOCALAPPDATA%\LegacyAchievements\calibration\<appid>\ along with
  latest_summary.json. Capture never unlocks anything.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

RULES_USER_AGENT = "LegacyAchievementsWatcher/0.5.0"
RULES_TIMEOUT_SECONDS = 6
RULES_MAX_BYTES = 2 * 1024 * 1024

CALIBRATION_DEBOUNCE_SECONDS = 1.5
MAX_SNAPSHOTS_PER_SLOT = 20
MAX_DIFFS_PER_SLOT = 60
MAX_CHANGED_RANGES = 256
MAX_CHANGED_U32 = 256
MAX_RANGE_HEX_BYTES = 64
MAX_SAVE_BYTES = 64 * 1024 * 1024


# ------------------------------------------------------------------ helpers

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_last_stamp = ""
_stamp_seq = 0


def utc_stamp() -> str:
    """UTC timestamp, sortable by name and unique even within the same millisecond."""
    global _last_stamp, _stamp_seq
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%S") + f"{now.microsecond:06d}Z"
    if stamp <= _last_stamp:
        _stamp_seq += 1
        stamp = _last_stamp[:-1] + f"{_stamp_seq % 100:02d}Z"
        if stamp <= _last_stamp:
            stamp = _last_stamp[:-1] + "99Z"
    else:
        _stamp_seq = 0
    _last_stamp = max(stamp, _last_stamp)
    return stamp


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write_bytes(path: Path, data: bytes) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def atomic_write_json(path: Path, doc: Any) -> bool:
    try:
        text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    except (TypeError, ValueError):
        return False
    return atomic_write_bytes(path, text.encode("utf-8"))


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return None


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value)


# ------------------------------------------------------------------ rule files

def rules_dir(library_dir: Path) -> Path:
    return Path(library_dir) / "rules"


def cached_rules_path(library_dir: Path, appid: int) -> Path:
    return rules_dir(library_dir) / f"{int(appid)}.json"


def normalize_rules_doc(payload: Any, appid: int | None = None) -> dict[str, Any] | None:
    """Accept a rules document directly or wrapped as {"rules_doc": {...}} / {"data": {...}}."""
    if not isinstance(payload, dict):
        return None
    doc = payload
    for key in ("rules_doc", "rulesDoc", "document", "data"):
        inner = payload.get(key)
        if isinstance(inner, dict) and ("verified" in inner or isinstance(inner.get("rules"), dict)):
            doc = inner
            break
    if "verified" not in doc and not isinstance(doc.get("rules"), dict):
        return None
    if appid is not None:
        for key in ("appid", "steamAppId", "steam_app_id", "appId"):
            if key in doc:
                try:
                    if int(doc[key]) != int(appid):
                        return None
                except (TypeError, ValueError):
                    pass
                break
    out = dict(doc)
    out["verified"] = _truthy(out.get("verified"))
    if "rules" in out and not isinstance(out.get("rules"), dict):
        return None
    return out


def _doc_revision(doc: dict[str, Any] | None) -> float | None:
    if not isinstance(doc, dict):
        return None
    for key in ("revision", "rules_version", "version_number"):
        val = doc.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
    for key in ("updated_at", "updatedAt", "generated_at"):
        val = doc.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
        if isinstance(val, str) and val.strip():
            try:
                return datetime.fromisoformat(val.strip().replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
    return None


def choose_rules(
    bundled: dict[str, Any] | None,
    bundled_mtime: float | None,
    cached: dict[str, Any] | None,
    cached_mtime: float | None,
) -> tuple[dict[str, Any] | None, str]:
    """Pick the rules document to use.

    The cached (synced or manually dropped) file wins when it is verified, or when
    it is newer than the bundled default. A verified bundled file is never
    replaced by an unverified cached one.
    """
    if cached is None:
        return bundled, "bundled"
    if bundled is None:
        return cached, "cached"
    c_ver = _truthy(cached.get("verified"))
    b_ver = _truthy(bundled.get("verified"))
    if b_ver and not c_ver:
        return bundled, "bundled"
    if c_ver and not b_ver:
        return cached, "cached"
    c_rev = _doc_revision(cached)
    b_rev = _doc_revision(bundled)
    if c_rev is not None and b_rev is not None and c_rev != b_rev:
        return (cached, "cached") if c_rev > b_rev else (bundled, "bundled")
    if cached_mtime is not None and bundled_mtime is not None and cached_mtime > bundled_mtime:
        return cached, "cached"
    if c_ver and b_ver and cached.get("rules"):
        # Both verified: a synced cache that is not older by revision is fine to use.
        if cached_mtime is None or bundled_mtime is None or cached_mtime >= bundled_mtime:
            return cached, "cached"
    return bundled, "bundled"


# ------------------------------------------------------------------ remote rule sync

_rules_logged: set[tuple[int, str]] = set()


def _rules_headers(cfg: dict[str, Any]) -> dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": RULES_USER_AGENT}
    bypass = str(cfg.get("vercel_bypass_token") or "").strip()
    if bypass:
        headers["x-vercel-protection-bypass"] = bypass
    token = str(cfg.get("api_token") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_remote_rules(cfg: dict[str, Any], appid: int) -> tuple[str, dict[str, Any] | None]:
    """GET <site>/api/games/<appid>/rules. Returns (status_label, doc|None); never raises."""
    base = str(cfg.get("api_base_url") or cfg.get("site_url") or "").strip().rstrip("/")
    if not base:
        return "no_site", None
    url = f"{base}/api/games/{int(appid)}/rules"
    req = urllib.request.Request(url, headers=_rules_headers(cfg), method="GET")
    try:
        import live_sync
        opener = urllib.request.build_opener(live_sync.Redirects())
        with opener.open(req, timeout=RULES_TIMEOUT_SECONDS) as resp:
            status = int(getattr(resp, "status", 200) or 200)
            if status != 200:
                return f"http_{status}", None
            raw = resp.read(RULES_MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        return f"http_{exc.code}", None
    except Exception:
        return "unreachable", None
    if len(raw) > RULES_MAX_BYTES:
        return "too_large", None
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except Exception:
        return "not_json", None
    doc = normalize_rules_doc(payload, appid)
    if doc is None:
        return "not_rules", None
    return "ok", doc


def sync_remote_rules(
    cfg: dict[str, Any],
    library_dir: Path,
    appids: list[int],
    log: Callable[[str], None] | None = None,
) -> dict[int, str]:
    """Refresh cached rule files for the given appids. Silent on any failure."""
    results: dict[int, str] = {}
    for appid in appids:
        label, doc = fetch_remote_rules(cfg, appid)
        path = cached_rules_path(library_dir, appid)
        if label == "ok" and doc is not None:
            existing = read_json(path) if path.is_file() else None
            existing_doc = normalize_rules_doc(existing, appid) if existing is not None else None
            if existing_doc is not None and _truthy(existing_doc.get("verified")) and not doc["verified"]:
                results[appid] = "kept_verified_cache"
                continue
            if isinstance(existing, dict) and existing == doc:
                results[appid] = "unchanged"
                continue
            if atomic_write_json(path, doc):
                results[appid] = "updated"
                if log is not None:
                    state = "verified" if doc["verified"] else "unverified"
                    log(f"[{appid}] Synced unlock rules from site ({state}, {len(doc.get('rules') or {})} rule(s)).")
            else:
                results[appid] = "write_failed"
            continue
        results[appid] = label
        key = (int(appid), label)
        if log is not None and key not in _rules_logged and label not in ("http_404", "no_site"):
            _rules_logged.add(key)
            log(f"[{appid}] Unlock rules not available from site yet ({label}); using local rules.")
    return results


# ------------------------------------------------------------------ save diff

def diff_saves_for_calibration(old: bytes, new: bytes) -> dict[str, Any]:
    """Byte-range and aligned little-endian u32 diff between two save snapshots."""
    common = min(len(old), len(new))
    ranges: list[tuple[int, int]] = []
    changed_bytes = 0
    i = 0
    while i < common:
        if old[i] != new[i]:
            start = i
            while i < common and old[i] != new[i]:
                i += 1
            ranges.append((start, i))
            changed_bytes += i - start
        else:
            i += 1
    if len(old) != len(new):
        ranges.append((common, max(len(old), len(new))))
        changed_bytes += abs(len(old) - len(new))

    range_docs: list[dict[str, Any]] = []
    for start, end in ranges[:MAX_CHANGED_RANGES]:
        o = old[start:end]
        n = new[start:end]
        entry: dict[str, Any] = {
            "offset_hex": f"0x{start:X}",
            "length": end - start,
            "old_hex": o[:MAX_RANGE_HEX_BYTES].hex(" "),
            "new_hex": n[:MAX_RANGE_HEX_BYTES].hex(" "),
        }
        if (end - start) > MAX_RANGE_HEX_BYTES:
            entry["hex_truncated"] = True
        range_docs.append(entry)

    u32_docs: list[dict[str, Any]] = []
    u32_total = 0
    limit = max(len(old), len(new))
    for off in range(0, limit - 3, 4):
        ow = old[off : off + 4]
        nw = new[off : off + 4]
        if len(ow) < 4 and len(nw) < 4:
            break
        ow = ow.ljust(4, b"\x00")
        nw = nw.ljust(4, b"\x00")
        if ow == nw:
            continue
        u32_total += 1
        if len(u32_docs) >= MAX_CHANGED_U32:
            continue
        o_u32 = struct.unpack("<I", ow)[0]
        n_u32 = struct.unpack("<I", nw)[0]
        u32_docs.append({
            "offset_hex": f"0x{off:X}",
            "old_u32": o_u32,
            "new_u32": n_u32,
            "delta": n_u32 - o_u32,
            "bits_set_hex": f"0x{(n_u32 & ~o_u32) & 0xFFFFFFFF:08X}",
            "bits_cleared_hex": f"0x{(o_u32 & ~n_u32) & 0xFFFFFFFF:08X}",
        })

    doc: dict[str, Any] = {
        "changed_ranges": range_docs,
        "changed_ranges_total": len(ranges),
        "changed_u32_le": u32_docs,
        "changed_u32_total": u32_total,
        "changed_bytes_count": changed_bytes,
    }
    if len(ranges) > MAX_CHANGED_RANGES or u32_total > MAX_CHANGED_U32:
        doc["truncated"] = True
    else:
        doc["truncated"] = False
    return doc


def slot_label_for(path: Path) -> str:
    """Slot name from the parent folder (Slot1..SlotN) or the file name."""
    for part in (path.parent.name, path.parent.parent.name if path.parent.parent else ""):
        if re.fullmatch(r"(?i)slot[\s_-]*\d+", part or ""):
            return re.sub(r"[^A-Za-z0-9]", "", part)
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", path.stem) or "save"
    return stem[:48]


def _safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", text) or "slot"


def _stamp_of_name(path: Path) -> str:
    """Timestamp portion of <slot>_<stamp>.<ext> or <slot>_diff_<stamp>.json (slot may contain '_')."""
    name = path.name
    if "_diff_" in name:
        return name.rsplit("_diff_", 1)[-1]
    return name.rsplit("_", 1)[-1]


class _Tracked:
    __slots__ = ("path", "slot", "sig", "sig_since", "committed_sig", "last_data", "last_sha", "initialized")

    def __init__(self, path: Path, slot: str):
        self.path = path
        self.slot = slot
        self.sig: tuple[int, int] | None = None
        self.sig_since = 0.0
        self.committed_sig: tuple[int, int] | None = None
        self.last_data: bytes | None = None
        self.last_sha: str | None = None
        self.initialized = False


class CalibrationCapture:
    """Background save snapshot + diff capture for uncalibrated save-tracked games."""

    def __init__(
        self,
        data_dir: Path,
        log: Callable[[str], None] | None = None,
        debounce_seconds: float = CALIBRATION_DEBOUNCE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.data_dir = Path(data_dir)
        self.log = log or (lambda _msg: None)
        self.debounce = max(0.0, float(debounce_seconds))
        self.clock = clock
        self.tracked: dict[tuple[int, str], _Tracked] = {}
        self._announced: set[int] = set()

    # ------------------------------------------------ paths
    def game_dir(self, appid: int) -> Path:
        return self.data_dir / "calibration" / str(int(appid))

    @staticmethod
    def is_uncalibrated(adapter: Any) -> bool:
        needs_fn = getattr(adapter, "needs_calibration", None)
        if callable(needs_fn):
            try:
                return bool(needs_fn())
            except Exception:
                pass
        checker = getattr(adapter, "rules_verified", None)
        if not callable(checker):
            return False
        try:
            return not bool(checker())
        except Exception:
            return False

    def _snapshot_ext(self, adapter: Any, path: Path) -> str:
        ext = getattr(adapter, "snapshot_extension", None)
        if isinstance(ext, str) and ext:
            return ext
        return path.suffix or ".sav"

    # ------------------------------------------------ polling
    def poll(self, adapters: dict[int, Any], extra_dirs: Callable[[int], list[str]] | None = None) -> int:
        """Observe save files for uncalibrated games. Returns number of files captured."""
        captured = 0
        now = self.clock()
        for appid, adapter in adapters.items():
            if not self.is_uncalibrated(adapter):
                continue
            try:
                extra = extra_dirs(appid) if extra_dirs else []
                files = adapter.list_save_files(extra)
            except Exception:
                continue
            if files and appid not in self._announced:
                self._announced.add(appid)
                rv_fn = getattr(adapter, "rules_verified", None)
                partially_live = callable(rv_fn) and bool(rv_fn())
                if partially_live:
                    self.log(
                        f"[{appid}] {getattr(adapter, 'title', appid)}: verified rules are live; "
                        f"continuing background save-diff capture to {self.game_dir(appid)} for remaining unverified achievements."
                    )
                else:
                    self.log(
                        f"[{appid}] {getattr(adapter, 'title', appid)}: unlock rules not verified yet; "
                        f"capturing save snapshots/diffs in background to {self.game_dir(appid)} (no unlocks will fire)."
                    )
            slot_counts: dict[str, int] = {}
            labels: list[tuple[Path, str]] = []
            for path in files:
                base = slot_label_for(path)
                slot_counts[base] = slot_counts.get(base, 0) + 1
                labels.append((path, base))
            for path, base in labels:
                slot = base
                if slot_counts[base] > 1:
                    slot = f"{base}_{_safe_name(path.stem)}"
                try:
                    if self._observe(appid, adapter, path, slot, now):
                        captured += 1
                except Exception as exc:
                    self.log(f"[{appid}] Calibration capture skipped {path.name}: {exc}")
        return captured

    def _observe(self, appid: int, adapter: Any, path: Path, slot: str, now: float) -> bool:
        try:
            st = path.stat()
        except OSError:
            return False
        if st.st_size > MAX_SAVE_BYTES:
            return False
        sig = (int(st.st_size), int(st.st_mtime_ns))
        key = (int(appid), str(path).lower())
        tr = self.tracked.get(key)
        if tr is None:
            tr = _Tracked(path, slot)
            self.tracked[key] = tr
            tr.sig = sig
            tr.sig_since = now
        elif sig != tr.sig:
            tr.sig = sig
            tr.sig_since = now
            return False
        if tr.committed_sig == sig:
            return False
        if (now - tr.sig_since) < self.debounce:
            return False
        try:
            data = path.read_bytes()
            st2 = path.stat()
        except OSError:
            return False
        if (int(st2.st_size), int(st2.st_mtime_ns)) != sig or len(data) != sig[0]:
            tr.sig = (int(st2.st_size), int(st2.st_mtime_ns))
            tr.sig_since = self.clock()
            return False
        tr.committed_sig = sig
        return self._capture(appid, adapter, tr, data)

    # ------------------------------------------------ capture
    def _existing_snapshots(self, appid: int, slot: str, ext: str) -> list[Path]:
        snap_dir = self.game_dir(appid) / "snapshots"
        if not snap_dir.is_dir():
            return []
        prefix = f"{_safe_name(slot)}_"
        out = [p for p in snap_dir.iterdir() if p.is_file() and p.name.startswith(prefix) and p.suffix.lower() == ext.lower()]
        return sorted(out, key=_stamp_of_name)

    def _capture(self, appid: int, adapter: Any, tr: _Tracked, data: bytes) -> bool:
        sha = sha256_hex(data)
        ext = self._snapshot_ext(adapter, tr.path)
        gdir = self.game_dir(appid)
        snap_dir = gdir / "snapshots"
        diff_dir = gdir / "diffs"

        if not tr.initialized:
            tr.initialized = True
            existing = self._existing_snapshots(appid, tr.slot, ext)
            if existing:
                try:
                    prev = existing[-1].read_bytes()
                    tr.last_data = prev
                    tr.last_sha = sha256_hex(prev)
                except OSError:
                    tr.last_data = None
            if tr.last_data is None:
                # First time this slot is ever seen: baseline snapshot, no diff.
                name = f"{_safe_name(tr.slot)}_{utc_stamp()}{ext}"
                atomic_write_bytes(snap_dir / name, data)
                tr.last_data = data
                tr.last_sha = sha
                self._prune(snap_dir, f"{_safe_name(tr.slot)}_", ext, MAX_SNAPSHOTS_PER_SLOT)
                self._write_summary(appid, adapter, tr, None, baseline=True)
                self.log(f"[{appid}] Calibration baseline snapshot saved for {tr.slot}: {tr.path.name} ({len(data)} bytes).")
                return True

        if sha == tr.last_sha:
            return False

        old = tr.last_data or b""
        stamp = utc_stamp()
        snap_name = f"{_safe_name(tr.slot)}_{stamp}{ext}"
        atomic_write_bytes(snap_dir / snap_name, data)
        diff = diff_saves_for_calibration(old, data)
        diff_doc = {
            "format": "legacyachievements-calibration-diff-v1",
            "appid": int(appid),
            "slot": tr.slot,
            "file_path": str(tr.path),
            "timestamp_utc": utc_now_iso(),
            "old_size": len(old),
            "new_size": len(data),
            "old_sha256": sha256_hex(old),
            "new_sha256": sha,
            "snapshot": f"snapshots/{snap_name}",
            **diff,
        }
        diff_name = f"{_safe_name(tr.slot)}_diff_{stamp}.json"
        atomic_write_json(diff_dir / diff_name, diff_doc)
        tr.last_data = data
        tr.last_sha = sha
        self._prune(snap_dir, f"{_safe_name(tr.slot)}_", ext, MAX_SNAPSHOTS_PER_SLOT)
        self._prune(diff_dir, f"{_safe_name(tr.slot)}_diff_", ".json", MAX_DIFFS_PER_SLOT)
        self._write_summary(appid, adapter, tr, (diff_name, diff_doc), baseline=False)
        self.log(
            f"[{appid}] Calibration diff captured for {tr.slot}: {diff['changed_bytes_count']} byte(s) changed -> diffs/{diff_name}"
        )
        return True

    @staticmethod
    def _prune(folder: Path, prefix: str, ext: str, keep: int) -> None:
        try:
            files = [p for p in folder.iterdir() if p.is_file() and p.name.startswith(prefix) and p.suffix.lower() == ext.lower()]
        except OSError:
            return
        files.sort(key=_stamp_of_name)
        for p in files[:-keep] if len(files) > keep else []:
            try:
                p.unlink()
            except OSError:
                pass

    def _write_summary(
        self,
        appid: int,
        adapter: Any,
        tr: _Tracked,
        latest: tuple[str, dict[str, Any]] | None,
        baseline: bool,
    ) -> None:
        gdir = self.game_dir(appid)
        summary_path = gdir / "latest_summary.json"
        summary = read_json(summary_path) if summary_path.is_file() else None
        if not isinstance(summary, dict):
            summary = {}
        slots = summary.get("slots") if isinstance(summary.get("slots"), dict) else {}
        ext = self._snapshot_ext(adapter, tr.path)
        snaps = self._existing_snapshots(appid, tr.slot, ext)
        diff_dir = gdir / "diffs"
        diffs: list[Path] = []
        if diff_dir.is_dir():
            prefix = f"{_safe_name(tr.slot)}_diff_"
            diffs = sorted(
                [p for p in diff_dir.iterdir() if p.is_file() and p.name.startswith(prefix) and p.suffix == ".json"],
                key=_stamp_of_name,
            )
        entry = dict(slots.get(tr.slot) or {})
        entry.update({
            "file_path": str(tr.path),
            "snapshot_count": len(snaps),
            "diff_count": len(diffs),
            "latest_snapshot": f"snapshots/{snaps[-1].name}" if snaps else None,
            "latest_sha256": tr.last_sha,
            "latest_size": len(tr.last_data or b""),
        })
        if baseline and not diffs:
            entry.setdefault("baseline_captured_utc", utc_now_iso())
        if latest is not None:
            diff_name, diff_doc = latest
            entry["latest_diff"] = f"diffs/{diff_name}"
            entry["latest_diff_utc"] = diff_doc.get("timestamp_utc")
            entry["latest_changed_bytes_count"] = diff_doc.get("changed_bytes_count")
            entry["most_recently_changed_offsets"] = [r["offset_hex"] for r in diff_doc.get("changed_ranges", [])][:64]
            entry["most_recently_changed_u32_offsets"] = [w["offset_hex"] for w in diff_doc.get("changed_u32_le", [])][:64]
        elif diffs and "latest_diff" not in entry:
            entry["latest_diff"] = f"diffs/{diffs[-1].name}"
        slots[tr.slot] = entry

        total_snaps = 0
        snap_dir = gdir / "snapshots"
        if snap_dir.is_dir():
            total_snaps = sum(1 for p in snap_dir.iterdir() if p.is_file() and not p.name.endswith(".tmp"))
        total_diffs = 0
        if diff_dir.is_dir():
            total_diffs = sum(1 for p in diff_dir.iterdir() if p.is_file() and p.suffix == ".json")

        out = {
            "format": "legacyachievements-calibration-summary-v1",
            "appid": int(appid),
            "game": getattr(adapter, "title", str(appid)),
            "rules_verified": not self.is_uncalibrated(adapter),
            "updated_at_utc": utc_now_iso(),
            "calibration_dir": str(gdir),
            "slot_count": len(slots),
            "snapshot_count": total_snaps,
            "diff_count": total_diffs,
            "latest_slot": tr.slot,
            "latest_diff_file": (f"diffs/{latest[0]}" if latest is not None else summary.get("latest_diff_file")),
            "most_recently_changed_offsets": (
                [r["offset_hex"] for r in latest[1].get("changed_ranges", [])][:64]
                if latest is not None
                else summary.get("most_recently_changed_offsets", [])
            ),
            "slots": slots,
            "note": "Send this file (or the whole calibration folder) after playing so unlock offsets can be calibrated.",
        }
        atomic_write_json(summary_path, out)
