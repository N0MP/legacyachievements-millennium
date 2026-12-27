#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
i686-w64-mingw32-g++ -std=c++17 -shared -O2 -Wall -Wextra -Wpedantic -s -static -static-libgcc -static-libstdc++ -o fearxp2_winmm_bridge.dll fearxp2_winmm_bridge.cpp fearxp2_winmm_bridge.def
