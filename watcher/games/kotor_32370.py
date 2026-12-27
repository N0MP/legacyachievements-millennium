r"""Star Wars: Knights of the Old Republic (Steam AppID 32370) adapter.

Tracking architecture:
  - Retroactive / fallback: pure-Python, read-only parser for KOTOR save folders
    (<Steam>\steamapps\common\swkotor\saves\<slot>\ plus the VirtualStore fallback):
    GLOBALVARS.res + PARTYTABLE.res (GFF V3.2), savenfo.res, pifo.ifo, and
    SAVEGAME.sav (ERF/SAV V1.0) -> inventory.res, availnpc0..8.utc and
    <LASTMODULE>.sav -> module.ifo -> Mod_PlayerList[0] (live player UTC).
  - Live mid-gameplay: strictly read-only swkotor.exe (Steam v1.03) RAM poller
    (OpenProcess PROCESS_VM_READ | PROCESS_QUERY_INFORMATION + ReadProcessMemory).
    Reads the in-memory CSWGlobalVariableTable (server internal + 0x100FC), the
    party table journal / available companions (server internal + 0x1B770), the
    player creature stats (alignment, XP), the current module name and the movie
    player state. The global name table is validated against known catalogue
    names before any live read is trusted; otherwise the adapter falls back to
    save-folder polling only.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path
from typing import Any

from .base import GameAdapter

APPID = 32370

# ---------------------------------------------------------------------------
# GFF V3.2 + ERF/SAV V1.0 reader (read-only)
# ---------------------------------------------------------------------------

RES_TYPES = {
    0: "res", 2014: "ifo", 2025: "uti", 2027: "utc", 2037: "res", 2038: "fac", 2057: "sav", 2061: "sav",
}


class GFFParser:
    def __init__(self, data: bytes):
        if len(data) < 56:
            raise ValueError("GFF too short")
        self.data = data
        if data[4:8] != b"V3.2":
            raise ValueError("Unsupported GFF version")
        (
            self.struct_offset, self.struct_count,
            self.field_offset, self.field_count,
            self.label_offset, self.label_count,
            self.field_data_offset, self.field_data_count,
            self.field_indices_offset, self.field_indices_count,
            self.list_indices_offset, self.list_indices_count,
        ) = struct.unpack_from("<12I", data, 8)

    def _get_label(self, index: int) -> str:
        off = self.label_offset + index * 16
        return self.data[off:off + 16].split(b"\x00", 1)[0].decode("latin-1", errors="replace")

    def _read_struct(self, struct_idx: int) -> dict[str, Any]:
        off = self.struct_offset + struct_idx * 12
        _stype, data_or_offset, field_count = struct.unpack_from("<III", self.data, off)
        result: dict[str, Any] = {}
        if field_count == 0:
            return result
        if field_count == 1:
            field_indices = [data_or_offset]
        else:
            fi_off = self.field_indices_offset + data_or_offset
            field_indices = list(struct.unpack_from(f"<{field_count}I", self.data, fi_off))
        for fi in field_indices:
            label, val = self._read_field(fi)
            result[label] = val
        return result

    def _read_field(self, field_idx: int) -> tuple[str, Any]:
        off = self.field_offset + field_idx * 12
        ftype, label_idx, d = struct.unpack_from("<III", self.data, off)
        label = self._get_label(label_idx)
        fd = self.field_data_offset
        if ftype == 0:
            return label, d & 0xFF
        if ftype == 1:
            return label, struct.unpack("<b", bytes([d & 0xFF]))[0]
        if ftype == 2:
            return label, d & 0xFFFF
        if ftype == 3:
            return label, struct.unpack("<h", struct.pack("<H", d & 0xFFFF))[0]
        if ftype == 4:
            return label, d
        if ftype == 5:
            return label, struct.unpack("<i", struct.pack("<I", d))[0]
        if ftype == 8:
            return label, struct.unpack("<f", struct.pack("<I", d))[0]
        if ftype == 6:
            return label, struct.unpack_from("<Q", self.data, fd + d)[0]
        if ftype == 7:
            return label, struct.unpack_from("<q", self.data, fd + d)[0]
        if ftype == 9:
            return label, struct.unpack_from("<d", self.data, fd + d)[0]
        if ftype == 10:
            slen = struct.unpack_from("<I", self.data, fd + d)[0]
            return label, self.data[fd + d + 4:fd + d + 4 + slen].decode("latin-1", errors="replace")
        if ftype == 11:
            slen = self.data[fd + d]
            return label, self.data[fd + d + 1:fd + d + 1 + slen].decode("latin-1", errors="replace")
        if ftype == 12:
            _total, _strref, count = struct.unpack_from("<IiI", self.data, fd + d)
            pos = fd + d + 12
            subs = []
            for _ in range(count):
                _sid, slen = struct.unpack_from("<II", self.data, pos)
                pos += 8
                subs.append(self.data[pos:pos + slen].decode("latin-1", errors="replace"))
                pos += slen
            return label, subs[0] if subs else ""
        if ftype == 13:
            vlen = struct.unpack_from("<I", self.data, fd + d)[0]
            return label, self.data[fd + d + 4:fd + d + 4 + vlen]
        if ftype == 14:
            return label, self._read_struct(d)
        if ftype == 15:
            li_off = self.list_indices_offset + d
            count = struct.unpack_from("<I", self.data, li_off)[0]
            idxs = struct.unpack_from(f"<{count}I", self.data, li_off + 4) if count else ()
            return label, [self._read_struct(si) for si in idxs]
        if ftype == 16:
            return label, struct.unpack_from("<4f", self.data, fd + d)
        if ftype == 17:
            return label, struct.unpack_from("<3f", self.data, fd + d)
        raise ValueError(f"Unknown GFF field type {ftype}")

    def parse(self) -> dict[str, Any]:
        return self._read_struct(0)


def parse_gff_bytes(data: bytes) -> dict[str, Any]:
    return GFFParser(data).parse()


def parse_erf_bytes(data: bytes) -> dict[str, tuple[int, bytes]]:
    if len(data) < 160:
        raise ValueError("ERF too short")
    if data[4:8] != b"V1.0":
        raise ValueError("Unsupported ERF version")
    (_lc, _ls, entry_count, _ols, off_key_list, off_res_list) = struct.unpack_from("<6I", data, 8)
    entries: dict[str, tuple[int, bytes]] = {}
    for i in range(entry_count):
        k_off = off_key_list + i * 24
        resref = data[k_off:k_off + 16].split(b"\x00", 1)[0].decode("latin-1", errors="replace").lower()
        _res_id, res_type, _ = struct.unpack_from("<IHH", data, k_off + 16)
        r_off = off_res_list + _res_id * 8
        blob_off, blob_size = struct.unpack_from("<II", data, r_off)
        ext = RES_TYPES.get(res_type, str(res_type))
        entries[f"{resref}.{ext}"] = (res_type, data[blob_off:blob_off + blob_size])
    return entries


def parse_globalvars(gff: dict[str, Any]) -> dict[str, Any]:
    booleans: dict[str, bool] = {}
    val_b = gff.get("ValBoolean", b"") or b""
    for idx, entry in enumerate(gff.get("CatBoolean", []) or []):
        byte_i, bit_i = idx // 8, idx % 8
        booleans[entry.get("Name", "")] = bool(val_b[byte_i] & (0x80 >> bit_i)) if byte_i < len(val_b) else False
    numbers: dict[str, int] = {}
    val_n = gff.get("ValNumber", b"") or b""
    for idx, entry in enumerate(gff.get("CatNumber", []) or []):
        raw_n = val_n[idx] if idx < len(val_n) else 0
        numbers[entry.get("Name", "")] = raw_n - 256 if raw_n >= 128 else raw_n
    return {"booleans": booleans, "numbers": numbers}


def _read(path: Path | None) -> bytes | None:
    if path is None:
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


def load_kotor_save_dir(save_dir: Path) -> dict[str, Any]:
    """Load all achievement-relevant state from a KOTOR save folder (read-only)."""
    files = {p.name.lower(): p for p in save_dir.iterdir() if p.is_file()}

    def gff(name: str) -> dict[str, Any]:
        data = _read(files.get(name))
        if data is None:
            return {}
        try:
            return parse_gff_bytes(data)
        except (ValueError, struct.error, IndexError):
            return {}

    nfo = gff("savenfo.res")
    pt = gff("partytable.res")
    gv_raw = gff("globalvars.res")
    gv = parse_globalvars(gv_raw) if gv_raw else {"booleans": {}, "numbers": {}}

    journal: dict[str, int] = {}
    for e in pt.get("JNL_Entries", []) or []:
        pid = e.get("JNL_PlotID")
        if pid:
            journal[str(pid).lower()] = int(e.get("JNL_State", 0))
    avail_npcs = [bool(n.get("PT_NPC_AVAIL", 0)) for n in pt.get("PT_AVAIL_NPCS", []) or []]

    erf: dict[str, tuple[int, bytes]] = {}
    sav = _read(files.get("savegame.sav"))
    if sav is not None:
        try:
            erf = parse_erf_bytes(sav)
        except (ValueError, struct.error, IndexError):
            erf = {}

    inventory_items: list[dict[str, Any]] = []
    if "inventory.res" in erf:
        try:
            inventory_items = parse_gff_bytes(erf["inventory.res"][1]).get("ItemList", []) or []
        except (ValueError, struct.error, IndexError):
            inventory_items = []

    npc_utcs_present = sorted(k for k in erf if k.startswith("availnpc") and k.endswith(".utc"))

    player_utc: dict[str, Any] = {}
    player_source = "none"
    if "pifo.ifo" in files:
        pifo = gff("pifo.ifo")
        if pifo.get("Mod_PlayerList"):
            player_utc = pifo["Mod_PlayerList"][0]
            player_source = "pifo.ifo"
    if not player_utc:
        last_mod = str(nfo.get("LASTMODULE") or "").lower()
        mod_key = f"{last_mod}.sav"
        if mod_key in erf:
            try:
                mod_erf = parse_erf_bytes(erf[mod_key][1])
                if "module.ifo" in mod_erf:
                    mifo = parse_gff_bytes(mod_erf["module.ifo"][1])
                    if mifo.get("Mod_PlayerList"):
                        player_utc = mifo["Mod_PlayerList"][0]
                        player_source = f"SAVEGAME.sav/{mod_key}/module.ifo"
            except (ValueError, struct.error, IndexError):
                pass
    if not player_utc and "pc.utc" in erf:
        try:
            player_utc = parse_gff_bytes(erf["pc.utc"][1])
            player_source = "SAVEGAME.sav/pc.utc"
        except (ValueError, struct.error, IndexError):
            player_utc = {}

    classes = player_utc.get("ClassList", []) or []
    total_level = sum(int(c.get("ClassLevel", 0)) for c in classes)
    known_powers = sorted({int(sp.get("Spell", -1)) for c in classes for sp in (c.get("KnownList0", []) or []) if "Spell" in sp})
    equipped_items = player_utc.get("Equip_ItemList", []) or []

    companion_equipped: list[dict[str, Any]] = []
    for nk in npc_utcs_present:
        try:
            companion_equipped.extend(parse_gff_bytes(erf[nk][1]).get("Equip_ItemList", []) or [])
        except (ValueError, struct.error, IndexError):
            pass

    return {
        "save_dir": str(save_dir),
        "last_module": str(nfo.get("LASTMODULE") or ""),
        "area_name": str(nfo.get("AREANAME") or ""),
        "globals": gv,
        "journal": journal,
        "avail_npcs": avail_npcs,
        "npc_utcs_present": npc_utcs_present,
        "player_source": player_source,
        "player_classes": [int(c.get("Class", -1)) for c in classes],
        "total_level": total_level,
        "good_evil": int(player_utc.get("GoodEvil", 50)),
        "has_player": bool(player_utc),
        "known_powers": known_powers,
        "inventory_items": inventory_items,
        "equipped_items": equipped_items,
        "companion_equipped": companion_equipped,
    }

# ---------------------------------------------------------------------------
# Achievement evaluation (45 achievements, 1,000 points exact)
# ---------------------------------------------------------------------------

MASTER_FORCE_POWERS = {11, 13, 17, 20, 25, 26, 31, 32, 36, 37, 38, 44}
RARE_SABER_RE = re.compile(r"^g_w_(?:lghtsbr|dblsbr0|shortsbr)0[567]$", re.I)
YAVIN_SABER_RE = re.compile(r"^g_w_(?:lghtsbr|dblsbr0|shortsbr)0[67]$", re.I)
SABER_RE = re.compile(r"^g_w_(?:lghtsbr|dblsbr0|shortsbr)", re.I)

ENDGAME_SLUGS = ("fall_of_the_sith_lord", "light_of_the_republic", "the_dark_lord_returns")


def _load_catalog() -> dict[str, dict[str, Any]]:
    p = Path(__file__).resolve().parents[2] / "data" / "32370.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


CATALOG = _load_catalog()


def evaluate_state(save: dict[str, Any]) -> dict[str, bool]:
    gv = save.get("globals") or {}
    B = {str(k).lower(): bool(v) for k, v in (gv.get("booleans") or {}).items()}
    N = {str(k).lower(): int(v) for k, v in (gv.get("numbers") or {}).items()}
    J = {str(k).lower(): int(v) for k, v in (save.get("journal") or {}).items()}
    mod = str(save.get("last_module") or "").lower()
    avail = list(save.get("avail_npcs") or [])
    utcs = set(save.get("npc_utcs_present") or [])
    powers = set(save.get("known_powers") or [])
    classes = list(save.get("player_classes") or [])
    recruited = set(save.get("recruited_npcs") or [])
    good_evil = int(save.get("good_evil", 50))
    has_player = bool(save.get("has_player", True))
    all_items = list(save.get("inventory_items") or []) + list(save.get("equipped_items") or []) + list(save.get("companion_equipped") or [])

    def b(k: str) -> bool:
        return B.get(k.lower(), False)

    def n(k: str) -> int:
        return N.get(k.lower(), 0)

    def j(k: str) -> int:
        return J.get(k.lower(), 0)

    def npc_known(idx: int) -> bool:
        return (len(avail) > idx and bool(avail[idx])) or f"availnpc{idx}.utc" in utcs or idx in recruited

    has_rare_saber = any(
        (SABER_RE.match((it.get("Tag") or "")) and int(it.get("ModelVariation", 0)) in (5, 6, 7))
        or RARE_SABER_RE.match((it.get("Tag") or ""))
        for it in all_items
    )
    has_yavin_crystal = any(
        (it.get("Tag") or "").lower() in ("g_w_sbrcrstl20", "g_w_sbrcrstl21")
        or (SABER_RE.match((it.get("Tag") or "")) and int(it.get("ModelVariation", 0)) in (6, 7))
        or YAVIN_SABER_RE.match((it.get("Tag") or ""))
        for it in all_items
    )
    jedi_class = any(c in (3, 4, 5) for c in classes)

    malak_dead = b("STA_MALAK_DEAD") or j("sta_confront") in (98, 99)
    final_choice = n("G_FinalChoice")

    return {
        "for_the_republic": j("end_attack") >= 99 or n("K_KOTOR_MASTER") >= 10 or (bool(mod) and not mod.startswith("end_")),
        "streetwise": n("K_KOTOR_MASTER") >= 10 or b("k_vis_Dantooine") or j("tar_planetinfo") >= 1 or j("tar_escape") >= 1 or (mod.startswith("tar_") and mod != "tar_m02af"),
        "the_pure_pazaak": j("k_pazaak") >= 99 or any(n(k) >= 1 for k in ("Tar_PazNik", "Tar_PazGel", "Tar_PazLow", "Tar_PazUp", "Tar_PazVulk", "MAN_JOLAN_NUM", "tat_fazzpazzstate", "tat_kashpazstate", "kor_PazUp", "YAV_SUVAM_NUM")) or n("Tar_PazNik") < 0,
        "swoop_champion": n("Tar_SwoopStatus") >= 2 or n("K_KOTOR_MASTER") >= 10,
        "force_sensitive": len(powers) >= 1,
        "escape_from_taris": n("K_KOTOR_MASTER") >= 10 or j("tar_escape") >= 99 or b("k_vis_Dantooine"),
        "padawan": n("DAN_JEDI_PLOT") >= 7 or j("dan_trials") >= 50 or jedi_class,
        "a_jedis_blade": b("DAN_SABER_DONE") or n("DAN_JEDI_PLOT") >= 6 or jedi_class,
        "the_first_star_map": n("K_STAR_MAP") >= 10 or j("dan_ruins") >= 20,
        "sands_of_tatooine": b("K_STAR_MAP_TATOOINE") or j("tat17_starmap") >= 90,
        "the_shadowlands": b("K_STAR_MAP_KASHYYYK") or j("kas22_starmap") >= 70,
        "depths_of_manaan": b("K_STAR_MAP_MANAAN") or j("man26_starmap") >= 40,
        "valley_of_the_dark_lords": b("K_STAR_MAP_KORRIBAN") or j("kor33_findstarmap") >= 40,
        "i_am_revan": n("Lev_MalTalk") >= 3 or j("lev_captured") >= 99 or n("K_KOTOR_MASTER") >= 20,
        "temple_of_the_ancients": n("UNK_AREA") >= 1 or n("K_KOTOR_MASTER") >= 50 or mod in ("unk_m44aa", "unk_m44ab", "unk_m44ac"),
        "legacy_of_the_infinite_empire": n("K_STAR_MAP") >= 50 or (b("K_STAR_MAP_TATOOINE") and b("K_STAR_MAP_KASHYYYK") and b("K_STAR_MAP_MANAAN") and b("K_STAR_MAP_KORRIBAN") and (n("K_STAR_MAP") >= 10 or j("dan_ruins") >= 20)),
        "the_star_forge": n("K_KOTOR_MASTER") >= 60 or mod.startswith("sta_m45"),
        "fall_of_the_sith_lord": malak_dead,
        "light_of_the_republic": j("sta_confront") == 99 or (b("STA_MALAK_DEAD") and final_choice == 2),
        "the_dark_lord_returns": j("sta_confront") == 98 or (b("STA_MALAK_DEAD") and final_choice == 1),
        "champion_of_the_light": has_player and good_evil >= 100,
        "master_of_the_dark": has_player and good_evil <= 0,
        "meatbags_everywhere": npc_known(3) or j("tat17ad_buyinghk47") >= 30,
        "can_i_kill_them_now": n("K_SWG_HK47_FIX") >= 4,
        "juhanis_redemption": b("DAN_JUHANI_JOINED") or n("DAN_JUHANI_STATE") == 2 or npc_known(5),
        "father_and_son": j("kor35_findingdustil") == 30 or n("KOR_DANEL") == 3,
        "death_match": n("Tar_Duel") >= 7 or n("Tar_BenBount") >= 99 or j("tar_bendakbounty") in (66, 99),
        "dune_sea": j("tat17ag_sandbounty") == 130 or (n("tat_SandHistory") >= 1 and not b("tat_TuskenDead")),
        "liberator_of_kashyyyk": j("kas23_mainwookplot") == 150 or (b("kas_HelpedFreyyr") and b("kas_ChuundarDead")),
        "the_sandral_matale_feud": j("dan_romance") in (60, 62, 64, 66, 68) or n("DAN_ROMANCE_PLOT") >= 4,
        "the_genoharadan": n("k_genoharadan") >= 99 or j("genoharadan") in (99, 100),
        "justice_on_manaan": j("man_murder") in (50, 52, 54, 56) or n("MAN_MURDER_PLOT") >= 4 or n("MAN_TRIAL_JUDNUM") >= 3,
        "pazaak_shark": n("MAN_JOLAN_NUM") >= 1,
        "heart_of_the_blade": has_rare_saber,
        "forbidden_attachment": n("K_SWG_BASTILA") >= 12 or (b("K_SWG_CARTHROM") and (n("K_SWG_CARTH") >= 14 or n("CARTH_ROM_END") >= 1)) or (b("T_JUHANIROM") and n("G_JUHANIP_STATE") >= 10),
        "the_path_to_mastery": int(save.get("total_level", 0)) >= 20,
        "yavin_station": has_yavin_crystal,
        "crew_of_the_ebon_hawk": len(utcs) >= 9 or sum(1 for x in avail if x) >= 9 or len(recruited) >= 9,
        "master_of_the_force": bool(powers & MASTER_FORCE_POWERS),
        "taris_champion": n("Tar_Duel") >= 5 or j("tar_duelring") >= 50,
        "terror_of_the_undercity": j("tar_rancor") >= 99 or b("TAR_RANCOREATING") or n("K_KOTOR_MASTER") >= 10,
        "mother_and_daughter": n("K_SWG_HELENA") == 4 or j("k_swg_helenatalk") == 40,
        "plague_of_the_undercity": j("tar_rakghoulserum") == 10 or (n("Tar_RakSerum") == 1 and n("Tar_ZelkaTk") >= 3),
        "brother_and_sister": j("k_missbroth") >= 99 or n("tat_GriffCaptive") >= 3,
        "malaks_apprentice": n("K_KALO_BANDON") >= 40,
    }

# ---------------------------------------------------------------------------
# Read-only live memory poller for swkotor.exe (Steam v1.03, image base 0x400000)
# ---------------------------------------------------------------------------

PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
READ_ONLY_ACCESS = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION  # 0x0410
TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010

PREFERRED_IMAGE_BASE = 0x00400000
VA_APP_MANAGER = 0x007A39FC
VA_EXO_RESMAN = 0x007A39E8

OFF_APP_CLIENT = 0x04
OFF_APP_SERVER = 0x08
OFF_WRAPPER_INTERNAL = 0x04
OFF_SI_SERVER_INFO = 0x10004
OFF_SI_OBJECT_ARRAY = 0x1005C
OFF_SI_GLOBALS = 0x100FC
OFF_SI_PARTY_TABLE = 0x1B770
OFF_SERVERINFO_MODULE_NAME = 0xFC
OFF_CI_MODULE = 0x18
OFF_CI_PLAYER_ID = 0x20
OFF_CI_MOVIE_PLAYER = 0x12C
OFF_MOVIE_STATE = 0x30

GVT_IDENTIFIERS = 0x6EF
GVT_IDENT_SIZE = 0x18
OFF_GVT_BOOLEANS = 0xA668
OFF_GVT_NUMBERS = 0xA6D9
GVT_NUM_BOOLEANS_MAX = 0x71 * 8
GVT_NUM_NUMBERS_MAX = 500

OFF_PT_NPC_OBJECT_IDS = 0x0C
OFF_PT_NPC_AVAILABLE = 0x30
OFF_PT_JOURNAL = 0x11C
JOURNAL_ENTRY_SIZE = 0x3C
OFF_JE_PLOTID = 0x18
OFF_JE_STATE = 0x20

OFF_CREATURE_STATS = 0xA74
OFF_STATS_XP = 0x68
OFF_STATS_GOOD_EVIL = 0x17E
OFF_OBJECT_TYPE = 0x08  # CGameObject object type byte (validated defensively, not required)

REQUIRED_GLOBAL_NAMES = ("g_finalchoice", "k_current_planet", "sta_malak_dead", "k_kotor_master")


def _valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x00010000 <= addr < 0x7FFF0000


class KotorMemoryBackend:
    def read_bytes(self, addr: int, size: int) -> bytes | None:
        raise NotImplementedError

    def module_base(self) -> int:
        return PREFERRED_IMAGE_BASE

    def close(self) -> None:
        pass

    @property
    def attached(self) -> bool:
        return True


class WindowsKotorMemoryBackend(KotorMemoryBackend):
    """Strictly read-only Windows backend (access mask 0x0410)."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)
        self.handle: int | None = None
        self._base = PREFERRED_IMAGE_BASE
        if sys.platform != "win32":
            return
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.ReadProcessMemory.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k32.ReadProcessMemory.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        self._k32 = k32
        h = k32.OpenProcess(READ_ONLY_ACCESS, 0, self.pid)
        self.handle = int(h) if h else None
        base = _find_module_base(self.pid, "swkotor.exe")
        if base:
            self._base = base

    @property
    def attached(self) -> bool:
        return bool(self.handle)

    def module_base(self) -> int:
        return self._base

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        if not self.handle or size <= 0 or not _valid_ptr(addr):
            return None
        buf = ctypes.create_string_buffer(size)
        nread = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(ctypes.c_void_p(self.handle), ctypes.c_void_p(addr), buf, ctypes.c_size_t(size), ctypes.byref(nread))
        if not ok or nread.value != size:
            return None
        return buf.raw

    def close(self) -> None:
        if self.handle and sys.platform == "win32":
            try:
                self._k32.CloseHandle(ctypes.c_void_p(self.handle))
            except Exception:
                pass
            self.handle = None


def _find_swkotor_pid() -> int | None:
    if sys.platform != "win32":
        return None
    k32 = ctypes.windll.kernel32

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
            ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", ctypes.c_uint32), ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32), ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if str(pe.szExeFile).lower() == "swkotor.exe":
                return int(pe.th32ProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return None


def _find_module_base(pid: int, module_name: str) -> int | None:
    if sys.platform != "win32":
        return None
    k32 = ctypes.windll.kernel32

    class MODULEENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("th32ModuleID", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
            ("GlblcntUsage", ctypes.c_uint32), ("ProccntUsage", ctypes.c_uint32), ("modBaseAddr", ctypes.c_void_p),
            ("modBaseSize", ctypes.c_uint32), ("hModule", ctypes.c_void_p), ("szModule", ctypes.c_wchar * 256),
            ("szExePath", ctypes.c_wchar * 260),
        ]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        me = MODULEENTRY32W()
        me.dwSize = ctypes.sizeof(MODULEENTRY32W)
        ok = k32.Module32FirstW(snap, ctypes.byref(me))
        while ok:
            if str(me.szModule).lower() == module_name:
                return int(me.modBaseAddr or 0) or None
            ok = k32.Module32NextW(snap, ctypes.byref(me))
    finally:
        k32.CloseHandle(snap)
    return None


def level_from_xp(xp: int) -> int:
    """KOTOR level L requires 1000 * (L-1) * L / 2 total XP; cap 20."""
    lvl = 1
    while lvl < 20 and xp >= 1000 * lvl * (lvl + 1) // 2:
        lvl += 1
    return lvl


class KotorMemoryPoller:
    """Read-only live snapshot reader with defensive global-table validation."""

    def __init__(self, backend: KotorMemoryBackend | None = None) -> None:
        self._injected = backend is not None
        self._backend = backend
        self._pid: int | None = None
        self.last_validation: str = "not_polled"

    def close(self) -> None:
        if self._backend is not None and not self._injected:
            self._backend.close()
        self._backend = None
        self._pid = None

    def _ensure_backend(self) -> KotorMemoryBackend | None:
        if self._backend is not None:
            if self._backend.attached:
                return self._backend
            if self._injected:
                return None
            self._backend = None
        pid = _find_swkotor_pid()
        if pid is None:
            return None
        be = WindowsKotorMemoryBackend(pid)
        if not be.attached:
            return None
        self._backend = be
        self._pid = pid
        return be

    # -- primitive readers -------------------------------------------------
    @staticmethod
    def _u32(be: KotorMemoryBackend, addr: int) -> int | None:
        d = be.read_bytes(addr, 4)
        return struct.unpack("<I", d)[0] if d else None

    @staticmethod
    def _i32(be: KotorMemoryBackend, addr: int) -> int | None:
        d = be.read_bytes(addr, 4)
        return struct.unpack("<i", d)[0] if d else None

    @staticmethod
    def _i16(be: KotorMemoryBackend, addr: int) -> int | None:
        d = be.read_bytes(addr, 2)
        return struct.unpack("<h", d)[0] if d else None

    @staticmethod
    def _exo_string(be: KotorMemoryBackend, addr: int, max_len: int = 64) -> str:
        ptr = KotorMemoryPoller._u32(be, addr)
        ln = KotorMemoryPoller._u32(be, addr + 4)
        if not _valid_ptr(ptr) or ln is None or ln == 0 or ln > max_len:
            return ""
        d = be.read_bytes(ptr, ln)
        if not d:
            return ""
        return d.split(b"\x00", 1)[0].decode("latin-1", errors="replace")

    @staticmethod
    def _cstr(be: KotorMemoryBackend, addr: int, max_len: int = 32) -> str:
        if not _valid_ptr(addr):
            return ""
        d = be.read_bytes(addr, max_len)
        if not d:
            return ""
        return d.split(b"\x00", 1)[0].decode("latin-1", errors="replace")

    def _roots(self, be: KotorMemoryBackend) -> tuple[int | None, int | None]:
        base = be.module_base()
        delta = base - PREFERRED_IMAGE_BASE
        app = self._u32(be, VA_APP_MANAGER + delta)
        if not _valid_ptr(app):
            return None, None
        client = self._u32(be, app + OFF_APP_CLIENT)
        server = self._u32(be, app + OFF_APP_SERVER)
        ci = self._u32(be, client + OFF_WRAPPER_INTERNAL) if _valid_ptr(client) else None
        si = self._u32(be, server + OFF_WRAPPER_INTERNAL) if _valid_ptr(server) else None
        return (ci if _valid_ptr(ci) else None), (si if _valid_ptr(si) else None)

    def read_global_table(self, be: KotorMemoryBackend, si: int) -> dict[str, Any] | None:
        gvt = si + OFF_SI_GLOBALS
        raw = be.read_bytes(gvt, GVT_IDENTIFIERS * GVT_IDENT_SIZE)
        if not raw:
            return None
        ids: dict[str, tuple[int, int]] = {}
        for i in range(GVT_IDENTIFIERS):
            off = i * GVT_IDENT_SIZE
            name = raw[off:off + 0x16].split(b"\x00", 1)[0].decode("latin-1", errors="replace").strip().lower()
            if not name:
                continue
            t = struct.unpack_from("<H", raw, off + 0x16)[0]
            ids[name] = (t >> 14, t & 0x3FFF)
        # Defensive validation: known catalogue names must exist with the right kind.
        for req in REQUIRED_GLOBAL_NAMES:
            if req not in ids:
                self.last_validation = f"missing_global:{req}"
                return None
        if ids["sta_malak_dead"][0] != 0 or ids["g_finalchoice"][0] != 1:
            self.last_validation = "global_kind_mismatch"
            return None
        bools = be.read_bytes(gvt + OFF_GVT_BOOLEANS, 0x71)
        nums = be.read_bytes(gvt + OFF_GVT_NUMBERS, 500)
        if bools is None or nums is None:
            self.last_validation = "unreadable_values"
            return None
        booleans: dict[str, bool] = {}
        numbers: dict[str, int] = {}
        for name, (kind, idx) in ids.items():
            if kind == 0 and idx < GVT_NUM_BOOLEANS_MAX:
                booleans[name] = bool((bools[idx // 8] >> (7 - idx % 8)) & 1)
            elif kind == 1 and idx < GVT_NUM_NUMBERS_MAX:
                v = nums[idx]
                numbers[name] = v - 256 if v >= 128 else v
        self.last_validation = "ok"
        return {"booleans": booleans, "numbers": numbers, "identifiers": len(ids)}

    def read_module_name(self, be: KotorMemoryBackend, si: int | None) -> str:
        if si is not None:
            info = self._u32(be, si + OFF_SI_SERVER_INFO)
            if _valid_ptr(info):
                name = self._exo_string(be, info + OFF_SERVERINFO_MODULE_NAME, 32)
                if name:
                    return name.lower()
        base = be.module_base()
        delta = base - PREFERRED_IMAGE_BASE
        resman = self._u32(be, VA_EXO_RESMAN + delta)
        if _valid_ptr(resman):
            p = self._u32(be, resman + 0x4C)
            name = self._cstr(be, p, 32) if _valid_ptr(p) else ""
            if name and re.fullmatch(r"[A-Za-z0-9_]{3,16}", name):
                return name.lower()
        return ""

    def read_journal(self, be: KotorMemoryBackend, pt: int) -> dict[str, int] | None:
        jp = self._u32(be, pt + OFF_PT_JOURNAL)
        if not _valid_ptr(jp):
            return None
        arr = self._u32(be, jp)
        num = self._i32(be, jp + 4)
        if num is None or num < 0 or num > 2000:
            return None
        if num == 0:
            return {}
        if not _valid_ptr(arr):
            return None
        raw = be.read_bytes(arr, num * JOURNAL_ENTRY_SIZE)
        if not raw:
            return None
        out: dict[str, int] = {}
        for i in range(num):
            e = i * JOURNAL_ENTRY_SIZE
            pid = self._exo_string(be, arr + e + OFF_JE_PLOTID, 64)
            state = struct.unpack_from("<i", raw, e + OFF_JE_STATE)[0]
            if pid:
                out[pid.lower()] = state
        return out

    def read_available_npcs(self, be: KotorMemoryBackend, pt: int) -> list[bool] | None:
        d = be.read_bytes(pt + OFF_PT_NPC_AVAILABLE, 9 * 4)
        if not d:
            return None
        vals = struct.unpack("<9i", d)
        if any(v not in (0, 1) for v in vals):
            return None
        return [bool(v) for v in vals]

    def _lookup_object(self, be: KotorMemoryBackend, si: int, oid: int) -> int | None:
        arr = self._u32(be, si + OFF_SI_OBJECT_ARRAY)
        if not _valid_ptr(arr):
            return None
        buckets = self._u32(be, arr)
        if not _valid_ptr(buckets):
            return None
        bucket = ((((oid >> 31) & 1) << 12) + (oid & 0xFFF))
        node = self._u32(be, buckets + bucket * 4)
        target = oid & 0x7FFFFFFF
        for _ in range(256):
            if not _valid_ptr(node):
                return None
            nid = self._u32(be, node)
            if nid == target:
                obj = self._u32(be, node + 4)
                return obj if _valid_ptr(obj) else None
            node = self._u32(be, node + 8)
        return None

    def read_player(self, be: KotorMemoryBackend, ci: int | None, si: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if ci is None:
            return out
        client_id = self._u32(be, ci + OFF_CI_PLAYER_ID)
        if client_id is None or client_id == 0x7F000000:
            return out
        server_id = client_id | 0x80000000
        creature = self._lookup_object(be, si, server_id)
        if creature is None:
            return out
        stats = self._u32(be, creature + OFF_CREATURE_STATS)
        if not _valid_ptr(stats):
            return out
        ge = self._i16(be, stats + OFF_STATS_GOOD_EVIL)
        xp = self._i32(be, stats + OFF_STATS_XP)
        # A zeroed stats block (alignment 0 and XP 0) is treated as not-yet-valid.
        if ge is not None and 0 <= ge <= 100 and not (ge == 0 and (xp or 0) == 0):
            out["good_evil"] = ge
        if xp is not None and 0 <= xp < 10_000_000:
            out["xp"] = xp
            out["level"] = level_from_xp(xp)
        return out

    def read_movie_state(self, be: KotorMemoryBackend, ci: int | None) -> int | None:
        if ci is None:
            return None
        mp = self._u32(be, ci + OFF_CI_MOVIE_PLAYER)
        if not _valid_ptr(mp):
            return None
        inner = self._u32(be, mp)
        if not _valid_ptr(inner):
            return None
        return self._i32(be, inner + OFF_MOVIE_STATE)

    def read_snapshot(self) -> dict[str, Any] | None:
        be = self._ensure_backend()
        if be is None:
            self.last_validation = "no_process"
            return None
        try:
            ci, si = self._roots(be)
            if si is None:
                self.last_validation = "no_server"
                return None
            globals_ = self.read_global_table(be, si)
            if globals_ is None:
                return None
            pt = si + OFF_SI_PARTY_TABLE
            snap: dict[str, Any] = {
                "globals": {"booleans": globals_["booleans"], "numbers": globals_["numbers"]},
                "module": self.read_module_name(be, si),
                "journal": self.read_journal(be, pt),
                "avail_npcs": self.read_available_npcs(be, pt),
                "movie_state": self.read_movie_state(be, ci),
            }
            snap.update(self.read_player(be, ci, si))
            return snap
        except Exception:
            self.last_validation = "exception"
            return None

# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------

def _steam_library_roots() -> list[Path]:
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        k = str(p).lower()
        if k not in seen and p.is_dir():
            seen.add(k)
            roots.append(p)

    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Steam",
            Path(r"C:\Steam"),
            Path(r"D:\SteamLibrary"),
            Path(r"E:\SteamLibrary"),
        ]
    else:
        home = Path.home()
        candidates = [home / ".local" / "share" / "Steam", home / ".steam" / "steam", home / ".steam" / "root"]
    for base in candidates:
        _add(base)
        vdf = base / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                txt = vdf.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
                    _add(Path(m.group(1).replace("\\\\", "\\")))
            except OSError:
                pass
    return roots


SAVE_MARKERS = ("savegame.sav", "globalvars.res", "partytable.res")


class KotorAdapter(GameAdapter):
    """Adapter for Star Wars: Knights of the Old Republic (32370)."""

    appid = APPID
    title = "Star Wars: Knights of the Old Republic"
    short_name = "KOTOR"
    process_names = ("swkotor.exe",)
    default_test_slug = "for_the_republic"
    catalog = CATALOG
    detection_status = "verified"

    def __init__(self, memory_backend: KotorMemoryBackend | None = None) -> None:
        self.memory_poller = KotorMemoryPoller(backend=memory_backend)
        self._dir_by_hash: dict[str, Path] = {}
        self._last_save: dict[str, Any] | None = None
        self._last_save_mtime = -1.0
        self._announced: set[str] = set()
        self._live_seen_malak_dead = False

    # -- save discovery ----------------------------------------------------
    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = super().save_dirs(extra_dirs)
        seen = {str(p).lower() for p in out}

        def _add(p: Path) -> None:
            k = str(p).lower()
            if k not in seen:
                seen.add(k)
                out.append(p)

        for lib in _steam_library_roots():
            _add(lib / "steamapps" / "common" / "swkotor" / "saves")
        if sys.platform == "win32":
            local_appdata = os.environ.get("LOCALAPPDATA", "")
            if local_appdata:
                for pf in ("Program Files (x86)", "Program Files"):
                    _add(Path(local_appdata) / "VirtualStore" / pf / "Steam" / "steamapps" / "common" / "swkotor" / "saves")
        else:
            home = Path.home()
            _add(home / ".local" / "share" / "Steam" / "steamapps" / "common" / "swkotor" / "saves")
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        """Return one marker file per save slot folder (SAVEGAME.sav preferred)."""
        found: list[tuple[float, Path]] = []
        seen: set[str] = set()
        for d in self.save_dirs(extra_dirs):
            if not d.is_dir():
                continue
            try:
                slots = [p for p in d.iterdir() if p.is_dir()]
            except OSError:
                continue
            for slot in slots:
                try:
                    names = {p.name.lower(): p for p in slot.iterdir() if p.is_file()}
                except OSError:
                    continue
                marker = None
                for m in SAVE_MARKERS:
                    if m in names:
                        marker = names[m]
                        break
                if marker is None:
                    continue
                k = str(slot).lower()
                if k in seen:
                    continue
                seen.add(k)
                try:
                    mt = max(p.stat().st_mtime for p in names.values())
                except OSError:
                    mt = 0.0
                found.append((mt, marker))
                # Map content hashes of every file in the slot to the slot folder so
                # parse_save (which only receives bytes) can load the whole folder.
                for p in names.values():
                    data = _read(p)
                    if data is not None:
                        self._dir_by_hash[hashlib.sha256(data).hexdigest()] = slot
        found.sort(key=lambda t: t[0], reverse=True)
        return [p for _, p in found]

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        slot = self._dir_by_hash.get(hashlib.sha256(data).hexdigest())
        if slot is None or not slot.is_dir():
            return None
        try:
            parsed = load_kotor_save_dir(slot)
        except (OSError, ValueError, struct.error):
            return None
        if not (parsed["globals"]["booleans"] or parsed["globals"]["numbers"] or parsed["journal"]):
            return None
        try:
            mt = max(p.stat().st_mtime for p in slot.iterdir() if p.is_file())
        except (OSError, ValueError):
            mt = 0.0
        if mt >= self._last_save_mtime:
            self._last_save = parsed
            self._last_save_mtime = mt
        return parsed

    def parse_save_dir(self, slot: Path) -> dict[str, Any] | None:
        try:
            return load_kotor_save_dir(slot)
        except (OSError, ValueError, struct.error):
            return None

    # -- evaluation ----------------------------------------------------------
    def _reason(self, slug: str, source: str) -> str:
        title = (CATALOG.get(slug) or {}).get("title", slug)
        return f"{title} [{source}]"

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        res = evaluate_state(parsed)
        out = []
        for slug, ok in res.items():
            if ok and slug not in self._announced:
                self._announced.add(slug)
                out.append((slug, self._reason(slug, "save")))
        return out

    def build_live_state(self, snap: dict[str, Any]) -> dict[str, Any]:
        base: dict[str, Any] = dict(self._last_save) if self._last_save else {
            "globals": {"booleans": {}, "numbers": {}},
            "journal": {},
            "avail_npcs": [],
            "npc_utcs_present": [],
            "player_classes": [],
            "known_powers": [],
            "inventory_items": [],
            "equipped_items": [],
            "companion_equipped": [],
            "total_level": 0,
            "good_evil": 50,
            "has_player": False,
            "last_module": "",
        }
        live_g = snap.get("globals") or {}
        merged_b = dict((base.get("globals") or {}).get("booleans") or {})
        merged_n = dict((base.get("globals") or {}).get("numbers") or {})
        # Live globals override saved values (case-insensitive key match).
        lower_b = {k.lower(): k for k in merged_b}
        for k, v in (live_g.get("booleans") or {}).items():
            merged_b[lower_b.get(k.lower(), k)] = v
        lower_n = {k.lower(): k for k in merged_n}
        for k, v in (live_g.get("numbers") or {}).items():
            merged_n[lower_n.get(k.lower(), k)] = v
        base["globals"] = {"booleans": merged_b, "numbers": merged_n}
        if snap.get("journal") is not None:
            j = dict(base.get("journal") or {})
            j.update(snap["journal"])
            base["journal"] = j
        if snap.get("avail_npcs") is not None:
            live_av = snap["avail_npcs"]
            saved_av = list(base.get("avail_npcs") or [])
            base["avail_npcs"] = [bool(v) or (i < len(saved_av) and bool(saved_av[i])) for i, v in enumerate(live_av)]
        if snap.get("module"):
            base["last_module"] = snap["module"]
        if "good_evil" in snap:
            base["good_evil"] = int(snap["good_evil"])
            base["has_player"] = True
        if "level" in snap:
            base["total_level"] = max(int(base.get("total_level", 0)), int(snap["level"]))
        return base

    def evaluate_live_snapshot(self, snap: dict[str, Any]) -> list[tuple[str, str]]:
        state = self.build_live_state(snap)
        res = evaluate_state(state)
        module = str(snap.get("module") or "").lower()
        booleans = {k.lower(): v for k, v in ((snap.get("globals") or {}).get("booleans") or {}).items()}
        numbers = {k.lower(): v for k, v in ((snap.get("globals") or {}).get("numbers") or {}).items()}
        malak_dead_live = bool(booleans.get("sta_malak_dead"))
        # Endgame achievements: only trust the live Malak flag on the viewing platform
        # (sta_m45ad) or when the module name could not be read.
        if malak_dead_live and module and module != "sta_m45ad":
            for slug in ENDGAME_SLUGS:
                if slug not in self._announced:
                    res[slug] = False
        out = []
        for slug, ok in res.items():
            if ok and slug not in self._announced:
                self._announced.add(slug)
                src = "live"
                if slug in ENDGAME_SLUGS:
                    src = f"live endgame sta_m45ad G_FinalChoice={numbers.get('g_finalchoice', 0)}"
                out.append((slug, self._reason(slug, src)))
        return out

    def poll_telemetry(self) -> list[tuple[str, str]]:
        try:
            snap = self.memory_poller.read_snapshot()
        except Exception:
            return []
        if snap is None:
            return []
        return self.evaluate_live_snapshot(snap)

    def format_save(self, parsed: dict[str, Any]) -> str:
        gv = parsed.get("globals") or {}
        master = {str(k).lower(): v for k, v in (gv.get("numbers") or {}).items()}.get("k_kotor_master", 0)
        return (
            f"[kotor save] {parsed.get('area_name') or '?'} ({parsed.get('last_module') or '?'}) "
            f"Lv.{parsed.get('total_level', 0)} LS/DS={parsed.get('good_evil', 50)} master={master} "
            f"journal={len(parsed.get('journal') or {})}"
        )
