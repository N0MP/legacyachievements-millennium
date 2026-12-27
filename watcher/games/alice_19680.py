"""Alice: Madness Returns (Steam AppID 19680) adapter.

Read-only tracking of three sources:
- unencrypted PersistentData_PC.PSD profile saves (30 of the 44 base achievements),
- read-only live memory of AliceMadnessReturns.exe (the same 30 achievements, live),
- MadnessPatch's per-profile Achievements.txt (all 44 base achievements, written the
  moment the game issues a trophy unlock).

Persistent save layout reference: DanCarrillo11/UniversalSaveEditor (GPL-3.0-or-later).
Live memory offsets and Achievements.txt format: Wemino/MadnessPatch and its UE3 SDK dump.
The 6 American McGee's Alice DLC achievements and the PlayStation platinum (MadnessPatch
index 0) are intentionally not part of this set.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import re
import struct
import sys
import time
from pathlib import Path

from .base import GameAdapter
from .saints_row_2_9480 import _find_module_base

APPID = 19680
MAX_SAVE_SIZE = 16 * 1024 * 1024
MAX_TEXT_SIZE = 64 * 1024
READ_ONLY_ACCESS = 0x0010 | 0x0400  # PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
PREFERRED_IMAGE_BASE = 0x00400000
PROCESS_NAME = "alicemadnessreturns.exe"

WEAPONS = ("VorpalBlade", "HobbyHorse", "TeapotCannon", "PepperGrinder")
CAPABILITIES = ("DoubleJump", "Float", "Sprint", "Combat", "Shrink", "Lockon", "Aiming",
                "ShowPath", "ShowCat", "Sonar", "ClockBomb", "Hysteria", "Umbrella", "Deflect", "Dodge")
SNOUT_TOTALS = (14, 15, 11, 11, 8, 0)

# Trophy id -> (slug, points). Trophy ids are the game's own "trophy unlock=<id>" ids and
# MadnessPatch's Achievements.txt bit numbers.
TROPHIES = {
    1: ("no-happy-returns", 11),
    2: ("end-of-innocence", 11),
    3: ("hatters-demise", 11),
    4: ("grim-folly", 11),
    5: ("when-worlds-collide", 11),
    6: ("the-harder-they-fall", 11),
    7: ("the-end-of-daze", 11),
    8: ("the-strong-survive", 27),
    9: ("the-imaginative-endure", 56),
    10: ("the-persistent-flourish", 83),
    11: ("the-beginning-of-the-end", 22),
    12: ("madness-prevails", 89),
    13: ("snicker-snack", 11),
    14: ("ground-pork", 11),
    15: ("strange-hobby", 11),
    16: ("death-by-darjeeling", 11),
    17: ("strike-a-deal", 11),
    18: ("more-than-a-mouthful", 22),
    19: ("armed-to-the-teeth", 34),
    20: ("shooting-the-moon", 11),
    21: ("painting-the-town-red", 34),
    22: ("family-memories-fond-and-faded", 11),
    23: ("everything-fit-to-remember", 34),
    24: ("nothing-like-the-smell-of-bacon", 11),
    25: ("seasoned-campaigner", 34),
    26: ("ship-of-fools", 22),
    27: ("just-peachy", 22),
    28: ("grandmaster", 11),
    29: ("thats-using-your-head", 22),
    30: ("dress-ups", 11),
    31: ("weapon-schizo", 11),
    32: ("grind-em-all", 11),
    33: ("neighslayer", 11),
    34: ("tea-party", 11),
    35: ("venting-frustration", 11),
    36: ("level-headed", 56),
    37: ("eyes-on-the-size", 11),
    38: ("brollyant", 22),
    39: ("beware-of-the-lagomorph", 22),
    40: ("cold-arms-cold-heart", 34),
    41: ("pulling-strings", 34),
    42: ("no-quarter-no-mercy", 22),
    43: ("52-pick-up", 22),
    44: ("calm-in-the-face-of-death", 34),
}
SAVE_TROPHIES = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20,
                 21, 22, 23, 24, 25, 34, 38, 39, 42, 43)
POINTS = {slug: pts for slug, pts in TROPHIES.values()}
ALL_SLUGS = [TROPHIES[i][0] for i in range(1, 45)]
SLUG_BY_ID = {i: TROPHIES[i][0] for i in TROPHIES}

# Display names (TrueAchievements / Xbox wording plus MadnessPatch wording variants).
NAMES = {
    1: "No Happy Returns", 2: "End of Innocence", 3: "Hatter's Demise", 4: "Grim Folly",
    5: "When Worlds Collide", 6: "The Harder They Fall", 7: "The End of Daze",
    8: "The Strong Survive", 9: "The Imaginative Endure", 10: "The Persistent Flourish",
    11: "The Beginning of the End", 12: "Madness Prevails", 13: "Snicker-snack!",
    14: "Ground Pork", 15: "Strange Hobby", 16: "Death by Darjeeling", 17: "Strike a Deal",
    18: "More than a Mouthful", 19: "Armed to the Teeth", 20: "Shooting the Moon",
    21: "Painting the Town Red", 22: "Family memories fond and faded",
    23: "Everything fit to remember", 24: "Nothing Like the Smell of Bacon",
    25: "Seasoned Campaigner", 26: "Ship of Fools", 27: "Just peachy", 28: "Grandmaster",
    29: "That's Using Your Head", 30: "Dress-Ups", 31: "Weapon Schizo", 32: "Grind 'em All!",
    33: "Neighslayer", 34: "Tea Party", 35: "Venting frustration", 36: "Level-Headed",
    37: "Eyes on the Size", 38: "Brollyant", 39: "Beware of the Lagomorph",
    40: "Cold Arms, Cold Heart", 41: "Pulling Strings", 42: "No quarter! No mercy!",
    43: "52 Pick-Up", 44: "Calm In the Face of Death",
}
NAME_ALIASES = {41: ("Pulling His Strings",)}
PLATINUM_NAMES = ("Platinum For All Other Trophies",)


def _norm_name(text):
    return re.sub(r"[^a-z0-9]+", "", str(text).lower().replace("\u2019", "'"))


NAME_TO_ID = {}
for _i, _n in NAMES.items():
    NAME_TO_ID[_norm_name(_n)] = _i
    for _alias in NAME_ALIASES.get(_i, ()):
        NAME_TO_ID[_norm_name(_alias)] = _i
for _n in PLATINUM_NAMES:
    NAME_TO_ID[_norm_name(_n)] = 0


def trophy_id_for_name(name):
    """Map an achievement name (either wording) to its trophy id; 0 for the platinum."""
    return NAME_TO_ID.get(_norm_name(name))


# ---------------------------------------------------------------- persistent save

class SaveError(ValueError):
    pass


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, n):
        if n < 0 or self.pos + n > len(self.data):
            raise SaveError("truncated save")
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def num(self, fmt="<i"):
        v = struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]
        if isinstance(v, float) and not math.isfinite(v):
            raise SaveError("non-finite number")
        return v

    def count(self):
        n = self.num()
        if n < 0 or n > 100000 or n > (len(self.data) - self.pos) // 4:
            raise SaveError("invalid count")
        return n

    def string(self):
        n = self.num()
        if n == 0:
            return ""
        if abs(n) > 65536:
            raise SaveError("invalid string length")
        raw = self.take(n if n > 0 else -2 * n)
        end = b"\0" if n > 0 else b"\0\0"
        if not raw.endswith(end):
            raise SaveError("unterminated string")
        return raw[:-len(end)].decode("latin-1" if n > 0 else "utf-16le")

    def strings(self):
        return [self.string() for _ in range(self.count())]


def parse_persistent(data):
    """Parse PersistentData_PC.PSD (revision 49). Raises SaveError on malformed data."""
    if len(data) > MAX_SAVE_SIZE:
        raise SaveError("save too large")
    r = _Reader(data)
    version, magic = r.num(), r.num()
    # The second header word differs between profiles (0xF223 / 0xF1B5); only the revision matters.
    if version != 49:
        raise SaveError("unsupported persistent revision")
    maps = 0
    for _ in range(r.count()):
        r.string()
        for _ in range(r.count()):
            r.string()
            r.take(24)
        maps += 1
    r.num()
    current_map = r.string()
    f, lists = {}, {}

    def fld(k, fmt="<i"):
        f[k] = r.num(fmt)

    def arr(k, n, start=0):
        for i in range(start, start + n):
            fld(f"{k}:{i}")

    for k in ("paint", "challenge_count", "interactive_count", "golden_path_count"):
        fld(k)
    for c in range(1, 7):
        for k in ("gi_chapter", "snout_count", "memory_count"):
            fld(f"{k}:{c}")
    for k in ("overall", "snout_total", "family_total"):
        fld(k)
    lists["gi_memories"] = r.strings()
    fld("achievement41")
    for w in ("VorpalBlade", "TeapotCannon", "HobbyHorse", "PepperGrinder"):
        fld("dlc_unlock:" + w)
        fld("dlc_enable:" + w)
    for k in ("game_complete", "skipped", "hysteria_uses", "ngplus"):
        fld(k)
    arr("dress", 12)
    fld("teeth")
    fld("health")
    for w in WEAPONS:
        fld("weapon:" + w)
    fld("deflect_spin")
    arr("cave", 16)
    arr("big_memory", 5, 1)
    arr("chapter", 6, 1)
    arr("difficulty", 6, 1)
    arr("enemy", 20)
    arr("health_upgrade", 6, 1)
    fld("last_checkpoint")
    for k in ("bink", "ability", "memory", "snout", "secret"):
        lists[k] = r.strings()
    for k in ("barriers", "frozen", "ruin_kills", "card_kills", "achievement43",
              "achievement38", "first_upgrade"):
        fld(k)
    fld("completion", "<f")
    fld("seconds", "<f")
    fld("unknown_global_1", "<B")
    for a in CAPABILITIES:
        fld("cap:" + a, "<B")
    fld("unknown_global_2", "<B")
    arr("section", 70)
    if r.pos != len(data):
        raise SaveError("trailing data")
    return {"type": "persistent", "version": version, "magic": magic,
            "current_map": current_map, "fields": f, "lists": lists, "maps": maps}


def evaluate_progress(parsed):
    """Trophy ids (subset of SAVE_TROPHIES) established by persistent progress."""
    f, l = parsed["fields"], parsed["lists"]
    complete = bool(f["game_complete"] or f["chapter:6"])

    def ch(n):
        return complete or bool(f[f"chapter:{n}"])

    w = [f["weapon:" + x] for x in WEAPONS]
    mem = set(l["memory"])
    family = [mname for mname in mem if mname.rsplit("_", 1)[-1] in ("Lizzie", "Mother", "Father")]
    snouts = set(l["snout"])
    per = [sum(1 for s in snouts if s.startswith(f"CH{i + 1}_SNT_")) for i in range(6)]
    mind = min(f[f"difficulty:{i}"] for i in range(1, 7))
    e = {}
    for i in (1, 2, 3):
        e[i] = ch(1)
    for i, n in ((4, 2), (5, 3), (6, 4), (7, 5), (8, 6)):
        e[i] = ch(n)
    for i, level in ((9, 1), (10, 2), (12, 3)):
        e[i] = complete and mind >= level
    e[11] = bool(f["chapter:1"] and f["difficulty:1"] == 3)
    for i, name in ((13, "VorpalBlade"), (14, "PepperGrinder"), (15, "HobbyHorse"), (16, "TeapotCannon")):
        e[i] = f["weapon:" + name] >= 1 or name in l["ability"]
    e[17] = bool(f["first_upgrade"]) or any(v >= 2 for v in w)
    e[18] = any(v == 4 for v in w)
    e[19] = all(v == 4 for v in w)
    e[20] = f["paint"] >= 4
    e[21] = sum(bool(f[f"cave:{i}"]) for i in range(16)) == 16
    e[22] = len(family) >= 34
    e[23] = sum(bool(f[f"big_memory:{i}"]) for i in range(1, 6)) + len(mem) >= 94
    e[24] = any(SNOUT_TOTALS[i] > 0 and per[i] >= SNOUT_TOTALS[i] for i in range(6))
    e[25] = all(per[i] >= SNOUT_TOTALS[i] for i in range(6))
    e[34] = f["barriers"] >= 10
    e[38] = f["achievement38"] >= 10
    e[39] = f["frozen"] >= 30
    e[42] = f["ruin_kills"] >= 100
    e[43] = f["card_kills"] >= 52
    return sorted(i for i, v in e.items() if v)


def evaluate(parsed):
    return [SLUG_BY_ID[i] for i in evaluate_progress(parsed)]


# ---------------------------------------------------------------- MadnessPatch Achievements.txt

def _decode_text(data):
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16le", errors="replace")
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16be", errors="replace")
    if b"\0" in data[:64]:
        return data.decode("utf-16le", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def _truthy(value):
    v = value.strip().lower()
    return v in ("1", "true", "yes", "unlocked", "done")


def parse_madnesspatch(data):
    """Return the unlocked trophy ids (1..44) recorded by MadnessPatch.

    Primary format: "UnlockFlag=<decimal>" where bit N is trophy N. Index 0 (the
    PlayStation platinum "Platinum For All Other Trophies") is ignored. Name lines
    ("Pulling His Strings" / "Pulling Strings", ...) and "<index>=<name>" lines are
    also accepted. Raises SaveError when nothing recognisable is present.
    """
    if len(data) > MAX_TEXT_SIZE:
        raise SaveError("achievement file too large")
    text = _decode_text(bytes(data))
    found, recognised = set(), False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if "=" in line:
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if key.lower() == "unlockflag":
                if not re.fullmatch(r"[0-9]{1,20}", value):
                    raise SaveError("invalid UnlockFlag")
                bits = int(value, 10)
                if bits >= 1 << 64:
                    raise SaveError("invalid UnlockFlag")
                recognised = True
                found.update(i for i in range(1, 45) if bits & (1 << i))
                continue
            if key.lower() == "totalventduration":
                continue
            kid = int(key) if re.fullmatch(r"[0-9]{1,2}", key) else trophy_id_for_name(key)
            if kid is not None:
                recognised = True
                if 1 <= kid <= 44 and _truthy(value):
                    found.add(kid)
                continue
            vid = trophy_id_for_name(value)
            if vid is not None and re.fullmatch(r"[0-9]{1,2}", key):
                recognised = True
                continue  # an index -> name listing carries no unlock state
            continue
        # Bare lines: "41", "Pulling His Strings", optionally with a trailing state.
        m = re.match(r"^(.*?)(?:\s*[:|,]\s*(unlocked|locked|1|0|true|false))?$", line, re.I)
        label, state = (m.group(1), m.group(2)) if m else (line, None)
        tid = int(label) if re.fullmatch(r"[0-9]{1,2}", label.strip()) else trophy_id_for_name(label)
        if tid is None:
            continue
        recognised = True
        if 1 <= tid <= 44 and (state is None or _truthy(state)):
            found.add(tid)
    if not recognised:
        raise SaveError("not a MadnessPatch achievement file")
    return sorted(found)


# ---------------------------------------------------------------- trigger rules

SAVE_RULES = {
    1: "chapter 1 completed, or game completed", 2: "chapter 1 completed, or game completed",
    3: "chapter 1 completed, or game completed", 4: "chapter 2 completed, or game completed",
    5: "chapter 3 completed, or game completed", 6: "chapter 4 completed, or game completed",
    7: "chapter 5 completed, or game completed", 8: "game completed or chapter 6 completed",
    9: "game completed and every chapter completed on Normal or higher",
    10: "game completed and every chapter completed on Hard or higher",
    11: "chapter 1 completed on Nightmare",
    12: "game completed and every chapter completed on Nightmare",
    13: "Vorpal Blade weapon level >= 1", 14: "Pepper Grinder weapon level >= 1",
    15: "Hobby Horse weapon level >= 1", 16: "Teapot Cannon weapon level >= 1",
    17: "first weapon upgrade done or any weapon level >= 2", 18: "any weapon level == 4",
    19: "all four weapon levels == 4", 20: "rose paint jars >= 4",
    21: "all 16 Radula room flags set", 22: "at least 34 Liddell family memories",
    23: "5 major memories + memory fragments >= 94", 24: "all snouts collected in any chapter",
    25: "all 59 snouts collected", 34: "Ruin barriers destroyed >= 10",
    38: "Bitch Babies killed by deflection >= 10", 39: "enemies killed with Clockwork Bomb >= 30",
    42: "Ruin enemies defeated >= 100", 43: "Card Guards defeated >= 52",
}
LIVE_FIELDS = {
    1: "AAliceGameInfo.ChapterComplete[0]", 2: "AAliceGameInfo.ChapterComplete[0]",
    3: "AAliceGameInfo.ChapterComplete[0]", 4: "AAliceGameInfo.ChapterComplete[1]",
    5: "AAliceGameInfo.ChapterComplete[2]", 6: "AAliceGameInfo.ChapterComplete[3]",
    7: "AAliceGameInfo.ChapterComplete[4]", 8: "AAliceGameInfo.CompleteGameOnAnyDifficult",
    9: "AAlicePlayerController.ChapterCompletedHighestDifficulty[6]",
    10: "AAlicePlayerController.ChapterCompletedHighestDifficulty[6]",
    11: "AAlicePlayerController.ChapterCompletedHighestDifficulty[0]",
    12: "AAlicePlayerController.ChapterCompletedHighestDifficulty[6]",
    13: "AAlicePlayerController.WeaponLevel[0]", 14: "AAlicePlayerController.WeaponLevel[3]",
    15: "AAlicePlayerController.WeaponLevel[1]", 16: "AAlicePlayerController.WeaponLevel[2]",
    17: "AAlicePlayerController.WeaponLevel[4] / iFirstTimeWeaponUpgrade",
    18: "AAlicePlayerController.WeaponLevel[4]", 19: "AAlicePlayerController.WeaponLevel[4]",
    20: "AAliceGameInfo.HealthUpgradePickupCount", 21: "AAlicePlayerController.CaveCompleted[16]",
    22: "AAlicePlayerController.MemoryFragment", 23: "AAlicePlayerController.MemoryCompleted[5] + MemoryFragment",
    24: "AAliceGameInfo.CurrentChapterSnoutNum[6] / ChapterSnoutNum[6]",
    25: "AAliceGameInfo.CurrentChapterSnoutNum[6] / ChapterSnoutNum[6]",
    34: "AAlicePlayerController.DestroyedDoomBarriers", 38: "AAlicePlayerController.AchievementsNew38Npcs",
    39: "AAlicePlayerController.FrozenTotalCountEnemy", 42: "AAlicePlayerController.DefeatTotalRuinNpcs",
    43: "AAlicePlayerController.DefeatTotalCardGuardNpcs",
}


def trigger_rule(slug):
    tid = next(i for i, s in SLUG_BY_ID.items() if s == slug)
    rule = {
        "type": "alice_madness_returns",
        "trophy_id": tid,
        "madnesspatch": {"file": "Achievements.txt", "key": "UnlockFlag", "bit": tid},
        "trophy_command": f"trophy unlock={tid}",
    }
    if tid in SAVE_TROPHIES:
        rule["save"] = {"file": "PersistentData_PC.PSD", "rule": SAVE_RULES[tid]}
        rule["live"] = {"process": "AliceMadnessReturns.exe", "field": LIVE_FIELDS[tid]}
    else:
        rule["save"] = None
        rule["note"] = "Transient challenge; tracked through MadnessPatch's Achievements.txt."
    if tid == 41:
        rule["madnesspatch"]["names"] = ["Pulling Strings", "Pulling His Strings"]
    return rule


# ---------------------------------------------------------------- live memory

BUILDS = {
    0x4DC8887C: {"name": "steam_2011", "gworld": 0x1509864},
    0x4DC89913: {"name": "ea_2011", "gworld": 0x1509864},
    0x4DAC7482: {"name": "current_2022", "gworld": 0x14835BC},
}

WORLD_PERSISTENT_LEVEL = 0x50
LEVEL_ACTORS = 0x3C
WORLDINFO_GAME = 0x470
WORLDINFO_CONTROLLER_LIST = 0x48C
ACTOR_WORLDINFO = 0x134
CONTROLLER_NEXT = 0x238
CONTROLLER_FLAGS = 0x23C  # bIsPlayer : 1
PC_BARRIERS = 0x6E4
PC_FROZEN = 0x6E8
PC_RUIN = 0x6EC
PC_CARDS = 0x6F0
PC_DEFLECT = 0x6FC
PC_WEAPON_LEVEL = 0x93C
PC_FIRST_UPGRADE = 0x94C
PC_CAVE = 0x950
PC_MEMORY_COMPLETED = 0x990
PC_CHAPTER_COMPLETED = 0x9A4
PC_CHAPTER_DIFFICULTY = 0x9BC
PC_MEMORY_FRAGMENT = 0xA5C
GI_CHAPTER_SNOUT_NUM = 0x418
GI_CHAPTER_COMPLETE = 0x448
GI_HEALTH_UPGRADE = 0x474
GI_CURRENT_CHAPTER_SNOUT = 0x488
GI_COMPLETE_GAME = 0x4D0


class MemoryReadError(ValueError):
    pass


def _valid_ptr(addr):
    return isinstance(addr, int) and 0x00010000 <= addr < 0xFFFE0000


class WindowsAliceMemoryBackend:
    """Strictly read-only Windows process access."""

    def __init__(self, pid, exe_name=PROCESS_NAME):
        self.pid = int(pid)
        self.exe_name = exe_name.lower()
        self.handle = None
        self._base = 0
        self.exe_path = None
        if sys.platform != "win32":
            return
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.ReadProcessMemory.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k32.ReadProcessMemory.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.GetExitCodeProcess.restype = ctypes.c_int
        self._k32 = k32
        self.handle = k32.OpenProcess(READ_ONLY_ACCESS, 0, self.pid)
        if self.handle:
            self._base = _find_module_base(self.pid, self.exe_name) or 0

    @property
    def attached(self):
        if not self.handle:
            return False
        code = ctypes.c_uint32()
        return bool(self._k32.GetExitCodeProcess(self.handle, ctypes.byref(code))) and code.value == 259

    def module_base(self):
        if not self._base and self.handle:
            self._base = _find_module_base(self.pid, self.exe_name) or 0
        return self._base

    def read_bytes(self, addr, size):
        if not self.handle or size <= 0 or not _valid_ptr(addr) or addr + size > 0x100000000:
            return None
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(self.handle, addr, buf, size, ctypes.byref(n))
        return buf.raw if ok and n.value == size else None

    def close(self):
        if self.handle and sys.platform == "win32":
            self._k32.CloseHandle(self.handle)
        self.handle = None


class AliceProcessReader:
    def __init__(self, backend):
        self.backend = backend
        self.status = "inactive"
        self.previous = None
        self.snapshot = None
        self.build = None

    def reset(self):
        self.previous = None
        self.snapshot = None

    def _read(self, addr, n):
        if n <= 0 or n > 65536 or not _valid_ptr(addr) or addr + n > 0x100000000:
            raise MemoryReadError("invalid memory range")
        b = self.backend.read_bytes(addr, n)
        if b is None or len(b) != n:
            raise MemoryReadError("unreadable memory")
        return b

    def _u32(self, addr):
        return struct.unpack("<I", self._read(addr, 4))[0]

    def _i32(self, addr):
        return struct.unpack("<i", self._read(addr, 4))[0]

    def _ptr(self, addr):
        p = self._u32(addr)
        if not _valid_ptr(p):
            raise MemoryReadError("null or invalid pointer")
        return p

    def _ints(self, addr, n):
        return list(struct.unpack(f"<{n}i", self._read(addr, 4 * n)))

    def _check_build(self):
        base = self.backend.module_base()
        if not base:
            raise MemoryReadError("module base unavailable")
        dos = self._read(base, 64)
        if dos[:2] != b"MZ":
            raise MemoryReadError("invalid module header")
        pe = struct.unpack_from("<I", dos, 0x3C)[0]
        if not 64 <= pe <= 4096:
            raise MemoryReadError("invalid PE offset")
        hdr = self._read(base + pe, 24)
        if hdr[:4] != b"PE\0\0" or struct.unpack_from("<H", hdr, 4)[0] != 0x14C:
            raise MemoryReadError("unsupported executable format")
        stamp = struct.unpack_from("<I", hdr, 8)[0]
        build = BUILDS.get(stamp)
        if build is None:
            raise MemoryReadError("unsupported build timestamp")
        self.build = build["name"]
        return build, base - PREFERRED_IMAGE_BASE

    def _fstring(self, addr):
        data, count, _max = struct.unpack("<3I", self._read(addr, 12))
        if count == 0:
            return ""
        if count > 512 or not _valid_ptr(data):
            raise MemoryReadError("invalid string")
        raw = self._read(data, count * 2)
        return raw.decode("utf-16le", errors="replace").split("\0", 1)[0]

    def _fstring_array(self, addr, limit=4096):
        data, count, _max = struct.unpack("<3I", self._read(addr, 12))
        if count == 0:
            return []
        if count > limit or not _valid_ptr(data):
            raise MemoryReadError("invalid string array")
        raw = self._read(data, count * 12)
        out = []
        for i in range(count):
            p, length, _m = struct.unpack_from("<Iii", raw, i * 12)
            if length <= 1:
                out.append("")
                continue
            if length > 512 or not _valid_ptr(p):
                raise MemoryReadError("invalid string")
            out.append(self._read(p, length * 2).decode("utf-16le", errors="replace").split("\0", 1)[0])
        return out

    def _objects(self):
        build, delta = self._check_build()
        world = self._ptr(build["gworld"] + delta)
        level = self._ptr(world + WORLD_PERSISTENT_LEVEL)
        actors, count, _ = struct.unpack("<3I", self._read(level + LEVEL_ACTORS, 12))
        if count < 1 or count > 200000 or not _valid_ptr(actors):
            raise MemoryReadError("world not ready")
        worldinfo = self._ptr(actors)
        game = self._ptr(worldinfo + WORLDINFO_GAME)
        controller = self._u32(worldinfo + WORLDINFO_CONTROLLER_LIST)
        seen = set()
        while _valid_ptr(controller) and controller not in seen and len(seen) < 512:
            seen.add(controller)
            flags = self._u32(controller + CONTROLLER_FLAGS)
            if flags & 1 and self._u32(controller + ACTOR_WORLDINFO) == worldinfo:
                return build, world, worldinfo, game, controller
            controller = self._u32(controller + CONTROLLER_NEXT)
        raise MemoryReadError("player controller unavailable")

    def _progress(self, game, pc):
        f, lists = {}, {}
        gi_complete = self._ints(game + GI_CHAPTER_COMPLETE, 6)
        pc_complete = self._ints(pc + PC_CHAPTER_COMPLETED, 6)
        if any(v not in (0, 1) for v in gi_complete + pc_complete):
            raise MemoryReadError("invalid chapter flags")
        for i in range(6):
            f[f"chapter:{i + 1}"] = 1 if (gi_complete[i] or pc_complete[i]) else 0
        complete_any = self._i32(game + GI_COMPLETE_GAME)
        f["game_complete"] = 1 if (complete_any or gi_complete[5]) else 0
        diff = self._ints(pc + PC_CHAPTER_DIFFICULTY, 6)
        if any(v < 0 or v > 3 for v in diff):
            raise MemoryReadError("invalid difficulty")
        for i in range(6):
            f[f"difficulty:{i + 1}"] = diff[i]
        weapons = self._ints(pc + PC_WEAPON_LEVEL, 4)
        if any(v < 0 or v > 4 for v in weapons):
            raise MemoryReadError("invalid weapon level")
        for name, v in zip(WEAPONS, weapons):
            f["weapon:" + name] = v
        f["first_upgrade"] = self._i32(pc + PC_FIRST_UPGRADE)
        f["paint"] = self._i32(game + GI_HEALTH_UPGRADE)
        caves = self._ints(pc + PC_CAVE, 16)
        for i, v in enumerate(caves):
            f[f"cave:{i}"] = v
        big = self._ints(pc + PC_MEMORY_COMPLETED, 5)
        for i, v in enumerate(big):
            f[f"big_memory:{i + 1}"] = v
        lists["memory"] = self._fstring_array(pc + PC_MEMORY_FRAGMENT)
        lists["ability"] = []
        totals = self._ints(game + GI_CHAPTER_SNOUT_NUM, 6)
        current = self._ints(game + GI_CURRENT_CHAPTER_SNOUT, 6)
        snouts = []
        for i in range(6):
            if totals[i] < 0 or totals[i] > 64 or current[i] < 0 or current[i] > 64:
                raise MemoryReadError("invalid snout counters")
            if totals[i] > 0 and current[i] >= totals[i]:
                snouts.extend(f"CH{i + 1}_SNT_{n:02d}" for n in range(SNOUT_TOTALS[i]))
        lists["snout"] = snouts
        f["barriers"] = self._i32(pc + PC_BARRIERS)
        f["achievement38"] = self._i32(pc + PC_DEFLECT)
        f["frozen"] = self._i32(pc + PC_FROZEN)
        f["ruin_kills"] = self._i32(pc + PC_RUIN)
        f["card_kills"] = self._i32(pc + PC_CARDS)
        counters = [f[k] for k in ("barriers", "achievement38", "frozen", "ruin_kills", "card_kills", "paint")]
        if any(v < 0 or v > 10_000_000 for v in counters):
            raise MemoryReadError("invalid counters")
        return {"fields": f, "lists": lists}

    def poll(self):
        try:
            build, world, worldinfo, game, pc = self._objects()
            progress = self._progress(game, pc)
            if self._objects() != (build, world, worldinfo, game, pc) or self._progress(game, pc) != progress:
                raise MemoryReadError("game state changed during read")
            found = set(evaluate_progress(progress))
            stable = found & self.previous if self.previous is not None else set()
            self.previous = found
            self.snapshot = {"build": build["name"], "unlocked": sorted(found)}
            self.status = "live"
            return stable
        except (MemoryReadError, OSError, ValueError, struct.error, TypeError, AttributeError) as exc:
            self.reset()
            self.status = "unsupported" if str(exc).startswith("unsupported") else "waiting"
            return set()


class AliceMemoryPoller:
    def __init__(self, backend=None):
        self._injected = backend is not None
        self.readers = {}
        self.status = "inactive"
        self._last_scan = -10.0
        if backend is not None:
            backends = backend if isinstance(backend, (list, tuple)) else [backend]
            for i, b in enumerate(backends):
                self.readers[i] = AliceProcessReader(b)

    @property
    def snapshots(self):
        return [r.snapshot for r in self.readers.values() if r.snapshot is not None]

    def close(self):
        if not self._injected:
            for r in self.readers.values():
                r.backend.close()
            self.readers.clear()
        else:
            for r in self.readers.values():
                r.reset()
        self.status = "inactive"

    def _scan(self):
        for key, r in list(self.readers.items()):
            if not r.backend.attached:
                r.backend.close()
                del self.readers[key]
        now = time.monotonic()
        if now - self._last_scan < 2.0:
            return
        self._last_scan = now
        if sys.platform != "win32":
            return
        from . import _running_process_ids
        for pid in _running_process_ids(PROCESS_NAME):
            if pid in self.readers:
                continue
            b = WindowsAliceMemoryBackend(pid)
            if b.attached:
                self.readers[pid] = AliceProcessReader(b)
            else:
                b.close()

    def poll(self):
        if not self._injected:
            try:
                self._scan()
            except (OSError, ValueError, AttributeError):
                pass
        found = set()
        for r in self.readers.values():
            found.update(r.poll())
        statuses = {r.status for r in self.readers.values()}
        self.status = next((s for s in ("live", "waiting", "unsupported") if s in statuses), "inactive")
        return found


# ---------------------------------------------------------------- save discovery

def default_state_path():
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser() / "alice_19680_state.json"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "alice_19680_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "alice_19680_state.json"


def _expand(value):
    def repl(match):
        return os.environ.get(match.group(1), match.group(0))
    return os.path.expandvars(re.sub(r"%([^%]+)%", repl, str(value)))


def _documents_dirs():
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    docs = [home / "Documents", home / "My Documents", home / "OneDrive" / "Documents"]
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(key, "").strip():
            docs.append(Path(_expand(os.environ[key].strip())) / "Documents")
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                value, _ = winreg.QueryValueEx(k, "Personal")
                if value:
                    docs.append(Path(_expand(value)))
        except OSError:
            pass
    if sys.platform != "win32":
        for steam in (home / ".steam" / "steam", home / ".local" / "share" / "Steam",
                      home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam"):
            users = steam / "steamapps" / "compatdata" / str(APPID) / "pfx" / "drive_c" / "users"
            for user in ("steamuser", home.name):
                docs.append(users / user / "Documents")
    return docs


def discover_save_dirs():
    out, seen = [], set()
    for d in _documents_dirs():
        p = d / "My Games" / "Alice Madness Returns" / "AliceGame" / "CheckPoint"
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


TRACKED_FILES = ("persistentdata_pc.psd", "achievements.txt")


def _load_catalog():
    p = Path(__file__).resolve().parents[2] / "data" / "19680.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


class AliceAdapter(GameAdapter):
    appid = APPID
    title = "Alice: Madness Returns"
    short_name = "Alice"
    process_names = (PROCESS_NAME,)
    default_test_slug = "no-happy-returns"
    detection_status = "verified"

    def __init__(self, memory_backend=None, state_path=None):
        self._announced = set()
        self.catalog = _load_catalog()
        self.state_path = Path(state_path) if state_path is not None else default_state_path()
        self.progress = {"unlocked": []}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("unlocked"), list):
                saved = {s for s in data["unlocked"] if isinstance(s, str)}
                self.progress["unlocked"] = [s for s in ALL_SLUGS if s in saved]
        except (OSError, ValueError, TypeError):
            pass
        self._stored = json.dumps(self.progress, sort_keys=True)
        self.memory_poller = AliceMemoryPoller(memory_backend)
        self._discovery_cache = None
        self._discovery_time = -100.0
        self._snapshots = {}
        self._extra_dirs = []

    def save_dirs(self, extra_dirs=None):
        if extra_dirs:
            self._extra_dirs = list(extra_dirs)
        out = super().save_dirs([_expand(p) for p in (extra_dirs or [])])
        now = time.monotonic()
        if self._discovery_cache is None or now - self._discovery_time > 5:
            self._discovery_cache = discover_save_dirs()
            self._discovery_time = now
        seen = {str(p).lower() for p in out}
        for p in self._discovery_cache:
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                out.append(p)
        return out

    def list_save_files(self, extra_dirs=None):
        found, seen = [], set()

        def add(p):
            try:
                if p.name.lower() not in TRACKED_FILES or not p.is_file():
                    return
                st = p.stat()
                key = str(p).lower()
                limit = MAX_TEXT_SIZE if p.name.lower() == "achievements.txt" else MAX_SAVE_SIZE
                if st.st_size == 0 or st.st_size > limit or key in seen:
                    return
                seen.add(key)
                found.append((-st.st_mtime, str(p), p))
            except OSError:
                return

        def scan(d, depth):
            try:
                entries = list(d.iterdir())
            except OSError:
                return
            for p in entries:
                try:
                    if p.is_dir():
                        if depth > 0 and not p.is_symlink():
                            scan(p, depth - 1)
                    else:
                        add(p)
                except OSError:
                    continue

        for d in self.save_dirs(extra_dirs):
            try:
                if d.is_file():
                    add(d)
                elif d.is_dir():
                    scan(d, 6)
            except OSError:
                continue
        found.sort(key=lambda x: x[:2])
        return [p for _, _, p in found]

    def file_snapshot(self, path):
        path = Path(path)
        try:
            before = path.stat()
            sig = (before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_ino)
            if before.st_size > MAX_SAVE_SIZE:
                return None
            with path.open("rb") as fh:
                data = fh.read(MAX_SAVE_SIZE + 1)
            after = path.stat()
            if (after.st_size, after.st_mtime_ns, after.st_ctime_ns, after.st_ino) != sig:
                return None
            key = str(path)
            cached = self._snapshots.get(key)
            if cached and cached[1]["data"] == data:
                return cached[1]
            snap = {"path": str(path), "size": len(data), "mtime": after.st_mtime,
                    "sha256": hashlib.sha256(data).hexdigest(), "data": data}
            if len(self._snapshots) >= 256 and key not in self._snapshots:
                self._snapshots.pop(next(iter(self._snapshots)))
            self._snapshots[key] = (sig, snap)
            return snap
        except OSError:
            return None

    def parse_save(self, data):
        try:
            parsed = parse_persistent(data)
        except (ValueError, struct.error, IndexError, TypeError, OverflowError, KeyError):
            return None
        parsed["unlocked"] = evaluate(parsed)
        return parsed

    def parse_save_path(self, path, data):
        name = Path(path).name.lower()
        if name == "achievements.txt":
            try:
                ids = parse_madnesspatch(data)
            except (ValueError, TypeError):
                return None
            return {"type": "madnesspatch", "ids": ids, "unlocked": [SLUG_BY_ID[i] for i in ids]}
        if name != "persistentdata_pc.psd":
            return None
        return self.parse_save(data)

    def _store(self):
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self.progress), encoding="utf-8")
            os.replace(tmp, self.state_path)
            self._stored = json.dumps(self.progress, sort_keys=True)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _unlocks(self, slugs, source):
        selected = set(slugs) | set(self.progress["unlocked"])
        self.progress["unlocked"] = [s for s in ALL_SLUGS if s in selected]
        if json.dumps(self.progress, sort_keys=True) != self._stored:
            self._store()
        out = []
        for slug in ALL_SLUGS:
            if slug in selected and slug not in self._announced:
                self._announced.add(slug)
                title = (self.catalog.get(slug) or {}).get("title", slug)
                out.append((slug, f"{title} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed):
        if not parsed:
            return []
        try:
            found = list(parsed.get("unlocked") or [])
        except (ValueError, KeyError, TypeError, AttributeError):
            return []
        source = "MadnessPatch" if parsed.get("type") == "madnesspatch" else "save"
        return self._unlocks([s for s in found if s in POINTS], source)

    def poll_telemetry(self):
        live_ids = self.memory_poller.poll()
        # Re-read MadnessPatch files every poll so unlocks pop the moment they are written.
        patch = set()
        for p in self.list_save_files(self._extra_dirs):
            if p.name.lower() == "achievements.txt":
                try:
                    patch.update(SLUG_BY_ID[i] for i in parse_madnesspatch(p.read_bytes()))
                except (OSError, ValueError, TypeError):
                    continue
        live = {SLUG_BY_ID[i] for i in live_ids} | patch
        if not live and not self.progress["unlocked"]:
            return []
        return self._unlocks(live, "MadnessPatch" if patch else ("live" if live_ids else "saved progress"))

    def close(self):
        self.memory_poller.close()
        self._snapshots.clear()

    def format_save(self, parsed):
        if parsed.get("type") == "madnesspatch":
            return f"[Alice: MadnessPatch achievements; {len(parsed['unlocked'])} unlocked]"
        return (f"[Alice: persistent save revision {parsed['version']}; "
                f"{len(parsed['unlocked'])} achievements]")


AliceAdapter.catalog = _load_catalog()
