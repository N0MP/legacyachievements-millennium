"""Read the hero inventory from a Gothic II BINARY world save."""
from __future__ import annotations

try:
    from .world_hero import read_hero
except ImportError:
    from world_hero import read_hero


def hero_inventory(data: bytes) -> dict[str, int] | None:
    hero = read_hero(data)
    return None if hero is None else dict(hero["inventory"])
