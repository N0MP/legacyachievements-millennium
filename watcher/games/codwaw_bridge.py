"""Build and install reversible, equal-length World at War GSC/CSC telemetry patches."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import struct
import zipfile
import zlib
from pathlib import Path

LOG = logging.getLogger(__name__)
SCRIPTS = (
    "maps/_utility.gsc",
    "animscripts/banzai.gsc",
    "maps/ber2_event2.gsc",
    "maps/oki3.gsc",
    "maps/oki3_courtyard.gsc",
    "clientscripts/_collectibles.csc",
)
LEVELS = ("mak", "pel1", "pel2", "sniper", "see1", "pel1a", "pel1b", "see2",
          "ber1", "ber2", "pby_fly", "oki2", "oki3", "ber3", "ber3b")
ZOMBIE_MAPS = ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory")
SP_ZONES = set(LEVELS + ZOMBIE_MAPS + (
    "common", "common_zombie", "code_post_gfx", "code_post_gfx_zombie", "patch",
    "patch_sp", "ui", "outro", "credits", "zombiemode", "dlc", "dlc2", "dlc3",
    "common_dlc", "common_dlc2", "common_dlc3", "patch_dlc", "patch_dlc2", "patch_dlc3",
))
MOD_ARCHIVE = "zzz_legacyachievements_10090.iwd"
MOD_MARKER = "legacyachievements_10090.txt"
MAX_FF = 512 * 1024 * 1024
MAX_SCRIPT = 4 * 1024 * 1024

TOKEN = re.compile(
    r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/|/#|#/|'
    r'[ \t\r\n]+|[A-Za-z_][A-Za-z0-9_]*|[\s\S]'
)

SERVER_HELPER = r"""
la_waw_award( la_id )
{
 self GiveAchievement( la_id );
 if( !IsDefined( self ) || !IsPlayer( self ) ) { return; }
 if( GetDvar( "systemlink" ) == "1" || GetDvar( "onlinegame" ) == "1" || IsSplitScreen() ) { return; }
 if( GetPlayers().size > 1 ) { return; }
 if( maps\_cheat::is_cheating() || common_scripts\utility::flag( "has_cheated" ) ) { return; }
 la_name = "la_waw_" + la_id;
 SetDvar( la_name, "0" );
 SetDvar( la_name, "1" );
}
"""

CLIENT_HELPER = r"""
la_waw_client_award( la_client, la_id )
{
 GiveAchievement( la_client, la_id );
 if( GetDvarInt( "systemlink" ) == 0 && GetDvarInt( "onlinegame" ) == 0 )
 {
  la_name = "la_waw_" + la_id;
  SetClientDvar( la_name, "0" );
  SetClientDvar( la_name, "1" );
 }
}
"""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, data: bytes):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".la-waw.tmp")
    try:
        with tmp.open("wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            try:
                shutil.copymode(path, tmp)
            except OSError:
                pass
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def tokens(text: str):
    return TOKEN.findall(text)


def is_instrumented(data: bytes) -> bool:
    return b"la_waw_award" in data or b"la_waw_client_award" in data


def instrument(data: bytes, script: str, fixed_length: bool = False) -> bytes:
    """Replace direct award calls with wrappers that preserve the original award."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("Script must be bytes")
    if len(data) > MAX_SCRIPT or b"\0" in data:
        raise ValueError("Invalid script")
    if is_instrumented(data):
        return bytes(data)
    text = bytes(data).decode("latin1")
    ts = tokens(text)
    client = script.lower().endswith(".csc")
    count = 0
    for i, tok in enumerate(ts):
        if tok.lower() != "giveachievement":
            continue
        j = i + 1
        while j < len(ts) and (ts[j].isspace() or ts[j].startswith("//") or
                               (ts[j].startswith("/*"))):
            j += 1
        if j < len(ts) and ts[j] == "(":
            ts[i] = "la_waw_client_award" if client else "la_waw_award"
            count += 1
    if not count:
        return bytes(data)
    helper = CLIENT_HELPER if client else SERVER_HELPER
    result = ("".join(ts) + "\n" + helper).encode("latin1")
    if not fixed_length:
        return result

    # Preserve every byte offset in the fastfile by reclaiming comments and whitespace.
    out = []
    for tok in ts:
        if tok.startswith("//") or tok.startswith("/*"):
            tok = "\n" if ("\n" in tok or "\r" in tok or tok.startswith("//")) else " "
        if tok and all(c in " \t\r\n" for c in tok):
            tok = "\n" if ("\n" in tok or "\r" in tok) else " "
            if out and out[-1] in (" ", "\n"):
                if tok == "\n":
                    out[-1] = "\n"
                continue
        out.append(tok)
    compact_helper = []
    for tok in tokens(helper):
        if tok and all(c in " \t\r\n" for c in tok):
            tok = " "
        compact_helper.append(tok)
    compact = ("".join(out).rstrip() + "\n" + "".join(compact_helper).strip() + "\n").encode("latin1")
    if len(compact) > len(data):
        raise ValueError(f"Not enough space to instrument {script}")
    return compact + b" " * (len(data) - len(compact))


def decompress_ff(data: bytes) -> bytes:
    if len(data) < 13 or data[:8] != b"IWffu100":
        raise ValueError("Not an unsigned World at War fastfile")
    if struct.unpack_from("<I", data, 8)[0] != 387:
        raise ValueError("Unsupported World at War fastfile version")
    try:
        d = zlib.decompressobj()
        payload = d.decompress(data[12:], MAX_FF + 1)
        if len(payload) > MAX_FF or d.unconsumed_tail:
            raise ValueError("Fastfile is too large")
        if not d.eof:
            raise ValueError("Truncated fastfile")
        if d.unused_data:
            raise ValueError("Unexpected trailing fastfile data")
    except zlib.error as e:
        raise ValueError(f"Invalid compressed fastfile: {e}") from e
    return payload


def extract_scripts(payload: bytes) -> list[tuple[str, int, int]]:
    found = []
    for script in SCRIPTS:
        variants = {script, script.replace("/", "\\")}
        for name in sorted(variants):
            needle = name.encode("ascii") + b"\0"
            pos = 0
            while True:
                idx = payload.find(needle, pos)
                if idx < 0:
                    break
                pos = idx + len(needle)
                if idx < 12:
                    continue
                name_ptr, length, buf_ptr = struct.unpack_from("<III", payload, idx - 12)
                if name_ptr not in (0xFFFFFFFF, 0xFFFFFFFE) or buf_ptr not in (0xFFFFFFFF, 0xFFFFFFFE):
                    continue
                start = idx + len(needle)
                end = start + length
                if not 0 < length <= MAX_SCRIPT or end >= len(payload):
                    continue
                if payload[end] != 0 or b"\0" in payload[start:end]:
                    continue
                found.append((script, start, end))
    found.sort(key=lambda x: x[1])
    for a, b in zip(found, found[1:]):
        if a[2] >= b[1]:
            raise ValueError("Overlapping fastfile scripts")
    return found


def patch_fastfile(data: bytes) -> tuple[bytes, list[str]]:
    payload = decompress_ff(data)
    records = extract_scripts(payload)
    changed = []
    buf = bytearray(payload)
    for script, start, end in records:
        old = payload[start:end]
        new = instrument(old, script, fixed_length=True)
        if new != old:
            if len(new) != len(old):
                raise ValueError("Fastfile patch changed script length")
            buf[start:end] = new
            changed.append(script)
    if not changed:
        return data, []
    result = data[:12] + zlib.compress(bytes(buf), 6)
    if decompress_ff(result) != bytes(buf):
        raise ValueError("Fastfile verification failed")
    return result, changed


def is_sp_zone(path: Path) -> bool:
    name = path.name.lower()
    if not name.endswith(".ff") or name.startswith("localized_"):
        return False
    stem = name[:-3]
    if stem in SP_ZONES:
        return True
    if stem.endswith("_patch") and stem[:-6] in SP_ZONES:
        return True
    return False


def file_sig(path: Path):
    st = path.stat()
    return [st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def _load_manifest(path: Path):
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("files"), dict):
            return d
    except (OSError, ValueError):
        pass
    return {"files": {}}


def install_fastfiles(game: Path, backup_root: Path, running=lambda: False) -> dict:
    """Patch installed single-player zones, retaining the original compressed files."""
    game = Path(game)
    zone = next((p for p in game.iterdir() if p.is_dir() and p.name.lower() == "zone"), None)
    if zone is None:
        raise FileNotFoundError(f"World at War zone directory not found in {game}")
    gid = sha(str(game.resolve()).lower().encode("utf-8"))[:16]
    base = Path(backup_root) / gid
    manifest_path = base / "manifest.json"
    manifest = _load_manifest(manifest_path)
    report = {"patched": [], "unchanged": [], "errors": []}

    def save_manifest():
        atomic_write(manifest_path, json.dumps(manifest, indent=2, sort_keys=True).encode())

    for lang in sorted(zone.iterdir()):
        if not lang.is_dir():
            continue
        for ff in sorted(lang.iterdir()):
            if not ff.is_file() or not is_sp_zone(ff):
                continue
            rel = ff.relative_to(game).as_posix()
            try:
                sig = file_sig(ff)
                entry = manifest["files"].get(rel)
                if entry and entry.get("sig") == sig:
                    report["unchanged"].append(rel)
                    continue
                if running():
                    return report
                original = ff.read_bytes()
                patched, changed = patch_fastfile(original)
                if changed:
                    if running():
                        return report
                    backup = base / "original" / rel
                    # The current file is unpatched, so it is the original or a game update.
                    atomic_write(backup, original)
                    if file_sig(ff) != sig:
                        raise OSError(f"Fastfile changed during installation: {ff}")
                    entry = {
                        "backup": str(backup),
                        "original_sha256": sha(original),
                        "patched_sha256": sha(patched),
                        "scripts": changed,
                    }
                    # Record recovery information before replacing the game file.
                    manifest["files"][rel] = entry
                    save_manifest()
                    atomic_write(ff, patched)
                    report["patched"].append(rel)
                else:
                    report["unchanged"].append(rel)
                    if not entry:
                        entry = {}
                        manifest["files"][rel] = entry
                entry["sig"] = file_sig(ff)
                save_manifest()
            except (OSError, ValueError, struct.error) as e:
                report["errors"].append(f"{rel}: {e}")
                LOG.warning("World at War telemetry installation skipped %s: %s", ff, e)
    return report


def restore_fastfiles(game: Path, backup_root: Path, running=lambda: False) -> list[str]:
    game = Path(game)
    if running():
        raise OSError("Close World at War before restoring fastfiles")
    gid = sha(str(game.resolve()).lower().encode("utf-8"))[:16]
    base = Path(backup_root) / gid
    manifest_path = base / "manifest.json"
    manifest = _load_manifest(manifest_path)
    restored = []
    for rel, entry in list(manifest["files"].items()):
        if not entry.get("backup"):
            del manifest["files"][rel]
            continue
        ff = game / rel
        backup = Path(entry["backup"])
        if ff.is_file() and sha(ff.read_bytes()) == entry.get("patched_sha256"):
            original = backup.read_bytes()
            if sha(original) != entry.get("original_sha256"):
                raise ValueError(f"Backup checksum mismatch: {backup}")
            atomic_write(ff, original)
            restored.append(rel)
        del manifest["files"][rel]
    if manifest_path.exists():
        atomic_write(manifest_path, json.dumps(manifest, indent=2, sort_keys=True).encode())
    return restored


def _norm(name: str) -> str:
    return name.replace("\\", "/").lower()


def install_mod_overlay(mod: Path) -> bool:
    """Instrument scripts overridden by an existing user mod without replacing its files."""
    mod = Path(mod)
    target = mod / MOD_ARCHIVE
    selected: dict[str, bytes] = {}

    def take(name, data):
        key = _norm(name)
        if key in SCRIPTS:
            selected[key] = data

    ff = mod / "mod.ff"
    if ff.is_file():
        payload = decompress_ff(ff.read_bytes())
        for script, start, end in extract_scripts(payload):
            take(script, payload[start:end])

    archives = [p for p in mod.iterdir() if p.is_file() and p.suffix.lower() == ".iwd"
                and p.name.lower() != MOD_ARCHIVE]
    # Later alphabetical archives take precedence.
    for archive in sorted(archives, key=lambda p: p.name.lower()):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if _norm(info.filename) in SCRIPTS:
                    if info.file_size > MAX_SCRIPT:
                        raise ValueError("Mod script is too large")
                    take(info.filename, z.read(info))

    # Loose files have the highest priority. Handle those separately below.
    loose = {}
    for script in SCRIPTS:
        p = mod.joinpath(*script.split("/"))
        if p.is_file():
            loose[script] = p

    entries = {}
    for script, data in selected.items():
        if script in loose:
            continue
        new = instrument(data, script)
        if new != data or is_instrumented(data):
            entries[script] = new

    changed = False
    if entries:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, data in [(MOD_MARKER, b"LegacyAchievements 10090\n")] + sorted(entries.items()):
                info = zipfile.ZipInfo(name, (2008, 11, 11, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, data)
        data = buf.getvalue()
        if target.exists():
            with zipfile.ZipFile(target) as z:
                if MOD_MARKER not in z.namelist():
                    raise FileExistsError(f"Refusing to overwrite unrelated archive {target}")
        if not target.exists() or target.read_bytes() != data:
            atomic_write(target, data)
            changed = True
    elif target.exists():
        with zipfile.ZipFile(target) as z:
            owned = MOD_MARKER in z.namelist()
        if owned:
            target.unlink()
            changed = True

    for script, p in loose.items():
        old = p.read_bytes()
        new = instrument(old, script)
        if new != old:
            backup = p.with_name(p.name + ".legacyachievements-backup")
            atomic_write(backup, old)
            atomic_write(p, new)
            changed = True
    return changed
