"""Game adapter registry for LegacyAchievements multi-game watcher."""

from __future__ import annotations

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
}

DEFAULT_ACTIVE_APPIDS: tuple[int, ...] = (21000, 213330, 32440, 32330, 21090, 21110, 21120, 16450, 22320, 32370, 12200, 15700, 15710, 9480)


def create_adapters(appids: list[int] | tuple[int, ...] | None = None) -> dict[int, GameAdapter]:
    ids = list(appids) if appids else list(ADAPTER_CLASSES.keys())
    return {appid: ADAPTER_CLASSES[appid]() for appid in ids if appid in ADAPTER_CLASSES}


def get_adapter(appid: int) -> GameAdapter:
    if appid not in ADAPTER_CLASSES:
        raise KeyError(f"Unsupported Steam AppID: {appid}")
    return ADAPTER_CLASSES[appid]()


def find_adapter_for_process(exe_name: str, adapters: dict[int, GameAdapter]) -> GameAdapter | None:
    low = exe_name.lower()
    for adapter in adapters.values():
        if low in adapter.process_names:
            return adapter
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
    "all_adapters",
    "create_adapters",
    "diff_binary_saves",
    "find_adapter_for_process",
    "get_adapter",
    "inspect_binary_save",
]
