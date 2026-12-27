-- LegacyAchievements live bridge for Bionic Commando (21670).
-- Installed as compiled/win32/data/lib/... .luc; original bytecode is preserved.
local original_path = "__ORIGINAL_PATH__"
local event_path = "__EVENT_PATH__"
local module_kind = "__MODULE_KIND__"

local function pack(...)
  return { n = select("#", ...), ... }
end
local original_result = pack(dofile(original_path))

local G = _G
local state = rawget(G, "__LegacyAchievements21670")
if type(state) ~= "table" then
  state = { seen = {}, hooks = setmetatable({}, { __mode = "k" }) }
  rawset(G, "__LegacyAchievements21670", state)
end

local challenge_achievements = {
  ["blood_trial"] = "blood-trial",
  ["close_up"] = "close-up",
  ["leap_up"] = "leap-up",
  ["kaboom"] = "kaboom",
  ["train_wreck"] = "train-wreck",
  ["swinger"] = "swinger",
  ["man_locked_up"] = "man-locked-up",
  ["stroke_of_luck"] = "stroke-of-luck",
  ["kick_in_the_back"] = "kick-in-the-back",
  ["receiving_end"] = "receiving-end",
  ["jabber_man"] = "jabber-man",
  ["incoming"] = "incoming",
  ["slayer"] = "slayer",
  ["torn_into_pieces"] = "torn-into-pieces",
  ["fair_fight"] = "fair-fight",
  ["cracker"] = "cracker",
  ["whoo_paah"] = "whoo-paah",
  ["down_to_earth"] = "down-to-earth",
  ["rocket_man"] = "rocket-man",
  ["two_hit_wonder"] = "two-hit-wonder",
  ["explosive_delivery"] = "explosive-delivery",
  ["the_pinball_effect"] = "the-pinball-effect",
  ["worthy_foe"] = "worthy-foe",
  ["spence_is_in_the_air"] = "spence-is-in-the-air",
  ["the_river"] = "the-river",
  ["let_the_dog_out"] = "let-the-dog-out",
  ["barrage"] = "barrage",
  ["air_to_surface"] = "air-to-surface",
  ["drive_by"] = "drive-by",
  ["pull"] = "pull",
  ["come_out_and_play"] = "come-out-and-play",
  ["crowd_control"] = "crowd-control",
  ["shoot_em_up"] = "shoot-em-up",
  ["boss_buraq"] = "out-of-the-bush",
  ["boss_mohole"] = "can-you-dig-it",
  ["the_pitcher"] = "the-pitcher",
  ["feel_the_beat_yall"] = "feel-the-beat-yall",
  ["shellshock"] = "shellshock",
  ["headshot_bonanza"] = "headshot-bonanza",
  ["poly_cruncher"] = "poly-cruncher",
  ["nemesis"] = "nemesis",
  ["biomech_sweeper"] = "biomech-sweeper",
  ["whip_em_good"] = "whip-em-good",
  ["total_collectables"] = "the-collector",
}

local function quote(s)
  s = tostring(s)
  s = string.gsub(s, '[%z\1-\31\\"]', function(c)
    if c == '"' then return '\\"' end
    if c == '\\' then return '\\\\' end
    return string.format("\\u%04x", string.byte(c))
  end)
  return '"' .. s .. '"'
end

local function resolve_path()
  if event_path ~= "__EVENT_" .. "PATH__" then return event_path end
  if os and os.getenv then
    local base = os.getenv("LOCALAPPDATA")
    if base and base ~= "" then
      return base .. "\\LegacyAchievements\\bionic_21670_events.jsonl"
    end
  end
  return nil
end

local function allowed()
  if Network and Network.multiplayer and Network:multiplayer() then return false end
  local z = Global and Global.zone_data
  if z and z.jumped_to_level and z.unlocked_level_jump then return false end
  return true
end

local function emit(slug, source)
  if not slug or state.seen[slug] then return end
  if not io or not io.open then return end
  local path = resolve_path()
  if not path then return end
  local f = io.open(path, "ab")
  if not f then return end
  local line = '{"v":1,"game":21670,"type":"achievement","key":' .. quote(slug)
    .. ',"source":' .. quote(source) .. "}\n"
  local ok = f:write(line)
  f:close()
  if ok then state.seen[slug] = true end
end

local function safe(fn)
  if pcall then
    pcall(fn)
  else
    fn()
  end
end

local function hook(cls, method, before, after)
  if type(cls) ~= "table" or type(cls[method]) ~= "function" then return end
  local hooks = state.hooks[cls]
  if not hooks then
    hooks = {}
    state.hooks[cls] = hooks
  end
  if hooks[method] and cls[method] == hooks[method] then return end
  local original = cls[method]
  local wrapper = function(self, ...)
    local context = {}
    local args = pack(...)
    safe(function() if before then before(self, context, unpack(args, 1, args.n)) end end)
    local result = pack(original(self, unpack(args, 1, args.n)))
    safe(function() after(self, context) end)
    return unpack(result, 1, result.n)
  end
  cls[method] = wrapper
  hooks[method] = wrapper
end

safe(function()
  if module_kind == "challenge" then
    local cls = ChallengeManager and ChallengeManager.Challenge
    hook(cls, "check_done",
      function(self, ctx, silent)
        ctx.before = self._done == true
        ctx.silent = silent and true or false
      end,
      function(self, ctx)
        if ctx.before or self._done ~= true or ctx.silent or not allowed() then return end
        emit(challenge_achievements[self._id], "ChallengeManager.Challenge:check_done")
        local cm = self._challenge_manager or (managers and managers.challenge)
        if type(cm) == "table" and type(cm._challenge_list) == "table" and #cm._challenge_list > 0 then
          local all = true
          for _, c in ipairs(cm._challenge_list) do
            if c._id ~= "total_collectables" and c._id ~= "current_area_collectables" and c._done ~= true then
              all = false
              break
            end
          end
          if all then emit("bionically-challenged", "ChallengeManager:all_done") end
        end
      end)
  elseif module_kind == "objectives" then
    hook(ObjectivesManager, "complete_objective",
      function(self, ctx, id)
        ctx.id = id
        ctx.before = self._completed_objectives and self._completed_objectives[id] and true or false
      end,
      function(self, ctx)
        if ctx.id == "mission_groeder" and not ctx.before
          and self._completed_objectives and self._completed_objectives[ctx.id]
          and allowed() then
          emit("choke-on-that", "ObjectivesManager:complete_objective")
        end
      end)
  elseif module_kind == "ending" then
    hook(Terracotta, "clbk_cutscene_3_exit",
      function(self, ctx)
        ctx.allowed = allowed()
        ctx.difficulty = Global and Global.difficulty
      end,
      function(self, ctx)
        if not ctx.allowed then return end
        emit("end-game", "Terracotta:clbk_cutscene_3_exit")
        if ctx.difficulty == "hard" or ctx.difficulty == "commando" then
          emit("i-got-hard", "Terracotta:clbk_cutscene_3_exit")
        end
        if ctx.difficulty == "commando" then
          emit("i-went-commando", "Terracotta:clbk_cutscene_3_exit")
        end
      end)
  elseif module_kind == "zones" then
    hook(ZonesManager, "pick_up_collectable", nil,
      function(self, ctx)
        if self:get_total_collectables_taken() == 150 and allowed() then
          emit("the-collector", "ZonesManager:pick_up_collectable")
        end
      end)
  end
end)

return unpack(original_result, 1, original_result.n)
