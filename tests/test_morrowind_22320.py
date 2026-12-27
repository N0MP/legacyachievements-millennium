import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
LIMIT = 8 * 1024 * 1024
SUPPORTED = [
    21000, 213330, 32440, 32330, 21090, 21110, 21120, 16450, 22320, 32370, 12200,
    15700, 15710, 9480, 46500, 46510, 17410, 6860, 6850, 247430, 22370, 48190,
    15100, 19680, 13520, 10090, 8400, 24880, 19900, 33230, 21670,
]

HARNESS = r'''
package.preload["logger"] = function() return { info = function() end, warn = function() end, error = function() end } end
package.preload["millennium"] = function() return { version = function() return "test" end } end
package.preload["json"] = function() return require("cjson") end
package.preload["utils"] = function()
  return { base64_encode = function(s)
    local n = #s
    return string.rep("A", math.floor((n + 2) / 3) * 4)
  end }
end
package.preload["fs"] = function()
  return { exists = function(p) local f = io.open(p, "rb"); if f then f:close(); return true end; return false end }
end
MILLENNIUM_PLUGIN_SECRET_BACKEND_ABSOLUTE = os.getenv("LA_PLUGIN_BACKEND")
dofile(os.getenv("LA_PLUGIN_BACKEND") .. "/main.lua")
local json = require("cjson")
local ids = {}
for id in string.gmatch(os.getenv("LA_APPIDS"), "%d+") do ids[#ids+1] = tonumber(id) end
local report = {}
for _, id in ipairs(ids) do
  local out = get_library_achievements(id)
  local d = json.decode(out)
  local row = {
    appid = id,
    ok = d.ok,
    source = d.source,
    count = d.achievements and #d.achievements or 0,
    bytes = #out,
    points = 0,
    error = d.error,
  }
  local slugs = {}
  if d.achievements then
    for _, a in ipairs(d.achievements) do
      row.points = row.points + (tonumber(a.points) or 0)
      slugs[#slugs+1] = a.slug
      if type(a.icon) == "string" and a.icon:match("^data:image/") then row.embedded = true end
      if type(a.icon_locked) == "string" and a.icon_locked:match("^data:image/") then row.embedded = true end
    end
  end
  local start = 1
  local batches = 0
  local max_batch = 0
  local icons = 0
  local missing = 0
  local seen = {}
  while batches < 40 do
    local bout = get_achievement_icons({ appid = id, start = start })
    local b = json.decode(bout)
    batches = batches + 1
    if #bout > max_batch then max_batch = #bout end
    if not b.ok then row.icon_error = b.error; break end
    for _, ic in ipairs(b.icons or {}) do
      icons = icons + 1
      seen[ic.slug] = true
      if not (type(ic.icon) == "string" and ic.icon:match("^data:image/png;base64,")) then missing = missing + 1 end
      if not (type(ic.icon_locked) == "string" and ic.icon_locked:match("^data:image/png;base64,")) then missing = missing + 1 end
    end
    if b.done then break end
    if not b.next_start or b.next_start <= start then row.icon_error = "stalled"; break end
    start = b.next_start
  end
  row.batches = batches
  row.max_batch = max_batch
  row.icons = icons
  row.missing_icons = missing
  report[#report+1] = row
end
print(json.encode(report))
'''


def write_live(lib: Path, appid: int) -> None:
    bundled = json.loads((PLUGIN / "data" / f"{appid}.json").read_text())
    achievements = []
    for i, item in enumerate(bundled["achievements"]):
        achievements.append({
            "slug": item["slug"],
            "title": item["title"],
            "description": item.get("description", ""),
            "points": item["points"],
            "category": item.get("category", ""),
            "order": item.get("order", i),
            "hidden": bool(item.get("hidden", False)),
            "unlocked": False,
            "unlocked_at": 0,
            "global_pct": 0,
            "icon": f"{item['slug']}.png",
            "icon_locked": f"locked/{item['slug']}.png",
        })
    doc = {
        "format": "legacyachievements-live-v1",
        "plugin_version": "0.32.1",
        "appid": appid,
        "game": bundled.get("game", str(appid)),
        "achievements": achievements,
    }
    games = lib / "library" / "games"
    games.mkdir(parents=True, exist_ok=True)
    (games / f"{appid}.json").write_text(json.dumps(doc))


def run_backend(data_dir: Path, appids):
    script = data_dir / "harness.lua"
    script.write_text(HARNESS)
    env = dict(os.environ)
    env["LEGACYACHIEVEMENTS_DATA_DIR"] = str(data_dir)
    env["LA_PLUGIN_BACKEND"] = str(PLUGIN / "backend")
    env["LA_APPIDS"] = ",".join(str(a) for a in appids)
    result = subprocess.run(["lua", str(script)], env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("lua"), "Lua is required")
class MorrowindCatalogTests(unittest.TestCase):
    def assert_catalog(self, rows, source):
        by_id = {row["appid"]: row for row in rows}
        self.assertEqual(set(by_id), set(SUPPORTED))
        mw = by_id[22320]
        self.assertTrue(mw["ok"], mw)
        self.assertEqual(mw["source"], source)
        self.assertEqual(mw["count"], 50)
        self.assertEqual(mw["points"], 1000)
        self.assertLess(mw["bytes"], LIMIT)
        self.assertFalse(mw.get("embedded"), mw)
        self.assertEqual(mw["icons"], 50)
        self.assertEqual(mw["missing_icons"], 0)
        self.assertLess(mw["max_batch"], LIMIT)
        for row in rows:
            self.assertTrue(row["ok"], row)
            self.assertGreater(row["count"], 0, row)
            self.assertEqual(row["points"], 1000, row)
            self.assertLess(row["bytes"], LIMIT, row)
            self.assertFalse(row.get("embedded"), row)
            self.assertEqual(row["icons"], row["count"], row)
            self.assertEqual(row["missing_icons"], 0, row)
            self.assertLess(row["max_batch"], LIMIT, row)

    def test_bundled_uninstalled_catalogs_stay_under_ipc_limit(self):
        with tempfile.TemporaryDirectory(prefix="la-mw-bundled-") as tmp:
            rows = run_backend(Path(tmp), SUPPORTED)
        self.assert_catalog(rows, "bundled")

    def test_live_morrowind_catalog_stays_under_ipc_limit(self):
        with tempfile.TemporaryDirectory(prefix="la-mw-live-") as tmp:
            root = Path(tmp)
            for appid in SUPPORTED:
                write_live(root, appid)
            rows = run_backend(root, SUPPORTED)
        self.assert_catalog(rows, "live")

    def test_frontend_loads_icon_batches_and_marks_fallback_settings(self):
        source = (PLUGIN / "frontend" / "index.tsx").read_text()
        self.assertIn('callable<[{ appid: number; start: number }], string>("get_achievement_icons")', source)
        self.assertIn("hydrateLocalIcons", source)
        self.assertIn('data-la-open-settings data-la-settings-btn="1"', source)
        self.assertIn('[data-la-settings-btn], [data-la-open-settings]', source)


if __name__ == "__main__":
    unittest.main()
