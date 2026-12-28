from __future__ import annotations

import hashlib
import importlib
import json
import os
import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "watcher"))

da2 = importlib.import_module("games.dragon_age_2_1238040")
games = importlib.import_module("games")
protection = importlib.import_module("save_protection")
APPID = 1238040
DATA = json.loads((ROOT / "data/1238040.json").read_text())
OFFICIAL = json.loads((ROOT / "tests/fixtures/da2_1238040/official_achievements.json").read_text())
NULL = 0xFFFFFFFF


def blob(records="", trailing=b""):
    return b"3;" + bytes(126) + records.encode("ascii") + b"\0" + trailing


def unlocked(aid):
    return {"id": aid, "date": "27/12/2026"}


def account(ids=(), name="default", awards=None, extra=()):
    return {
        "name": name,
        "achievements": [unlocked(i) for i in ids] + list(extra),
        "blob": blob(awards) if awards is not None else b"",
    }


def build(accounts=(), last="default", version="V4.0", references=False,
          file_type=b"PSAV", platform=b"PC  ", byte_flags=False):
    """Build a synthetic GFF4 profile; these fixtures are not real user saves."""
    accounts = list(accounts)
    flag_type = 0 if byte_flags else 4
    list_flags = 0xC000 | (0x2000 if references else 0)
    templates = [
        (b"PSAV", 16, [(26000,5,0,0),(26001,5,0,4),(26002,14,0,8),(26003,1,list_flags,12)]),
        (b"PROF", 12, [(26004,14,0,0),(26005,0,0x8000,4),(26006,2,list_flags,8)]),
        (b"ACHV", 20, [(26007,4,0,0),(26008,flag_type,0,4),(26009,flag_type,0,8),
                      (26010,4,0,12),(26011,14,0,16)]),
    ]
    start = 28 if version == "V4.0" else 36
    field_start = start + 16 * len(templates)
    ts, fs = bytearray(), bytearray()
    for tag, size, fields in templates:
        ts += tag + struct.pack("<III", len(fields), field_start + len(fs), size)
        for f in fields:
            fs += struct.pack("<IHHI", *f)
    data = bytearray(16)
    strings = []

    def alloc(n):
        p = len(data)
        data.extend(bytes(n))
        return p

    def put(p, value):
        struct.pack_into("<I", data, p, value)

    def string(s):
        if s is None:
            return NULL
        if version == "V4.1":
            strings.append(s)
            return len(strings) - 1
        raw = (s + "\0").encode("utf-16-le")
        p = alloc(4 + len(raw))
        put(p, len(raw)//2)
        data[p+4:p+4+len(raw)] = raw
        return p

    def make_list(items, size, writer):
        p = alloc(4 + len(items) * (4 if references else size))
        put(p, len(items))
        for i, item in enumerate(items):
            if references:
                q = alloc(size)
                put(p + 4 + i*4, q)
            else:
                q = p + 4 + i*size
            writer(q, item)
        return p

    def write_ach(p, a):
        put(p, a["id"])
        data[p+4] = int(a.get("new", False))
        data[p+8] = int(a.get("online", False))
        put(p+12, a.get("count", 0))
        put(p+16, string(a.get("date", "")))

    def write_prof(p, a):
        put(p, string(a["name"]))
        b = a.get("blob", b"")
        q = alloc(4 + len(b))
        put(q, len(b))
        data[q+4:q+4+len(b)] = b
        put(p+4, q)
        put(p+8, make_list(a["achievements"], 20, write_ach))

    put(0, 8524)
    put(4, 8000)
    put(8, string(last))
    put(12, make_list(accounts, 12, write_prof))
    offset = field_start + len(fs)
    prefix = b"GFF " + version.encode() + platform + file_type + b"V1.0"
    if version == "V4.0":
        header = prefix + struct.pack("<II", len(templates), offset)
    else:
        header = prefix + struct.pack("<IIII", len(templates), len(strings), offset+len(data), offset)
        data += b"".join(s.encode("utf-8") + b"\0" for s in strings)
    return header + bytes(ts) + bytes(fs) + bytes(data)


@pytest.fixture
def adapter():
    return da2.DragonAge2Adapter()


def slugs(adapter, raw):
    parsed = adapter.parse_save(raw)
    assert parsed is not None
    return [s for s, _ in adapter.evaluate_save_unlocks(parsed)]


def test_catalog_and_data():
    a = DATA["achievements"]
    assert DATA["appid"] == APPID and DATA["count"] == len(a) == 50
    assert DATA["totalPoints"] == sum(x["points"] for x in a) == 1000
    assert all(type(x["points"]) is int and x["points"] > 0 and x["points"] % 5 == 0 for x in a)
    assert len({x["slug"] for x in a}) == 50
    assert [x["order"] for x in a] == list(range(50))
    assert DATA["description"].count(".") == 1
    assert set(da2.CATALOG) == {x["slug"] for x in a}
    for x in a:
        rule = x["trigger_rule"]
        assert json.loads(json.dumps(rule))["type"] == "profile_dap_gff4"
        assert rule["achievement_id"] == da2.CATALOG[x["slug"]]["achievement_id"]
    assert len(da2.ACHIEVEMENT_ID_TO_SLUG) == 50
    assert set(da2.ACHIEVEMENT_ID_TO_SLUG) == set(range(50))


@pytest.mark.parametrize("index", range(50))
def test_each_base_achievement_matches_official_table(adapter, index):
    row = OFFICIAL["base"][index]
    entry = DATA["achievements"][index]
    rule = entry["trigger_rule"]
    assert rule["verified"] is True
    assert rule["achievement_id"] == row["ID"] == index
    assert rule["xbox360_id"] == row["Xbox360"]
    assert rule["ps3_trophy_id"] == row["PS3"]
    assert rule["icon"] == row["Icon"]
    assert rule["title_strref"] == row["TitleStrRef"]
    assert rule["description_strref"] == row["DescStrRef"]
    assert rule["official_points"] == row["Points"]
    assert slugs(adapter, build([account([index])])) == [entry["slug"]]
    assert slugs(adapter, build([account(awards=f'{row["Icon"]};default;1@')])) == [entry["slug"]]


def test_dlc_awards_are_not_tracked(adapter):
    assert all(x["trigger_rule"]["verified"] is True for x in DATA["achievements"])
    assert all(x["points"] == x["trigger_rule"]["official_points"] for x in DATA["achievements"])
    assert all(x["points"] == da2.CATALOG[x["slug"]]["points"] for x in DATA["achievements"])
    assert slugs(adapter, build([account(range(50, 100))])) == []
    assert slugs(adapter, build([account(awards="ACH_SEB_AVENGED;default;1@")])) == []


@pytest.mark.parametrize("version", ["V4.0", "V4.1"])
@pytest.mark.parametrize("references", [False, True])
@pytest.mark.parametrize("byte_flags", [False, True])
def test_profile_variants(adapter, version, references, byte_flags):
    raw = build([account([0, 49], name="Håwke")], last="Håwke",
                version=version, references=references, byte_flags=byte_flags)
    p = adapter.parse_save(raw)
    assert p is not None
    assert p["current_profile"] == "Håwke"
    assert p["build_number"] == 8524
    assert p["unlocked"] == ["stone-cold", "epic"]
    assert "2/50" in adapter.format_save(p)


def test_empty_and_locked_records(adapter):
    assert slugs(adapter, build([])) == []
    assert slugs(adapter, build([account()])) == []
    records = [
        {"id": 0},
        {"id": 1, "count": 3},
        {"id": 2, "online": True},
        {"id": 3, "new": True},
        {"id": 4, "date": "01/02/2026"},
    ]
    assert slugs(adapter, build([account(extra=records)])) == ["talented", "tag-team"]


def test_local_awards_are_exact_and_deduplicated(adapter):
    b = blob("ACH_KILL_ROCK;default;1@ACH_KILL_ARISHOK;default;0@ACH_KILL_DRAGON;default;2@",
             trailing=b"ACH_KILL_MEREDITH;default;1@")
    assert da2.parse_local_achievement_blob(b) == ["ACH_KILL_ROCK", "ACH_KILL_DRAGON"]
    assert da2.parse_local_achievement_blob(b"") == []
    assert da2.parse_local_achievement_blob(blob("ACH_KILL_ROCK;default;1")) == []
    raw = build([account([0], awards="ACH_KILL_ROCK;default;1@1;default;1@stone_cold;default;1@")])
    assert slugs(adapter, raw) == ["stone-cold"]


def test_active_account_selection(adapter):
    accounts = [account([0], "one"), account([1], "two")]
    assert slugs(adapter, build(accounts, last="two")) == ["king-of-the-hill"]
    assert slugs(adapter, build(accounts, last="missing")) == ["stone-cold"]
    assert adapter.parse_save(build([account([], "same"), account([], "same")])) is None


@pytest.mark.parametrize("raw", [
    b"", b"garbage", b"GFF V4.0PC  SAVEV1.0" + bytes(40),
    build([account([0])], file_type=b"SAVE"),
    build([account([0])], platform=b"X360"),
])
def test_invalid_files(adapter, raw):
    assert adapter.parse_save(raw) is None


def test_every_truncated_prefix_is_rejected(adapter):
    raw = build([account([0, 1], awards="ACH_KILL_ROCK;default;1@")])
    assert adapter.parse_save(raw) is not None
    for n in range(len(raw)):
        assert adapter.parse_save(raw[:n]) is None, n


def test_corrupt_offsets_and_counts(adapter):
    raw = build([account([0])])
    data_offset = struct.unpack_from("<I", raw, 24)[0]
    for pos, value in [
        (20, 0), (20, 100000), (24, 0), (24, len(raw)+1),
        (data_offset+12, len(raw)+100),
    ]:
        bad = bytearray(raw)
        struct.pack_into("<I", bad, pos, value)
        assert adapter.parse_save(bytes(bad)) is None
    bad = bytearray(raw)
    plist = struct.unpack_from("<I", raw, data_offset+12)[0]
    struct.pack_into("<I", bad, data_offset+plist, 0x7FFFFFFF)
    assert adapter.parse_save(bytes(bad)) is None


def test_discovery_documents_onedrive_and_extra(adapter, tmp_path, monkeypatch):
    home = tmp_path / "home"
    redirected = tmp_path / "redirected-onedrive"
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("OneDrive", str(redirected))
    monkeypatch.delenv("OneDriveConsumer", raising=False)
    monkeypatch.delenv("OneDriveCommercial", raising=False)
    dirs = [
        home / "Documents/BioWare/Dragon Age 2/Settings",
        home / "OneDrive/Documents/BioWare/Dragon Age 2/Settings",
        redirected / "Documents/BioWare/Dragon Age 2/Settings",
        tmp_path / "extra",
    ]
    expected = []
    for d in dirs:
        d.mkdir(parents=True)
        p = d / "Profile.dap"
        p.write_bytes(build([account()]))
        expected.append(p)
        (d / "Profile.dap.bak").write_bytes(b"backup")
    dao = home / "Documents/BioWare/Dragon Age/Settings"
    dao.mkdir(parents=True)
    (dao / "Profile.dap").write_bytes(build([account()]))
    assert adapter.list_save_files([str(dirs[0]), str(dirs[3])]) == expected


def test_snapshot_retries_partial_writes(adapter, tmp_path):
    p = tmp_path / "Profile.dap"
    raw = build([account([0])])
    p.write_bytes(raw[:30])
    assert adapter.file_snapshot(p) is None
    p.write_bytes(raw)
    snap = adapter.file_snapshot(p)
    assert snap["data"] == raw
    assert snap["sha256"] == hashlib.sha256(raw).hexdigest()
    assert p.read_bytes() == raw
    p.unlink()
    assert adapter.file_snapshot(p) is None


class Session:
    def __init__(self, tmp_path):
        self.adapter = games.create_adapters([APPID])[APPID]
        self.w = SimpleNamespace(active_process=(APPID, 100), adapters={APPID:self.adapter})
        self.g = protection.SaveProtection(self.w)
        self.path = tmp_path / "Profile.dap"

    def poll(self, ids=None, *, raw=None, path=None, initial=False):
        path = path or self.path
        if raw is None:
            raw = build([account(ids or [])])
        path.write_bytes(raw)
        files = [path] if path == self.path else [self.path, path]
        self.g.begin_saves(APPID, files)
        snap = self.adapter.file_snapshot(path)
        out = []
        if snap is not None:
            parsed = self.adapter.parse_save(snap["data"])
            result, current, cap = self.g.capture_save(
                APPID, self.adapter, parsed, lambda: self.adapter.evaluate_save_unlocks(parsed))
            out = self.g.save(APPID, path, snap, parsed, result, current, cap)
        self.g.end_saves(APPID)
        return [s for s, _ in out]


@pytest.fixture
def session(tmp_path):
    return Session(tmp_path)


def test_registry():
    assert games.ADAPTER_CLASSES[APPID] is da2.DragonAge2Adapter
    assert APPID in games.DEFAULT_ACTIVE_APPIDS
    a = games.get_adapter(APPID)
    assert games.find_adapter_for_process("dragonage2.exe", {APPID:a}) is a
    assert games.find_adapter_for_process("DragonAge2.exe", {APPID:a}) is a


def test_initial_existing_profile_never_unlocks(session):
    assert session.poll([0, 1, 2]) == []
    assert session.poll([0, 1, 2]) == []
    assert session.poll([0, 1, 2, 3]) == ["talented"]
    assert session.poll([0, 1, 2, 3]) == []


def test_live_transition_from_empty_profile(session):
    assert session.poll([]) == []
    assert session.poll([33]) == ["tale-within-a-tale"]
    assert session.poll([33, 0]) == ["stone-cold"]


def test_downloaded_profile_and_new_location_are_baselines(session, tmp_path):
    assert session.poll([]) == []
    other = tmp_path / "other" / "Profile.dap"
    other.parent.mkdir()
    assert session.poll([0], path=other) == []
    assert session.poll([0, 1], path=other) == ["king-of-the-hill"]


def test_bulk_import_and_rollback_are_baselines(session):
    assert session.poll([]) == []
    assert session.poll(list(range(50))) == []
    assert session.poll([1]) == []
    assert session.poll([1, 2]) == ["conqueror"]


def test_explicit_reload_is_baseline(session):
    assert session.poll([]) == []
    session.g.reload.add(APPID)
    assert session.poll([0]) == []
    assert session.poll([0, 1]) == ["king-of-the-hill"]


def test_account_switch_is_baseline(session):
    def raw(one, two, last):
        return build([account(one, "one"), account(two, "two")], last=last)
    assert session.poll(raw=raw([], [1], "one")) == []
    assert session.poll(raw=raw([], [1], "two")) == []
    assert session.poll(raw=raw([], [1, 2], "two")) == ["conqueror"]
    assert session.poll(raw=raw([0], [1, 2], "one")) == []
    assert session.poll(raw=raw([0, 3], [1, 2], "one")) == ["talented"]


def test_inactive_account_changes_do_not_unlock(session):
    raw1 = build([account([], "one"), account([], "two")], last="one")
    raw2 = build([account([], "one"), account([0], "two")], last="one")
    assert session.poll(raw=raw1) == []
    assert session.poll(raw=raw2) == []


def test_offline_changes_and_restart_are_baselines(session):
    assert session.poll([]) == []
    session.w.active_process = None
    session.g.process_seen = True
    assert session.poll([0]) == []
    session.w.active_process = (APPID, 200)
    session.g.update_process(None, (APPID, 200))
    assert session.poll([0, 1]) == []
    assert session.poll([0, 1, 2]) == ["conqueror"]


def test_partial_write_preserves_previous_baseline(session):
    assert session.poll([0]) == []
    raw = build([account([0, 1])])
    assert session.poll(raw=raw[:40]) == []
    assert session.poll(raw=raw) == ["king-of-the-hill"]


def test_deleted_and_recreated_profile_is_baseline(session):
    assert session.poll([]) == []
    session.path.unlink()
    session.g.begin_saves(APPID, [])
    session.g.end_saves(APPID)
    assert session.poll([0]) == []


def test_copied_profile_does_not_unlock(session, tmp_path):
    assert session.poll([]) == []
    other = tmp_path / "other" / "Profile.dap"
    other.parent.mkdir()
    raw = build([account([0])])
    assert session.poll(raw=raw, path=other) == []
    assert session.poll(raw=raw) == []


def test_other_games_keep_central_save_behavior(session):
    g = session.g
    p = session.path
    g.begin_saves(7000, [p])
    g.save(7000, p, {"sha256":"a"}, {}, [], set())
    g.end_saves(7000)
    session.w.active_process = (7000, 1)
    out = g.save(7000, p, {"sha256":"b"}, {}, [("x","x")], {"x"})
    assert out == [("x","x")]


def test_central_watcher_polls_da2(session, monkeypatch):
    watcher = importlib.import_module("legacyachievements_watcher")
    w = watcher.Watcher.__new__(watcher.Watcher) if hasattr(watcher, "Watcher") else None
    if w is None:
        cls = next(c for c in vars(watcher).values()
                   if isinstance(c, type) and "poll_saves" in c.__dict__)
        w = cls.__new__(cls)
    w.adapters = {APPID:session.adapter}
    w.cfg = {}
    w.save_state = {}
    w.active_process = (APPID, 100)
    w.args = SimpleNamespace(no_sync=True, dry_run=False)
    w.save_protection = session.g
    session.g.w = w
    monkeypatch.setattr(watcher, "_protection", lambda self: session.g)
    monkeypatch.setattr(watcher, "_extra_save_dirs", lambda cfg, appid: [str(session.path.parent)])
    monkeypatch.setattr(session.adapter, "list_save_files", lambda extra=None: [session.path])
    announced = []
    w.announce = lambda appid, slug, reason, sync=True: announced.append(slug)
    session.path.write_bytes(build([account([0])]))
    w.poll_saves()
    assert announced == []
    session.path.write_bytes(b"partial")
    w.poll_saves()
    assert announced == []
    session.path.write_bytes(build([account([0, 1])]))
    w.poll_saves()
    assert announced == ["king-of-the-hill"]


def test_all_icon_and_artwork_assets():
    assets = ROOT / "data/headers"
    icons = ROOT / "data/icons/1238040"
    expected = {a["slug"] + ".png" for a in DATA["achievements"]}
    assert {p.name for p in icons.glob("*.png")} == expected
    assert {p.name for p in (icons/"locked").glob("*.png")} == expected
    for name in sorted(expected):
        with Image.open(icons/name) as im, Image.open(icons/"locked"/name) as locked:
            assert im.format == locked.format == "PNG"
            assert im.size == locked.size == (256,256)
            rgb = locked.convert("RGB")
            r,g,b = rgb.split()
            assert r.tobytes() == g.tobytes() == b.tobytes()
    with Image.open(assets/"1238040-thumb.jpg") as im:
        assert im.width > im.height
        assert im.size == (1280,720)
    with Image.open(assets/"1238040-hero.jpg") as im:
        assert im.width > im.height


def test_game_start_with_unchanged_profile_keeps_baseline(session):
    session.w.active_process = None
    assert session.poll([0]) == []
    session.w.active_process = (APPID, 300)
    session.g.update_process(None, (APPID, 300))
    # The next poll sees the same file, so the central watcher does not reparse it.
    session.g.begin_saves(APPID, [session.path])
    session.g.end_saves(APPID)
    assert session.poll([0, 1]) == ["king-of-the-hill"]


REAL_PROFILE = Path("/workspace/dragon-age-research/staging-da2/research/real_profile/Profile.dap")


def _real_profile_bytes():
    if not REAL_PROFILE.is_file():
        pytest.skip("real Profile.dap is not present in this checkout")
    return REAL_PROFILE.read_bytes()


def _v21_payload_offset(raw: bytes, label: int) -> tuple[int, int]:
    """Return (payload offset, byte count) of a PROF byte-list field in the real V2.1 file."""
    count, _sc, _so, data_off = struct.unpack_from("<IIII", raw, 20)
    start = 36
    prof_fields = None
    for i in range(count):
        p = start + i * 16
        if raw[p:p + 4] != b"PROF":
            continue
        fc, fo, _size = struct.unpack_from("<III", raw, p + 4)
        prof_fields = {}
        for j in range(fc):
            lab, typ, flags, off = struct.unpack_from("<IHHI", raw, fo + j * 12)
            prof_fields[lab] = (typ, flags, off)
    assert prof_fields is not None and label in prof_fields
    typ, flags, field_off = prof_fields[label]
    assert typ in (0, 1) and flags & 0x8000 and not flags & 0x6000
    profile_list = struct.unpack_from("<I", raw, data_off + 12)[0]
    prof = data_off + profile_list + 4
    list_off = struct.unpack_from("<I", raw, prof + field_off)[0]
    assert list_off != NULL
    q = data_off + list_off
    n = struct.unpack_from("<I", raw, q)[0]
    return q + 4, n


def test_real_user_profile_dap_parses(adapter):
    raw = _real_profile_bytes()
    assert raw[:20] == b"GFF V4.1PC  PSAVV2.1"
    parsed = adapter.parse_save(raw)
    assert parsed is not None
    assert parsed["kind"] == "da2_profile_dap"
    assert parsed["format"] == "GFF4-V4.1-PSAV"
    assert parsed["profile_type_version"] == "V2.1"
    assert parsed["build_number"] == 8524
    assert parsed["initial_build_number"] == 8524
    assert parsed["last_used_profile"] == "DefaultAccount"
    assert parsed["current_profile"] == "DefaultAccount"
    assert len(parsed["accounts"]) == 1
    account = parsed["accounts"][0]
    assert account["name"] == "DefaultAccount"
    assert account["achievements"] == []
    assert account["blob_unlocked"] == []
    lengths = {label: info["length"] for label, info in account["bitsets"].items()}
    assert lengths == {
        "26005": 16,
        "26012": 16,
        "26014": 128,
        "26015": 200,
        "26017": 200,
        "26018": 200,
    }
    assert all(info["set_bits"] == [] for info in account["bitsets"].values())
    assert account["bitset_ids"] == []
    assert parsed["unlocked"] == []
    assert parsed["unlocked_ids"] == []
    assert adapter.evaluate_save_unlocks(parsed) == []
    assert "0/50" in adapter.format_save(parsed)


def test_real_user_profile_bitset_unlocks_base_ids(adapter):
    raw = bytearray(_real_profile_bytes())
    payload, n = _v21_payload_offset(bytes(raw), 26005)
    assert n == 16
    # ID 0 is bit 0 of byte 0; ID 49 is bit 1 of byte 6. LSB-first.
    raw[payload] |= 1 << 0
    raw[payload + 6] |= 1 << 1
    parsed = adapter.parse_save(bytes(raw))
    assert parsed is not None
    assert parsed["accounts"][0]["bitset_ids"] == [0, 49]
    assert [slug for slug, _ in adapter.evaluate_save_unlocks(parsed)] == ["stone-cold", "epic"]


def test_real_user_profile_other_arrays_do_not_unlock(adapter):
    raw = bytearray(_real_profile_bytes())
    payload, n = _v21_payload_offset(bytes(raw), 26015)
    assert n == 200
    raw[payload] = 1
    parsed = adapter.parse_save(bytes(raw))
    assert parsed is not None
    assert parsed["accounts"][0]["bitsets"]["26015"]["nonzero_bytes"] == [0]
    assert adapter.evaluate_save_unlocks(parsed) == []


def test_real_user_profile_truncated_prefixes_are_rejected(adapter):
    raw = _real_profile_bytes()
    assert adapter.parse_save(raw) is not None
    # The last achievement array ends at byte 1164. Bytes after that are the
    # unread OPTS list, so a prefix that still contains every achievement array
    # remains a complete profile for tracking.
    achievement_end = 1164
    for n in range(achievement_end):
        assert adapter.parse_save(raw[:n]) is None, n
    for n in range(achievement_end, len(raw) + 1):
        assert adapter.parse_save(raw[:n]) is not None, n
