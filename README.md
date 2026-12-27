# LegacyAchievements for Steam Millennium

Version 0.4.0

LegacyAchievements adds custom achievements to older games that don't have Steam achievements. The plugin starts a background watcher when Steam starts, detects unlocks from game saves (and, for LEGO Batman, live game events), shows unlock notifications, and displays achievements in Steam's Achievements section. If you connect your LegacyAchievements account, unlocks are also saved to your profile on the website.

## Supported games

| Game | Steam AppID | Achievements | Points |
|---|---:|---:|---:|
| LEGO Batman: The Videogame | 21000 | 19 | 1,000 |
| LEGO Batman 2: DC Super Heroes | 213330 | 27 | 1,000 |
| LEGO Star Wars: The Complete Saga | 32440 | 12 | 1,000 |
| LEGO Indiana Jones: The Original Adventures | 32330 | 24 | 1,000 |

Every game totals 1,000 points. Additional games published on the website appear automatically after synchronization; detecting their unlocks requires watcher support or compatible unlock rules.

## Installation

Requirements: Windows, Steam with [Millennium](https://steambrew.app/), and Python 3. The watcher uses only the Python standard library.

1. Fully exit Steam, including from the system tray.
2. Download `legacyachievements-all-in-one-v0.4.0.zip` from the [GitHub Releases page](https://github.com/N0MP/legacyachievements-millennium/releases).
3. Extract it into Steam's `millennium\plugins` folder, so that you have:
   `<Steam folder>\millennium\plugins\legacyachievements\plugin.json`
   For example: `C:\Program Files (x86)\Steam\millennium\plugins\legacyachievements`.
   When upgrading, replace the existing plugin folder. Your settings and unlocks are stored separately.
4. Start Steam and make sure **LegacyAchievements** is enabled in Millennium's plugin settings.
5. Open a supported game in your Steam Library and click the gear icon next to **Achievements**. Enter your LegacyAchievements username and API token, then save, to upload unlocks to your profile.

## Updates

The watcher checks this repository's latest public GitHub Release when it starts and every six hours while running. If a newer release is available, it downloads the release zip, verifies its SHA-256 checksum, and installs it. Restart Steam to load the updated plugin. Set `"auto_update_plugin": false` in your config to disable this.

Millennium's own plugin updater only manages plugins installed through the Millennium/Steam Homebrew store. Copies installed that way are left to Millennium.

To publish a release, update the version in `plugin.json`, `package.json`, the Lua backend, the frontend, and the watcher, rebuild the frontend, and create a GitHub Release tagged `vX.Y.Z`. Attach `legacyachievements-all-in-one-vX.Y.Z.zip` with all files inside a top-level `legacyachievements/` folder. Also attach the same filename with `.sha256` appended, containing the zip's SHA-256 checksum.

## Live catalog, icon, and rule sync

When Steam starts, when the watcher is restarted, and every 30 minutes afterward, the watcher synchronizes in the background:

1. `GET /api/games` lists the available games.
2. `GET /api/games/<appid>` returns each game's current achievements, unless the game list already includes them. The returned list replaces the previous one, so removed achievements disappear from Steam and are no longer announced by the watcher.
3. `GET /api/games/<appid>/rules` updates unlock rules. If the site doesn't provide rules, the watcher keeps its existing local rules.
4. Unlocked and locked 256×256 PNG icons are downloaded. Later syncs check for changed icons and replace outdated copies.

Steam prefers the synchronized catalog and icons. If the computer is offline, a request times out, or the site denies access (HTTP 401 or 403), the plugin keeps the last successful synchronized data, or uses the data bundled with the plugin if no synchronized data exists. Requests time out after 6 seconds by default.

You can also trigger a sync with **Sync Now** in the plugin settings.

## Configuration

Settings are stored in `%LOCALAPPDATA%\LegacyAchievements\config.json`. An example is in `watcher/config.example.json`.

| Setting | Default | Purpose |
|---|---|---|
| `site_url` | `https://legacyachievements.vercel.app` | Website used for synchronization. Can be changed to another address, such as `https://legacyachievements.net`. |
| `username` | empty | Your LegacyAchievements username. |
| `api_token` | empty | Your personal API token for uploading unlocks. |
| `catalog_sync_interval_seconds` | `1800` | Time between automatic syncs (minimum 60 seconds). |
| `sync_timeout_seconds` | `6` | Network timeout, up to 8 seconds. |
| `auto_start` | `true` | Start the watcher with Steam. |
| `auto_update_plugin` | `true` | Install new plugin versions from GitHub Releases. |

Never share your config file or API token.

## Local data

All user data is stored outside the plugin folder:

- `%LOCALAPPDATA%\LegacyAchievements\config.json`: settings
- `%LOCALAPPDATA%\LegacyAchievements\watcher.log`: watcher log
- `%LOCALAPPDATA%\LegacyAchievements\supported_appids.json`: supported games
- `%LOCALAPPDATA%\LegacyAchievements\library\catalog.json`: index of synchronized games
- `%LOCALAPPDATA%\LegacyAchievements\library\games\<appid>.json`: synchronized achievement catalog
- `%LOCALAPPDATA%\LegacyAchievements\library\<appid>.json`: catalog and unlock state shown in Steam
- `%LOCALAPPDATA%\LegacyAchievements\library\icons\<appid>\<slug>.png` and `<slug>_locked.png`: synchronized icons
- `%LOCALAPPDATA%\LegacyAchievements\library\rules\<appid>.json`: synchronized unlock rules

## Development

The frontend source is in `frontend/index.tsx`. Run `npm install` and `npm run build` to rebuild `.millennium/Dist/index.js`. The Lua backend is `backend/main.lua`, and the watcher is `watcher/legacyachievements_watcher.py`.
