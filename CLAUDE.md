# CLAUDE.md

Guidance for Claude (Claude Code / Claude Desktop) and any other assistant working in this repository.

Read this file first, then read [`HANDOFF.md`](HANDOFF.md) for the current release, open workstreams, and the session log. The companion LegacyAchievements website repository keeps its own collaboration notes (`CLAUDE.md` / `HANDOFF.md`); keep the two in sync when a change touches both.

> **This is a public repository.** Never commit secrets, API tokens, database URLs or credentials, email addresses, personal file paths, or private user information. Local runtime config (`watcher/config.json`, `.env*`) is git-ignored; keep it that way.

## 1. Project overview

**LegacyAchievements** is a [Millennium](https://steambrew.app/) plugin for the Steam desktop client. It adds achievement tracking, Steam-style unlock notifications, and an achievements section on the Steam library page for older Steam games that never received official Steam achievements. Achievements are visible only to the local user inside Steam.

- The plugin bundles a Python multi-game **watcher** (`watcher/`) that detects unlocks from game saves, profile files, and live in-game bridges, then syncs unlocks to the website.
- The watcher is started and stopped automatically by the Lua backend (`backend/main.lua`) together with Steam. First-run configuration is automatic (`watcher/auto_config.py`).
- The plugin updates itself from this repository's GitHub Releases on every Steam start (`watcher/plugin_updater.py`), verifying the SHA-256 checksum.
- It is paired with the **LegacyAchievements website** (Next.js + Turso), served at `https://legacyachievements.net` and `https://legacyachievements.vercel.app`. The website is the source of truth for catalogs shown to players; the plugin syncs catalogs, icons, and unlock rules from it in the background (`watcher/live_sync.py`) and falls back to the bundled `data/<appid>.json` files.

Current version: **0.49.1**. Supported games bundled in this repo: **37** (`data/<appid>.json`), **1,343** achievements in total, each game totaling exactly 1,000 points.

## 2. Repository structure

```
plugin.json                     Millennium plugin manifest (name, version, Lua backend)
package.json                    Frontend build scripts: "build" = millennium-ttc, "check" = tsc --noEmit
package-lock.json
tsconfig.json                   TypeScript config (includes frontend/)
README.md                       Public user-facing README (install + automatic updates)
CLAUDE.md                       This file
HANDOFF.md                      Current state, open workstreams, session log
frontend/
  index.tsx                     Steam UI injection: library achievements section, settings, toasts
backend/
  main.lua                      Lua backend: watcher lifecycle, settings, catalog/icon serving, RPC
watcher/
  legacyachievements_watcher.py Main multi-game watcher loop (WATCHER_VERSION lives here)
  auto_config.py                Automatic first-run config + migration that adds newly supported games
  live_sync.py                  Background catalog / icon / unlock-rule sync with the website
  plugin_updater.py             Self-updater from GitHub Releases (SHA-256 verified)
  save_protection.py            Central live-transition baseline save protection
  save_protection_adapters.py   Per-game instrumentation that feeds adapter state to the central guard
  calibration.py                Save calibration helpers
  config.example.json           Template for the runtime config (real config lives in %LOCALAPPDATA%)
  fear_watcher.py, lego_batman_watcher.py, lb2_offsets.json   Legacy/shared watcher helpers
  games/
    __init__.py                 Adapter registry: ADAPTER_CLASSES and DEFAULT_ACTIVE_APPIDS
    base.py                     GameAdapter base class and binary save helpers
    <name>_<appid>.py           One adapter per game (e.g. gothic_2_39510.py, dragon_age_2_1238040.py)
    <name>_bridge.py            Watcher-side client for a game's live bridge (e.g. fear_bridge.py, tru_bridge.py)
    gothic2/                    Gothic II ZenGin save parsers (zen_binsafe.py, world_hero.py, world_inv.py)
data/
  <appid>.json                  Bundled achievement catalog for each game (37 files)
  headers/<appid>-thumb.jpg     Landscape library card thumbnail
  headers/<appid>-hero.jpg      Textless hero banner
  icons/<appid>/<slug>.png      Unlocked icon, 256x256 PNG, color
  icons/<appid>/locked/<slug>.png  Locked icon, 256x256 PNG, grayscale
  bridges/                      Bridge descriptors/scripts for specific games
extras/                         Native live bridges (C++ sources, .def files, prebuilt DLLs) and build scripts
  build_*_bridge.sh             Rebuild a bridge DLL (MinGW cross-compile)
  morrowind/, bionic_21670/     Game-specific script-extender / wrapper integrations
tests/                          pytest suite, Node frontend test, C++ bridge emulation tests, fixtures/
.millennium/Dist/index.js       Built frontend bundle (tracked; rebuild with npm run build)
```

## 3. Non-negotiable project rules

1. **Points.** Every game totals **exactly 1,000 points**. Every achievement is worth a multiple of 5. Self-kill achievements (e.g. F.E.A.R. *Suicide King*) are worth **0 points**. Some older catalogs still carry official point values that are not multiples of 5; do not rewrite them unless the owner asks, but every new or rebalanced set must follow the rule.
2. **Strict parity.** The plugin catalog (`data/<appid>.json`), the watcher adapter, and the website's Turso database must agree on achievement **count, slugs, titles, descriptions, points, and hidden flags**, and every achievement must have a valid JSON `trigger_rule`. Newer catalogs embed `trigger_rule` in `data/<appid>.json`; some older catalogs keep rules in the adapter or on the website. Verify parity before releasing.
3. **Trigger rules are admin-only on the website.** Never expose trigger rules (save offsets, memory addresses, conditions) in the public website UI or in public API responses.
4. **Live-transition baseline save protection (all games).** Loading an existing or downloaded save only sets a session baseline and **never** unlocks achievements on load. An achievement unlocks only when it transitions from incomplete to complete during active gameplay. New adapters must work with `watcher/save_protection.py` / `watcher/save_protection_adapters.py`, and tests must cover "loading a completed save unlocks nothing".
5. **Live mid-gameplay tracking is preferred** whenever feasible, so achievements pop as soon as the action is completed rather than at the next save. Use live bridges or engine hooks where saves alone cannot see the event.
6. **Durable cumulative progress.** Kill counts and other cumulative action progress must persist across watcher/game restarts, new campaigns, deaths, checkpoint reloads, and save reloads. Load persisted counters on startup and save them immediately when they change; add cross-playthrough tests.
7. **Official achievement icons.** Always use the official achievement icons unless they are blatant duplicates. Ship them upscaled to **256x256 PNG**: color unlocked icon at `data/icons/<appid>/<slug>.png` and grayscale locked icon at `data/icons/<appid>/locked/<slug>.png`.
8. **Artwork.**
   - Library thumbnails `<appid>-thumb.jpg` must be **landscape** (e.g. 920x430 or 1280x720) with the game title and character faces cleanly framed. Never portrait 600x900, never letterboxed, no DLC corner ribbons.
   - Hero banners `<appid>-hero.jpg` must be clean and **textless**, normally 1920x620.
   - Use high-resolution source art, never stretched small Steam header images.
9. **Game descriptions.** One concise sentence about the game itself. No technical watcher details, save-format notes, or achievement counts.
10. **Official sets and scope.** Prefer official achievement sets (e.g. Xbox 360 lists) where they exist. For expansions, include only the achievements that belong to that expansion.
11. **Research workflow.** When a game needs save files, **search online for public PC save files first** before asking the owner to extract files from their PC. Any Windows PowerShell helper script written for the owner must save its output zips/files to the **Downloads** folder (`$env:USERPROFILE\Downloads`), not the Desktop.
12. **Public repo hygiene.** No secrets or private data in commits, release zips, tests, or fixtures.

## 4. Adding or updating a game: checklist

Use an existing recent game as a template (e.g. `data/1238040.json` + `watcher/games/dragon_age_2_1238040.py` + `tests/test_da2_1238040.py`).

1. **Research**: find the official achievement list, official icons, and public PC saves online. Decide which achievements can be verified from saves and which need live tracking.
2. **Catalog**: create/update `data/<appid>.json` (slug, title, description, points, category, hidden, order, icon paths, `trigger_rule`). Check 1,000 points total and multiples of 5.
3. **Artwork**: add `data/headers/<appid>-thumb.jpg` and `data/headers/<appid>-hero.jpg` following the artwork rules.
4. **Icons**: add `data/icons/<appid>/<slug>.png` and `data/icons/<appid>/locked/<slug>.png` (256x256).
5. **Adapter**: add `watcher/games/<name>_<appid>.py` (plus bridge client `watcher/games/<name>_bridge.py` and native sources in `extras/` if the game uses a live bridge).
6. **Registry**: register the adapter in `watcher/games/__init__.py` (`ADAPTER_CLASSES` and `DEFAULT_ACTIVE_APPIDS`).
7. **Save protection**: wire the game into `watcher/save_protection_adapters.py` (and `watcher/save_protection.py` if it needs central handling) so loads only baseline.
8. **Default game lists**: add the AppID to
   - `watcher/config.example.json` (`games`)
   - `watcher/legacyachievements_watcher.py` (default `games` list, the close-detection list, and the `--appid` help text)
   - `backend/main.lua` (`SUPPORTED_DEFAULT`, the default config `games` lists, and the library AppID check)
9. **Migration**: add a `<name>_<appid>_added` migration block in `watcher/auto_config.py` so existing installs pick up the new game.
10. **Tests**: add `tests/test_<name>_<appid>.py` covering catalog validity (count, 1,000 points, multiples of 5, icons exist), parsing of real saves, baseline-on-load protection, live transitions, and persistence of cumulative progress.
11. **Website**: update the Turso database (game row, achievements, trigger rules) and upload website artwork/icons, keeping strict parity. Update the website's `icon-manifest.json` if icons changed.
12. **README**: add the game to the supported games table in `README.md` if it is user-facing.
13. Run the full test suite, bump the version, package, and release (section 5). Update `HANDOFF.md`.

## 5. Testing, building and releasing

Run from the repository root:

```bash
pytest -q                          # full suite: 789 passed (+ subtests) at v0.49.1
node --test tests/test_frontend_sidebar.cjs   # frontend sidebar test
npm run check                      # tsc --noEmit (or: npx tsc --noEmit)
npm run build                      # millennium-ttc --build prod -> .millennium/Dist/index.js
```

`package.json` lives at the repository root, not in `frontend/`. If `node_modules/` is missing, run `npm ci` first. Some tests need `lua` on `PATH` and a C++ compiler for bridge emulation; they skip when those are unavailable. Commit the rebuilt `.millennium/Dist/index.js` whenever `frontend/index.tsx` or the version changes.

### Version bump locations

Bump all of these together for a release:

- `plugin.json` (`"version"`)
- `package.json` (`"version"`)
- `package-lock.json` (top-level `"version"` and `packages[""].version`)
- `frontend/index.tsx` (`const VERSION = "..."`), then rebuild `.millennium/Dist/index.js`
- `backend/main.lua` (`local PLUGIN_VERSION = "..."`)
- `watcher/legacyachievements_watcher.py` (`WATCHER_VERSION = "..."`)
- Version assertions in tests: `tests/test_lb1_21000.py`, `tests/test_lb2_213330.py`, `tests/test_lij_32330.py`, `tests/test_lsw_32440.py`, `tests/test_geowars_8400.py` (search for the old version string with `rg "<old version>"`)

### Release packaging

Each release publishes four assets:

- `legacyachievements.zip` and `legacyachievements.zip.sha256`
- `legacyachievements-all-in-one-vX.Y.Z.zip` and `legacyachievements-all-in-one-vX.Y.Z.zip.sha256`

Both zips contain the plugin folder rooted at `legacyachievements/`. Build them from a clean tree (`git status --porcelain` empty) using tracked files only (`git ls-files`), excluding `node_modules/`, `__pycache__/`, `.git/`, runtime `config.json`, state files, and anything secret. Scan the zip for token-like strings before publishing. The two `.sha256` files use the format `<sha256>  <filename>`. The self-updater downloads `legacyachievements-all-in-one-vX.Y.Z.zip` for the new version and checks it against the matching `.sha256` asset, so both zips must be attached to every release.

```bash
git tag vX.Y.Z
git push origin vX.Y.Z
gh release create vX.Y.Z \
  legacyachievements.zip legacyachievements.zip.sha256 \
  legacyachievements-all-in-one-vX.Y.Z.zip legacyachievements-all-in-one-vX.Y.Z.zip.sha256 \
  --title "vX.Y.Z" --notes "<release notes>"
```

Documentation-only changes do not need a version bump or a release.

## 6. Multi-AI collaboration and git handoff protocol

Several assistants (Claude, Grok Bot, and others) may work on this project in turn. To keep handoffs seamless:

1. **Start of session**: `git pull --rebase origin main`, then read `CLAUDE.md` and `HANDOFF.md` (including the session log) before changing anything.
2. **Never force-push `main`.** Do not rewrite published history or move released tags.
3. **Atomic commits**: one game or one fix per commit. Use the existing message style, e.g. `v0.49.1: Set F.E.A.R. Demolitions Expert to 25 kills and persist weapon kills across restarts`.
4. **Sequential versions**: coordinate version bumps in order (`v0.49.1` -> next tag). Before bumping or tagging, fetch and check the latest tag and release (`git fetch --tags`, `gh release list`) so release tags and the website's `icon-manifest.json` never collide. If another assistant has an unreleased change in progress, note it in `HANDOFF.md` and pick the next free version.
5. **Push finished work** to `origin main` so the next assistant sees it. Do not leave finished work only in a local checkout.
6. **End of session**: update `HANDOFF.md` (current release, open workstreams, and one new row in the session log with date, assistant, commit, release, and next steps), commit it, and push.
7. **Respect the project rules** in section 3 regardless of which assistant made the previous change. If a previous change conflicts with a rule, record it in `HANDOFF.md` rather than silently reverting it.
