-- LegacyAchievements Optional Read-Only Telemetry Bridge (MWSE 2.1+)
-- Writes structured JSON lines to %LOCALAPPDATA%\LegacyAchievements\morrowind_events.jsonl
-- for instant mid-gameplay triggers on the 4 live-action achievements.
-- Strictly read-only: never modifies save files, inventory, or gameplay.

local EVENTS_DIR = (os.getenv("LOCALAPPDATA") or ".") .. "\\LegacyAchievements"
local EVENTS_FILE = EVENTS_DIR .. "\\morrowind_events.jsonl"

local CLIFF_RACERS = {
    ["cliff racer"] = true,
    ["cliff racer_blighted"] = true,
    ["cliff racer_diseased"] = true,
}

local SILT_PORTS = {
    ["ald'ruhn"] = true, ["balmora"] = true, ["gnisis"] = true,
    ["khuul"] = true, ["maar gan"] = true, ["molag mar"] = true,
    ["seyda neen"] = true, ["suran"] = true, ["vivec"] = true,
}

local icarianActive = false
local icarianAirborne = false
local blindCourierActive = false
local lastPort = nil
local lastHour = 0

local function emit(jsonLine)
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

local function onDeath(e)
    if not e.reference or not e.reference.baseObject then return end
    local id = string.lower(e.reference.baseObject.id or "")
    if CLIFF_RACERS[id] then
        emit(string.format('{"event":"cliff_racer_kill","ts":%d}', os.time()))
    end
end

local function onEquipOrSimulate()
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
end

local function onCellChanged(e)
    if not e.cell then return end
    local low = string.lower(e.cell.id or "")
    local curHour = (tes3.worldController.daysPassed.value * 24) + tes3.worldController.hour.value
    local dt = curHour - lastHour

    local boots = tes3.getEquippedItem({ actor = tes3.player, objectType = tes3.objectType.armor, slot = tes3.armorSlot.boots })
    local wearingBlindBoots = boots and string.lower(boots.object.id) == "boots of blinding speed[unique]"
    if wearingBlindBoots then
        if string.sub(low, 1, 7) == "caldera" then
            blindCourierActive = true
        elseif blindCourierActive then
            if dt > 3.0 then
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
        emit(string.format('{"event":"silt_strider_port","port":"%s"}', lastPort))
    end
    if port then lastPort = port end
    lastHour = curHour
end

event.register("initialized", function()
    event.register("death", onDeath)
    event.register("simulate", onEquipOrSimulate)
    event.register("cellChanged", onCellChanged)
end)
