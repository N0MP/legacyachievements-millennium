#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
i686-w64-mingw32-g++ -std=c++17 -shared -O2 -Wall -Wextra -Wpedantic -Werror -s -static -static-libgcc -static-libstdc++ \
  -o lb2_dinput8_bridge.dll lb2_dinput8_bridge.cpp lb2_dinput8_bridge.def
python3 - <<'PY'
import hashlib, json
from pathlib import Path
p = Path("catalog.json")
if p.exists():
    c = json.loads(p.read_text())
    c["bridge"]["sha256"] = hashlib.sha256(Path("lb2_dinput8_bridge.dll").read_bytes()).hexdigest()
    p.write_text(json.dumps(c, indent=2, ensure_ascii=False) + "\n")
PY
