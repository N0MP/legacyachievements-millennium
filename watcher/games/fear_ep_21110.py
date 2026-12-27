"""F.E.A.R.: Extraction Point (Steam AppID 21110) live winmm.dll bridge + RAM + save/profile adapter.

Verified against live Steam FEARXP.exe (PE timestamp 0x450B3629), FEARXP GameServer.dll
(GamD60E.tmp, PE timestamp 0x450DA83E), EchoPatch dinput8.dll, and decoded PC Extraction Point saves.
"""

from __future__ import annotations

import configparser
import json
import math
import os
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import fear_watcher as fw

try:
    from . import fearxp_bridge
except ImportError:
    import fearxp_bridge  # type: ignore[no-redef]

from .base import GameAdapter

APPID = 21110
GAME_TITLE = "F.E.A.R.: Extraction Point"
PROCESS_NAMES: tuple[str, ...] = ("fearxp.exe",)

# Verified FEARXP.exe (PE 0x450B3629) offsets
EXE_MAP_OFFSET = 0x21007F        # 60-byte ASCII world string (e.g. "Church_01.World00p")
EXE_LOADING_OFFSET = 0x2173B8    # int32: 0 == loading, nonzero == active gameplay
EXE_CUTSCENE_OFFSET = 0x214DA4   # int32: 0 == gameplay, nonzero == cutscene/camera active

# Verified client Gam*.tmp flashlight offsets (CPlayerMgr static + 0x388)
CLIENT_FLASHLIGHT_CHARGE_OFF = 0x211668    # double (max 20.0)
CLIENT_FLASHLIGHT_MAX_OFF = 0x211670       # float (20.0)
CLIENT_FLASHLIGHT_RECHARGE_OFF = 0x211674  # float (5.0)

# Verified server Gam*.tmp (PE 0x450DA83E) CPlayerObj offsets (via EchoPatch-safe PlayerObjList AOB)
OFF_M_FMAXHITPOINTS = 0x754        # f32
OFF_M_FHITPOINTS = 0x758           # f32
OFF_M_DESTRUCTIBLEFLAGS = 0x768    # u8 (bit 0x02 = dead)
OFF_M_HCURWEAPON = 0x81C           # u32 (CArsenal.m_hCurWeapon -> HRECORD)
OFF_M_PAMMO = 0x824                # u32* (CArsenal.m_pAmmo -> 44 x int32)
EP_AMMO_COUNT = 44
OFF_M_EPLAYERSTATE = 0xB1C         # i32 (1=alive, 2=dead)
OFF_DW_NUM_SHOTS_FIRED = 0x253C    # u32
OFF_DW_NUM_HITS = 0x2540           # u32
OFF_DW_NUM_ENEMY_KILLS = 0x2550    # u32
OFF_DW_NUM_TIMES_KILLED = 0x255C   # u32
OFF_DW_NUM_TIMES_HIT = 0x2560      # u32
OFF_M_FSLOWMO_MAX = 0x25F0         # f32
OFF_M_BSLOWMO_CONTROLLED = 0x25F8  # u8 (bool: player-controlled SlowMo active)
PLAYER_READ_SIZE = 0x2620

FEAR_MY_WRATH_MIN_KILLS = 180

# Verified Extraction Point CArsenal.m_pAmmo indices (FEARXP_Trainer.CT + live Steam probe)
EP_AMMO_INDEX_TO_WEAPON: dict[int, str] = {
    1: "assault_rifle",
    5: "repeating_cannon",
    8: "deployable_turret",
    10: "frag_grenade",
    13: "laser_carbine",
    25: "minigun",
    26: "rocket_launcher",
    27: "penetrator",
    31: "pistol",
    32: "particle_weapon",
    33: "proximity_mine",
    34: "remote_bomb",
    36: "asp_rifle",
    38: "shotgun",
    39: "submachine_gun",
}

EP_WEAPON_KILL_TARGETS: tuple[tuple[str, str, int, str], ...] = (
    ("laser-showoff-ep", "laser_carbine", 30, "Type-12 Laser Carbine"),
    ("minigun-marauder-ep", "minigun", 30, "TG-2A Minigun"),
    ("boomstick-ep", "shotgun", 40, "VK-12 Combat Shotgun"),
    ("nail-gunner-ep", "penetrator", 30, "HV Penetrator"),
    ("turret-master-ep", "deployable_turret", 15, "Deployable Turret"),
)

EP_WORLDS: tuple[str, ...] = (
    "xp_intro",
    "church_01",
    "church_02",
    "warehouse_01",
    "warehouse_02",
    "warehouse_03",
    "subway_01",
    "subway_02",
    "subway_03",
    "office_01",
    "hospital_01",
    "hospital_02",
    "hospital_03",
)

EP_TRANSITIONS: dict[tuple[str, str], str] = {
    ("church_02", "warehouse_01"): "church-of-fear",
    ("warehouse_02", "warehouse_03"): "entering-desolation",
    ("subway_03", "office_01"): "confronting-the-leviathans",
}

EP_MISSION_TO_WORLD: dict[str, str] = {
    "xp_intro": "xp_intro",
    "xp_chu01": "church_01",
    "xp_chu02": "church_02",
    "xp_war01": "warehouse_01",
    "xp_war02": "warehouse_02",
    "xp_war03": "warehouse_03",
    "xp_sub01": "subway_01",
    "xp_sub02": "subway_02",
    "xp_sub03": "subway_03",
    "xp_off01": "office_01",
    "xp_hos01": "hospital_01",
    "xp_hos02": "hospital_02",
    "xp_hos03": "hospital_03",
}

# Verified Extraction Point voicemail phones (3 in Interval 02 Flight + 3 in Interval 04 Malice = 6)
EP_INTEL_PHONES: tuple[str, ...] = (
    "A01-Phone01",
    "B02-Phone01",
    "B05-PR-Phone01",
    "C01-Phone00",
    "C02-Phone00",
    "C03-Phone00",
)


def scan_ep_phones(data: bytes) -> list[str]:
    """Return list of answered Extraction Point voicemail phone prefixes in a .sav buffer."""
    if len(data) < 64 or data[:8] != fw._SAV_HEADER:
        return []
    found: list[str] = []
    for pref in EP_INTEL_PHONES:
        if fw.is_jupiter_switch_activated(data, pref) is True:
            found.append(pref)
    return found


# 25 achievements — EXACT total = 1,000 pts (all 9 existing slugs preserved untouched)
ACHIEVEMENT_CATALOG: dict[str, dict[str, Any]] = {
    "church-of-fear": {
        "title": "Sanctuary Lost",
        "description": "Escape the Church and reach the Warehouse in Extraction Point.",
        "points": 20,
        "category": "Progression",
        "hidden": False,
    },
    "entering-desolation": {
        "title": "Entering Desolation",
        "description": 'Complete the Extraction Point campaign through "Holiday".',
        "points": 40,
        "category": "Progression",
        "hidden": False,
    },
    "confronting-the-leviathans": {
        "title": "Confronting the Leviathans",
        "description": 'Complete the Extraction Point campaign through "The L".',
        "points": 40,
        "category": "Progression",
        "hidden": False,
    },
    "living-in-fear": {
        "title": "Living in Fear",
        "description": "Complete the Extraction Point campaign.",
        "points": 60,
        "category": "Completion",
        "hidden": False,
    },
    "mastery-of-fear": {
        "title": "Mastery of Fear",
        "description": "Complete the Extraction Point campaign on Extreme.",
        "points": 100,
        "category": "Completion",
        "hidden": False,
    },
    "achievement-boost": {
        "title": "Achievement Boost",
        "description": "Find all the health and slo-mo boosters in the Extraction Point campaign.",
        "points": 50,
        "category": "Collection",
        "hidden": False,
    },
    "take-a-message": {
        "title": "Take a Message",
        "description": "Answer all phone messages in the Extraction Point campaign.",
        "points": 40,
        "category": "Collection",
        "hidden": False,
    },
    "no-batteries": {
        "title": "No Batteries",
        "description": "Complete the Extraction Point campaign without letting the flashlight run down.",
        "points": 50,
        "category": "Challenge",
        "hidden": False,
    },
    "fear-my-wrath": {
        "title": "Fear My Wrath",
        "description": "Kill every enemy in the Extraction Point campaign.",
        "points": 80,
        "category": "Challenge",
        "hidden": False,
    },
    "survivalist-ep": {
        "title": "Survivalist - EP",
        "description": "Complete the Extraction Point campaign without dying.",
        "points": 60,
        "category": "Challenge",
        "hidden": False,
    },
    "real-time-ep": {
        "title": "Real Time - EP",
        "description": "Complete the Extraction Point campaign without using SlowMo.",
        "points": 50,
        "category": "Challenge",
        "hidden": False,
    },
    "no-juice-ep": {
        "title": "No Juice - EP",
        "description": "Complete the Extraction Point campaign without using any boosters.",
        "points": 50,
        "category": "Challenge",
        "hidden": False,
    },
    "slow-jo-ep": {
        "title": "Slow Jo - EP",
        "description": "Kill 5 enemies with one SlowMo use in the Extraction Point campaign.",
        "points": 30,
        "category": "Combat",
        "hidden": False,
    },
    "explosives-expert-ep": {
        "title": "Explosives Expert - EP",
        "description": "Kill 3 or more enemies with a single N6A3, AT-S, or M77 in the Extraction Point campaign.",
        "points": 30,
        "category": "Combat",
        "hidden": False,
    },
    "dead-eye-ep": {
        "title": "Dead Eye - EP",
        "description": "Kill 75 enemies with headshots in the Extraction Point campaign.",
        "points": 35,
        "category": "Combat",
        "hidden": False,
    },
    "environmentalist-ep": {
        "title": "Environmentalist - EP",
        "description": "Kill 10 enemies with barrels, fire extinguishers, or fuse boxes in the Extraction Point campaign.",
        "points": 25,
        "category": "Combat",
        "hidden": False,
    },
    "brawler-ep": {
        "title": "Brawler - EP",
        "description": "Kill 20 enemies with Punches or Rifle Butts in the Extraction Point campaign.",
        "points": 25,
        "category": "Combat",
        "hidden": False,
    },
    "black-belt-ep": {
        "title": "Black Belt - EP",
        "description": "Kill 20 enemies with Roundhouse Kicks, Flying Kicks, or Slide Tackles in the Extraction Point campaign.",
        "points": 25,
        "category": "Combat",
        "hidden": False,
    },
    "laser-showoff-ep": {
        "title": "Laser Showoff - EP",
        "description": "Kill 30 enemies with the Type-12 Laser Carbine in the Extraction Point campaign.",
        "points": 30,
        "category": "Combat",
        "hidden": False,
    },
    "minigun-marauder-ep": {
        "title": "Minigun Marauder - EP",
        "description": "Kill 30 enemies with the TG-2A Minigun in the Extraction Point campaign.",
        "points": 30,
        "category": "Combat",
        "hidden": False,
    },
    "turret-master-ep": {
        "title": "Turret Master - EP",
        "description": "Kill 15 enemies with Deployable Turrets in the Extraction Point campaign.",
        "points": 30,
        "category": "Combat",
        "hidden": False,
    },
    "heavy-metal-ep": {
        "title": "Heavy Metal - EP",
        "description": "Destroy 3 REV6 Powered Armor units in the Extraction Point campaign.",
        "points": 30,
        "category": "Combat",
        "hidden": False,
    },
    "ghost-buster-ep": {
        "title": "Ghost Hunter - EP",
        "description": "Defeat 10 Phantoms in the Extraction Point campaign.",
        "points": 25,
        "category": "Combat",
        "hidden": False,
    },
    "boomstick-ep": {
        "title": "Pumpshotty Ownage - EP",
        "description": "Kill 40 enemies with the VK-12 Combat Shotgun in the Extraction Point campaign.",
        "points": 25,
        "category": "Combat",
        "hidden": False,
    },
    "nail-gunner-ep": {
        "title": "Perforator - EP",
        "description": "Kill 30 enemies with the HV Penetrator in the Extraction Point campaign.",
        "points": 20,
        "category": "Combat",
        "hidden": False,
    },
}


def normalize_ep_world(raw: str | None) -> str:
    if not raw:
        return ""
    s = raw.strip().replace("/", "\\")
    if "\\" in s:
        s = s.rsplit("\\", 1)[-1]
    low = s.lower()
    if low.endswith(".world00p"):
        low = low[:-9]
    elif low.endswith(".world00"):
        low = low[:-8]
    return EP_MISSION_TO_WORLD.get(low, low)


def default_ep_state_path() -> Path:
    return fw.default_state_path().parent / "fearxp_state.json"


def default_ep_roots(extra_dirs: list[str] | None = None) -> list[Path]:
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        key = str(p).lower()
        if key not in seen and p.is_dir():
            seen.add(key)
            roots.append(p)

    for raw in extra_dirs or []:
        if raw:
            _add(Path(os.path.expandvars(raw)).expanduser())

    pub = os.environ.get("PUBLIC", "").strip()
    if pub:
        _add(Path(pub) / "Documents" / "TimeGate Studios" / "FEARXP")
    _add(Path(r"C:\Users\Public\Documents\TimeGate Studios\FEARXP"))
    userprofile = os.environ.get("USERPROFILE", "").strip()
    if userprofile:
        _add(Path(userprofile) / "Documents" / "My Games" / "TimeGate Studios" / "FEARXP")
        _add(Path(userprofile) / "Documents" / "My Games" / "FEARXP")
    return roots


def parse_ep_save_ini(text: str) -> dict[str, Any]:
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read_string(text)
    except Exception:
        return {}
    out: dict[str, Any] = {}
    if cp.has_section("FEARXP"):
        for k in ("Reload_World", "Reload_Time", "Reload_Title", "Continue"):
            if cp.has_option("FEARXP", k):
                out[k] = cp.get("FEARXP", k).strip()
        if "Reload_World" in out:
            out["reload_world_norm"] = normalize_ep_world(out["Reload_World"])
    return out


@dataclass
class EpRamSnapshot:
    world: str = ""
    loading: bool = False
    cutscene: int = 0
    player_ptr: int = 0
    player_state: int = 0
    destructible_flags: int = 0
    hp: float = 0.0
    max_hp: float = 0.0
    max_slowmo: float = 0.0
    slowmo_controlled: bool = False
    shots_fired: int = 0
    enemy_kills: int = 0
    times_killed: int = 0
    cur_weapon_handle: int = 0
    cur_weapon_name: str = ""
    ammo: tuple[int, ...] = ()
    flashlight_charge: float | None = None
    flashlight_max: float | None = None


class EpMemoryReader:
    """Read-only FEARXP.exe + Gam*.tmp (server + client) memory reader."""

    def __init__(self, backend: fw.MemoryBackend | None = None) -> None:
        self.backend: fw.MemoryBackend | None = backend
        self.pid: int | None = None
        self.exe_base: int = 0
        self.server_base: int = 0
        self.server_size: int = 0
        self.client_base: int = 0
        self.client_size: int = 0
        self.begin_global: int = 0
        self.end_global: int = 0

    def attach(self, pid: int, backend: fw.MemoryBackend | None = None) -> bool:
        self.close()
        self.pid = pid
        if backend is not None:
            self.backend = backend
        else:
            wb = fw.WindowsFearMemoryBackend(pid)
            if not wb.attached:
                return False
            self.backend = wb
        return self._resolve_modules()

    def _resolve_modules(self) -> bool:
        if self.backend is None:
            return False
        mods = self.backend.list_modules()
        self.exe_base = 0
        self.server_base = 0
        self.server_size = 0
        self.client_base = 0
        self.client_size = 0
        self.begin_global = 0
        self.end_global = 0

        gam_candidates: list[tuple[str, int, int]] = []
        for name, base, size in mods:
            low = name.lower()
            if low == "fearxp.exe" and self.exe_base == 0:
                self.exe_base = base
            elif (low.startswith("gam") and low.endswith(".tmp")) or low in ("gameserver.dll", "gameclient.dll"):
                gam_candidates.append((low, base, size))

        if self.exe_base == 0:
            return False

        for low, base, size in gam_candidates:
            if self.server_base == 0 and size >= 0x200000:
                img = self.backend.read_bytes(base, size)
                if img:
                    hits = fw.scan_aob(img, fw.PLAYER_OBJ_LIST_AOB)
                    if hits:
                        off = hits[0]
                        bg = struct.unpack_from("<I", img, off + 2)[0]
                        eg = struct.unpack_from("<I", img, off + 8)[0]
                        if fw.valid_ptr(bg) and fw.valid_ptr(eg):
                            self.server_base, self.server_size = base, size
                            self.begin_global, self.end_global = bg, eg
                            continue
            if self.client_base == 0 and size >= 0x212000:
                fc = self.backend.read_bytes(base + CLIENT_FLASHLIGHT_MAX_OFF, 8)
                if fc and len(fc) == 8:
                    fmax, frech = struct.unpack("<ff", fc)
                    if abs(fmax - 20.0) < 0.5 and abs(frech - 5.0) < 0.5:
                        self.client_base, self.client_size = base, size
        return True

    def _read_u32(self, addr: int) -> int | None:
        if self.backend is None or not fw.valid_ptr(addr):
            return None
        b = self.backend.read_bytes(addr, 4)
        return struct.unpack("<I", b)[0] if b and len(b) == 4 else None

    def read_snapshot(self) -> EpRamSnapshot | None:
        if self.backend is None or not self.exe_base:
            return None

        raw_world = self.backend.read_bytes(self.exe_base + EXE_MAP_OFFSET, 60)
        if raw_world is None:
            return None
        nul = raw_world.find(b"\x00")
        if nul != -1:
            raw_world = raw_world[:nul]
        world_str = raw_world.decode("ascii", errors="ignore").strip()

        load_b = self.backend.read_bytes(self.exe_base + EXE_LOADING_OFFSET, 4)
        cut_b = self.backend.read_bytes(self.exe_base + EXE_CUTSCENE_OFFSET, 4)
        loading = (struct.unpack("<i", load_b)[0] == 0) if load_b and len(load_b) == 4 else False
        cutscene = struct.unpack("<i", cut_b)[0] if cut_b and len(cut_b) == 4 else 0

        snap = EpRamSnapshot(world=world_str, loading=loading, cutscene=cutscene)
        if loading or not world_str:
            return snap

        if not self.begin_global or not self.client_base:
            self._resolve_modules()

        if self.client_base:
            fb = self.backend.read_bytes(self.client_base + CLIENT_FLASHLIGHT_CHARGE_OFF, 12)
            if fb and len(fb) == 12:
                fcharge, fmax = struct.unpack("<df", fb)
                if math.isfinite(fcharge) and math.isfinite(fmax) and 0.0 <= fcharge <= 25.0 and abs(fmax - 20.0) < 0.5:
                    snap.flashlight_charge = fcharge
                    snap.flashlight_max = fmax

        if not self.begin_global:
            return snap

        vec_begin = self._read_u32(self.begin_global)
        vec_end = self._read_u32(self.end_global)
        if not vec_begin or not vec_end or vec_end <= vec_begin:
            return snap
        player_ptr = self._read_u32(vec_begin)
        if not fw.valid_ptr(player_ptr):
            return snap

        pbuf = self.backend.read_bytes(player_ptr, PLAYER_READ_SIZE)
        if not pbuf or len(pbuf) < PLAYER_READ_SIZE:
            return snap

        snap.player_ptr = player_ptr
        snap.max_hp = struct.unpack_from("<f", pbuf, OFF_M_FMAXHITPOINTS)[0]
        snap.hp = struct.unpack_from("<f", pbuf, OFF_M_FHITPOINTS)[0]
        snap.destructible_flags = pbuf[OFF_M_DESTRUCTIBLEFLAGS]
        snap.player_state = struct.unpack_from("<i", pbuf, OFF_M_EPLAYERSTATE)[0]
        snap.shots_fired = struct.unpack_from("<I", pbuf, OFF_DW_NUM_SHOTS_FIRED)[0]
        snap.enemy_kills = struct.unpack_from("<I", pbuf, OFF_DW_NUM_ENEMY_KILLS)[0]
        snap.times_killed = struct.unpack_from("<I", pbuf, OFF_DW_NUM_TIMES_KILLED)[0]
        snap.max_slowmo = struct.unpack_from("<f", pbuf, OFF_M_FSLOWMO_MAX)[0]
        snap.slowmo_controlled = pbuf[OFF_M_BSLOWMO_CONTROLLED] != 0
        h_wep = struct.unpack_from("<I", pbuf, OFF_M_HCURWEAPON)[0]
        snap.cur_weapon_handle = h_wep
        if h_wep:
            snap.cur_weapon_name = fw.read_hrecord_name(self.backend, h_wep)
        ammo_ptr = struct.unpack_from("<I", pbuf, OFF_M_PAMMO)[0]
        if fw.valid_ptr(ammo_ptr):
            abuf = self.backend.read_bytes(ammo_ptr, EP_AMMO_COUNT * 4)
            if abuf and len(abuf) == EP_AMMO_COUNT * 4:
                snap.ammo = struct.unpack(f"<{EP_AMMO_COUNT}i", abuf)
        return snap

    def close(self) -> None:
        if self.backend is not None:
            try:
                self.backend.close()
            except Exception:
                pass
        self.backend = None
        self.pid = None
        self.exe_base = 0
        self.server_base = 0
        self.client_base = 0
        self.begin_global = 0
        self.end_global = 0


class EpAchievementTracker:
    """Stateful tracker for F.E.A.R.: Extraction Point (21110)."""

    def __init__(self, state_path: Path | None = None) -> None:
        self.state_path = state_path or default_ep_state_path()
        self.state = self._load_state()
        self._last_world: str = ""
        self._hospital03_active_gameplay: bool = False
        self._prev_cutscene: int = 0
        self._prev_times_killed: int | None = None
        self._weapon_attributor = fw.WeaponKillAttributor(EP_AMMO_INDEX_TO_WEAPON)

    def _default_state(self) -> dict[str, Any]:
        return {
            "version": 2,
            "unlocked": {},
            "profile_difficulty": None,
            "run_started": False,
            "run_min_difficulty": None,
            "run_flashlight_depleted": False,
            "run_died": False,
            "run_slowmo_used": False,
            "run_booster_used": False,
            "run_campaign_kills": 0,
            "save_last_world": "",
            "endgame_seen": False,
            "collected_phones": [],
            "weapon_kills": {},
            "live_stats": {},
        }

    def _load_state(self) -> dict[str, Any]:
        st = self._default_state()
        if self.state_path.is_file():
            try:
                loaded = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    st.update(loaded)
            except Exception:
                pass
        return st

    def save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(self.state_path)
        except Exception:
            pass

    def reset_ram_baselines(self) -> None:
        self._last_world = ""
        self._hospital03_active_gameplay = False
        self._prev_cutscene = 0
        self._prev_times_killed = None
        self._weapon_attributor.reset()

    def _mark_unlocked(self, out: list[tuple[str, str]], slug: str, reason: str) -> None:
        if slug not in ACHIEVEMENT_CATALOG:
            return
        if slug in self.state["unlocked"]:
            return
        self.state["unlocked"][slug] = int(time.time())
        out.append((slug, reason))

    def _start_new_run(self) -> None:
        diff = self.state.get("profile_difficulty")
        self.state["run_started"] = True
        self.state["run_min_difficulty"] = diff
        self.state["run_flashlight_depleted"] = False
        self.state["run_died"] = False
        self.state["run_slowmo_used"] = False
        self.state["run_booster_used"] = False
        self.state["run_campaign_kills"] = 0

    def set_profile_difficulty(self, difficulty: int | None) -> None:
        if difficulty is None or not (0 <= difficulty <= 3):
            return
        prev = self.state.get("profile_difficulty")
        self.state["profile_difficulty"] = difficulty
        if self.state.get("run_started"):
            cur_min = self.state.get("run_min_difficulty")
            if cur_min is None or difficulty < cur_min:
                self.state["run_min_difficulty"] = difficulty
        if prev != difficulty:
            self.save_state()

    def _evaluate_completion(self, out: list[tuple[str, str]], source: str) -> None:
        self._mark_unlocked(out, "living-in-fear", f"Completed Extraction Point ({source})")
        diff = self.state.get("run_min_difficulty")
        if diff is None:
            diff = self.state.get("profile_difficulty")
        if diff == 3:
            self._mark_unlocked(out, "mastery-of-fear", f"Completed Extraction Point on Extreme ({source})")
        if self.state.get("run_started"):
            if not self.state.get("run_flashlight_depleted"):
                self._mark_unlocked(out, "no-batteries", f"Completed Extraction Point without depleting flashlight ({source})")
            if not self.state.get("run_died"):
                self._mark_unlocked(out, "survivalist-ep", f"Completed Extraction Point without dying ({source})")
            if not self.state.get("run_slowmo_used"):
                self._mark_unlocked(out, "real-time-ep", f"Completed Extraction Point without SlowMo ({source})")
            if not self.state.get("run_booster_used"):
                self._mark_unlocked(out, "no-juice-ep", f"Completed Extraction Point without boosters ({source})")
            ckills = int(self.state.get("run_campaign_kills") or 0)
            if ckills >= FEAR_MY_WRATH_MIN_KILLS:
                self._mark_unlocked(out, "fear-my-wrath", f"Killed {ckills} enemies in Extraction Point ({source})")

    def _check_weapon_targets(self, out: list[tuple[str, str]]) -> None:
        wkills = self.state.get("weapon_kills") or {}
        for slug, wkey, target, label in EP_WEAPON_KILL_TARGETS:
            cnt = int(wkills.get(wkey) or 0)
            if cnt >= target:
                self._mark_unlocked(out, slug, f"{cnt}/{target} kills with {label}")

    def process_live_bridge_state(self, doc: dict[str, Any]) -> list[tuple[str, str]]:
        """Ingest live state JSON written by fearxp_winmm_bridge.dll."""
        out: list[tuple[str, str]] = []
        if not isinstance(doc, dict):
            return out
        dirty = False

        for slug in doc.get("unlocked") or []:
            if isinstance(slug, str) and slug in ACHIEVEMENT_CATALOG:
                if slug not in self.state["unlocked"]:
                    self._mark_unlocked(out, slug, "Live winmm bridge unlock")
                    dirty = True

        stats = doc.get("stats")
        if isinstance(stats, dict):
            live_stats = self.state.setdefault("live_stats", {})
            for k, v in stats.items():
                if isinstance(v, int) and not isinstance(v, bool):
                    prev = int(live_stats.get(k) or 0)
                    if v > prev:
                        live_stats[k] = v
                        dirty = True

            if stats.get("slowmo_used_in_run") is True and not self.state.get("run_slowmo_used"):
                self.state["run_slowmo_used"] = True
                dirty = True
            if stats.get("player_died_in_run") is True and not self.state.get("run_died"):
                self.state["run_died"] = True
                dirty = True

            ck = int(stats.get("campaign_kills") or 0)
            if ck > int(self.state.get("run_campaign_kills") or 0):
                self.state["run_campaign_kills"] = ck
                dirty = True

            if int(stats.get("max_explosive_multikill") or 0) >= 3:
                self._mark_unlocked(out, "explosives-expert-ep", "Bridge: 3+ kills with single explosive")
            if int(stats.get("environmental_kills") or 0) >= 10:
                self._mark_unlocked(out, "environmentalist-ep", "Bridge: 10+ environmental kills")
            if int(stats.get("max_slowmo_kills") or 0) >= 5:
                self._mark_unlocked(out, "slow-jo-ep", "Bridge: 5+ kills in single SlowMo")
            if int(stats.get("headshot_kills") or 0) >= 75:
                self._mark_unlocked(out, "dead-eye-ep", "Bridge: 75+ headshot kills")
            if int(stats.get("punch_melee_kills") or 0) >= 20:
                self._mark_unlocked(out, "brawler-ep", "Bridge: 20+ punch/rifle-butt kills")
            if int(stats.get("kick_melee_kills") or 0) >= 20:
                self._mark_unlocked(out, "black-belt-ep", "Bridge: 20+ kick/slide-tackle kills")
            if int(stats.get("turret_kills") or 0) >= 15:
                self._mark_unlocked(out, "turret-master-ep", "Bridge: 15+ Deployable Turret kills")
            if int(stats.get("rev6_kills") or 0) >= 3:
                self._mark_unlocked(out, "heavy-metal-ep", "Bridge: 3+ REV6 Powered Armor kills")
            if int(stats.get("phantom_kills") or 0) >= 10:
                self._mark_unlocked(out, "ghost-buster-ep", "Bridge: 10+ Phantom kills")

        wmap = doc.get("weapon_kills")
        if isinstance(wmap, dict):
            wkills = self.state.setdefault("weapon_kills", {})
            for wkey, val in wmap.items():
                if isinstance(wkey, str) and isinstance(val, int) and val > int(wkills.get(wkey) or 0):
                    wkills[wkey] = val
                    dirty = True
            self._check_weapon_targets(out)

        if dirty or out:
            self.save_state()
        return out

    def process_ram_snapshot(self, snap: EpRamSnapshot) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        if snap.loading:
            return out

        world = normalize_ep_world(snap.world)
        dirty = False

        # Level transitions & new-run detection
        if world:
            prev_w = self._last_world
            if world in ("xp_intro", "church_01") and prev_w not in ("xp_intro", "church_01"):
                if not self.state.get("run_started") or world == "xp_intro":
                    self._start_new_run()
                    dirty = True
            if prev_w and (prev_w, world) in EP_TRANSITIONS:
                slug = EP_TRANSITIONS[(prev_w, world)]
                self._mark_unlocked(out, slug, f"RAM transition {prev_w} -> {world}")
                dirty = True
            if world != prev_w:
                self._last_world = world
                if world != "hospital_03":
                    self._hospital03_active_gameplay = False

        alive = snap.player_ptr != 0 and snap.player_state == 1 and (snap.destructible_flags & 0x02) == 0

        # Death tracking for Survivalist - EP
        if snap.player_ptr != 0:
            if snap.player_state == 2 or (snap.destructible_flags & 0x02) != 0:
                if not self.state.get("run_died"):
                    self.state["run_died"] = True
                    dirty = True
            if self._prev_times_killed is not None and snap.times_killed > self._prev_times_killed:
                if not self.state.get("run_died"):
                    self.state["run_died"] = True
                    dirty = True
            self._prev_times_killed = snap.times_killed

            if snap.slowmo_controlled and not self.state.get("run_slowmo_used"):
                self.state["run_slowmo_used"] = True
                dirty = True

        # Boosters (verified PC cap: max_hp >= 155, max_slowmo >= 12.25; baseline 100 HP / 10s SlowMo)
        if snap.player_ptr != 0 and math.isfinite(snap.max_hp) and math.isfinite(snap.max_slowmo):
            if 100.0 <= snap.max_hp <= 250.0 and 10.0 <= snap.max_slowmo <= 20.0:
                if snap.max_hp > 100.5 or snap.max_slowmo > 10.5:
                    if not self.state.get("run_booster_used"):
                        self.state["run_booster_used"] = True
                        dirty = True
                if snap.max_hp >= 155.0 and snap.max_slowmo >= 12.25:
                    self._mark_unlocked(out, "achievement-boost", f"RAM max HP {snap.max_hp:.0f} & SlowMo {snap.max_slowmo:.2f}s")
                    dirty = True

        # Weapon-specific kill tracking fallback (HRECORD name + CArsenal.m_pAmmo)
        if snap.player_ptr != 0:
            attributed = self._weapon_attributor.process_sample(
                player_ptr=snap.player_ptr,
                cur_weapon_handle=snap.cur_weapon_handle,
                cur_weapon_name=snap.cur_weapon_name,
                ammo=snap.ammo,
                shots_fired=snap.shots_fired,
                enemy_kills=snap.enemy_kills,
            )
            if attributed:
                wkills = self.state.setdefault("weapon_kills", {})
                total_delta = 0
                for wkey, dk in attributed:
                    wkills[wkey] = int(wkills.get(wkey) or 0) + dk
                    total_delta += dk
                if total_delta > 0:
                    self.state["run_campaign_kills"] = int(self.state.get("run_campaign_kills") or 0) + total_delta
                dirty = True
                self._check_weapon_targets(out)

        # Flashlight battery check (persist failure across reloads)
        if alive and snap.cutscene == 0 and snap.flashlight_charge is not None:
            if snap.flashlight_charge <= 0.05:
                if not self.state.get("run_flashlight_depleted"):
                    self.state["run_flashlight_depleted"] = True
                    dirty = True

        # Campaign completion on Hospital_03 (Interval 06 - Epilogue)
        if world == "hospital_03":
            if alive and snap.cutscene == 0:
                self._hospital03_active_gameplay = True
            elif self._hospital03_active_gameplay and self._prev_cutscene == 0 and snap.cutscene != 0 and alive:
                self._evaluate_completion(out, "Hospital_03 end cutscene")
                dirty = True

        self._prev_cutscene = snap.cutscene
        if dirty or out:
            self.save_state()
        return out

    def process_save_event(
        self,
        parsed_sav: dict[str, Any],
        *,
        is_reload_sav: bool = True,
        is_initial_scan: bool = False,
    ) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        dirty = False

        found_phones = parsed_sav.get("collected_phones") or []
        if found_phones:
            known = set(self.state.get("collected_phones") or [])
            before_cnt = len(known)
            known.update(found_phones)
            if len(known) != before_cnt:
                self.state["collected_phones"] = sorted(known)
                dirty = True
            if len(known) >= len(EP_INTEL_PHONES):
                self._mark_unlocked(out, "take-a-message", f"Answered all {len(known)}/{len(EP_INTEL_PHONES)} phones")
                dirty = True

        max_hp = parsed_sav.get("max_health")
        max_slowmo = parsed_sav.get("max_slowmo")
        if max_hp is not None and max_slowmo is not None:
            if max_hp > 100.5 or max_slowmo > 10.5:
                if not self.state.get("run_booster_used"):
                    self.state["run_booster_used"] = True
                    dirty = True
            if max_hp >= 155 and max_slowmo >= 12.25:
                self._mark_unlocked(out, "achievement-boost", f"Save max HP {max_hp} & SlowMo {max_slowmo:.2f}s")
                dirty = True

        world = normalize_ep_world(parsed_sav.get("world") or parsed_sav.get("mission"))
        if is_reload_sav and world and not is_initial_scan:
            prev_w = self.state.get("save_last_world", "")
            if world in ("xp_intro", "church_01") and prev_w != world:
                self._start_new_run()
                dirty = True
            elif prev_w and (prev_w, world) in EP_TRANSITIONS:
                slug = EP_TRANSITIONS[(prev_w, world)]
                self._mark_unlocked(out, slug, f"Save transition {prev_w} -> {world}")
                dirty = True
            if world != prev_w:
                self.state["save_last_world"] = world
                dirty = True

        if dirty or out:
            self.save_state()
        return out

    def process_game_ini_event(self, parsed_ini: dict[str, Any], *, is_initial_scan: bool = False) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        end_game = bool(parsed_ini.get("end_game"))
        prev_seen = bool(self.state.get("endgame_seen"))
        if is_initial_scan:
            if end_game != prev_seen:
                self.state["endgame_seen"] = end_game
                self.save_state()
            return out
        if end_game and not prev_seen:
            self.state["endgame_seen"] = True
            self._evaluate_completion(out, "Game.ini EndGame=1")
            self.save_state()
        elif not end_game and prev_seen:
            self.state["endgame_seen"] = False
            self.save_state()
        return out


def _build_catalog() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for order, (slug, meta) in enumerate(ACHIEVEMENT_CATALOG.items()):
        out[slug] = {
            "title": meta["title"],
            "description": meta["description"],
            "points": int(meta["points"]),
            "category": meta["category"],
            "order": order,
            "hidden": bool(meta.get("hidden", False)),
        }
    return out


class FearExtractionPointAdapter(GameAdapter):
    appid = APPID
    title = GAME_TITLE
    short_name = "fear_ep"
    process_names = PROCESS_NAMES
    default_test_slug = "entering-desolation"
    catalog = _build_catalog()
    detection_status = "full"

    def __init__(
        self,
        state_path: Path | None = None,
        live_path: Path | None = None,
        game_dirs: list[Path] | None = None,
    ) -> None:
        self.tracker = EpAchievementTracker(state_path=state_path)
        self._live_path = live_path
        self._game_dirs = game_dirs
        self._live_cache_key: tuple[Any, ...] | None = None
        self._bridge_status: dict[str, str] = {}

    def _ensure_bridges(self) -> None:
        try:
            dirs = self._game_dirs if self._game_dirs is not None else fearxp_bridge.discover_game_dirs()
            running = fearxp_bridge._fearxp_running() if dirs else False
            for game in dirs:
                status = fearxp_bridge.install_bridge(game, running=running)
                if self._bridge_status.get(str(game)) != status:
                    fearxp_bridge.LOG.info("F.E.A.R. EP winmm bridge %s: %s", game, status)
                    self._bridge_status[str(game)] = status
        except Exception as exc:
            fearxp_bridge.LOG.warning("F.E.A.R. EP bridge discovery skipped: %s", exc)

    def poll_live(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        self._ensure_bridges()
        path = self._live_path or fearxp_bridge.live_state_path()
        try:
            st = path.stat()
            key = (str(path), st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
            if key != self._live_cache_key:
                doc = fearxp_bridge.read_live_state_doc(path)
                if doc is not None:
                    out.extend(self.tracker.process_live_bridge_state(doc))
                    self._live_cache_key = key
        except OSError:
            pass
        return out

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        dirs = default_ep_roots(extra_dirs)
        seen = {str(p).lower() for p in dirs}
        for p in super().save_dirs(extra_dirs):
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                dirs.append(p)
        return dirs

    def list_save_files(self, roots: list[Path]) -> list[Path]:
        files: list[Path] = []
        seen: set[str] = set()
        for root in roots:
            if not root.is_dir():
                continue
            for name in ("Game.ini", "Profile000.gdb"):
                p = root / name
                if p.is_file():
                    key = str(p).lower()
                    if key not in seen:
                        seen.add(key)
                        files.append(p)
            save_root = root / "Save"
            if not save_root.is_dir():
                continue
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
        if len(data) >= 4 and data[:4] == b"GADB":
            gdb = fw.parse_gdb_bytes(data)
            if gdb is None:
                return None
            diff = fw.extract_profile_difficulty(gdb)
            return {"kind": "gdb", "difficulty": diff}
        if len(data) >= 8 and data[:8] == fw._SAV_HEADER:
            sav = fw.parse_fear_sav(data)
            if sav is not None:
                sav["kind"] = "sav"
                sav["collected_phones"] = scan_ep_phones(data)
            return sav
        text = data.decode("latin1", errors="ignore")
        if "[Game]" in text and "EndGame" in text:
            ini = fw.parse_game_ini(text)
            ini["kind"] = "game_ini"
            return ini
        if "[FEARXP]" in text and ("Reload_World" in text or "Continue" in text):
            ini = parse_ep_save_ini(text)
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
        if kind == "save_ini":
            rw = parsed.get("reload_world_norm")
            if rw:
                return self.tracker.process_save_event({"world": rw}, is_reload_sav=True, is_initial_scan=is_initial_scan)
            return []
        if kind == "sav":
            return self.tracker.process_save_event(parsed, is_reload_sav=is_reload_sav, is_initial_scan=is_initial_scan)
        return []

    def format_save(self, parsed: dict[str, Any]) -> str:
        kind = parsed.get("kind")
        if kind == "gdb":
            return f"Profile difficulty={parsed.get('difficulty')}"
        if kind == "game_ini":
            return f"Game.ini EndGame={parsed.get('end_game')}"
        if kind == "save_ini":
            return f"Save1001.ini Reload_World={parsed.get('reload_world_norm') or parsed.get('Reload_World')}"
        return f"world={parsed.get('world') or parsed.get('mission')} max_hp={parsed.get('max_health')} max_slowmo={parsed.get('max_slowmo')}"
