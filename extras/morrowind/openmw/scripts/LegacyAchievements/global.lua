-- LegacyAchievements Read-Only Global Variable Telemetry (OpenMW 0.49+ / 0.50+)
-- Emits [LA_EVENT] globals updates for vampirism, lycanthropy, and stronghold completion.
-- Wrapped in pcall so older OpenMW 0.48 builds never error.
-- LA_BRIDGE_VERSION=0.8.1

local world = require('openmw.world')

local TRACKED_GLOBALS = { "pcvampire", "pcwerewolf", "stronghold", "vampclan" }
local accum = 0.0
local lastFp = ""

local function onUpdate(dt)
    accum = accum + (dt or 0.0)
    if accum < 1.0 then return end
    accum = 0.0

    pcall(function()
        if not world.mwscript or not world.mwscript.getGlobalVariables then return end
        local player = world.players and world.players[1]
        if not player then return end
        local gvars = world.mwscript.getGlobalVariables(player)
        if not gvars then return end
        local parts = {}
        for _, g in ipairs(TRACKED_GLOBALS) do
            local v = tonumber(gvars[g]) or 0
            if v ~= 0 then
                table.insert(parts, string.format('"%s":%g', g, v))
            end
        end
        local body = "{" .. table.concat(parts, ",") .. "}"
        if body ~= lastFp and #parts > 0 then
            lastFp = body
            print('[LA_EVENT] {"event":"globals","globals":' .. body .. '}')
        end
    end)
end

return {
    engineHandlers = {
        onUpdate = onUpdate,
    },
}
