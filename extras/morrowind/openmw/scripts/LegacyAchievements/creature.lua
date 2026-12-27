-- LegacyAchievements Read-Only Creature Death Telemetry (OpenMW 0.48+ / 0.49+ / 0.50+)
-- Fires instantly on Cliff Racer deaths (Feathers in the Ash) and Karstaag (Frost Giant).
-- LA_BRIDGE_VERSION=0.8.1

local self = require('openmw.self')

local CLIFF_RACERS = {
    ["cliff racer"] = true,
    ["cliff racer_blighted"] = true,
    ["cliff racer_diseased"] = true,
}

local TRACKED_KILLS = {
    ["bm_frost_giant"] = true,
}

return {
    eventHandlers = {
        Died = function()
            local id = string.lower(self.recordId or "")
            if CLIFF_RACERS[id] then
                print('[LA_EVENT] {"event":"cliff_racer_kill"}')
            elseif TRACKED_KILLS[id] then
                print('[LA_EVENT] {"event":"kill","actor":"' .. id .. '"}')
            end
        end,
    },
}
