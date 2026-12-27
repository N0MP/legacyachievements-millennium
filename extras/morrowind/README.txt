LegacyAchievements — Morrowind Live Mid-Gameplay Telemetry Bridges (v0.8.1)
===========================================================================

ALL 50 Morrowind achievements pop LIVE mid-gameplay with ZERO manual setup:

1) Vanilla Steam Morrowind.exe (1.6.1820, unmodded)
   - LegacyAchievements automatically reads Morrowind.exe memory strictly read-only
     (PROCESS_VM_READ | PROCESS_QUERY_INFORMATION) to track all 50 achievements
     live mid-gameplay—no mods or manual saves required.
   - Existing .ess saves are also parsed automatically for instant retroactive unlocks.

2) OpenMW 0.48+ / 0.49+ / 0.50+
   - LegacyAchievements automatically deploys these read-only Lua scripts into
     %LOCALAPPDATA%\LegacyAchievements\openmw-bridge\ and safely registers them in
     openmw.cfg (making a .bak backup first, never duplicating lines or touching mods).
   - Existing .omwsave saves are also parsed automatically for instant retroactive unlocks.

3) Vanilla Steam Morrowind.exe with MGE XE / MWSE 2.1+
   - When <Morrowind>\Data Files\MWSE\mods\ exists, LegacyAchievements automatically
     deploys MWSE\mods\LegacyAchievements\main.lua and tails
     %LOCALAPPDATA%\LegacyAchievements\morrowind_events.jsonl.

All bridges are 100% strictly read-only and never modify saves, stats, or gameplay.
