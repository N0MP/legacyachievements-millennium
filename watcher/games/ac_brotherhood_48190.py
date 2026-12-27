"""Assassin's Creed Brotherhood (Steam AppID 48190) adapter.

Read-only tracking of the native OPTIONS achievement record and gameplay saves.
Supports Steam files and Ubisoft Connect XOR-wrapped files. Only the 50
single-player achievements (40 base + 10 The Da Vinci Disappearance) are tracked.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import sys
import time
import zlib
from pathlib import Path

from .base import GameAdapter, find_steam_userdata_dirs

# Format references: GNRRaiser/Steam-Custom-Achievements (decoder_acb.lua,
# detector_acb.lua) and comradesean/ACBrotherhoodEditor_OPTIONS (PC bit layout).
# MIT License
#
# Copyright (c) 2026 GNRRaiser
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

APPID = 48190
MAGIC = bytes.fromhex("33aafb5799fa0410")
MISSION = bytes.fromhex("11000000a0cbda5fa0cbda5f")
TAKEN = bytes.fromhex("3bf0d7eaab7590c600001d090b01")
ACH_PROP = 0x496F8780
MAX_SAVE_SIZE = 32 * 1024 * 1024
SAVE_SECTION = 0x00CAFE00
OPTIONS_SECTION = 0x11FACE11
OPTIONS_LAST_SECTION = 0x21EFFE22


class SaveError(ValueError):
    pass


# PC layout: bits 0-39 base game, 40-42 Rome Global Economy medals (ignored),
# 43-52 The Da Vinci Disappearance. Multiplayer achievements are excluded.
RULES = {'technical-difficulties': {'native_bit': 0,
                            'points': 10,
                            'done': (3298571937, 2323246266),
                            'seen': (3298571937, 2323246266)},
 'battle-wounds': {'native_bit': 1,
                   'points': 19,
                   'done': (788523060,
                            2323246148,
                            1724124449,
                            2105440851,
                            2323246154,
                            2323246161,
                            2323246164,
                            22428554,
                            2323246167,
                            3840408986,
                            1724124451,
                            787981044,
                            3840408988,
                            314438660,
                            3659024324,
                            2323246170,
                            2323246173,
                            2722747794,
                            2832930507,
                            336591808,
                            1537859920,
                            2323246181,
                            2323246184,
                            2323246187,
                            2323246190,
                            2839127400,
                            265360730,
                            3140149044,
                            314447117,
                            1537857712,
                            2323246194,
                            2323246200,
                            2323246203,
                            2323246206,
                            2323246209,
                            154853056,
                            2179157164,
                            2323246226,
                            2323246229,
                            2323246232,
                            2323246235,
                            314438693,
                            1550299398,
                            2323246213,
                            2323246216,
                            2323246219,
                            2323246222,
                            2868598543,
                            312284333,
                            1583877986,
                            2323246243,
                            2323246246,
                            2323246249,
                            2323246255,
                            180746688,
                            180746693,
                            539779350,
                            3298571937,
                            2323246266)},
 'sanctuary-sanctuary': {'native_bit': 2,
                         'points': 19,
                         'done': (2323246154,
                                  2323246161,
                                  2323246164,
                                  22428554,
                                  2323246167,
                                  3840408986,
                                  1724124451,
                                  787981044,
                                  3840408988,
                                  314438660,
                                  3659024324,
                                  2323246170,
                                  2323246173,
                                  2722747794,
                                  2832930507,
                                  336591808,
                                  1537859920,
                                  2323246181,
                                  2323246184,
                                  2323246187,
                                  2323246190,
                                  2839127400,
                                  265360730,
                                  3140149044,
                                  314447117,
                                  1537857712,
                                  2323246194,
                                  2323246200,
                                  2323246203,
                                  2323246206,
                                  2323246209,
                                  154853056,
                                  2179157164,
                                  2323246226,
                                  2323246229,
                                  2323246232,
                                  2323246235,
                                  314438693,
                                  1550299398,
                                  2323246213,
                                  2323246216,
                                  2323246219,
                                  2323246222,
                                  2868598543,
                                  312284333,
                                  1583877986,
                                  2323246243,
                                  2323246246,
                                  2323246249,
                                  2323246255,
                                  180746688,
                                  180746693,
                                  539779350,
                                  3298571937,
                                  2323246266)},
 'rome-in-ruins': {'native_bit': 3,
                   'points': 19,
                   'done': (314438660,
                            3659024324,
                            2323246170,
                            2323246173,
                            2722747794,
                            2832930507,
                            336591808,
                            1537859920,
                            2323246181,
                            2323246184,
                            2323246187,
                            2323246190,
                            2839127400,
                            265360730,
                            3140149044,
                            314447117,
                            1537857712,
                            2323246194,
                            2323246200,
                            2323246203,
                            2323246206,
                            2323246209,
                            154853056,
                            2179157164,
                            2323246226,
                            2323246229,
                            2323246232,
                            2323246235,
                            314438693,
                            1550299398,
                            2323246213,
                            2323246216,
                            2323246219,
                            2323246222,
                            2868598543,
                            312284333,
                            1583877986,
                            2323246243,
                            2323246246,
                            2323246249,
                            2323246255,
                            180746688,
                            180746693,
                            539779350,
                            3298571937,
                            2323246266)},
 'fixer-upper': {'native_bit': 4,
                 'points': 19,
                 'done': (336591808,
                          1537859920,
                          2323246181,
                          2323246184,
                          2323246187,
                          2323246190,
                          2839127400,
                          265360730,
                          3140149044,
                          314447117,
                          1537857712,
                          2323246194,
                          2323246200,
                          2323246203,
                          2323246206,
                          2323246209,
                          154853056,
                          2179157164,
                          2323246226,
                          2323246229,
                          2323246232,
                          2323246235,
                          314438693,
                          1550299398,
                          2323246213,
                          2323246216,
                          2323246219,
                          2323246222,
                          2868598543,
                          312284333,
                          1583877986,
                          2323246243,
                          2323246246,
                          2323246249,
                          2323246255,
                          180746688,
                          180746693,
                          539779350,
                          3298571937,
                          2323246266)},
 'principessa-in-another-castello': {'native_bit': 5,
                                     'points': 19,
                                     'done': (314447117,
                                              1537857712,
                                              2323246194,
                                              2323246200,
                                              2323246203,
                                              2323246206,
                                              2323246209,
                                              154853056,
                                              2179157164,
                                              2323246226,
                                              2323246229,
                                              2323246232,
                                              2323246235,
                                              314438693,
                                              1550299398,
                                              2323246213,
                                              2323246216,
                                              2323246219,
                                              2323246222,
                                              2868598543,
                                              312284333,
                                              1583877986,
                                              2323246243,
                                              2323246246,
                                              2323246249,
                                              2323246255,
                                              180746688,
                                              180746693,
                                              539779350,
                                              3298571937,
                                              2323246266)},
 'fundraiser': {'native_bit': 6,
                'points': 19,
                'done': (154853056,
                         2179157164,
                         2323246226,
                         2323246229,
                         2323246232,
                         2323246235,
                         314438693,
                         1550299398,
                         2323246213,
                         2323246216,
                         2323246219,
                         2323246222,
                         2868598543,
                         312284333,
                         1583877986,
                         2323246243,
                         2323246246,
                         2323246249,
                         2323246255,
                         180746688,
                         180746693,
                         539779350,
                         3298571937,
                         2323246266)},
 'forget-paris': {'native_bit': 7,
                  'points': 19,
                  'done': (314438693,
                           1550299398,
                           2323246213,
                           2323246216,
                           2323246219,
                           2323246222,
                           2868598543,
                           312284333,
                           1583877986,
                           2323246243,
                           2323246246,
                           2323246249,
                           2323246255,
                           180746688,
                           180746693,
                           539779350,
                           3298571937,
                           2323246266)},
 'bloody-sunday': {'native_bit': 8,
                   'points': 19,
                   'done': (312284333,
                            1583877986,
                            2323246243,
                            2323246246,
                            2323246249,
                            2323246255,
                            180746688,
                            180746693,
                            539779350,
                            3298571937,
                            2323246266)},
 'vittoria-agli-assassini': {'native_bit': 9, 'points': 19, 'done': (539779350, 3298571937, 2323246266)},
 'requiescat-in-pace': {'native_bit': 10, 'points': 19, 'done': (2323246266,)},
 'a-knife-to-the-heart': {'native_bit': 11, 'points': 48, 'done': (1724124458,)},
 'perfect-recall': {'native_bit': 12, 'points': 28},
 'deja-vu': {'native_bit': 13, 'points': 19},
 'undertaker-2-0': {'native_bit': 14, 'points': 19, 'done': (1724124450,)},
 'golden-boy': {'native_bit': 15, 'points': 19, 'done': (1724124451,)},
 'gladiator': {'native_bit': 16, 'points': 19, 'done': (1724124453,)},
 'plumber': {'native_bit': 17, 'points': 19, 'done': (1724124454,)},
 'one-man-wrecking-crew': {'native_bit': 18, 'points': 19, 'done': (1724124456,)},
 'amen': {'native_bit': 19, 'points': 19, 'done': (1724124457,)},
 'bang': {'native_bit': 20, 'points': 19, 'done': (2831240584,)},
 'splash': {'native_bit': 21, 'points': 19, 'done': (2831240593,)},
 'boom': {'native_bit': 22, 'points': 19, 'done': (2831240590,)},
 'kaboom': {'native_bit': 23, 'points': 19, 'done': (2831240587,)},
 'home-improvement': {'native_bit': 24, 'points': 19},
 'tower-offense': {'native_bit': 25,
                   'points': 19,
                   'done': (2009528950,),
                   'all': (3775598927,
                           1620375587,
                           1620375592,
                           1620375593,
                           1620375594,
                           3640309894,
                           1620375595,
                           1620375596,
                           1620375597,
                           1620375598,
                           1620375599,
                           1620375600)},
 'show-off': {'native_bit': 26, 'points': 19},
 'i-am-alive': {'native_bit': 27, 'points': 19},
 'perfectionist': {'native_bit': 28, 'points': 19},
 'brotherhood': {'native_bit': 29, 'points': 19},
 'welcome-to-the-brotherhood': {'native_bit': 30, 'points': 19},
 'capture-the-flag': {'native_bit': 31,
                      'points': 28,
                      'all': (627648706, 627648705, 3718224820, 627648707),
                      'objects': (421380817,
                                  421380822,
                                  421380827,
                                  421380832,
                                  421380837,
                                  421380842,
                                  421380847,
                                  421380852,
                                  421380857,
                                  421380862,
                                  421380867,
                                  421380872,
                                  421380877,
                                  421380882,
                                  421380887,
                                  421380892,
                                  421380897,
                                  421380902,
                                  421380907,
                                  421380912,
                                  421380917,
                                  421380922,
                                  421380927,
                                  421380932,
                                  421380937,
                                  421380942,
                                  421380947,
                                  421380952,
                                  421380957,
                                  421380962,
                                  421380967,
                                  421380972,
                                  421380977,
                                  421380982,
                                  421380987,
                                  421380992,
                                  421380997,
                                  421381002,
                                  421381007,
                                  421381012,
                                  421381017,
                                  421381022,
                                  421381027,
                                  421381032,
                                  421381037,
                                  421381042,
                                  421381047,
                                  421381052,
                                  421381057,
                                  421381062,
                                  421381067,
                                  421381072,
                                  421381077,
                                  421381082,
                                  421381087,
                                  421381092,
                                  421381097,
                                  421381102,
                                  421381107,
                                  421381112,
                                  421381117,
                                  421381122,
                                  421381127,
                                  421381132,
                                  421381137,
                                  421381142,
                                  421381147,
                                  421381152,
                                  421381157,
                                  421381162,
                                  421381167,
                                  421381172,
                                  421381177,
                                  421381182,
                                  421381187,
                                  421381192,
                                  421381197,
                                  421381202,
                                  421381207,
                                  421381212,
                                  421381217,
                                  421381222,
                                  421381227,
                                  421381232,
                                  421381237,
                                  421381242,
                                  421381247,
                                  421381252,
                                  421381257,
                                  421381262,
                                  421381267,
                                  421381272,
                                  421381277,
                                  421381282,
                                  421381287,
                                  421381292,
                                  1290700674,
                                  1290700680,
                                  1290700686,
                                  1290700698,
                                  1290700704)},
 'in-memoriam': {'native_bit': 32,
                 'points': 19,
                 'done': (782594887,),
                 'all': (3148423667, 1257989928, 3148423683, 3148423699),
                 'objects': (1141636429,
                             1141636437,
                             1141636443,
                             1141636449,
                             1141636455,
                             1141636461,
                             1141636467,
                             1141636473,
                             1141636479,
                             1141636485,
                             1141636491,
                             1141636497,
                             1141636503,
                             1141636509,
                             1141636515,
                             1141636521,
                             1141636527,
                             1141636533,
                             1141636539,
                             1141636545,
                             1141636551,
                             1141636557,
                             1141636563,
                             1141636569,
                             1141636575,
                             1141636581,
                             1141636587,
                             1141636593,
                             1141636599,
                             1141636605,
                             1141636611,
                             1141636617,
                             1141636623,
                             1141636629,
                             1141636635,
                             1141636641,
                             1141636647,
                             1141636653,
                             1141636659,
                             1141636665,
                             1141636671,
                             1141636677,
                             1141636683,
                             1141636689,
                             1141636695,
                             1141636701,
                             1141636707,
                             1141636713,
                             1141636719,
                             1141636725,
                             1141636731,
                             1141636737,
                             1141636743,
                             1141636749,
                             1141636755,
                             1141636761,
                             1141636767,
                             1141636773,
                             1141636779,
                             1141636785,
                             1141636791,
                             1141636797,
                             1141636803,
                             1141636809,
                             1141636815,
                             1141636821,
                             1141636827,
                             1141636833,
                             1141636839,
                             1141636845,
                             1141636851,
                             1141636857,
                             1141636863,
                             1141636869,
                             1141636875,
                             1141636881,
                             1141636887,
                             1141636893,
                             1141636899,
                             1141636905,
                             1141636911,
                             1141636917,
                             1141636923,
                             1141636929,
                             1141636935,
                             1141636941,
                             1141636947,
                             1141636953,
                             1141636959,
                             1141636965,
                             1141636971,
                             1141636977,
                             1141636983,
                             1141636989,
                             1141636995,
                             1141637001,
                             1141637007,
                             1141637013,
                             1141637019,
                             1141637025)},
 'dust-to-dust': {'native_bit': 33, 'points': 19},
 'serial-killer': {'native_bit': 34, 'points': 19},
 'spring-cleaning': {'native_bit': 35, 'points': 10},
 'your-wish-is-granted': {'native_bit': 36, 'points': 10},
 'fly-like-an-eagle': {'native_bit': 37, 'points': 10},
 'the-gloves-come-off': {'native_bit': 38, 'points': 10},
 'mailer-daemon': {'native_bit': 39, 'points': 19},
 'strong-arm': {'native_bit': 43, 'points': 10},
 'high-roller': {'native_bit': 44, 'points': 19},
 'il-principe': {'native_bit': 45, 'points': 95},
 'airstrike': {'native_bit': 46, 'points': 19},
 'gps': {'native_bit': 47, 'points': 19, 'done': (2717435763, 1749524746)},
 'clowning-around': {'native_bit': 48,
                     'points': 28,
                     'done': (61618892,),
                     'all': (2160740969, 57469373, 57469481, 60654471, 61618875)},
 'special-delivery': {'native_bit': 49, 'points': 19},
 'grand-theft-dressage': {'native_bit': 50, 'points': 19},
 'going-up': {'native_bit': 51, 'points': 5},
 'easy-come-easy-go': {'native_bit': 52, 'points': 5}}

ALL_SLUGS = tuple(RULES)
POINTS = {slug: rule["points"] for slug, rule in RULES.items()}


def u32(b, i):
    if i < 0 or i + 4 > len(b):
        raise ValueError('truncated integer')
    return struct.unpack_from('<I', b, i)[0]


def lzo2a(src, outlen):
    out = bytearray()
    ip = bits = k = 0
    def take(j):
        nonlocal ip, bits, k
        while k < j:
            if ip >= len(src): raise ValueError('truncated compressed stream')
            bits |= src[ip] << k
            ip += 1
            k += 8
        v = bits & ((1 << j) - 1)
        bits >>= j
        k -= j
        return v
    def nb():
        # Literal and offset bytes are byte-aligned; only control flags use the bit buffer.
        nonlocal ip
        if ip >= len(src): raise ValueError('truncated compressed stream')
        v = src[ip]
        ip += 1
        return v
    while len(out) < outlen:
        if not take(1):
            out.append(nb())
            continue
        if not take(1):
            length = 2 + take(2)
            dist = nb() + 1
        else:
            t = nb()
            off = (t & 31) + (nb() << 5)
            dist = off
            t >>= 5
            if t == 0:
                length = 9
                v = nb()
                while v == 0:
                    length += 255
                    v = nb()
                length += v
            elif off == 0:
                break
            else:
                length = t + 2
        m = len(out) - dist
        if m < 0 or dist <= 0: raise ValueError('bad back reference')
        if len(out) + length > outlen: raise ValueError('decompression overrun')
        if dist >= length:
            out.extend(out[m:m+length])
        else:
            for _ in range(length):
                out.append(out[m]); m += 1
    if len(out) != outlen: raise ValueError('decompressed size mismatch')
    return bytes(out)


def find_all(b, pattern):
    p = b.find(pattern)
    while p >= 0:
        yield p
        p = b.find(pattern, p + 1)


def checksum(data):
    """Adler-32 with initial values s1 = s2 = 0, as used by Anvil chunks."""
    z = zlib.adler32(data)
    s1 = ((z & 0xFFFF) - 1) % 65521
    s2 = ((z >> 16) - len(data)) % 65521
    return (s2 << 16) | s1


def decode(data):
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise SaveError('save data must be bytes')
    data = bytes(data)
    if len(data) < 64: raise SaveError('file too small')
    if len(data) > MAX_SAVE_SIZE: raise SaveError('save file is too large')
    key = None
    if data[4:8] == bytes.fromhex('acdbfe00') and data[16:24] == MAGIC:
        plain = data
        container = 'steam-plain'
    elif len(data) >= 600 and u32(data, 0) == 548:
        body = data[552:]
        known = dict(enumerate(bytes.fromhex('acdbfe00'), 4))
        known.update(enumerate(MAGIC + bytes.fromhex('0100020080000001'), 16))
        for length in range(1, 17):
            candidate = {}
            ok = True
            for pos, val in known.items():
                if pos >= len(body):
                    ok = False; break
                v = body[pos] ^ val
                if candidate.setdefault(pos % length, v) != v:
                    ok = False; break
            if ok and len(candidate) == length:
                key = bytes(candidate[i] for i in range(length))
                break
        if key is None: raise ValueError('could not recover Ubisoft XOR key')
        plain = bytes(v ^ key[i % len(key)] for i, v in enumerate(body))
        container = 'ubisoft-xor'
    else:
        raise ValueError('not a recognized Brotherhood save')

    if len(plain) < 64 or plain[:8] != bytes.fromhex('16000000acdbfe00') or plain[16:24] != MAGIC:
        raise SaveError('not a recognized Brotherhood save')

    parts, blocks = [], []
    at = total = 0
    while True:
        i = plain.find(MAGIC, at)
        if i < 0: break
        maxchunk = u32(plain, i + 11)
        if not 0 < maxchunk <= 16 * 1024 * 1024:
            raise ValueError('unknown block layout')
        j = i + 15
        block = bytearray()
        chunks = 0
        while True:
            if j >= len(plain) or plain[j] != 1:
                raise ValueError('unknown chunk layout')
            comp, size = u32(plain, j + 1), u32(plain, j + 5)
            if size > maxchunk or j + 13 + comp > len(plain):
                raise ValueError('damaged or truncated chunk')
            total += size
            if total > 128 * 1024 * 1024: raise SaveError('save too large')
            compressed = plain[j+13:j+13+comp]
            if checksum(compressed) != u32(plain, j + 9):
                raise SaveError('compressed chunk checksum mismatch')
            block += lzo2a(compressed, size)
            chunks += 1
            j += 13 + comp
            if size < maxchunk: break
        blocks.append(dict(offset=i, end=j, chunks=chunks, decompressed=len(block)))
        parts.append(bytes(block))
        at = j
    if len(parts) < 2: raise SaveError('missing or truncated save sections')

    # Each section declares its compressed and decompressed lengths. Checking
    # these rejects files cut off between otherwise valid compressed blocks.
    kinds = []
    prev = 16
    for idx, b in enumerate(blocks):
        i = b['offset']
        if idx == 0:
            length, size = struct.unpack_from('<II', plain, 8)
            end = 12 + length
            kind = None
        else:
            if i - prev != 16:
                raise SaveError('invalid section header')
            length, _, kind, size = struct.unpack_from('<IIII', plain, prev)
            end = prev + 4 + length
        if end != b['end'] or size != b['decompressed']:
            raise SaveError('section length mismatch')
        kinds.append(kind)
        prev = b['end']

    tail = plain[prev:]
    if kinds == [None, SAVE_SECTION] and not tail:
        kind = 'save'
    elif kinds == [None, OPTIONS_SECTION, OPTIONS_LAST_SECTION] and len(tail) == 5 and tail[:4] == bytes([1, 0, 0, 0]):
        kind = 'options'
    else:
        raise SaveError('incomplete or unknown Brotherhood container')
    return dict(kind=kind,container=container, xor_key=key.hex() if key is not None else None,
                header=plain[:16].hex(), blocks=blocks, parts=parts, data=b''.join(parts))


def achievement_property(data):
    found = []
    for p in find_all(data, struct.pack('<II', 0x15, ACH_PROP)):
        if p + 25 > len(data):
            raise SaveError('truncated achievement property')
        if data[p+16] == 0x0B:
            value = struct.unpack_from('<Q', data, p+17)[0]
            found.append(dict(offset=p, value_offset=p+17, value=value,
                              hex=f'0x{value:016X}',
                              bits=[i for i in range(64) if value >> i & 1]))
    if len(found) > 1 and len({x['value'] for x in found}) > 1:
        raise ValueError('conflicting achievement properties')
    return found[0] if found else None


def evaluate(parsed):
    """Return included single-player achievements satisfied by one parsed file."""
    missions = parsed.get("missions", {})
    taken = parsed.get("taken", set())
    native = 0
    if parsed.get("kind") == "options" and parsed.get("achievements"):
        native = parsed["achievements"]["value"]
    result = []
    for slug, r in RULES.items():
        earned = bool(native & (1 << r["native_bit"]))
        if not earned and parsed.get("kind") == "save":
            earned = (
                any(missions.get(x, False) for x in r.get("done", ()))
                or (bool(r.get("all")) and all(missions.get(x, False) for x in r["all"]))
                or (bool(r.get("objects")) and all(x in taken for x in r["objects"]))
                or any(x in missions for x in r.get("seen", ()))
            )
        if earned:
            result.append(slug)
    return result


def trigger_rule(slug):
    r = RULES[slug]
    out = {
        "type": "ac_brotherhood",
        "native": {"file": "OPTIONS", "property": "0x496F8780", "bit": r["native_bit"]},
    }
    save = {k: [f"{x:08X}" for x in r[k]] for k in ("done", "all", "objects", "seen") if r.get(k)}
    if save:
        out["save"] = save
    return out



def parse_bytes(raw):
    d = decode(raw)
    raw = bytes(raw)
    b = d['data']
    missions = {}
    for p in find_all(b, MISSION):
        s = p - 8
        if s >= 0 and s + 0x32 <= len(b) and b[s+0x18] == 0x0B:
            mid = u32(b, s+0x19)
            finished = b[s+0x2D] == 0x0B and u32(b, s+0x2E) == 100
            missions[mid] = bool(missions.get(mid, False) or finished)
    taken = set()
    for p in find_all(b, TAKEN):
        i = p + len(TAKEN)
        if i + 4 > len(b): continue
        n = u32(b, i)
        if 0 < n <= 4096 and i + 4 + n*4 <= len(b):
            taken.update(struct.unpack_from(f'<{n}I', b, i+4))
    achievements = achievement_property(b) if d['kind'] == 'options' else None
    if d['kind'] == 'options' and achievements is None:
        raise SaveError('OPTIONS achievement property missing')
    d.update(missions=missions, taken=taken, achievements=achievements,
             sha256=hashlib.sha256(raw).hexdigest(), size=len(raw), checksum_ok=True)
    d['unlocked'] = evaluate(d)
    return d


def parse(path):
    with Path(path).open('rb') as f:
        return parse_bytes(f.read(MAX_SAVE_SIZE + 1))


# ---------------------------------------------------------------- save discovery

def default_state_path():
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser() / "ac_brotherhood_48190_state.json"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "ac_brotherhood_48190_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "ac_brotherhood_48190_state.json"


def _expand(value):
    def repl(match):
        return os.environ.get(match.group(1), match.group(0))
    return os.path.expandvars(re.sub(r"%([^%]+)%", repl, str(value)))


def _children(path):
    try:
        return sorted(p for p in Path(path).iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return []


def _registry_locations():
    saved, launchers = [], []
    if sys.platform != "win32":
        return saved, launchers
    try:
        import winreg
    except ImportError:
        return saved, launchers

    def query(hive, sub, name, flags=0):
        try:
            with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | flags) as key:
                value, _ = winreg.QueryValueEx(key, name)
                if isinstance(value, str) and value.strip():
                    return Path(_expand(value.strip()))
        except OSError:
            pass
        return None

    for sub in ("User Shell Folders", "Shell Folders"):
        p = query(winreg.HKEY_CURRENT_USER,
                  r"Software\Microsoft\Windows\CurrentVersion\Explorer" + "\\" + sub,
                  "{4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4}")
        if p:
            saved.append(p)
    views = [0, getattr(winreg, "KEY_WOW64_32KEY", 0), getattr(winreg, "KEY_WOW64_64KEY", 0)]
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for sub in (r"SOFTWARE\Ubisoft\Launcher", r"SOFTWARE\WOW6432Node\Ubisoft\Launcher"):
            for view in views:
                p = query(hive, sub, "InstallDir", view)
                if p:
                    launchers.append(p)
    return saved, launchers


def discover_save_dirs():
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    saved, launchers = _registry_locations()
    homes = [home]
    if sys.platform != "win32":
        for steam in (home / ".steam" / "steam", home / ".local" / "share" / "Steam"):
            drive = steam / "steamapps" / "compatdata" / str(APPID) / "pfx" / "drive_c"
            for user in ("steamuser", home.name):
                homes.append(drive / "users" / user)
            for pf in ("Program Files (x86)", "Program Files"):
                launchers.append(drive / pf / "Ubisoft" / "Ubisoft Game Launcher")
    for h in homes:
        saved.extend([h / "Saved Games", h / "OneDrive" / "Saved Games"])
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(key):
            saved.append(Path(os.environ[key]) / "Saved Games")

    out = []
    for base in saved:
        for name in ("Assassin's Creed Brotherhood", "Assassins Creed Brotherhood"):
            out.append(base / name / "SAVES")

    program_dirs = []
    for key in ("ProgramFiles(x86)", "PROGRAMFILES(X86)", "ProgramFiles", "PROGRAMFILES", "ProgramW6432"):
        if os.environ.get(key):
            program_dirs.append(Path(os.environ[key]))
    system_drive = os.environ.get("SystemDrive", "C:") if sys.platform == "win32" else ""
    if system_drive:
        program_dirs.extend([Path(system_drive + "/Program Files (x86)"), Path(system_drive + "/Program Files")])
    for pf in program_dirs:
        launchers.append(pf / "Ubisoft" / "Ubisoft Game Launcher")

    roots = [p / "savegames" for p in launchers]
    for key in ("LOCALAPPDATA", "APPDATA"):
        if os.environ.get(key):
            roots.append(Path(os.environ[key]) / "Ubisoft Game Launcher" / "savegames")
    for root in roots:
        for account in _children(root):
            out.append(account / "26")

    out.extend(find_steam_userdata_dirs(APPID))
    unique, seen = [], set()
    for p in out:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _load_catalog():
    p = Path(__file__).resolve().parents[2] / "data" / "48190.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


def supported_save(path):
    path = Path(path)
    name = path.name.lower()
    if name == "options" or name.endswith(".sav") or name.endswith(".save"):
        return True
    # One public sample was distributed without the dot before SAV.
    return re.fullmatch(r"acbrotherhoodsavegame\d+sav", name) is not None


class ACBrotherhoodAdapter(GameAdapter):
    appid = APPID
    title = "Assassin's Creed Brotherhood"
    short_name = "AC Brotherhood"
    process_names = ("acbsp.exe",)
    default_test_slug = "technical-difficulties"
    detection_status = "verified"

    def __init__(self, state_path=None):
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
        self._discovery_cache = None
        self._discovery_time = -100.0
        self._snapshots = {}

    def save_dirs(self, extra_dirs=None):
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
        found = []
        seen = set()

        def add(p):
            try:
                if not supported_save(p) or not p.is_file():
                    return
                st = p.stat()
                key = str(p).lower()
                if st.st_size > MAX_SAVE_SIZE or key in seen:
                    return
                seen.add(key)
                found.append((0 if p.name.lower() == "options" else 1, -st.st_mtime, str(p), p))
            except OSError:
                return

        def scan(d, depth):
            try:
                entries = list(d.iterdir())
            except OSError:
                return
            # A launcher root or its savegames folder: only read Brotherhood (26).
            if d.name.lower() == "savegames":
                for account in _children(d):
                    scan(account / "26", 0)
                return
            if (d / "savegames").is_dir() and d.name.lower() == "ubisoft game launcher":
                scan(d / "savegames", 0)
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
                    scan(d, 1)
            except OSError:
                continue
        found.sort(key=lambda x: x[:3])
        return [p for _, _, _, p in found]

    def file_snapshot(self, path):
        """Read small Brotherhood files each poll, including same-size OPTIONS updates."""
        path = Path(path)
        try:
            before = path.stat()
            sig = (before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_ino)
            if before.st_size > MAX_SAVE_SIZE:
                return None
            with path.open("rb") as f:
                data = f.read(MAX_SAVE_SIZE + 1)
            after = path.stat()
            if len(data) > MAX_SAVE_SIZE:
                return None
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
            return parse_bytes(data)
        except (ValueError, struct.error, IndexError, TypeError, OverflowError, KeyError):
            return None

    def parse_save_path(self, path, data):
        parsed = self.parse_save(data)
        if parsed is None:
            return None
        name = Path(path).name.lower()
        if name == "options" and parsed["kind"] != "options":
            return None
        if (name.endswith(".sav") or re.fullmatch(r"acbrotherhoodsavegame\d+sav", name)) and parsed["kind"] != "save":
            return None
        return parsed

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
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        try:
            found = evaluate(parsed)
        except (ValueError, KeyError, TypeError):
            return []
        source = "OPTIONS" if parsed.get("kind") == "options" else "save"
        return self._unlocks(found, source)

    def poll_telemetry(self):
        # Persisted unlocks are re-announced once per process, as in other adapters.
        if not self.progress["unlocked"]:
            return []
        return self._unlocks([], "saved progress")

    def close(self):
        self._snapshots.clear()

    def format_save(self, parsed):
        kind = "OPTIONS" if parsed["kind"] == "options" else "save"
        return (f"[Assassin's Creed Brotherhood: {kind}; {parsed['container']}; "
                f"{len(parsed['unlocked'])} achievements]")


ACBrotherhoodAdapter.catalog = _load_catalog()
