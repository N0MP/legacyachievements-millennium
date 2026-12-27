-- LegacyAchievements Read-Only Live Telemetry Bridge (MWSE 2.1+)
-- Auto-deployed by LegacyAchievements v0.8.1+.
-- Writes structured JSON lines to %LOCALAPPDATA%\LegacyAchievements\morrowind_events.jsonl
-- for instant mid-gameplay triggers on ALL 50 Morrowind achievements.
-- Strictly read-only: never modifies save files, inventory, or gameplay.
-- LA_BRIDGE_VERSION=0.8.1

local EVENTS_DIR = (os.getenv("LOCALAPPDATA") or ".") .. "\\LegacyAchievements"
local EVENTS_FILE = EVENTS_DIR .. "\\morrowind_events.jsonl"

local CLIFF_RACERS = {
    ["cliff racer"] = true,
    ["cliff racer_blighted"] = true,
    ["cliff racer_diseased"] = true,
}

local TRACKED_NAMED_KILLS = {
    ["vivec_god"] = true,
    ["bm_frost_giant"] = true,
    ["gaenor"] = true,
    ["gaenor_b"] = true,
}

local SILT_PORTS = {
    ["ald'ruhn"] = true, ["balmora"] = true, ["gnisis"] = true,
    ["khuul"] = true, ["maar gan"] = true, ["molag mar"] = true,
    ["seyda neen"] = true, ["suran"] = true, ["vivec"] = true,
}

local TRACKED_GLOBALS = { "pcvampire", "pcwerewolf", "stronghold", "vampclan" }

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

local icarianActive = false
local icarianAirborne = false
local blindCourierActive = false
local lastPort = nil
local lastHour = 0
local lastFingerprint = ""
local lastSnapTime = 0

local function esc(s)
    s = tostring(s or "")
    s = string.gsub(s, '\\', '\\\\')
    s = string.gsub(s, '"', '\\"')
    s = string.gsub(s, '[\r\n]', ' ')
    return s
end

local function emit(jsonLine)
    pcall(function()
        if lfs and lfs.mkdir then lfs.mkdir(EVENTS_DIR) end
    end)
    local f = io.open(EVENTS_FILE, "a")
    if f then
        f:write(jsonLine .. "\n")
        f:close()
    end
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

local function emitSnapshotIfChanged()
    local mp = tes3.mobilePlayer
    local p = tes3.player
    if not mp or not p or not p.object then return end

    local level = math.floor(p.object.level or 1)
    local maxSkill = 0
    if mp.skills then
        for _, sk in ipairs(mp.skills) do
            local v = math.floor(sk.base or 0)
            if v > maxSkill then maxSkill = v end
        end
    end

    local facParts = {}
    if tes3.dataHandler and tes3.dataHandler.nonDynamicData and tes3.dataHandler.nonDynamicData.factions then
        for _, fac in ipairs(tes3.dataHandler.nonDynamicData.factions) do
            if fac.playerJoined then
                local fid = string.lower(fac.id or "")
                table.insert(facParts, string.format('"%s":{"rank":%d,"expelled":%s}', esc(fid), fac.playerRank or 0, fac.playerExpelled and "true" or "false"))
            end
        end
    end

    local globParts = {}
    for _, gname in ipairs(TRACKED_GLOBALS) do
        local v = tes3.getGlobal(gname)
        if v and v ~= 0 then
            table.insert(globParts, string.format('"%s":%g', gname, v))
        end
    end

    local questParts = {}
    for _, qid in ipairs(TRACKED_QUESTS) do
        local st = tes3.getJournalIndex({ id = qid })
        if st and st > 0 then
            table.insert(questParts, string.format('"%s":%d', esc(qid), math.floor(st)))
        end
    end

    local invParts = {}
    for _, iid in ipairs(TRACKED_ITEMS) do
        local cnt = tes3.getItemCount({ reference = p, item = iid })
        if cnt and cnt > 0 then
            table.insert(invParts, string.format('"%s":%d', esc(iid), math.floor(cnt)))
        end
    end

    local killParts = {}
    for aid, _ in pairs(TRACKED_NAMED_KILLS) do
        local kc = tes3.getKillCount({ actor = aid })
        if kc and kc > 0 then
            table.insert(killParts, string.format('"%s":%d', esc(aid), math.floor(kc)))
        end
    end

    local cell = p.cell
    local cellName = (cell and (cell.name or cell.id)) or ""
    local isExt = (cell and not cell.isInterior) and true or false
    local gx = (isExt and cell.gridX) or 0
    local gy = (isExt and cell.gridY) or 0

    local facJson = "{" .. table.concat(facParts, ",") .. "}"
    local globJson = "{" .. table.concat(globParts, ",") .. "}"
    local questJson = "{" .. table.concat(questParts, ",") .. "}"
    local invJson = "{" .. table.concat(invParts, ",") .. "}"
    local killJson = "{" .. table.concat(killParts, ",") .. "}"

    local fp = string.format("%d|%d|%s|%s|%d,%d|%s|%s|%s|%s|%s", level, maxSkill, cellName, tostring(isExt), gx, gy, facJson, globJson, questJson, invJson, killJson)
    if fp == lastFingerprint then return end
    lastFingerprint = fp

    emit(string.format(
        '{"event":"snapshot","character":"%s","player_level":%d,"max_skill":%d,"current_cell":"%s","is_exterior":%s,"grid_x":%d,"grid_y":%d,"factions":%s,"globals":%s,"quests":%s,"inventory":%s,"kills":%s}',
        esc(p.object.name or "default"), level, maxSkill, esc(string.lower(cellName)),
        isExt and "true" or "false", gx, gy, facJson, globJson, questJson, invJson, killJson
    ))
end

local function onDeath(e)
    if not e.reference or not e.reference.baseObject then return end
    local id = string.lower(e.reference.baseObject.id or "")
    if CLIFF_RACERS[id] then
        emit(string.format('{"event":"cliff_racer_kill","ts":%d}', os.time()))
    elseif TRACKED_NAMED_KILLS[id] then
        emit(string.format('{"event":"kill","actor":"%s"}', esc(id)))
    end
end

local function onSimulate()
    local mp = tes3.mobilePlayer
    if not mp then return end
    local jump = tes3.getEffectMagnitude({ reference = tes3.player, effect = tes3.effect.jump })
    if jump and jump >= 900 then
        icarianActive = true
    end
    if icarianActive then
        if mp.isFalling or mp.isJumping then
            icarianAirborne = true
        elseif icarianAirborne then
            icarianActive = false
            icarianAirborne = false
            if mp.health.current > 0 then
                emit('{"event":"wizardfall"}')
            end
        end
    end

    local now = os.clock()
    if now - lastSnapTime >= 1.0 then
        lastSnapTime = now
        emitSnapshotIfChanged()
    end
end

local function onCellChanged(e)
    if not e.cell then return end
    local low = string.lower(e.cell.id or e.cell.name or "")
    local curHour = (tes3.worldController.daysPassed.value * 24) + tes3.worldController.hour.value
    local dt = curHour - lastHour

    local boots = tes3.getEquippedItem({ actor = tes3.player, objectType = tes3.objectType.armor, slot = tes3.armorSlot.boots })
    local wearingBlindBoots = boots and string.lower(boots.object.id) == "boots of blinding speed[unique]"
    if wearingBlindBoots then
        if string.sub(low, 1, 7) == "caldera" then
            blindCourierActive = true
        elseif blindCourierActive then
            if dt > 3.0 or dt < 0 then
                blindCourierActive = false
            elseif string.sub(low, 1, 8) == "ald'ruhn" then
                emit('{"event":"blind_courier"}')
                blindCourierActive = false
            end
        end
    else
        blindCourierActive = false
    end

    local port = matchPort(low)
    if lastPort and port and lastPort ~= port and dt >= 1.0 and dt <= 14.0 then
        emit(string.format('{"event":"silt_strider_port","port":"%s"}', esc(lastPort)))
    end
    if port then lastPort = port end
    lastHour = curHour
    emitSnapshotIfChanged()
end

event.register("initialized", function()
    event.register("death", onDeath)
    event.register("simulate", onSimulate)
    event.register("cellChanged", onCellChanged)
    event.register("journal", emitSnapshotIfChanged)
    event.register("levelUp", emitSnapshotIfChanged)
    event.register("skillRaised", emitSnapshotIfChanged)
    event.register("loaded", function()
        lastFingerprint = ""
        emitSnapshotIfChanged()
    end)
end)
