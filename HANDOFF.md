# HANDOFF.md

Shared handoff notes for everyone working on the LegacyAchievements Millennium plugin (Claude, Grok Bot, and other assistants). Read [`CLAUDE.md`](CLAUDE.md) for project rules and workflow. Update this file at the end of every session.

> Public repository: keep this file free of secrets, credentials, personal paths, and private user information.

## Current release

- **Release:** [`v0.49.3`](https://github.com/N0MP/legacyachievements-millennium/releases/tag/v0.49.3) (published 2026-12-28)
- **Commit:** (this commit) on `main`
- **Supported games bundled:** 37 (`data/<appid>.json`), 1,343 achievements, each game exactly 1,000 points
- **Tests:** `pytest -q` -> 790 passed (plus subtests); `npx tsc --noEmit` clean; `node --test tests/test_frontend_sidebar.cjs tests/test_frontend_settings.cjs` passes (39 browser cases)
- **Next version:** `v0.49.4` or `v0.50.0` (check tags and releases before bumping)

### Recent releases

| Release | Date | Summary |
|---|---|---|
| `v0.47.0` | 2026-12-27 | Added Gothic II: Gold Edition (`39510`), 32 achievements, 1,000 points |
| `v0.48.0` | 2026-12-27 | Added Dragon Age: Origins (`47810`), 62 achievements, 1,000 points |
| `v0.49.0` | 2026-12-27 | Added Dragon Age II (`1238040`), 50 achievements, 1,000 points |
| `v0.49.1` | 2026-12-28 | F.E.A.R. (`21090`): Demolitions Expert lowered to 25 kills; fixed weapon-kill counters not being reloaded on restart so they persist across playthroughs |
| `v0.49.2` | 2026-12-28 | Fixed the intermittent missing settings gear on Steam's Achievements section |
| `v0.49.3` | 2026-12-28 | Fixed missing fallback achievements cards on games without a native Achievements section, including LEGO Star Wars: The Complete Saga |

## Active / pending workstreams

- **Gothic 1 (`65540`), Gothic II (`39510`), Gothic 3 (`39500`): expand coverage.**
  - Gothic II is live with a save-only baseline of **32/55** achievements.
  - Gothic 1 (**25/51**) and Gothic 3 (**18/55**) are staged but **not yet released or committed** to this repository. The owner wants as many achievements as possible from all three games, so both are on hold rather than shipping the save-only subsets.
  - Save files do not record lifetime action counters (kill counts by weapon type, pickpocketing, gold spent/earned, crafting, consumables, some live events). Expanding coverage means parsing every usable save flag and, where feasible, adding live tracking. Next step: check the exact installed Steam builds and patch/mod setup before choosing the approach.
- **Tomb Raider: Underworld (`8140`): 24/31.** Live in `v0.46.0` with 24 achievements. The remaining achievements are the Swan Diver and Speed Demon tiers, still under investigation.
- **Website: Steam OpenID account linking.** Investigation into a Steam login redirect involving `edgesuite.net`. This is website work; coordinate through the website repository's `HANDOFF.md`.
- **Dragon Age: Origins / Dragon Age II unlock timing.** Both currently read the game's `Profile.dap`, which the game writes when it flushes the profile (save, main menu, exit), so unlocks can lag the triggering action. Live mid-gameplay tracking remains the preferred direction if it can be done without breaking modded installs.

## Session log

Append one row per session. Newest at the bottom.

| Date | Assistant | Commit | Release | Summary / next steps |
|---|---|---|---|---|
| 2026-12-28 | Grok Bot | (this commit) | v0.49.1 (no version bump) | Added `CLAUDE.md` and `HANDOFF.md` for multi-assistant collaboration. Next: continue Gothic 1/2/3 coverage expansion once Steam build info is available. |
| 2026-12-28 | Grok Bot | (this commit) | v0.49.2 | Fixed intermittent missing settings gear in the Steam library Achievements section; added DOM observation and regression tests. |
| 2026-12-28 | Grok Bot | (this commit) | v0.49.3 | Fixed fallback card suppression by friend activity and unrelated content, and restored hidden fallback cards; added regression tests. |
