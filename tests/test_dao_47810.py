"""Dragon Age: Origins (47810): catalog, GFF4 profiles, discovery and save protection."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

STAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STAGE / "watcher"))

import save_protection as sp
import games
from games import dragon_age_origins_47810 as dao

NULL = 0xFFFFFFFF
DATA = json.loads((STAGE / "data/47810.json").read_text(encoding="utf-8"))


def blob(records, tail=b""):
    header = bytearray(128)
    header[:2] = b"3;"
    text = "".join(f"{n};default;{c}@" for n, c in records.items()).encode("ascii")
    return bytes(header) + text + b"\x00" + tail


def account(name="default", unlocked=(), *, local=True, rows=None):
    if rows is None:
        rows = [{"id": i, "new": True, "date": "27/12/2026"} for i in unlocked]
    records = {}
    if local:
        for i, n in dao.PC_GDA_ID_TO_SLUG.items():
            internal = next(k for k, v in dao.PC_ACHIEVEMENT_NAME_TO_SLUG.items() if v == n)
            records[internal] = 1 if i in unlocked else 0
    return {"name": name, "rows": rows, "blob": blob(records) if local else b""}


def profile(accounts=None, last="default", *, references=False, version=b"V4.0",
            file_type=b"PSAV", dword_flags=False):
    accounts = [account()] if accounts is None else accounts
    ref = 0x2000 if references else 0
    flag = 5 if dword_flags else 0
    templates = [
        (b"\x00" * 4, 16, [(26000, 5, 0, 0), (26001, 5, 0, 4), (26002, 14, 0, 8),
                          (26003, 1, 0xC000 | ref, 12)]),
        (b"PROF", 12, [(26004, 14, 0, 0), (26005, 0, 0x8000, 4),
                       (26006, 2, 0xC000 | ref, 8)]),
        (b"ACHV", 20, [(26007, 4, 0, 0), (26008, flag, 0, 4), (26009, flag, 0, 8 if dword_flags else 5),
                       (26010, 5, 0, 12), (26011, 14, 0, 16)]),
    ]
    start = 36 if version == b"V4.1" else 28
    table = bytearray()
    fields = bytearray()
    field_start = start + 16 * len(templates)
    for tag, size, fs in templates:
        table += tag + struct.pack("<III", len(fs), field_start + len(fields), size)
        for label, typ, flags, off in fs:
            fields += struct.pack("<III", label, (flags << 16) | typ, off)
    data = bytearray(16)

    def append(b):
        p = len(data)
        data.extend(b)
        return p

    def string(s):
        raw = s.encode("utf-16-le") + b"\x00\x00"
        return append(struct.pack("<I", len(raw) // 2) + raw)

    def struct_list(items):
        if references:
            offsets = [append(b) for b in items]
            return append(struct.pack("<I", len(items)) + b"".join(struct.pack("<I", p) for p in offsets))
        return append(struct.pack("<I", len(items)) + b"".join(items))

    encoded = []
    for a in accounts:
        rows = []
        for r in a["rows"]:
            b = bytearray(20)
            struct.pack_into("<I", b, 0, r["id"])
            if dword_flags:
                struct.pack_into("<II", b, 4, int(r.get("new", False)), int(r.get("online", False)))
            else:
                b[4] = int(r.get("new", False))
                b[5] = int(r.get("online", False))
            struct.pack_into("<iI", b, 12, r.get("count", 0), string(r.get("date", "")))
            rows.append(bytes(b))
        raw = a.get("blob", b"")
        bp = append(struct.pack("<I", len(raw)) + raw) if raw else NULL
        encoded.append(struct.pack("<III", string(a["name"]), bp, struct_list(rows)))
    lp = struct_list(encoded)
    struct.pack_into("<iiII", data, 0, 13263, 12000, string(last), lp)
    offset = start + len(table) + len(fields)
    head = b"GFF " + version + b"PC  " + file_type + b"V1.0" + struct.pack("<I", len(templates))
    if version == b"V4.1":
        head += struct.pack("<II", 0, NULL)
    head += struct.pack("<I", offset)
    return head + bytes(table + fields + data)


def slugs(raw, adapter=None):
    adapter = adapter or dao.DragonAgeOriginsAdapter()
    parsed = adapter.parse_save(raw)
    assert parsed is not None
    return {s for s, _ in adapter.evaluate_save_unlocks(parsed)}


def test_catalog():
    a = DATA["achievements"]
    assert DATA["appid"] == 47810
    assert DATA["count"] == len(a) == len(dao.CATALOG) == 62
    assert len({x["slug"] for x in a}) == 62
    assert sum(x["points"] for x in a) == DATA["totalPoints"] == 1000
    assert all(type(x["points"]) is int and x["points"] > 0 and x["points"] % 5 == 0 for x in a)
    assert DATA["description"].count(".") == 1 and DATA["description"].endswith(".")
    assert json.loads(json.dumps(DATA)) == DATA
    for x in a:
        rule = x["trigger_rule"]
        assert isinstance(rule, dict) and rule["type"] == "dao_profile_dap"
        assert dao.CATALOG[x["slug"]]["points"] == x["points"]
        if rule["verified"]:
            assert dao.PC_GDA_ID_TO_SLUG[rule["pc_gda_id"]] == x["slug"]
        else:
            assert rule["disabled"] is True and rule["pc_gda_id"] is None


def decode_gda(path):
    b = path.read_bytes()
    g = dao.Gff4File(b)
    assert g.file_type == b"G2DA"
    root = g.struct(0, g.data_offset)
    out = []
    for row in g.get(root, 10003, "list"):
        vals = []
        for label in range(10005, 10021):
            typ = g.templates[row[0]][2][label][0]
            vals.append(g.get(row, label, "string" if typ == 14 else "number"))
        out.append(vals)
    return out


def test_extracted_game_tables_match_catalog():
    rows = {}
    for p in sorted((STAGE / "tests/fixtures/dao_47810").glob("*.gda")):
        for r in decode_gda(p):
            assert r[0] not in rows
            rows[r[0]] = r
    assert len(rows) == 128
    assert len(dao.PC_GDA_ID_TO_SLUG) == 62
    assert len(set(dao.PC_GDA_ID_TO_SLUG.values())) == 62
    assert len(dao.PC_ACHIEVEMENT_NAME_TO_SLUG) == 62
    for a in DATA["achievements"]:
        rule = a["trigger_rule"]
        if not rule["verified"]:
            continue
        r = rows[rule["pc_gda_id"]]
        assert r[1] == rule["bioware_achievement_id"]
        assert r[2] == "default"
        assert r[3] == rule["title_strref"]
        assert r[5] == rule["description_strref"]
        assert r[8] == rule["bioware_icon"]
        assert r[11] == rule["official_points"]

@pytest.mark.parametrize("idx", sorted(dao.PC_GDA_ID_TO_SLUG))
def test_each_verified_achievement(idx):
    expected = {dao.PC_GDA_ID_TO_SLUG[idx]}
    assert slugs(profile([account(unlocked=[idx])])) == expected
    assert slugs(profile([account(unlocked=[idx], local=False)])) == expected


@pytest.mark.parametrize("references", [False, True])
@pytest.mark.parametrize("version", [b"V4.0", b"V4.1"])
@pytest.mark.parametrize("dword_flags", [False, True])
def test_profile_layouts(references, version, dword_flags):
    raw = profile([account("Warden", [0, 35])], last="Warden", references=references,
                  version=version, dword_flags=dword_flags)
    p = dao.parse_profile_dap(raw)
    assert p is not None
    assert (p["build"], p["first_build"], p["active_account"]) == (13263, 12000, "Warden")
    assert p["unlocked_indices"] == [0, 35]
    assert slugs(raw) == {"last-of-your-line", "awakening"}


def test_locked_progress_and_specializations_do_not_unlock():
    rows = [
        {"id": 0, "count": 1},
        {"id": 1, "online": True},
        {"id": 7, "new": True, "date": "1/1/2026"},
        {"id": 43, "new": True},
        {"id": 399, "new": True},
    ]
    assert slugs(profile([account(local=False, rows=rows)])) == set()
    local = blob({"SPC_CHAMPION": 1, "UNKNOWN": 1, "ACH_ADVANCE_CORRUPTED": 0},
                 tail=b"ACH_ADVANCE_LAST_OF_YOUR_LINE;default;1@")
    assert dao.parse_local_achievement_blob(local) == ['SPC_CHAMPION', 'UNKNOWN']
    assert slugs(profile([{"name": "default", "rows": [], "blob": local}])) == set()


def test_local_award_records_take_precedence():
    a = account(unlocked=[], rows=[{"id": 0, "new": True, "date": "1/1/2020"}])
    assert slugs(profile([a])) == set()
    a = account(unlocked=[0], rows=[])
    assert slugs(profile([a])) == {"last-of-your-line"}


@pytest.mark.parametrize("raw", [b"", b"short", bytes(128), bytes(128) + b"A;default;1",
                                  bytes(128) + b"A;default;x@", bytes(128) + b";default;1@"])
def test_incomplete_local_records(raw):
    assert dao.parse_local_achievement_blob(raw) == []


def test_account_selection():
    accounts = [account("first", [0]), account("Second", [1])]
    assert slugs(profile(accounts, last="Second")) == {"corrupted"}
    assert slugs(profile(accounts, last="second")) == {"last-of-your-line"}
    assert slugs(profile(accounts, last="missing")) == {"last-of-your-line"}
    assert slugs(profile([], last="")) == set()


@pytest.mark.parametrize("raw", [b"", b"GFF ", b"not a profile", b"{}", b"[]",
                                  profile(file_type=b"G2DA"), profile()[:30]])
def test_invalid_profiles(raw):
    assert dao.parse_profile_dap(raw) is None


def test_every_truncation_is_rejected():
    raw = profile([account(unlocked=[0, 1])])
    # The final bytes belong to the account list; all shorter prefixes lose data.
    for n in range(len(raw)):
        assert dao.parse_profile_dap(raw[:n]) is None, n


def test_corrupt_offsets_are_rejected():
    raw = bytearray(profile([account(unlocked=[0])]))
    off = struct.unpack_from("<I", raw, 24)[0]
    struct.pack_into("<I", raw, off + 12, 0x7FFFFFFF)
    assert dao.parse_profile_dap(bytes(raw)) is None
    raw = bytearray(profile())
    struct.pack_into("<I", raw, 20, 0xFFFFFFFF)
    assert dao.parse_profile_dap(bytes(raw)) is None


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("USERPROFILE", str(h))
    for k in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial", "LOCALAPPDATA"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(dao.sys, "platform", "linux")
    return h


def put(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return path


def test_documents_and_onedrive_discovery(home, tmp_path, monkeypatch):
    a = dao.DragonAgeOriginsAdapter()
    assert a.list_save_files() == []
    rel = Path("BioWare/Dragon Age/Settings")
    p1 = put(home / "Documents" / rel / "Profile.dap", profile())
    p2 = put(home / "OneDrive/Documents" / rel / "profile.DAP", profile())
    custom = tmp_path / "Cloud"
    monkeypatch.setenv("OneDrive", str(custom))
    p3 = put(custom / "Documents" / rel / "Profile.dap", profile())
    put(p1.parent / "Profile.dap.bak", profile())
    extra = put(tmp_path / "extra/Profile.dap", profile())
    found = a.list_save_files([str(extra.parent), str(p1.parent), str(tmp_path / "missing")])
    assert set(found) == {p1, p2, p3, extra}
    assert len(found) == 4
    assert a.list_save_files([str(extra)]).count(extra) == 1
    assert a.parse_save_path(p1, p1.read_bytes())["source"] == "profile_dap"
    assert a.parse_save_path(p1.with_name("other.dap"), p1.read_bytes()) is None
    assert "Dragon Age: Origins" in a.format_save(a.parse_save(p1.read_bytes()))


class Harness:
    def __init__(self, path):
        self.path = path
        self.adapter = dao.DragonAgeOriginsAdapter()
        self.w = SimpleNamespace(active_process=(47810, 1234), adapters={47810: self.adapter})
        self.g = sp.SaveProtection(self.w)

    def scan(self, raw=None):
        if raw is not None:
            put(self.path, raw)
        files = [self.path] if self.path.exists() else []
        self.g.begin_saves(47810, files)
        out = []
        if files:
            data = self.path.read_bytes()
            parsed = self.adapter.parse_save_path(self.path, data)
            if parsed is not None:
                result, current, cap = self.g.capture_save(
                    47810, self.adapter, parsed, lambda: self.adapter.evaluate_save_unlocks(parsed))
                snap = {"data": data, "sha256": hashlib.sha256(data).hexdigest(), "mtime": time.time()}
                out = self.g.save(47810, self.path, snap, parsed, result, current, cap)
        self.g.end_saves(47810)
        return {s for s, _ in out}


@pytest.fixture
def h(tmp_path):
    return Harness(tmp_path / "Profile.dap")


def test_existing_profile_is_baseline_then_live_transition(h):
    assert h.scan(profile([account(unlocked=[0])])) == set()
    assert h.scan(profile([account(unlocked=[0])])) == set()
    assert h.scan(profile([account(unlocked=[0, 1])])) == {"corrupted"}
    assert h.scan(profile([account(unlocked=[0, 1])])) == set()


def test_restart_and_new_downloaded_profile_are_baselines(h):
    assert h.scan() == set()
    assert h.scan(profile([account(unlocked=[0])])) == set()
    restarted = Harness(h.path)
    assert restarted.scan() == set()
    h.path.unlink()
    assert h.scan() == set()
    assert h.scan(profile([account(unlocked=[0, 1, 2])])) == set()


def test_account_switch_is_baseline(h):
    def make(last, first=(0,), second=(0, 1)):
        return profile([account("first", first), account("second", second)], last=last)
    assert h.scan(make("first")) == set()
    assert h.scan(make("second")) == set()
    assert h.scan(make("second", second=(0, 1, 2))) == {"conscripted"}
    h.g.update_process((47810, 1234), (47810, 5678))
    h.w.active_process = (47810, 5678)
    assert h.scan(make("first", first=(0, 3), second=(0, 1, 2))) == set()


def test_partial_write_does_not_replace_baseline(h):
    assert h.scan(profile([account(unlocked=[0])])) == set()
    good = profile([account(unlocked=[0, 1])])
    assert h.scan(good[:-5]) == set()
    assert h.scan(good) == {"corrupted"}


def test_imported_bulk_progress_and_offline_changes(h, monkeypatch):
    assert h.scan(profile([account(unlocked=[0])])) == set()
    assert h.scan(profile([account(unlocked=[0, 1, 2, 3, 4, 5])])) == set()
    h.w.active_process = None
    h.g.update_process((47810, 1234), None)
    h.g.last_running[47810] = time.monotonic() - 60
    monkeypatch.setattr(h.g, 'running', lambda appid: False)
    assert h.scan(profile([account(unlocked=[0, 1, 2, 3, 4, 5, 6])])) == set()


def test_rollback_then_new_completion(h):
    assert h.scan(profile([account(unlocked=[0, 1])])) == set()
    assert h.scan(profile([account(unlocked=[0])])) == set()
    assert h.scan(profile([account(unlocked=[0, 1])])) == {"corrupted"}


def test_only_profile_dap_is_evaluated(h):
    other = {"source": "live_bridge", "unlocked_indices": [0]}
    assert h.adapter.evaluate_save_unlocks(other) == []
    assert h.adapter.parse_save(json.dumps(other).encode()) is None
    assert h.adapter.poll_live() == []
    assert h.adapter.list_save_files([str(h.path)]) == []
    put(h.path, profile())
    assert h.adapter.list_save_files([str(h.path)]) == [h.path]


def test_registration_and_protection_wiring():
    init = (STAGE / "watcher/games/__init__.py").read_text()
    assert "47810: DragonAgeOriginsAdapter" in init
    assert "from .dragon_age_origins_47810 import DragonAgeOriginsAdapter" in init
    assert 47810 in sp.HANDLED
    assert 47810 in games.DEFAULT_ACTIVE_APPIDS
    assert isinstance(games.create_adapters([47810])[47810], dao.DragonAgeOriginsAdapter)
    from games.base import GameAdapter
    assert issubclass(dao.DragonAgeOriginsAdapter, GameAdapter)
    a = dao.DragonAgeOriginsAdapter()
    g = sp.SaveProtection(SimpleNamespace(active_process=None, adapters={47810: a}))
    g.attach(47810, a)
    assert getattr(a.evaluate_save_unlocks, "_save_protection", False)


def test_icons_and_artwork():
    from PIL import Image
    root = STAGE / "data/icons/47810"
    expected = {a["slug"] + ".png" for a in DATA["achievements"]}
    assert {p.name for p in root.glob("*.png")} == expected
    assert {p.name for p in (root / "locked").glob("*.png")} == expected
    hashes = set()
    for name in sorted(expected):
        with Image.open(root / name) as im, Image.open(root / "locked" / name) as locked:
            assert im.format == locked.format == "PNG"
            assert im.size == locked.size == (256, 256)
            hashes.add(hashlib.sha256(im.convert("RGBA").tobytes()).hexdigest())
            r, g, b, _ = locked.convert("RGBA").split()
            assert r.tobytes() == g.tobytes() == b.tobytes()
    assert len(hashes) == 62
    with Image.open(STAGE / "data/headers/47810-thumb.jpg") as thumb:
        assert thumb.width > thumb.height
    with Image.open(STAGE / "data/headers/47810-hero.jpg") as hero:
        assert hero.width > hero.height
