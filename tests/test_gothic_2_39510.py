"""Gothic II: Gold Edition (39510) staged package tests."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent
PLUGIN = ROOT.parent
sys.path.insert(0, str(PLUGIN / "watcher"))
sys.path.insert(0, str(PLUGIN / "watcher" / "games"))

from games import gothic_2_39510 as g2  # noqa: E402

# Public PC saves used during research. They are not part of the plugin, so the
# save-based tests skip when the folder is absent (for example in CI).
SAVES = Path("/workspace/gothic-research/staging-g2/research/saves")
CATALOG = PLUGIN / "data" / "39510.json"
ART = PLUGIN / "data"

needs_saves = pytest.mark.skipif(not SAVES.is_dir(), reason="public Gothic II saves not present")

EXCLUDED = {
    "secrets_of_the_cellar",
    "duel_king",
    "more_brawn_than_brains",
    "professional_trespasser",
    "ring_collector",
    "possessed",
    "roll_in_the_hay",
    "treasure_isle",
    "upstanding_citizen",
    "open_for_business",
    "skin_in_the_game",
    "master_and_apprentice",
    "an_affordable_price",
    "orcslayer",
    "citizens_beware",
    "master_locksmith",
    "flames_of_passion",
    "forgive_and_forget",
    "mighty_fists",
    "unstoppable",
    "elemental_archer",
    "echo_of_the_past",
    "apples_are_healthy",
}


def slot(label: str) -> Path:
    if label.startswith("N"):
        n = int(label[1:])
        matches = list((SAVES / "notr").rglob(f"savegame{n}"))
        matches = [p for p in matches if p.is_dir()]
        assert matches, label
        return matches[0]
    number = int(label)
    for group, start in (("Saves 1 to 20", 1), ("Saves 21 to 40", 21), ("Saves 41 to 55", 41)):
        if start <= number <= start + 19:
            return SAVES / "sgp" / group / "Saves" / f"savegame{number - start + 1}"
    raise AssertionError(label)


def unlocked(label: str) -> set[str]:
    parsed = g2.parse_save_path(slot(label))
    assert parsed is not None, label
    return {slug for slug, _ in g2.evaluate_save_unlocks(parsed)}


def test_catalog_is_valid_and_exactly_1000_points():
    doc = json.loads(CATALOG.read_text(encoding="utf-8"))
    assert doc["appid"] == 39510
    assert doc["game"] == "Gothic II: Gold Edition"
    desc = doc["description"]
    assert desc.count(".") == 1 and desc.endswith(".")
    assert "watcher" not in desc.lower() and "achievement" not in desc.lower()
    achievements = doc["achievements"]
    assert len(achievements) == 32
    assert len(g2.ALL_SLUGS) == 32
    slugs = [a["slug"] for a in achievements]
    assert slugs == list(g2.ALL_SLUGS)
    assert len(set(slugs)) == 32
    assert not (set(slugs) & EXCLUDED)
    total = 0
    for i, a in enumerate(achievements):
        assert a["order"] == i
        assert isinstance(a["points"], int)
        assert a["points"] % 5 == 0
        assert a["points"] > 0
        assert isinstance(a["trigger_rule"], dict)
        assert a["trigger_rule"]["type"] == "gothic2_save"
        json.dumps(a["trigger_rule"])
        total += a["points"]
    assert total == 1000


def test_icons_and_art_are_official_size():
    doc = json.loads(CATALOG.read_text(encoding="utf-8"))
    icons = ART / "icons" / "39510"
    locked = icons / "locked"
    for a in doc["achievements"]:
        for folder in (icons, locked):
            path = folder / f"{a['slug']}.png"
            assert path.is_file(), path
            with Image.open(path) as im:
                assert im.size == (256, 256)
                assert im.format == "PNG"
    with Image.open(ART / "headers" / "39510-thumb.jpg") as thumb:
        assert thumb.size in ((920, 430), (1280, 720))
        assert thumb.size[0] > thumb.size[1]
    with Image.open(ART / "headers" / "39510-hero.jpg") as hero:
        assert hero.size == (1920, 620)
    assert len(list(icons.glob("*.png"))) == 32
    assert len(list(locked.glob("*.png"))) == 32


@needs_saves
def test_early_save_has_no_verified_unlocks():
    assert unlocked("001") == set()
    assert unlocked("007") == set()


@needs_saves
def test_public_story_progression():
    assert "guardian_of_the_law" in unlocked("008")
    assert "guardian_of_the_law" not in unlocked("007")
    assert "mycologist" in unlocked("019")
    assert "mycologist" not in unlocked("018")
    assert "one_of_a_kind" in unlocked("026")
    assert "one_of_a_kind" not in unlocked("025")
    assert "missing_in_action" in unlocked("030")
    assert "missing_in_action" not in unlocked("029")
    later = unlocked("032")
    assert {"eye_witness_account", "an_eye_for_an_eye", "friends_in_high_places"} <= later
    assert "eye_witness_account" not in unlocked("031")
    assert "a_bitter_reunion" in unlocked("038")
    assert "a_bitter_reunion" not in unlocked("037")
    assert {"safe_bet", "partner_in_crime"} <= unlocked("041")
    assert "safe_bet" not in unlocked("040")
    assert "dragonslayer" in unlocked("047")
    assert "dragonslayer" not in unlocked("046")
    assert "dragon_omelette" in unlocked("048")
    assert "smooth_sailing" in unlocked("051")
    assert "smooth_sailing" not in unlocked("050")
    assert "beliars_realm" in unlocked("055")
    assert "beliars_realm" not in unlocked("054")


@needs_saves
def test_notr_public_save_gold_chalices_and_greg_treasures():
    got = unlocked("N1")
    assert {"from_rags_to_riches", "antiquarian", "partner_in_crime", "a_beard_made_of_steel", "safe_bet"} <= got
    assert "polyglot" not in got
    assert "tomb_raider" not in got
    parsed = g2.parse_save_path(slot("N1"))
    assert parsed["gold"] >= 20000
    assert parsed["addon"] is True


@needs_saves
def test_classic_saves_do_not_claim_addon_only_achievements():
    got = unlocked("055")
    for slug in ("the_land_forgotten", "you_are_a_pirate", "a_sheep_in_wolfs_clothing",
                 "nevermore", "nostalgia", "a_beard_made_of_steel", "polyglot", "tomb_raider",
                 "a_guru_among_diggers"):
        assert slug not in got


def _synthetic(**symbols):
    return {
        "kind": "gothic2_slot",
        "world": symbols.pop("world", "NEWWORLD"),
        "symbols": {k.upper(): v if isinstance(v, list) else [v] for k, v in symbols.items()},
        "hero_found": True,
        "guild": symbols.get("guild"),
        "gold": 0,
        "inventory": {},
        "addon": True,
    }


def test_synthetic_thresholds_and_arrays():
    base = _synthetic()
    base["guild"] = 0
    assert g2.evaluate_parsed(base)["guardian_of_the_law"] is False

    novice = _synthetic(KDF_AUFNAHME=2)
    novice["guild"] = 5
    assert g2.evaluate_parsed(novice)["in_service_to_innos"] is True

    merc = _synthetic(SLD_AUFNAHME=2)
    merc["guild"] = 7
    assert g2.evaluate_parsed(merc)["blades_for_hire"] is True

    pirate = _synthetic()
    pirate["guild"] = 13
    assert g2.evaluate_parsed(pirate)["you_are_a_pirate"] is True

    coins = _synthetic(OLDCOINCOUNTER=39)
    assert g2.evaluate_parsed(coins)["a_sound_investment"] is False
    coins = _synthetic(OLDCOINCOUNTER=40)
    assert g2.evaluate_parsed(coins)["a_sound_investment"] is True

    sausage = _synthetic(WURST_GEGEBEN=12)
    assert g2.evaluate_parsed(sausage)["sausage_among_friends"] is False
    sausage = _synthetic(WURST_GEGEBEN=13)
    assert g2.evaluate_parsed(sausage)["sausage_among_friends"] is True

    gold = _synthetic()
    gold["gold"] = 19999
    assert g2.evaluate_parsed(gold)["from_rags_to_riches"] is False
    gold["gold"] = 20000
    assert g2.evaluate_parsed(gold)["from_rags_to_riches"] is True

    rake = [0] * 50
    for i in range(1, 5):
        rake[i] = 1
    partial = _synthetic(RAKEPLACE=rake)
    assert g2.evaluate_parsed(partial)["a_beard_made_of_steel"] is False
    rake[5] = 1
    full = _synthetic(RAKEPLACE=rake)
    assert g2.evaluate_parsed(full)["a_beard_made_of_steel"] is True

    lang = _synthetic(PLAYER_TALENT_FOREIGNLANGUAGE=[1, 1, 0])
    assert g2.evaluate_parsed(lang)["polyglot"] is False
    lang = _synthetic(PLAYER_TALENT_FOREIGNLANGUAGE=[1, 1, 1])
    assert g2.evaluate_parsed(lang)["polyglot"] is True

    stones = {f"SATURAS_SCFOUND_ITMI_ADDON_STONE_0{i}": 1 for i in range(1, 5)}
    assert g2.evaluate_parsed(_synthetic(**stones))["tomb_raider"] is False
    stones["SATURAS_SCFOUND_ITMI_ADDON_STONE_05"] = 1
    assert g2.evaluate_parsed(_synthetic(**stones))["tomb_raider"] is True

    guru = _synthetic(HERO_HACKCHANCE=97)
    assert g2.evaluate_parsed(guru)["a_guru_among_diggers"] is False
    guru = _synthetic(HERO_HACKCHANCE=98)
    assert g2.evaluate_parsed(guru)["a_guru_among_diggers"] is True

    armor = _synthetic(PLAYER_GOTCRAWLERARMOR=1)
    assert g2.evaluate_parsed(armor)["deja_vu"] is True
    learned = _synthetic(WOLF_PRODUCECRAWLERARMOR=1)
    assert g2.evaluate_parsed(learned)["deja_vu"] is False

    gate = _synthetic(MIS_OCGATEOPEN=1)
    assert g2.evaluate_parsed(gate)["betrayal"] is True
    forgot = _synthetic(SC_INNOSEYEVERGESSEN_DI=1)
    assert g2.evaluate_parsed(forgot)["criminal_negligence"] is True
    addon = _synthetic(ENTERED_ADDONWORLD=1, ENTEREDBANDITSCAMP=1, RAVENISDEAD=1, DIEGO_NOSTALGIE=1)
    state = g2.evaluate_parsed(addon)
    assert state["the_land_forgotten"] and state["a_sheep_in_wolfs_clothing"]
    assert state["nevermore"] and state["nostalgia"]


def test_corrupt_or_missing_save_is_rejected(tmp_path):
    assert g2.parse_save_path(tmp_path) is None
    bad = tmp_path / "SAVEDAT.SAV"
    bad.write_bytes(b"not a save")
    assert g2.parse_save_path(tmp_path) is None
    assert g2.evaluate_save_unlocks(None) == []


@needs_saves
def test_parse_accepts_savedat_file_path():
    parsed = g2.parse_save_path(slot("008") / "SAVEDAT.SAV")
    assert parsed is not None
    assert "guardian_of_the_law" in {s for s, _ in g2.evaluate_save_unlocks(parsed)}


@needs_saves
def test_save_protection_baseline_then_live_transition(tmp_path):
    from save_protection import SaveProtection

    class W:
        adapters = {}

        def log(self, *a, **k):
            pass

    guard = SaveProtection(W(), state_path=tmp_path / "prot.json")
    adapter = g2.Gothic2Adapter()

    early = tmp_path / "savegame1"
    downloaded = tmp_path / "savegame2"
    shutil.copytree(slot("007"), early)
    shutil.copytree(slot("032"), downloaded)

    def observe(path: Path):
        parsed = adapter.parse_save_path(path)
        snap = {"sha256": adapter.save_fingerprint(path), "mtime": path.stat().st_mtime, "data": b""}

        def evaluate():
            return adapter.evaluate_save_unlocks(parsed)

        result, current, cap = guard.capture_save(39510, adapter, parsed, evaluate)
        return guard.save(39510, path, snap, parsed, result, current, cap)

    guard.begin_saves(39510, [early, downloaded])
    first = observe(early)
    loaded = observe(downloaded)
    guard.end_saves(39510,)
    assert first == []
    assert loaded == []

    # A later gameplay save of the early slot that newly joins the militia.
    shutil.rmtree(early)
    shutil.copytree(slot("008"), early)
    gained = observe(early)
    assert [slug for slug, _ in gained] == ["guardian_of_the_law"]

    # Rewriting the same completed state does not award it again.
    again = observe(early)
    assert again == []
