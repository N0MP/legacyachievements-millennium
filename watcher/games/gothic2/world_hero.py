"""Read Gothic II binary world saves, following ZenKit's VNpc/VItem layout."""
from __future__ import annotations

import re
import struct

NPC = b"oCNpc:zCVob\0"


def _cstr(b: bytes, p: int) -> tuple[str, int]:
    e = b.index(b"\0", p)
    return b[p:e].decode("latin1"), e + 1


class Reader:
    def __init__(self, b: bytes, p: int = 0, end: int | None = None):
        self.b = b
        self.p = p
        self.end = len(b) if end is None else end

    def take(self, n):
        if n < 0 or self.p + n > self.end:
            raise ValueError("truncated world object")
        v = self.b[self.p:self.p + n]
        self.p += n
        return v

    def skip(self, n):
        if n < 0 or self.p + n > self.end:
            raise ValueError("truncated world object")
        self.p += n

    def unpack(self, fmt):
        size = struct.calcsize("<" + fmt)
        if self.p + size > self.end:
            raise ValueError("truncated world object")
        v = struct.unpack_from("<" + fmt, self.b, self.p)
        self.p += size
        return v[0] if len(v) == 1 else v

    def int(self):
        return self.unpack("i")

    def count(self, maximum=100000):
        n = self.int()
        if not 0 <= n <= maximum:
            raise ValueError(f"invalid count {n}")
        return n

    def str(self):
        e = self.b.find(b"\0", self.p, self.end)
        if e < 0:
            raise ValueError("unterminated world string")
        s = self.b[self.p:e].decode("latin1")
        self.p = e + 1
        return s

    def obj(self):
        start = self.p
        size, ver, idx = self.unpack("IHI")
        end = start + size
        if size < 12 or end > self.end:
            raise ValueError("invalid world object bounds")
        name = self.str()
        cls = self.str()
        if self.p > end:
            raise ValueError("invalid world object header")
        return dict(start=start, end=end, ver=ver, idx=idx, name=name, cls=cls, body=self.p)

    def skip_obj(self):
        o = self.obj()
        self.p = o["end"]
        return o


def world_start(b: bytes) -> int:
    if not b.startswith(b"ZenGin Archive"):
        raise ValueError("not a ZenGin archive")
    i = b.index(b"\nEND\n") + 5
    if b"\nBINARY\n" not in b[:i]:
        raise ValueError("not a binary world save")
    j = b.index(b"\nEND\n", i) + 5
    if b[j:j + 1] == b"\n":
        j += 1
    return j


def world_npcs(b: bytes) -> list[dict]:
    """Return the authoritative NPC list following the world's EndMarker."""
    r = Reader(b, world_start(b))
    first = r.obj()
    if first["cls"] != "oCWorld:zCWorld":
        r.p = first["start"]
    for _ in range(32):
        o = r.skip_obj()
        if o["name"] == "EndMarker":
            break
    else:
        raise ValueError("world EndMarker missing")
    n = r.count(100000)
    out = []
    for _ in range(n):
        o = r.skip_obj()
        if o["cls"] == "oCNpc:zCVob":
            out.append(o)
        elif o["cls"] not in ("%", "\xa7"):
            raise ValueError("unexpected object in NPC list")
    return out


def _vob(r: Reader):
    packed = r.int()
    if packed:
        raw = r.take(83)
        pos = struct.unpack_from("<fff", raw, 24)
        bit1 = struct.unpack_from("<H", raw, 73)[0]
        has_preset = bool(bit1 & 1)
        has_name = bool(bit1 & 2)
        has_visual_name = bool(bit1 & 4)
        has_visual = bool(bit1 & 8)
        has_ai = bool(bit1 & 16)
        has_event = bool(bit1 & 32)
        physics = bool(bit1 & 64)
    else:
        r.str()  # preset
        r.skip(24 + 36)
        pos = r.unpack("fff")
        has_preset = False
        has_name = has_visual_name = True
        has_visual = has_ai = has_event = True
        physics = False
    if has_preset:
        r.str()
    name = r.str() if has_name else ""
    if has_visual_name:
        r.str()
    if not packed:
        r.skip(1 + 1 + 4 + 4 + 1 + 1 + 1 + 1 + 4 + 1)
        raise ValueError("unsupported unpacked virtual object")
    if has_visual:
        r.skip_obj()
    if has_ai:
        r.skip_obj()
    if has_event:
        r.skip_obj()
    r.skip(5)
    if physics:
        r.skip(30)
    return pos, name


def _item(r: Reader, known: dict):
    o = r.obj()
    if o["cls"] == "\xa7":
        r.p = o["end"]
        if o["idx"] not in known:
            raise ValueError("unresolved inventory reference")
        return known[o["idx"]]
    if o["cls"] == "%":
        r.p = o["end"]
        return None
    if not o["cls"].startswith("oCItem"):
        raise ValueError(f"unexpected inventory object {o['cls']}")
    ir = Reader(r.b, o["body"], o["end"])
    _vob(ir)
    name = ir.str().upper()
    amount, flags = ir.unpack("ii")
    if amount < 0 or amount > 100_000_000:
        raise ValueError("invalid item amount")
    r.p = o["end"]
    item = (name, amount, flags)
    known[o["idx"]] = item
    return item


def parse_npc(b: bytes, o: dict, full: bool = True) -> dict:
    r = Reader(b, o["body"], o["end"])
    pos, vob_name = _vob(r)
    instance = r.str().upper()
    r.skip(16)  # model scale and fatness
    for _ in range(r.count(1000)):
        r.str()
    flags, guild, guild_true, level, xp, xp_next, lp = r.unpack("7i")
    talents = {}
    talent_count = r.count(1000)
    for _ in range(talent_count):
        t = r.obj()
        if t["cls"] == "oCNpcTalent":
            tid, value, skill = struct.unpack_from("<3i", b, t["body"])
            talents[tid] = (value, skill)
        r.p = t["end"]
    fight_tactic, fight_mode = r.unpack("ii")
    wounded, mad = r.unpack("BB")
    mad_time = r.int()
    player = r.unpack("B")
    attrs = list(r.unpack("8i"))
    out = dict(instance=instance, guild=guild, guild_true=guild_true, level=level,
               xp=xp, lp=lp, talent_count=talent_count, attributes=attrs,
               hp=attrs[0], player=bool(player), mad=bool(mad), position=pos,
               talents=talents, flags=flags)
    if not full:
        return out
    # The carried-object and enemy records precede the packed inventory.
    # Locate them within this NPC so both classic Gothic II and Night of the
    # Raven layouts work (their intervening AI-variable layouts differ).
    marker = b"carryVob\0"
    search = r.p
    inventory_reader = None
    while True:
        i = b.find(marker, search, o["end"])
        if i < 0:
            break
        search = i + 1
        try:
            q = Reader(b, i - 10, o["end"])
            carry = q.skip_obj()
            enemy = q.skip_obj()
            if carry["name"] == "carryVob" and enemy["name"] == "enemy":
                inventory_reader = q
                break
        except (ValueError, IndexError, struct.error):
            continue
    if inventory_reader is None:
        raise ValueError("hero inventory marker missing")
    r = inventory_reader
    r.skip(1)  # move lock
    packed = r.str()
    known = {}
    inv = {}
    packed_count = 0
    for part in packed.split(","):
        if not part:
            continue
        name, sep, num = part.rpartition(":")
        if not sep or not re.fullmatch(r"[A-Za-z0-9_]+", name):
            raise ValueError("invalid packed inventory entry")
        amount = int(num)
        if amount < 0 or amount > 100_000_000:
            raise ValueError("invalid packed inventory amount")
        name = name.upper()
        inv[name] = inv.get(name, 0) + amount
        packed_count += 1
    count = r.count(100000)
    for _ in range(count):
        item = _item(r, known)
        if item:
            name, amount, item_flags = item
            inv[name] = inv.get(name, 0) + amount
            if item_flags & 0x200:
                r.skip(4)
    out["inventory"] = inv
    out["item_count"] = count + packed_count
    out["gold"] = inv.get("ITMI_GOLD", 0)
    return out


def npc_objects(b: bytes):
    """Find serialized NPCs, including the player when nested in another vob."""
    world_npcs(b)  # validate the world archive structure
    seen = set()
    for m in re.finditer(re.escape(NPC), b):
        j = m.start()
        # Object header: uint32 size, uint16 version, uint32 index,
        # NUL-terminated object name, NUL-terminated class name.
        for name_start in range(j, max(9, j - 129), -1):
            if name_start < j and b[name_start] == 0 and name_start != j - 1:
                break
            k = name_start - 10
            if k < 0:
                break
            if name_start == j:
                continue
            if b[j - 1] != 0:
                break
            try:
                o = Reader(b, k).obj()
            except (ValueError, IndexError, struct.error):
                continue
            if o["body"] != m.end() or o["cls"] != "oCNpc:zCVob":
                continue
            if o["ver"] != 29697:
                continue
            if k not in seen:
                seen.add(k)
                yield o


def read_hero(data: bytes) -> dict | None:
    try:
        for o in npc_objects(data):
            try:
                r = Reader(data, o["body"], o["end"])
                _vob(r)
                instance = r.str().upper()
            except (ValueError, IndexError, struct.error):
                continue
            if instance == "PC_HERO":
                try:
                    h = parse_npc(data, o, full=True)
                except (ValueError, IndexError, struct.error):
                    continue
                if h["player"]:
                    return h
    except (ValueError, IndexError, struct.error):
        return None
    return None


def read_npcs(data: bytes, instances=None) -> dict[str, dict]:
    wanted = None if instances is None else {s.upper() for s in instances}
    out = {}
    for o in npc_objects(data):
        r = Reader(data, o["body"], o["end"])
        try:
            _vob(r)
            instance = r.str().upper()
            if wanted is None or instance in wanted:
                npc = parse_npc(data, o, full=False)
                if instance in out and out[instance]["hp"] != npc["hp"]:
                    # Ambiguous duplicate instances cannot prove a death.
                    out[instance] = dict(npc, ambiguous=True)
                else:
                    out.setdefault(instance, npc)
        except (ValueError, IndexError, struct.error):
            continue
    return out
