"""Install or remove the four-module Bionic Commando live achievement bridge."""
import argparse, json, os, re, shutil, struct, zlib
from pathlib import Path
from . import bionic_patch_bundle as pb

HERE = Path(__file__).resolve().parents[2] / "extras" / "bionic_21670"
MODULES = {
    "challenge": "compiled/win32/data/lib/managers/ChallengeManager.luc",
    "objectives": "compiled/win32/data/lib/managers/ObjectivesManager.luc",
    "ending": "compiled/win32/data/lib/units/boss/Terracotta/Terracotta.luc",
    "zones": "compiled/win32/data/lib/managers/ZonesManager.luc",
}
ALIASES = {k: "legacyachievements/original_" + k + ".luc" for k in MODULES}
LEGACY_ALIAS = "legacyachievements/original_target.luc"

def lua_string(s):
    out = ['"']
    for b in s.encode("utf-8"):
        if b == 34: out.append('\\"')
        elif b == 92: out.append("\\\\")
        elif b < 32 or b == 127: out.append("\\%03d" % b)
        else: out.append(chr(b))
    out.append('"')
    return "".join(out)

def render(kind, alias, event_path):
    template = (HERE / "wrapper.lua").read_text(encoding="utf-8")
    values = {
        "__ORIGINAL_PATH__": lua_string(alias),
        "__EVENT_PATH__": lua_string(str(event_path)),
        "__MODULE_KIND__": lua_string(kind),
    }
    # Replace only the template declarations, in a single pass.
    def sub(m):
        return m.group(1) + values[m.group(2)]
    result, n = re.subn(
        r'^(local (?:original_path|event_path|module_kind) = )"(__ORIGINAL_PATH__|__EVENT_PATH__|__MODULE_KIND__)"$',
        sub, template, flags=re.M)
    if n != 3:
        raise ValueError("wrapper template declarations missing")
    return result.encode("latin1")

def read_game_scripts(game_dir, wanted):
    """Read originals from the user's bundles/game.lhd and .fcl archives."""
    bundles = Path(game_dir) / "bundles"
    data = (bundles / "game.lhd").read_bytes()
    pos = 0
    def i32():
        nonlocal pos
        v = struct.unpack_from("<i", data, pos)[0]
        pos += 4
        return v
    strings = []
    for _ in range(i32()):
        end = data.index(b"\0", pos)
        strings.append(data[pos:end].decode("latin1"))
        pos = end + 1
    files = []
    for _ in range(i32()):
        d, f, size, _ = i32(), i32(), i32(), i32()
        d, f = pb.norm(strings[d]), pb.norm(strings[f])
        files.append((d + "/" + f if d else f, size))
    requested = list(wanted)
    wanted = {pb.norm(w) for w in requested}
    found = {w: [] for w in wanted}
    for _ in range(i32()):
        name = pb.norm(strings[i32()])
        n = i32()
        ids = [i32() for _ in range(n)]
        offs = [i32() for _ in range(n)]
        selected = [(j, offs[k]) for k, j in enumerate(ids) if files[j][0] in wanted]
        if not selected:
            continue
        base = name.split("/")[-1]
        if not base.endswith(".fcl"):
            base += ".fcl"
        archive = bundles / base
        if not archive.exists():
            continue
        with archive.open("rb") as f:
            nb = struct.unpack("<i", f.read(4))[0]
            f.read(4)
            blocks = [struct.unpack("<Ii", f.read(8)) for _ in range(nb)]
            cache = {}
            def block(b):
                if b not in cache:
                    off, size = blocks[b]
                    f.seek(off)
                    raw = f.read(size)
                    cache[b] = raw if size == 65536 else zlib.decompress(raw)
                return cache[b]
            for j, off in selected:
                path, size = files[j]
                out = bytearray()
                while len(out) < size:
                    p = off + len(out)
                    b = block(p // 65536)
                    take = min(size - len(out), 65536 - p % 65536)
                    part = b[p % 65536:p % 65536 + take]
                    if len(part) != take:
                        raise ValueError("truncated archive entry: " + path)
                    out.extend(part)
                found[path].append(bytes(out))
    result = {}
    for path, copies in found.items():
        if not copies:
            raise FileNotFoundError("game script not found: " + path)
        if any(c != copies[0] for c in copies[1:]):
            raise RuntimeError("different copies of game script: " + path)
        result[path] = copies[0]
    return {w: result[pb.norm(w)] for w in requested}

def _parent(root, path):
    parts = path.replace("\\", "/").strip("/").split("/")
    node = root
    for p in parts[:-1]:
        key = next((k for k in node["dirs"] if pb.norm(k) == pb.norm(p)), None)
        if key is None:
            return None, parts[-1]
        node = node["dirs"][key]
    key = next((k for k in node["files"] if pb.norm(k) == pb.norm(parts[-1])), parts[-1])
    return node, key

def _remove(root, path):
    node, key = _parent(root, path)
    if node is not None:
        return node["files"].pop(key, None)
    return None

def _unwrap(root, state):
    """Recover the underlying mods from a bridge bundle changed by the user."""
    wrappers = state.get("wrappers", {})
    for kind, target in MODULES.items():
        alias = ALIASES[kind]
        wrapped = pb.find(root, alias)
        current = pb.find(root, target)
        if wrapped is None:
            if current is not None and pb.sha(current) == wrappers.get(kind):
                raise RuntimeError("bridge original is missing: " + alias)
            continue
        if kind not in wrappers:
            raise RuntimeError("patch.bundle already contains bridge files; refusing to nest or overwrite them")
        if current is not None and pb.sha(current) == wrappers[kind]:
            node, key = _parent(root, target)
            if "base_targets" in state and kind not in state["base_targets"]:
                del node["files"][key]
            else:
                node["files"][key] = (node["files"][key][0], wrapped)
        elif current is not None and current.startswith(b"-- LegacyAchievements live bridge for Bionic Commando"):
            raise RuntimeError("bridge wrapper was modified; leaving patch.bundle unchanged: " + target)
        _remove(root, alias)
    if pb.find(root, LEGACY_ALIAS) is not None:
        raise RuntimeError("legacy bridge files found; leaving patch.bundle unchanged")
    for key in list(root["dirs"]):
        d = root["dirs"][key]
        if pb.norm(key) == "legacyachievements" and not d["dirs"] and not d["files"]:
            del root["dirs"][key]

def install(bundle_path, state_path, event_path, originals=None):
    bundle_path, state_path = Path(bundle_path), Path(state_path)
    if bundle_path.is_symlink() or state_path.is_symlink():
        raise RuntimeError("refusing to replace a symbolic link")
    existed = bundle_path.exists()
    current = bundle_path.read_bytes() if existed else None
    state = json.loads(state_path.read_text()) if state_path.exists() else None
    root, reserved = pb.parse(current) if existed else ({"dirs": {}, "files": {}}, 0)

    if state and state.get("pending"):
        # Recover if the process stopped between writing the bundle and its state.
        pending = state["pending"]
        if current is None or pb.sha(current) != state["installed_sha256"]:
            if (pb.sha(current) if current is not None else None) == pending["before_sha256"]:
                state = pending["previous"]

    owned = bool(state and current is not None and pb.sha(current) == state["installed_sha256"])
    if owned:
        base = Path(state["backup"]).read_bytes() if state["backup"] else None
        if base is not None and state.get("backup_sha256") and pb.sha(base) != state["backup_sha256"]:
            raise RuntimeError("patch.bundle backup has changed; leaving the installation unchanged")
        root, reserved = pb.parse(base) if base is not None else ({"dirs": {}, "files": {}}, 0)
        backup = state["backup"]
        base_existed = base is not None
    else:
        aliases = list(ALIASES.values()) + [LEGACY_ALIAS]
        if any(pb.find(root, alias) is not None for alias in aliases):
            if not state or not state.get("wrappers"):
                raise RuntimeError("patch.bundle already contains bridge files; refusing to nest or overwrite them")
            _unwrap(root, state)
            base_existed = True
            base = pb.build(root, reserved)
        else:
            base_existed = existed
            base = current
        backup = None
        if base_existed:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            backup_path = state_path.parent / ("patch.bundle." + pb.sha(base)[:16] + ".backup")
            if backup_path.exists():
                if backup_path.read_bytes() != base:
                    raise RuntimeError("existing patch.bundle backup does not match its contents")
            elif base == current:
                shutil.copy2(bundle_path, backup_path)
            else:
                pb.atomic(backup_path, base)
            backup = str(backup_path)
            # Keep the exact pre-merge file as well when later mods were added.
            if current is not None and current != base:
                changed_path = state_path.parent / ("patch.bundle." + pb.sha(current)[:16] + ".backup")
                if not changed_path.exists():
                    pb.atomic(changed_path, current)

    originals = {pb.norm(k): v for k, v in (originals or {}).items()}
    wrappers = {}
    base_targets = [kind for kind, target in MODULES.items() if pb.find(root, target) is not None]
    for kind, target in MODULES.items():
        alias = ALIASES[kind]
        original = pb.find(root, target)
        if original is None:
            original = originals.get(pb.norm(target))
        if original is None:
            raise FileNotFoundError("original script required: " + target)
        if pb.find(root, alias) is not None:
            raise RuntimeError("bridge alias already exists: " + alias)
        pb.put(root, alias, original)
        wrapper = render(kind, alias, event_path)
        wrappers[kind] = pb.sha(wrapper)
        pb.put(root, target, wrapper)

    result = pb.build(root, reserved)
    pb.parse(result)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    if current is not None:
        if not bundle_path.exists() or bundle_path.read_bytes() != current:
            raise RuntimeError("patch.bundle changed during installation; retrying later")
    elif bundle_path.exists():
        raise RuntimeError("patch.bundle appeared during installation; retrying later")
    record = {
        "installed_sha256": pb.sha(result),
        "backup": backup,
        "backup_sha256": pb.sha(base) if base is not None else None,
        "base_existed": base_existed,
        "targets": MODULES,
        "aliases": ALIASES,
        "wrappers": wrappers,
        "base_targets": base_targets,
        "bundle": str(bundle_path.resolve()),
    }
    if current != result:
        previous = dict(state) if state else None
        if previous:
            previous.pop("pending", None)
        pending = dict(record)
        pending["pending"] = {
            "before_sha256": pb.sha(current) if current is not None else None,
            "previous": previous,
        }
        pb.atomic(state_path, json.dumps(pending, indent=2).encode())
        pb.atomic(bundle_path, result)
    encoded = json.dumps(record, indent=2).encode()
    if not state_path.exists() or state_path.read_bytes() != encoded:
        pb.atomic(state_path, encoded)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=["install", "uninstall"])
    ap.add_argument("--game-dir", required=True)
    ap.add_argument("--local-appdata", default=os.environ.get("LOCALAPPDATA"))
    args = ap.parse_args()
    if not args.local_appdata:
        ap.error("--local-appdata or LOCALAPPDATA is required")
    game = Path(args.game_dir)
    bundle = game / "bundles" / "patch.bundle"
    la = Path(args.local_appdata) / "LegacyAchievements"
    state = la / "bionic_21670" / "state.json"
    if args.action == "uninstall":
        pb.uninstall(bundle, state)
        return
    la.mkdir(parents=True, exist_ok=True)
    event = la / "bionic_21670_events.jsonl"
    originals = read_game_scripts(game, MODULES.values())
    install(bundle, state, str(event), originals)

if __name__ == "__main__":
    main()
