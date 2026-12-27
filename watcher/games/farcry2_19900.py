"""Far Cry 2 (Steam 19900): live achievement bridge, read-only memory, and campaign saves."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import os
import struct
import sys
import tempfile
import threading
import time
import zlib
from functools import lru_cache
from pathlib import Path
from typing import Any

from .base import GameAdapter

LOG = logging.getLogger(__name__)
APPID = 19900
ROOT = Path(__file__).resolve().parents[2]
PREFERRED_BASE = 0x10000000
TIMESTAMP = 0x4AAE9636
IMAGE_SIZE = 27164672

@lru_cache(maxsize=4096)
def crc(name):
    return zlib.crc32(name.encode('utf-8'))

class Reader:
    def __init__(self, data):
        self.d = data
        self.p = 0
    def take(self, n):
        if n < 0 or self.p + n > len(self.d):
            raise ValueError(f'Truncated or invalid data at offset {self.p:#x}, need {n} bytes')
        v = self.d[self.p:self.p+n]
        self.p += n
        return v
    def u8(self):
        if self.p >= len(self.d):
            raise ValueError('Unexpected end of save')
        v = self.d[self.p]
        self.p += 1
        return v
    def u32(self):
        if self.p + 4 > len(self.d):
            raise ValueError('Unexpected end of save')
        v = struct.unpack_from('<I', self.d, self.p)[0]
        self.p += 4
        return v
    def unpack(self, fmt):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))
    def string(self):
        return self.take(self.u32()).decode('utf-8', 'replace')
    def count(self):
        v = self.u8()
        return (v, self.u32()) if v >= 254 else (v, v)

class Node:
    __slots__ = ('type','values','children','offset')
    def __init__(self, typ, offset):
        self.type=typ
        self.values={}
        self.children=[]
        self.offset=offset

def parse_bytes(data):
    r=Reader(data)
    version, typ=r.u32(),r.u32()
    if version != 10 or typ != crc('CCampaignGameFile'):
        raise ValueError(f'Not a Far Cry 2 campaign save: version={version}, type={typ:#x}')
    h={'version':version,'position':list(r.unpack('<3f')),'world':r.string(),'player':r.string(),
       'act':r.u32(),'completion_percent':r.u32(),'difficulty':r.u32()}
    w,ht,ch,bits=r.unpack('<4I')
    r.take(w*ht*ch*bits//8)
    h['thumbnail']=[w,ht,ch,bits]
    h['screenshot_metadata']=[]
    for _ in range(r.u32()):
        h['screenshot_metadata'].append([r.u32(),r.string()])
    h['dlc']=[r.string() for _ in range(r.u32())]
    h['gamer_profile_value']=r.u32()
    h['fcb_offset']=r.p
    if r.take(4)!=b'nbCF':
        raise ValueError('Missing FCbn signature')
    fv,flags=r.unpack('<HH')
    if fv!=2 or flags & 1:
        raise ValueError(f'Unsupported FCB version/flags: {fv}/{flags}')
    expected, expected_children=r.u32(),r.u32()
    objects=[]
    child_slots=0

    def value():
        pos=r.p
        marker,n=r.count()
        if marker!=254:
            return r.take(n)
        end=r.p
        if n==0 or n>pos:
            raise ValueError('Invalid value backreference')
        r.p=pos-n
        m,sz=r.count()
        if m==254:
            raise ValueError('Nested value backreference')
        v=r.take(sz)
        r.p=end
        return v

    def obj(depth=0):
        nonlocal child_slots
        if depth>200:
            raise ValueError('Excessive FCB nesting')
        start=r.p
        marker,nc=r.count()
        if marker==254:
            if nc>=len(objects):
                raise ValueError('Invalid object backreference')
            return objects[nc]
        o=Node(r.u32(),start)
        objects.append(o)
        _,nv=r.count()
        for _ in range(nv):
            k=r.u32()
            if k in o.values:
                raise ValueError('Duplicate field hash')
            o.values[k]=value()
        child_slots+=nc
        for _ in range(nc):
            o.children.append(obj(depth+1))
        return o

    root=obj()
    if r.p!=len(data):
        raise ValueError(f'Trailing data: {len(data)-r.p} bytes')
    if len(objects)!=expected or child_slots!=expected_children:
        raise ValueError(f'FCB count mismatch: {len(objects)}/{expected}, {child_slots}/{expected_children}')
    h.update(object_count=len(objects),child_slots=child_slots,fcb_version=fv,fcb_flags=flags)
    return h,root,objects

def decode(v):
    if not v: return None
    if len(v)>1 and v[-1]==0 and all(32<=c<127 for c in v[:-1]):
        return v[:-1].decode('ascii')
    if len(v)==1: return v[0]
    if len(v)==4: return struct.unpack('<I',v)[0]
    return {'hex':v.hex()} if len(v)<=64 else {'length':len(v),'hex':v[:64].hex()}

def val(o,k,default=None):
 if o is None:return default
 b=o.values.get(crc(k))
 return default if b is None else decode(b)

def child(o,name):
 if o is None:return None
 h=crc(name)
 return next((x for x in o.children if x.type==h),None)

def num(v):
 try:return float(v)
 except (TypeError,ValueError):return 0

WEAPONS={
 'pistol belt':['makarov','star45','de','6p9'],
 'light assault webbing':['mac10','uzi'],
 'shotgun bandolier':['ithaca','spas12','usas12'],
 'assault webbing':['mp5','fnfal','g3ka4','ak47','m16'],
 'marksmans bandolier':['m1903','dragunov','as50','dart rifle'],
 'rocketeer satchel':['rpg7','carlgustaf','mortar'],
 'grenadier webbing':['m79','mgl40'],
 'pyrotechnic satchel':['flare','lpo50'],
 'gunner pack':['pkm','m249'],
}

def evaluate_bytes(data):
 h,root,objs=parse_bytes(data)
 mm=child(root,'MissionManagement')
 missions={}
 for group in ['StoryMission','LibraryMission','BuddyMission']:
  g=child(mm,group)
  for x in (g.children if g else []):
   missions[val(x,'Id')]={k:val(x,k) for k in ['Completed','Subverted','Faction','CompletionOrder']}
 side=child(mm,'SideMissions')
 bsq=child(side,'BSQMissions')
 for x in (bsq.children if bsq else []):
  missions[val(x,'Id')]={k:val(x,k) for k in ['Completed']}
 def done(i):return missions.get(i,{}).get('Completed')==1
 def sub(i):return done(i) and missions[i].get('Subverted')==1

 north=[f'A1LM{i:02d}' for i in range(1,7)]
 south=[f'A2LM{i:02d}' for i in range(7,13)]
 buddies_m=[f'A1BU{i:02d}' for i in range(1,5)]+['A2BU06','A2BU07']

 safe={}
 for db in root.children:
  if db.type!=crc('PersistenceDB'):continue
  world=val(db,'World')
  ids={}
  stack=[db]
  while stack:
   rec=stack.pop();stack.extend(rec.children)
   if rec.type==crc('CSafeHouseComponent'):
    pass
  for cont in db.children:
   for rec in cont.children:
    stack=[rec]
    while stack:
     y=stack.pop();stack.extend(y.children)
     if y.type==crc('CSafeHouseComponent'):
      ids[rec.values.get(crc('Id'),b'').hex()]=val(y,'bLocked')==0
  safe[world]=dict(recorded=len(ids),unlocked=sum(ids.values()))

 items=set()
 for x in objs:
  if x.type==crc('Item'):
   d=val(x,'Item')
   if isinstance(d,str):items.add(d.lower())
 upgraded=[w for band,ws in WEAPONS.items() for w in ws
           if w+' operation manual' in items and w+' repair manual' in items and band in items]

 bm=child(root,'BuddyManagement')
 bs=child(bm,'Buddies')
 buddies=[dict(name=val(b,'Name'),life=val(b,'LifeState'),unlocked=val(b,'Unlocked')) for b in (bs.children if bs else [])]

 ps=child(root,'PlayerStats')
 stats={}
 if ps:
  ns=child(ps,'Names');vs=child(ps,'Values')
  if ns and vs:
   for a,b in zip(ns.children,vs.children):
    stats[val(a,'Name')]=val(b,'Value')

 tape_groups=0
 grin_all=False
 diamonds=[]
 for x in objs:
  if x.type==crc('hidVariables'):
   k=decode(x.values.get(0xB2DDED49,b''))
   v=val(x,'Value')
   if k=='Number_of_tape_groups_found':tape_groups=max(tape_groups,num(v))
   if k=='AllGrinOps_Unlocked' and num(v)>=1:grin_all=True
  elif x.type==crc('WorldDiamonds'):
   for wd in x.children:
    diamonds.append(sum(len(info.children) for info in wd.children))

 jt=child(root,'JackalTapes')
 tapes=sum(1 for t in (jt.children if jt else []) if decode(t.values.get(0x010B1E17,b''))==1)
 conv=num(val(side,'CompletedConvoyMissions',0))
 ass=num(val(side,'CompletedAssassinationMissions',0))
 grin=num(val(mm,'CompletedGrinMissions',0))
 n=safe.get(crc('world1'),dict(recorded=0,unlocked=0))
 s=safe.get(crc('world2'),dict(recorded=0,unlocked=0))

 def both(ids):
  return {missions[i]['Faction'] for i in ids if done(i)}>={'Blue','Red'}

 r={
 'stickin-it-to-the-man':done('A1SM02'),
 'wages-of-conflict':num(stats.get(crc('diamond_found'),0))>=1000,
 'making-friends':any(done(i) for i in buddies_m) or done('A2SM07'),
 'the-best-laid-plans':any(sub(i) for i in north+south),
 'wanderer':n['unlocked']>=37,
 'orienteer':s['unlocked']>=27,
 'investigative-reporter':tape_groups>=1,
 'messenger':grin>=8,
 'supply':conv>=1,
 'on-the-run':done('A1SM01'),
 'down-but-not-out':h['world']=='world2',
 'weapon-specialist':len(upgraded)>=1,
 'bagman':grin>=1,
 'lineman':ass>=1,
 'dawa-ya-moto-ni-moto':done('A2SM06'),
 'lent-a-hand':any(done(f'BSQ{i:02d}') for i in range(1,27)),
 'out-of-the-frying-pan':num(stats.get(crc('buddy_rescue'),0))>=1,
 'dr-livingston-i-presume':False,
 'pulitzer-material':False,
 'weapons-expert':len(upgraded)==sum(len(v) for v in WEAPONS.values()),
 'playing-both-sides':both(north),
 'against-the-middle':both(south),
 'and-demand':conv>=8,
 'prison-escape':done('A2SM09'),
 'last-man-standing':done('A3SM13'),
 'into-the-fire':False,
 'the-third-faction':(sum(1 for b in buddies if b['unlocked']==1)>=11 and sum(1 for i in ['A1BU01','A1BU02','A1BU03','A1BU04'] if done(i))>=3 and val(child(mm,'TeleportBuddyMission_Act1'),'Completed',0)==1 and done('A2SM07') and done('A2BU06') and done('A2BU07')),
 'ruthless':all(sub(i) for i in north),
 'cold-blooded':all(sub(i) for i in south),
 'utility-man':ass>=12,
 'good-night-sweet-prince':any(b['life']=='MercyKilled' for b in buddies),
 'heart-of-darkness':done('A3SM14'),
 'the-horror-the-horror':done('A3SM15'),
 }
 evidence=dict(safehouses={'north':n,'south':s},diamond_marker_counts=diamonds,tape_groups=tape_groups,
  tapes_flagged=tapes,grin=grin,grin_all_flag=grin_all,convoys=conv,assassinations=ass,
  upgraded_weapons=len(upgraded),buddy_rescue_stat=stats.get(crc('buddy_rescue')),diamond_found_stat=stats.get(crc('diamond_found')),unlocked_buddies=sum(1 for b in buddies if b['unlocked']==1),
  completed_buddy_missions=[i for i in buddies_m if done(i)],
  teleport_buddy_act1=val(child(mm,'TeleportBuddyMission_Act1'),'Completed') if child(mm,'TeleportBuddyMission_Act1') else None,
  mercy_killed=[b['name'] for b in buddies if b['life']=='MercyKilled'])
 evidence['missions']={str(k):v for k,v in missions.items() if isinstance(k,str)}
 evidence['items']=sorted(items)
 evidence['safehouse_ids']={}
 for db in root.children:
  if db.type!=crc('PersistenceDB'):continue
  world=val(db,'World')
  wn='world1' if world==crc('world1') else 'world2' if world==crc('world2') else None
  if not wn:continue
  found=set()
  for cont in db.children:
   for rec in cont.children:
    stack=[rec];seen=set()
    while stack:
     y=stack.pop()
     if id(y) in seen:continue
     seen.add(id(y));stack.extend(y.children)
     if y.type==crc('CSafeHouseComponent') and val(y,'bLocked')==0:
      found.add(rec.values.get(crc('Id'),b'').hex())
  evidence['safehouse_ids'][wn]=sorted(found)
 evidence['teleport_buddy']=bool(val(child(mm,'TeleportBuddyMission_Act1'),'Completed',0)==1)
 return h,r,evidence



NORTH = [f"A1LM{i:02d}" for i in range(1, 7)]
SOUTH = [f"A2LM{i:02d}" for i in range(7, 13)]
BUDDY_MISSIONS = ["A1BU01", "A1BU02", "A1BU03", "A1BU04", "A2BU06", "A2BU07"]
CONVOYS = [f"A1CV{i:02d}" for i in range(1, 5)] + [f"A2CV{i:02d}" for i in range(5, 10)]
ASSASSINATIONS = [f"A{w}AS{i:02d}" for w in (1, 2) for i in range(1, 13)]
BSQS = [f"BSQ{i:02d}" for i in range(1, 27)]
STORY = ["A1SM01", "A1GM00", "A1SM02", "A1SM03"] + [f"A2SM{i:02d}" for i in range(4, 10)] + [f"A3SM{i:02d}" for i in range(11, 16)]
MISSION_NAMES = {crc(n.lower()): n for n in NORTH + SOUTH + BUDDY_MISSIONS + CONVOYS + ASSASSINATIONS + BSQS + STORY + ["A1BU08", "A2BU05", "GRIN"]}
ITEM_NAMES = {}
for _band, _ws in WEAPONS.items():
    ITEM_NAMES[crc(_band)] = _band
    for _w in _ws:
        for _kind in ("operation manual", "repair manual"):
            ITEM_NAMES[crc(f"{_w} {_kind}")] = f"{_w} {_kind}"

SCRIPT_EVENTS = {
    "escapetown": "on-the-run",
    "killcaptain": "stickin-it-to-the-man",
    "buddyunlocked": "making-friends",
    "assassination": "lineman",
    "assassination_all": "utility-man",
    "buddysidequest": "lent-a-hand",
    "breakceasefire": "dawa-ya-moto-ni-moto",
    "escapetorture": "prison-escape",
    "killleader": "last-man-standing",
    "heartofdarkness": "heart-of-darkness",
    "jackalaudio_all": "pulitzer-material",
    "resolveconflict": "the-horror-the-horror",
    "undergroundlocation_all": "messenger",
}
# The first tape delivery has no documented event name; accept the naming pattern
# used by the final delivery event. Saved tape-group counts remain the fallback.
for _name in ("jackalaudio", "jackalaudio_first", "jackalaudio_1"):
    SCRIPT_EVENTS[_name] = "investigative-reporter"
SCRIPT_HASHES = {crc(k): k for k in SCRIPT_EVENTS}

K_WORLD = crc("worldid")
K_DOMINO = crc("dominodata")
K_ITEM = crc("itemid")
K_MISSION = crc("missionid")
K_SAFEHOUSE = crc("safehouseid")
K_DIAMONDS = 0xE3DEA1E5
K_SUBVERTED = 0xFF15627F
WORLDS = {crc("world1"): "world1", crc("world2"): "world2"}

REGIONS = tuple(
    f"w{w}_{row}_{col}"
    for w in (1, 2)
    for row in "bcd"
    for col in (2, 3, 4)
)

SIGNATURES = {
    0x009FBCE0: bytes.fromhex("56 8b 74 24 08 56 e8 d5 ec 8a ff 83 c4 04 83 f8 01 75 2f 50 56 e8 36 ef"),
    0x002A28C0: bytes.fromhex("83 b9 dc 00 00 00 10 72 07 8b 81 c8 00 00 00 c3"),
}
BRIDGE_MARKER = b"LegacyAchievements:farcry2_dinput8_bridge:v1"
INSTALL_MARKER = ".legacyachievements-farcry2-dinput8.json"


def region_for(world: Any, x: Any, y: Any) -> str | None:
    """Map coordinates to the central 3x3 playable pages (1024 m each) of either world."""
    if world not in ("world1", "world2"):
        return None
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    if not (1024 <= x < 4096 and 1024 <= y < 4096):
        return None
    col = int(x // 1024) + 1
    row = "abcde"[4 - int(y // 1024)]
    return f"w{world[-1]}_{row}_{col}"


def data_dir() -> Path:
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser()
    return telemetry_dir()


def telemetry_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def write_json(path: Path, value: Any) -> None:
    atomic_write(path, (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def read_json(path: Path | None) -> dict:
    if path is None:
        return {}
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def pe_timestamp(data: bytes) -> int | None:
    try:
        if data[:2] != b"MZ":
            return None
        off = struct.unpack_from("<I", data, 0x3C)[0]
        if data[off:off + 4] != b"PE\0\0":
            return None
        machine = struct.unpack_from("<H", data, off + 4)[0]
        if machine != 0x14C:
            return None
        return struct.unpack_from("<I", data, off + 8)[0]
    except (struct.error, TypeError):
        return None


def discover_game_dirs() -> list[Path]:
    from .farcry_13520 import steam_roots
    roots = list(steam_roots())
    libraries = list(roots)
    import re
    for root in roots:
        try:
            text = (Path(root) / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', text):
            libraries.append(Path(m.group(1).replace("\\\\", "\\")))
    out: dict[str, Path] = {}
    for lib in libraries:
        lib = Path(lib)
        name = "Far Cry 2"
        try:
            text = (lib / "steamapps" / "appmanifest_19900.acf").read_text(encoding="utf-8", errors="ignore")
            m = re.search(r'"installdir"\s+"([^"]+)"', text, re.IGNORECASE)
            if m:
                name = m.group(1)
        except OSError:
            pass
        if name in (".", "..") or "/" in name or "\\" in name:
            continue
        game = lib / "steamapps" / "common" / name
        if (game / "bin" / "Dunia.dll").is_file():
            out.setdefault(str(game).lower(), game)
    return list(out.values())


def install_bridge(game_dir: Path | str, source: Path | str | None = None, running: bool = False) -> str:
    """Install the proxy without overwriting another mod's dinput8.dll."""
    game = Path(game_dir)
    bindir = game if game.name.lower() == "bin" else game / "bin"
    src = Path(source) if source is not None else ROOT / "extras" / "farcry2_dinput8_bridge.dll"
    target = bindir / "dinput8.dll"
    marker = bindir / INSTALL_MARKER
    if not (bindir / "Dunia.dll").is_file() or not src.is_file():
        return "missing"
    try:
        with (bindir / "Dunia.dll").open("rb") as f:
            header = f.read(4096)
        if pe_timestamp(header) != TIMESTAMP:
            return "unsupported"
        new = src.read_bytes()
        if BRIDGE_MARKER not in new:
            return "invalid_bridge"
        new_hash = sha256(new)
        if target.is_symlink() or marker.is_symlink():
            return "conflict"
        info = read_json(marker)
        owned = set()
        if info.get("owner") == "LegacyAchievements" and info.get("appid") == APPID:
            owned = {h for h in (info.get("sha256"), info.get("previous_sha256")) if isinstance(h, str)}

        def record(previous: str | None = None) -> None:
            d = {"owner": "LegacyAchievements", "appid": APPID, "sha256": new_hash}
            if previous:
                d["previous_sha256"] = previous
            write_json(marker, d)

        if target.exists():
            if not target.is_file():
                return "conflict"
            old = target.read_bytes()
            old_hash = sha256(old)
            if old_hash == new_hash:
                if info.get("sha256") != new_hash or info.get("previous_sha256"):
                    if old_hash in owned or BRIDGE_MARKER in old:
                        record()
                return "current"
            if old_hash not in owned or BRIDGE_MARKER not in old:
                return "conflict"
            if running:
                return "deferred"
            backup = bindir / "dinput8.dll.legacyachievements.bak"
            if backup.is_symlink():
                return "conflict"
            atomic_write(backup, old)
            record(previous=old_hash)
            # Recheck immediately before replacing in case another program changed it.
            if sha256(target.read_bytes()) != old_hash:
                return "conflict"
            try:
                atomic_write(target, new)
            except OSError:
                record_old = {"owner": "LegacyAchievements", "appid": APPID, "sha256": old_hash}
                write_json(marker, record_old)
                raise
            record()
            return "updated"

        record()
        # Exclusive creation ensures a file created concurrently by another mod is preserved.
        fd, tmp = tempfile.mkstemp(dir=str(bindir), prefix=".legacyachievements-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(new)
            try:
                if os.name == "nt":
                    os.rename(tmp, target)  # Windows rename fails if target exists.
                else:
                    os.link(tmp, target)
            except FileExistsError:
                return "conflict"
        finally:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
        return "installed"
    except OSError as exc:
        LOG.warning("Far Cry 2 bridge installation skipped: %s", exc)
        return "error"


def _processes() -> list[int]:
    if sys.platform != "win32":
        return []
    from . import _running_process_ids
    return _running_process_ids("FarCry2.exe")


def open_memory(pid: int) -> Any:
    from .fallout_3_22370 import WindowsFallout3MemoryBackend
    from .syberia2_46510 import _modules

    backend = WindowsFallout3MemoryBackend(pid)

    def module_base() -> int:
        if not backend._base and backend.handle:
            mod = _modules(int(pid)).get("dunia.dll") or {}
            backend._base = int(mod.get("base") or 0)
        return backend._base

    backend._base = 0
    backend.module_base = module_base
    backend.read = backend.read_bytes
    return backend


class FarCry2MemoryReader:
    def __init__(self, backend: Any):
        self.backend = backend
        self.verified_base: int | None = None

    def read(self, address: int, size: int) -> bytes:
        if not (0x10000 <= address < 0x100000000):
            raise ValueError("Invalid address")
        fn = getattr(self.backend, "read", None) or self.backend.read_bytes
        b = fn(address, size)
        if not b or len(b) != size:
            raise ValueError("Short memory read")
        return b

    def u32(self, address: int) -> int:
        return struct.unpack("<I", self.read(address, 4))[0]

    def base(self) -> int:
        base = int(self.backend.module_base() or 0)
        if not base:
            raise ValueError("Dunia.dll not loaded")
        if self.verified_base != base:
            if base != PREFERRED_BASE:
                raise ValueError("Unexpected Dunia.dll base")
            if pe_timestamp(self.read(base, 4096)) != TIMESTAMP:
                raise ValueError("Unsupported Dunia.dll")
            for rva, sig in SIGNATURES.items():
                if self.read(base + rva, len(sig)) != sig:
                    raise ValueError("Dunia.dll signature mismatch")
            self.verified_base = base
        return base

    def address(self, va: int) -> int:
        return self.base() + va - PREFERRED_BASE

    def string(self, address: int) -> str:
        """Read an MSVC string whose 16-byte buffer starts at address."""
        raw = self.read(address, 24)
        length, capacity = struct.unpack_from("<II", raw, 16)
        if not (0 < length <= 64 and length <= capacity):
            raise ValueError("Invalid string")
        b = raw[:length] if capacity < 16 else self.read(struct.unpack_from("<I", raw, 0)[0], length)
        return b.decode("ascii")

    def world(self) -> str | None:
        try:
            obj = self.u32(self.address(0x116066A0))
            return self.string(obj + 0xC8).lower() if obj else None
        except (ValueError, OSError, UnicodeError, struct.error):
            return None

    def position(self) -> tuple[float, float, float] | None:
        try:
            mgr = self.u32(self.address(0x11645578))
            if not mgr:
                return None
            count = self.u32(mgr + 8)
            if not 1 <= count <= 64:
                return None
            arr = self.u32(mgr + 4)
            player = self.u32(arr)
            impl = self.u32(player + 4)
            camera = self.u32(impl + 0x10)
            pos = struct.unpack("<3f", self.read(camera + 8, 12))
            if not all(math.isfinite(v) for v in pos):
                return None
            return pos
        except (ValueError, OSError, struct.error):
            return None

    def mission_progress(self) -> dict | None:
        """Read CFCXMissionManager counters, including convoys and Underground jobs,
        which return before the engine emits a mission-completed achievement event."""
        try:
            services = self.u32(self.address(0x11644D74))
            if not services or self.read(services + 0x9C, 1) == b"\0":
                return None
            table = self.u32(services + 0x98)
            arr, count = struct.unpack("<II", self.read(table + 8, 8))
            if not arr or not 0 < count <= 512:
                return None
            entries = self.read(arr, count * 8)
            manager = 0
            vtable = self.address(0x10E9F6A0)
            for i in range(count):
                obj = struct.unpack_from("<I", entries, i * 8 + 4)[0]
                if obj < 0x10000:
                    continue
                try:
                    if self.u32(obj) == vtable:
                        manager = obj
                        break
                except (ValueError, OSError):
                    continue
            if not manager:
                return None
            counters = self.read(manager + 0x128, 5)
            out = {"grin": counters[0], "convoys": counters[2], "assassinations": counters[4], "missions": {}}
            lib, n = struct.unpack("<II", self.read(manager + 0x5C, 8))
            if lib and 0 < n <= 64:
                records = self.read(lib, n * 0x54)
                for i in range(n):
                    rec = records[i * 0x54:(i + 1) * 0x54]
                    if rec[0x40] != 1:
                        continue
                    try:
                        name = self.string(lib + i * 0x54 + 0x0C).upper()
                    except (ValueError, OSError, UnicodeError):
                        continue
                    if name in NORTH or name in SOUTH:
                        out["missions"][name] = {"Completed": 1, "Subverted": int(rec[0x4E] != 0)}
            return out
        except (ValueError, OSError, struct.error):
            return None


def _default_progress() -> dict:
    return {
        "missions": {},
        "items": [],
        "safehouses": {"world1": [], "world2": []},
        "grin": 0,
        "convoys": 0,
        "assassinations": 0,
        "diamonds": 0,
    }


class FarCry2Adapter(GameAdapter):
    appid = APPID
    title = "Far Cry 2"
    short_name = "Far Cry 2"
    process_names = ("farcry2.exe",)
    default_test_slug = "on-the-run"
    detection_status = "verified"

    def __init__(
        self,
        memory_backend: Any = None,
        state_path: Path | str | None = None,
        telemetry_path: Path | str | None = None,
        save_dirs: list[Path | str] | None = None,
        *,
        regions_path: Path | str | None = None,
        game_dirs: list[Path | str] | None = None,
        auto_install: bool | None = None,
        process_finder: Any = None,
        memory_factory: Any = None,
        clock: Any = time.monotonic,
    ):
        d = read_json(ROOT / "data" / "19900.json")
        self.catalog = {a["slug"]: a for a in d.get("achievements", [])}
        self._lock = threading.RLock()
        self._clock = clock
        self._fixed = memory_backend is not None
        self._memory = memory_backend
        self._reader = FarCry2MemoryReader(memory_backend) if memory_backend is not None else None
        self._pid: int | None = None
        self._processes = process_finder or _processes
        self._open = memory_factory or open_memory
        self._fixed_dirs = [Path(p) for p in save_dirs] if save_dirs is not None else None
        self._game_dirs = [Path(p) for p in game_dirs] if game_dirs is not None else None
        if auto_install is None:
            auto_install = not self._fixed and (sys.platform == "win32" or game_dirs is not None)
        self._auto_install = auto_install
        self._last_proc_scan = -100.0
        self._last_install = -100.0
        self._last_save_scan = -100.0
        self._install_status: dict[str, str] = {}
        self._announced: set[str] = set()
        self._save_cache: dict[str, tuple] = {}
        self._world: str | None = None
        self._last_position: tuple[float, float, float] | None = None
        self._transition_position: tuple[float, float, float] | None = None
        self._transition = False

        if state_path is not None:
            self.state_path: Path | None = Path(state_path)
        elif self._fixed:
            self.state_path = None
        else:
            self.state_path = data_dir() / "farcry2_19900_state.json"
        if telemetry_path is not None:
            self.telemetry_path = Path(telemetry_path)
        else:
            self.telemetry_path = telemetry_dir() / "farcry2_19900_events.jsonl"
        if regions_path is not None:
            self.regions_path: Path | None = Path(regions_path)
        elif state_path is not None:
            self.regions_path = Path(state_path).with_name("farcry2_visited_regions.json")
        elif self._fixed:
            self.regions_path = None
        else:
            self.regions_path = data_dir() / "farcry2_visited_regions.json"

        st = read_json(self.state_path)
        self._unlocked: set[str] = {s for s in st.get("unlocked", []) if isinstance(s, str) and s in self.catalog} if isinstance(st.get("unlocked", []), list) else set()
        self._progress = _default_progress()
        if isinstance(st.get("progress"), dict):
            for k, v in st["progress"].items():
                if k in self._progress and isinstance(v, type(self._progress[k])):
                    self._progress[k] = v
        for w in ("world1", "world2"):
            if not isinstance(self._progress["safehouses"].get(w), list):
                self._progress["safehouses"][w] = []
        self._offset = st.get("telemetry_offset", 0) if isinstance(st.get("telemetry_offset", 0), int) else 0
        self._prefix = st.get("telemetry_prefix", "")
        self._save_mtime = st.get("save_mtime", 0) if isinstance(st.get("save_mtime", 0), (int, float)) else 0
        self._saved_world = st.get("saved_world") if st.get("saved_world") in ("world1", "world2") else None
        reg = read_json(self.regions_path)
        visited = reg.get("visited", [])
        self.visited: set[str] = {r for r in visited if isinstance(r, str) and r in REGIONS} if isinstance(visited, list) else set()
        self._dirty = False

    def _store(self) -> None:
        if not self._dirty:
            return
        try:
            if self.regions_path is not None:
                write_json(self.regions_path, {"appid": APPID, "visited": sorted(self.visited), "required": len(REGIONS)})
            if self.state_path is not None:
                write_json(self.state_path, {
                    "appid": APPID,
                    "unlocked": sorted(self._unlocked),
                    "progress": self._progress,
                    "telemetry_offset": self._offset,
                    "telemetry_prefix": self._prefix,
                    "save_mtime": self._save_mtime,
                    "saved_world": self._saved_world,
                })
            self._dirty = False
        except OSError as exc:
            LOG.warning("Could not save Far Cry 2 tracking state: %s", exc)

    def save_dirs(self, extra_dirs: list | None = None) -> list[Path]:
        out: list[Path] = []
        if self._fixed_dirs is not None:
            out.extend(self._fixed_dirs)
        else:
            roots: list[Path] = []
            if sys.platform == "win32":
                try:
                    import winreg
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                        personal, _ = winreg.QueryValueEx(k, "Personal")
                        if personal:
                            roots.append(Path(os.path.expandvars(personal)))
                except (ImportError, OSError):
                    pass
            for env_key in ("USERPROFILE", "OneDrive", "OneDriveConsumer"):
                v = os.environ.get(env_key, "").strip()
                if v:
                    roots.append(Path(v) / "Documents")
            roots.append(Path.home() / "Documents")
            for doc in roots:
                cand = doc / "My Games" / "Far Cry 2" / "Saved Games"
                if cand.is_dir():
                    out.append(cand)
        for p in extra_dirs or []:
            out.append(Path(os.path.expandvars(str(p))))
        unique: dict[str, Path] = {}
        for p in out:
            unique.setdefault(str(p).lower(), p)
        return list(unique.values())

    def list_save_files(self, extra_dirs: list | None = None) -> list[Path]:
        found: dict[str, Path] = {}
        for d in self.save_dirs(extra_dirs):
            try:
                if not d.is_dir():
                    continue
                for p in d.iterdir():
                    if p.suffix.lower() == ".sav" and p.is_file():
                        found.setdefault(str(p).lower(), p)
            except OSError:
                continue

        def mtime(p: Path) -> float:
            try:
                return p.stat().st_mtime
            except OSError:
                return 0
        return sorted(found.values(), key=mtime)

    def parse_save(self, data: bytes) -> dict | None:
        try:
            h, results, evidence = evaluate_bytes(bytes(data))
        except (ValueError, TypeError, KeyError, IndexError, struct.error, RecursionError, OverflowError, AttributeError):
            return None
        return {
            "world": h["world"],
            "position": h["position"],
            "act": h["act"],
            "unlocked": [k for k, v in results.items() if v],
            "progress": {
                "missions": evidence["missions"],
                "items": evidence["items"],
                "safehouse_ids": evidence["safehouse_ids"],
                "grin": int(evidence["grin"]),
                "convoys": int(evidence["convoys"]),
                "assassinations": int(evidence["assassinations"]),
                "diamonds": int(num(evidence["diamond_found_stat"])),
            },
        }

    def format_save(self, parsed: dict) -> str:
        return f"Far Cry 2 {parsed.get('world')} act {parsed.get('act')}: {len(parsed.get('unlocked', []))} achievements"

    def _add(self, slugs) -> None:
        for s in slugs:
            if s in self.catalog and s not in self._unlocked:
                self._unlocked.add(s)
                self._dirty = True

    def record_position(self, world: Any, x: Any, y: Any) -> str | None:
        region = region_for(world, x, y)
        if region and region not in self.visited:
            self.visited.add(region)
            self._dirty = True
        if len(self.visited) == len(REGIONS):
            self._add(["dr-livingston-i-presume"])
        return region

    def _apply_save(self, parsed: dict, mtime: float = 0) -> None:
        """Idempotently merge a save without reducing progress recorded live."""
        self._add(parsed["unlocked"])
        pos = parsed.get("position") or [None, None]
        self.record_position(parsed.get("world"), pos[0], pos[1])
        if mtime >= self._save_mtime:
            self._save_mtime = mtime
            if parsed.get("world") in ("world1", "world2"):
                self._saved_world = parsed["world"]
        sp = parsed["progress"]
        p = self._progress
        before = copy.deepcopy(p)
        for name, info in sp["missions"].items():
            if not isinstance(info, dict):
                continue
            old = p["missions"].get(name)
            if old is None:
                p["missions"][name] = copy.deepcopy(info)
                continue
            merged = copy.deepcopy(old)
            for k, v in info.items():
                if k in ("Completed", "Subverted"):
                    if v == 1 or old.get(k) == 1:
                        merged[k] = 1
                    elif k not in merged or merged[k] is None:
                        merged[k] = v
                elif merged.get(k) is None and v is not None:
                    merged[k] = v
            p["missions"][name] = merged
        for item in sp["items"]:
            if item not in p["items"]:
                p["items"].append(item)
        for w in ("world1", "world2"):
            current = p["safehouses"].setdefault(w, [])
            for sid in sp["safehouse_ids"].get(w, []):
                if sid not in current:
                    current.append(sid)
        for k in ("grin", "convoys", "assassinations", "diamonds"):
            p[k] = max(p[k], sp[k])
        if p != before:
            self._dirty = True
            self._evaluate_progress()

    def evaluate_save_unlocks(self, parsed: dict) -> list[tuple[str, str]]:
        with self._lock:
            previous = (self._save_mtime, self._saved_world)
            self._apply_save(parsed, float(parsed.get("mtime", 0) or 0) or time.time())
            if previous != (self._save_mtime, self._saved_world):
                self._dirty = True
            self._store()
            return [(s, "Far Cry 2 campaign save") for s in parsed.get("unlocked", []) if s in self.catalog]

    def parse_save_path(self, path: Path, data: bytes) -> dict | None:
        try:
            st = Path(path).stat()
            sig = (st.st_mtime_ns, st.st_size, sha256(data))
        except OSError:
            return self.parse_save(data)
        key = str(path)
        cached = self._save_cache.get(key)
        if cached and cached[0] == sig:
            return cached[1]
        parsed = self.parse_save(data)
        if parsed is not None:
            parsed["mtime"] = st.st_mtime
            self._save_cache[key] = (sig, parsed)
        return parsed

    def evaluate_save(self, path: Path, data: bytes) -> list[tuple[str, str]]:
        parsed = self.parse_save_path(path, data)
        return self.evaluate_save_unlocks(parsed) if parsed is not None else []

    def _scan_saves(self) -> None:
        now = self._clock()
        if now - self._last_save_scan < 5.0:
            return
        self._last_save_scan = now
        for path in self.list_save_files():
            try:
                st = path.stat()
                cached = self._save_cache.get(str(path))
                if cached and cached[0][:2] == (st.st_mtime_ns, st.st_size):
                    continue
                if st.st_size > 128 * 1024 * 1024:
                    continue
                parsed = self.parse_save_path(path, path.read_bytes())
                if parsed is not None:
                    self._apply_save(parsed, st.st_mtime)
            except OSError:
                continue

    def _mission(self, name: str, subverted: bool = False) -> None:
        missions = self._progress["missions"]
        old = missions.get(name) or {}
        missions[name] = {
            **old,
            "Completed": 1,
            "Subverted": int(bool(subverted or old.get("Subverted"))),
        }

    def _evaluate_progress(self) -> None:
        p = self._progress
        m = p["missions"]

        def done(i):
            return (m.get(i) or {}).get("Completed") == 1

        def sub(i):
            return done(i) and (m.get(i) or {}).get("Subverted") == 1

        out = []
        story = {
            "A1SM01": "on-the-run", "A1SM02": "stickin-it-to-the-man",
            "A2SM06": "dawa-ya-moto-ni-moto", "A2SM09": "prison-escape",
            "A3SM13": "last-man-standing", "A3SM14": "heart-of-darkness",
            "A3SM15": "the-horror-the-horror",
        }
        out.extend(slug for mission, slug in story.items() if done(mission))
        if any(done(i) for i in BUDDY_MISSIONS + ["A2SM07", "A1BU08"]):
            out.append("making-friends")
        if (sum(done(i) for i in BUDDY_MISSIONS[:4]) >= 3
                and all(done(i) for i in ("A1BU08", "A2SM07", "A2BU06", "A2BU07"))):
            out.append("the-third-faction")
        if any(done(i) for i in BSQS):
            out.append("lent-a-hand")
        if any(sub(i) for i in NORTH + SOUTH):
            out.append("the-best-laid-plans")
        if all(sub(i) for i in NORTH):
            out.append("ruthless")
        if all(sub(i) for i in SOUTH):
            out.append("cold-blooded")
        for ids, slug in ((NORTH, "playing-both-sides"), (SOUTH, "against-the-middle")):
            if any(done(i) for i in ids[:3]) and any(done(i) for i in ids[3:]):
                out.append(slug)
        convoys = max(p["convoys"], sum(done(i) for i in CONVOYS))
        if convoys >= 1:
            out.append("supply")
        if convoys >= 8:
            out.append("and-demand")
        assassinations = max(p["assassinations"], sum(done(i) for i in ASSASSINATIONS))
        if assassinations >= 1:
            out.append("lineman")
        if assassinations >= 12:
            out.append("utility-man")
        if p["grin"] >= 1:
            out.append("bagman")
        if p["grin"] >= 8:
            out.append("messenger")
        if p["diamonds"] >= 1000:
            out.append("wages-of-conflict")
        if len(set(p["safehouses"]["world1"])) >= 37:
            out.append("wanderer")
        if len(set(p["safehouses"]["world2"])) >= 27:
            out.append("orienteer")
        items = set(p["items"])
        upgraded = [w for band, ws in WEAPONS.items() for w in ws
                    if f"{w} operation manual" in items and f"{w} repair manual" in items and band in items]
        if upgraded:
            out.append("weapon-specialist")
        if len(upgraded) == sum(len(v) for v in WEAPONS.values()):
            out.append("weapons-expert")
        self._add(out)

    def _set_world(self, world: str | None) -> None:
        if world == self._world:
            return
        if self._world is not None:
            self._transition = True
            self._transition_position = self._last_position
        self._world = world

    def process_event(self, ev: Any, live: bool = True) -> bool:
        if not isinstance(ev, dict):
            return False
        if ev.get("bridge") == "start":
            if live:
                self._world = None
                self._transition = False
            return True
        eid = ev.get("ev_id")
        if type(eid) is not int or not 0 <= eid <= 11:
            return False
        params = ev.get("params", [])
        if not isinstance(params, list) or len(params) > 16:
            return False
        values: dict[int, int] = {}
        highs: dict[int, int] = {}
        for item in params:
            if not isinstance(item, dict):
                return False
            k, v = item.get("key"), item.get("value")
            if type(k) is not int or type(v) is not int or not (0 <= k <= 0xFFFFFFFF and 0 <= v <= 0xFFFFFFFF):
                return False
            hi = item.get("value_hi", 0)
            if type(hi) is not int or not 0 <= hi <= 0xFFFFFFFF:
                return False
            values[k] = v
            highs[k] = hi
        p = self._progress
        world = WORLDS.get(values.get(K_WORLD))

        if eid == 0:
            self._add(["the-third-faction"])
        elif eid == 1:
            self._add(["good-night-sweet-prince"])
        elif eid == 2:
            if K_WORLD in values:
                if world == "world2":
                    self._add(["down-but-not-out"])
                if live:
                    self._set_world(world)
        elif eid == 3:
            if K_DIAMONDS in values:
                p["diamonds"] = max(p["diamonds"], values[K_DIAMONDS])
        elif eid == 4:
            name = SCRIPT_HASHES.get(values.get(K_DOMINO))
            if name:
                slug = SCRIPT_EVENTS[name]
                self._add([slug])
                if slug == "pulitzer-material":
                    self._add(["investigative-reporter"])
                if name == "assassination_all":
                    self._add(["lineman"])
        elif eid == 5:
            self._add(["out-of-the-frying-pan"])
        elif eid == 6:
            self._add(["into-the-fire"])
        elif eid in (7, 9):
            mission = MISSION_NAMES.get(values.get(K_MISSION))
            if mission == "GRIN":
                p["grin"] += 1
            elif mission:
                flag = values.get(K_SUBVERTED, 0)
                self._mission(mission, subverted=flag == 1)
                if mission in CONVOYS:
                    p["convoys"] = max(p["convoys"], sum((p["missions"].get(i) or {}).get("Completed") == 1 for i in CONVOYS))
        elif eid in (8, 10):
            item = ITEM_NAMES.get(values.get(K_ITEM))
            if item and item not in p["items"]:
                p["items"].append(item)
        elif eid == 11:
            if world and K_SAFEHOUSE in values:
                sid = struct.pack("<II", values[K_SAFEHOUSE], highs.get(K_SAFEHOUSE, 0)).hex()
                if sid not in p["safehouses"][world]:
                    p["safehouses"][world].append(sid)
        self._evaluate_progress()
        self._dirty = True
        return True

    def _tail(self) -> None:
        try:
            with self.telemetry_path.open("rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(0)
                prefix_len = min(self._offset, 64)
                prefix = sha256(f.read(prefix_len)) if prefix_len else ""
                if size < self._offset or (self._offset and self._prefix and prefix != self._prefix):
                    self._offset = 0
                    self._prefix = ""
                    self._dirty = True
                f.seek(self._offset)
                chunk = f.read(4 * 1024 * 1024)
                end = chunk.rfind(b"\n")
                if end < 0:
                    return
                complete = chunk[:end + 1]
                for line in complete.splitlines():
                    try:
                        ev = json.loads(line.decode("utf-8"))
                    except (ValueError, UnicodeError):
                        continue
                    self.process_event(ev, live=True)
                self._offset += len(complete)
                f.seek(0)
                self._prefix = sha256(f.read(min(self._offset, 64)))
                self._dirty = True
        except OSError:
            return

    def _ensure_reader(self) -> FarCry2MemoryReader | None:
        if self._fixed:
            return self._reader
        now = self._clock()
        if now - self._last_proc_scan >= 1.0:
            self._last_proc_scan = now
            pids = self._processes()
            if self._reader is not None and self._pid not in pids:
                self.close()
                self._world = None
                self._last_position = None
                self._transition = False
            if self._reader is None and pids:
                try:
                    self._memory = self._open(pids[0])
                    self._reader = FarCry2MemoryReader(self._memory)
                    self._pid = pids[0]
                except Exception:
                    self._memory = None
                    self._reader = None
                    self._pid = None
        return self._reader

    def _ensure_bridges(self) -> None:
        if not self._auto_install:
            return
        now = self._clock()
        if now - self._last_install < 60.0:
            return
        self._last_install = now
        try:
            dirs = self._game_dirs if self._game_dirs is not None else discover_game_dirs()
            if self._game_dirs is None and self._memory is not None:
                exe = getattr(self._memory, "exe_path", None)
                if exe:
                    parent = Path(exe).parent
                    if parent.name.lower() == "bin" and parent.parent not in dirs:
                        dirs.append(parent.parent)
            running = bool(self._processes())
            for game in dirs:
                status = install_bridge(game, running=running)
                if self._install_status.get(str(game)) != status:
                    LOG.info("Far Cry 2 bridge %s: %s", game, status)
                    self._install_status[str(game)] = status
        except Exception as exc:
            LOG.warning("Far Cry 2 bridge discovery skipped: %s", exc)

    def _poll_memory(self) -> None:
        reader = self._ensure_reader()
        if reader is None:
            return
        try:
            reader.base()
        except (ValueError, OSError, struct.error):
            return
        world = reader.world()
        if world is not None:
            self._set_world(world if world in ("world1", "world2") else None)
        elif self._world is None and self._saved_world:
            # Fallback only when the engine world cannot be read.
            self._world = self._saved_world

        pos = reader.position()
        if pos is None:
            return
        if self._transition:
            if self._transition_position is not None and pos == self._transition_position:
                return
            self._transition = False
            self._transition_position = None
        self._last_position = pos
        if self._world in ("world1", "world2"):
            self.record_position(self._world, pos[0], pos[1])
            if self._world == "world2":
                self._add(["down-but-not-out"])
            progress = reader.mission_progress()
            if progress:
                p = self._progress
                changed = False
                for k in ("grin", "convoys", "assassinations"):
                    if progress[k] > p[k]:
                        p[k] = progress[k]
                        changed = True
                for name, info in progress["missions"].items():
                    old = p["missions"].get(name) or {}
                    if old.get("Completed") != 1 or (info["Subverted"] and not old.get("Subverted")):
                        self._mission(name, bool(info["Subverted"]))
                        changed = True
                if changed:
                    self._dirty = True
                    self._evaluate_progress()

    def poll_telemetry(self) -> list[tuple[str, str]]:
        with self._lock:
            # Drain live events first so achievements pop without waiting for save scans.
            self._tail()
            self._poll_memory()
            self._ensure_bridges()
            pending = self._pending()
            if pending:
                self._store()
                return pending
            self._scan_saves()
            self._store()
            return self._pending()

    def _pending(self) -> list[tuple[str, str]]:
        out = []
        for slug in self.catalog:
            if slug in self._unlocked and slug not in self._announced:
                self._announced.add(slug)
                out.append((slug, "Far Cry 2 live tracking" if slug == "dr-livingston-i-presume" else "Far Cry 2 progress"))
        return out

    def close(self) -> None:
        if not self._fixed and self._memory is not None:
            try:
                close = getattr(self._memory, "close", None)
                if callable(close):
                    close()
            except Exception:
                pass
            self._memory = None
            self._reader = None
            self._pid = None
