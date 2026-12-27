LegacyAchievements — Optional Morrowind Lua Telemetry Bridges
=============================================================

NOTE: These scripts are 100% OPTIONAL.
  - 46 of 50 Morrowind achievements work completely out of the box with ZERO mods
    on both vanilla Steam Morrowind (.ess) and OpenMW (.omwsave), including on
    existing playthroughs.
  - The remaining 4 live-action achievements (Feathers in the Ash, Wizardfall,
    Blind Courier, Caravan Circuit) also work with ZERO mods via LegacyAchievements'
    built-in save-diff tracker (just quicksave with F5 before/after).

Install one of these strictly read-only bridges ONLY if you want those 4 live-action
achievements to pop instantaneously mid-gameplay without ever pressing F5:

1) OpenMW 0.48+
   - Copy the contents of 'openmw/' into an OpenMW data folder (e.g.
     Documents\My Games\OpenMW\data\LegacyAchievementsBridge\)
   - Add 'data=...' and 'content=LegacyAchievementsBridge.omwscripts' in openmw.cfg
     (or enable LegacyAchievementsBridge.omwscripts in the OpenMW Launcher).
   - LegacyAchievements automatically tails openmw.log read-only.

2) Vanilla Steam Morrowind.exe with MGE XE / MWSE 2.1+
   - Copy 'mwse\MWSE\mods\LegacyAchievements\main.lua' into your Morrowind
     Data Files\MWSE\mods\LegacyAchievements\ folder.
   - LegacyAchievements automatically tails %LOCALAPPDATA%\LegacyAchievements\morrowind_events.jsonl.
