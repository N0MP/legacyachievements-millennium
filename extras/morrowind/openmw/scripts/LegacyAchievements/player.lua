-- LegacyAchievements Read-Only Live Telemetry Bridge (OpenMW 0.48+ / 0.49+ / 0.50+)
-- Emits structured [LA_EVENT] JSON lines to openmw.log for ALL 50 achievements
-- live mid-gameplay (level, skills, factions, quests, propylon inventory, cells,
-- Wizardfall, Blind Courier, Caravan Circuit; kills & globals in companion scripts).
-- Strictly read-only: never modifies save files, inventory, or gameplay.
-- LA_BRIDGE_VERSION=0.8.1

local self = require('openmw.self')
local types = require('openmw.types')
local core = require('openmw.core')

local SILT_PORTS = {
    ["ald'ruhn"] = true, ["balmora"] = true, ["gnisis"] = true,
    ["khuul"] = true, ["maar gan"] = true, ["molag mar"] = true,
    ["seyda neen"] = true, ["suran"] = true, ["vivec"] = true,
}

local TRACKED_ITEMS = {
    "index_andra", "index_beran", "index_falas", "index_falen",
    "index_hlor", "index_indo", "index_maran", "index_master",
    "index_roth", "index_telas", "index_valen",
}

local TRACKED_QUESTS = {
    "a2_2_6thhouse", "a2_3_corpruscure", "a2_6_incarnate",
    "b1_unifyurshilaku", "b2_ahemmusasafe", "b3_zainabbride", "b4_killwarlovers",
    "b5_redoranhort", "b6_hlaaluhort", "b7_telvannihort", "b8_meetvivec", "b8_all_hortator", "b8_all_nerevarine",
    "bm_lycanthropy", "bm_wildhunt", "c3_destroydagoth",
    "da_azura", "da_boethiah", "da_malacath", "da_mehrunes", "da_mephala",
    "da_molagbal", "da_sheogorath",
    "fg_killcronies", "hh_stronghold", "hr_stronghold", "ht_stronghold",
    "ic26_amanin", "il_grandmaster", "il_talostreason", "mg_spycatch",
    "mt_s_balancedarmor", "mt_s_deepbiting", "mt_s_denial", "mt_s_fleetness",
    "mt_s_fluidevasion", "mt_s_glibspeech", "mt_s_golden", "mt_s_green",
    "mt_s_hewing", "mt_s_hornyfist", "mt_s_impaling", "mt_s_leaping",
    "mt_s_martialcraft", "mt_s_nimblearmor", "mt_s_red", "mt_s_safekeeping",
    "mt_s_silver", "mt_s_smiting", "mt_s_stalking", "mt_s_stolidarmor",
    "mt_s_sublime", "mt_s_sureflight", "mt_s_swiftblade", "mt_s_transcendent",
    "mt_s_transfiguring", "mt_s_unseen",
    "mt_writbaladas", "mt_writbero", "mt_writtherana", "mt_writvarro",
    "tg_ss_churchpolice", "tg_ss_enamor", "tg_ss_generosity1", "tg_ss_generosity2",
    "tg_ss_greed", "tg_ss_plutocrats", "tg_ss_yngling",
    "tr_dbattack", "tr_sothasil", "tt_assarnibibi", "tt_sevengraces",
}

local SKILL_NAMES = {
    "acrobatics", "alchemy", "alteration", "armorer", "athletics", "axe",
    "block", "bluntweapon", "conjuration", "destruction", "enchant",
    "handtohand", "heavyarmor", "illusion", "lightarmor", "longblade",
    "marksman", "mediumarmor", "mercantile", "mysticism", "restoration",
    "security", "shortblade", "sneak", "spear", "speechcraft", "unarmored",
}

local lastCell = ""
local lastGameTime = 0
local icarianActive = false
local icarianAirborne = false
local blindCourierActive = false
local visitedPorts = {}
local snapshotAccum = 0.0
local lastFingerprint = ""

local function esc(s)
    s = tostring(s or "")
    s = string.gsub(s, '\\', '\\\\')
    s = string.gsub(s, '"', '\\"')
    s = string.gsub(s, '[\r\n]', ' ')
    return s
end

local function emit(payload)
    print("[LA_EVENT] " .. payload)
end

local function matchPort(cellName)
    local low = string.lower(cellName or "")
    for port, _ in pairs(SILT_PORTS) do
        if low == port or string.sub(low, 1, #port + 1) == port .. "," or string.sub(low, 1, #port + 1) == port .. " " then
            return port
        end
    end
    return nil
end

local function hasBootsEquipped()
    local ok, eq = pcall(types.Actor.getEquipment, self)
    if not ok or not eq then return false end
    local boots = eq[types.Actor.EQUIPMENT_SLOT.Boots]
    return boots ~= nil and string.lower(boots.recordId or "") == "boots of blinding speed[unique]"
end

local function hasIcarianEffect()
    local ok, spells = pcall(types.Actor.activeEffects, self)
    if not ok or not spells then return false end
    local ok2, jump = pcall(function() return spells:getEffect(core.magic.EFFECT_TYPE.Jump) end)
    return ok2 and jump ~= nil and (jump.magnitude or 0) >= 900
end

local function emitSnapshotIfChanged(cell)
    local level = 1
    pcall(function()
        level = math.floor(types.Actor.stats.level(self).current or 1)
    end)

    local maxSkill = 0
    pcall(function()
        local skills = types.NPC.stats.skills
        if skills then
            for _, sk in ipairs(SKILL_NAMES) do
                local getter = skills[sk]
                if getter then
                    local st = getter(self)
                    local val = math.floor((st and st.base) or 0)
                    if val > maxSkill then maxSkill = val end
                end
            end
        end
    end)

    local facParts = {}
    pcall(function()
        if types.NPC.getFactions then
            local facs = types.NPC.getFactions(self)
            if facs then
                for _, fid in ipairs(facs) do
                    local low = string.lower(tostring(fid))
                    local rank = 0
                    if types.NPC.getFactionRank then
                        rank = tonumber(types.NPC.getFactionRank(self, fid)) or 0
                    end
                    local expelled = false
                    if types.NPC.isExpelled then
                        expelled = types.NPC.isExpelled(self, fid) and true or false
                    end
                    table.insert(facParts, string.format('"%s":{"rank":%d,"expelled":%s}', esc(low), rank, expelled and "true" or "false"))
                end
            end
        end
    end)

    local questParts = {}
    pcall(function()
        if types.Player and types.Player.quests then
            local qmap = types.Player.quests(self)
            if qmap then
                for _, qid in ipairs(TRACKED_QUESTS) do
                    local q = qmap[qid]
                    if q and q.stage and q.stage > 0 then
                        table.insert(questParts, string.format('"%s":%d', esc(qid), math.floor(q.stage)))
                    end
                end
            end
        end
    end)

    local invParts = {}
    pcall(function()
        local inv = types.Actor.inventory(self)
        if inv then
            for _, iid in ipairs(TRACKED_ITEMS) do
                local cnt = inv:countOf(iid)
                if cnt and cnt > 0 then
                    table.insert(invParts, string.format('"%s":%d', esc(iid), math.floor(cnt)))
                end
            end
        end
    end)

    local cellName = (cell and cell.name) or ""
    local isExt = (cell and cell.isExterior) and true or false
    local gx = (isExt and cell.gridX) or 0
    local gy = (isExt and cell.gridY) or 0

    local facJson = "{" .. table.concat(facParts, ",") .. "}"
    local questJson = "{" .. table.concat(questParts, ",") .. "}"
    local invJson = "{" .. table.concat(invParts, ",") .. "}"
    local fp = string.format("%d|%d|%s|%s|%d,%d|%s|%s|%s", level, maxSkill, cellName, tostring(isExt), gx, gy, facJson, questJson, invJson)
    if fp == lastFingerprint then
        return
    end
    lastFingerprint = fp

    local payload = string.format(
        '{"event":"snapshot","player_level":%d,"max_skill":%d,"current_cell":"%s","is_exterior":%s,"grid_x":%d,"grid_y":%d,"factions":%s,"quests":%s,"inventory":%s}',
        level, maxSkill, esc(string.lower(cellName)), isExt and "true" or "false", gx, gy, facJson, questJson, invJson
    )
    emit(payload)
end

local function onUpdate(dt)
    local cell = self.cell
    local cellName = cell and cell.name or ""
    local lowCell = string.lower(cellName)
    local gameTime = core.getGameTime() / 3600.0
    local hp = 1.0
    pcall(function()
        hp = types.Actor.stats.dynamic.health(self).current
    end)

    -- 1. Wizardfall detection
    if hasIcarianEffect() then
        icarianActive = true
    end
    if icarianActive then
        local onGround = true
        pcall(function() onGround = types.Actor.isOnGround(self) end)
        if not onGround then
            icarianAirborne = true
        elseif icarianAirborne then
            icarianActive = false
            icarianAirborne = false
            if hp > 0 then
                emit('{"event":"wizardfall"}')
            end
        end
    end

    -- 2. Cell transition checks (Blind Courier + Caravan Circuit)
    if lowCell ~= "" and lowCell ~= lastCell then
        local dtHours = gameTime - lastGameTime
        if hasBootsEquipped() then
            if string.sub(lowCell, 1, 7) == "caldera" then
                blindCourierActive = true
            elseif blindCourierActive then
                if dtHours > 3.0 or dtHours < 0 then
                    blindCourierActive = false
                elseif string.sub(lowCell, 1, 8) == "ald'ruhn" then
                    emit('{"event":"blind_courier"}')
                    blindCourierActive = false
                end
            end
        else
            blindCourierActive = false
        end

        local prevPort = matchPort(lastCell)
        local curPort = matchPort(lowCell)
        if prevPort and curPort and prevPort ~= curPort and dtHours >= 1.0 and dtHours <= 14.0 then
            if not visitedPorts[prevPort] then
                visitedPorts[prevPort] = true
                emit('{"event":"silt_strider_port","port":"' .. esc(prevPort) .. '"}')
            end
        end

        lastCell = lowCell
        lastGameTime = gameTime
        emitSnapshotIfChanged(cell)
    end

    -- 3. Live snapshot polling for all 46 milestone achievements (every 0.5s)
    snapshotAccum = snapshotAccum + (dt or 0.0)
    if snapshotAccum >= 0.5 then
        snapshotAccum = 0.0
        emitSnapshotIfChanged(cell)
    end
end

return {
    engineHandlers = {
        onUpdate = onUpdate,
    },
}
