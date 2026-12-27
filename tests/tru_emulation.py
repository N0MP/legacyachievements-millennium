"""Run the actual 32-bit C++ decoder in Unicorn when native g++ is unavailable."""
from __future__ import annotations

import os
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_unicorn():
    try:
        import unicorn
        return unicorn
    except ImportError:
        for p in (os.environ.get("TRU_UNICORN_PATH", ""), "/workspace/geowars-research/steam-files/.py"):
            if p and (Path(p) / "unicorn").is_dir():
                sys.path.append(p)
                try:
                    import unicorn
                    return unicorn
                except ImportError:
                    pass
    return None


class EmulatedDecoder:
    def __init__(self, compiler: str, directory: Path, unicorn):
        from unicorn import x86_const as x
        self.x = x
        out = directory / "tru_core_emu.dll"
        subprocess.run([
            compiler, "-shared", "-O2", "-std=c++17", "-Wall", "-Wextra", "-Werror",
            "-fno-builtin", "-fno-exceptions", "-fno-rtti", "-fno-tree-loop-distribute-patterns",
            "-nostdlib", "-e", "_tru_test_decode", "-Wl,--export-all-symbols",
            "-Wl,--image-base,0x10000000", "-o", str(out), str(HERE / "test_tru_emulated.cpp"),
        ], check=True, capture_output=True, text=True)
        d = out.read_bytes()
        pe = struct.unpack_from("<I", d, 0x3C)[0]
        count = struct.unpack_from("<H", d, pe + 6)[0]
        opt_size = struct.unpack_from("<H", d, pe + 20)[0]
        opt = pe + 24
        self.base = struct.unpack_from("<I", d, opt + 28)[0]
        size = struct.unpack_from("<I", d, opt + 56)[0]
        headers = struct.unpack_from("<I", d, opt + 60)[0]
        image = bytearray((size + 0xFFF) & ~0xFFF)
        image[:headers] = d[:headers]
        for i in range(count):
            s = opt + opt_size + 40 * i
            vsize, va, raw_size, raw = struct.unpack_from("<IIII", d, s + 8)
            n = min(raw_size, len(image) - va)
            image[va:va + n] = d[raw:raw + n]
        self.uc = unicorn.Uc(unicorn.UC_ARCH_X86, unicorn.UC_MODE_32)
        self.uc.mem_map(self.base, len(image))
        self.uc.mem_write(self.base, bytes(image))
        self.stack = 0x30000000
        self.stop = 0x40000000
        self.uc.mem_map(self.stack, 0x10000)
        self.uc.mem_map(self.stop, 0x1000)
        self.uc.mem_write(self.stop, b"\xf4")

        export = struct.unpack_from("<I", d, opt + 96)[0]
        _, _, _, _, _, _, _, n_names, funcs, names, ordinals = struct.unpack_from("<IIHHIIIIIII", image, export)
        self.exports = {}
        for i in range(n_names):
            name_rva = struct.unpack_from("<I", image, names + 4 * i)[0]
            name = bytes(image[name_rva:image.index(0, name_rva)]).decode("ascii")
            ordinal = struct.unpack_from("<H", image, ordinals + 2 * i)[0]
            self.exports[name] = self.base + struct.unpack_from("<I", image, funcs + 4 * ordinal)[0]
        self.buffer = self.exports["tru_test_buffer"]

    def _call(self, name: str):
        sp = self.stack + 0xFF00
        self.uc.mem_write(sp, struct.pack("<I", self.stop))
        self.uc.reg_write(self.x.UC_X86_REG_ESP, sp)
        self.uc.emu_start(self.exports[name], self.stop, count=1_000_000)
        assert self.uc.reg_read(self.x.UC_X86_REG_EIP) == self.stop

    def __call__(self, args):
        if args == ["--scan"]:
            self._call("tru_test_scan")
            assert bytes(self.uc.mem_read(self.buffer + 768, 1)) == b"\x01"
            return []
        lines = []
        for arg in args:
            data = Path(arg).read_bytes()
            assert len(data) == 0x90 + 4 + 0x1A4
            self.uc.mem_write(self.buffer, data)
            self._call("tru_test_decode")
            valid, mask, treasures, relics, hardest = struct.unpack("<5I", bytes(self.uc.mem_read(self.buffer + 768, 20)))
            lines.append(f"{mask} {treasures} {relics} {hardest}" if valid else "invalid")
        return lines
