# LegacyAchievements for Steam Millennium

LegacyAchievements adds custom achievements, unlock notifications, and achievement tracking to classic games in Steam using Millennium. It sets itself up automatically and keeps your achievements up to date.

## Supported games

| Game | Achievements | Points |
|---|---:|---:|
| LEGO Batman: The Videogame | 40 | 1,000 |
| LEGO Batman 2: DC Super Heroes | 33 | 1,000 |
| LEGO Star Wars: The Complete Saga | 38 | 1,000 |
| LEGO Indiana Jones: The Original Adventures | 49 | 1,000 |
| F.E.A.R. | 29 | 1,000 |
| F.E.A.R.: Extraction Point | 10 | 1,000 |
| F.E.A.R.: Perseus Mandate | 26 | 1,000 |
| F.E.A.R. 2: Project Origin | 39 | 1,000 |
| The Elder Scrolls III: Morrowind | 50 | 1,000 |
| Star Wars: Knights of the Old Republic | 45 | 1,000 |
| Bully: Scholarship Edition | 38 | 1,000 |
| Oddworld: Abe's Oddysee | 31 | 1,000 |
| Oddworld: Abe's Exoddus | 34 | 1,000 |
| Saints Row 2 | 36 | 1,000 |
| Syberia | 13 | 1,000 |
| Syberia II | 12 | 1,000 |
| Mirror's Edge | 44 | 1,000 |
| Hitman: Blood Money | 24 | 1,000 |
| Hitman 2: Silent Assassin | 25 | 1,000 |
| Hitman: Contracts | 25 | 1,000 |
| Fallout 3 | 72 | 1,000 |
| Assassin's Creed Brotherhood | 50 | 1,000 |
| Assassin's Creed: Director's Cut Edition | 44 | 1,000 |
| Alice: Madness Returns | 44 | 1,000 |
| Far Cry | 21 | 1,000 |
| Call of Duty: World at War | 58 | 1,000 |
| Geometry Wars: Retro Evolved | 12 | 1,000 |
| The Saboteur | 45 | 1,000 |
| Far Cry 2 | 33 | 1,000 |
| Assassin's Creed II | 50 | 1,000 |
| Bionic Commando | 49 | 1,000 |
| Tomb Raider: Legend | 23 | 1,000 |
| Tomb Raider: Underworld | 16 | 1,000 |
| Tomb Raider: Anniversary | 16 | 1,000 |

## Install

1. Download the latest release zip from [Releases](https://github.com/N0MP/legacyachievements-millennium/releases/latest).
2. Extract the legacyachievements folder into your Millennium plugins folder.
3. Restart Steam and play!

## Automatic updates

Every time Steam starts, LegacyAchievements checks [GitHub Releases](https://github.com/N0MP/legacyachievements-millennium/releases/latest) in the background. If a newer version is available, it downloads the release, verifies its SHA-256 checksum, stops the watcher, installs the update, and restarts the watcher if it was running. Your settings, login details, and achievement progress are preserved.

The watcher starts using the new version immediately. Restart Steam once more to load changes to the Steam interface. The LegacyAchievements settings window shows when an update has been installed.

To turn off automatic updates, uncheck **Automatically check for and install updates when Steam starts** in the settings window, or set both `"auto_update"` and `"auto_update_plugin"` to `false` in `%LOCALAPPDATA%\LegacyAchievements\config.json`. Automatic updates are enabled by default.

If an update fails or a file is locked, the plugin keeps or restores the previous version and tries again the next time Steam starts. Update details are recorded in `updater_state.json` and `updater.log` in the same folder as your configuration.

Development checkouts (folders containing `.git`) and copies managed by the Millennium store are not updated by this updater.
