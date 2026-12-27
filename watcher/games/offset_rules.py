"""Declarative binary unlock-rule evaluator shared by save-file game adapters."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any


def parse_int(value: Any) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return int(value.strip(), 0)
    raise ValueError(f"Invalid integer value: {value!r}")


def evaluate_offset_rule(data: bytes, rule: dict[str, Any]) -> tuple[bool, str]:
    """Evaluate one declarative binary offset rule against save bytes."""
    rtype = str(rule.get("type") or "").strip().lower()
    label = str(rule.get("label") or rtype)

    if rtype in ("", "disabled", "unverified"):
        return False, ""

    if rtype == "all_of":
        sub_rules = rule.get("rules") or []
        if not isinstance(sub_rules, list) or not sub_rules:
            return False, ""
        reasons: list[str] = []
        for sub in sub_rules:
            if not isinstance(sub, dict) or sub.get("verified") is False:
                return False, ""
            ok, reason = evaluate_offset_rule(data, sub)
            if not ok:
                return False, ""
            if reason:
                reasons.append(reason)
        return True, f"{label} ({'; '.join(reasons)})" if reasons else label

    if rtype in ("all_nonzero", "all_eq", "all_u8_gte"):
        offsets = [parse_int(o) for o in (rule.get("offsets") or [])]
        if not offsets:
            return False, ""
        if rtype == "all_nonzero":
            ok = all(0 <= o < len(data) and data[o] != 0 for o in offsets)
        elif rtype == "all_eq":
            target = parse_int(rule["value"])
            ok = all(0 <= o < len(data) and data[o] == target for o in offsets)
        else:
            target = parse_int(rule["value"])
            ok = all(0 <= o < len(data) and data[o] >= target for o in offsets)
        return (True, f"{label} ({len(offsets)}/{len(offsets)})") if ok else (False, "")

    off = parse_int(rule["offset"])

    if rtype == "bit":
        bit = int(rule.get("bit", 0))
        if off < 0 or off >= len(data):
            return False, ""
        if (data[off] >> bit) & 1:
            return True, f"{label} (0x{off:X} bit {bit})"
        return False, ""

    if rtype == "u8_eq":
        target = parse_int(rule["value"])
        if off < 0 or off >= len(data):
            return False, ""
        val = data[off]
        return (True, f"{label} ({val})") if val == target else (False, "")

    if rtype == "u8_gte":
        target = parse_int(rule["value"])
        if off < 0 or off >= len(data):
            return False, ""
        val = data[off]
        return (True, f"{label} ({val}/{target})") if val >= target else (False, "")

    if rtype == "u16_gte":
        target = parse_int(rule["value"])
        if off < 0 or off + 2 > len(data):
            return False, ""
        val = struct.unpack_from("<H", data, off)[0]
        return (True, f"{label} ({val}/{target})") if val >= target else (False, "")

    if rtype == "u32_gte":
        target = parse_int(rule["value"])
        if off < 0 or off + 4 > len(data):
            return False, ""
        val = struct.unpack_from("<I", data, off)[0]
        return (True, f"{label} ({val}/{target})") if val >= target else (False, "")

    if rtype == "u64_gte":
        target = parse_int(rule["value"])
        if off < 0 or off + 8 > len(data):
            return False, ""
        val = struct.unpack_from("<Q", data, off)[0]
        return (True, f"{label} ({val:,}/{target:,})") if val >= target else (False, "")

    if rtype == "f32_gte":
        target = float(rule["value"])
        if off < 0 or off + 4 > len(data):
            return False, ""
        val = struct.unpack_from("<f", data, off)[0]
        if val != val:
            return False, ""
        return (True, f"{label} ({val:.1f}/{target:.1f})") if val >= target else (False, "")

    if rtype == "bitmask_all":
        mask = parse_int(rule["mask"])
        size = int(rule.get("size", 4))
        if off < 0 or off + size > len(data):
            return False, ""
        val = int.from_bytes(data[off : off + size], "little")
        return (True, f"{label} (0x{val:X})") if (val & mask) == mask else (False, "")

    if rtype == "count_bits_gte":
        length = int(rule.get("length", 4))
        target = parse_int(rule["value"])
        if off < 0 or off + length > len(data):
            return False, ""
        bits = sum(bin(b).count("1") for b in data[off : off + length])
        return (True, f"{label} ({bits}/{target})") if bits >= target else (False, "")

    return False, ""


def hmgr_checksum_ok(data: bytes, seed: int = 0x5C0999) -> bool:
    """Validate the HMGR classic LEGO checksum (u32 at len-8)."""
    if len(data) < 0x2028 + 8 or data[:4] != b"HMGR":
        return False
    chk_off = len(data) - 8
    blob = data[0x2028:chk_off]
    if len(blob) % 4:
        return False
    total = seed & 0xFFFFFFFF
    for i in range(0, len(blob), 4):
        total = (total + struct.unpack_from("<I", blob, i)[0]) & 0xFFFFFFFF
    return total == struct.unpack_from("<I", data, chk_off)[0]


def fix_hmgr_checksum(data: bytearray, seed: int = 0x5C0999) -> None:
    chk_off = len(data) - 8
    total = seed & 0xFFFFFFFF
    for i in range(0x2028, chk_off, 4):
        total = (total + struct.unpack_from("<I", data, i)[0]) & 0xFFFFFFFF
    struct.pack_into("<I", data, chk_off, total)


class RulesMixin:
    """Load bundled offset rules and optional cached remote rules."""

    offsets_filename = ""
    default_offsets: dict[str, Any] = {}

    def _init_rules(self, offsets_path: Path | None = None) -> None:
        self.offsets_path = offsets_path or (Path(__file__).resolve().parent.parent / self.offsets_filename)
        self.cached_rules_path: Path | None = None
        self.rules_source = "bundled"
        self._rules_signature: tuple[Any, ...] | None = None
        self.offsets_cfg: dict[str, Any] = self._load_offsets()

    @staticmethod
    def _stat_sig(path: Path | None) -> tuple[int, int] | None:
        if not path:
            return None
        try:
            st = path.stat()
            return (int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            return None

    @staticmethod
    def _read_rules_file(path: Path | None) -> dict[str, Any] | None:
        if not path or not path.is_file():
            return None
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            return None
        if not isinstance(loaded, dict):
            return None
        for key in ("rules_doc", "rulesDoc", "document", "data"):
            inner = loaded.get(key)
            if isinstance(inner, dict) and ("verified" in inner or isinstance(inner.get("rules"), dict)):
                loaded = inner
                break
        if "verified" not in loaded and not isinstance(loaded.get("rules"), dict):
            return None
        return loaded

    def set_cached_rules_path(self, path: Path | None) -> bool:
        self.cached_rules_path = Path(path) if path else None
        return self.reload_rules_if_changed(force=True)

    def reload_rules_if_changed(self, force: bool = False) -> bool:
        sig = (self._stat_sig(self.offsets_path), self._stat_sig(self.cached_rules_path))
        if not force and sig == self._rules_signature:
            return False
        self._rules_signature = sig
        new_cfg, source = self._load_offsets_with_source()
        changed = force or new_cfg != self.offsets_cfg or source != self.rules_source
        self.offsets_cfg = new_cfg
        self.rules_source = source
        return changed and not force

    def rules_verified(self) -> bool:
        return bool(self.offsets_cfg.get("verified"))

    def _rule_is_unverified(self, rule: dict[str, Any]) -> bool:
        return rule.get("verified") is False or str(rule.get("type") or "").strip().lower() in ("", "disabled", "unverified")

    def verified_rule_counts(self) -> tuple[int, int]:
        rules = self.offsets_cfg.get("rules") or {}
        if not self.rules_verified():
            return (0, len([s for s in rules if s in self.catalog]))
        v = u = 0
        for slug, rule in rules.items():
            if slug not in self.catalog or not isinstance(rule, dict):
                continue
            if self._rule_is_unverified(rule):
                u += 1
            else:
                v += 1
        return (v, u)

    def needs_calibration(self) -> bool:
        if not self.rules_verified():
            return True
        rules = self.offsets_cfg.get("rules") or {}
        for slug, rule in rules.items():
            if slug not in self.catalog or not isinstance(rule, dict):
                continue
            if self._rule_is_unverified(rule):
                return True
        return False

    def _load_offsets(self) -> dict[str, Any]:
        cfg, source = self._load_offsets_with_source()
        self.rules_source = source
        self._rules_signature = (self._stat_sig(self.offsets_path), self._stat_sig(self.cached_rules_path))
        return cfg

    def _load_offsets_with_source(self) -> tuple[dict[str, Any], str]:
        bundled = self._read_rules_file(self.offsets_path)
        cached = self._read_rules_file(self.cached_rules_path)
        try:
            from calibration import choose_rules

            b_sig = self._stat_sig(self.offsets_path)
            c_sig = self._stat_sig(self.cached_rules_path)
            chosen, source = choose_rules(
                bundled,
                (b_sig[0] / 1e9) if b_sig else None,
                cached,
                (c_sig[0] / 1e9) if c_sig else None,
            )
        except Exception:
            chosen, source = (cached, "cached") if cached is not None and bundled is None else (bundled, "bundled")
        cfg = json.loads(json.dumps(self.default_offsets))
        if isinstance(chosen, dict):
            cfg.update(chosen)
        verified = cfg.get("verified")
        if isinstance(verified, str):
            cfg["verified"] = verified.strip().lower() in ("1", "true", "yes")
        else:
            cfg["verified"] = bool(verified)
        return cfg, source

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed or not parsed.get("verified_offsets"):
            return []
        if parsed.get("checksum_ok") is False:
            return []
        data: bytes = parsed.get("raw") or b""
        rules = self.offsets_cfg.get("rules") or {}
        unlocks: list[tuple[str, str]] = []
        for slug, rule in rules.items():
            if slug not in self.catalog or not isinstance(rule, dict):
                continue
            if rule.get("verified") is False:
                continue
            try:
                hit, reason = evaluate_offset_rule(data, rule)
                if hit:
                    unlocks.append((slug, reason or slug))
            except Exception:
                continue
        return unlocks

    def format_save(self, parsed: dict[str, Any]) -> str:
        parts = [f"size={parsed['size']} bytes", f"hdr={parsed['header_hex'][:23]}"]
        if parsed.get("checksum_ok") is False:
            parts.append("checksum=BAD")
        elif parsed.get("checksum_ok") is True:
            parts.append("checksum=ok")
        if parsed.get("verified_offsets"):
            v_cnt, u_cnt = self.verified_rule_counts()
            if u_cnt > 0:
                parts.append(f"offsets=verified ({v_cnt} live, {u_cnt} capturing diffs)")
            else:
                parts.append(f"offsets=verified ({v_cnt} live)")
        else:
            parts.append("offsets=uncalibrated (capturing save diffs automatically)")
        for k, v in (parsed.get("telemetry") or {}).items():
            parts.append(f"{k}={v}")
        return ", ".join(parts)
