r"""Oddworld: Abe's Exoddus (Steam AppID 15710) adapter.

Self-contained, read-only .sav parser and Exoddus.exe memory poller.
Copy this file to legacyachievements/watcher/games/abes_exoddus_15710.py.
Addresses refer to the English PC build reconstructed by AliveLibAE.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Any

try:
    from .base import GameAdapter
except ImportError:
    class GameAdapter:  # Standalone research/testing fallback.
        def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
            return [Path(os.path.expandvars(str(p))) for p in extra_dirs or []]


APPID = 15710
SAVE_SIZE = 0x2000
PREFERRED_IMAGE_BASE = 0x00400000
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
READ_ONLY_ACCESS = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
TH32CS_SNAPPROCESS = 0x2
TH32CS_SNAPMODULE = 0x8
TH32CS_SNAPMODULE32 = 0x10

PLATINUM = "champion_of_the_mudokons"
CATALOG: dict[str, dict[str, Any]] = {
    'champion_of_the_mudokons': {'slug': 'champion_of_the_mudokons', 'title': 'Champion of the Mudokons', 'description': "Unlock all trophies in Oddworld: Abe's Exoddus.", 'points': 100, 'grade': 'platinum', 'category': 'Completion', 'order': 0, 'hidden': False},
    'thirst_quencher': {'slug': 'thirst_quencher', 'title': 'Thirst Quencher', 'description': 'Escape from Necrum Mines.', 'points': 20, 'grade': 'bronze', 'category': 'Story', 'order': 1, 'hidden': False},
    'buried_history': {'slug': 'buried_history', 'title': 'Buried History', 'description': 'Find your way through Necrum.', 'points': 20, 'grade': 'bronze', 'category': 'Story', 'order': 2, 'hidden': False},
    'scrab_wrangler': {'slug': 'scrab_wrangler', 'title': 'Scrab Wrangler', 'description': 'Complete the Mudanchee Vaults.', 'points': 20, 'grade': 'bronze', 'category': 'Story', 'order': 3, 'hidden': False},
    'passing_paramites': {'slug': 'passing_paramites', 'title': 'Passing Paramites', 'description': 'Complete the Mudomo Vaults.', 'points': 20, 'grade': 'bronze', 'category': 'Story', 'order': 4, 'hidden': False},
    'driving_dripik': {'slug': 'driving_dripik', 'title': 'Driving Dripik', 'description': 'Shut down the Slig Barracks gate.', 'points': 20, 'grade': 'bronze', 'category': 'Story', 'order': 5, 'hidden': False},
    'framing_phleg': {'slug': 'framing_phleg', 'title': 'Framing Phleg', 'description': 'Shut down the Bonewerkz gate.', 'points': 20, 'grade': 'bronze', 'category': 'Story', 'order': 6, 'hidden': False},
    'feeco_is_deleto': {'slug': 'feeco_is_deleto', 'title': 'FeeCo Is Deleto', 'description': 'Shut down the FeeCo Depot gate.', 'points': 35, 'grade': 'silver', 'category': 'Story', 'order': 7, 'hidden': False},
    'like_rupturefarms_all_over': {'slug': 'like_rupturefarms_all_over', 'title': 'Like RuptureFarms All Over!', 'description': 'Complete Hub 1 of SoulStorm Brewery.', 'points': 35, 'grade': 'silver', 'category': 'Story', 'order': 8, 'hidden': False},
    'zo_long_zulag': {'slug': 'zo_long_zulag', 'title': 'Zo Long, Zulag', 'description': 'Complete Hub 2 of SoulStorm Brewery.', 'points': 35, 'grade': 'silver', 'category': 'Story', 'order': 9, 'hidden': False},
    'tee_total_chaos': {'slug': 'tee_total_chaos', 'title': 'Tee Total Chaos', 'description': 'Complete Hub 3 and shut down SoulStorm Brewery.', 'points': 55, 'grade': 'gold', 'category': 'Story', 'order': 10, 'hidden': False},
    'abe_knows_the_way': {'slug': 'abe_knows_the_way', 'title': 'Abe Knows the Way', 'description': 'Save 75 Mudokons.', 'points': 35, 'grade': 'silver', 'category': 'Challenges', 'order': 11, 'hidden': False},
    'quarmic_abe': {'slug': 'quarmic_abe', 'title': 'Quarmic Abe', 'description': 'Save 150 Mudokons.', 'points': 55, 'grade': 'gold', 'category': 'Challenges', 'order': 12, 'hidden': False},
    'nine_tenths_of_the_law': {'slug': 'nine_tenths_of_the_law', 'title': 'Nine-Tenths of the Law', 'description': 'Possess everything possible.', 'points': 35, 'grade': 'silver', 'category': 'Challenges', 'order': 13, 'hidden': False},
    'slig_sluggin': {'slug': 'slig_sluggin', 'title': "Slig Sluggin'", 'description': 'Slap a Slig and get away with it.', 'points': 55, 'grade': 'gold', 'category': 'Challenges', 'order': 14, 'hidden': False},
    'not_so_tough_now_are_you': {'slug': 'not_so_tough_now_are_you', 'title': 'Not So Tough Now Are You?', 'description': 'Slap a Glukkon and get away with it.', 'points': 35, 'grade': 'silver', 'category': 'Challenges', 'order': 15, 'hidden': False},
    'give_a_slog_a_bone': {'slug': 'give_a_slog_a_bone', 'title': 'Give a Slog a Bone', 'description': 'Feed a Slog three bones.', 'points': 35, 'grade': 'silver', 'category': 'Challenges', 'order': 16, 'hidden': False},
    'bombs_away': {'slug': 'bombs_away', 'title': 'Bombs Away', 'description': 'While possessing a Flying Slig, drop a bomb on a Slig.', 'points': 35, 'grade': 'silver', 'category': 'Challenges', 'order': 17, 'hidden': False},
    'no_pants_no_gun': {'slug': 'no_pants_no_gun', 'title': 'No Pants No Gun', 'description': 'While possessing a Crawling Slig, find some pants.', 'points': 35, 'grade': 'silver', 'category': 'Challenges', 'order': 18, 'hidden': False},
    'tongue_tied': {'slug': 'tongue_tied', 'title': 'Tongue-Tied', 'description': 'While possessing a Slig, fail a Slig Voice Lock.', 'points': 35, 'grade': 'silver', 'category': 'Challenges', 'order': 19, 'hidden': False},
    'perils_of_the_job': {'slug': 'perils_of_the_job', 'title': 'Perils of the Job', 'description': 'While possessing a Glukkon, order a Slig to fall to its doom.', 'points': 35, 'grade': 'silver', 'category': 'Challenges', 'order': 20, 'hidden': False},
    'your_own_worst_enemy': {'slug': 'your_own_worst_enemy', 'title': 'Your Own Worst Enemy', 'description': 'While possessing a Slig or Glukkon, cause Abe to die.', 'points': 0, 'grade': 'silver', 'category': 'Challenges', 'order': 21, 'hidden': False},
    'auto_toxic_asphyxiation': {'slug': 'auto_toxic_asphyxiation', 'title': 'Auto-Toxic Asphyxiation', 'description': 'Cause Abe to die from his own fart.', 'points': 0, 'grade': 'bronze', 'category': 'Challenges', 'order': 22, 'hidden': False},
    'see_no_evil': {'slug': 'see_no_evil', 'title': 'See No Evil', 'description': 'Cause a Blind Mudokon to fall to its doom.', 'points': 20, 'grade': 'bronze', 'category': 'Challenges', 'order': 23, 'hidden': False},
    'glukkon_brew_is_bad_for_you': {'slug': 'glukkon_brew_is_bad_for_you', 'title': 'Glukkon Brew Is Bad for You', 'description': 'Try to call a drink from the SoulStorm Brew Dispenser in Necrum Mines.', 'points': 20, 'grade': 'bronze', 'category': 'Challenges', 'order': 24, 'hidden': False},
    'the_safest_slig_in_the_business': {'slug': 'the_safest_slig_in_the_business', 'title': 'The Safest Slig in the Business', 'description': 'Tune into M.O.M. News for the first time.', 'points': 20, 'grade': 'bronze', 'category': 'Challenges', 'order': 25, 'hidden': False},
    'good_times': {'slug': 'good_times', 'title': 'Good Times!', 'description': 'Stand in front of the RuptureFarms terminal exit in the Main Lobby.', 'points': 20, 'grade': 'bronze', 'category': 'Challenges', 'order': 26, 'hidden': False},
    'weird_science': {'slug': 'weird_science', 'title': 'Weird Science', 'description': 'Stand in front of the Vykkers Lab terminal exit in the Main Lobby.', 'points': 20, 'grade': 'bronze', 'category': 'Challenges', 'order': 27, 'hidden': False},
    'just_smile_and_wave_abe': {'slug': 'just_smile_and_wave_abe', 'title': 'Just Smile and Wave Abe', 'description': 'Say hello to a Greeter.', 'points': 20, 'grade': 'bronze', 'category': 'Challenges', 'order': 28, 'hidden': False},
    'respect_the_grind': {'slug': 'respect_the_grind', 'title': 'Respect the Grind', 'description': 'Cause Abe to die from a Mine Drill.', 'points': 0, 'grade': 'bronze', 'category': 'Challenges', 'order': 29, 'hidden': False},
    'shocking_scenes': {'slug': 'shocking_scenes', 'title': 'Shocking Scenes', 'description': 'Cause Abe to die from an Electric Wall.', 'points': 0, 'grade': 'bronze', 'category': 'Challenges', 'order': 30, 'hidden': False},
    'cannonball': {'slug': 'cannonball', 'title': 'Cannonball!', 'description': 'Cause Abe to fall to his doom.', 'points': 0, 'grade': 'bronze', 'category': 'Challenges', 'order': 31, 'hidden': False},
    'ancient_power': {'slug': 'ancient_power', 'title': 'Ancient Power', 'description': 'Call on the power of the Shrykull.', 'points': 55, 'grade': 'gold', 'category': 'Challenges', 'order': 32, 'hidden': False},
    'victorious_secret': {'slug': 'victorious_secret', 'title': 'Victorious Secret', 'description': 'Find any secret in the game.', 'points': 55, 'grade': 'gold', 'category': 'Challenges', 'order': 33, 'hidden': False},
}
SAVE_SIZES: dict[int, int] = {2: 16, 9: 12, 11: 60, 25: 8, 26: 128, 30: 20, 45: 60, 50: 180, 54: 172, 55: 16, 57: 16, 60: 4, 61: 24, 64: 80, 65: 60, 67: 144, 69: 216, 78: 28, 81: 136, 84: 60, 89: 104, 96: 120, 99: 8, 102: 4, 104: 40, 105: 56, 112: 160, 113: 16, 122: 8, 125: 164, 126: 120, 129: 44, 136: 16, 142: 12, 143: 24, 148: 16}
SECRET_TRIGGERS: dict[tuple[int, int], tuple] = {
    (1, 1): ((650, 1120, 751, 1144), (1025, 1640, 1126, 1664)),
    (1, 2): ((700, 860, 752, 884), (1350, 1620, 1492, 1644), (3446, 2166, 3588, 2268)),
    (1, 4): ((1700, 620, 1776, 644), (3250, 960, 3326, 984), (2200, 1220, 2276, 1244), (2350, 1220, 2426, 1244)),
    (1, 5): ((2633, 410, 2743, 466), (3000, 440, 3075, 464)),
    (1, 7): ((676, 960, 752, 984),),
    (1, 12): ((2625, 440, 2700, 464),),
    (2, 2): ((1125, 1580, 1224, 1660),),
    (2, 5): ((675, 440, 725, 464),),
    (3, 3): ((2250, 1179, 2325, 1199),),
    (3, 12): ((750, 1200, 829, 1224),),
    (3, 15): ((1150, 338, 1226, 362),),
    (4, 2): ((195, 560, 234, 572),),
    (4, 7): ((400, 580, 476, 622),),
    (4, 8): ((274, 818, 326, 880),),
    (5, 1): ((1341, 674, 1458, 724),),
    (5, 2): ((2025, 300, 2088, 341), (1349, 1859, 1455, 1922)),
    (5, 4): ((1150, 580, 1250, 620),),
    (6, 5): ((2250, 1560, 2601, 1820),),
    (6, 14): ((1142, 1633, 1464, 1787),),
    (8, 3): ((993, 781, 1087, 898),),
    (8, 4): ((2675, 577, 2951, 601),),
    (8, 7): ((151, 299, 225, 363), (2630, 1189, 2706, 1253)),
    (9, 15): ((575, 367, 599, 391),),
    (9, 18): ((1325, 560, 1427, 584),),
    (9, 20): ((375, 437, 526, 461),),
}
INVISIBLE_ZONES: dict[tuple[int, int], tuple] = {
    (1, 1): ((1051, 1301, 1128, 1401), (1125, 1300, 1226, 1400), (1401, 1305, 1502, 1405), (1499, 1302, 1559, 1402), (2150, 1301, 2281, 1401), (1846, 1300, 1938, 1400), (2223, 1301, 2350, 1401), (2513, 1300, 2643, 1400), (2591, 1300, 2727, 1401), (2939, 1300, 3027, 1401), (3259, 1300, 3388, 1400), (2972, 1300, 3125, 1402), (3450, 1302, 3576, 1402), (3325, 1300, 3477, 1401)),
    (1, 5): ((2575, 520, 2642, 761), (2607, 520, 2692, 761), (2950, 520, 3017, 761)),
    (1, 6): ((874, 516, 949, 632), (1250, 779, 1325, 887), (2143, 1160, 2231, 1242)),
    (1, 7): ((1112, 519, 1213, 651), (1787, 519, 1875, 658)),
    (1, 8): ((0, 780, 101, 880), (276, 785, 377, 885), (374, 782, 434, 882), (1025, 781, 1156, 881), (721, 780, 813, 880), (1098, 781, 1225, 881), (1388, 780, 1518, 880), (1466, 780, 1602, 881), (1814, 780, 1902, 881), (2134, 780, 2263, 880), (1847, 780, 2000, 882), (2325, 782, 2451, 882), (2200, 780, 2352, 881)),
    (1, 10): ((700, 520, 801, 604),),
    (1, 12): ((2200, 520, 2267, 761), (2250, 520, 2317, 761), (2575, 520, 2642, 761)),
    (2, 5): ((2813, 460, 2863, 520), (2913, 460, 2963, 520), (2650, 380, 2713, 480)),
    (5, 1): ((2336, 880, 2392, 987), (2432, 880, 2494, 988), (2556, 880, 2650, 993), (2591, 880, 2671, 988), (2711, 880, 2762, 987)),
    (5, 2): ((1712, 361, 1763, 469), (1562, 360, 1613, 468), (1532, 260, 1593, 368), (1811, 260, 1897, 368), (1850, 260, 1936, 368)),
    (5, 7): ((642, 520, 709, 601), (639, 601, 707, 704)),
    (5, 9): ((688, 378, 773, 463), (605, 374, 668, 461), (988, 339, 1143, 476), (720, 378, 818, 459), (833, 379, 891, 463)),
    (5, 11): ((1589, 1299, 1662, 1515), (1710, 1315, 1763, 1513), (1504, 1302, 1651, 1403), (1813, 1416, 1886, 1505), (1853, 1415, 1963, 1503)),
    (5, 12): ((639, 261, 706, 342), (641, 340, 709, 443)),
    (6, 1): ((1936, 938, 2000, 1098), (237, 1158, 284, 1264), (25, 1120, 139, 1247), (211, 1200, 288, 1243), (288, 1158, 400, 1275), (349, 1178, 461, 1248), (350, 1180, 467, 1245), (535, 1183, 612, 1248), (1536, 1714, 1614, 1762), (1475, 1560, 1578, 1780)),
    (6, 5): ((2662, 2098, 2713, 2186), (2983, 2097, 3088, 2190)),
    (6, 7): ((635, 100, 775, 205), (501, 104, 576, 205), (635, 0, 763, 105), (500, 0, 573, 101), (725, 0, 837, 105)),
    (6, 9): ((1100, 258, 1212, 342), (1308, 262, 1493, 476)),
    (6, 11): ((1281, 769, 1526, 841),),
    (6, 14): ((1737, 1045, 1895, 1141), (1434, 1340, 1512, 1404), (1637, 1418, 1709, 1500), (1412, 1540, 1469, 1661), (1387, 1653, 1434, 1787)),
    (6, 15): ((237, 620, 288, 721), (512, 521, 562, 621)),
    (8, 2): ((916, 330, 1108, 441), (1065, 360, 1179, 440), (1427, 350, 1539, 440), (1210, 331, 1373, 442), (1795, 325, 1869, 439), (1616, 350, 1719, 440), (1457, 340, 1552, 440)),
    (8, 7): ((1069, 1037, 1141, 1155), (1009, 1037, 1063, 1151), (937, 1039, 990, 1148), (747, 1038, 899, 1156), (1093, 1038, 1182, 1153), (1417, 1039, 1499, 1150)),
    (9, 1): ((719, 359, 835, 483), (984, 361, 1070, 511), (1162, 359, 1212, 487), (1424, 359, 1604, 501), (1850, 358, 1996, 498), (2226, 358, 2418, 496)),
    (9, 7): ((344, 359, 460, 483), (609, 361, 695, 511), (787, 359, 837, 487), (1049, 359, 1229, 501), (1475, 358, 1621, 498), (1851, 358, 2043, 496)),
    (9, 11): ((975, 420, 1126, 501), (1100, 420, 1176, 501), (700, 780, 762, 880), (1063, 880, 1125, 980), (725, 780, 788, 880), (1100, 880, 1163, 980), (1437, 880, 1499, 980), (1475, 880, 1726, 980)),
    (9, 14): ((1800, 380, 1900, 501), (1633, 359, 1743, 479)),
    (9, 15): ((500, 340, 563, 475), (825, 380, 901, 460), (1200, 380, 1275, 460), (1350, 380, 1426, 460)),
    (9, 17): ((388, 340, 512, 462), (400, 626, 513, 726), (1285, 1400, 1337, 1506), (638, 1661, 688, 1761), (513, 1661, 565, 1761)),
    (9, 19): ((1869, 256, 2028, 345), (2073, 260, 2118, 308), (2012, 256, 2061, 311), (2120, 257, 2165, 341)),
    (9, 27): ((325, 0, 387, 100), (688, 100, 750, 200), (350, 0, 413, 100), (725, 100, 788, 200), (1062, 100, 1124, 200), (1100, 100, 1351, 200)),
}
SECRET_PATHS = frozenset({(1, 7), (3, 14), (3, 15), (9, 15)})

VA = {
    "map": 0x5C3030,
    "switches": 0x5C1A28,
    "frame": 0x5C1B84,
    "abe": 0x5C1B68,
    "controlled": 0x5C1B8C,
    "rescued": 0x5C1BC2,
    "killed": 0x5C1BC0,
    "bonewerkz": 0x5C1C02,
    "barracks": 0x5C1C04,
    "feeco": 0x5C1C06,
    "attract": 0x5C1BA0,
    "loading": 0x5C1B96,
    "objects": 0xBB47C4,
    "music": 0x5C3020,
    "gamespeak": 0x5BC11C,
    "quicksave": 0xBAF7F8,
}
ABE_VTABLE = 0x5457BC
SECURITY_DOOR_VTABLE = 0x547028

BONE, BULLET, CRAWLING, DRILL, ELECTRIC = 11, 15, 26, 30, 39
FART, FLYING, ENDER, GREETER, GRENADE = 45, 54, 57, 64, 65
GLUKKON, ABE, MUSIC_TRIGGER, PARAMITE = 67, 69, 94, 96
EXPLOSION, MUDOKON, SCRAB, SHRYKULL = 109, 110, 112, 121
SLIG, SLOG, ELECTROCUTE = 125, 126, 150

POSSESSABLE = {
    SLIG: "slig", FLYING: "flying_slig", CRAWLING: "crawling_slig",
    GLUKKON: "glukkon", SCRAB: "scrab", PARAMITE: "paramite",
}
SAVED_POSSESSION = {
    SLIG: (0x40, 0xFF), CRAWLING: (0x40, 0xFF), FLYING: (0x3A, 0x01),
    GLUKKON: (0x40, 0xFF), SCRAB: (0x40, 0xFF), PARAMITE: (0x76, 0x01),
}
ALIVE_TYPES = {CRAWLING, FLYING, GLUKKON, ABE, GREETER, PARAMITE, MUDOKON, SCRAB, SLIG, SLOG}
READ_SIZES = {
    BONE: 0xD8, BULLET: 0x48, CRAWLING: 0x1E8, DRILL: 0xFC, ELECTRIC: 0xD8,
    FART: 0x128, FLYING: 0x118, ENDER: 0x28, GREETER: 0x118, GRENADE: 0x13C,
    GLUKKON: 0x118, ABE: 0x1B0, MUSIC_TRIGGER: 0x34, PARAMITE: 0x118,
    EXPLOSION: 0xD8, MUDOKON: 0x190, SCRAB: 0x118, SHRYKULL: 0x10,
    SLIG: 0x218, SLOG: 0x160, ELECTROCUTE: 0x40,
}

LEVELS = {
    0: "Menu", 1: "Necrum Mines", 2: "Necrum", 3: "Mudomo Vaults",
    4: "Mudanchee Vaults", 5: "FeeCo Depot", 6: "Slig Barracks",
    7: "Mudanchee Vaults Ender", 8: "Bonewerkz", 9: "SoulStorm Brewery",
    10: "Brewery Boiler Room", 11: "Mudomo Vaults Ender",
    12: "FeeCo Depot Ender", 13: "Slig Barracks Ender",
    14: "Bonewerkz Ender", 16: "Credits",
}
SHARED = {7: 4, 11: 3, 12: 5, 13: 6, 14: 8}
LATER = frozenset({5, 6, 8, 9, 10, 12, 13, 14})
HUB2 = frozenset({3, 5, 6, 10, 17, 21, 24})
HUB3 = frozenset({4, 9, 11, 15, 20, 25})
LOBBY = {
    "good_times": {"camera": 6, "x": (1305, 1375), "y": 1240},
    "weird_science": {"camera": 10, "x": (1785, 1850), "y": 1760},
}


def _u(b: bytes, fmt: str, off: int):
    return struct.unpack_from("<" + fmt, b, off)[0]


def _world(b: bytes, o: int) -> dict[str, Any]:
    return {
        "frame": _u(b, "i", o),
        "level": _u(b, "h", o + 4),
        "path": _u(b, "h", o + 6),
        "camera": _u(b, "h", o + 8),
        "rescued": _u(b, "h", o + 0x12),
        "killed": _u(b, "h", o + 0x14),
        "bonewerkz": _u(b, "h", o + 0x32),
        "barracks": _u(b, "h", o + 0x34),
        "feeco": _u(b, "h", o + 0x36),
    }


def _saved_abe(b: bytes, o: int) -> dict[str, Any]:
    return {
        "x": _u(b, "i", o + 4) >> 16,
        "y": _u(b, "i", o + 8) >> 16,
        "path": _u(b, "H", o + 0x14),
        "level": _u(b, "h", o + 0x16),
        "scale": _u(b, "i", o + 0x18) / 65536,
        "motion": _u(b, "H", o + 0x26),
        "health": _u(b, "i", o + 0x30) / 65536,
        "controlled": bool(_u(b, "b", o + 0x44)),
        "hand_stone": _u(b, "i", o + 0xA8),
        "fmv": _u(b, "H", o + 0xAC),
        "flags": _u(b, "H", o + 0xD4),
    }


def parse_save_bytes(data: bytes) -> dict[str, Any]:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("save data must be bytes")
    b = bytes(data)
    if len(b) != SAVE_SIZE:
        raise ValueError(f"expected 8192-byte Exoddus save, got {len(b)} bytes")
    w = _world(b, 0x204)
    if not 1 <= w["level"] <= 14:
        raise ValueError(f"invalid gameplay level {w['level']}")
    if w["path"] < 1 or w["camera"] < 0:
        raise ValueError("invalid path or camera")
    if not (0 <= w["rescued"] <= 1000 and 0 <= w["killed"] <= 1000):
        raise ValueError("implausible Mudokon counters")
    objects = []
    o = 0x55C
    while True:
        if o + 4 > len(b):
            raise ValueError("missing object terminator")
        if b[o:o + 4] == b"\0" * 4:
            break
        typ = _u(b, "H", o)
        size = SAVE_SIZES.get(typ)
        if size is None:
            raise ValueError(f"unknown object type {typ} at {o:#x}")
        if o + size > len(b):
            raise ValueError(f"truncated object type {typ} at {o:#x}")
        objects.append({"type": typ, "offset": o, "data": b[o:o + size]})
        o += size
    abes = [x for x in objects if x["type"] == ABE]
    if len(abes) != 1:
        raise ValueError(f"expected one Abe record, found {len(abes)}")
    a = _saved_abe(b, abes[0]["offset"])
    possessed = []
    for obj in objects:
        spec = SAVED_POSSESSION.get(obj["type"])
        if spec and obj["data"][spec[0]] & spec[1]:
            possessed.append(POSSESSABLE[obj["type"]])
    ending = 0
    for obj in objects:
        if obj["type"] == ENDER:
            ending = _u(obj["data"], "h", 0xC)
    rw = _world(b, 0x244)
    ra = _saved_abe(b, 0x284)
    state = dict(w)
    state.update({
        "abe": a,
        "abe_offset": abes[0]["offset"],
        "flags": a["flags"],
        "restart": rw,
        "restart_flags": ra["flags"] if _u(b, "H", 0x284) == ABE else 0,
        "switches": list(struct.unpack_from("<256b", b, 0x45C)),
        "possessed": possessed,
        "ending": ending,
        "sha256": hashlib.sha256(b).hexdigest(),
        "object_count": len(objects),
    })
    return state


def _hub(level: int, path: int) -> int:
    if level == 10:
        return 4
    if level == 9:
        if path in HUB3:
            return 3
        if path in HUB2:
            return 2
    return 0


def evaluate_state(s: dict[str, Any]) -> set[str]:
    """Evaluate conditions visible in a single save or live snapshot."""
    out: set[str] = set()
    level, path, cam = s["level"], s["path"], s["camera"]
    a = s["abe"]
    flags = s.get("flags", 0)
    rw = s.get("restart") or {}
    rl, rp = rw.get("level", 0), rw.get("path", 0)
    rf = s.get("restart_flags", 0)
    later = level in LATER or rl in LATER

    if 2 <= level <= 14 or (level == 1 and (2 <= rl <= 14 or flags & 0x6800)):
        out.add("thirst_quencher")

    mudanchee = bool((flags | rf) & 0x2800) or later or (
        rl == 7 and level not in (4, 7))
    mudomo = bool((flags | rf) & 0x4800) or later or (
        rl == 11 and level not in (3, 11))
    if mudanchee:
        out.add("scrab_wrangler")
    if mudomo:
        out.add("passing_paramites")
    if level in (3, 4, 7, 11) or rl in (3, 4, 7, 11) or mudanchee or mudomo:
        out.add("buried_history")

    hub = max(_hub(level, path), _hub(rl, rp))
    if s.get("barracks") or hub:
        out.add("driving_dripik")
    if s.get("bonewerkz") or hub:
        out.add("framing_phleg")
    if s.get("feeco") or hub:
        out.add("feeco_is_deleto")
    if hub >= 2:
        out.add("like_rupturefarms_all_over")
    if hub >= 3:
        out.add("zo_long_zulag")
    if level == 10 and s.get("ending") in (3, 4, 5, 6):
        out.add("tee_total_chaos")

    if s["rescued"] >= 75:
        out.add("abe_knows_the_way")
    if s["rescued"] >= 150:
        out.add("quarmic_abe")

    if set(POSSESSABLE.values()) <= set(s.get("possessed", [])):
        out.add("nine_tenths_of_the_law")

    alive = a["health"] > 0
    same = a["level"] == level and a["path"] == path
    if alive and same and (level, path, cam) == (1, 2, 10) and a["motion"] in (89, 90) \
            and abs(a["x"] - 564) <= 100 and abs(a["y"] - 724) <= 100:
        out.add("glukkon_brew_is_bad_for_you")

    sw = s.get("switches") or []
    news = (
        (level in (5, 12) and a["hand_stone"] == 27 and a["fmv"] == 3)
        or (level == 5 and len(sw) > 201 and sw[201] == 1)
        or (level == 5 and (path != 1 or (cam != 1 and same and a["x"] > 1450)))
        or level in LATER - {5, 12}
        or level == 12
    )
    if news:
        out.add("the_safest_slig_in_the_business")

    if alive and same and a["controlled"] and a["scale"] >= 0.75 and a["motion"] == 0:
        for slug, box in LOBBY.items():
            if (level, path, cam) == (5, 2, box["camera"]) \
                    and box["x"][0] <= a["x"] <= box["x"][1] \
                    and abs(a["y"] - box["y"]) <= 12:
                out.add(slug)

    if alive and a["motion"] in (119, 120):
        out.add("ancient_power")

    if alive:
        if (level, path) in SECRET_PATHS:
            out.add("victorious_secret")
        pos = s.get("controlled_position")
        if pos is None and a["controlled"] and same:
            pos = (a["x"], a["y"])
        if pos is not None:
            for x1, y1, x2, y2 in SECRET_TRIGGERS.get((SHARED.get(level, level), path), ()):
                if x1 <= pos[0] <= x2 and y1 <= pos[1] <= y2:
                    out.add("victorious_secret")
    return out


def _valid_ptr(addr: int | None) -> bool:
    return addr is not None and 0x00010000 <= addr < 0xFFFE0000


class ExoddusMemoryBackend:
    def read_bytes(self, addr: int, size: int) -> bytes | None:
        raise NotImplementedError

    def module_base(self) -> int:
        return PREFERRED_IMAGE_BASE

    def close(self) -> None:
        pass

    @property
    def attached(self) -> bool:
        return True


class WindowsExoddusMemoryBackend(ExoddusMemoryBackend):
    """Strictly read-only Windows backend (access mask 0x0410)."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)
        self.handle: int | None = None
        self._base = PREFERRED_IMAGE_BASE
        self.exe_path = None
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
        base = _find_module_base(self.pid, "exoddus.exe", self)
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


def _find_exoddus_pid() -> int | None:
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
            if str(pe.szExeFile).lower() == "exoddus.exe":
                return int(pe.th32ProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return None


def _find_module_base(pid: int, module_name: str, owner=None) -> int | None:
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
                if owner is not None:
                    owner.exe_path = str(me.szExePath)
                return int(me.modBaseAddr or 0) or None
            ok = k32.Module32NextW(snap, ctypes.byref(me))
    finally:
        k32.CloseHandle(snap)
    return None


class ExoddusMemoryPoller:
    def __init__(self, backend: ExoddusMemoryBackend | None = None) -> None:
        self.backend = backend
        self._injected = backend is not None
        self.last_error = ""

    def close(self) -> None:
        if self.backend is not None:
            self.backend.close()
        if not self._injected:
            self.backend = None

    def _ensure_backend(self) -> ExoddusMemoryBackend | None:
        if self._injected:
            return self.backend
        if self.backend is not None:
            if self.backend.attached and self.backend.read_bytes(self.backend.module_base(), 2) == b"MZ":
                return self.backend
            self.close()
        pid = _find_exoddus_pid()
        if pid is None:
            return None
        be = WindowsExoddusMemoryBackend(pid)
        if not be.attached:
            be.close()
            return None
        self.backend = be
        return be


    def read_snapshot(self) -> dict[str, Any] | None:
        be = self._ensure_backend()
        if be is None:
            return None
        delta = be.module_base() - PREFERRED_IMAGE_BASE

        def read(addr: int, size: int) -> bytes | None:
            if not _valid_ptr(addr):
                return None
            return be.read_bytes(addr, size)

        def val(addr: int, fmt: str = "I", default=0):
            b = read(addr, struct.calcsize("<" + fmt))
            return default if b is None else _u(b, fmt, 0)

        def g(name: str, fmt: str = "I", default=0):
            return val(VA[name] + delta, fmt, default)

        try:
            if g("attract", "H"):
                return {"inactive": "attract"}
            if g("loading", "h"):
                return None
            mp = read(VA["map"] + delta, 0x14)
            if mp is None:
                return None
            level, path, cam = struct.unpack_from("<hhh", mp, 0)
            if level == 0:
                return {"inactive": "menu"}
            if level == 16:
                return {"inactive": "credits"}
            if not 1 <= level <= 14 or path < 1 or cam < 0:
                return None

            ap = g("abe")
            ab = read(ap, READ_SIZES[ABE])
            if ab is None:
                return None
            if _u(ab, "I", 0) != ABE_VTABLE + delta or _u(ab, "H", 4) != ABE:
                self.last_error = "unsupported or invalid Abe object"
                return None

            cp = g("controlled")
            lp = g("objects")
            arr = read(lp, 8)
            if arr is None:
                return None
            data_ptr, count = struct.unpack_from("<Ih", arr, 0)
            if not 0 <= count <= 4096:
                return None
            ptrs = []
            if count:
                raw = read(data_ptr, count * 4)
                if raw is None:
                    return None
                ptrs = list(struct.unpack("<" + "I" * count, raw))

            objects: dict[int, dict[str, Any]] = {}
            for ptr in ptrs:
                base = read(ptr, 0x10)
                if base is None:
                    continue
                vt, typ, bf, oid, pid = struct.unpack_from("<IHHii", base, 0)
                security = vt == SECURITY_DOOR_VTABLE + delta
                if typ not in READ_SIZES and not security:
                    continue
                size = 0xFC if security else READ_SIZES[typ]
                b = read(ptr, size)
                if b is None:
                    continue
                o = {
                    "ptr": ptr, "type": typ, "id": oid, "persistent": pid,
                    "base_flags": bf, "security": security,
                }
                if typ in ALIVE_TYPES or typ in (BONE, DRILL, ELECTRIC, FART, GRENADE, EXPLOSION):
                    o.update({
                        "x": _u(b, "i", 0xB8) >> 16,
                        "y": _u(b, "i", 0xBC) >> 16,
                        "path": _u(b, "h", 0xC0),
                        "level": _u(b, "h", 0xC2),
                        "scale": _u(b, "i", 0xCC) / 65536,
                        "layer": _u(b, "h", 0xD6),
                    })
                if typ in ALIVE_TYPES:
                    o.update({
                        "motion": _u(b, "h", 0x106),
                        "health": _u(b, "i", 0x10C) / 65536,
                        "flags": _u(b, "H", 0x114),
                    })
                if security:
                    o["door_state"] = _u(b, "h", 0xF8)
                elif typ == CRAWLING:
                    o["transformed"] = _u(b, "i", 0x1D8)
                    tlv = _u(b, "I", 0x1E4)
                    o["locker"] = val(tlv + 4, "i", 0) if _valid_ptr(tlv) else 0
                elif typ == SLIG:
                    o["brain"] = _u(b, "I", 0x154)
                    o["glukkon"] = _u(b, "i", 0x208)
                    o["follow"] = bool(_u(b, "H", 0x216) & 1)
                elif typ == SLOG:
                    o["slog_state"] = _u(b, "h", 0x122)
                    o["bone"] = _u(b, "i", 0x15C)
                    o["tlv"] = _u(b, "i", 0x12C)
                elif typ == MUDOKON:
                    mf = _u(b, "H", 0x16A)
                    o["blind"] = bool(mf & 8)
                    o["following"] = bool(mf & 0x10)
                    o["brain"] = _u(b, "H", 0x18E)
                    o["tlv"] = _u(b, "i", 0x118)
                elif typ == GRENADE:
                    o["explosion"] = _u(b, "i", 0x11C)
                    o["owner"] = _u(b, "I", 0x138)
                elif typ == FART:
                    o["blew"] = bool(_u(b, "h", 0x118))
                elif typ == BULLET:
                    o["parent"] = _u(b, "I", 0x40)
                    o["x"] = _u(b, "i", 0x28) >> 16
                    o["y"] = _u(b, "i", 0x2C) >> 16
                elif typ == ENDER:
                    o["ending"] = _u(b, "h", 0x24)
                elif typ == MUSIC_TRIGGER:
                    o["music_flags"] = _u(b, "H", 0x24)
                    o["music"] = _u(b, "h", 0x26)
                elif typ == ELECTROCUTE:
                    o["target"] = _u(b, "i", 0x20)
                    o["kill"] = _u(b, "h", 0x2C)
                    o["extra"] = _u(b, "h", 0x3C)
                elif typ == DRILL:
                    o["width"] = _u(b, "h", 0xF6)
                objects[ptr] = o

            aflags = _u(ab, "H", 0x1AC)
            flags = 0
            if aflags & 0x4000:
                flags |= 0x800
            if aflags & 0x8000:
                flags |= 0x2000
            if _u(ab, "H", 0x1AE) & 1:
                flags |= 0x4000
            a = {
                "ptr": ap, "id": _u(ab, "i", 8),
                "x": _u(ab, "i", 0xB8) >> 16,
                "y": _u(ab, "i", 0xBC) >> 16,
                "path": _u(ab, "h", 0xC0),
                "level": _u(ab, "h", 0xC2),
                "scale": _u(ab, "i", 0xCC) / 65536,
                "layer": _u(ab, "h", 0xD6),
                "motion": _u(ab, "h", 0x106),
                "health": _u(ab, "i", 0x10C) / 65536,
                "flags": _u(ab, "H", 0x114),
                "red": _u(ab, "h", 0xD0),
                "green": _u(ab, "h", 0xD2),
                "blue": _u(ab, "h", 0xD4),
                "controlled": cp == ap,
                "hand_stone": _u(ab, "i", 0x180),
                "fmv": _u(ab, "h", 0x184),
            }
            rescued, killed = g("rescued", "h"), g("killed", "h")
            if not (0 <= rescued <= 1000 and 0 <= killed <= 1000):
                return None
            controlled = objects.get(cp)
            possessed = []
            if controlled and cp != ap and controlled["type"] in POSSESSABLE and controlled.get("health", 0) > 0:
                possessed.append(POSSESSABLE[controlled["type"]])

            speech = None
            gp = g("gamespeak")
            gb = read(gp, 0x4C) if _valid_ptr(gp) else None
            if gb is not None:
                speech = {
                    "event": _u(gb, "h", 0x20),
                    "frame": _u(gb, "I", 0x24),
                    "index": _u(gb, "i", 0x28),
                    "buffer": list(struct.unpack_from("<32b", gb, 0x2C)),
                }
            music = 0
            musicp = g("music")
            if _valid_ptr(musicp):
                music = val(musicp + 0x42, "h")

            restart_raw = read(VA["quicksave"] + delta + 0x244, 0x40)
            restart = _world(restart_raw, 0) if restart_raw else {}
            if not 1 <= restart.get("level", 0) <= 14:
                restart = {}

            # Reject a snapshot if the game changed maps or replaced Abe mid-read.
            mp2 = read(VA["map"] + delta, 6)
            if mp2 is None or struct.unpack("<hhh", mp2) != (level, path, cam) or g("abe") != ap:
                return None

            ending = next((o["ending"] for o in objects.values() if o["type"] == ENDER), 0)
            s = {
                "level": level, "path": path, "camera": cam,
                "next_level": _u(mp, "h", 0xA),
                "frame": g("frame", "I"),
                "rescued": rescued, "killed": killed,
                "bonewerkz": g("bonewerkz", "h"),
                "barracks": g("barracks", "h"),
                "feeco": g("feeco", "h"),
                "abe": a, "flags": flags, "restart": restart, "restart_flags": 0,
                "switches": list(struct.unpack("<256b", read(VA["switches"] + delta, 256) or bytes(256))),
                "possessed": possessed, "controlled": cp,
                "objects": objects, "speech": speech, "music": music,
                "ending": ending, "delta": delta,
            }
            if controlled and "x" in controlled and controlled.get("level") == level and controlled.get("path") == path:
                s["controlled_position"] = (controlled["x"], controlled["y"])
            self.last_error = ""
            return s
        except (OSError, ValueError, struct.error, TypeError) as exc:
            self.last_error = str(exc)
            return None


def _key(o: dict[str, Any]) -> tuple[int, int]:
    return (o["type"], o["id"])


def _near(a: dict[str, Any], b: dict[str, Any], dx: float, dy: float) -> bool:
    if "x" not in a or "x" not in b:
        return False
    if a.get("level") != b.get("level") or a.get("path") != b.get("path"):
        return False
    return abs(a["x"] - b["x"]) <= dx and abs(a["y"] - b["y"]) <= dy


def _default_state() -> dict[str, Any]:
    return {
        "version": 1,
        "unlocked": [],
        "possessed": [],
        "counters": {
            "possessions": 0, "farts": 0, "evil_farts": 0, "deaths": 0,
            "glukkons_possessed": 0, "sligs_possessed": 0,
            "sligs_killed": 0, "bones_fed": 0, "endings": 0,
        },
        "slog_bones": {},
        "endings_seen": [],
    }


class ExoddusTracker:
    """Combines snapshots into persistent progress and detects transient events."""

    def __init__(self, state: dict[str, Any] | None = None, clock=time.monotonic):
        self.state = _default_state()
        if isinstance(state, dict):
            for k, default in self.state.items():
                if k in state and isinstance(state[k], type(default)):
                    self.state[k] = state[k]
            for k, v in _default_state()["counters"].items():
                self.state["counters"].setdefault(k, v)
        self.clock = clock
        self.dirty = False
        self.prev: dict[str, Any] | None = None
        self.reset_transient()

    def reset_transient(self) -> None:
        self.slaps: dict[str, dict[str, Any]] = {}
        self.punch_at = -100.0
        self.punch_hidden = False
        self.grenades: dict[int, dict[str, Any]] = {}
        self.explosions: list[dict[str, Any]] = []
        self.farts: dict[int, dict[str, Any]] = {}
        self.bullets: dict[int, float] = {}
        self.player_bullet_at = -100.0
        self.followers: dict[tuple[int, int], dict[str, Any]] = {}
        self.blind: set[tuple[int, int]] = set()
        self.eating: dict[tuple[int, int], dict[str, Any]] = {}
        self.crawler: dict[str, Any] | None = None
        self.last_control: dict[str, Any] | None = None
        self.last_control_at = -100.0
        self.death_handled = False
        self.ending_handled = False
        self.hazards: list[dict[str, Any]] = []

    def count(self, name: str, n: int = 1) -> None:
        self.state["counters"][name] = self.state["counters"].get(name, 0) + n
        self.dirty = True

    def add(self, slugs) -> None:
        unlocked = set(self.state["unlocked"])
        before = len(unlocked)
        unlocked.update(s for s in slugs if s in CATALOG)
        required = set(CATALOG) - {PLATINUM}
        if required <= unlocked:
            unlocked.add(PLATINUM)
        if len(unlocked) != before:
            self.state["unlocked"] = [s for s in CATALOG if s in unlocked]
            self.dirty = True

    def add_possessions(self, kinds) -> None:
        known = set(self.state["possessed"])
        new = set(kinds) & set(POSSESSABLE.values())
        if not new <= known:
            known.update(new)
            self.state["possessed"] = sorted(known)
            self.dirty = True
        if set(POSSESSABLE.values()) <= known:
            self.add(["nine_tenths_of_the_law"])

    def process_save(self, s: dict[str, Any]) -> None:
        self.add(evaluate_state(s))
        self.add_possessions(s.get("possessed", []))

    def _hidden(self, a: dict[str, Any], s: dict[str, Any]) -> bool:
        if a["flags"] & 0x80:
            return True
        # Approximate Abe's bounding box; the game requires the whole box to be hidden.
        half = 12 * (a.get("scale") or 1)
        height = 50 * (a.get("scale") or 1)
        left, right = a["x"] - half, a["x"] + half
        top, bottom = a["y"] - height, a["y"]
        for x1, y1, x2, y2 in INVISIBLE_ZONES.get((SHARED.get(s["level"], s["level"]), s["path"]), ()):
            if x1 <= left and right <= x2 and y1 <= top and bottom <= y2:
                return True
        return False

    def process_live(self, s: dict[str, Any]) -> None:
        now = self.clock()
        if s.get("inactive"):
            if s["inactive"] == "credits" and self.prev and self.prev.get("level") == 10:
                if self.prev.get("ending") in (2, 3, 4, 5, 6) or self.ending_handled:
                    self.add(["tee_total_chaos"])
            self.prev = None
            self.reset_transient()
            return

        prev = self.prev
        a = s["abe"]
        if prev is not None:
            restored = bool(a["flags"] & 0x100)
            if s["frame"] < prev["frame"] or a["id"] != prev["abe"]["id"] or restored:
                prev = None
                self.reset_transient()
        loc = (s["level"], s["path"])
        screen = (s["level"], s["path"], s["camera"])
        same_path = prev is not None and (prev["level"], prev["path"]) == loc
        if prev is not None and not same_path:
            # Keep pending slaps so escaping through a door still counts.
            slaps = self.slaps
            self.reset_transient()
            self.slaps = slaps

        objs = s["objects"]
        by_key = {_key(o): o for o in objs.values()}
        old = {_key(o): o for o in prev["objects"].values()} if prev else {}
        old_ptrs = prev["objects"] if prev else {}
        alive = a["health"] > 0 and not (a["flags"] & 0x40) and a["motion"] not in (56, 84)
        ctrl = objs.get(s["controlled"])
        ct = ctrl["type"] if ctrl else None

        self.add(evaluate_state(s))
        self.add_possessions(s["possessed"])

        if prev is not None:
            if ct in POSSESSABLE and (s["controlled"] != prev["controlled"] or
                                      ctrl["id"] != old_ptrs.get(s["controlled"], {}).get("id")):
                self.count("possessions")
                if ct == GLUKKON:
                    self.count("glukkons_possessed")
                if ct in (SLIG, FLYING, CRAWLING):
                    self.count("sligs_possessed")
            if a["motion"] == 10 and prev["abe"]["motion"] != 10:
                self.count("farts")

        # Ending and Shrykull.
        if s["level"] == 10 and s.get("ending") in (3, 4, 5, 6):
            if not self.ending_handled:
                self.ending_handled = True
                self.count("endings")
                name = {3: "bad", 4: "good", 5: "perfect", 6: "perfect"}[s["ending"]]
                if name not in self.state["endings_seen"]:
                    self.state["endings_seen"].append(name)
                    self.dirty = True
        else:
            if s["level"] != 10:
                self.ending_handled = False

        if alive and any(o["type"] == SHRYKULL and not (o["base_flags"] & 4) for o in objs.values()):
            self.add(["ancient_power"])

        if alive:
            if s.get("music") in (12, 13):
                self.add(["victorious_secret"])
            for o in objs.values():
                if o["type"] == MUSIC_TRIGGER and o["music"] in (12, 13) and o["music_flags"] & 2:
                    self.add(["victorious_secret"])

        # Remember projectiles and explosions, including ones that vanish between polls.
        for o in objs.values():
            if o["type"] == GRENADE:
                owner = objs.get(o["owner"]) or old_ptrs.get(o["owner"])
                gr = self.grenades.get(o["id"])
                if gr is None:
                    player = bool(owner and owner["ptr"] == s["controlled"] and owner["type"] in (SLIG, FLYING, CRAWLING, GLUKKON))
                    if not player and owner and self.last_control and owner["ptr"] == self.last_control["ptr"] and now - self.last_control_at < 1:
                        player = owner["type"] in (SLIG, FLYING, CRAWLING, GLUKKON)
                    gr = {
                        "player": player,
                        "flying": bool(player and owner and owner["type"] == FLYING),
                        "seen": now,
                    }
                    self.grenades[o["id"]] = gr
                gr.update({k: o[k] for k in ("x", "y", "level", "path", "layer", "explosion")})
                gr["seen"] = now
            elif o["type"] == FART:
                if o["id"] not in self.farts and prev is not None:
                    self.count("evil_farts")
                self.farts[o["id"]] = dict(o, seen=now)
            elif o["type"] == BULLET:
                owner = objs.get(o["parent"]) or old_ptrs.get(o["parent"])
                if owner:
                    recent_control = self.last_control if self.last_control and now - self.last_control_at <= 2.0 else None
                    direct = owner["type"] in (SLIG, FLYING, CRAWLING, GLUKKON) and (
                        owner["ptr"] == s["controlled"]
                        or (not alive and recent_control is not None
                            and owner["ptr"] == recent_control["ptr"]
                            and owner["id"] == recent_control["id"])
                    )
                    leader = ctrl if ct == GLUKKON else (
                        recent_control if not alive and recent_control and recent_control["type"] == GLUKKON else None)
                    ordered = (
                        leader is not None and owner["type"] == SLIG
                        and owner.get("glukkon") == leader["id"]
                    )
                    if direct or ordered:
                        self.player_bullet_at = now

        for o in objs.values():
            if o["type"] != EXPLOSION:
                continue
            if any(e["id"] == o["id"] for e in self.explosions):
                continue
            e = dict(o, seen=now, flying=False, player=False, fart=False)
            for gr in self.grenades.values():
                if gr.get("explosion") == o["id"]:
                    e["flying"] = gr["flying"]
                    e["player"] = gr["player"]
            for f in self.farts.values():
                if now - f["seen"] <= 2 and f.get("level") == o["level"] and f.get("path") == o["path"]:
                    fy = f["y"] - 50 * (f.get("scale") or 1)
                    if abs(f["x"] - o["x"]) <= 40 and (abs(fy - o["y"]) <= 60 or abs(f["y"] - o["y"]) <= 60):
                        if f.get("blew") or not any(x["type"] == FART and x["id"] == f["id"] for x in objs.values()):
                            e["fart"] = True
            self.explosions.append(e)

        self.explosions = [e for e in self.explosions if now - e["seen"] <= 2.0]
        self.grenades = {k: v for k, v in self.grenades.items() if now - v["seen"] <= 5.0}
        self.farts = {k: v for k, v in self.farts.items() if now - v["seen"] <= 2.0}

        if prev is not None:
            # Slapping.
            if a["controlled"] and a["motion"] == 62:
                self.punch_at = now
                self.punch_hidden = self._hidden(a, s)
            if now - self.punch_at <= 1.2 and not self.punch_hidden and a["controlled"]:
                for k, o in by_key.items():
                    p = old.get(k)
                    if not p or o["type"] not in (SLIG, GLUKKON):
                        continue
                    hit = 34 if o["type"] == SLIG else 3
                    if o["motion"] == hit and p["motion"] != hit and _near(a, o, 125, 80) \
                            and a.get("layer") == o.get("layer"):
                        slug = "slig_sluggin" if o["type"] == SLIG else "not_so_tough_now_are_you"
                        self.slaps[slug] = {"screen": (prev["level"], prev["path"], prev["camera"]), "target": k}

            if not alive:
                self.slaps.clear()
            elif a["controlled"]:
                for slug, slap in list(self.slaps.items()):
                    if screen != slap["screen"]:
                        self.add([slug])
                        del self.slaps[slug]

            # Voice locks.
            if ct in (SLIG, FLYING, CRAWLING):
                for k, o in by_key.items():
                    if o.get("security") and o["door_state"] in (12, 13):
                        p = old.get(k)
                        if p is not None and p.get("door_state") not in (12, 13):
                            self.add(["tongue_tied"])

            # Crawling Slig transformation.
            if ct == CRAWLING:
                self.crawler = {"id": ctrl["id"], "locker": ctrl.get("locker", 0),
                                "transformed": ctrl.get("transformed", -1), "at": now}
            if self.crawler:
                c = next((o for o in objs.values() if o["type"] == CRAWLING and o["id"] == self.crawler["id"]), None)
                if c:
                    if c.get("locker"):
                        self.crawler["locker"] = c["locker"]
                    self.crawler["transformed"] = c.get("transformed", -1)
                if ct == SLIG and ctrl["id"] == self.crawler["transformed"] and self.crawler["locker"] == 104:
                    self.add(["no_pants_no_gun"])
                    self.crawler = None
                elif now - self.crawler["at"] > 5 and ct != CRAWLING:
                    self.crawler = None

            # Slogs: count a bone only after the Slog consumes it.
            for k, o in by_key.items():
                if o["type"] != SLOG:
                    continue
                if o["slog_state"] == 13 and o["bone"] != -1:
                    self.eating[k] = {"bone": o["bone"]}
                pending = self.eating.get(k)
                if pending:
                    bone_exists = any(x["type"] == BONE and x["id"] == pending["bone"] and not (x["base_flags"] & 4)
                                      for x in objs.values())
                    if not bone_exists:
                        if o["health"] > 0:
                            ident = o["tlv"] if o["tlv"] not in (-1, 0xFFFF) else (o["persistent"] if o["persistent"] not in (-1, 0) else o["id"])
                            sk = f"{s['level']}:{s['path']}:{ident}"
                            n = self.state["slog_bones"].get(sk, 0) + 1
                            self.state["slog_bones"][sk] = n
                            self.count("bones_fed")
                            if n >= 3:
                                self.add(["give_a_slog_a_bone"])
                        del self.eating[k]
                    elif o["slog_state"] != 13 or o["bone"] != pending["bone"]:
                        del self.eating[k]

            # Followers, bombs, and NPC deaths.
            for k, o in by_key.items():
                p = old.get(k)
                if o["type"] == SLIG:
                    if ct == GLUKKON and o.get("follow") and o.get("glukkon") == ctrl["id"]:
                        self.followers[k] = {"at": now}
                elif o["type"] == MUDOKON and o.get("blind") and o.get("following"):
                    self.blind.add(k)

                if o["type"] == MUDOKON and o.get("blind") and k in self.blind and o.get("brain") == 7:
                    self.add(["see_no_evil"])

                if not p or o["type"] not in ALIVE_TYPES:
                    continue
                died = p.get("health", 0) > 0 and o.get("health", 0) <= 0
                if o["type"] == SLIG and died:
                    self.count("sligs_killed")
                    fall = (
                        o.get("brain") == 0x401EC9 + s.get("delta", 0)
                        or o.get("motion") in (7, 39, 44)
                    )
                    if k in self.followers and fall and not (o.get("flags", 0) & 0x41):
                        self.add(["perils_of_the_job"])
                    for e in self.explosions:
                        if e["flying"] and e.get("layer") == p.get("layer") and _near(p, e, 100, 130):
                            self.add(["bombs_away"])

            # A Slig may disappear in the same poll in which the bomb kills it.
            if same_path:
                for k, p in old.items():
                    if k in by_key or p["type"] != SLIG or p.get("health", 0) <= 0:
                        continue
                    for e in self.explosions:
                        if e["flying"] and e.get("layer") == p.get("layer") and _near(p, e, 100, 130):
                            # Only attribute disappearance if the explosion is directly on the Slig.
                            if abs(p["x"] - e["x"]) <= 65 and abs(p["y"] - e["y"]) <= 100:
                                self.add(["bombs_away"])

            # Greeting.
            sp, ps = s.get("speech"), prev.get("speech")
            if sp and ps:
                changed = sp["index"] != ps["index"] or sp["frame"] != ps["frame"]
                if changed:
                    events = [sp["event"]]
                    if 0 <= sp["index"] < 32 and 0 <= ps["index"] < 32:
                        steps = (sp["index"] - ps["index"]) % 32
                        if steps:
                            events = [sp["buffer"][(ps["index"] + i) % 32] for i in range(1, steps + 1)]
                    if 9 in events and alive and a["controlled"]:
                        for o in objs.values():
                            if o["type"] == GREETER and o["health"] > 0 and not (o["base_flags"] & 4) \
                                    and _near(a, o, 375, 130) and o.get("layer") == a.get("layer"):
                                self.add(["just_smile_and_wave_abe"])

        # Remember hazards around Abe for the moment of death.
        current_hazards = [dict(o) for o in objs.values() if o["type"] in (DRILL, ELECTRIC, GREETER)]
        if prev is not None and not alive and not self.death_handled:
            self.death_handled = True
            self.count("deaths")
            pa = prev["abe"]
            positions = [a, pa]
            hazards = current_hazards + self.hazards

            if a["motion"] in (56, 84):
                self.add(["cannonball"])

            shot = bool(a["flags"] & 1)
            electro = bool(a["flags"] & 0x40)
            dark = (a["red"], a["green"], a["blue"]) == (30, 30, 30)

            if dark and not shot and not electro:
                if any(h["type"] == DRILL and h.get("layer") == pos.get("layer") and _near(pos, h, 100, 130)
                       for h in hazards for pos in positions):
                    self.add(["respect_the_grind"])

            if electro and not shot:
                zap = any(o["type"] == ELECTROCUTE and o["target"] == a["id"] and o["kill"] and o["extra"]
                          for o in objs.values())
                walls = [h for h in hazards if h["type"] == ELECTRIC and h.get("layer") == a.get("layer")]
                if any(_near(pos, h, 60, 150) for h in walls for pos in positions) and (
                        zap or not any(h["type"] == GREETER and _near(a, h, 60, 80) for h in hazards)):
                    self.add(["shocking_scenes"])

            if shot and not electro:
                for e in self.explosions:
                    if e["fart"] and any(_near(pos, e, 110, 150) for pos in positions):
                        self.add(["auto_toxic_asphyxiation"])

            controlling = ct in (SLIG, FLYING, CRAWLING, GLUKKON)
            recent = self.last_control is not None and now - self.last_control_at <= 2.0
            if controlling or recent:
                caused = shot and now - self.player_bullet_at <= 2.0
                if shot and any(e["player"] and any(_near(pos, e, 110, 150) for pos in positions)
                                for e in self.explosions):
                    caused = True
                if caused:
                    self.add(["your_own_worst_enemy"])

        if alive:
            self.death_handled = False
        elif prev is None:
            # Attaching after a death must not create a retroactive death event.
            self.death_handled = True

        if ct in (SLIG, FLYING, CRAWLING, GLUKKON):
            self.last_control = dict(ctrl)
            self.last_control_at = now
        elif ct == ABE and alive and now - self.last_control_at > 0.5:
            self.last_control = None

        self.hazards = current_hazards
        self.prev = s


def _default_state_path() -> Path | None:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "LegacyAchievements" / "abes_exoddus_15710_state.json"
    return None


def _steam_roots() -> list[Path]:
    candidates: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            for hive, key, name in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, key) as h:
                        candidates.append(Path(winreg.QueryValueEx(h, name)[0]))
                except OSError:
                    pass
        except ImportError:
            pass
        candidates += [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Steam",
            Path(r"C:\Steam"), Path(r"D:\SteamLibrary"), Path(r"E:\SteamLibrary"),
        ]
    else:
        home = Path.home()
        candidates += [home / ".local/share/Steam", home / ".steam/steam", home / ".steam/root"]

    roots: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            roots.append(p)

    for base in candidates:
        add(base)
        vdf = base / "steamapps" / "libraryfolders.vdf"
        try:
            txt = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
            add(Path(m.group(1).replace("\\\\", "\\")))
    return roots


class ExoddusAdapter(GameAdapter):
    """Adapter for Oddworld: Abe's Exoddus (15710)."""

    appid = APPID
    title = "Oddworld: Abe's Exoddus"
    short_name = "Abe's Exoddus"
    process_names = ("exoddus.exe",)
    default_test_slug = "thirst_quencher"
    catalog = CATALOG
    detection_status = "experimental"

    def __init__(self, memory_backend: ExoddusMemoryBackend | None = None,
                 state_path: str | Path | None = None, *, background: bool | None = None,
                 clock=time.monotonic) -> None:
        self.memory_poller = ExoddusMemoryPoller(backend=memory_backend)
        self.state_path = Path(state_path) if state_path is not None else (
            None if memory_backend is not None else _default_state_path())
        self._lock = threading.RLock()
        state = None
        if self.state_path is not None:
            try:
                state = json.loads(self.state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = None
        self.tracker = ExoddusTracker(state, clock=clock)
        self._announced: set[str] = set()
        self._background = (sys.platform == "win32" and memory_backend is None) if background is None else background
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._game_dir: Path | None = None

    @property
    def counters(self) -> dict[str, int]:
        return dict(self.tracker.state["counters"])

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = super().save_dirs(extra_dirs)
        seen = {str(p).lower() for p in out}

        def add(p: Path) -> None:
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                out.append(p)

        game = Path("steamapps") / "common" / "Oddworld Abes Exoddus"
        local = os.environ.get("LOCALAPPDATA", "")
        virtual = Path(local) / "VirtualStore" if local else None

        def add_game(p: Path) -> None:
            add(p)
            if virtual is not None:
                # C:\Program Files (x86)\... -> %LOCALAPPDATA%\VirtualStore\Program Files (x86)\...
                raw = str(p).replace("\\", "/")
                if len(raw) >= 3 and raw[1:3] == ":/":
                    add(virtual.joinpath(*[part for part in raw[3:].split("/") if part]))

        if self._game_dir is not None:
            add_game(self._game_dir)
        for root in _steam_roots():
            add_game(root / game)
        if virtual is not None:
            for pf in ("Program Files (x86)", "Program Files"):
                add(virtual / pf / "Steam" / game)
        return out

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[tuple[float, Path]] = []
        seen: set[str] = set()
        for d in self.save_dirs(extra_dirs):
            try:
                entries = list(d.iterdir())
            except OSError:
                continue
            for p in entries:
                if p.suffix.lower() != ".sav":
                    continue
                try:
                    if not p.is_file():
                        continue
                    st = p.stat()
                    key = str(p).lower()
                    if st.st_size == SAVE_SIZE and key not in seen:
                        seen.add(key)
                        found.append((st.st_mtime, p))
                except OSError:
                    continue
        found.sort(key=lambda t: t[0], reverse=True)
        return [p for _, p in found]

    def load_save_file(self, path: Path) -> dict[str, Any]:
        return parse_save_bytes(Path(path).read_bytes())

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            return parse_save_bytes(data)
        except (ValueError, struct.error, TypeError):
            return None

    def _persist(self) -> None:
        if not self.tracker.dirty:
            return
        if self.state_path is None:
            self.tracker.dirty = False
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(self.state_path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.tracker.state, indent=2), encoding="utf-8")
            os.replace(tmp, self.state_path)
            self.tracker.dirty = False
        except OSError:
            pass

    def _emit(self, source: str) -> list[tuple[str, str]]:
        self._persist()
        out = []
        ordered = sorted(self.tracker.state["unlocked"], key=lambda slug: slug == PLATINUM)
        for slug in ordered:
            if slug not in self._announced:
                self._announced.add(slug)
                out.append((slug, f"{CATALOG[slug]['title']} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        with self._lock:
            self.tracker.process_save(parsed)
            return self._emit("save")

    def sync_unlocked(self, slugs) -> list[tuple[str, str]]:
        """Merge achievements already known to the site or another watcher."""
        with self._lock:
            self.tracker.add(slugs)
            return self._emit("sync")

    def _sample(self) -> None:
        try:
            snap = self.memory_poller.read_snapshot()
        except (OSError, ValueError, struct.error, TypeError) as exc:
            self.memory_poller.last_error = str(exc)
            snap = None
        be = self.memory_poller.backend
        exe = getattr(be, "exe_path", None)
        if exe:
            self._game_dir = Path(exe).parent
        if snap is not None:
            self.tracker.process_live(snap)
        elif be is None and self.tracker.prev is not None:
            self.tracker.prev = None
            self.tracker.reset_transient()

    def _run_background(self) -> None:
        while not self._stop.wait(0.05):
            with self._lock:
                self._sample()
                self._persist()
                if self.memory_poller.backend is None:
                    break
        with self._lock:
            if self._thread is threading.current_thread():
                self._thread = None

    def poll_telemetry(self) -> list[tuple[str, str]]:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._sample()
                if self._background and self.memory_poller.backend is not None and not self._stop.is_set():
                    self._thread = threading.Thread(target=self._run_background, name="exoddus-live", daemon=True)
                    self._thread.start()
            return self._emit("live")

    def close(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=1)
        with self._lock:
            self._persist()
            self.memory_poller.close()

    def format_save(self, parsed: dict[str, Any]) -> str:
        return (f"[abes exoddus save] {LEVELS.get(parsed['level'], 'Unknown')} "
                f"path {parsed['path']} camera {parsed['camera']}; "
                f"{parsed['rescued']} Mudokons saved")


AbesExoddusAdapter = ExoddusAdapter
Adapter = ExoddusAdapter
