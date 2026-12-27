"""The Saboteur (Steam 24880): read-only live RAM, .profile save parser, and telemetry tailer."""
from __future__ import annotations

import json
import logging
import os
import re
import struct
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from .base import GameAdapter

LOG = logging.getLogger(__name__)
APPID = 24880
ROOT = Path(__file__).resolve().parents[2]
FILE_SIZE = 159736

# Verified on Steam Saboteur.exe (PE32, ImageBase 0x00400000, ASLR disabled)
PREFERRED_BASE = 0x00400000
ACH_TABLE_PTR_RVA = 0x00E0F4B8   # VA 0x0120F4B8 -> g_pAchTable
ACH_TABLE_OFFSET = 0x27074       # int32[45] live achievement unlock array
ACH_SLOT_COUNT = 45

# Unique 1-hit AOB signatures in decrypted .text (RVAs relative to ImageBase 0x00400000)
SIGNATURES = {
    0x0002B1D0: bytes.fromhex("53 32 DB E9 55 B3 05 00 90 13 72 06 32 C0 5B C2"),
    0x0002B1E2: bytes.fromhex("8B 54 24 08 83 FA 4F 8B 0D B8 F4 20 01 77 29 8B 84 91 74 70 02 00 83 F8"),
}

# Exact 0..44 index -> slug mapping matching AchievementsManager.lua tAchievementsList
ID_TO_SLUG: dict[int, str] = {
    0: "knockwurst",
    1: "out-of-the-frying-pan",
    2: "crashlander",
    3: "bridge-buster",
    4: "repo-man",
    5: "rescue",
    6: "pole-position",
    7: "payback",
    8: "the-legend-begins",
    9: "tourist",
    10: "hell-on-wheels",
    11: "weapon-master",
    12: "solid-gold",
    13: "saint-honore",
    14: "demolition-derby",
    15: "fenderbender",
    16: "top-o-the-world",
    17: "liberator-of-france",
    18: "silent-death",
    19: "northern-command",
    20: "western-command",
    21: "southern-command",
    22: "buried-secrets",
    23: "road-trip",
    24: "pint-and-a-shag",
    25: "chain-smoker",
    26: "into-the-fire",
    27: "casanova",
    28: "silver-streak",
    29: "gold-medalist",
    30: "first-blood",
    31: "commando",
    32: "wrecking-crew",
    33: "unnatural-disaster",
    34: "walking-wmd",
    35: "fatherland-fighter",
    36: "coast-guard",
    37: "guerilla-warfare",
    38: "pigeon-parfait",
    39: "no-witnesses",
    40: "master-of-disguise",
    41: "trick-or-treat",
    42: "high-diver",
    43: "vive-la-resistance",
    44: "not-on-my-watch",
}

FREEPLAY_KEY_TO_SLUG: dict[str, str] = {
    "EIFFEL": "top-o-the-world",
    "AFP_ANY": "first-blood",
    "AFP_EACH_TYPE": "commando",
    "AFP_PARIS1": "wrecking-crew",
    "AFP_PARIS2": "unnatural-disaster",
    "AFP_PARIS3": "walking-wmd",
    "AFP_SAAR": "fatherland-fighter",
    "AFP_LEHAVRE": "coast-guard",
    "AFP_COUNTRY": "guerilla-warfare",
}

# Exact 15-zone ambient freeplay type layout from AmbientRubberStamp.lua (self.tTypes)
AMBIENT_ZONE_TYPES = [
    ["AAGun_P1", "Armored_P1", "Dierker_P1", "FuelStation_P1", "General_P1", "PostCard_P1", "PropSpeaker_P1", "Radar_P1", "Searchlight_P1", "SniperNest_P1", "SupplyDrop_P1", "SweetJump_P1", "TopSpot_P1", "Tower_P1"],
    ["AAGun_P2", "Armored_P2", "Dierker_P2", "FuelStation_P2", "General_P2", "PostCard_P2", "PropSpeaker_P2", "Radar_P2", "Searchlight_P2", "SniperNest_P2", "SupplyDrop_P2", "TopSpot_P2", "Tower_P2"],
    ["AAGun_P3", "Armored_P3", "Dierker_P3", "FuelStation_P3", "General_P3", "PostCard_P3", "PropSpeaker_P3", "Radar_P3", "Searchlight_P3", "SniperNest_P3", "SupplyDrop_P3", "SweetJump_P3", "TopSpot_P3", "Tower_P3"],
    ["AAGun_SB", "Armored_SB", "General_SB", "Radar_SB", "Rocket_SB", "Searchlight_SB", "SniperNest_SB", "SupplyDrop_SB", "SweetJump_SB", "Tower_SB"],
    ["AAGun_LH", "Armored_LH", "CoastalGun_LH", "FuelStation_LH", "General_LH", "PostCard_LH", "PropSpeaker_LH", "Radar_LH", "Rocket_LH", "Searchlight_LH", "SniperNest_LH", "SupplyDrop_LH", "SweetJump_LH", "TopSpot_LH", "Tower_LH"],
    ["AAGun_CA", "Armored_CA", "CoastalGun_CA", "FuelStation_CA", "General_CA", "PostCard_CA", "PropSpeaker_CA", "Radar_CA", "Rocket_CA", "Searchlight_CA", "SniperNest_CA", "SupplyDrop_CA", "SweetJump_CA", "TopSpot_CA", "Tower_CA"],
    ["AAGun_LN", "Armored_LN", "CoastalGun_LN", "FuelStation_LN", "General_LN", "PostCard_LN", "PropSpeaker_LN", "Radar_LN", "Rocket_LN", "Searchlight_LN", "SniperNest_LN", "SupplyDrop_LN", "SweetJump_LN", "TopSpot_LN", "Tower_LN"],
    ["AAGun_PC", "Armored_PC", "CoastalGun_PC", "FuelStation_PC", "General_PC", "PostCard_PC", "PropSpeaker_PC", "Radar_PC", "Rocket_PC", "Searchlight_PC", "SniperNest_PC", "SupplyDrop_PC", "SweetJump_PC", "TopSpot_PC", "Tower_PC"],
    ["AAGun_NM", "Armored_NM", "FuelStation_NM", "General_NM", "PropSpeaker_NM", "Radar_NM", "Rocket_NM", "Searchlight_NM", "SniperNest_NM", "SupplyDrop_NM", "Tower_NM"],
    ["AAGun_CT", "Armored_CT", "FuelStation_CT", "General_CT", "PostCard_CT", "PropSpeaker_CT", "Radar_CT", "Rocket_CT", "Searchlight_CT", "SniperNest_CT", "SupplyDrop_CT", "Tower_CT"],
    ["AAGun_BG", "Armored_BG", "FuelStation_BG", "General_BG", "PropSpeaker_BG", "Radar_BG", "Rocket_BG", "Searchlight_BG", "SniperNest_BG", "SupplyDrop_BG", "Tower_BG"],
    ["Converter_CB", "Rocket_CB"],
    ["FuelStation_PR", "Rocket_PR", "Zeppelin_PR"],
    ["ChemicalTank_CF"],
    ["Radar_OS", "RadioControl_OS", "RadioTower_OS"],
]

AMBIENT_ACHIEVE_TYPES = (
    "AAGun", "Armored", "CoastalGun", "Dierker", "FuelStation", "General",
    "PropSpeaker", "PostCard", "Radar", "Rocket", "Searchlight", "SniperNest",
    "SupplyDrop", "SweetJump", "TopSpot", "Tower",
)

PERK_CATEGORIES = (
    "brawling", "hardware", "sniping", "explosives", "demolitions",
    "sabotage", "mayhem", "racing", "mechanics", "evasion",
)
PERK_BRONZE_OFFSETS = (5, 20, 39, 54, 61, 72, 87, 106, 121, 140)
PERK_SILVER_OFFSETS = (10, 25, 44, 55, 62, 77, 92, 111, 126, 145)
PERK_GOLD_OFFSETS = (15, 34, 49, 56, 67, 82, 101, 116, 131, 150)

_LUA_START = bytes.fromhex("dec0dec0")
_LUA_END = bytes.fromhex("0df0adde")
_LUA_FIELDS = (
    ("save_version", "s"),
    ("open_missions", "t"),
    ("hidden_starters", "t"),
    ("completed_missions", "t"),
    ("world_nodes", "t"),
    ("world_cinematic_nodes", "t"),
    ("world_static_tags", "t"),
    ("disabled_missions", "t"),
    ("active_arc", "s"),
    ("potential_missions", "t"),
    ("active_missions", "t"),
    ("special_unlocked", "t"),
    ("hq_points", "t"),
    ("misc", "t"),
    ("player_interior", "s"),
)


class MemoryReadError(ValueError):
    pass


class _LuaReader:
    def __init__(self, b: bytes, p: int):
        self.b = b
        self.p = p

    def take(self, n: int) -> bytes:
        if n < 0 or self.p + n > len(self.b):
            raise ValueError(f"truncated at {self.p:#x}")
        x = self.b[self.p : self.p + n]
        self.p += n
        return x

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def string(self) -> str:
        e = self.b.find(b"\0", self.p)
        if e < 0:
            raise ValueError("unterminated string")
        s = self.b[self.p : e]
        self.p = e + 1
        return s.decode("latin1")

    def key(self) -> Any:
        t = self.take(1)[0]
        if t == 0:
            return self.string()
        if t == 1:
            return struct.unpack("<i", self.take(4))[0]
        if t == 2:
            return struct.unpack("<f", self.take(4))[0]
        raise ValueError(f"unknown key type {t} at {self.p - 1:#x}")

    def value(self, t: int) -> Any:
        if t == 0:
            return self.string()
        if t == 1:
            return struct.unpack("<f", self.take(4))[0]
        if t == 2:
            v = self.take(1)[0]
            if v not in (0, 1):
                raise ValueError(f"bad bool {v} at {self.p - 1:#x}")
            return bool(v)
        if t == 3:
            return struct.unpack("<i", self.take(4))[0]
        if t == 4:
            return self.table()
        raise ValueError(f"unknown value type {t} at {self.p:#x}")

    def table(self) -> dict[Any, Any]:
        if self.take(4) != _LUA_START:
            raise ValueError(f"expected table at {self.p - 4:#x}")
        n = self.u32()
        if n > 100000:
            raise ValueError("bad count")
        d: dict[Any, Any] = {}
        for _ in range(n):
            t = self.u32()
            k = self.key()
            d[k] = self.value(t)
        if self.take(4) != _LUA_END:
            raise ValueError(f"expected end at {self.p - 4:#x}")
        return d


def decode_lua_snapshot(b: bytes) -> tuple[dict[str, Any], int, int]:
    starts = [m.start() for m in re.finditer(rb"SV[0-9][0-9]\x00\xde\xc0\xde\xc0", b)]
    if len(starts) != 1:
        raise ValueError(f"Lua snapshot markers: {starts}")
    r = _LuaReader(b, starts[0])
    out: dict[str, Any] = {}
    for name, kind in _LUA_FIELDS:
        out[name] = r.string() if kind == "s" else r.table()
    return out, starts[0], r.p


def _find_t_start(b: bytes, lua_end: int) -> int:
    pat = struct.pack("<I", 99999)
    pos = lua_end
    while True:
        idx = b.find(pat, pos)
        if idx == -1 or idx + 8 + 4 + 240 * 9 > len(b):
            return -1
        ts = idx + 8
        if struct.unpack_from("<I", b, ts)[0] == 15:
            v0, c0, t0 = struct.unpack_from("<BII", b, ts + 4)
            v1, c1, t1 = struct.unpack_from("<BII", b, ts + 13)
            if v0 == 1 and t0 == 26 and c0 <= 26 and v1 == 1 and t1 == 13 and c1 <= 13:
                return ts
        pos = idx + 1


def _parse_perks(b: bytes, ts: int) -> dict[str, Any] | None:
    base = ts - 0xA4
    if base < 0:
        return None
    chunk = b[base : ts - 12]
    if len(chunk) < 151:
        return None
    if any(chunk[i] not in (0, 1) for i in PERK_BRONZE_OFFSETS + PERK_SILVER_OFFSETS + PERK_GOLD_OFFSETS):
        return None
    bronze = [bool(chunk[i]) for i in PERK_BRONZE_OFFSETS]
    silver = [bool(chunk[i]) for i in PERK_SILVER_OFFSETS]
    gold = [bool(chunk[i]) for i in PERK_GOLD_OFFSETS]
    return {
        "bronze_count": sum(bronze),
        "silver_count": sum(silver),
        "gold_count": sum(gold),
    }


def _parse_ambient(b: bytes, ts: int) -> dict[str, Any]:
    zones = []
    types_done = set()
    any_non_general_supply = False
    postcards_collected = 0
    postcards_total = 0
    topspot_p3 = (0, 0)
    for zi, ztypes in enumerate(AMBIENT_ZONE_TYPES):
        row_base = ts + 4 + zi * 16 * 9
        z_comp = 0
        z_tot = 0
        for ti, name in enumerate(ztypes):
            v, c, t = struct.unpack_from("<BII", b, row_base + ti * 9)
            if v != 1:
                c, t = 0, 0
            z_comp += c
            z_tot += t
            stype = name.split("_")[0]
            if c > 0:
                types_done.add(stype)
                if stype not in ("General", "SupplyDrop"):
                    any_non_general_supply = True
            if stype == "PostCard":
                postcards_collected += c
                postcards_total += t
            if name == "TopSpot_P3":
                topspot_p3 = (c, t)
        zones.append({"completed": z_comp, "total": z_tot, "finished_nrf": z_tot > 0 and z_comp >= z_tot - 3})
    return {
        "any_non_general_supply": any_non_general_supply,
        "all_16_types_completed": all(t in types_done for t in AMBIENT_ACHIEVE_TYPES),
        "postcards_collected": postcards_collected,
        "postcards_total": postcards_total,
        "topspot_p3_completed": topspot_p3[0],
        "topspot_p3_total": topspot_p3[1],
        "paris1_done": zones[0]["finished_nrf"],
        "paris2_done": zones[1]["finished_nrf"],
        "paris3_done": zones[2]["finished_nrf"],
        "saar_done": zones[3]["finished_nrf"],
        "lehavre_done": zones[4]["finished_nrf"],
        "country_done": all(zones[z]["finished_nrf"] for z in range(5, 11)),
    }


def _parse_stats(b: bytes, ts: int) -> dict[str, Any] | None:
    t_end = ts + 4 + 240 * 9
    if t_end + 4 > len(b):
        return None
    rec6_cnt = struct.unpack_from("<I", b, t_end)[0]
    if rec6_cnt > 3000:
        return None
    pos = t_end + 4 + rec6_cnt * 6 + 8
    if pos + 4 > len(b):
        return None
    shop_cnt = struct.unpack_from("<I", b, pos)[0]
    if shop_cnt > 200:
        return None
    p41 = pos + 4 + shop_cnt * 4
    if p41 + 4 > len(b):
        return None
    cnt41 = struct.unpack_from("<I", b, p41)[0]
    if cnt41 > 200 or p41 + 4 + cnt41 * 5 + 4 > len(b):
        return None
    p45 = p41 + 4 + cnt41 * 5
    cnt45 = struct.unpack_from("<I", b, p45)[0]
    if cnt45 > 200 or p45 + 4 + cnt45 * 2 + 0xB4 + 0x192 > len(b):
        return None
    sb = p45 + 4 + cnt45 * 2 + 0xB4
    lc_off = sb + 0x18E
    list_cnt = struct.unpack_from("<I", b, lc_off)[0]
    contraband_spent = None
    if list_cnt <= 200 and lc_off + 4 + list_cnt * 8 + 8 <= len(b):
        al = lc_off + 4 + list_cnt * 8
        _, contraband_spent = struct.unpack_from("<II", b, al)
    cars, trucks, apcs, tanks, planes, zeppelins = struct.unpack_from("<6I", b, sb + 0x0F5)
    return {
        "nazis_killed_by_surprise": struct.unpack_from("<I", b, sb + 0x040)[0],
        "cigarettes_smoked": struct.unpack_from("<I", b, sb + 0x060)[0],
        "civilians_saved": struct.unpack_from("<I", b, sb + 0x068)[0],
        "vehicles_destroyed": cars + trucks + apcs + tanks + planes + zeppelins,
        "deescalations_by_kissing": struct.unpack_from("<I", b, sb + 0x15A)[0],
        "total_contraband_spent": contraband_spent,
    }


def parse_profile_bytes(b: bytes) -> dict[str, Any] | None:
    if not isinstance(b, (bytes, bytearray)) or len(b) != FILE_SIZE:
        return None
    _, header_size, size = struct.unpack_from("<III", b, 0)
    if header_size != 0x30 or size != len(b) or b[0x858:0x85C] != b"10VS":
        return None
    try:
        lua, _, end = decode_lua_snapshot(b)
    except ValueError:
        return None
    completed = [x for x in lua.get("completed_missions", {}).values() if isinstance(x, str)]
    t_start = _find_t_start(b, end)
    return {
        "completed_missions": completed,
        "perks": _parse_perks(b, t_start) if t_start != -1 else None,
        "ambient": _parse_ambient(b, t_start) if t_start != -1 else None,
        "stats": _parse_stats(b, t_start) if t_start != -1 else None,
    }


def evaluate_profile(parsed: dict[str, Any], catalog: dict[str, dict[str, Any]]) -> list[tuple[str, str]]:
    done = {m.lower() for m in parsed.get("completed_missions") or []}
    perks = parsed.get("perks")
    ambient = parsed.get("ambient")
    stats = parsed.get("stats")
    unlocks: list[tuple[str, str]] = []
    for slug, ach in catalog.items():
        tr = ach.get("trigger_rule") or {}
        rule = tr.get("save_rule")
        if not isinstance(rule, dict):
            continue
        ok = False
        reason = "save rule"
        if "all_completed_missions" in rule:
            ok = all((m + "_ActionPackage").lower() in done for m in rule["all_completed_missions"])
            reason = "completed mission in .profile"
        elif "perk_rule" in rule and perks:
            pr = rule["perk_rule"]
            if pr == "any_silver":
                ok = perks["silver_count"] >= 1
            elif pr == "any_gold":
                ok = perks["gold_count"] >= 1
            elif pr == "all_gold":
                ok = perks["gold_count"] >= 10
            reason = f"perk milestone ({pr})"
        elif "ambient_rule" in rule and ambient:
            ar = rule["ambient_rule"]
            if ar == "first_blood":
                ok = ambient["any_non_general_supply"]
            elif ar == "commando":
                ok = ambient["all_16_types_completed"]
            elif ar == "tourist":
                ok = ambient["postcards_total"] > 0 and ambient["postcards_collected"] >= ambient["postcards_total"]
            elif ar == "topspot_p3_all":
                ok = ambient["topspot_p3_total"] > 0 and ambient["topspot_p3_completed"] >= ambient["topspot_p3_total"]
            elif ar in ("paris1", "paris2", "paris3", "saar", "lehavre", "country"):
                ok = bool(ambient.get(f"{ar}_done"))
            reason = f"ambient freeplay ({ar})"
        elif "stat_rule" in rule and stats:
            field = rule["stat_rule"]["field"]
            val = stats.get(field)
            ok = (val is not None) and (val >= rule["stat_rule"]["gte"])
            reason = f"WSStatistics {field}={val}"
        if ok:
            unlocks.append((slug, reason))
    return unlocks


class SaboteurMemoryReader:
    """Read-only memory reader for Saboteur.exe's live 45-slot WSAchievementManager table."""

    def __init__(self, backend: Any):
        self.backend = backend
        self.verified_base: int | None = None

    def read(self, address: int, size: int) -> bytes:
        data = self.backend.read(address, size)
        if not data or len(data) != size:
            raise MemoryReadError(f"Short read at 0x{address:X} ({size} bytes)")
        return data

    def verify(self, base: int) -> bool:
        if not base:
            return False
        if self.verified_base == base:
            return True
        try:
            for rva, expected in SIGNATURES.items():
                if self.read(base + rva, len(expected)) != expected:
                    return False
        except (MemoryReadError, OSError):
            return False
        self.verified_base = base
        return True

    def read_unlocked_ids(self) -> list[int]:
        try:
            base = self.backend.module_base()
            if not self.verify(base):
                return []
            ptr1 = struct.unpack("<I", self.read(base + ACH_TABLE_PTR_RVA, 4))[0]
            if not (0x00100000 <= ptr1 < 0x7FFF0000):
                return []
            raw1 = self.read(ptr1 + ACH_TABLE_OFFSET, ACH_SLOT_COUNT * 4)
            raw2 = self.read(ptr1 + ACH_TABLE_OFFSET, ACH_SLOT_COUNT * 4)
            if raw1 != raw2:
                return []
            slots = struct.unpack(f"<{ACH_SLOT_COUNT}i", raw1)
            out = []
            for idx, val in enumerate(slots):
                if 1 <= val <= 1000:
                    out.append(idx)
            return out
        except (MemoryReadError, OSError, struct.error):
            return []


def _processes() -> list[int]:
    if sys.platform != "win32":
        return []
    from . import _running_process_ids
    return _running_process_ids("Saboteur.exe")


def open_memory(pid: int) -> Any:
    from .fallout_3_22370 import WindowsFallout3MemoryBackend
    from .syberia2_46510 import _modules

    backend = WindowsFallout3MemoryBackend(pid)
    pid = int(pid)

    def module_base() -> int:
        if not backend._base and backend.handle:
            mod = _modules(pid).get("saboteur.exe") or {}
            backend._base = int(mod.get("base") or 0)
        return backend._base

    backend._base = 0
    backend.module_base = module_base
    return backend


def data_dir() -> Path:
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser()
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements"


def _catalog() -> dict[str, dict[str, Any]]:
    try:
        d = json.loads((ROOT / "data" / "24880.json").read_text(encoding="utf-8"))
        return {a["slug"]: a for a in d.get("achievements", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


class SaboteurAdapter(GameAdapter):
    appid = APPID
    title = "The Saboteur"
    short_name = "The Saboteur"
    process_names = ("saboteur.exe",)
    default_test_slug = "knockwurst"
    detection_status = "verified"

    def __init__(
        self,
        memory_backend: Any = None,
        state_path: Path | str | None = None,
        telemetry_path: Path | str | None = None,
        save_dirs: list[Path | str] | None = None,
        *,
        process_finder: Any = None,
        memory_factory: Any = None,
        clock: Any = time.monotonic,
    ):
        self.catalog = _catalog()
        self._clock = clock
        self._fixed = memory_backend is not None
        self._memory = memory_backend
        self._reader = SaboteurMemoryReader(memory_backend) if memory_backend is not None else None
        self._pid: int | None = None
        self._processes = process_finder or _processes
        self._open = memory_factory or open_memory
        self._fixed_dirs = [Path(p) for p in save_dirs] if save_dirs is not None else None
        self._last_proc_scan = -100.0
        self._announced: set[str] = set()
        self._unlocked: set[str] = set()
        self._telemetry_offset = 0

        if state_path is not None:
            self.state_path: Path | None = Path(state_path)
        elif self._fixed:
            self.state_path = None
        else:
            self.state_path = data_dir() / "saboteur_24880_state.json"

        if telemetry_path is not None:
            self.telemetry_path = Path(telemetry_path)
        else:
            self.telemetry_path = data_dir() / "saboteur_24880_events.jsonl"

        if self.state_path is not None:
            try:
                d = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(d, dict) and isinstance(d.get("unlocked"), list):
                    self._unlocked = {s for s in d["unlocked"] if isinstance(s, str) and s in self.catalog}
            except (OSError, ValueError, TypeError):
                pass

    def _save_state(self) -> None:
        if self.state_path is None:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.state_path.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump({"appid": APPID, "unlocked": sorted(self._unlocked)}, f, indent=2)
                os.replace(tmp, self.state_path)
            except Exception:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        except OSError:
            pass

    def save_dirs(self, extra_dirs: list[Path] | None = None) -> list[Path]:
        out: list[Path] = []
        if self._fixed_dirs is not None:
            out.extend(self._fixed_dirs)
        else:
            out.extend(super().save_dirs(extra_dirs))
            roots: list[Path] = []
            for env_key in ("USERPROFILE", "OneDrive", "OneDriveConsumer"):
                v = os.environ.get(env_key, "").strip()
                if v:
                    roots.append(Path(v) / "Documents")
            roots.append(Path.home() / "Documents")
            for doc in roots:
                for folder in ("The Saboteur\u2122", "The Saboteur"):
                    cand = doc / "My Games" / folder / "SaveGames"
                    if cand.is_dir():
                        out.append(cand)
        if extra_dirs:
            for p in extra_dirs:
                out.append(Path(p))
        unique: dict[str, Path] = {}
        for p in out:
            unique.setdefault(str(p).lower(), p)
        return list(unique.values())

    def list_save_files(self, extra_dirs: list[Path] | None = None) -> list[Path]:
        found: list[Path] = []
        seen: set[str] = set()
        for d in self.save_dirs(extra_dirs):
            if not d.is_dir():
                continue
            try:
                for p in sorted(d.glob("*.profile")):
                    if p.is_file() and p.stat().st_size == FILE_SIZE:
                        key = str(p).lower()
                        if key not in seen:
                            seen.add(key)
                            found.append(p)
            except OSError:
                continue
        return found

    def evaluate_save(self, path: Path, data: bytes) -> list[tuple[str, str]]:
        parsed = parse_profile_bytes(data)
        if not parsed:
            return []
        return evaluate_profile(parsed, self.catalog)

    def _ensure_reader(self) -> SaboteurMemoryReader | None:
        if self._fixed:
            return self._reader
        now = self._clock()
        if self._reader is not None:
            if self._pid is not None and self._pid not in self._processes():
                self.close()
            else:
                return self._reader
        if now - self._last_proc_scan < 1.0:
            return None
        self._last_proc_scan = now
        pids = self._processes()
        if not pids:
            return None
        try:
            backend = self._open(pids[0])
            self._memory = backend
            self._reader = SaboteurMemoryReader(backend)
            self._pid = pids[0]
            return self._reader
        except Exception:
            return None

    def _poll_telemetry_file(self) -> list[tuple[str, str]]:
        results: list[tuple[str, str]] = []
        try:
            if not self.telemetry_path.is_file():
                return results
            size = self.telemetry_path.stat().st_size
            if size < self._telemetry_offset:
                self._telemetry_offset = 0
            if size == self._telemetry_offset:
                return results
            with self.telemetry_path.open("rb") as f:
                f.seek(self._telemetry_offset)
                chunk = f.read()
                self._telemetry_offset = f.tell()
            for raw_line in chunk.splitlines():
                line = raw_line.decode("utf-8", errors="ignore").strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                slug = ev.get("slug")
                if not slug and isinstance(ev.get("key"), str):
                    slug = FREEPLAY_KEY_TO_SLUG.get(ev["key"].upper())
                if not slug and isinstance(ev.get("id"), int):
                    slug = ID_TO_SLUG.get(ev["id"])
                if slug and slug in self.catalog:
                    results.append((slug, "live dinput8 freeplay bridge"))
        except OSError:
            pass
        return results

    def poll_telemetry(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        changed = False
        # 1. Pure read-only live RAM poll (all 36 non-freeplay + any bridged slots in int32[45])
        reader = self._ensure_reader()
        if reader is not None:
            for aid in reader.read_unlocked_ids():
                slug = ID_TO_SLUG.get(aid)
                if slug and slug in self.catalog and slug not in self._announced:
                    self._announced.add(slug)
                    if slug not in self._unlocked:
                        self._unlocked.add(slug)
                        changed = True
                    out.append((slug, f"live RAM WSAchievementManager[{aid}]"))
        # 2. Optional dinput8.dll JSONL telemetry tailer ("EIFFEL" + 8 "AFP_*")
        for slug, reason in self._poll_telemetry_file():
            if slug not in self._announced:
                self._announced.add(slug)
                if slug not in self._unlocked:
                    self._unlocked.add(slug)
                    changed = True
                out.append((slug, reason))
        if changed:
            self._save_state()
        return out

    def close(self) -> None:
        if not self._fixed and self._memory is not None:
            try:
                close_fn = getattr(self._memory, "close", None)
                if callable(close_fn):
                    close_fn()
            except Exception:
                pass
            self._memory = None
            self._reader = None
            self._pid = None
