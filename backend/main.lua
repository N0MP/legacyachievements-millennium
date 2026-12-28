-- LegacyAchievements Millennium backend (Lua) — v0.6.0 All-in-One Plugin.
--
-- Manages the bundled Python multi-game watcher (watcher/legacyachievements_watcher.py):
--   - Auto-starts silently on Steam startup (on_load) with zero console window
--   - Tracks PID and stops cleanly on Steam exit/reload (on_unload)
--   - Stores user settings in %LOCALAPPDATA%\LegacyAchievements\config.json
--   - Reads dynamically synced supported_appids.json + library/<appid>.json
--     and falls back to bundled data/<appid>.json inside this plugin folder.
--
-- Every callable returns a JSON *string* so arrays always arrive as arrays in the frontend
-- (a Lua table cannot tell an empty array from an empty object once it crosses the RPC bridge).

local logger     = require("logger")
local millennium = require("millennium")
local json       = require("json")
local utils      = require("utils")
local fs         = require("fs")

local PLUGIN_VERSION = "0.49.1"
local DEFAULT_SITE_URL = "https://legacyachievements.vercel.app"
local LEGACY_SITE_URL = "https://legacyachievements-git-main-legacy-achievements.vercel.app"
local DEFAULT_USERNAME = ""

-- Bundled baseline games. Live catalog sync appends any new site games automatically via supported_appids.json.
local SUPPORTED_DEFAULT = { 21000, 213330, 32440, 32330, 21090, 21110, 21120, 16450, 22320, 32370, 12200, 15700, 15710, 9480, 46500, 46510, 17410, 6860, 6850, 247430, 22370, 48190, 15100, 19680, 13520, 10090, 8400, 24880, 19900, 33230, 21670, 7000, 8140, 8000, 39510, 47810, 1238040 }

local MAX_JSON_BYTES = 2 * 1024 * 1024
local MAX_ICON_BYTES = 512 * 1024

local tracked_pid = nil

local function log_info(msg) pcall(function() logger:info("[LegacyAchievements] " .. msg) end) end
local function log_warn(msg) pcall(function() logger:warn("[LegacyAchievements] " .. msg) end) end

-- ---------------------------------------------------------------- platform & paths

local function is_windows()
    if package and type(package.config) == "string" and package.config:sub(1, 1) == "\\" then
        return true
    end
    local os_env = os.getenv("OS")
    if type(os_env) == "string" and os_env:lower():find("windows", 1, true) then
        return true
    end
    return false
end

local function path_sep()
    return is_windows() and "\\" or "/"
end

local function plugin_root()
    -- Millennium passes the absolute backend folder (".../legacyachievements/backend").
    local secret = rawget(_G, "MILLENNIUM_PLUGIN_SECRET_BACKEND_ABSOLUTE")
    if type(secret) == "string" and secret ~= "" then
        local parent = secret:gsub("[/\\]+$", ""):match("^(.*)[/\\][^/\\]+$")
        if parent and parent ~= "" then return parent end
    end
    local ok, info = pcall(debug.getinfo, 1, "S")
    local src = ok and info and tostring(info.source or "") or ""
    local root = src:match("^@(.*)[/\\]backend[/\\][^/\\]+$")
    if root then return root end
    local dir = tostring(package.path or ""):match("^([^;]-)[/\\]%?%.lua")
    if dir then
        local parent = dir:match("^(.*)[/\\]backend[/\\]?$")
        return parent or dir
    end
    return "."
end

local function data_dir()
    local override = os.getenv("LEGACYACHIEVEMENTS_DATA_DIR")
    if override and override ~= "" then
        return override:gsub("[/\\]+$", ""), path_sep()
    end
    local local_app = os.getenv("LOCALAPPDATA")
    if local_app and local_app ~= "" then
        return local_app:gsub("[/\\]+$", "") .. "\\LegacyAchievements", "\\"
    end
    local xdg = os.getenv("XDG_DATA_HOME")
    if not xdg or xdg == "" then
        local home = os.getenv("HOME") or ""
        xdg = home .. "/.local/share"
    end
    return xdg:gsub("[/\\]+$", "") .. "/LegacyAchievements", "/"
end

local function library_dir()
    local dir, sep = data_dir()
    return dir .. sep .. "library", sep
end

local function config_path()
    local dir, sep = data_dir()
    return dir .. sep .. "config.json"
end

local function pid_path()
    local dir, sep = data_dir()
    return dir .. sep .. "watcher.pid"
end

local function log_path()
    local dir, sep = data_dir()
    return dir .. sep .. "watcher.log"
end

local function supported_appids_path()
    local dir, sep = data_dir()
    return dir .. sep .. "supported_appids.json"
end

local function watcher_script_path()
    local sep = path_sep()
    local root = plugin_root():gsub("[/\\]+$", "")
    if sep == "\\" then
        root = root:gsub("/", "\\")
    end
    return root .. sep .. "watcher" .. sep .. "legacyachievements_watcher.py"
end

local function run_hidden(cmd)
    if is_windows() and type(utils.exec) == "function" then
        local ok, output, status = pcall(utils.exec, cmd)
        if not ok or output == nil then return false end
        return status == nil or status == 0
    end
    local ok = pcall(os.execute, cmd)
    return ok
end

local ensured_dirs = {}

local function ensure_dir(path)
    if not path or path == "" then return false end
    if ensured_dirs[path] then return true end

    local ok_dir, is_dir = pcall(function()
        if type(fs.is_directory) == "function" then return fs.is_directory(path) end
        return false
    end)
    if ok_dir and is_dir then
        ensured_dirs[path] = true
        return true
    end

    local sep = is_windows() and "\\" or "/"
    local probe = path .. sep .. ".la_dir_probe"
    local f = io.open(probe, "w")
    if f then
        f:close()
        os.remove(probe)
        ensured_dirs[path] = true
        return true
    end

    local created = false
    pcall(function()
        if type(fs.create_directories) == "function" then
            fs.create_directories(path)
            created = fs.is_directory(path) and true or false
        end
    end)
    if not created then
        if is_windows() then
            local win = path:gsub("/", "\\"):gsub('"', "")
            run_hidden('mkdir "' .. win .. '" >NUL 2>&1')
        else
            run_hidden("mkdir -p '" .. path:gsub("'", "'\\''") .. "' >/dev/null 2>&1")
        end
        local check = io.open(probe, "w")
        if check then
            check:close()
            os.remove(probe)
            created = true
        end
    end
    -- Attempt creation at most once per directory during this backend session.
    ensured_dirs[path] = true
    return created
end

local function read_file(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local size = f:seek("end")
    f:seek("set", 0)
    if size and size > MAX_JSON_BYTES then
        f:close()
        return nil, "file too large (" .. tostring(size) .. " bytes)"
    end
    local content = f:read("*a")
    f:close()
    return content
end

local function write_file_atomic(path, content)
    local tmp = path .. ".tmp"
    local f, err = io.open(tmp, "wb")
    if not f then
        -- Fallback direct write
        f, err = io.open(path, "wb")
        if not f then return false, tostring(err) end
        f:write(content)
        f:close()
        return true
    end
    f:write(content)
    f:close()
    os.remove(path)
    local ok, rerr = os.rename(tmp, path)
    if not ok then
        -- Fallback direct write
        local f2, err2 = io.open(path, "wb")
        if not f2 then return false, tostring(rerr or err2) end
        f2:write(content)
        f2:close()
        os.remove(tmp)
    end
    return true
end

local function file_exists(path)
    local ok, exists = pcall(fs.exists, path)
    if ok then return exists end
    local f = io.open(path, "rb")
    if f then f:close() return true end
    return false
end

local function read_last_log_lines(max_lines)
    max_lines = max_lines or 15
    local p = log_path()
    local f = io.open(p, "rb")
    if not f then return {} end
    local size = f:seek("end") or 0
    local start = math.max(0, size - 16384)
    f:seek("set", start)
    local chunk = f:read("*a") or ""
    f:close()
    local lines = {}
    for line in chunk:gmatch("[^\r\n]+") do
        lines[#lines + 1] = line
    end
    if #lines <= max_lines then return lines end
    local out = {}
    for i = #lines - max_lines + 1, #lines do
        out[#out + 1] = lines[i]
    end
    return out
end

-- ---------------------------------------------------------------- json

-- cjson can abort the Lua host on some malformed input even under pcall, so only decode
-- text that starts like a JSON object or array, and strip a UTF-8 BOM first.
local function decode_json(text)
    if type(text) ~= "string" then return nil, "not text" end
    text = text:gsub("^\239\187\191", "")
    if not text:match("^%s*[%[{]") then return nil, "not a JSON object or array" end
    local ok, value = pcall(json.decode, text)
    if not ok then return nil, "decode failed: " .. tostring(value) end
    if type(value) ~= "table" then return nil, "JSON is not an object or array" end
    return value
end

local function encode_json(value)
    local ok, text = pcall(json.encode, value)
    if ok and type(text) == "string" then return text end
    return '{"ok":false,"error":"encode failed"}'
end

-- ---------------------------------------------------------------- normalising

local function as_bool(v)
    if v == true or v == 1 or v == "1" or v == "true" then return true end
    return false
end

local function as_number(v)
    local n = tonumber(v)
    if n and n == n and n ~= math.huge then return n end
    return nil
end

local function as_string(v)
    if type(v) == "string" then return v end
    if type(v) == "number" then return tostring(v) end
    return nil
end

local function trim(s)
    if type(s) ~= "string" then return "" end
    return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function mask_secret(s)
    s = trim(s)
    if s == "" then return "" end
    if #s <= 4 then return "••••" end
    return "••••••••" .. s:sub(-4)
end

local function is_array(t)
    if type(t) ~= "table" then return false end
    local n = 0
    for k in pairs(t) do
        if type(k) ~= "number" then return false end
        n = n + 1
    end
    return n > 0 and t[1] ~= nil
end

-- Accepts seconds or milliseconds; returns Unix seconds (0 = unknown).
local function to_seconds(v)
    local n = as_number(v)
    if not n or n <= 0 then
        if type(v) == "string" then
            local y, mo, d, h, mi, s = v:match("^(%d%d%d%d)%-(%d%d)%-(%d%d)[T ](%d%d):(%d%d):(%d%d)")
            if y then
                local ok, t = pcall(os.time, { year = tonumber(y), month = tonumber(mo), day = tonumber(d), hour = tonumber(h), min = tonumber(mi), sec = tonumber(s) })
                if ok and t then
                    local utc = os.time(os.date("!*t", t))
                    return t + (t - utc)
                end
            end
        end
        return 0
    end
    if n > 1e11 then n = math.floor(n / 1000) end
    return math.floor(n)
end

local function safe_icon_name(name)
    if type(name) ~= "string" then return nil end
    if name:match("^https://") or name:match("^data:image/") then return name end
    if name:find("%.%.") or name:match("^[/\\]") or name:match("^%a:") then return nil end
    if not name:match("^[%w%-%_/%.]+$") then return nil end
    return name
end

local MIME = { png = "image/png", jpg = "image/jpeg", jpeg = "image/jpeg", gif = "image/gif", webp = "image/webp" }

local icon_cache = {}

local function icon_data_url(appid, name, live_slug, locked)
    if not name then return nil end
    if name:match("^https://") or name:match("^data:image/") then return name end
    local key = tostring(appid) .. "/" .. name
    local root = plugin_root()
    local libdir, sep = library_dir()
    local libicons = libdir .. sep .. "icons" .. sep .. tostring(appid) .. sep
    local candidates = {}

    if live_slug and live_slug:match("^[%w][%w%-%_%.]*$") and not live_slug:find("%.%.") then
        key = tostring(appid) .. "/live/" .. live_slug .. (locked and "/locked" or "/unlocked")
        candidates[#candidates + 1] = { path = libicons .. live_slug .. (locked and "_locked.png" or ".png"), live = true }
        if locked then
            candidates[#candidates + 1] = { path = libicons .. "locked" .. sep .. live_slug .. ".png", live = true }
        end
        name = locked and ("locked/" .. live_slug .. ".png") or (live_slug .. ".png")
    else
        candidates[#candidates + 1] = { path = libicons .. name:gsub("/", sep), live = true }
    end
    if appid == 32330 or appid == 21000 or appid == 32440 or appid == 213330 then
        local bundled_name = locked and ("locked/" .. (live_slug or "") .. ".png") or ((live_slug or "") .. ".png")
        if not live_slug then bundled_name = name end
        table.insert(candidates, 1, { path = root .. "/data/icons/" .. tostring(appid) .. "/" .. bundled_name })
    end
    candidates[#candidates + 1] = { path = root .. "/data/icons/" .. tostring(appid) .. "/" .. name }
    candidates[#candidates + 1] = { path = root .. "\\data\\icons\\" .. tostring(appid) .. "\\" .. name:gsub("/", "\\") }

    for _, candidate in ipairs(candidates) do
        local f = io.open(candidate.path, "rb")
        if f then
            local size = f:seek("end")
            f:seek("set", 0)
            if size and size > 0 and size <= MAX_ICON_BYTES then
                local bytes = f:read("*a")
                f:close()
                local ext = (name:match("%.(%w+)$") or "png"):lower()
                local valid = true
                if ext == "png" then
                    valid = bytes:sub(1, 8) == "\137PNG\r\n\26\n"
                end
                if valid then
                    local cached = icon_cache[key]
                    if cached and cached.path == candidate.path and cached.bytes == bytes then
                        return cached.url
                    end
                    local ok, b64 = pcall(utils.base64_encode, bytes)
                    if ok and type(b64) == "string" then
                        local url = "data:" .. (MIME[ext] or "image/png") .. ";base64," .. b64
                        icon_cache[key] = { path = candidate.path, bytes = bytes, url = url }
                        return url
                    end
                end
            else
                f:close()
            end
        end
    end
    -- Do not cache misses: the background watcher may download the icon later.
    return nil
end

-- Turn whatever the catalog stored in icon / icon_locked into a path relative to
-- data/icons/<appid>/ (or library/icons/<appid>/).
-- The site API reports iconUrl like "/icons/213330/hero.png" or
-- "/icons/213330/locked/hero.png" (sometimes absolute https://... URLs, or a
-- generated "/api/badges/<id>" SVG). Those are mapped back to "<slug>.png" /
-- "locked/<slug>.png" so the local PNG is used. Returns rel, remote_https.
local function local_icon_rel(ref, slug, locked)
    local fallback = locked and ("locked/" .. slug .. ".png") or (slug .. ".png")
    if type(ref) ~= "string" then return fallback, nil end
    ref = trim(ref)
    if ref == "" then return fallback, nil end
    if ref:match("^data:image/") then return ref, nil end
    local remote = nil
    if ref:match("^https://") then remote = ref end
    local path = ref:gsub("[?#].*$", "")
    -- Bundled catalogs store "icons/<appid>/locked/<slug>.png" without a leading slash.
    local file = path:match("^/?icons/%d+/locked/([^/]+)$") or path:match("/icons/%d+/locked/([^/]+)$")
    if file and not file:find("%.%.") and file:match("^[%w%-%_%.]+$") then
        return "locked/" .. file, remote
    end
    file = path:match("^/?icons/%d+/([^/]+)$") or path:match("/icons/%d+/([^/]+)$")
    if file and file ~= "locked" and not file:find("%.%.") and file:match("^[%w%-%_%.]+$") then
        if locked and not path:find("/locked/", 1, true) then
            return "locked/" .. file, remote
        end
        return file, remote
    end
    if remote or path:match("^https?://") or path:match("^/") or path:find("/api/badges/", 1, true) then
        return fallback, remote
    end
    local safe = safe_icon_name(path)
    if safe and not safe:match("^https://") and not safe:match("^data:image/") then
        -- A bare "locked/<slug>.png" or "<slug>.png" (bundled catalogs) passes through.
        if locked and not safe:match("^locked/") and not safe:find("/", 1, true) then
            return "locked/" .. safe, remote
        end
        return safe, remote
    end
    return fallback, remote
end


local icon_name_cache = {}

local function public_icon_url(appid, name, slug, locked, remote)
    if type(remote) == "string" and remote:match("^https://legacyachievements%.vercel%.app/") then
        return remote
    end
    local rel
    if type(name) == "string" and name ~= "" and not name:match("^data:image/") and not name:match("^https://") then
        rel = name
    elseif type(slug) == "string" and slug ~= "" then
        rel = locked and ("locked/" .. slug .. ".png") or (slug .. ".png")
    end
    if not rel then
        if type(remote) == "string" and remote:match("^https://") then return remote end
        return ""
    end
    rel = rel:gsub("^/+", "")
    return DEFAULT_SITE_URL .. "/icons/" .. tostring(appid) .. "/" .. rel
end

local function normalize(doc, appid, live)
    local unlocked_map = {}
    if type(doc.unlocked) == "table" then
        if is_array(doc.unlocked) then
            for _, slug in ipairs(doc.unlocked) do
                if type(slug) == "string" then unlocked_map[slug] = 0 end
            end
        else
            for k, v in pairs(doc.unlocked) do
                if type(k) == "string" and v ~= false and v ~= 0 then
                    unlocked_map[k] = to_seconds(v)
                end
            end
        end
    end

    local raw = doc.achievements or (is_array(doc) and doc) or {}
    local items = {}

    local function push(entry, fallback_slug, idx)
        if type(entry) ~= "table" then return end
        local slug = as_string(entry.slug) or as_string(entry.id) or as_string(entry.apiName) or fallback_slug
        if not slug or slug == "" then return end
        local title = as_string(entry.title) or as_string(entry.name) or slug
        local desc = as_string(entry.description) or as_string(entry.desc) or ""
        local unlocked = as_bool(entry.unlocked) or as_bool(entry.achieved) or (unlocked_map[slug] ~= nil)
        local unlocked_at = to_seconds(entry.unlocked_at or entry.unlockedAt or entry.rtUnlocked or unlocked_map[slug])
        local pct = as_number(entry.global_pct or entry.globalPercent or entry.unlockPercent or entry.rarity) or 0
        if pct < 0 then pct = 0 elseif pct > 100 then pct = 100 end
        local order = as_number(entry.order or entry.displayOrder) or idx
        local icon_name, icon_remote = local_icon_rel(entry.icon or entry.iconUrl or entry.icon_url, slug, false)
        local locked_name, locked_remote = local_icon_rel(
            entry.icon_locked or entry.iconLocked or entry.lockedIcon or entry.lockedIconUrl or entry.iconLockedUrl, slug, true)

        items[#items + 1] = {
            slug = slug,
            title = title,
            description = desc,
            points = math.floor(as_number(entry.points or entry.gamerscore) or 0),
            category = as_string(entry.category) or "",
            order = order,
            hidden = as_bool(entry.hidden or entry.isSecret),
            unlocked = unlocked,
            unlocked_at = unlocked and unlocked_at or 0,
            global_pct = pct,
            icon_name = icon_name,
            locked_name = locked_name,
            icon_remote = icon_remote,
            locked_remote = locked_remote,
        }
    end

    if is_array(raw) then
        for i, entry in ipairs(raw) do push(entry, nil, i - 1) end
    elseif type(raw) == "table" then
        local idx = 0
        for slug, entry in pairs(raw) do
            push(entry, tostring(slug), idx)
            idx = idx + 1
        end
    end

    table.sort(items, function(a, b)
        if a.order ~= b.order then return a.order < b.order end
        return a.slug < b.slug
    end)

    local out = {}
    local unlocked_count = 0
    for i, a in ipairs(items) do
        if a.unlocked then unlocked_count = unlocked_count + 1 end
        -- Local PNG (bundled or downloaded by the watcher) always wins. A remote https
        -- URL is only a last resort, because a protected preview deployment answers it
        -- with an HTML login page and Steam then shows a blank tile.
        -- Do not embed icon bytes here. Millennium rejects a Lua backend return
        -- larger than 8 MB, and Morrowind's 50 icon pairs encode to about 14.5 MB.
        -- The frontend then never stores the catalog (hasData stays false).
        -- Public site URLs keep this response small; local PNGs are delivered
        -- separately by get_achievement_icons in small batches.
        local icon = public_icon_url(appid, a.icon_name, a.slug, false, a.icon_remote)
        local locked = public_icon_url(appid, a.locked_name, a.slug, true, a.locked_remote)
        if locked == "" then locked = icon end
        out[i] = {
            slug = a.slug,
            title = a.title,
            description = a.description,
            points = a.points,
            category = a.category,
            order = i - 1,
            hidden = a.hidden,
            unlocked = a.unlocked,
            unlocked_at = a.unlocked_at,
            global_pct = a.global_pct,
            icon = icon or "",
            icon_locked = locked or "",
            icon_file = a.icon_name,
            locked_file = a.locked_name,
            icon_remote = a.icon_remote,
            locked_remote = a.locked_remote,
        }
    end
    return out, unlocked_count
end

-- ---------------------------------------------------------------- dynamic supported AppIDs

local function collect_supported_appids()
    local seen = {}
    local list = {}
    local function add(v)
        local n = tonumber(v)
        if n and n > 0 then
            n = math.floor(n)
            if not seen[n] then
                seen[n] = true
                list[#list + 1] = n
            end
        end
    end

    -- 1. Bundled baseline games
    for _, id in ipairs(SUPPORTED_DEFAULT) do add(id) end

    -- 2. Dynamically synced supported_appids.json written by watcher
    local sp = supported_appids_path()
    if file_exists(sp) then
        local text = read_file(sp)
        local doc = text and decode_json(text) or nil
        if type(doc) == "table" then
            if type(doc.appids) == "table" then
                for _, id in ipairs(doc.appids) do add(id) end
            end
            if type(doc.games) == "table" then
                for _, g in ipairs(doc.games) do
                    if type(g) == "table" then add(g.appid or g.steamAppId or g.steam_app_id) end
                end
            end
            if is_array(doc) then
                for _, id in ipairs(doc) do add(id) end
            end
        end
    end

    -- 3. Merged live catalog index
    local dir, sep = library_dir()
    local index_text = read_file(dir .. sep .. "catalog.json")
    local index = index_text and decode_json(index_text) or nil
    if type(index) == "table" and type(index.games) == "table" then
        for _, g in ipairs(index.games) do
            if type(g) == "table" then add(g.appid) end
        end
    end

    table.sort(list)
    return list, seen
end

local function is_supported(appid)
    local _, seen = collect_supported_appids()
    if seen[appid] then return true end
    local dir, sep = library_dir()
    if file_exists(dir .. sep .. "games" .. sep .. tostring(appid) .. ".json") then return true end
    if file_exists(dir .. sep .. tostring(appid) .. ".json") then return true end
    local root = plugin_root()
    if file_exists(root .. "/data/" .. tostring(appid) .. ".json") then return true end
    if file_exists(root .. "\\data\\" .. tostring(appid) .. ".json") then return true end
    return false
end

local function parse_appid(v)
    if type(v) == "table" then v = v.appid or v.appId or v[1] end
    local n = tonumber(v)
    if not n then return nil end
    if n < 0 then n = n + 4294967296 end
    return math.floor(n)
end

-- ---------------------------------------------------------------- settings & watcher lifecycle

local function parse_steam_loginusers(text)
    if type(text) ~= "string" then return nil end
    text = text:gsub("^\239\187\191", "")
    local tokens = {}
    local i = 1
    while i <= #text do
        local c = text:sub(i, i)
        if c:match("%s") then
            i = i + 1
        elseif text:sub(i, i + 1) == "//" then
            local nl = text:find("\n", i, true)
            i = nl and (nl + 1) or (#text + 1)
        elseif c == "{" or c == "}" then
            tokens[#tokens + 1] = { kind = c, value = c }
            i = i + 1
        elseif c == '"' then
            local j = i + 1
            local chars = {}
            local closed = false
            while j <= #text do
                local d = text:sub(j, j)
                if d == "\\" and j < #text then
                    local e = text:sub(j + 1, j + 1)
                    if e == '"' or e == "\\" then
                        chars[#chars + 1] = e
                    else
                        chars[#chars + 1] = d .. e
                    end
                    j = j + 2
                elseif d == '"' then
                    closed = true
                    j = j + 1
                    break
                else
                    chars[#chars + 1] = d
                    j = j + 1
                end
            end
            if not closed then return nil end
            tokens[#tokens + 1] = { kind = "s", value = table.concat(chars) }
            i = j
        else
            local value = text:match('^[^\r\n\t {}"]+', i)
            if not value then return nil end
            tokens[#tokens + 1] = { kind = "s", value = value }
            i = i + #value
        end
    end

    local index = 1
    local function parse(nested)
        local out = {}
        while index <= #tokens do
            local t = tokens[index]
            index = index + 1
            if t.kind == "}" then
                if nested then return out end
                return nil
            end
            if t.kind ~= "s" then return nil end
            local v = tokens[index]
            index = index + 1
            if not v then return nil end
            if v.kind == "{" then
                local child = parse(true)
                if not child then return nil end
                out[t.value] = child
            elseif v.kind == "s" then
                out[t.value] = v.value
            else
                return nil
            end
        end
        if nested then return nil end
        return out
    end

    local doc = parse(false)
    if not doc then return nil end
    local users = nil
    for k, v in pairs(doc) do
        if k:lower() == "users" and type(v) == "table" then users = v end
    end
    if not users then return nil end

    local chosen_id, chosen = nil, nil
    local best = -1
    for id, info in pairs(users) do
        if type(id) == "string" and id:match("^%d+$") and #id == 17 and type(info) == "table" then
            local fields = {}
            for k, v in pairs(info) do fields[tostring(k):lower()] = v end
            local recent = tostring(fields.mostrecent or ""):lower()
            local score = tonumber(fields.timestamp) or 0
            if recent == "1" or recent == "true" then
                chosen_id, chosen = id, fields
                break
            elseif score > best then
                best = score
                chosen_id, chosen = id, fields
            end
        end
    end
    if not chosen_id then return nil end
    local persona = trim(as_string(chosen.personaname) or "")
    if persona == "" then persona = chosen_id end
    return { steam_id = chosen_id, persona_name = persona }
end

local function detect_steam_user()
    local candidates = {}
    local override = os.getenv("LEGACYACHIEVEMENTS_STEAM_DIR")
    if override and override ~= "" then
        candidates[#candidates + 1] = override
    else
        local ok, steam = pcall(function()
            if type(millennium.steam_path) == "function" then return millennium.steam_path() end
            return nil
        end)
        if ok and type(steam) == "string" and steam ~= "" then candidates[#candidates + 1] = steam end

        local root = plugin_root():gsub("[/\\]+$", "")
        local normalized = root:gsub("\\", "/")
        local steam_root = normalized:match("^(.*)/[Mm][Ii][Ll][Ll][Ee][Nn][Nn][Ii][Uu][Mm]/[Pp][Ll][Uu][Gg][Ii][Nn][Ss]/[^/]+$")
        if steam_root then candidates[#candidates + 1] = steam_root end

        for _, env in ipairs({ "PROGRAMFILES(X86)", "PROGRAMFILES", "PROGRAMW6432" }) do
            local value = os.getenv(env)
            if value and value ~= "" then candidates[#candidates + 1] = value .. "\\Steam" end
        end
        if is_windows() then
            candidates[#candidates + 1] = "C:\\Program Files (x86)\\Steam"
            candidates[#candidates + 1] = "C:\\Program Files\\Steam"
        else
            local home = os.getenv("HOME") or ""
            candidates[#candidates + 1] = home .. "/.steam/steam"
            candidates[#candidates + 1] = home .. "/.local/share/Steam"
        end
    end

    for _, steam in ipairs(candidates) do
        local sep = steam:find("\\", 1, true) and "\\" or "/"
        local text = read_file(steam:gsub("[/\\]+$", "") .. sep .. "config" .. sep .. "loginusers.vdf")
        if text then
            local ok, user = pcall(parse_steam_loginusers, text)
            if ok and user then return user end
        end
    end
    return nil
end

local function config_blank(v)
    return v == nil or (type(v) == "string" and trim(v) == "")
end

local function initialize_config()
    local p = config_path()
    local saved = {}
    local source = p
    if not file_exists(p) then
        local fallback = plugin_root() .. "/watcher/config.json"
        if file_exists(fallback) then source = fallback end
    end
    if file_exists(source) then
        local text = read_file(source)
        local doc = text and decode_json(text) or nil
        if type(doc) ~= "table" or is_array(doc) then
            log_warn("Existing configuration is unreadable; leaving it unchanged.")
            return false
        end
        saved = doc
    end

    local defaults = {
        site_url = DEFAULT_SITE_URL,
        username = "",
        steam_id = "",
        steam_persona_name = "",
        password = "",
        api_token = "",
        vercel_bypass_token = "",
        auto_start = true,
        auto_sync = true,
        auto_update = true,
        auto_update_plugin = true,
        games = { 21000, 213330, 32440, 32330, 21090, 21110, 21120, 16450, 22320, 32370, 12200, 15700, 15710, 9480, 46500, 46510, 17410, 6860, 6850, 247430, 22370, 48190, 15100, 19680, 13520, 10090, 8400, 24880, 19900, 33230, 21670, 7000, 8140, 8000, 39510, 47810, 1238040 },
        poll_seconds = 0.4,
        catalog_sync_interval_seconds = 1800,
        sync_timeout_seconds = 6,
        test_unlock_slug = "theatrical-pursuits",
        steam_library_export = true,
        toast_sound_enabled = true,
        toast_sound_path = "",
        save_dirs = {},
    }
    local changed = not file_exists(p)

    if saved.auto_update == nil and saved.auto_update_plugin ~= nil then
        saved.auto_update = saved.auto_update_plugin
        changed = true
    elseif saved.auto_update ~= nil and saved.auto_update_plugin == nil then
        saved.auto_update_plugin = saved.auto_update
        changed = true
    end

    for k, v in pairs(defaults) do
        if saved[k] == nil then
            saved[k] = v
            changed = true
        end
    end

    if config_blank(saved.site_url) then
        saved.site_url = DEFAULT_SITE_URL
        changed = true
    end

    if config_blank(saved.username) or config_blank(saved.steam_id) then
        local user = detect_steam_user()
        if user then
            if config_blank(saved.steam_id) then
                saved.steam_id = user.steam_id
                changed = true
            end
            if config_blank(saved.steam_persona_name) and tostring(saved.steam_id) == user.steam_id then
                saved.steam_persona_name = user.persona_name
                changed = true
            end
            if config_blank(saved.username) then
                saved.username = user.persona_name
                changed = true
            end
        end
    end

    if changed then
        ensure_dir(data_dir())
        local encoded = encode_json(saved)
        if not encoded then return false end
        local ok, err = write_file_atomic(p, encoded .. "\n")
        if not ok then
            log_warn("Could not create automatic configuration: " .. tostring(err))
            return false
        end
    end
    return true
end


local function load_config()
    local cfg = {
        site_url = DEFAULT_SITE_URL,
        username = DEFAULT_USERNAME,
        api_token = "",
        vercel_bypass_token = "",
        auto_start = true,
        games = { 21000, 213330, 32440, 32330, 21090, 21110, 21120, 16450, 22320, 32370, 12200, 15700, 15710, 9480, 46500, 46510, 17410, 6860, 6850, 247430, 22370, 48190, 15100, 19680, 13520, 10090, 8400, 24880, 19900, 33230, 21670, 7000, 8140, 8000, 39510, 47810, 1238040 },
        poll_seconds = 0.4,
        catalog_sync_interval_seconds = 1800,
        steam_library_export = true,
        toast_sound_enabled = true,
    }
    local p = config_path()
    if file_exists(p) then
        local text = read_file(p)
        local doc = text and decode_json(text) or nil
        if type(doc) == "table" then
            for k, v in pairs(doc) do cfg[k] = v end
        end
    end
    if cfg.auto_start == nil then cfg.auto_start = true end
    if trim(cfg.site_url) == "" then cfg.site_url = DEFAULT_SITE_URL end
    if trim(cfg.site_url):gsub("/+$", "") == LEGACY_SITE_URL and trim(as_string(cfg.vercel_bypass_token) or "") == "" then
        cfg.site_url = DEFAULT_SITE_URL
    end
    if type(cfg.api_base_url) == "string" and cfg.api_base_url:gsub("/+$", "") == LEGACY_SITE_URL and trim(as_string(cfg.vercel_bypass_token) or "") == "" then
        cfg.api_base_url = DEFAULT_SITE_URL
    end
    if trim(cfg.username) == "" then cfg.username = DEFAULT_USERNAME end
    return cfg
end

local HEARTBEAT_TIMEOUT = 20
local STARTUP_GRACE = 30
local RETRY_DELAYS = { 60, 120, 300 }
local last_launch_attempt_ts = nil
local launch_attempts = 0
local auto_monitor = false
local last_oneshot_ts = nil

local function heartbeat_path()
    local dir, sep = data_dir()
    return dir .. sep .. "watcher.heartbeat"
end

local function read_heartbeat()
    local f = io.open(heartbeat_path(), "rb")
    if not f then return nil, nil end
    local raw = f:read("*a") or ""
    f:close()
    local pid, ts = raw:match("^%s*(%d+)|(%d+)")
    pid, ts = tonumber(pid), tonumber(ts)
    if not pid or not ts or pid <= 0 then return nil, nil end
    local age = os.time() - ts
    if age <= HEARTBEAT_TIMEOUT and age >= -5 then
        return math.floor(pid), ts
    end
    return nil, nil
end

local function read_pid()
    local heartbeat_pid = read_heartbeat()
    if heartbeat_pid then return heartbeat_pid end
    local p = pid_path()
    local f = io.open(p, "rb")
    if not f then return tracked_pid end
    local raw = f:read("*a") or ""
    f:close()
    local n = tonumber(trim(raw))
    if n and n > 0 then return math.floor(n) end
    return tracked_pid
end

-- Pure file I/O: never starts a process while checking watcher status.
local function is_pid_running(pid)
    pid = tonumber(pid)
    if not pid or pid <= 0 then return false end
    local heartbeat_pid = read_heartbeat()
    return heartbeat_pid ~= nil and heartbeat_pid == math.floor(pid)
end

local function ps_quote(s)
    return "'" .. tostring(s or ""):gsub("'", "''") .. "'"
end

--- Pure command builder for hidden Windows watcher startup (also tested offline by test_backend.lua).
function build_windows_launch_command(script_path, pid_file, extra_args)
    local win_script = tostring(script_path or ""):gsub("/", "\\")
    local win_pid = tostring(pid_file or ""):gsub("/", "\\")
    local args_ps = "@(" .. ps_quote(win_script)
    if type(extra_args) == "table" then
        for _, a in ipairs(extra_args) do
            args_ps = args_ps .. "," .. ps_quote(tostring(a))
        end
    end
    args_ps = args_ps .. ")"

    -- Try pythonw.exe / pyw.exe first (zero console), then py.exe / python.exe with -WindowStyle Hidden.
    local ps = table.concat({
        "$s=" .. ps_quote(win_script) .. ";",
        "$a=" .. args_ps .. ";",
        "$py=$null;",
        "foreach($c in @('pythonw.exe','pyw.exe','py.exe','python.exe')){",
        "  $cmd=Get-Command $c -ErrorAction SilentlyContinue;",
        "  if($cmd){$py=$cmd.Source;break}",
        "}",
        "if(-not $py){exit 1}",
        "if($py -match '(pyw?|py)\\.exe$'){$a=@('-3')+$a}",
        "$p=Start-Process -FilePath $py -ArgumentList $a -WindowStyle Hidden -PassThru;",
        "if($p -and $p.Id){Set-Content -Path " .. ps_quote(win_pid) .. " -Value $p.Id -Encoding ASCII}",
    }, " ")

    local escaped_ps = ps:gsub('"', '\\"')
    return 'start "" /B powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -Command "' .. escaped_ps .. '"'
end

local function vb_quote(value)
    return '"' .. tostring(value):gsub('"', '""'):gsub("[\r\n]", "") .. '"'
end

local function utf16le(text)
    local out = { string.char(255, 254) }
    local i = 1
    local function put(n)
        out[#out + 1] = string.char(n % 256, math.floor(n / 256))
    end
    while i <= #text do
        local c = string.byte(text, i)
        local cp, len = c, 1
        if c >= 240 and i + 3 <= #text then
            cp = (c - 240) * 262144 + (string.byte(text, i + 1) - 128) * 4096
                + (string.byte(text, i + 2) - 128) * 64 + (string.byte(text, i + 3) - 128)
            len = 4
        elseif c >= 224 and i + 2 <= #text then
            cp = (c - 224) * 4096 + (string.byte(text, i + 1) - 128) * 64 + (string.byte(text, i + 2) - 128)
            len = 3
        elseif c >= 192 and i + 1 <= #text then
            cp = (c - 192) * 64 + (string.byte(text, i + 1) - 128)
            len = 2
        end
        if cp > 65535 then
            cp = cp - 65536
            put(55296 + math.floor(cp / 1024))
            put(56320 + cp % 1024)
        else
            put(cp)
        end
        i = i + len
    end
    return table.concat(out)
end

function build_windows_vbs(script_path, extra_args)
    local win_script = tostring(script_path or ""):gsub("/", "\\")
    local args = '"' .. win_script .. '"'
    if type(extra_args) == "table" then
        for _, a in ipairs(extra_args) do
            args = args .. ' "' .. tostring(a):gsub('"', "") .. '"'
        end
    end
    local lines = {
        "Option Explicit",
        "Dim sh, fso, names, i, exe, args, result",
        "Set sh = CreateObject(\"WScript.Shell\")",
        "Set fso = CreateObject(\"Scripting.FileSystemObject\")",
        "",
        "Function FindExe(name)",
        "  Dim folders, folder, candidate, j",
        "  folders = Split(sh.ExpandEnvironmentStrings(\"%PATH%\"), \";\")",
        "  For j = 0 To UBound(folders)",
        "    folder = Trim(folders(j))",
        "    If Len(folder) >= 2 Then",
        "      If Left(folder, 1) = Chr(34) And Right(folder, 1) = Chr(34) Then folder = Mid(folder, 2, Len(folder) - 2)",
        "    End If",
        "    If Len(folder) > 0 Then",
        "      If Right(folder, 1) <> \"\\\" Then folder = folder & \"\\\"",
        "      candidate = folder & name",
        "      On Error Resume Next",
        "      If fso.FileExists(candidate) Then",
        "        FindExe = candidate",
        "        Exit Function",
        "      End If",
        "      Err.Clear",
        "      On Error GoTo 0",
        "    End If",
        "  Next",
        "  FindExe = \"\"",
        "End Function",
        "",
        "names = Array(\"pythonw.exe\", \"pyw.exe\", \"py.exe\", \"python.exe\")",
        "exe = \"\"",
        "For i = 0 To UBound(names)",
        "  exe = FindExe(names(i))",
        "  If exe <> \"\" Then Exit For",
        "Next",
        "If exe = \"\" Then WScript.Quit 1",
        "args = " .. vb_quote(args),
        "If LCase(fso.GetFileName(exe)) = \"py.exe\" Or LCase(fso.GetFileName(exe)) = \"pyw.exe\" Then args = \"-3 \" & args",
        "On Error Resume Next",
        "sh.Run Chr(34) & exe & Chr(34) & \" \" & args, 0, False",
        "If Err.Number <> 0 Then WScript.Quit 1",
    }
    return table.concat(lines, "\r\n") .. "\r\n"
end

local function updater_is_applying()
    local dir, sep = data_dir()
    local text = read_file(dir .. sep .. "updater.applying")
    local doc = text and decode_json(text) or nil
    if type(doc) ~= "table" then return false end
    local stamp = tonumber(doc.time)
    return stamp ~= nil and os.time() - stamp >= -5 and os.time() - stamp < 120
end

local function stop_watcher_internal()
    local pid = read_pid()
    local stopped = false
    local running = pid and is_pid_running(pid)
    -- A watcher that is still starting may have written its PID but not yet its heartbeat.
    if not running and pid and last_launch_attempt_ts and (os.time() - last_launch_attempt_ts) < STARTUP_GRACE then
        running = true
    end
    if running then
        if is_windows() then
            local cmd = 'taskkill /PID ' .. tostring(pid) .. ' /T /F >NUL 2>&1'
            if type(utils.exec) == "function" then
                run_hidden(cmd)
            else
                -- Fallback: ask the watcher to exit through a file, without opening a console.
                local dir, sep = data_dir()
                local f = io.open(dir .. sep .. "watcher.stop", "wb")
                if f then f:write(tostring(pid)); f:close() end
            end
        else
            pcall(os.execute, "kill " .. tostring(pid) .. " 2>/dev/null")
        end
        stopped = true
        log_info("Stopped watcher process (PID " .. tostring(pid) .. ")")
    end
    tracked_pid = nil
    last_launch_attempt_ts = nil
    pcall(os.remove, pid_path())
    pcall(os.remove, heartbeat_path())
    return stopped, pid
end

local function start_watcher_internal(extra_args)
    if updater_is_applying() then
        return false, nil, "update_in_progress"
    end
    local is_oneshot = type(extra_args) == "table" and #extra_args > 0
    local now = os.time()
    if not is_oneshot then
        local existing = read_pid()
        if existing and is_pid_running(existing) then
            tracked_pid = existing
            return true, existing, "already_running"
        end
        if last_launch_attempt_ts and now >= last_launch_attempt_ts and now - last_launch_attempt_ts < STARTUP_GRACE then
            return true, read_pid(), "starting"
        end
        if launch_attempts > 0 then
            if launch_attempts > #RETRY_DELAYS then
                return false, nil, "retry_limit"
            end
            local delay = RETRY_DELAYS[launch_attempts]
            if last_launch_attempt_ts and now - last_launch_attempt_ts < delay then
                return false, nil, "retry_backoff"
            end
        end
        last_launch_attempt_ts = now
        launch_attempts = launch_attempts + 1
        local dir, sep = data_dir()
        pcall(os.remove, dir .. sep .. "watcher.stop")
        pcall(os.remove, heartbeat_path())
    else
        if last_oneshot_ts and now >= last_oneshot_ts and now - last_oneshot_ts < 5 then
            return true, nil, "sync_cooldown"
        end
        last_oneshot_ts = now
    end

    local script = watcher_script_path()
    if not file_exists(script) then
        log_warn("Bundled watcher script not found at: " .. script)
        return false, nil, "watcher_script_missing"
    end

    local ddir = data_dir()
    ensure_dir(ddir)
    ensure_dir(library_dir())

    if is_windows() then
        local helper = ddir .. "\\" .. (is_oneshot and "launch-sync.vbs" or "launch-watcher.vbs")
        local f = io.open(helper, "wb")
        local ok = false
        if f then
            local written = f:write(utf16le(build_windows_vbs(script, extra_args)))
            f:close()
            if written then
                ok = run_hidden('wscript.exe //B //Nologo "' .. helper .. '"')
            end
        end
        if not ok and type(utils.exec) == "function" then
            -- Fallback for systems where Windows Script Host is disabled or Python
            -- is only available through a Microsoft Store alias.
            local pid_target = is_oneshot and (ddir .. "\\sync.pid") or pid_path()
            local cmd = build_windows_launch_command(script, pid_target, extra_args)
            ok = run_hidden(cmd)
        end
        if not ok then
            log_warn("Failed to launch Windows watcher process")
            return false, nil, "spawn_failed"
        end
        log_info("Spawned hidden Windows watcher" .. (is_oneshot and " (one-shot)" or ""))
        return true, read_pid(), "spawned"
    else
        local arg_str = ""
        if is_oneshot then
            for _, a in ipairs(extra_args) do
                arg_str = arg_str .. " '" .. tostring(a):gsub("'", "'\\''") .. "'"
            end
        end
        local s_esc = script:gsub("'", "'\\''")
        local p_esc = pid_path():gsub("'", "'\\''")
        local cmd
        if is_oneshot then
            cmd = "nohup python3 '" .. s_esc .. "'" .. arg_str .. " >/dev/null 2>&1 &"
        else
            cmd = "nohup python3 '" .. s_esc .. "' >/dev/null 2>&1 & echo $! > '" .. p_esc .. "'"
        end
        local ok = pcall(os.execute, cmd)
        if not ok then return false, nil, "spawn_failed" end
        local new_pid = read_pid()
        if not is_oneshot then tracked_pid = new_pid end
        log_info("Spawned Unix watcher (PID " .. tostring(new_pid or "?") .. ")")
        return true, new_pid, "spawned"
    end
end

local function monitor_watcher()
    if not auto_monitor then return end
    if os.getenv("LEGACYACHIEVEMENTS_NO_AUTOSTART") == "1" then return end
    local pid = read_heartbeat()
    local now = os.time()
    if pid then
        -- Reset the retry budget only after the watcher has remained healthy.
        if last_launch_attempt_ts and now - last_launch_attempt_ts >= 60 then
            launch_attempts = 0
            last_launch_attempt_ts = nil
        end
        return
    end
    if launch_attempts > #RETRY_DELAYS then return end
    if last_launch_attempt_ts then
        local elapsed = now - last_launch_attempt_ts
        if elapsed < 0 then
            last_launch_attempt_ts = now
            return
        end
        if elapsed < STARTUP_GRACE then return end
        local delay = RETRY_DELAYS[math.max(1, launch_attempts)] or RETRY_DELAYS[#RETRY_DELAYS]
        if elapsed < delay then return end
    end
    local ok, _, state = start_watcher_internal()
    log_info("watcher retry: ok=" .. tostring(ok) .. " state=" .. tostring(state))
end

local function build_settings_payload(extra)
    local cfg = load_config()
    local pid = read_pid()
    local running = is_pid_running(pid)
    if not running then pid = nil end
    local has_api = trim(cfg.api_token) ~= ""
    local has_bypass = trim(cfg.vercel_bypass_token) ~= ""
    local has_pw = trim(cfg.password) ~= ""
    local appids = collect_supported_appids()

    local update_dir, update_sep = data_dir()
    local update_text = read_file(update_dir .. update_sep .. "updater_state.json")
    local update_state = update_text and decode_json(update_text) or {}
    if type(update_state) ~= "table" then update_state = {} end
    local function update_disabled(v)
        return v == false or v == 0 or v == "0" or v == "false" or v == "no" or v == "off"
    end

    local payload = {
        ok = true,
        version = PLUGIN_VERSION,
        auto_update = not (update_disabled(cfg.auto_update) or update_disabled(cfg.auto_update_plugin)),
        update_status = as_string(update_state.status) or "",
        update_message = as_string(update_state.message) or "",
        update_error = as_string(update_state.error) or "",
        last_update_check = as_string(update_state.last_update_check) or "",
        last_updated_version = as_string(update_state.last_updated_version) or "",
        update_restart_required = update_state.restart_required == true,
        site_url = trim(cfg.site_url),
        username = trim(cfg.username),
        has_api_token = has_api,
        api_token_masked = mask_secret(cfg.api_token),
        has_bypass_token = has_bypass,
        bypass_token_masked = mask_secret(cfg.vercel_bypass_token),
        auto_start = cfg.auto_start ~= false,
        configured = has_api or has_pw,
        watcher_running = running,
        watcher_pid = pid,
        supported_count = #appids,
        config_path = config_path(),
        log_path = log_path(),
        last_log_lines = read_last_log_lines(15),
    }
    if type(extra) == "table" then
        for k, v in pairs(extra) do payload[k] = v end
    end
    return payload
end

-- ---------------------------------------------------------------- callables

--- -> JSON string: { ok, version, appids = [...], library_dir, plugin_root }
function list_supported_appids()
    pcall(monitor_watcher)
    local dir = library_dir()
    local appids = collect_supported_appids()
    return encode_json({
        ok = true,
        version = PLUGIN_VERSION,
        appids = appids,
        library_dir = dir,
        plugin_root = plugin_root(),
    })
end

local function read_json_file(path)
    if not file_exists(path) then return nil end
    local text = read_file(path)
    if not text then return nil end
    return decode_json(text)
end

local function version_at_least(value, minimum)
    if type(value) ~= "string" then return false end
    local a, b, c = value:match("^(%d+)%.(%d+)%.(%d+)$")
    local x, y, z = minimum:match("^(%d+)%.(%d+)%.(%d+)$")
    if not a or not x then return false end
    local av = { tonumber(a), tonumber(b), tonumber(c) }
    local bv = { tonumber(x), tonumber(y), tonumber(z) }
    for i = 1, 3 do
        if av[i] ~= bv[i] then return av[i] > bv[i] end
    end
    return true
end

local function valid_live_doc(doc, appid)
    if type(doc) ~= "table" or doc.format ~= "legacyachievements-live-v1" then return false end
    if tonumber(doc.appid) ~= appid or type(doc.achievements) ~= "table" then return false end
    if not version_at_least(doc.plugin_version, "0.4.0") then return false end
    local seen = {}
    local count = 0
    for k, a in pairs(doc.achievements) do
        if type(k) ~= "number" or type(a) ~= "table" or type(a.slug) ~= "string" then return false end
        if not a.slug:match("^[%w][%w%-%_%.]*$") or a.slug:find("%.%.") or seen[a.slug] then return false end
        seen[a.slug] = true
        count = count + 1
    end
    return count == #doc.achievements
end

local function collect_unlocks(doc, out)
    if type(doc) ~= "table" then return end
    local function add(slug, when)
        if type(slug) == "string" then
            local t = to_seconds(when)
            if out[slug] == nil or (out[slug] == 0 and t > 0) then out[slug] = t end
        end
    end
    local raw = doc.achievements or (is_array(doc) and doc) or {}
    if type(raw) == "table" then
        for key, a in pairs(raw) do
            if type(a) == "table" and (as_bool(a.unlocked) or as_bool(a.achieved)) then
                local slug = as_string(a.slug) or as_string(a.id) or as_string(a.apiName)
                if not slug and type(key) == "string" then slug = key end
                add(slug, a.unlocked_at or a.unlockedAt or a.rtUnlocked)
            end
        end
    end
    if type(doc.unlocked) == "table" then
        if is_array(doc.unlocked) then
            for _, slug in ipairs(doc.unlocked) do add(slug, 0) end
        else
            for slug, value in pairs(doc.unlocked) do
                if value ~= false and value ~= 0 then add(slug, value) end
            end
        end
    end
end

local revision_hashes = {}
local revision_hash_count = 0

local function content_hash(text)
    local cached = revision_hashes[text]
    if cached then return cached end
    local h = 5381
    for i = 1, #text do
        h = (h * 33 + string.byte(text, i)) % 4294967296
    end
    local result = string.format("%.0f", h)
    revision_hash_count = revision_hash_count + 1
    if revision_hash_count > 1000 then
        for k in pairs(revision_hashes) do revision_hashes[k] = nil end
        revision_hash_count = 1
    end
    revision_hashes[text] = result
    return result
end

--- appid -> JSON string:
--- { ok, appid, source = "library" | "bundled" | "none", path, game, achievements = [...], unlocked, total, warnings = [...] }
function get_library_achievements(appid_arg)
    local appid = parse_appid(appid_arg)
    if not appid then
        return encode_json({ ok = false, error = "missing appid" })
    end
    if not is_supported(appid) then
        return encode_json({ ok = false, appid = appid, error = "unsupported appid", source = "none" })
    end

    local warnings = {}
    local dir, sep = library_dir()
    local user_path = dir .. sep .. tostring(appid) .. ".json"
    local bundled_path = plugin_root() .. "/data/" .. tostring(appid) .. ".json"
    local bundled_path_win = plugin_root() .. "\\data\\" .. tostring(appid) .. ".json"

    local doc, source, path
    local live_path = dir .. sep .. "games" .. sep .. tostring(appid) .. ".json"
    if file_exists(live_path) then
        local live = read_json_file(live_path)
        if valid_live_doc(live, appid) then
            doc, source, path = live, "live", live_path
        else
            warnings[#warnings + 1] = "live catalog unreadable or outdated, using fallback data"
        end
    end
    if not doc and file_exists(user_path) then
        local text, err = read_file(user_path)
        local parsed, derr
        if text then parsed, derr = decode_json(text) end
        if parsed then
            doc, source, path = parsed, "library", user_path
        else
            warnings[#warnings + 1] = "library file unreadable (" .. tostring(err or derr) .. "), using bundled sample"
            log_warn("Could not read " .. user_path .. ": " .. tostring(err or derr))
        end
    end
    if not doc then
        local text, err = read_file(bundled_path)
        if not text then text, err = read_file(bundled_path_win) end
        local parsed, derr
        if text then parsed, derr = decode_json(text) end
        if parsed then
            doc, source, path = parsed, "bundled", bundled_path
        else
            warnings[#warnings + 1] = "bundled data unreadable: " .. tostring(err or derr)
        end
    end
    if not doc then
        return encode_json({ ok = false, appid = appid, source = "none", error = "no achievement data", warnings = warnings })
    end

    -- Built-in games always display the catalog supported by this plugin's watcher.
    -- Preserve unlocks and rarity from cached library files written by older versions.
    if source == "library" and (appid == 21000 or appid == 213330 or appid == 32440 or appid == 32330 or appid == 21090 or appid == 21110 or appid == 21120 or appid == 16450 or appid == 22320 or appid == 32370 or appid == 12200 or appid == 15700 or appid == 15710 or appid == 9480 or appid == 46500 or appid == 46510 or appid == 17410 or appid == 6860 or appid == 6850 or appid == 247430 or appid == 22370 or appid == 48190 or appid == 15100 or appid == 19680 or appid == 13520 or appid == 10090 or appid == 8400 or appid == 24880 or appid == 19900 or appid == 33230 or appid == 21670 or appid == 7000 or appid == 8140 or appid == 8000 or appid == 39510 or appid == 47810 or appid == 1238040) then
        local text = read_file(bundled_path)
        if not text then text = read_file(bundled_path_win) end
        local bundled = text and decode_json(text) or nil
        if type(bundled) == "table" and type(bundled.achievements) == "table" then
            local cached = {}
            local raw = doc.achievements or (is_array(doc) and doc) or {}
            if type(raw) == "table" then
                for key, entry in pairs(raw) do
                    if type(entry) == "table" then
                        local slug = as_string(entry.slug) or as_string(entry.id) or as_string(entry.apiName)
                        if not slug and type(key) == "string" then slug = key end
                        if slug then cached[slug] = entry end
                    end
                end
            end
            local merged = {}
            for i, current in ipairs(bundled.achievements) do
                local entry = {}
                for k, v in pairs(current) do entry[k] = v end
                local previous = cached[current.slug]
                entry.unlocked = false
                entry.unlocked_at = 0
                entry.global_pct = 0
                entry.unlockPercent = 0
                if previous then
                    entry.unlocked = as_bool(previous.unlocked) or as_bool(previous.achieved)
                    entry.unlocked_at = to_seconds(previous.unlocked_at or previous.unlockedAt or previous.rtUnlocked)
                    entry.global_pct = as_number(previous.global_pct or previous.globalPercent or previous.unlockPercent or previous.rarity) or 0
                    entry.unlockPercent = entry.global_pct
                    entry.icon = previous.icon or previous.iconUrl or previous.icon_url or current.icon
                    entry.icon_locked = previous.icon_locked or previous.lockedIconUrl or previous.iconLocked or previous.icon_locked_url or current.icon_locked
                end
                merged[i] = entry
            end
            doc = { game = doc.game or doc.title or bundled.game, achievements = merged, unlocked = doc.unlocked }
        end
    end

    if (appid == 32330 or appid == 21000 or appid == 32440 or appid == 213330 or appid == 21110) and source == "live" then
        -- Older synced catalogs may contain only part of the current achievement set.
        -- Display the bundled set while preserving unlocks and rarity.
        local text = read_file(bundled_path)
        if not text then text = read_file(bundled_path_win) end
        local bundled = text and decode_json(text) or nil
        if type(bundled) == "table" and type(bundled.achievements) == "table" then
            local previous = {}
            for _, entry in ipairs(doc.achievements) do previous[entry.slug] = entry end
            local unlocks = {}
            collect_unlocks(doc, unlocks)
            local merged = {}
            for i, current in ipairs(bundled.achievements) do
                local entry = {}
                for k, v in pairs(current) do entry[k] = v end
                local old = previous[current.slug]
                entry.unlocked = unlocks[current.slug] ~= nil
                entry.unlocked_at = unlocks[current.slug] or 0
                if old then
                    entry.global_pct = old.global_pct or old.unlockPercent or 0
                    entry.unlockPercent = entry.global_pct
                end
                merged[i] = entry
            end
            doc = { game = doc.game or bundled.game, achievements = merged }
        end
    end

    if source == "live" then
        local unlocks = {}
        collect_unlocks(doc, unlocks)
        collect_unlocks(read_json_file(user_path), unlocks)
        local state = read_json_file(dir .. sep .. tostring(appid) .. ".watcher-state.json")
        if type(state) == "table" and type(state.unlocked) == "table" then
            for slug, when in pairs(state.unlocked) do
                if type(slug) == "string" then
                    local t = to_seconds(when)
                    if unlocks[slug] == nil or (unlocks[slug] == 0 and t > 0) then unlocks[slug] = t end
                end
            end
        end
        collect_unlocks(read_json_file(bundled_path) or read_json_file(bundled_path_win), unlocks)
        local merged = {}
        for i, current in ipairs(doc.achievements) do
            local entry = {}
            for k, v in pairs(current) do entry[k] = v end
            if unlocks[current.slug] ~= nil then
                entry.unlocked = true
                entry.unlocked_at = unlocks[current.slug]
            end
            merged[i] = entry
        end
        doc = { game = doc.game, achievements = merged }
    end

    local ok, list, unlocked = pcall(normalize, doc, appid, source == "live")
    if not ok then
        log_warn("normalize failed for " .. tostring(appid) .. ": " .. tostring(list))
        return encode_json({ ok = false, appid = appid, source = source, error = "could not parse achievements" })
    end

    local marker = { tostring(source), tostring(doc.game or "") }
    for _, a in ipairs(list) do
        marker[#marker + 1] = table.concat({
            a.slug, a.unlocked and "1" or "0", tostring(a.unlocked_at), tostring(a.global_pct),
            a.title, a.description, tostring(a.points), a.category, tostring(a.hidden),
            content_hash(a.icon), content_hash(a.icon_locked)
        }, "|")
    end

    local cached_names = {}
    for _, a in ipairs(list) do
        cached_names[a.slug] = {
            icon_file = a.icon_file,
            locked_file = a.locked_file,
            live = source == "live",
        }
        a.icon_file = nil
        a.locked_file = nil
        a.icon_remote = nil
        a.locked_remote = nil
    end
    icon_name_cache[appid] = cached_names

    return encode_json({
        ok = true,
        appid = appid,
        source = source,
        path = path,
        game = as_string(doc.game) or as_string(doc.title) or "",
        achievements = list,
        unlocked = unlocked,
        total = #list,
        revision = table.concat(marker, ","),
        warnings = warnings,
    })
end


-- Local icon bytes, split so each reply stays well under Millennium's 8 MB return limit.
local ICON_BATCH_BUDGET = 3 * 1024 * 1024

--- appid, start (1-based) -> JSON string:
--- { ok, appid, start, next_start, done, icons = [{ slug, icon, icon_locked }] }
function get_achievement_icons(arg)
    local appid = parse_appid(arg)
    if not appid then
        return encode_json({ ok = false, error = "missing appid" })
    end
    if not is_supported(appid) then
        return encode_json({ ok = false, appid = appid, error = "unsupported appid" })
    end
    local start = 1
    if type(arg) == "table" then
        start = math.floor(tonumber(arg.start or arg.cursor) or 1)
    end
    if start < 1 then start = 1 end

    if not icon_name_cache[appid] then
        get_library_achievements({ appid = appid })
    end
    local loaded = get_library_achievements({ appid = appid })
    local catalog = decode_json(loaded)
    if type(catalog) ~= "table" or not catalog.ok or type(catalog.achievements) ~= "table" then
        return encode_json({ ok = false, appid = appid, error = (type(catalog) == "table" and catalog.error) or "no achievement data" })
    end
    local names = icon_name_cache[appid] or {}

    local icons = {}
    local used = 0
    local i = start
    local total = #catalog.achievements
    while i <= total do
        local a = catalog.achievements[i]
        local meta = names[a.slug] or {}
        local live_slug = meta.live and a.slug or nil
        local icon = icon_data_url(appid, meta.icon_file or (a.slug .. ".png"), live_slug, false)
        local locked = icon_data_url(appid, meta.locked_file or ("locked/" .. a.slug .. ".png"), live_slug, true)
        if type(icon) ~= "string" or not icon:match("^data:image/") then icon = "" end
        if type(locked) ~= "string" or not locked:match("^data:image/") then locked = "" end
        local cost = #icon + #locked
        if #icons > 0 and used + cost > ICON_BATCH_BUDGET then
            break
        end
        icons[#icons + 1] = { slug = a.slug, icon = icon, icon_locked = locked }
        used = used + cost
        i = i + 1
    end
    return encode_json({
        ok = true,
        appid = appid,
        start = start,
        next_start = i,
        done = i > total,
        icons = icons,
    })
end

--- -> JSON string with non-secret settings + watcher status + recent logs
function get_settings()
    return encode_json(build_settings_payload())
end

--- Saves settings to %LOCALAPPDATA%\LegacyAchievements\config.json and restarts watcher.
function save_settings(arg)
    if updater_is_applying() then
        return encode_json({ ok = false, error = "An update is being installed. Please try again in a moment." })
    end
    local incoming = nil
    if type(arg) == "string" then
        incoming = decode_json(arg)
    elseif type(arg) == "table" then
        if type(arg.payload) == "string" then
            incoming = decode_json(arg.payload)
        elseif type(arg.json_str) == "string" then
            incoming = decode_json(arg.json_str)
        elseif type(arg[1]) == "string" then
            incoming = decode_json(arg[1])
        else
            incoming = arg
        end
    end
    if type(incoming) ~= "table" then
        return encode_json({ ok = false, error = "invalid settings payload" })
    end

    local cfg = load_config()

    if incoming.username ~= nil then
        local u = trim(as_string(incoming.username) or "")
        if u ~= "" then cfg.username = u end
    end

    if incoming.site_url ~= nil then
        local url = trim(as_string(incoming.site_url) or "")
        if url ~= "" then
            if not url:match("^https?://") then
                return encode_json({ ok = false, error = "site_url must start with https:// or http://" })
            end
            cfg.site_url = url:gsub("/+$", "")
        end
    end

    if incoming.clear_api_token == true then
        cfg.api_token = ""
    elseif type(incoming.api_token) == "string" and trim(incoming.api_token) ~= "" then
        cfg.api_token = trim(incoming.api_token)
    end

    if incoming.clear_bypass_token == true then
        cfg.vercel_bypass_token = ""
    elseif type(incoming.vercel_bypass_token) == "string" and trim(incoming.vercel_bypass_token) ~= "" then
        cfg.vercel_bypass_token = trim(incoming.vercel_bypass_token)
    end

    if incoming.auto_start ~= nil then
        cfg.auto_start = as_bool(incoming.auto_start)
    end

    if incoming.auto_update ~= nil then
        cfg.auto_update = as_bool(incoming.auto_update)
        cfg.auto_update_plugin = cfg.auto_update
    end

    local ddir = data_dir()
    ensure_dir(ddir)
    ensure_dir(library_dir())

    local ok, err = write_file_atomic(config_path(), encode_json(cfg) .. "\n")
    if not ok then
        return encode_json({ ok = false, error = "failed to write config.json: " .. tostring(err) })
    end

    log_info("Saved settings to " .. config_path() .. " (username=" .. tostring(cfg.username) .. ", auto_start=" .. tostring(cfg.auto_start) .. ")")

    local restart_note = "stopped"
    if os.getenv("LEGACYACHIEVEMENTS_NO_AUTOSTART") ~= "1" then
        stop_watcher_internal()
        launch_attempts = 0
        last_launch_attempt_ts = nil
        auto_monitor = cfg.auto_start ~= false
        if cfg.auto_start ~= false then
            local _, _, state = start_watcher_internal()
            restart_note = state or "spawned"
        end
    else
        restart_note = "skipped_test_env"
    end

    return encode_json(build_settings_payload({ saved = true, watcher_action = restart_note }))
end

function get_watcher_status()
    local payload = build_settings_payload()
    return encode_json({
        ok = true,
        version = PLUGIN_VERSION,
        watcher_running = payload.watcher_running,
        watcher_pid = payload.watcher_pid,
        configured = payload.configured,
        auto_start = payload.auto_start,
        supported_count = payload.supported_count,
        last_log_lines = payload.last_log_lines,
    })
end

function restart_watcher()
    if updater_is_applying() then
        return encode_json(build_settings_payload({ ok = false, watcher_action = "update_in_progress" }))
    end
    stop_watcher_internal()
    launch_attempts = 0
    last_launch_attempt_ts = nil
    auto_monitor = os.getenv("LEGACYACHIEVEMENTS_NO_AUTOSTART") ~= "1" 
    local ok, pid, state = start_watcher_internal()
    return encode_json(build_settings_payload({
        ok = ok,
        watcher_action = state,
        spawned_pid = pid,
    }))
end

function stop_watcher()
    auto_monitor = false
    if updater_is_applying() then
        local dir, sep = data_dir()
        local f = io.open(dir .. sep .. "updater.no_restart", "wb")
        if f then f:write("1"); f:close() end
    end
    local stopped, old_pid = stop_watcher_internal()
    return encode_json(build_settings_payload({
        ok = true,
        stopped = stopped,
        previous_pid = old_pid,
    }))
end

function sync_now()
    local ok, _, state = start_watcher_internal({ "--sync-library" })
    return encode_json(build_settings_payload({
        ok = ok,
        sync_triggered = ok,
        sync_state = state,
    }))
end

--- Diagnostics for the console: where files are looked for and whether they exist.
function legacy_diagnostics()
    local dir, sep = library_dir()
    local appids = collect_supported_appids()
    local pid = read_pid()
    local info = {
        ok = true,
        version = PLUGIN_VERSION,
        plugin_root = plugin_root(),
        data_dir = data_dir(),
        library_dir = dir,
        config_path = config_path(),
        config_exists = file_exists(config_path()),
        watcher_script = watcher_script_path(),
        watcher_script_exists = file_exists(watcher_script_path()),
        watcher_running = is_pid_running(pid),
        watcher_pid = pid,
        appids = appids,
        files = {},
    }
    for _, id in ipairs(appids) do
        local p = dir .. sep .. tostring(id) .. ".json"
        info.files[tostring(id)] = {
            library = p,
            library_exists = file_exists(p),
            bundled_exists = file_exists(plugin_root() .. "/data/" .. tostring(id) .. ".json"),
        }
    end
    return encode_json(info)
end

--- Small, local snapshot of the Steam UI state; contains no account or settings data.
function record_frontend_diag(arg)
    local ok, result = pcall(function()
        local incoming = arg
        if type(arg) == "table" and type(arg.payload) == "string" then
            incoming = arg.payload
        end
        if type(incoming) == "string" then
            if #incoming > 16384 then return { ok = false, error = "diagnostic payload too large" } end
            incoming = decode_json(incoming)
        end
        if type(incoming) ~= "table" then return { ok = false, error = "invalid diagnostic payload" } end
        local appid = tonumber(incoming.appid)
        if not appid or appid <= 0 then return { ok = false, error = "invalid appid" } end
        appid = math.floor(appid)

        local headings = {}
        if type(incoming.headingsFound) == "table" then
            for _, heading in ipairs(incoming.headingsFound) do
                if type(heading) == "string" and #headings < 20 then
                    headings[#headings + 1] = heading:sub(1, 100)
                end
            end
        end
        local function str(v, limit)
            if type(v) ~= "string" then return "" end
            return v:sub(1, limit)
        end
        local snapshot = {
            version = str(incoming.version, 40),
            appid = appid,
            supported = incoming.supported == true,
            eligibility = str(incoming.eligibility, 40),
            hasData = incoming.hasData == true,
            dataCount = tonumber(incoming.dataCount) or 0,
            nativeFound = incoming.nativeFound == true,
            nativeClass = str(incoming.nativeClass, 300),
            settingsBtnAttached = incoming.settingsBtnAttached == true,
            fallbackMounted = incoming.fallbackMounted == true,
            rightColumnFound = incoming.rightColumnFound == true,
            headingsFound = headings,
            docsCount = tonumber(incoming.docsCount) or 0,
            updatedAt = str(incoming.updatedAt, 40),
        }
        local dir, sep = data_dir()
        ensure_dir(dir)
        local written, err = write_file_atomic(dir .. sep .. "frontend_diag.json", encode_json(snapshot))
        if not written then return { ok = false, error = tostring(err) } end
        return { ok = true }
    end)
    if not ok then return encode_json({ ok = false, error = tostring(result) }) end
    return encode_json(result)
end

-- ---------------------------------------------------------------- lifecycle

local startup_update_launched = false

local function start_update_check(watcher_starting)
    if startup_update_launched then return end
    startup_update_launched = true
    local dir, sep = data_dir()
    ensure_dir(dir)
    local script = plugin_root():gsub("[/\\]+$", "") .. sep .. "watcher" .. sep .. "plugin_updater.py"
    if is_windows() then script = script:gsub("/", "\\") end

    local previous = read_file(dir .. sep .. "updater.session") or ""
    local counter = (tonumber(previous:match("%-(%d+)$")) or 0) + 1
    local session = tostring(os.time()) .. "-" .. tostring(math.floor((os.clock() * 1000000) % 1000000)) .. "-" .. tostring(counter)
    local managed = dir .. sep .. "updater.managed"

    local function put(path, value)
        local f = io.open(path, "wb")
        if not f then return false end
        local ok = f:write(value)
        f:close()
        return ok and true or false
    end

    pcall(os.remove, managed)
    if not file_exists(script) then
        log_warn("Startup updater not found: " .. script)
        return
    end
    if not put(dir .. sep .. "updater.session", session) or not put(managed, session) then
        pcall(os.remove, managed)
        log_warn("Could not initialize startup update check.")
        return
    end

    local args = { "--startup", "--session", session }
    if watcher_starting then args[#args + 1] = "--watcher-starting" end
    local ok = false
    if is_windows() then
        local helper = dir .. "\\launch-updater.vbs"
        if put(helper, utf16le(build_windows_vbs(script, args))) then
            ok = run_hidden('wscript.exe //B //Nologo "' .. helper .. '"')
        end
        if not ok and type(utils.exec) == "function" then
            ok = run_hidden(build_windows_launch_command(script, dir .. "\\updater.pid", args))
        end
    else
        local quoted = "'" .. script:gsub("'", "'\\''") .. "'"
        local arg_str = ""
        for _, a in ipairs(args) do
            arg_str = arg_str .. " '" .. a .. "'"
        end
        ok = run_hidden("nohup python3 -B " .. quoted .. arg_str .. " >/dev/null 2>&1 &")
    end
    if ok then
        log_info("Started background update check.")
    else
        pcall(os.remove, managed)
        log_warn("Could not start background update check; the watcher will try instead.")
    end
end

local function on_load()
    log_info("backend " .. PLUGIN_VERSION .. " loaded with Millennium " .. tostring(millennium.version and millennium.version() or "?"))
    log_info("plugin root: " .. plugin_root())
    log_info("data dir: " .. data_dir())
    local ok_init, init_err = pcall(initialize_config)
    if not ok_init then
        log_warn("Automatic configuration skipped: " .. tostring(init_err))
    end

    if os.getenv("LEGACYACHIEVEMENTS_NO_AUTOSTART") ~= "1" then
        local watcher_starting = false
        -- Mark this session before launching the watcher to prevent a duplicate update check.
        do
            local dir, sep = data_dir()
            ensure_dir(dir)
            local f = io.open(dir .. sep .. "updater.managed", "wb")
            if f then f:write("startup"); f:close() end
        end
        local ok_boot, boot_err = pcall(function()
            local cfg = load_config()
            if cfg.auto_start ~= false then
                auto_monitor = true
                local ok, pid, state = start_watcher_internal()
                log_info("auto-start watcher: ok=" .. tostring(ok) .. " state=" .. tostring(state) .. " pid=" .. tostring(pid))
                watcher_starting = ok and state == "spawned"
            else
                log_info("auto-start disabled in config.json")
            end
        end)
        if not ok_boot then
            log_warn("auto-start error (non-fatal): " .. tostring(boot_err))
        end
        local ok_update, update_err = pcall(start_update_check, watcher_starting)
        if not ok_update then
            log_warn("Startup update check skipped (non-fatal): " .. tostring(update_err))
        end
    end

    millennium.ready()
end

local function on_unload()
    auto_monitor = false
    startup_update_launched = false
    do
        local dir, sep = data_dir()
        pcall(os.remove, dir .. sep .. "updater.session")
        pcall(os.remove, dir .. sep .. "updater.managed")
    end
    stop_watcher_internal()
    log_info("backend unloaded cleanly")
end

return {
    on_load = on_load,
    on_unload = on_unload,
}
