-- LegacyAchievements Read-Only NPC Death Telemetry (OpenMW 0.48+ / 0.49+ / 0.50+)
-- Fires instantly on Vivec (False God) and Gaenor (Luck Be a Lady) deaths.
-- LA_BRIDGE_VERSION=0.8.1

local self = require('openmw.self')

local TRACKED_KILLS = {
    ["vivec_god"] = true,
    ["gaenor"] = true,
    ["gaenor_b"] = true,
}

return {
    eventHandlers = {
        Died = function()
            local id = string.lower(self.recordId or "")
            if TRACKED_KILLS[id] then
                print('[LA_EVENT] {"event":"kill","actor":"' .. id .. '"}')
            end
        end,
    },
}
