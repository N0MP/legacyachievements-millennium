"""F.E.A.R.: Perseus Mandate (Steam AppID 21120) live winmm.dll bridge + RAM + save/profile adapter.

Verified against live Steam FEARXP2.exe (PE timestamp 0x46FC10A3), GameServer.dll
(GamDE3C.tmp, PE timestamp 0x46FC10E0), GameClient.dll (GamB9DC.tmp / Gam6EE6.tmp,
PE timestamp 0x46FC10FE), EchoPatch, and decoded public Perseus Mandate saves/profiles.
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
    from . import fearxp2_bridge
except ImportError:
    import fearxp2_bridge  # type: ignore[no-redef]

from .base import GameAdapter

APPID = 21120
GAME_TITLE = "F.E.A.R.: Perseus Mandate"
PROCESS_NAMES: tuple[str, ...] = ("fearxp2.exe",)

# Verified FEARXP2.exe (PE 0x46FC10A3) offsets
EXE_MAP_OFFSET = 0x21208C        # 90-byte ASCII world string
EXE_LOADING_OFFSET = 0x2193D0    # int32: 0 == loading, nonzero == active gameplay
EXE_CUTSCENE_OFFSET = 0x216DC4   # int32: 0 == gameplay, nonzero == cutscene active

# Verified server Gam*.tmp (GameServer.dll, PE 0x46FC10E0) CPlayerObj offsets
OFF_M_FMAXHITPOINTS = 0x7AC        # f32
OFF_M_HCURWEAPON = 0x870           # u32 (CArsenal.m_hCurWeapon -> HRECORD)
OFF_M_PAMMO = 0x878                # u32* (CArsenal.m_pAmmo -> 56 x int32)
PM_AMMO_COUNT = 56
OFF_M_EPLAYERSTATE = 0xC8C         # i32 (1=alive, 2=dead)
OFF_DW_NUM_SHOTS_FIRED = 0x264C    # u32
OFF_DW_NUM_HITS = 0x2650           # u32
OFF_DW_NUM_ENEMY_KILLS = 0x2660    # u32
OFF_DW_NUM_TIMES_KILLED = 0x266C   # u32
OFF_DW_NUM_TIMES_HIT = 0x2670      # u32
OFF_DW_HIT_LOCATIONS = 0x2674      # 6 x u32
OFF_M_FSLOWMO_MAX = 0x2700         # f32
PLAYER_READ_SIZE = 0x2720

# Verified Perseus Mandate CArsenal.m_pAmmo indices (FEARXP2_Trainer.CT + live Steam scan)
PM_AMMO_INDEX_TO_WEAPON: dict[int, str] = {
    0: "advanced_rifle",
    2: "assault_rifle",
    7: "repeating_cannon",
    9: "lightning_arc",
    12: "deployable_turret",
    14: "frag_grenade",
    15: "grenade_launcher",
    19: "laser_carbine",
    36: "minigun",
    37: "rocket_launcher",
    38: "penetrator",
    42: "pistol",
    43: "particle_weapon",
    44: "proximity_mine",
    45: "remote_bomb",
    47: "asp_rifle",
    49: "shotgun",
    50: "submachine_gun",
}

PM_ARMS_MASTER_WEAPONS: frozenset[str] = frozenset(PM_AMMO_INDEX_TO_WEAPON.values())

# Exact ammo/weapon database record name substrings -> canonical weapon key (from HandleDestruction)
PM_AMMO_NAME_PATTERNS: tuple[tuple[str, str], ...] = (
    ("advancedrifle", "advanced_rifle"),
    ("advanced_rifle", "advanced_rifle"),
    ("ves", "advanced_rifle"),
    ("assaultrifle", "assault_rifle"),
    ("assault_rifle", "assault_rifle"),
    ("g2a2", "assault_rifle"),
    ("repeatingcannon", "repeating_cannon"),
    ("cannon", "repeating_cannon"),
    ("mp50", "repeating_cannon"),
    ("lightning", "lightning_arc"),
    ("arc", "lightning_arc"),
    ("lp4", "lightning_arc"),
    ("turret", "deployable_turret"),
    ("frag", "frag_grenade"),
    ("n6a3", "frag_grenade"),
    ("grenadelauncher", "grenade_launcher"),
    ("grenade_launcher", "grenade_launcher"),
    ("k3bt", "grenade_launcher"),
    ("k3-bt", "grenade_launcher"),
    ("laser", "laser_carbine"),
    ("type12", "laser_carbine"),
    ("type-12", "laser_carbine"),
    ("minigun", "minigun"),
    ("tg2a", "minigun"),
    ("tg-2a", "minigun"),
    ("rocket", "rocket_launcher"),
    ("missile", "rocket_launcher"),
    ("mod3", "rocket_launcher"),
    ("penetrator", "penetrator"),
    ("nail", "penetrator"),
    ("hv", "penetrator"),
    ("pistol", "pistol"),
    ("at14", "pistol"),
    ("particle", "particle_weapon"),
    ("type7", "particle_weapon"),
    ("proximity", "proximity_mine"),
    ("mine", "proximity_mine"),
    ("ats", "proximity_mine"),
    ("remote", "remote_bomb"),
    ("m77", "remote_bomb"),
    ("asp", "asp_rifle"),
    ("shotgun", "shotgun"),
    ("vk12", "shotgun"),
    ("submachine", "submachine_gun"),
    ("smg", "submachine_gun"),
    ("rpl", "submachine_gun"),
)


def normalize_ammo_to_weapon(ammo_name: str | None) -> str | None:
    if not ammo_name:
        return None
    low = ammo_name.strip().lower()
    if low in PM_ARMS_MASTER_WEAPONS:
        return low
    compact = low.replace(" ", "").replace("-", "").replace("_", "")
    for pat, wkey in PM_AMMO_NAME_PATTERNS:
        if pat in low or pat in compact:
            return wkey
    return None


PM_WEAPON_KILL_TARGETS: tuple[tuple[str, str, int, str], ...] = (
    ("laser-showoff-pm", "laser_carbine", 30, "Type-12 Laser Carbine"),
    ("minigun-marauder-pm", "minigun", 30, "TG-2A Minigun"),
    ("high-tech-hitman", "lightning_arc", 20, "LP4 Lightning Arc"),
    ("an-advanced-arsenal", "advanced_rifle", 30, "VES Advanced Rifle"),
    ("the-bouncing-boom", "grenade_launcher", 20, "K3-BT Grenade Launcher"),
)

# Verified client Gam*.tmp CPlayerStats offsets
CLIENT_MAX_HEALTH_OFF = 0x23248C   # int32 (CPlayerStats + 0x0C)

# Verified Bonus Missions (Instant Action) worlds from GameClient.dll CScreenInstantAction
PM_BONUS_MISSIONS: frozenset[str] = frozenset({
    "ia_06_clinic",
    "ia_07_arena",
    "ia_08_sprint",
})

PM_WORLD_ALIASES: dict[str, str] = {
    "xp2_w01": "w01_introduction",
    "introduction": "w01_introduction",
    "w01_introduction": "w01_introduction",
    "xp2_w02": "w02_sewer",
    "sewer": "w02_sewer",
    "w02_sewer": "w02_sewer",
    "xp2_w03": "w03_streets",
    "streets": "w03_streets",
    "w03_streets": "w03_streets",
    "xp2_w04": "w04_data_center",
    "data_center": "w04_data_center",
    "w04_data_center": "w04_data_center",
    "xp2_w05": "w05_computer_core",
    "computer_core": "w05_computer_core",
    "w05_computer_core": "w05_computer_core",
    "xp2_w06": "w06_landing_zone",
    "landing_zone": "w06_landing_zone",
    "w06_landing_zone": "w06_landing_zone",
    "xp2_w07": "w07_research_facility",
    "research_facility": "w07_research_facility",
    "w07_research_facility": "w07_research_facility",
    "xp2_w08": "w08_plaza",
    "plaza": "w08_plaza",
    "w08_plaza": "w08_plaza",
    "xp2_w09": "w09_underground",
    "underground": "w09_underground",
    "w09_underground": "w09_underground",
    "xp2_w10": "w10_subway",
    "subway": "w10_subway",
    "w10_subway": "w10_subway",
    "xp2_w11": "w11_train_yard",
    "train_yard": "w11_train_yard",
    "w11_train_yard": "w11_train_yard",
    "xp2_w12": "w12_headquarters",
    "headquarters": "w12_headquarters",
    "w12_headquarters": "w12_headquarters",
    "xp2_w14": "w14_mine",
    "mine": "w14_mine",
    "w14_mine": "w14_mine",
    "xp2_w15": "w15_clone_labs",
    "clone_labs": "w15_clone_labs",
    "w15_clone_labs": "w15_clone_labs",
    "xp2_w16": "w16_clone_production",
    "clone_production": "w16_clone_production",
    "w16_clone_production": "w16_clone_production",
    "xp2_w17": "w17_escape",
    "escape": "w17_escape",
    "w17_escape": "w17_escape",
    # Bonus Missions (Instant Action)
    "ia_06_clinic": "ia_06_clinic",
    "clinic": "ia_06_clinic",
    "ia_07_arena": "ia_07_arena",
    "arena": "ia_07_arena",
    "ia_08_sprint": "ia_08_sprint",
    "sprint": "ia_08_sprint",
}

PM_CAMPAIGN_WORLDS: frozenset[str] = frozenset({
    "w01_introduction",
    "w02_sewer",
    "w03_streets",
    "w04_data_center",
    "w05_computer_core",
    "w06_landing_zone",
    "w07_research_facility",
    "w08_plaza",
    "w09_underground",
    "w10_subway",
    "w11_train_yard",
    "w12_headquarters",
    "w14_mine",
    "w15_clone_labs",
    "w16_clone_production",
    "w17_escape",
})

PM_TRANSITIONS: dict[tuple[str, str], str] = {
    ("w02_sewer", "w03_streets"): "arrival-at-the-scene",
    ("w05_computer_core", "w06_landing_zone"): "understanding-the-enemy",
    ("w08_plaza", "w09_underground"): "beginning-of-the-end",
    ("w12_headquarters", "w14_mine"): "former-foes",
    ("w14_mine", "w15_clone_labs"): "a-darker-place",
}

# Verified Perseus Mandate intel items: 7 voicemail phones + 12 laptops/dictaphones = 19 globally unique switches
PM_INTEL_ITEMS: tuple[str, ...] = (
    # 7 Phones
    "02B_Phone.GRAGG_001",
    "02B_Phone.GRAGG_002",
    "02B_Phone.GRAGG_003",
    "A02-DIA-GraggPhone",
    "04B_B0_Phone00",
    "Phone_Desk01",
    "Phone_Desk03",
    # 8 Standard Laptops / Dictaphones
    "04B_A5_AlmaLaptop",
    "Laptop_Backstory01",
    "Laptop_StoryXP2_CLG00",
    "notebook09",
    "notebook10",
    "notebook11",
    "A01-DIA-Dictaphone",
    "A03-DIA-Dictaphone",
    # 4 Nightcrawler Story Laptops
    "B03-PRE-LaptopStory",
    "06B_Laptop_NC_Story00",
    "06B_Laptop_NC_Story01",
    "06B_Laptop_NC_Story02",
)


def scan_pm_intel(data: bytes) -> list[str]:
    """Return list of collected Perseus Mandate phone/laptop prefixes in a .sav buffer."""
    if len(data) < 64 or data[:8] != fw._SAV_HEADER:
        return []
    found: list[str] = []
    for pref in PM_INTEL_ITEMS:
        if fw.is_jupiter_switch_activated(data, pref) is True:
            found.append(pref)
    return found


# 26 official Xbox 360 F.E.A.R. Files Perseus Mandate SP achievements (exact sum = 1,000 pts)
ACHIEVEMENT_CATALOG: dict[str, dict[str, Any]] = {
    "arrival-at-the-scene": {
        "title": "Arrival At the Scene",
        "description": 'Complete the Perseus Mandate campaign through "Underneath".',
        "points": 30,
        "category": "Progression",
        "hidden": False,
    },
    "understanding-the-enemy": {
        "title": "Understanding the Enemy",
        "description": 'Complete the Perseus Mandate campaign through "Disturbance".',
        "points": 30,
        "category": "Progression",
        "hidden": False,
    },
    "beginning-of-the-end": {
        "title": "Beginning of the End",
        "description": 'Complete the Perseus Mandate campaign through "The Plaza Chase".',
        "points": 30,
        "category": "Progression",
        "hidden": False,
    },
    "former-foes": {
        "title": "Former Foes",
        "description": 'Complete the Perseus Mandate campaign through "Basecamp".',
        "points": 30,
        "category": "Progression",
        "hidden": False,
    },
    "a-darker-place": {
        "title": "A Darker Place",
        "description": 'Complete the Perseus Mandate campaign through "Labyrinth".',
        "points": 30,
        "category": "Progression",
        "hidden": False,
    },
    "first-encounter": {
        "title": "First Encounter",
        "description": "Defeat the first Nightcrawler Elite.",
        "points": 20,
        "category": "Progression",
        "hidden": False,
    },
    "a-friend-in-need": {
        "title": "A Friend in Need",
        "description": "Try to save Chen.",
        "points": 20,
        "category": "Progression",
        "hidden": False,
    },
    "cutting-off-the-head": {
        "title": "Cutting Off the Head",
        "description": "Defeat the Nightcrawler Commander.",
        "points": 30,
        "category": "Progression",
        "hidden": False,
    },
    "you-like-the-juice": {
        "title": "You Like the Juice",
        "description": "Find every booster in the Perseus Mandate campaign.",
        "points": 40,
        "category": "Collection",
        "hidden": False,
    },
    "detective": {
        "title": "Detective",
        "description": "Find all phone messages and laptops in the Perseus Mandate campaign.",
        "points": 40,
        "category": "Collection",
        "hidden": False,
    },
    "an-end-to-fear": {
        "title": "An End to FEAR",
        "description": "Complete the Perseus Mandate campaign.",
        "points": 60,
        "category": "Completion",
        "hidden": False,
    },
    "nothing-to-fear": {
        "title": "Nothing to FEAR",
        "description": "Complete the Perseus Mandate campaign on Extreme difficulty.",
        "points": 90,
        "category": "Completion",
        "hidden": False,
    },
    "mastered-your-fear": {
        "title": "Mastered Your FEAR",
        "description": "Complete the Perseus Mandate campaign without dying.",
        "points": 80,
        "category": "Challenge",
        "hidden": False,
    },
    "more-assault-than-recon": {
        "title": "More Assault Than Recon",
        "description": "Kill every enemy in the Perseus Mandate campaign.",
        "points": 70,
        "category": "Challenge",
        "hidden": False,
    },
    "laser-showoff-pm": {
        "title": "Laser Showoff - PM",
        "description": "Kill 30 enemies with the Type-12 Laser Carbine in the Perseus Mandate campaign.",
        "points": 25,
        "category": "Combat",
        "hidden": False,
    },
    "minigun-marauder-pm": {
        "title": "Minigun Marauder - PM",
        "description": "Kill 30 enemies with the TG-2A Minigun in the Perseus Mandate campaign.",
        "points": 25,
        "category": "Combat",
        "hidden": False,
    },
    "high-tech-hitman": {
        "title": "High-Tech Hitman",
        "description": "Kill 20 enemies with the LP4 Lightning Arc Weapon in the Perseus Mandate campaign.",
        "points": 25,
        "category": "Combat",
        "hidden": False,
    },
    "an-advanced-arsenal": {
        "title": "An Advanced Arsenal",
        "description": "Kill 30 enemies with the VES Advanced Rifle in the Perseus Mandate campaign.",
        "points": 25,
        "category": "Combat",
        "hidden": False,
    },
    "the-bouncing-boom": {
        "title": "The Bouncing Boom",
        "description": "Kill 20 enemies with the K3-BT Grenade Launcher in the Perseus Mandate campaign.",
        "points": 25,
        "category": "Combat",
        "hidden": False,
    },
    "arms-master": {
        "title": "Arms Master",
        "description": "Kill enemies with every weapon at least once in the Perseus Mandate campaign.",
        "points": 35,
        "category": "Combat",
        "hidden": False,
    },
    "while-youre-down-there": {
        "title": "While You're Down There",
        "description": "Kill 10 critters during the Perseus Mandate campaign.",
        "points": 20,
        "category": "Combat",
        "hidden": False,
    },
    "you-must-be-on-the-team": {
        "title": "You Must Be on the Team",
        "description": "View the entire Perseus Mandate credits.",
        "points": 10,
        "category": "Miscellaneous",
        "hidden": False,
    },
    "action-initiate": {
        "title": "Action Initiate",
        "description": "Complete any Bonus Mission (Instant Action) map.",
        "points": 35,
        "category": "Completion",
        "hidden": False,
    },
    "instant-gratification": {
        "title": "Instant Gratification",
        "description": "Complete all Bonus Mission (Instant Action) maps on any difficulty in any order.",
        "points": 45,
        "category": "Completion",
        "hidden": False,
    },
    "action-veteran": {
        "title": "Action Veteran",
        "description": "Complete any Bonus Mission (Instant Action) map on Extreme difficulty.",
        "points": 45,
        "category": "Challenge",
        "hidden": False,
    },
    "glutton-for-punishment": {
        "title": "Glutton for Punishment",
        "description": "Complete all Bonus Mission (Instant Action) maps on Extreme difficulty in any order.",
        "points": 85,
        "category": "Challenge",
        "hidden": False,
    },
}


def normalize_pm_world(raw: str | None) -> str:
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
    return PM_WORLD_ALIASES.get(low, low)


def extract_has_completed_campaign(gdb_data: dict[str, Any] | None) -> bool | None:
    if not gdb_data:
        return None
    game_cat = gdb_data.get("Game")
    if isinstance(game_cat, dict):
        rec = game_cat.get("Game")
        if isinstance(rec, dict) and "HasCompletedCampaign" in rec:
            return bool(rec["HasCompletedCampaign"])
    return None


def default_pm_state_path() -> Path:
    return fw.default_state_path().parent / "fearxp2_state.json"


def default_pm_bridge_state_path() -> Path:
    return fearxp2_bridge.live_state_path()


def load_pm_bridge_state(path: Path | None = None) -> dict[str, Any] | None:
    p = path or default_pm_bridge_state_path()
    return fearxp2_bridge.read_live_state_doc(p)


def default_pm_roots(extra_dirs: list[str] | None = None) -> list[Path]:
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
        _add(Path(pub) / "Documents" / "TimeGate Studios" / "FEARXP2")
    _add(Path(r"C:\Users\Public\Documents\TimeGate Studios\FEARXP2"))
    userprofile = os.environ.get("USERPROFILE", "").strip()
    if userprofile:
        _add(Path(userprofile) / "Documents" / "My Games" / "TimeGate Studios" / "FEARXP2")
        _add(Path(userprofile) / "Documents" / "My Games" / "FEARXP2")
    return roots


def parse_pm_save_ini(text: str) -> dict[str, Any]:
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read_string(text)
    except Exception:
        return {}
    out: dict[str, Any] = {}
    if cp.has_section("FEARXP2"):
        for k in ("Reload_World", "Reload_Time", "Reload_Title", "Continue"):
            if cp.has_option("FEARXP2", k):
                out[k] = cp.get("FEARXP2", k).strip()
        if "Reload_World" in out:
            out["reload_world_norm"] = normalize_pm_world(out["Reload_World"])
    return out


@dataclass
class PmRamSnapshot:
    world: str = ""
    loading: bool = False
    cutscene: int = 0
    player_ptr: int = 0
    player_state: int = 0
    max_hp: float = 0.0
    max_slowmo: float = 0.0
    shots_fired: int = 0
    enemy_kills: int = 0
    times_killed: int = 0
    cur_weapon_handle: int = 0
    cur_weapon_name: str = ""
    ammo: tuple[int, ...] = ()


class PmMemoryReader:
    """Read-only FEARXP2.exe + Gam*.tmp memory reader."""

    def __init__(self, backend: fw.MemoryBackend | None = None) -> None:
        self.backend: fw.MemoryBackend | None = backend
        self.pid: int | None = None
        self.exe_base: int = 0
        self.server_base: int = 0
        self.server_size: int = 0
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
        self.begin_global = 0
        self.end_global = 0

        gam_candidates: list[tuple[str, int, int]] = []
        for name, base, size in mods:
            low = name.lower()
            if low == "fearxp2.exe" and self.exe_base == 0:
                self.exe_base = base
            elif (low.startswith("gam") and low.endswith(".tmp")) or low == "gameserver.dll":
                gam_candidates.append((low, base, size))

        if self.exe_base == 0:
            return False

        for low, base, size in gam_candidates:
            if size >= 0x200000:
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
                            break
        return True

    def _read_u32(self, addr: int) -> int | None:
        if self.backend is None or not fw.valid_ptr(addr):
            return None
        b = self.backend.read_bytes(addr, 4)
        return struct.unpack("<I", b)[0] if b and len(b) == 4 else None

    def read_snapshot(self) -> PmRamSnapshot | None:
        if self.backend is None or not self.exe_base:
            return None

        raw_world = self.backend.read_bytes(self.exe_base + EXE_MAP_OFFSET, 90)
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

        snap = PmRamSnapshot(world=world_str, loading=loading, cutscene=cutscene)
        if loading or not world_str:
            return snap

        if not self.begin_global:
            self._resolve_modules()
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
        snap.player_state = struct.unpack_from("<i", pbuf, OFF_M_EPLAYERSTATE)[0]
        snap.shots_fired = struct.unpack_from("<I", pbuf, OFF_DW_NUM_SHOTS_FIRED)[0]
        snap.enemy_kills = struct.unpack_from("<I", pbuf, OFF_DW_NUM_ENEMY_KILLS)[0]
        snap.times_killed = struct.unpack_from("<I", pbuf, OFF_DW_NUM_TIMES_KILLED)[0]
        snap.max_slowmo = struct.unpack_from("<f", pbuf, OFF_M_FSLOWMO_MAX)[0]
        h_wep = struct.unpack_from("<I", pbuf, OFF_M_HCURWEAPON)[0]
        snap.cur_weapon_handle = h_wep
        if h_wep:
            snap.cur_weapon_name = fw.read_hrecord_name(self.backend, h_wep)
        ammo_ptr = struct.unpack_from("<I", pbuf, OFF_M_PAMMO)[0]
        if fw.valid_ptr(ammo_ptr):
            abuf = self.backend.read_bytes(ammo_ptr, PM_AMMO_COUNT * 4)
            if abuf and len(abuf) == PM_AMMO_COUNT * 4:
                snap.ammo = struct.unpack(f"<{PM_AMMO_COUNT}i", abuf)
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
        self.begin_global = 0
        self.end_global = 0


class PmAchievementTracker:
    """Stateful tracker for F.E.A.R.: Perseus Mandate (21120)."""

    def __init__(self, state_path: Path | None = None) -> None:
        self.state_path = state_path or default_pm_state_path()
        self.state: dict[str, Any] = self._load_state()
        self._last_world: str = ""
        self._last_player_ptr: int = 0
        self._prev_times_killed: int | None = None
        self._prev_player_state: int | None = None
        self._weapon_attributor = fw.WeaponKillAttributor(PM_AMMO_INDEX_TO_WEAPON)
        counters = self.state.get("bridge_counters")
        if not isinstance(counters, dict):
            counters = {}
        self._bridge_pid: int | None = counters.get("pid")
        weapons = counters.get("weapon_kills")
        self._bridge_weapon_seen: dict[str, int] = dict(weapons) if isinstance(weapons, dict) else {}
        self._bridge_critters_seen: int = int(counters.get("critter_kills") or 0)
        self._bridge_hooked_weapons = False
        self._bridge_document_pid: Any = None
        self.active_game_pid: int | None = None

    def _default_state(self) -> dict[str, Any]:
        return {
            "version": 2,
            "unlocked": {},
            "profile_difficulty": None,
            "profile_completed_seen": False,
            "run_started": False,
            "run_min_difficulty": None,
            "run_deaths": 0,
            "run_levels_cleared_clean": [],
            "run_missed_enemy": False,
            "save_last_world": "",
            "collected_intel": [],
            "weapon_kills": {},
            "arms_master_weapons": [],
            "critter_kills": 0,
            "bonus_completed": [],
            "bonus_completed_extreme": [],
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
        self._last_player_ptr = 0
        self._prev_times_killed = None
        self._prev_player_state = None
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
        self.state["run_deaths"] = 0
        self.state["run_levels_cleared_clean"] = []
        self.state["run_missed_enemy"] = False

    def _evaluate_weapon_unlocks(self, out: list[tuple[str, str]]) -> None:
        wkills = self.state.get("weapon_kills") or {}
        arms_set = set(self.state.get("arms_master_weapons") or [])
        for slug, wkey, target, label in PM_WEAPON_KILL_TARGETS:
            cnt = int(wkills.get(wkey) or 0)
            if cnt >= target:
                self._mark_unlocked(out, slug, f"{cnt}/{target} kills with {label}")
        if len(arms_set) >= len(PM_ARMS_MASTER_WEAPONS):
            self._mark_unlocked(
                out,
                "arms-master",
                f"Kills with all {len(arms_set)}/{len(PM_ARMS_MASTER_WEAPONS)} campaign weapons",
            )

    def _evaluate_completion(self, out: list[tuple[str, str]], source: str) -> None:
        self._mark_unlocked(out, "an-end-to-fear", f"Completed Perseus Mandate ({source})")
        diff = self.state.get("run_min_difficulty")
        if diff is None:
            diff = self.state.get("profile_difficulty")
        if diff == 3:
            self._mark_unlocked(out, "nothing-to-fear", f"Completed Perseus Mandate on Extreme ({source})")
        if self.state.get("run_started") and int(self.state.get("run_deaths") or 0) == 0:
            self._mark_unlocked(out, "mastered-your-fear", f"Completed Perseus Mandate without dying ({source})")
        cleared = set(self.state.get("run_levels_cleared_clean") or [])
        if (
            self.state.get("run_started")
            and not bool(self.state.get("run_missed_enemy"))
            and len(cleared) >= 1
        ):
            self._mark_unlocked(
                out,
                "more-assault-than-recon",
                f"Completed Perseus Mandate with every enemy killed ({len(cleared)} levels clean, {source})",
            )

    def process_bridge_state(self, bridge_data: dict[str, Any]) -> list[tuple[str, str]]:
        """Process live JSON state emitted by fearxp2_winmm_bridge.dll."""
        out: list[tuple[str, str]] = []
        if not isinstance(bridge_data, dict):
            return out
        dirty = False

        before_counters = (self._bridge_pid, dict(self._bridge_weapon_seen), self._bridge_critters_seen)
        pid = bridge_data.get("pid")
        if isinstance(pid, int) and pid != self._bridge_pid:
            self._bridge_pid = pid
            self._bridge_weapon_seen = {}
            self._bridge_critters_seen = 0

        diff = bridge_data.get("difficulty")
        if isinstance(diff, int) and 0 <= diff <= 3:
            if self.state.get("profile_difficulty") != diff:
                self.state["profile_difficulty"] = diff
                dirty = True
            if self.state.get("run_started"):
                cur_min = self.state.get("run_min_difficulty")
                if cur_min is None or diff < cur_min:
                    self.state["run_min_difficulty"] = diff
                    dirty = True

        world = normalize_pm_world(bridge_data.get("world"))
        if world:
            prev_w = self._last_world
            if world == "w01_introduction" and prev_w != "w01_introduction":
                self._start_new_run()
                dirty = True
            elif prev_w and (prev_w, world) in PM_TRANSITIONS:
                self._mark_unlocked(out, PM_TRANSITIONS[(prev_w, world)], f"Bridge transition {prev_w} -> {world}")
                dirty = True
            if world != prev_w:
                self._last_world = world

        if bridge_data.get("nightcrawler_elite_killed"):
            self._mark_unlocked(out, "first-encounter", "Defeated first Nightcrawler Elite (live bridge)")
            dirty = True

        if bridge_data.get("tried_save_chen"):
            self._mark_unlocked(out, "a-friend-in-need", "Tried to save Chen in Buried (live bridge)")
            dirty = True

        if bridge_data.get("nightcrawler_commander_killed"):
            self._mark_unlocked(out, "cutting-off-the-head", "Defeated Nightcrawler Commander (live bridge)")
            dirty = True

        if bridge_data.get("credits_completed"):
            self._mark_unlocked(out, "you-must-be-on-the-team", "Viewed entire Perseus Mandate credits (live bridge)")
            dirty = True

        # Critters (incremental per bridge PID)
        raw_critters = int(bridge_data.get("critter_kills") or 0)
        if raw_critters > self._bridge_critters_seen:
            delta = raw_critters - self._bridge_critters_seen
            self._bridge_critters_seen = raw_critters
            self.state["critter_kills"] = int(self.state.get("critter_kills") or 0) + delta
            dirty = True
        if int(self.state.get("critter_kills") or 0) >= 10:
            self._mark_unlocked(
                out,
                "while-youre-down-there",
                f"Killed {self.state['critter_kills']}/10 critters (live bridge)",
            )

        # Bonus Missions (Instant Action)
        b_done = set(self.state.get("bonus_completed") or [])
        for raw_m in bridge_data.get("bonus_completed") or []:
            nm = normalize_pm_world(str(raw_m))
            if nm in PM_BONUS_MISSIONS and nm not in b_done:
                b_done.add(nm)
                dirty = True
        self.state["bonus_completed"] = sorted(b_done)
        if len(b_done) >= 1:
            self._mark_unlocked(out, "action-initiate", f"Completed Bonus Mission ({', '.join(sorted(b_done))})")
        if PM_BONUS_MISSIONS.issubset(b_done):
            self._mark_unlocked(out, "instant-gratification", "Completed all 3 Bonus Missions (Clinic, Arena, Sprint)")

        b_ext = set(self.state.get("bonus_completed_extreme") or [])
        for raw_m in bridge_data.get("bonus_completed_extreme") or []:
            nm = normalize_pm_world(str(raw_m))
            if nm in PM_BONUS_MISSIONS and nm not in b_ext:
                b_ext.add(nm)
                dirty = True
        self.state["bonus_completed_extreme"] = sorted(b_ext)
        if len(b_ext) >= 1:
            self._mark_unlocked(out, "action-veteran", f"Completed Bonus Mission on Extreme ({', '.join(sorted(b_ext))})")
        if PM_BONUS_MISSIONS.issubset(b_ext):
            self._mark_unlocked(out, "glutton-for-punishment", "Completed all 3 Bonus Missions on Extreme difficulty")

        # Exact weapon kills from CDestructible::HandleDestruction
        raw_wkills = bridge_data.get("weapon_kills")
        if isinstance(raw_wkills, dict):
            wkills = self.state.setdefault("weapon_kills", {})
            arms_set = set(self.state.get("arms_master_weapons") or [])
            for ammo_name, cnt_raw in raw_wkills.items():
                cnt = int(cnt_raw or 0)
                prev_seen = int(self._bridge_weapon_seen.get(ammo_name) or 0)
                if cnt > prev_seen:
                    delta = cnt - prev_seen
                    self._bridge_weapon_seen[ammo_name] = cnt
                    wkey = normalize_ammo_to_weapon(str(ammo_name))
                    if wkey:
                        wkills[wkey] = int(wkills.get(wkey) or 0) + delta
                        if wkey in PM_ARMS_MASTER_WEAPONS:
                            arms_set.add(wkey)
                        dirty = True
            self.state["arms_master_weapons"] = sorted(arms_set)
            self._evaluate_weapon_unlocks(out)

        # Level-exit remaining hostile AI counts (More Assault Than Recon)
        exits = bridge_data.get("level_exit_remaining_hostiles")
        if isinstance(exits, dict):
            cleared = set(self.state.get("run_levels_cleared_clean") or [])
            for raw_w, rem_raw in exits.items():
                nw = normalize_pm_world(str(raw_w))
                if nw not in PM_CAMPAIGN_WORLDS:
                    continue
                rem = int(rem_raw or 0)
                if rem == 0:
                    if nw not in cleared:
                        cleared.add(nw)
                        dirty = True
                else:
                    if not self.state.get("run_missed_enemy"):
                        self.state["run_missed_enemy"] = True
                        dirty = True
            self.state["run_levels_cleared_clean"] = sorted(cleared)

        # RAM boosters via bridge
        max_hp = int(bridge_data.get("ram_max_health") or 0)
        max_sm = float(bridge_data.get("ram_max_slowmo") or 0.0)
        if 150 <= max_hp <= 250 and 13.0 <= max_sm <= 20.0:
            self._mark_unlocked(out, "you-like-the-juice", f"Bridge max HP {max_hp} & SlowMo {max_sm:.2f}s")
            dirty = True

        after_counters = (self._bridge_pid, dict(self._bridge_weapon_seen), self._bridge_critters_seen)
        if after_counters != before_counters:
            self.state["bridge_counters"] = {
                "pid": self._bridge_pid,
                "weapon_kills": dict(self._bridge_weapon_seen),
                "critter_kills": self._bridge_critters_seen,
            }
            dirty = True

        if dirty or out:
            self.save_state()
        return out

    def process_profile_event(
        self,
        difficulty: int | None,
        has_completed: bool | None,
        *,
        is_initial_scan: bool = False,
    ) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        dirty = False

        if difficulty is not None and 0 <= difficulty <= 3:
            if self.state.get("profile_difficulty") != difficulty:
                self.state["profile_difficulty"] = difficulty
                dirty = True
            if self.state.get("run_started"):
                cur_min = self.state.get("run_min_difficulty")
                if cur_min is None or difficulty < cur_min:
                    self.state["run_min_difficulty"] = difficulty
                    dirty = True

        if has_completed is not None:
            prev_seen = bool(self.state.get("profile_completed_seen"))
            if is_initial_scan:
                if has_completed != prev_seen:
                    self.state["profile_completed_seen"] = has_completed
                    dirty = True
            elif has_completed and not prev_seen:
                self.state["profile_completed_seen"] = True
                self._evaluate_completion(out, "Profile HasCompletedCampaign=true")
                dirty = True
            elif not has_completed and prev_seen:
                self.state["profile_completed_seen"] = False
                dirty = True

        if dirty or out:
            self.save_state()
        return out

    def process_ram_snapshot(self, snap: PmRamSnapshot) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        if snap.loading:
            return out

        world = normalize_pm_world(snap.world)
        dirty = False

        if world:
            prev_w = self._last_world
            if world == "w01_introduction" and prev_w != "w01_introduction":
                self._start_new_run()
                dirty = True
            elif prev_w and (prev_w, world) in PM_TRANSITIONS:
                slug = PM_TRANSITIONS[(prev_w, world)]
                self._mark_unlocked(out, slug, f"RAM transition {prev_w} -> {world}")
                dirty = True
            if world != prev_w:
                self._last_world = world

        if snap.player_ptr != 0:
            if snap.player_ptr != self._last_player_ptr:
                self._last_player_ptr = snap.player_ptr
                self._prev_times_killed = snap.times_killed
                self._prev_player_state = snap.player_state
            else:
                died = False
                if self._prev_times_killed is not None and snap.times_killed > self._prev_times_killed:
                    died = True
                elif self._prev_player_state == 1 and snap.player_state in (2, 3):
                    died = True
                if died:
                    self.state["run_deaths"] = int(self.state.get("run_deaths") or 0) + 1
                    dirty = True
                self._prev_times_killed = snap.times_killed
                self._prev_player_state = snap.player_state

            if math.isfinite(snap.max_hp) and math.isfinite(snap.max_slowmo):
                if 100.0 <= snap.max_hp <= 250.0 and 10.0 <= snap.max_slowmo <= 20.0:
                    if snap.max_hp >= 150.0 and snap.max_slowmo >= 13.0:
                        self._mark_unlocked(out, "you-like-the-juice", f"RAM max HP {snap.max_hp:.0f} & SlowMo {snap.max_slowmo:.2f}s")
                        dirty = True

            attributed = self._weapon_attributor.process_sample(
                player_ptr=snap.player_ptr,
                cur_weapon_handle=snap.cur_weapon_handle,
                cur_weapon_name=snap.cur_weapon_name,
                ammo=snap.ammo,
                shots_fired=snap.shots_fired,
                enemy_kills=snap.enemy_kills,
            )
            bridge_counts_weapons = self._bridge_hooked_weapons and (
                self.active_game_pid is None or self.active_game_pid == self._bridge_document_pid
            )
            if attributed and not bridge_counts_weapons:
                wkills = self.state.setdefault("weapon_kills", {})
                arms_set = set(self.state.get("arms_master_weapons") or [])
                for wkey, dk in attributed:
                    wkills[wkey] = int(wkills.get(wkey) or 0) + dk
                    if wkey in PM_ARMS_MASTER_WEAPONS:
                        arms_set.add(wkey)
                self.state["arms_master_weapons"] = sorted(arms_set)
                dirty = True
                self._evaluate_weapon_unlocks(out)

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

        found_intel = parsed_sav.get("collected_intel") or []
        if found_intel:
            known = set(self.state.get("collected_intel") or [])
            before_cnt = len(known)
            known.update(found_intel)
            if len(known) != before_cnt:
                self.state["collected_intel"] = sorted(known)
                dirty = True
            if len(known) >= len(PM_INTEL_ITEMS):
                self._mark_unlocked(out, "detective", f"Collected all {len(known)}/{len(PM_INTEL_ITEMS)} phones & laptops")
                dirty = True

        max_hp = parsed_sav.get("max_health")
        max_slowmo = parsed_sav.get("max_slowmo")
        if max_hp is not None and max_slowmo is not None:
            if max_hp >= 150 and max_slowmo >= 13.0:
                self._mark_unlocked(out, "you-like-the-juice", f"Save max HP {max_hp} & SlowMo {max_slowmo:.2f}s")
                dirty = True

        world = normalize_pm_world(parsed_sav.get("world") or parsed_sav.get("mission"))
        if is_reload_sav and world and not is_initial_scan:
            prev_w = self.state.get("save_last_world", "")
            if world == "w01_introduction" and prev_w != "w01_introduction":
                self._start_new_run()
                dirty = True
            elif prev_w and (prev_w, world) in PM_TRANSITIONS:
                slug = PM_TRANSITIONS[(prev_w, world)]
                self._mark_unlocked(out, slug, f"Save transition {prev_w} -> {world}")
                dirty = True
            if world != prev_w:
                self.state["save_last_world"] = world
                dirty = True

        if dirty or out:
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


class FearPerseusMandateAdapter(GameAdapter):
    appid = APPID
    title = GAME_TITLE
    short_name = "fear_pm"
    process_names = PROCESS_NAMES
    default_test_slug = "arrival-at-the-scene"
    catalog = _build_catalog()
    detection_status = "full"

    def __init__(
        self,
        state_path: Path | None = None,
        bridge_state_path: Path | None = None,
        game_dirs: list[Path] | None = None,
    ) -> None:
        self.tracker = PmAchievementTracker(state_path=state_path)
        self.bridge_state_path = bridge_state_path or default_pm_bridge_state_path()
        self._game_dirs = game_dirs
        self._live_cache_key: tuple[Any, ...] | None = None
        self._bridge_status: dict[str, str] = {}

    def poll_bridge_state(self) -> list[tuple[str, str]]:
        data = load_pm_bridge_state(self.bridge_state_path)
        if not data:
            return []
        hooks = data.get("hooks")
        self.tracker._bridge_hooked_weapons = isinstance(hooks, dict) and hooks.get("handle_destruction") is True
        self.tracker._bridge_document_pid = data.get("pid")
        return self.tracker.process_bridge_state(data)

    def _ensure_bridges(self) -> None:
        try:
            dirs = self._game_dirs if self._game_dirs is not None else fearxp2_bridge.discover_game_dirs()
            running = fearxp2_bridge._fearxp2_running() if dirs else False
            for game in dirs:
                status = fearxp2_bridge.install_bridge(game, running=running)
                if self._bridge_status.get(str(game)) != status:
                    fearxp2_bridge.LOG.info("F.E.A.R. PM winmm bridge %s: %s", game, status)
                    self._bridge_status[str(game)] = status
        except Exception as exc:
            fearxp2_bridge.LOG.warning("F.E.A.R. PM bridge discovery skipped: %s", exc)

    def poll_live(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        self._ensure_bridges()
        path = self.bridge_state_path
        try:
            st = path.stat()
            key = (str(path), st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
            if key != self._live_cache_key:
                doc = fearxp2_bridge.read_live_state_doc(path)
                if doc is not None:
                    hooks = doc.get("hooks")
                    self.tracker._bridge_hooked_weapons = (
                        isinstance(hooks, dict) and hooks.get("handle_destruction") is True
                    )
                    self.tracker._bridge_document_pid = doc.get("pid")
                    out.extend(self.tracker.process_bridge_state(doc))
                    self._live_cache_key = key
        except OSError:
            pass
        return out

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        dirs = default_pm_roots(extra_dirs)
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
            profiles_dir = root / "Profiles"
            if profiles_dir.is_dir():
                for p in sorted(profiles_dir.glob("Profile*.gdb")):
                    key = str(p).lower()
                    if p.is_file() and key not in seen:
                        seen.add(key)
                        files.append(p)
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
        if len(data) >= 4 and data[:4] == b"GADB":
            gdb = fw.parse_gdb_bytes(data)
            if gdb is None:
                return None
            return {
                "kind": "gdb",
                "difficulty": fw.extract_profile_difficulty(gdb),
                "has_completed": extract_has_completed_campaign(gdb),
            }
        if len(data) >= 8 and data[:8] == fw._SAV_HEADER:
            sav = fw.parse_fear_sav(data)
            if sav is not None:
                sav["kind"] = "sav"
                sav["collected_intel"] = scan_pm_intel(data)
            return sav
        text = data.decode("latin1", errors="ignore")
        if "[FEARXP2]" in text and ("Reload_World" in text or "Continue" in text):
            ini = parse_pm_save_ini(text)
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
            return self.tracker.process_profile_event(
                parsed.get("difficulty"),
                parsed.get("has_completed"),
                is_initial_scan=is_initial_scan,
            )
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
            return f"Profile difficulty={parsed.get('difficulty')} completed={parsed.get('has_completed')}"
        if kind == "save_ini":
            return f"Save1001.ini Reload_World={parsed.get('reload_world_norm') or parsed.get('Reload_World')}"
        return f"world={parsed.get('world') or parsed.get('mission')} max_hp={parsed.get('max_health')} max_slowmo={parsed.get('max_slowmo')}"
