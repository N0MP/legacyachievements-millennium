"""Dragon Age II (Steam AppID 1238040), read-only Profile.dap adapter.

BioWare IDs are the zero-based ID column of achievements.gda, not Xbox/PS3 IDs.
Profile layout follows the public BioWare GFF4 documentation and DAOLib/xoreos.
The supplied DA2 executable is wrapped, so its exact write timing is unverified.
"""
from __future__ import annotations

import hashlib
import os
import re
import struct
import sys
import time
from pathlib import Path
from typing import Any

try:
    from .base import GameAdapter
except ImportError:
    class GameAdapter:  # standalone use
        def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
            return [Path(os.path.expandvars(str(p))) for p in (extra_dirs or [])]


APPID = 1238040
MAX_PROFILE_SIZE = 16 * 1024 * 1024
NULL = 0xFFFFFFFF
LIST, STRUCT, REF = 0x8000, 0x4000, 0x2000

CATALOG: dict[str, dict[str, Any]] = {'stone-cold': {'title': 'Stone Cold',
                'points': 5,
                'category': 'Story',
                'hidden': True,
                'achievement_id': 0,
                'internal_name': 'ACH_KILL_ROCK',
                'verified': True},
 'king-of-the-hill': {'title': 'King of the Hill',
                      'points': 10,
                      'category': 'Story',
                      'hidden': True,
                      'achievement_id': 1,
                      'internal_name': 'ACH_KILL_ARISHOK',
                      'verified': True},
 'conqueror': {'title': 'Conqueror',
               'points': 15,
               'category': 'Story',
               'hidden': True,
               'achievement_id': 2,
               'internal_name': 'ACH_KILL_MEREDITH',
               'verified': True},
 'talented': {'title': 'Talented',
              'points': 5,
              'category': 'Combat',
              'hidden': False,
              'achievement_id': 3,
              'internal_name': 'ACH_KILL_UPGRADE',
              'verified': True},
 'tag-team': {'title': 'Tag Team',
              'points': 5,
              'category': 'Combat',
              'hidden': False,
              'achievement_id': 4,
              'internal_name': 'ACH_KILL_COMBO',
              'verified': True},
 'that-thing-has-legs': {'title': 'That Thing Has Legs',
                         'points': 25,
                         'category': 'Combat',
                         'hidden': False,
                         'achievement_id': 5,
                         'internal_name': 'ACH_KILL_STRIDER',
                         'verified': True},
 'dragon-slayer': {'title': 'Dragon Slayer',
                   'points': 25,
                   'category': 'Combat',
                   'hidden': False,
                   'achievement_id': 6,
                   'internal_name': 'ACH_KILL_DRAGON',
                   'verified': True},
 'exorcist': {'title': 'Exorcist',
              'points': 25,
              'category': 'Combat',
              'hidden': False,
              'achievement_id': 7,
              'internal_name': 'ACH_KILL_WTF',
              'verified': True},
 'demon-slayer': {'title': 'Demon Slayer',
                  'points': 25,
                  'category': 'Combat',
                  'hidden': False,
                  'achievement_id': 8,
                  'internal_name': 'ACH_KILL_HYBRIS',
                  'verified': True},
 'weapon-master': {'title': 'Weapon Master',
                   'points': 25,
                   'category': 'Combat',
                   'hidden': False,
                   'achievement_id': 9,
                   'internal_name': 'ACH_KILL_STYLE',
                   'verified': True},
 'unstoppable': {'title': 'Unstoppable',
                 'points': 50,
                 'category': 'Combat',
                 'hidden': False,
                 'achievement_id': 10,
                 'internal_name': 'ACH_KILL_KNOCKOUT',
                 'verified': True},
 'craftsman': {'title': 'Craftsman',
               'points': 5,
               'category': 'Crafting',
               'hidden': False,
               'achievement_id': 11,
               'internal_name': 'ACH_COMP_CRAFT',
               'verified': True},
 'financier': {'title': 'Financier',
               'points': 10,
               'category': 'Story',
               'hidden': False,
               'achievement_id': 12,
               'internal_name': 'ACH_COMP_FUNDING',
               'verified': True},
 'dedicated': {'title': 'Dedicated',
               'points': 15,
               'category': 'Combat',
               'hidden': False,
               'achievement_id': 13,
               'internal_name': 'ACH_COMP_LEVEL_1',
               'verified': True},
 'a-friend-in-need': {'title': 'A Friend in Need',
                      'points': 5,
                      'category': 'Companions',
                      'hidden': False,
                      'achievement_id': 14,
                      'internal_name': 'ACH_COMP_ARMOR',
                      'verified': True},
 'enchanter': {'title': 'Enchanter',
               'points': 5,
               'category': 'Crafting',
               'hidden': False,
               'achievement_id': 15,
               'internal_name': 'ACH_COMP_ENCHANT',
               'verified': True},
 'master-craftsman': {'title': 'Master Craftsman',
                      'points': 25,
                      'category': 'Crafting',
                      'hidden': False,
                      'achievement_id': 16,
                      'internal_name': 'ACH_COMP_CRAFT_ALL',
                      'verified': True},
 'mogul': {'title': 'Mogul',
           'points': 25,
           'category': 'Crafting',
           'hidden': False,
           'achievement_id': 17,
           'internal_name': 'ACH_COMP_GOLD',
           'verified': True},
 'crowning-glory': {'title': 'Crowning Glory',
                    'points': 25,
                    'category': 'Story',
                    'hidden': False,
                    'achievement_id': 18,
                    'internal_name': 'ACH_COMP_RULER',
                    'verified': True},
 'specialized': {'title': 'Specialized',
                 'points': 25,
                 'category': 'Combat',
                 'hidden': False,
                 'achievement_id': 19,
                 'internal_name': 'ACH_COMP_SPEC',
                 'verified': True},
 'i-got-your-back': {'title': 'I Got Your Back',
                     'points': 25,
                     'category': 'Companions',
                     'hidden': False,
                     'achievement_id': 20,
                     'internal_name': 'ACH_COMP_ARMOR_ALL',
                     'verified': True},
 'legendary': {'title': 'Legendary',
               'points': 50,
               'category': 'Combat',
               'hidden': False,
               'achievement_id': 21,
               'internal_name': 'ACH_COMP_LEVEL_2',
               'verified': True},
 'immigrant': {'title': 'Immigrant',
               'points': 5,
               'category': 'Story',
               'hidden': False,
               'achievement_id': 22,
               'internal_name': 'ACH_EXP_GALLOWS',
               'verified': True},
 'delver-of-the-deep': {'title': 'Delver of the Deep',
                        'points': 10,
                        'category': 'Story',
                        'hidden': False,
                        'achievement_id': 23,
                        'internal_name': 'ACH_EXP_DEEP_ROADS',
                        'verified': True},
 'birthright': {'title': 'Birthright',
                'points': 15,
                'category': 'Story',
                'hidden': False,
                'achievement_id': 24,
                'internal_name': 'ACH_EXP_MANSION',
                'verified': True},
 'darkness-falls': {'title': 'Darkness Falls',
                    'points': 5,
                    'category': 'Exploration',
                    'hidden': False,
                    'achievement_id': 25,
                    'internal_name': 'ACH_EXP_NIGHT',
                    'verified': True},
 'explorer': {'title': 'Explorer',
              'points': 5,
              'category': 'Exploration',
              'hidden': False,
              'achievement_id': 26,
              'internal_name': 'ACH_EXP_WILDERNESS',
              'verified': True},
 'spelunker': {'title': 'Spelunker',
               'points': 25,
               'category': 'Exploration',
               'hidden': False,
               'achievement_id': 27,
               'internal_name': 'ACH_EXP_CAVERNS',
               'verified': True},
 'mass-exodus': {'title': 'Mass Exodus',
                 'points': 25,
                 'category': 'Exploration',
                 'hidden': False,
                 'achievement_id': 28,
                 'internal_name': 'ACH_EXP_EXODUS',
                 'verified': True},
 'knowledgeable': {'title': 'Knowledgeable',
                   'points': 25,
                   'category': 'Exploration',
                   'hidden': False,
                   'achievement_id': 29,
                   'internal_name': 'ACH_EXP_CODEX',
                   'verified': True},
 'treasure-hunter': {'title': 'Treasure Hunter',
                     'points': 25,
                     'category': 'Exploration',
                     'hidden': False,
                     'achievement_id': 30,
                     'internal_name': 'ACH_EXP_CONTAINERS',
                     'verified': True},
 'supplier': {'title': 'Supplier',
              'points': 25,
              'category': 'Crafting',
              'hidden': False,
              'achievement_id': 31,
              'internal_name': 'ACH_EXP_CRAFT_NODES',
              'verified': True},
 'archeologist': {'title': 'Archeologist',
                  'points': 50,
                  'category': 'Exploration',
                  'hidden': False,
                  'achievement_id': 32,
                  'internal_name': 'ACH_EXP_CODEX_PLOT',
                  'verified': True},
 'tale-within-a-tale': {'title': 'Tale Within a Tale',
                        'points': 5,
                        'category': 'Story',
                        'hidden': False,
                        'achievement_id': 33,
                        'internal_name': 'ACH_SOC_NARRATIVE',
                        'verified': True},
 'full-house': {'title': 'Full House',
                'points': 10,
                'category': 'Companions',
                'hidden': False,
                'achievement_id': 34,
                'internal_name': 'ACH_SOC_RECRUIT',
                'verified': True},
 'friends-in-high-places': {'title': 'Friends in High Places',
                            'points': 15,
                            'category': 'Story',
                            'hidden': False,
                            'achievement_id': 35,
                            'internal_name': 'ACH_SOC_BIGWIGS',
                            'verified': True},
 'gift-giver': {'title': 'Gift Giver',
                'points': 5,
                'category': 'Companions',
                'hidden': False,
                'achievement_id': 36,
                'internal_name': 'ACH_SOC_GIFT',
                'verified': True},
 'flirtatious': {'title': 'Flirtatious',
                 'points': 5,
                 'category': 'Companions',
                 'hidden': False,
                 'achievement_id': 37,
                 'internal_name': 'ACH_SOC_ROMANCE_1',
                 'verified': True},
 'friend': {'title': 'Friend',
            'points': 25,
            'category': 'Companions',
            'hidden': False,
            'achievement_id': 38,
            'internal_name': 'ACH_SOC_FRIEND',
            'verified': True},
 'rival': {'title': 'Rival',
           'points': 25,
           'category': 'Companions',
           'hidden': False,
           'achievement_id': 39,
           'internal_name': 'ACH_SOC_RIVAL',
           'verified': True},
 'romantic': {'title': 'Romantic',
              'points': 25,
              'category': 'Companions',
              'hidden': False,
              'achievement_id': 40,
              'internal_name': 'ACH_SOC_LOVER',
              'verified': True},
 'chantry-historian': {'title': 'Chantry Historian',
                       'points': 25,
                       'category': 'Exploration',
                       'hidden': False,
                       'achievement_id': 41,
                       'internal_name': 'ACH_SOC_INVESTIGATE',
                       'verified': True},
 'a-worthy-rival': {'title': 'A Worthy Rival',
                    'points': 25,
                    'category': 'Companions',
                    'hidden': False,
                    'achievement_id': 42,
                    'internal_name': 'ACH_SOC_RESPECT',
                    'verified': True},
 'great-minds-think-alike': {'title': 'Great Minds Think Alike',
                             'points': 50,
                             'category': 'Companions',
                             'hidden': False,
                             'achievement_id': 43,
                             'internal_name': 'ACH_SOC_APPROVAL_MAX',
                             'verified': True},
 'champion-of-kirkwall': {'title': 'Champion of Kirkwall',
                          'points': 20,
                          'category': 'Story',
                          'hidden': False,
                          'achievement_id': 44,
                          'internal_name': 'ACH_OTH_CHAMPION',
                          'verified': True},
 'mercenary': {'title': 'Mercenary',
               'points': 10,
               'category': 'Story',
               'hidden': False,
               'achievement_id': 45,
               'internal_name': 'ACH_OTH_MERCENARY',
               'verified': True},
 'nefarious': {'title': 'Nefarious',
               'points': 10,
               'category': 'Story',
               'hidden': False,
               'achievement_id': 46,
               'internal_name': 'ACH_OTH_SMUGGLER',
               'verified': True},
 'arcane-defender': {'title': 'Arcane Defender',
                     'points': 25,
                     'category': 'Story',
                     'hidden': True,
                     'achievement_id': 47,
                     'internal_name': 'ACH_OTH_MAGES',
                     'verified': True},
 'mage-hunter': {'title': 'Mage Hunter',
                 'points': 25,
                 'category': 'Story',
                 'hidden': True,
                 'achievement_id': 48,
                 'internal_name': 'ACH_OTH_TEMPLARS',
                 'verified': True},
 'epic': {'title': 'Epic',
          'points': 50,
          'category': 'Story',
          'hidden': False,
          'achievement_id': 49,
          'internal_name': 'ACH_OTH_COMPLETE',
          'verified': True}}

ACHIEVEMENT_ID_TO_SLUG = {
    meta["achievement_id"]: slug
    for slug, meta in CATALOG.items()
    if meta["verified"] and meta["achievement_id"] is not None
}
# DA2 PC Profile.dap is PSAV V2.1. Its PROF struct has no ACHV list.
# LocalAchievementData (26005) and 26012 are 16-byte bitsets (128 bits).
# 26014 is 128 bytes; 26015, 26017 and 26018 are 200-byte arrays.
BYTE_LIST_LABELS = {26005, 26012, 26014, 26015, 26017, 26018}
BITSET_LABELS = (26005, 26012, 26014, 26015, 26017, 26018)
PROF_WANTED = {26004, 26005, 26006, 26012, 26014, 26015, 26017, 26018}


def _bitset_ids(blob: bytes) -> list[int]:
    """Achievement IDs whose bit is set, least-significant bit first."""
    found = []
    for i, byte in enumerate(blob):
        if not byte:
            continue
        for bit in range(8):
            if byte & (1 << bit):
                found.append(i * 8 + bit)
    return found


def _byte_ids(blob: bytes) -> list[int]:
    """Achievement IDs whose byte slot is nonzero."""
    return [i for i, byte in enumerate(blob) if byte]


AWARD_NAME_TO_SLUG = {
    meta["internal_name"].upper(): slug
    for slug, meta in CATALOG.items()
    if meta.get("internal_name")
}


def parse_local_achievement_blob(blob: bytes) -> list[str]:
    """Read exact award records NAME;group;count@ starting at byte 0x80."""
    if len(blob) <= 0x80:
        return []
    data = bytes(blob[0x80:]).split(b"\x00", 1)[0]
    out: list[str] = []
    pos = 0
    pattern = re.compile(rb"([\x21-\x3a\x3c-\x3f\x41-\x7e]+);([\x21-\x3a\x3c-\x3f\x41-\x7e]+);([0-9]+)@")
    while pos < len(data):
        m = pattern.match(data, pos)
        if not m:
            break
        if any(c != 48 for c in m.group(3)):
            out.append(m.group(1).decode("ascii"))
        pos = m.end()
    return out


class _Reader:
    def __init__(self, data: bytes):
        self.b = data
        if len(data) < 28 or data[:4] != b"GFF ":
            raise ValueError("Not a GFF4 file")
        if data[4:8] not in (b"V4.0", b"V4.1"):
            raise ValueError("Unsupported GFF4 version")
        if data[8:12] != b"PC  " or data[12:16] != b"PSAV" or data[16:20] not in (b"V1.0", b"V2.1"):
            raise ValueError("Not a PC PSAV profile")
        self.version = data[4:8].decode("ascii")
        self.type_version = data[16:20].decode("ascii")
        count = self.u32(20)
        self.shared: list[str] | None = None
        if self.version == "V4.1":
            # xoreos: V4.1 inserts the shared-string fields before the data offset.
            sc, so, self.d = self.unpack("<III", 24)
            start = 36
            if sc or so != NULL:
                if sc > 100000:
                    raise ValueError("Too many shared strings")
                self.shared = []
                p = so
                for _ in range(sc):
                    self.check(p, 1)
                    end = data.find(b"\x00", p)
                    if end < 0:
                        raise ValueError("Unterminated shared string")
                    self.shared.append(data[p:end].decode("utf-8"))
                    p = end + 1
        else:
            self.d = self.u32(24)
            start = 28
        if not 1 <= count <= 1024:
            raise ValueError("Invalid struct count")
        self.check(start, count * 16)
        if self.d < start + count * 16 or self.d >= len(data):
            raise ValueError("Invalid data offset")
        self.structs = []
        for i in range(count):
            p = start + i * 16
            fc, fo, size = self.unpack("<III", p + 4)
            if fc > 4096 or fo + fc * 12 > self.d or fo < start + count * 16 and fc:
                raise ValueError("Invalid field table")
            fields = {}
            for j in range(fc):
                label, typ, flags, off = self.unpack("<IHHI", fo + j * 12)
                if label in fields:
                    raise ValueError("Duplicate field label")
                fields[label] = (typ, flags, off)
            self.structs.append((data[p:p + 4], size, fields))
        self.budget = 100000

    def check(self, p: int, n: int) -> None:
        if p < 0 or n < 0 or p + n > len(self.b):
            raise ValueError("Truncated GFF4 data")

    def unpack(self, fmt: str, p: int):
        self.check(p, struct.calcsize(fmt))
        return struct.unpack_from(fmt, self.b, p)

    def u32(self, p: int) -> int:
        return self.unpack("<I", p)[0]

    def rel(self, off: int, n: int = 0) -> int:
        p = self.d + off
        self.check(p, n)
        return p

    def struct(self, idx: int, p: int, wanted: set[int], tag: bytes | None = None) -> dict:
        self.budget -= 1
        if self.budget < 0 or not 0 <= idx < len(self.structs):
            raise ValueError("Invalid struct index or excessive data")
        actual, size, fields = self.structs[idx]
        if tag is not None and actual != tag:
            raise ValueError("Unexpected profile struct")
        if p < self.d:
            raise ValueError("Struct outside data block")
        self.check(p, size)
        out = {}
        for label in wanted:
            if label not in fields:
                continue
            typ, flags, off = fields[label]
            if off == NULL:
                out[label] = None
                continue
            if off >= size:
                raise ValueError("Field outside struct")
            out[label] = self.value(label, typ, flags, p + off, p + size)
        return out

    def value(self, label: int, typ: int, flags: int, p: int, limit: int):
        if flags & ~(LIST | STRUCT | REF):
            raise ValueError("Unsupported field flags")
        if flags & LIST:
            if p + 4 > limit:
                raise ValueError("List field outside struct")
            off = self.u32(p)
            if off == NULL:
                return b"" if label == 26005 else []
            q = self.rel(off, 4)
            n = self.u32(q)
            q += 4
            if label in BYTE_LIST_LABELS:
                if typ not in (0, 1) or flags & (STRUCT | REF):
                    raise ValueError("Invalid local achievement data type")
                if n > 100000:
                    raise ValueError("Achievement byte list too large")
                self.check(q, n)
                return self.b[q:q + n]
            if label not in (26003, 26006) or not flags & STRUCT:
                raise ValueError("Invalid profile list type")
            if typ >= len(self.structs) or n > 10000:
                raise ValueError("Invalid profile list")
            tag, size, _ = self.structs[typ]
            elem_size = 4 if flags & REF else size
            if elem_size <= 0:
                raise ValueError("Empty list element")
            self.check(q, n * elem_size)
            result = []
            for i in range(n):
                ep = q + i * elem_size
                if flags & REF:
                    eo = self.u32(ep)
                    if eo == NULL:
                        raise ValueError("Null profile list element")
                    ep = self.rel(eo)
                if label == 26003:
                    result.append(self.struct(typ, ep, PROF_WANTED, b"PROF"))
                else:
                    result.append(self.struct(typ, ep, {26007, 26008, 26009, 26010, 26011}, b"ACHV"))
            return result

        if flags & STRUCT:
            raise ValueError("Unexpected nested struct")
        if flags & REF and typ != 14:
            if p + 4 > limit:
                raise ValueError("Reference outside struct")
            off = self.u32(p)
            if off == NULL:
                return None
            p = self.rel(off)
            limit = len(self.b)
        if typ == 14:
            if p + 4 > limit:
                raise ValueError("String field outside struct")
            off = self.u32(p)
            if off == NULL:
                return ""
            if self.shared is not None:
                if off >= len(self.shared):
                    raise ValueError("Invalid shared string index")
                return self.shared[off]
            q = self.rel(off, 4)
            n = self.u32(q)
            self.check(q + 4, n * 2)
            return self.b[q + 4:q + 4 + n * 2].decode("utf-16-le").rstrip("\x00")
        formats = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<Q", 7: "<q"}
        if typ not in formats:
            raise ValueError("Unexpected profile field type")
        fmt = formats[typ]
        if p + struct.calcsize(fmt) > limit:
            raise ValueError("Scalar outside struct")
        return self.unpack(fmt, p)[0]


def _integer(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    if type(value) is not int:
        raise ValueError("Expected integer")
    return value


def _text(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("Expected string")
    return value


def _account_unlocks(account: dict) -> set[str]:
    found = set()
    for a in account["achievements"]:
        if a["unlocked"]:
            slug = ACHIEVEMENT_ID_TO_SLUG.get(a["id"])
            if slug:
                found.add(slug)
    for name in account["blob_unlocked"]:
        slug = AWARD_NAME_TO_SLUG.get(name.upper())
        if slug:
            found.add(slug)
    for aid in account.get("bitset_ids") or []:
        slug = ACHIEVEMENT_ID_TO_SLUG.get(aid)
        if slug:
            found.add(slug)
    return found


def _documents_from_registry() -> list[Path]:
    if sys.platform != "win32":
        return []
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "Personal")
        if value:
            return [Path(os.path.expandvars(str(value)))]
    except (ImportError, OSError):
        pass
    return []


class DragonAge2Adapter(GameAdapter):
    appid = APPID
    title = "Dragon Age II"
    short_name = "DA2"
    process_names = ("DragonAge2.exe", "dragonage2.exe", "Dragonage2.exe")
    default_test_slug = "tale-within-a-tale"
    catalog = CATALOG
    detection_status = "profile_dap_gff4"

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        home = Path(os.environ.get("USERPROFILE") or str(Path.home()))
        documents = [home / "Documents", *_documents_from_registry(), home / "OneDrive" / "Documents"]
        for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            value = os.environ.get(env)
            if value:
                documents.append(Path(value) / "Documents")
        candidates = [d / "BioWare" / "Dragon Age 2" / "Settings" for d in documents]
        candidates.extend(super().save_dirs(extra_dirs))
        out: list[Path] = []
        seen: set[str] = set()
        for p in candidates:
            key = os.path.normcase(os.path.abspath(str(p))).lower()
            if key not in seen and p.is_dir():
                seen.add(key)
                out.append(p)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        files: list[Path] = []
        seen: set[str] = set()
        for d in self.save_dirs(extra_dirs):
            try:
                for entry in sorted(d.iterdir()):
                    if entry.name.lower() == "profile.dap" and entry.is_file():
                        key = os.path.normcase(os.path.abspath(str(entry))).lower()
                        if key not in seen:
                            seen.add(key)
                            files.append(entry)
            except OSError:
                continue
        return files

    def file_snapshot(self, path: Path) -> dict | None:
        """Return only complete, stable profiles; retry on the next poll otherwise."""
        path = Path(path)
        for attempt in range(3):
            try:
                before = path.stat()
                if before.st_size > MAX_PROFILE_SIZE:
                    return None
                with path.open("rb") as f:
                    data = f.read(MAX_PROFILE_SIZE + 1)
                after = path.stat()
                if (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns):
                    if len(data) == after.st_size and self.parse_save(data) is not None:
                        return {
                            "path": str(path), "size": len(data), "mtime": after.st_mtime,
                            "sha256": hashlib.sha256(data).hexdigest(), "data": data,
                        }
            except OSError:
                pass
            if attempt < 2:
                time.sleep(0.02)
        return None

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        if not isinstance(data, (bytes, bytearray)) or not data or len(data) > MAX_PROFILE_SIZE:
            return None
        try:
            reader = _Reader(bytes(data))
            root = reader.struct(0, reader.d, {26000, 26001, 26002, 26003})
            if 26003 not in root:
                raise ValueError("Missing profile list")
            last = _text(root.get(26002))
            accounts = []
            names = set()
            for prof in root.get(26003) or []:
                name = _text(prof.get(26004))
                if name in names:
                    raise ValueError("Duplicate profile account")
                names.add(name)
                blob = prof.get(26005) or b""
                if not isinstance(blob, (bytes, bytearray)):
                    raise ValueError("Invalid local achievement data")
                entries = []
                for ach in prof.get(26006) or []:
                    if ach.get(26007) is None:
                        raise ValueError("Missing achievement ID")
                    aid = _integer(ach[26007])
                    new = bool(_integer(ach.get(26008)))
                    online = bool(_integer(ach.get(26009)))
                    count = _integer(ach.get(26010))
                    date = _text(ach.get(26011)).strip()
                    entries.append({
                        "id": aid, "is_new": new, "online": online, "count": count,
                        "date": date, "unlocked": bool(date) or new,
                    })
                bitsets = {}
                bit_ids = []
                for label in BITSET_LABELS:
                    raw_bits = prof.get(label)
                    if raw_bits is None:
                        continue
                    if not isinstance(raw_bits, (bytes, bytearray)):
                        raise ValueError("Invalid achievement bitset")
                    raw_bits = bytes(raw_bits)
                    bitsets[str(label)] = {
                        "length": len(raw_bits),
                        "set_bits": _bitset_ids(raw_bits),
                        "nonzero_bytes": _byte_ids(raw_bits),
                    }
                # V2.1 stores unlocks as bits. 26005 is LocalAchievementData.
                # A 16-byte array is a bitset; a longer byte array is one slot per ID.
                # V2.1 has no ACHV list. LocalAchievementData (26005) is a 16-byte
                # bitset: bit N, least-significant bit first, is BioWare ID N.
                # The other byte arrays are recorded but are not unlock sources.
                if reader.type_version == "V2.1" and 26006 not in prof:
                    local = bytes(blob)
                    if 0 < len(local) <= 32:
                        bit_ids = _bitset_ids(local)
                account = {
                    "name": name,
                    "blob_unlocked": parse_local_achievement_blob(blob),
                    "achievements": entries,
                    "bitsets": bitsets,
                    "bitset_ids": sorted(set(bit_ids)),
                }
                unlocked = _account_unlocks(account)
                account["unlocked"] = [s for s in CATALOG if s in unlocked]
                accounts.append(account)

            current = next((a for a in accounts if a["name"] == last), None)
            if current is None and accounts:
                current = accounts[0]
            unlocked_ids = sorted({
                a["id"] for a in (current["achievements"] if current else []) if a["unlocked"]
            })
            return {
                "kind": "da2_profile_dap",
                "format": f"GFF4-{reader.version}-PSAV",
                "profile_type_version": reader.type_version,
                "build_number": _integer(root.get(26000)),
                "initial_build_number": _integer(root.get(26001)),
                "last_used_profile": last,
                "current_profile": current["name"] if current else None,
                "accounts": accounts,
                "unlocked_ids": unlocked_ids,
                "unlocked_blob_names": list(current["blob_unlocked"]) if current else [],
                "unlocked": list(current["unlocked"]) if current else [],
            }
        except (ValueError, TypeError, KeyError, IndexError, struct.error, UnicodeError, OverflowError, RecursionError):
            return None

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed:
            return []
        current = parsed.get("current_profile")
        account = next((a for a in parsed.get("accounts", []) if a.get("name") == current), None)
        if account is None:
            return []
        found = _account_unlocks(account)
        result = []
        for slug in CATALOG:
            if slug in found:
                aid = CATALOG[slug]["achievement_id"]
                result.append((slug, f"Profile.dap BioWare achievement id={aid}"))
        return result

    def format_save(self, parsed: dict[str, Any]) -> str:
        return (
            f"DA2 Profile.dap ({parsed.get('format')}, build={parsed.get('build_number')}, "
            f"accounts={len(parsed.get('accounts', []))}, "
            f"unlocked={len(self.evaluate_save_unlocks(parsed))}/{len(CATALOG)})"
        )
