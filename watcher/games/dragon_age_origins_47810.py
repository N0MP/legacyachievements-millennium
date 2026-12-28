"""Read-only Dragon Age: Origins (47810) Profile.dap adapter.

The game persists Profile.dap at login, logout, shutdown and similar events,
not at the instant an achievement unlocks. This adapter tracks persisted profiles only.
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path
from typing import Any

try:
    from .base import GameAdapter
except ImportError:
    class GameAdapter:  # standalone use
        def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
            return [Path(os.path.expandvars(str(p))) for p in (extra_dirs or [])]


NULL = 0xFFFFFFFF
LIST, STRUCT, REF = 0x8000, 0x4000, 0x2000
NUMBERS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "Q", 7: "q"}

# PC Achievements table ID -> slug. These are not Xbox or PlayStation IDs.
PC_GDA_ID_TO_SLUG: dict[int, str] = {
    0: 'last-of-your-line',
    1: 'corrupted',
    2: 'conscripted',
    3: 'harrowed',
    4: 'casteless',
    5: 'kinslayer',
    6: 'last-of-the-wardens',
    19: 'master-of-the-peak',
    20: 'diabolist',
    21: 'rock-and-a-hard-place',
    22: 'stones-lament',
    25: 'the-enduring-vigil',
    26: 'savior-of-kalhirol',
    27: 'blind-vengeance',
    28: 'pride-before-the-fall',
    29: 'amaranthines-last-hope',
    30: 'keeper-of-the-vigil',
    31: 'standard-bearer',
    32: 'hero-of-redcliffe',
    33: 'rabble-rouser',
    34: 'mercenary',
    35: 'awakening',
    36: 'commander-of-the-grey',
    37: 'recruiter',
    38: 'hopelessly-romantic',
    39: 'perfectionist',
    42: 'the-ultimate-sacrifice',
    44: 'a-dark-promise',
    46: 'magic-sympathizer',
    47: 'annulment-invoker',
    48: 'slayer',
    49: 'poacher',
    50: 'sacrilegious',
    51: 'ceremonialist',
    52: 'bhelens-ally',
    53: 'harrowmonts-ally',
    54: 'liberator',
    55: 'pragmatist',
    56: 'traveler',
    57: 'master-of-arms',
    58: 'shadow',
    59: 'archmage',
    61: 'dragonslayer',
    90: 'grey-warden',
    91: 'master-warden',
    92: 'blight-queller',
    93: 'bloodied',
    98: 'defender',
    102: 'heavy-hitter',
    105: 'persuasive',
    106: 'silver-tongued',
    107: 'bully',
    108: 'menacing',
    115: 'tinkerer',
    119: 'first-knight',
    120: 'witch-gone-wild',
    121: 'easy-lover',
    122: 'wine-woman-and-song',
    135: 'pilgrim',
    142: 'educated',
    143: 'veteran',
    144: 'elite',
}
PC_ACHIEVEMENT_NAME_TO_SLUG: dict[str, str] = {
    'ACH_ADVANCE_LAST_OF_YOUR_LINE': 'last-of-your-line',
    'ACH_ADVANCE_CORRUPTED': 'corrupted',
    'ACH_ADVANCE_CONSCRIPTED': 'conscripted',
    'ACH_ADVANCE_HARROWED': 'harrowed',
    'ACH_ADVANCE_CASTELESS': 'casteless',
    'ACH_ADVANCE_KINSLAYER': 'kinslayer',
    'ACH_ADVANCE_LAST_OF_THE_WARDENS': 'last-of-the-wardens',
    'ACH_ADVANCE_STANDARD_BEARER': 'standard-bearer',
    'ACH_ADVANCE_HERO_OF_REDCLIFFE': 'hero-of-redcliffe',
    'ACH_ADVANCE_RABBLE_ROUSER': 'rabble-rouser',
    'ACH_COLLECT_MERCENARY': 'mercenary',
    'ACH_COLLECT_RECRUITER': 'recruiter',
    'ACH_COLLECT_HOPELESSLY_ROMANTIC': 'hopelessly-romantic',
    'ACH_COLLECT_PERFECTIONIST': 'perfectionist',
    'ACH_ABI_EDUCATED': 'educated',
    'ACH_DECISIVE_ULTIMATE_SACRIFICE': 'the-ultimate-sacrifice',
    'ACH_DECISIVE_A_DARK_PROMISE': 'a-dark-promise',
    'ACH_DECISIVE_MAGIC_SYMPATHIZER': 'magic-sympathizer',
    'ACH_DECISIVE_ANNULMENT_INVOKER': 'annulment-invoker',
    'ACH_DECISIVE_SLAYER': 'slayer',
    'ACH_DECISIVE_POACHER': 'poacher',
    'ACH_DECISIVE_SACRILEGIOUS': 'sacrilegious',
    'ACH_DECISIVE_CEREMONIALIST': 'ceremonialist',
    'ACH_DECISIVE_BHELEN_S_ALLY': 'bhelens-ally',
    'ACH_DECISIVE_HARROWMONT_S_ALLY': 'harrowmonts-ally',
    'ACH_DECISIVE_LIBERATOR': 'liberator',
    'ACH_DECISIVE_PRAGMATIST': 'pragmatist',
    'ACH_FEAT_HEAVY_HITTER': 'heavy-hitter',
    'ACH_FEAT_BLOODIED': 'bloodied',
    'ACH_FEAT_TRAVELER': 'traveler',
    'ACH_FEAT_MASTER_OF_ARMS': 'master-of-arms',
    'ACH_FEAT_SHADOW': 'shadow',
    'ACH_FEAT_ARCHMAGE': 'archmage',
    'ACH_FEAT_DRAGONSLAYER': 'dragonslayer',
    'ACH_COLLECT_PILGRIM': 'pilgrim',
    'ACH_FEAT_GREY_WARDEN': 'grey-warden',
    'ACH_FEAT_MASTER_WARDEN': 'master-warden',
    'ACH_FEAT_BLIGHT_QUELLER': 'blight-queller',
    'ACH_FEAT_DEFENDER': 'defender',
    'ACH_STATS_TINKERER': 'tinkerer',
    'ACH_STATS_PERSUASIVE': 'persuasive',
    'ACH_STATS_SILVER_TONGUED': 'silver-tongued',
    'ACH_STATS_BULLY': 'bully',
    'ACH_STATS_MENACING': 'menacing',
    'ACH_FAKE_PARAMOUR_ALISTAIR': 'first-knight',
    'ACH_FAKE_PARAMOUR_MORRIGAN': 'witch-gone-wild',
    'ACH_FAKE_PARAMOUR_ZEVRAN': 'easy-lover',
    'ACH_FAKE_PARAMOUR_LELIANA': 'wine-woman-and-song',
    'ACH_ABI_VETERAN': 'veteran',
    'ACH_ABI_ELITE': 'elite',
    'ACH_GWB_MASTER_OF_THE_KEEP': 'master-of-the-peak',
    'ACH_GWB_DIABOLIST': 'diabolist',
    'ACH_SHL_STONEFRIEND': 'rock-and-a-hard-place',
    'ACH_SHL_IF_STONES_COULD_TALK': 'stones-lament',
    'ACH_PRC_DEFAULT_003': 'the-enduring-vigil',
    'ACH_PRC_DEFAULT_004': 'savior-of-kalhirol',
    'ACH_PRC_DEFAULT_005': 'blind-vengeance',
    'ACH_PRC_DEFAULT_006': 'pride-before-the-fall',
    'ACH_PRC_DEFAULT_007': 'amaranthines-last-hope',
    'ACH_PRC_DEFAULT_008': 'keeper-of-the-vigil',
    'ACH_PRC_DEFAULT_009': 'awakening',
    'ACH_PRC_DEFAULT_010': 'commander-of-the-grey',
}
CATALOG: dict[str, dict[str, Any]] = {
    'last-of-your-line': {'title': 'Last of Your Line', 'points': 5, 'category': 'Story'},
    'corrupted': {'title': 'Corrupted', 'points': 5, 'category': 'Story'},
    'conscripted': {'title': 'Conscripted', 'points': 5, 'category': 'Story'},
    'harrowed': {'title': 'Harrowed', 'points': 5, 'category': 'Story'},
    'casteless': {'title': 'Casteless', 'points': 5, 'category': 'Story'},
    'kinslayer': {'title': 'Kinslayer', 'points': 5, 'category': 'Story'},
    'last-of-the-wardens': {'title': 'Last of the Wardens', 'points': 15, 'category': 'Story'},
    'standard-bearer': {'title': 'Standard-Bearer', 'points': 15, 'category': 'Story'},
    'hero-of-redcliffe': {'title': 'Hero of Redcliffe', 'points': 15, 'category': 'Story'},
    'rabble-rouser': {'title': 'Rabble-Rouser', 'points': 15, 'category': 'Story'},
    'mercenary': {'title': 'Mercenary', 'points': 15, 'category': 'Exploration'},
    'recruiter': {'title': 'Recruiter', 'points': 20, 'category': 'Companions'},
    'hopelessly-romantic': {'title': 'Hopelessly Romantic', 'points': 20, 'category': 'Companions'},
    'perfectionist': {'title': 'Perfectionist', 'points': 35, 'category': 'Story'},
    'educated': {'title': 'Educated', 'points': 15, 'category': 'Progression'},
    'the-ultimate-sacrifice': {'title': 'The Ultimate Sacrifice', 'points': 40, 'category': 'Story'},
    'a-dark-promise': {'title': 'A Dark Promise', 'points': 40, 'category': 'Story'},
    'magic-sympathizer': {'title': 'Magic Sympathizer', 'points': 15, 'category': 'Story'},
    'annulment-invoker': {'title': 'Annulment Invoker', 'points': 15, 'category': 'Story'},
    'slayer': {'title': 'Slayer', 'points': 15, 'category': 'Story'},
    'poacher': {'title': 'Poacher', 'points': 15, 'category': 'Story'},
    'sacrilegious': {'title': 'Sacrilegious', 'points': 15, 'category': 'Story'},
    'ceremonialist': {'title': 'Ceremonialist', 'points': 15, 'category': 'Story'},
    'bhelens-ally': {'title': "Bhelen's Ally", 'points': 15, 'category': 'Story'},
    'harrowmonts-ally': {'title': "Harrowmont's Ally", 'points': 15, 'category': 'Story'},
    'liberator': {'title': 'Liberator', 'points': 15, 'category': 'Story'},
    'pragmatist': {'title': 'Pragmatist', 'points': 15, 'category': 'Story'},
    'heavy-hitter': {'title': 'Heavy Hitter', 'points': 5, 'category': 'Combat'},
    'bloodied': {'title': 'Bloodied', 'points': 5, 'category': 'Combat'},
    'traveler': {'title': 'Traveler', 'points': 25, 'category': 'Exploration'},
    'master-of-arms': {'title': 'Master of Arms', 'points': 20, 'category': 'Progression'},
    'shadow': {'title': 'Shadow', 'points': 20, 'category': 'Progression'},
    'archmage': {'title': 'Archmage', 'points': 20, 'category': 'Progression'},
    'dragonslayer': {'title': 'Dragonslayer', 'points': 25, 'category': 'Combat'},
    'pilgrim': {'title': 'Pilgrim', 'points': 5, 'category': 'Exploration'},
    'grey-warden': {'title': 'Grey Warden', 'points': 15, 'category': 'Combat'},
    'master-warden': {'title': 'Master Warden', 'points': 20, 'category': 'Combat'},
    'blight-queller': {'title': 'Blight-Queller', 'points': 20, 'category': 'Combat'},
    'defender': {'title': 'Defender', 'points': 15, 'category': 'Combat'},
    'tinkerer': {'title': 'Tinkerer', 'points': 5, 'category': 'Crafting'},
    'persuasive': {'title': 'Persuasive', 'points': 5, 'category': 'Dialogue'},
    'silver-tongued': {'title': 'Silver Tongued', 'points': 15, 'category': 'Dialogue'},
    'bully': {'title': 'Bully', 'points': 5, 'category': 'Dialogue'},
    'menacing': {'title': 'Menacing', 'points': 15, 'category': 'Dialogue'},
    'first-knight': {'title': 'First Knight', 'points': 5, 'category': 'Companions'},
    'witch-gone-wild': {'title': 'Witch Gone Wild', 'points': 5, 'category': 'Companions'},
    'easy-lover': {'title': 'Easy Lover', 'points': 5, 'category': 'Companions'},
    'wine-woman-and-song': {'title': 'Wine, Woman, and Song', 'points': 5, 'category': 'Companions'},
    'veteran': {'title': 'Veteran', 'points': 20, 'category': 'Progression'},
    'elite': {'title': 'Elite', 'points': 20, 'category': 'Progression'},
    'master-of-the-peak': {'title': 'Master of the Peak', 'points': 20, 'category': "Warden's Keep"},
    'diabolist': {'title': 'Diabolist', 'points': 20, 'category': "Warden's Keep"},
    'rock-and-a-hard-place': {'title': 'Rock and a Hard Place', 'points': 20, 'category': 'The Stone Prisoner'},
    'stones-lament': {'title': "Stone's Lament", 'points': 20, 'category': 'The Stone Prisoner'},
    'the-enduring-vigil': {'title': 'The Enduring Vigil', 'points': 25, 'category': 'Awakening'},
    'savior-of-kalhirol': {'title': "Savior of Kal'Hirol", 'points': 25, 'category': 'Awakening'},
    'blind-vengeance': {'title': 'Blind Vengeance', 'points': 25, 'category': 'Awakening'},
    'pride-before-the-fall': {'title': 'Pride Before The Fall', 'points': 25, 'category': 'Awakening'},
    'amaranthines-last-hope': {'title': "Amaranthine's Last Hope", 'points': 20, 'category': 'Awakening'},
    'keeper-of-the-vigil': {'title': 'Keeper of the Vigil', 'points': 20, 'category': 'Awakening'},
    'awakening': {'title': 'Awakening', 'points': 35, 'category': 'Awakening'},
    'commander-of-the-grey': {'title': 'Commander of the Grey', 'points': 20, 'category': 'Awakening'},
}


class Gff4Error(ValueError):
    pass


class Gff4File:
    def __init__(self, data: bytes):
        self.data = bytes(data)
        b = self.data
        if len(b) < 28 or b[:4] != b"GFF " or b[4:8] not in (b"V4.0", b"V4.1") or b[8:12] != b"PC  ":
            raise Gff4Error("Not a PC GFF4 file")
        self.file_type = b[12:16]
        self.type_version = b[16:20]
        count = self.u32(20)
        if b[4:8] == b"V4.1":
            shared, _, self.data_offset = self.unpack("<III", 24)
            if shared:
                raise Gff4Error("Unsupported shared string table")
            start = 36
        else:
            self.data_offset = self.u32(24)
            start = 28
        if count == 0 or count > len(b) // 16 or self.data_offset > len(b):
            raise Gff4Error("Invalid GFF4 header")
        if self.data_offset < start + count * 16:
            raise Gff4Error("Invalid GFF4 data offset")
        self.templates = []
        for i in range(count):
            p = start + i * 16
            tag = b[p:p + 4].decode("ascii", errors="replace")
            n, off, size = self.unpack("<III", p + 4)
            fields = {}
            if n:
                if off == NULL or n > len(b) // 12:
                    raise Gff4Error("Invalid GFF4 field table")
                self.check(off, n * 12)
                for j in range(n):
                    label, tf, fo = self.unpack("<III", off + j * 12)
                    if label in fields:
                        raise Gff4Error("Duplicate GFF4 field")
                    fields[label] = (tf & 0xFFFF, tf >> 16, fo)
            self.templates.append((tag, size, fields))

    def check(self, p: int, n: int) -> None:
        if p < 0 or n < 0 or p + n > len(self.data):
            raise Gff4Error("Truncated GFF4 data")

    def unpack(self, fmt: str, p: int):
        self.check(p, struct.calcsize(fmt))
        return struct.unpack_from(fmt, self.data, p)

    def u32(self, p: int) -> int:
        return self.unpack("<I", p)[0]

    def relative(self, rel: int) -> int:
        p = self.data_offset + rel
        if rel == NULL or p > len(self.data):
            raise Gff4Error("Invalid GFF4 offset")
        return p

    def struct(self, t: int, p: int) -> tuple[int, int]:
        if t >= len(self.templates):
            raise Gff4Error("Invalid GFF4 struct")
        self.check(p, self.templates[t][1])
        return t, p

    def get(self, s: tuple[int, int], label: int, kind: str, default: Any = None) -> Any:
        t, p = self.struct(*s)
        _, size, fields = self.templates[t]
        if label not in fields:
            return default
        typ, flags, off = fields[label]
        slot = p + off

        def value_at(width: int) -> int:
            if off + width > size:
                raise Gff4Error("Field exceeds its GFF4 struct")
            self.check(slot, width)
            return slot

        if kind == "string":
            if typ != 14 or flags & (LIST | STRUCT):
                raise Gff4Error("Expected GFF4 string")
            rel = self.u32(value_at(4))
            if rel == NULL:
                return ""
            q = self.relative(rel)
            n = self.u32(q)
            self.check(q + 4, n * 2)
            try:
                return self.data[q + 4:q + 4 + n * 2].decode("utf-16-le").rstrip("\x00")
            except UnicodeDecodeError as exc:
                raise Gff4Error("Invalid GFF4 string") from exc

        if kind == "number":
            if typ not in NUMBERS or flags & (LIST | STRUCT):
                raise Gff4Error("Expected GFF4 integer")
            fmt = "<" + NUMBERS[typ]
            if flags & REF:
                rel = self.u32(value_at(4))
                if rel == NULL:
                    return default
                return self.unpack(fmt, self.relative(rel))[0]
            return self.unpack(fmt, value_at(struct.calcsize(fmt)))[0]

        if kind in ("list", "bytes"):
            if not flags & LIST:
                raise Gff4Error("Expected GFF4 list")
            rel = self.u32(value_at(4))
            if rel == NULL:
                return b"" if kind == "bytes" else []
            q = self.relative(rel)
            n = self.u32(q)
            q += 4
            if kind == "bytes":
                if typ != 0 or flags & (STRUCT | REF):
                    raise Gff4Error("Expected GFF4 byte list")
                self.check(q, n)
                return self.data[q:q + n]
            if typ == 0xFFFF:
                self.check(q, n * 8)
                out = []
                for i in range(n):
                    tf, value = self.unpack("<II", q + i * 8)
                    if not (tf >> 16) & STRUCT:
                        raise Gff4Error("Expected generic struct")
                    out.append(self.struct(tf & 0xFFFF, self.relative(value)))
                return out
            if not flags & STRUCT or typ >= len(self.templates):
                raise Gff4Error("Expected GFF4 struct list")
            width = self.templates[typ][1]
            if flags & REF:
                self.check(q, n * 4)
                return [self.struct(typ, self.relative(self.u32(q + i * 4))) for i in range(n)]
            if width == 0 and n:
                raise Gff4Error("Empty GFF4 struct")
            self.check(q, n * width)
            return [self.struct(typ, q + i * width) for i in range(n)]
        raise Gff4Error("Unknown field request")


def parse_local_achievement_records(blob: bytes) -> dict[str, int]:
    """Read NAME;group;count@ records beginning at byte 0x80."""
    records: dict[str, int] = {}
    if not blob or len(blob) <= 0x80:
        return records
    at = 0x80
    while at < len(blob) and blob[at] != 0:
        end = blob.find(b"@", at)
        if end < 0:
            break
        raw = blob[at:end]
        if 0 in raw:
            break
        parts = raw.split(b";")
        if len(parts) != 3 or not all(parts):
            break
        if any(c <= 0x20 or c >= 0x7F for c in raw):
            break
        if not all(48 <= c <= 57 for c in parts[2]):
            break
        name = parts[0].decode("ascii")
        records[name] = int(parts[2])
        at = end + 1
    return records


def parse_local_achievement_blob(blob: bytes) -> list[str]:
    return [name for name, count in parse_local_achievement_records(blob).items() if count > 0]


def parse_profile_dap(data: bytes) -> dict[str, Any] | None:
    try:
        g = Gff4File(data)
        if g.file_type != b"PSAV" or g.type_version != b"V1.0":
            return None
        root = g.struct(0, g.data_offset)
        if 26003 not in g.templates[0][2]:
            return None
        build = g.get(root, 26000, "number", 0)
        first = g.get(root, 26001, "number", 0)
        last = g.get(root, 26002, "string", "")
        accounts = []
        for a in g.get(root, 26003, "list", []):
            name = g.get(a, 26004, "string", "")
            local = parse_local_achievement_records(g.get(a, 26005, "bytes", b""))
            rows = []
            for s in g.get(a, 26006, "list", []):
                idx = g.get(s, 26007, "number")
                if idx is None:
                    raise Gff4Error("Achievement record has no ID")
                new = bool(g.get(s, 26008, "number", 0))
                online = bool(g.get(s, 26009, "number", 0))
                count = g.get(s, 26010, "number", 0)
                date = g.get(s, 26011, "string", "").strip()
                rows.append({
                    "index": idx, "is_new": new, "online": online, "count": count,
                    "date": date, "unlocked": bool(new or date),
                })
            accounts.append({
                "name": name,
                "local_records": local,
                "local_unlocked_names": [n for n, c in local.items() if c > 0],
                "achievements": rows,
            })
        active = next((a for a in accounts if a["name"] == last), accounts[0] if accounts else None)
        return {
            "source": "profile_dap",
            "kind": "dao_profile",
            "build": build,
            "first_build": first,
            "last_used": last,
            "active_account": active["name"] if active else "",
            "account_count": len(accounts),
            "accounts": accounts,
            "unlocked_indices": sorted({r["index"] for r in active["achievements"] if r["unlocked"]}) if active else [],
            "unlocked_names": sorted(active["local_unlocked_names"]) if active else [],
        }
    except (Gff4Error, struct.error, ValueError, TypeError, IndexError, OverflowError):
        return None


def _documents_dirs() -> list[Path]:
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    docs: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "Personal")
                if value:
                    docs.append(Path(os.path.expandvars(value)))
        except OSError:
            pass
    docs.append(home / "Documents")
    for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(env):
            docs.append(Path(os.environ[env]) / "Documents")
    docs.append(home / "OneDrive" / "Documents")
    return docs


class DragonAgeOriginsAdapter(GameAdapter):
    appid = 47810
    alt_appids = (17450,)
    title = "Dragon Age: Origins"
    short_name = "dao"
    process_names = ("daorigins.exe", "DAOrigins.exe")
    default_test_slug = "last-of-your-line"
    poll_interval_seconds = 1.0
    catalog = CATALOG
    detection_status = "partial_profile_tracking"

    def __init__(self, id_to_slug: dict[int, str] | None = None,
                 name_to_slug: dict[str, str] | None = None):
        self._id_to_slug = dict(PC_GDA_ID_TO_SLUG if id_to_slug is None else id_to_slug)
        self._name_to_slug = dict(PC_ACHIEVEMENT_NAME_TO_SLUG if name_to_slug is None else name_to_slug)

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = list(super().save_dirs(extra_dirs))
        seen = {str(p).lower() for p in out}
        for docs in _documents_dirs():
            p = docs / "BioWare" / "Dragon Age" / "Settings"
            key = str(p).lower()
            if key not in seen and p.is_dir():
                seen.add(key)
                out.append(p)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        files: list[Path] = []
        seen: set[str] = set()

        def add(p: Path) -> None:
            key = os.path.normcase(os.path.abspath(str(p))).lower()
            if key not in seen:
                seen.add(key)
                files.append(p)

        for d in self.save_dirs(extra_dirs):
            try:
                if d.is_file() and d.name.lower() == "profile.dap":
                    add(d)
                elif d.is_dir():
                    for p in sorted(d.iterdir()):
                        if p.name.lower() == "profile.dap" and p.is_file():
                            add(p)
            except OSError:
                continue
        return files

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        return parse_profile_dap(data)

    def parse_save_path(self, path: Path, data: bytes) -> dict[str, Any] | None:
        if Path(path).name.lower() != "profile.dap":
            return None
        return parse_profile_dap(data)

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed:
            return []
        found: dict[str, str] = {}

        def add(slug: str | None, reason: str) -> None:
            if slug and slug in self.catalog and slug not in found:
                found[slug] = reason

        if parsed.get("source") == "profile_dap":
            active = next((a for a in parsed.get("accounts", [])
                           if a.get("name") == parsed.get("active_account")), None)
            if active is None:
                return []
            local = active.get("local_records", {})
            # The game restores unlocked state from its local award records.
            # Use those records when present; otherwise use the saved ACHV row.
            for idx, slug in self._id_to_slug.items():
                names = [n for n, s in self._name_to_slug.items() if s == slug]
                known = [n for n in names if n in local]
                if known:
                    if any(local[n] > 0 for n in known):
                        add(slug, f"DAO achievement {known[0]} unlocked")
                else:
                    for row in active.get("achievements", []):
                        if row.get("index") == idx and row.get("unlocked"):
                            add(slug, f"DAO achievement index={idx} unlocked")
            for name, count in local.items():
                if count > 0:
                    add(self._name_to_slug.get(name), f"DAO achievement {name} unlocked")
        return list(found.items())

    def poll_live(self) -> list[tuple[str, str]]:
        # Achievements are tracked exclusively through Profile.dap.
        return []

    def format_save(self, parsed: dict[str, Any]) -> str:
        return (f"Dragon Age: Origins {parsed.get('source', 'unknown')}: "
                f"{len(self.evaluate_save_unlocks(parsed))} tracked achievements unlocked")
