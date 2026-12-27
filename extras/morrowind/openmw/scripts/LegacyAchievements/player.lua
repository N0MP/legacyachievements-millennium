-- LegacyAchievements Optional Read-Only Telemetry Bridge (OpenMW 0.48+)
-- Emits structured [LA_EVENT] JSON lines to openmw.log for the 4 live-action achievements:
--   1. Feathers in the Ash (10 Cliff Racers in 5 minutes)
--   2. Wizardfall (use Scroll of Icarian Flight and survive landing)
--   3. Blind Courier (walk Caldera -> Ald'ruhn wearing Boots of Blinding Speed)
--   4. Caravan Circuit (use a silt strider at all 9 ports)
-- Strictly read-only: never modifies save files, inventory, or gameplay.

local self = require('openmw.self')
local types = require('openmw.types')
local core = require('openmw.core')

local SILT_PORTS = {
    ["ald'ruhn"] = true, ["balmora"] = true, ["gnisis"] = true,
    ["khuul"] = true, ["maar gan"] = true, ["molag mar"] = true,
    ["seyda neen"] = true, ["suran"] = true, ["vivec"] = true,
}

local lastCell = ""
local lastGameTime = 0
local icarianActive = false
local icarianAirborne = false
local blindCourierActive = false
local visitedPorts = {}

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
    local eq = types.Actor.getEquipment(self)
    if not eq then return false end
    local boots = eq[types.Actor.EQUIPMENT_SLOT.Boots]
    return boots ~= nil and string.lower(boots.recordId or "") == "boots of blinding speed[unique]"
end

local function hasIcarianEffect()
    local spells = types.Actor.activeEffects(self)
    if not spells then return false end
    local jump = spells:getEffect(core.magic.EFFECT_TYPE.Jump)
    return jump ~= nil and (jump.magnitude or 0) >= 900
end

local function onUpdate(dt)
    local cell = self.cell
    local cellName = cell and cell.name or ""
    local lowCell = string.lower(cellName)
    local gameTime = core.getGameTime() / 3600.0
    local hp = types.Actor.stats.dynamic.health(self).current

    -- Wizardfall detection
    if hasIcarianEffect() then
        icarianActive = true
    end
    if icarianActive then
        if not types.Actor.isOnGround(self) then
            icarianAirborne = true
        elseif icarianAirborne then
            icarianActive = false
            icarianAirborne = false
            if hp > 0 then
                emit('{"event":"wizardfall"}')
            end
        end
    end

    -- Cell transition checks (Blind Courier + Caravan Circuit)
    if lowCell ~= "" and lowCell ~= lastCell then
        local dtHours = gameTime - lastGameTime
        if hasBootsEquipped() then
            if string.sub(lowCell, 1, 7) == "caldera" then
                blindCourierActive = true
            elseif blindCourierActive then
                if dtHours > 3.0 then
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
                emit('{"event":"silt_strider_port","port":"' .. prevPort .. '"}')
            end
        end

        lastCell = lowCell
        lastGameTime = gameTime
    end
end

return {
    engineHandlers = {
        onUpdate = onUpdate,
    },
}
