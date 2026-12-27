"""Reader for ZenGin BIN_SAFE archives (Gothic II SAVEDAT.SAV), based on the
public ZenKit format description (GothicKit/ZenKit, ArchiveBinsafe)."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

STRING, INT, FLOAT, BYTE, WORD, BOOL, VEC3, COLOR, RAW, RAWFLOAT, ENUM, HASH = 1, 2, 3, 4, 5, 6, 7, 8, 9, 0x10, 0x11, 0x12


@dataclass
class Entry:
    key: str
    type: int
    value: object


@dataclass
class Obj:
    name: str
    cls: str
    version: int
    index: int
    entries: list = field(default_factory=list)
    children: list = field(default_factory=list)

    def get(self, key):
        for e in self.entries:
            if e.key == key:
                return e.value
        return None


class BinSafe:
    def __init__(self, data: bytes):
        self.d = data
        marker = b"\nEND\n"
        i = data.index(marker) + len(marker)
        self.header = data[:i].decode("latin1")
        self.base = i
        p = i
        self.version, self.object_count, htoff = struct.unpack_from("<III", data, p)
        p += 12
        self.start = p
        q = self.base + htoff if htoff < len(data) - self.base else htoff
        # hash_table_offset is relative to the beginning of the file in ZenGin
        for cand in (htoff, self.base + htoff):
            try:
                self.hash = self._read_hash(cand)
                break
            except Exception:
                continue
        else:
            raise ValueError("hash table not found")

    def _read_hash(self, off):
        d = self.d
        n = struct.unpack_from("<I", d, off)[0]
        if n > 2_000_000:
            raise ValueError("bad")
        off += 4
        table = [None] * n
        for _ in range(n):
            klen, ins, hv = struct.unpack_from("<HHI", d, off)
            off += 8
            key = d[off:off + klen].decode("latin1")
            off += klen
            table[ins] = key
        if off > len(d) + 0:
            raise ValueError("bad")
        return table

    def parse(self):
        self.p = self.start
        root = Obj("root", "", 0, 0)
        stack = [root]
        d = self.d
        limit = len(d)
        while self.p < limit and len(stack) > 0:
            t = d[self.p]
            if t == STRING:
                ln = struct.unpack_from("<H", d, self.p + 1)[0]
                s = d[self.p + 3:self.p + 3 + ln].decode("latin1")
                if s.startswith("[") and s != "[]":
                    parts = s.strip("[]").split()
                    if len(parts) >= 4:
                        o = Obj(parts[0], parts[1], int(parts[2]), int(parts[3]))
                        stack[-1].children.append(o)
                        stack.append(o)
                        self.p += 3 + ln
                        continue
                if s == "[]":
                    self.p += 3 + ln
                    if len(stack) > 1:
                        stack.pop()
                    continue
                # string value without key? shouldn't happen
                self.p += 3 + ln
                continue
            if t == HASH:
                h = struct.unpack_from("<I", d, self.p + 1)[0]
                key = self.hash[h]
                self.p += 5
                vt = d[self.p]
                val, self.p = self._value(vt, self.p)
                stack[-1].entries.append(Entry(key, vt, val))
                continue
            # unknown: stop
            break
        return root

    def _value(self, vt, p):
        d = self.d
        p += 1
        if vt in (STRING, RAW, RAWFLOAT):
            ln = struct.unpack_from("<H", d, p)[0]
            raw = d[p + 2:p + 2 + ln]
            p += 2 + ln
            return (raw.decode("latin1") if vt == STRING else raw), p
        if vt in (INT, ENUM, BOOL):
            v = struct.unpack_from("<i", d, p)[0]
            return v, p + 4
        if vt == FLOAT:
            return struct.unpack_from("<f", d, p)[0], p + 4
        if vt == BYTE:
            return d[p], p + 1
        if vt == WORD:
            return struct.unpack_from("<H", d, p)[0], p + 2
        if vt == COLOR:
            return tuple(d[p:p + 4]), p + 4
        if vt == VEC3:
            return struct.unpack_from("<fff", d, p), p + 12
        raise ValueError(f"unknown type {vt} at {p}")


def savedat_symbols(path) -> dict:
    """Return {symbol_name_upper: [values]} from a Gothic II SAVEDAT.SAV."""
    data = open(path, "rb").read()
    bs = BinSafe(data)
    root = bs.parse()
    out = {}
    # symbols are flat entries on the root (saveGame object content)
    entries = list(root.entries)
    for c in root.children:
        entries.extend(c.entries)
    i = 0
    n = None
    by_key = {}
    for e in entries:
        by_key.setdefault(e.key, e.value)
    n = by_key.get("numSymbols")
    if n is None:
        return out
    for k in range(n):
        name = by_key.get(f"symName{k}")
        if name is None:
            continue
        cnt = by_key.get(f"symName{k}cnt")
        if cnt is None:
            vals = [by_key.get(f"symValue{k}")]
        else:
            vals = [by_key.get(f"symValue{k}_{j}") for j in range(cnt)]
        out[str(name).upper()] = vals
    return out
