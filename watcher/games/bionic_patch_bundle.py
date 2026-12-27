"""Build or merge a Bionic Commando BNDL v2 patch.bundle without losing existing entries."""
import hashlib, json, os, shutil, struct, tempfile
from pathlib import Path

def norm(p):
    return p.replace("\\", "/").strip("/").lower()

def parse(data):
    if len(data) < 16:
        raise ValueError("bundle too short")
    magic, version, size, reserved = struct.unpack_from("<4sIII", data)
    if magic != b"BNDL" or version != 2 or not 16 <= size <= len(data):
        raise ValueError("unsupported patch.bundle")
    root = {"dirs": {}, "files": {}}
    stack = [root]
    i = 16
    while i < size:
        tag = data[i]; i += 1
        if tag == 3:
            if len(stack) == 1:
                # The public debug-menu bundle ends with a root terminator.
                if i == size:
                    break
                raise ValueError("unbalanced bundle directory")
            stack.pop()
            continue
        if tag == 0:
            continue
        if tag == 1:
            flag = data[i]; i += 1
        elif tag == 2:
            off, length, flag = struct.unpack_from("<QIB", data, i); i += 13
            if off < size or off + length > len(data):
                raise ValueError("bundle entry out of range")
        else:
            raise ValueError(f"unknown bundle entry {tag}")
        end = data.index(b"\0", i, size)
        name = data[i:end].decode("latin1"); i = end + 1
        if not name or name in (".", "..") or "/" in name or "\\" in name:
            raise ValueError("invalid bundle name")
        node = stack[-1]
        kind = "dirs" if tag == 1 else "files"
        if any(norm(k) == norm(name) for k in list(node["dirs"]) + list(node["files"])):
            raise ValueError("duplicate bundle entry")
        if tag == 1:
            child = {"dirs": {}, "files": {}, "flag": flag}
            node["dirs"][name] = child
            stack.append(child)
        else:
            node["files"][name] = (flag, data[off:off + length])
    if len(stack) != 1:
        raise ValueError("unterminated bundle directory")
    return root, reserved

def flatten(root, prefix=""):
    out = {}
    for n, d in root["dirs"].items():
        out.update(flatten(d, prefix + n + "/"))
    for n, (_, b) in root["files"].items():
        out[prefix + n] = b
    return out

def find(node, path):
    parts = path.replace("\\", "/").strip("/").split("/")
    for p in parts[:-1]:
        key = next((k for k in node["dirs"] if norm(k) == norm(p)), None)
        if key is None:
            return None
        node = node["dirs"][key]
    key = next((k for k in node["files"] if norm(k) == norm(parts[-1])), None)
    return None if key is None else node["files"][key][1]

def put(node, path, content):
    parts = path.replace("\\", "/").strip("/").split("/")
    if any(not p or p in (".", "..") for p in parts):
        raise ValueError("invalid path")
    for p in parts[:-1]:
        if any(norm(k) == norm(p) for k in node["files"]):
            raise ValueError("file/directory conflict")
        key = next((k for k in node["dirs"] if norm(k) == norm(p)), None)
        if key is None:
            key = p
            node["dirs"][key] = {"dirs": {}, "files": {}, "flag": 1}
        node = node["dirs"][key]
    p = parts[-1]
    if any(norm(k) == norm(p) for k in node["dirs"]):
        raise ValueError("file/directory conflict")
    key = next((k for k in node["files"] if norm(k) == norm(p)), p)
    flag = node["files"][key][0] if key in node["files"] else 1
    node["files"][key] = (flag, content)

def build(root, reserved=0):
    # First pass computes index size; second pass writes absolute offsets.
    def encode(start):
        out = bytearray()
        payload = bytearray()
        def walk(node):
            for name, child in node["dirs"].items():
                out.extend(bytes([1, child.get("flag", 1)]))
                out.extend(name.encode("latin1") + b"\0")
                walk(child)
                out.append(3)
            for name, (flag, content) in node["files"].items():
                out.extend(struct.pack("<BQIB", 2, start + len(payload), len(content), flag))
                out.extend(name.encode("latin1") + b"\0")
                payload.extend(content)
        walk(root)
        out.append(3)
        return out, payload
    index, _ = encode(0)
    size = 16 + len(index)
    index, payload = encode(size)
    return struct.pack("<4sIII", b"BNDL", 2, size, reserved) + index + payload

def sha(b):
    return hashlib.sha256(b).hexdigest()

def atomic(path, data):
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def install(bundle_path, target, make_wrapper, state_path, fallback_original=None):
    """Install a wrapper around the current target, preserving other mods.
    make_wrapper(original_bytes, alias_path) returns Lua source bytes.
    state_path must be outside the game's bundles directory."""
    bundle_path = Path(bundle_path)
    state_path = Path(state_path)
    existed = bundle_path.exists()
    current = bundle_path.read_bytes() if existed else None
    root, reserved = parse(current) if existed else ({"dirs": {}, "files": {}}, 0)
    state = json.loads(state_path.read_text()) if state_path.exists() else None
    alias = "legacyachievements/original_target.luc"

    if state and current is not None and sha(current) == state["installed_sha256"]:
        # Reinstall from the pre-bridge archive, retaining any existing mod.
        base = Path(state["backup"]).read_bytes() if state["backup"] else None
        root, reserved = parse(base) if base is not None else ({"dirs": {}, "files": {}}, 0)
        backup = state["backup"]
        base_existed = base is not None
    else:
        if state and find(root, alias) is not None:
            raise RuntimeError("patch.bundle changed after installation; refusing to nest or overwrite bridge files")
        base_existed = existed
        backup = None
        if existed:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            backup_path = state_path.parent / ("patch.bundle." + sha(current)[:16] + ".backup")
            if not backup_path.exists():
                shutil.copy2(bundle_path, backup_path)
            backup = str(backup_path)

    original = find(root, target)
    if original is None:
        original = fallback_original
    if original is None:
        raise FileNotFoundError("original target script is required")
    if find(root, alias) is not None:
        raise RuntimeError("bridge alias path already exists")
    put(root, alias, original)
    put(root, target, make_wrapper(original, alias))
    result = build(root, reserved)
    parse(result)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    atomic(bundle_path, result)
    atomic(state_path, json.dumps({
        "installed_sha256": sha(result),
        "backup": backup,
        "base_existed": base_existed,
        "target": target,
        "alias": alias,
    }, indent=2).encode())

def uninstall(bundle_path, state_path):
    bundle_path = Path(bundle_path)
    state_path = Path(state_path)
    if not state_path.exists():
        return
    state = json.loads(state_path.read_text())
    if bundle_path.exists():
        if sha(bundle_path.read_bytes()) != state["installed_sha256"]:
            raise RuntimeError("patch.bundle was modified after installation; leaving it unchanged")
        if state["base_existed"]:
            atomic(bundle_path, Path(state["backup"]).read_bytes())
        else:
            bundle_path.unlink()
    state_path.unlink()
