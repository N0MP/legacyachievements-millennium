"""Game adapter registry for LegacyAchievements multi-game watcher."""

from __future__ import annotations

import sys
from typing import Any, Iterable, Mapping

from .base import GameAdapter, diff_binary_saves, inspect_binary_save
from .fear_21090 import FearAdapter
from .fear_ep_21110 import FearExtractionPointAdapter
from .fear_pm_21120 import FearPerseusMandateAdapter
from .fear2_16450 import Fear2Adapter
from .lb1_21000 import LegoBatman1Adapter
from .lb2_213330 import LegoBatman2Adapter
from .lij_32330 import LegoIndianaJonesAdapter
from .kotor_32370 import KotorAdapter
from .bully_12200 import BullyAdapter
from .abes_oddysee_15700 import AbesOddyseeAdapter
from .abes_exoddus_15710 import ExoddusAdapter
from .saints_row_2_9480 import SaintsRow2Adapter
from .syberia1_46500 import SyberiaAdapter
from .syberia2_46510 import Syberia2Adapter
from .mirrors_edge_17410 import MirrorsEdgeAdapter
from .hitman_blood_money_6860 import HitmanBloodMoneyAdapter
from .hitman_2_6850 import Hitman2Adapter
from .hitman_contracts_247430 import HitmanContractsAdapter
from .fallout_3_22370 import Fallout3Adapter
from .ac_brotherhood_48190 import ACBrotherhoodAdapter
from .ac_1_15100 import AC1Adapter
from .alice_19680 import AliceAdapter
from .farcry_13520 import FarCryAdapter
from .codwaw_10090 import CoDWaWAdapter
from .geowars_8400 import GeometryWarsAdapter
from .saboteur_24880 import SaboteurAdapter
from .farcry2_19900 import FarCry2Adapter
from .ac2_33230 import AC2Adapter
from .bionic_21670 import BionicCommandoAdapter
from .tomb_raider_legend_7000 import TombRaiderLegendAdapter
from .tomb_raider_underworld_8140 import TombRaiderUnderworldAdapter
from .tomb_raider_anniversary_8000 import TombRaiderAnniversaryAdapter
from .gothic_2_39510 import Gothic2Adapter
from .dragon_age_origins_47810 import DragonAgeOriginsAdapter
from .dragon_age_2_1238040 import DragonAge2Adapter
from .morrowind_22320 import MorrowindAdapter
from .tcs_32440 import LegoStarWarsTCSAdapter

ADAPTER_CLASSES: dict[int, type[GameAdapter]] = {
    21000: LegoBatman1Adapter,
    213330: LegoBatman2Adapter,
    32440: LegoStarWarsTCSAdapter,
    32330: LegoIndianaJonesAdapter,
    21090: FearAdapter,
    21110: FearExtractionPointAdapter,
    21120: FearPerseusMandateAdapter,
    16450: Fear2Adapter,
    22320: MorrowindAdapter,
    32370: KotorAdapter,
    12200: BullyAdapter,
    15700: AbesOddyseeAdapter,
    15710: ExoddusAdapter,
    9480: SaintsRow2Adapter,
    46500: SyberiaAdapter,
    46510: Syberia2Adapter,
    17410: MirrorsEdgeAdapter,
    6860: HitmanBloodMoneyAdapter,
    6850: Hitman2Adapter,
    247430: HitmanContractsAdapter,
    22370: Fallout3Adapter,
    48190: ACBrotherhoodAdapter,
    15100: AC1Adapter,
    19680: AliceAdapter,
    13520: FarCryAdapter,
    10090: CoDWaWAdapter,
    8400: GeometryWarsAdapter,
    24880: SaboteurAdapter,
    19900: FarCry2Adapter,
    33230: AC2Adapter,
    21670: BionicCommandoAdapter,
    7000: TombRaiderLegendAdapter,
    8140: TombRaiderUnderworldAdapter,
    8000: TombRaiderAnniversaryAdapter,
    39510: Gothic2Adapter,
    47810: DragonAgeOriginsAdapter,
    1238040: DragonAge2Adapter,
}

DEFAULT_ACTIVE_APPIDS: tuple[int, ...] = (21000, 213330, 32440, 32330, 21090, 21110, 21120, 16450, 22320, 32370, 12200, 15700, 15710, 9480, 46500, 46510, 17410, 6860, 6850, 247430, 22370, 48190, 15100, 19680, 13520, 10090, 8400, 24880, 19900, 33230, 21670, 7000, 8140, 8000, 39510, 47810, 1238040)


def create_adapters(appids: list[int] | tuple[int, ...] | None = None) -> dict[int, GameAdapter]:
    ids = list(appids) if appids else list(ADAPTER_CLASSES.keys())
    return {appid: ADAPTER_CLASSES[appid]() for appid in ids if appid in ADAPTER_CLASSES}


def get_adapter(appid: int) -> GameAdapter:
    if appid not in ADAPTER_CLASSES:
        raise KeyError(f"Unsupported Steam AppID: {appid}")
    return ADAPTER_CLASSES[appid]()


def _running_process_ids(exe_name: str) -> list[int]:
    """Find PIDs for a shared executable when the caller did not supply one."""
    if sys.platform != "win32":
        return []
    import ctypes
    from .syberia2_46510 import _kernel32

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32),
            ("pid", ctypes.c_uint32), ("heap", ctypes.c_size_t),
            ("module", ctypes.c_uint32), ("threads", ctypes.c_uint32),
            ("parent", ctypes.c_uint32), ("priority", ctypes.c_long),
            ("flags", ctypes.c_uint32), ("exe", ctypes.c_wchar * 260),
        ]

    k = _kernel32()
    k.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessEntry)]
    k.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessEntry)]
    snap = k.CreateToolhelp32Snapshot(0x02, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return []
    out = []
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        ok = k.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if str(entry.exe).lower() == exe_name.lower():
                out.append(int(entry.pid))
            ok = k.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k.CloseHandle(snap)
    return out


def _normalize_modules(modules: Mapping[str, Any] | Iterable[str]) -> dict[str, Any]:
    if isinstance(modules, Mapping):
        items = list(modules.items())
    else:
        items = [(m, {}) for m in modules]
    out = {}
    for name, info in items:
        base = str(name).replace("/", "\\").rsplit("\\", 1)[-1].lower()
        out[base] = info
    return out


def find_adapter_for_process(
    exe_name: str,
    adapters: dict[int, GameAdapter],
    pid: int | None = None,
    modules: Mapping[str, Any] | Iterable[str] | None = None,
) -> GameAdapter | None:
    low = exe_name.lower()
    candidates = [adapter for adapter in adapters.values() if low in adapter.process_names]
    if not candidates:
        return None

    # Preserve name-only matching for existing games with unique executables.
    if not any(getattr(adapter, "required_module", None) for adapter in candidates):
        if len(candidates) == 1 or not any(
            callable(getattr(adapter, "matches_process", None)) for adapter in candidates
        ):
            return candidates[0]

    def select(process_id: int | None, loaded: Mapping[str, Any] | Iterable[str] | None) -> GameAdapter | None:
        try:
            if loaded is None and process_id is not None:
                from .syberia2_46510 import _modules
                loaded = _modules(int(process_id))
            normalized = _normalize_modules(loaded) if loaded is not None else None
            matches = []
            for adapter in candidates:
                module_match = getattr(adapter, "matches_modules", None)
                process_match = getattr(adapter, "matches_process", None)
                required = getattr(adapter, "required_module", None)
                if normalized is not None and callable(module_match):
                    matched = module_match(exe_name, normalized)
                elif normalized is not None and required:
                    matched = str(required).lower() in normalized
                elif process_id is not None and callable(process_match):
                    matched = process_match(int(process_id))
                else:
                    matched = False
                if matched:
                    matches.append(adapter)
            return matches[0] if len(matches) == 1 else None
        except (OSError, AttributeError, ValueError):
            return None

    if pid is not None or modules is not None:
        return select(pid, modules)
    try:
        for process_id in _running_process_ids(exe_name):
            found = select(process_id, None)
            if found is not None:
                return found
    except (OSError, AttributeError, ValueError):
        pass
    return None


def all_adapters(appids: list[int] | tuple[int, ...] | None = None) -> dict[int, GameAdapter]:
    ids = tuple(int(a) for a in (appids if appids is not None else DEFAULT_ACTIVE_APPIDS))
    return {aid: get_adapter(aid) for aid in ids if aid in ADAPTER_CLASSES}


__all__ = [
    "ADAPTER_CLASSES",
    "DEFAULT_ACTIVE_APPIDS",
    "GameAdapter",
    "LegoBatman1Adapter",
    "LegoBatman2Adapter",
    "LegoStarWarsTCSAdapter",
    "LegoIndianaJonesAdapter",
    "FearAdapter",
    "FearExtractionPointAdapter",
    "FearPerseusMandateAdapter",
    "Fear2Adapter",
    "MorrowindAdapter",
    "KotorAdapter",
    "BullyAdapter",
    "AbesOddyseeAdapter",
    "ExoddusAdapter",
    "SaintsRow2Adapter",
    "SyberiaAdapter",
    "Syberia2Adapter",
    "MirrorsEdgeAdapter",
    "HitmanBloodMoneyAdapter",
    "Hitman2Adapter",
    "HitmanContractsAdapter",
    "Fallout3Adapter",
    "ACBrotherhoodAdapter",
    "AC1Adapter",
    "AliceAdapter",
    "FarCryAdapter",
    "CoDWaWAdapter",
    "GeometryWarsAdapter",
    "TombRaiderLegendAdapter",
    "TombRaiderUnderworldAdapter",
    "TombRaiderAnniversaryAdapter",
    "all_adapters",
    "create_adapters",
    "diff_binary_saves",
    "find_adapter_for_process",
    "get_adapter",
    "inspect_binary_save",
]
