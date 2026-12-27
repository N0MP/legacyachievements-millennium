"""Execute Anniversary's portable C++ challenge tracker in a 32-bit emulator."""
from __future__ import annotations

import struct
import subprocess
from pathlib import Path

from tru_emulation import load_unicorn

HERE = Path(__file__).resolve().parent
EXTRAS = HERE.parent / "extras"


class PEImage:
    def __init__(self, path: Path):
        d = path.read_bytes()
        pe = struct.unpack_from("<I", d, 0x3C)[0]
        count = struct.unpack_from("<H", d, pe + 6)[0]
        opt = pe + 24
        opt_size = struct.unpack_from("<H", d, pe + 20)[0]
        self.base = struct.unpack_from("<I", d, opt + 28)[0]
        size = struct.unpack_from("<I", d, opt + 56)[0]
        headers = struct.unpack_from("<I", d, opt + 60)[0]
        self.image = bytearray((size + 0xFFF) & ~0xFFF)
        self.image[:headers] = d[:headers]
        for i in range(count):
            s = opt + opt_size + 40 * i
            _, va, raw_size, raw = struct.unpack_from("<IIII", d, s + 8)
            n = min(raw_size, len(self.image) - va)
            self.image[va:va+n] = d[raw:raw+n]
        self.opt = opt
        self.exports = {}
        export = self.u32(opt + 96)
        if export:
            _, _, _, _, _, _, _, n_names, funcs, names, ordinals = struct.unpack_from(
                "<IIHHIIIIIII", self.image, export)
            for i in range(n_names):
                name = self.cstr(self.u32(names + 4*i))
                ordinal = struct.unpack_from("<H", self.image, ordinals + 2*i)[0]
                self.exports[name] = self.base + self.u32(funcs + 4*ordinal)

    def u32(self, off):
        return struct.unpack_from("<I", self.image, off)[0]

    def cstr(self, off):
        return bytes(self.image[off:self.image.index(0, off)]).decode("ascii")

    def imports(self):
        imp = self.u32(self.opt + 104)
        out = []
        if not imp:
            return out
        while True:
            original, _, _, name, first = struct.unpack_from("<IIIII", self.image, imp)
            if not name:
                break
            lookup = original or first
            i = 0
            while self.u32(lookup + 4*i):
                v = self.u32(lookup + 4*i)
                fn = f"ordinal_{v & 0xffff}" if v & 0x80000000 else self.cstr(v + 2)
                out.append((self.base + first + 4*i, fn))
                i += 1
            imp += 20
        return out


class Machine:
    def __init__(self, path: Path, unicorn):
        from unicorn import x86_const as x
        self.unicorn = unicorn
        self.x = x
        self.pe = PEImage(path)
        self.uc = unicorn.Uc(unicorn.UC_ARCH_X86, unicorn.UC_MODE_32)
        self.uc.mem_map(self.pe.base, len(self.pe.image))
        self.uc.mem_write(self.pe.base, bytes(self.pe.image))
        self.stack = 0x30000000
        self.stop = 0x40000000
        self.stubs = 0x41000000
        self.uc.mem_map(self.stack, 0x20000)
        self.uc.mem_map(self.stop, 0x1000)
        self.uc.mem_write(self.stop, b"\xf4")
        self.uc.mem_map(self.stubs, 0x10000)
        self.handlers = {}
        self.by_addr = {}
        for i, (slot, name) in enumerate(self.pe.imports()):
            addr = self.stubs + 16*i
            self.uc.mem_write(addr, b"\xc3")
            self.uc.mem_write(slot, struct.pack("<I", addr))
            self.by_addr[addr] = name
        self.uc.hook_add(unicorn.UC_HOOK_CODE, self._hook, begin=self.stubs, end=self.stubs + 0xffff)

    def arg(self, i):
        sp = self.uc.reg_read(self.x.UC_X86_REG_ESP)
        return struct.unpack("<I", self.uc.mem_read(sp + 4 + 4*i, 4))[0]

    def _hook(self, uc, addr, size, data):
        name = self.by_addr.get(addr)
        if name is None:
            raise AssertionError(f"Unknown emulator stub {addr:#x}")
        handler = self.handlers.get(name)
        if handler is None:
            raise AssertionError(f"Unhandled emulated import: {name}")
        result, argc, stdcall = handler()
        sp = uc.reg_read(self.x.UC_X86_REG_ESP)
        ret = struct.unpack("<I", uc.mem_read(sp, 4))[0]
        uc.reg_write(self.x.UC_X86_REG_EAX, result & 0xffffffff)
        uc.reg_write(self.x.UC_X86_REG_ESP, sp + 4 + (4*argc if stdcall else 0))
        uc.reg_write(self.x.UC_X86_REG_EIP, ret)

    def call(self, name):
        sp = self.stack + 0x1ff00
        self.uc.mem_write(sp, struct.pack("<I", self.stop))
        self.uc.reg_write(self.x.UC_X86_REG_ESP, sp)
        self.uc.emu_start(self.pe.exports[name], self.stop, count=20_000_000)
        assert self.uc.reg_read(self.x.UC_X86_REG_EIP) == self.stop


def compile_dll(compiler, directory, source, output, extra=()):
    out = Path(directory) / output
    cmd = [compiler, "-shared", "-O1", "-std=c++17", "-Wall", "-Wextra", "-Werror",
           "-fno-exceptions", "-fno-rtti", "-static", "-static-libgcc", "-static-libstdc++",
           "-Wl,--export-all-symbols", "-Wl,--image-base,0x10000000",
           "-I", str(EXTRAS), *extra, "-o", str(out), str(source)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    return out


class Tracker(Machine):
    def __init__(self, path, unicorn):
        super().__init__(path, unicorn)
        self.reset()

    def reset(self):
        self.call("tra_test_reset")

    def step(self, region, level, area="", *, dead=False, death_valid=True, restoring=False,
             time_trial=False, flags=4, valid=True, main=1, enabled=True, memory=True,
             global_area=None, sentinel=True, root_matches=True, player=True):
        b = bytearray(256)
        struct.pack_into("<ii", b, 0, region, level)
        a = area.encode("ascii")[:20]
        g = (area if global_area is None else global_area).encode("ascii")[:20]
        b[8:8+len(a)] = a
        b[28:28+len(g)] = g
        b[48:60] = bytes([dead, death_valid, restoring, time_trial, flags, valid, main,
                          enabled, memory, sentinel, root_matches, player])
        self.uc.mem_write(self.pe.exports["tra_test_buffer"], bytes(b))
        self.call("tra_test_step")
        out = bytes(self.uc.mem_read(self.pe.exports["tra_test_output"], 32))
        mask, iron, dead_out, valid_out, level_out = struct.unpack_from("<IIIII", out)
        self.last = dict(mask=mask, iron=bool(iron), dead=bool(dead_out), valid=bool(valid_out),
                         level=level_out, area=out[20:32].split(b"\0")[0].decode("ascii"))
        from games import tra_bridge
        return [slug for i, slug in enumerate(tra_bridge.SLUGS) if mask & (1 << i)]
