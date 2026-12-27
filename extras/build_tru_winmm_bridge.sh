#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
i686-w64-mingw32-g++ -shared -O2 -Wall -Wextra -Werror -s -static -static-libgcc -static-libstdc++ -o tru_winmm_bridge.dll tru_winmm_bridge.cpp tru_winmm_bridge.def
