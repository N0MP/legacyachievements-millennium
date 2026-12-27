-- LegacyAchievements bridge for Far Cry (CryEngine 1, Lua 4).
-- Read-only observer: does not modify save or load serialization.
if (not LA) then LA = { hooks = {}, sent = {}, errors = {} }; end

LA_LEVELS = {"training","carrier","fort","pier","research","treehouse","bunker","steam","regulator","control","rebellion","archive","cooler","boat","catacombs","river","swamp","factory","dam","volcano"};
LA_INDEX = {};
for i = 1, getn(LA_LEVELS) do LA_INDEX[LA_LEVELS[i]] = i; end
LA_MISSION = { training="reenlisted", pier="offline-interaction", steam="mean-steam-machine", rebellion="differing-opinions", swamp="operation-we-want-peace" };

function LA_Log(text)
	System:LogAlways("[LA] "..text);
end

function LA_Error(msg)
	local s = tostring(msg);
	if (not LA.errors[s]) then
		LA.errors[s] = 1;
		System:LogAlways("[LA] error "..s);
	end
end

function LA_Safe(fn)
	call(fn, {}, "x", LA_Error);
end

function LA_Unlock(slug)
	if (not LA.sent[slug]) then
		LA.sent[slug] = 1;
		LA_Log("unlock "..slug);
	end
end

function LA_Same(a, b)
	if (not a or not b) then return nil; end
	if (a == b) then return 1; end
	if (type(a) == "table" and type(b) == "table" and a.id ~= nil and b.id ~= nil and a.id == b.id) then return 1; end
	return nil;
end

function LA_Name(e)
	if (type(e) == "table" and e.GetName) then return strlower(tostring(e:GetName())); end
	return "";
end

function LA_Class(e)
	if (type(e) == "table") then return strlower(tostring(e.classname or "")); end
	return "";
end

function LA_Has(s, part)
	if (strfind(s, part, 1, 1)) then return 1; end
	return nil;
end

function LA_Level()
	local l = getglobal("g_LevelName");
	if (not l) then return ""; end
	return strlower(tostring(l));
end

function LA_Active()
	if (not LA.active or LA.completed) then return nil; end
	if (Game:IsMultiplayer()) then return nil; end
	return 1;
end

function LA_Enemy(e)
	if (type(e) ~= "table" or not e.ai or not e.cnt or LA_Same(e, _localplayer)) then return nil; end
	local c = LA_Class(e);
	local n = LA_Name(e);
	if (c == "npc" or c == "pig" or c == "shark" or n == "valerie" or n == "jack" or n == "jack carver") then return nil; end
	if (e.Properties and e.Properties.special == 1 and (LA_Has(n, "val") or LA_Has(n, "doyle"))) then return nil; end
	return 1;
end

function LA_VehicleKind(v)
	if (type(v) ~= "table") then return nil; end
	local c = LA_Class(v);
	if (v.bParaglider or LA_Has(c, "paraglider") or LA_Has(c, "glider") or LA_Has(c, "heli") or LA_Has(c, "chopper")) then return "aerial"; end
	if (v.IsBoat or LA_Has(c, "boat") or LA_Has(c, "zodiac")) then return "maritime"; end
	if (v.IsCar or v.IsVehicle or c == "buggy" or c == "humvee" or c == "bigtrack" or c == "forklift") then return "land"; end
	return nil;
end

function LA_Distance(a, b)
	local p = a:GetPos();
	local x, y, z = p.x, p.y, p.z;
	local q = b:GetPos();
	local dx, dy, dz = x - q.x, y - q.y, z - q.z;
	return sqrt(dx*dx + dy*dy + dz*dz);
end

function LA_Difficulty()
	local d = tonumber(getglobal("game_DifficultyLevel"));
	if (d) then
		if (d < 3) then LA.lowDifficulty = 1; end
	end
	return d;
end

function LA_Start()
	local l = LA_Level();
	local old = LA;
	local keep = nil;
	if (old.level == l and not old.completed and old.active ~= nil) then keep = 1; end
	-- Preserve challenge failures when the same level is reloaded after a death.
	if (old.level == l and not old.completed and old.failed) then keep = 1; end
	if (l ~= old.level and l == "training") then LA.lowDifficulty = nil; end
	if (not keep) then
		LA.died = nil;
		LA.valDied = nil;
		LA.equipped = nil;
		LA.alerted = nil;
		LA.hack = nil;
		LA.hackDone = nil;
		LA.failed = nil;
	end
	LA.level = l;
	LA.completed = nil;
	LA.active = nil;
	if (LA_INDEX[l] and not Game:IsMultiplayer()) then LA.active = 1; end
	LA.dead = {};
	LA.fallPeak = nil;
	LA.fallLast = nil;
	LA.nextScan = nil;
	LA.kriegerDead = nil;
	LA.doyleDead = nil;
	LA.hit = nil;
	LA_Difficulty();
	if (LA.active) then LA_Log("level "..l); end
end

function LA_CheckWeapon(w)
	if (not LA_Active() or LA.level ~= "dam") then return; end
	local p = _localplayer;
	if (not p or not p.cnt) then return; end
	if (not w) then w = p.cnt.weapon; end
	if (type(w) ~= "table") then return; end
	if (p.current_mounted_weapon) then return; end
	local n = strlower(tostring(w.name or w.classname or ""));
	if (n == "" or n == "hands" or n == "binoculars" or n == "flashlight") then return; end
	if (LA_Has(n, "mounted") or LA_Has(n, "vehicle")) then return; end
	if (p.theVehicle and (p.theVehicle.driverT or p.theVehicle.IsVehicle)) then
		-- Vehicle weapons are mounted; personal weapons carried in a vehicle still count.
		if (w.IsVehicle or w.theUser) then return; end
	end
	LA.equipped = 1;
	LA.failed = 1;
end

function LA_FortDone()
	if (LA.level == "fort" and LA.hack and not LA.hackDone) then
		LA.hackDone = 1;
		if (not LA.hackDied) then LA_Unlock("specops-training"); end
	end
end

function LA_FortStart()
	if (LA.level == "fort" and not LA.hack and not LA.hackDone) then
		LA.hack = 1;
		LA.hackDied = nil;
	end
end

function LA_Final()
	if (not LA_Active() or LA.level ~= "volcano") then return; end
	local d = LA_Difficulty();
	LA_Log("level_complete volcano");
	LA_Unlock("unleashed-fury");
	if (d and d >= 3) then LA_Unlock("carver-style"); end
	LA.completed = 1;
end

function LA_Death(e)
	if (not LA_Active() or type(e) ~= "table") then return; end
	local key = e.id or e;
	if (LA.dead[key]) then return; end
	LA.dead[key] = 1;
	local n = LA_Name(e);
	local p = _localplayer;
	local hit = nil;
	if (LA.hit and LA_Same(LA.hit.target, e)) then hit = LA.hit; end

	if (LA_Same(e, p)) then
		LA.died = 1;
		LA.failed = 1;
		if (LA.level == "fort" and LA.hack and not LA.hackDone) then LA.hackDied = 1; end
		LA.fallPeak = nil;
		return;
	end

	if (LA.level == "swamp" and n == "valerie") then
		LA.valDied = 1;
		LA.failed = 1;
	end
	if (LA.level == "volcano" and n == "krieger") then
		LA.kriegerDead = 1;
		LA_Unlock("contained-evolution");
	end

	if (hit and p) then
		local shooter = hit.shooter;
		local byPlayer = LA_Same(shooter, p);
		local w = hit.weapon;
		local wn = "";
		if (type(w) == "table") then wn = strlower(tostring(w.name or "")); end
		local head = nil;
		if (type(hit.target_material) == "table" and hit.target_material.type == "head") then head = 1; end
		if (LA.head) then head = 1; end

		if (byPlayer) then
			if (LA.level == "volcano" and n == "doyle") then
				if (hit.melee or wn == "machete") then LA_Unlock("call-drops"); end
			end
			if (n == "crowe" and head) then LA_Unlock("of-ravens-and-crowes"); end
			if (LA_Enemy(e)) then
				if (head and LA_Distance(p, e) >= 500) then LA_Unlock("long-distance-correspondence"); end
				if (type(w) == "table" and w.IsVehicle == 1) then
					if (w.driverT and LA_Same(w.driverT.entity, p)) then
						LA_Log("roadkill");
					end
				end
				local v = p.theVehicle;
				if (not v and p.current_mounted_weapon) then
					v = p.current_mounted_weapon.theVehicle or p.current_mounted_weapon.vehicle;
				end
				local kind = LA_VehicleKind(v);
				if (kind) then LA_Log("vehicle_kill "..kind); end
			end
		end
	end

	if (LA.level == "volcano" and n == "doyle") then
		LA.doyleDead = 1;
		LA_Final();
	end
end

function LA_Complete(nextLevel)
	if (not LA_Active()) then return; end
	local cur = LA.level;
	local i = LA_INDEX[cur];
	if (not i or LA_LEVELS[i+1] ~= nextLevel) then return; end
	local p = _localplayer;
	if (not p or not p.cnt) then return; end
	LA_CheckWeapon(nil);
	LA_Difficulty();
	if (p.cnt.health and p.cnt.health < 1) then return; end
	LA_Log("level_complete "..cur);
	if (LA_MISSION[cur]) then LA_Unlock(LA_MISSION[cur]); end
	local maxh = tonumber(p.cnt.max_health) or 255;
	local maxa = tonumber(p.cnt.max_armor) or 100;
	if ((tonumber(p.cnt.health) or 0) >= maxh and (tonumber(p.cnt.armor) or 0) >= maxa) then
		LA_Unlock("hurt-who-me");
	end
	if (cur == "dam" and not LA.equipped) then LA_Unlock("wildlife-safari"); end
	if (cur == "treehouse" and not LA.died) then LA_Unlock("in-the-zoo"); end
	if (cur == "swamp" and not LA.valDied) then LA_Unlock("hot-zone-date"); end
	if (cur == "fort") then LA_FortDone(); end
	LA.completed = 1;
end

function LA_Target(msg)
	if (type(msg) ~= "string") then return nil; end
	local s = strlower(msg);
	local a, b, t = strfind(s, "^startlevelfade%s+(%S+)");
	if (not t) then a, b, t = strfind(s, "^startlevel%s+(%S+)"); end
	return t;
end

function LA_Transition(msg)
	local t = LA_Target(msg);
	if (t) then
		LA_Complete(t);
	end
end

function LA_ScanAlerts()
	if (LA.level ~= "research" or LA.alerted) then return; end
	local p = _localplayer;
	local ents = System:GetEntities();
	for i, e in ents do
		if (type(e) == "table" and e.ai and e.cnt and (tonumber(e.cnt.health) or 0) > 0 and LA_Enemy(e)) then
			if (e.bEnemyInCombat == 1) then
				LA.alerted = 1;
				return;
			end
			local t = AI:GetAttentionTargetOf(e.id);
			if (type(t) == "table" and LA_Same(t, p)) then
				LA.alerted = 1;
				return;
			end
		end
	end
end

function LA_Event()
	local sender = LA.evSender;
	local event = strlower(tostring(LA.evName or ""));
	if (not LA_Active()) then return; end
	local n = LA_Name(sender);
	if (LA.level == "research") then
		if (event == "keycardpickup") then
			LA_ScanAlerts();
			if (not LA.alerted) then LA_Unlock("ninja-jack"); end
		elseif (LA_Has(n, "alarm") and (LA_Has(event, "alarm") or event == "trigger" or event == "enter" or event == "enable")) then
			-- Alarm triggers are also reflected by AI attention; do not fail on ambient events alone.
		end
	elseif (LA.level == "bunker") then
		if (n == "switches.cagecontol0" or n == "switches.cagecontrol0") then
			LA.cageOpened = 1;
			LA_Unlock("bonding-experiences");
		end
	elseif (LA.level == "fort") then
		if (LA_Has(event, "hack")) then
			if (LA_Has(event, "end") or LA_Has(event, "done") or LA_Has(event, "finish") or LA_Has(event, "complete")) then
				LA_FortDone();
			else
				LA_FortStart();
			end
		end
	end
end

function LA_IsMutant(e)
	if (type(e) ~= "table") then return nil; end
	local c = LA_Class(e);
	local n = LA_Name(e);
	if (LA_Has(c, "mutant") or LA_Has(n, "mut_") or LA_Has(n, "mutant") or LA_Has(n, "trigen")) then return 1; end
	return nil;
end

function LA_IsMerc(e)
	if (type(e) ~= "table" or not e.ai) then return nil; end
	local c = LA_Class(e);
	local n = LA_Name(e);
	if (LA_Has(c, "merc") or LA_Has(c, "grunt") or LA_Has(n, "merc")) then return 1; end
	return nil;
end

function LA_BeforeDamage()
	local hit = LA.hit;
	if (type(hit) ~= "table" or not LA_Active()) then return; end
	LA.head = nil;
	if (type(hit.target_material) == "table" and hit.target_material.type == "head") then LA.head = 1; end
	local t = hit.target;
	local s = hit.shooter;
	if (LA.level == "research" and type(t) == "table") then
		if (LA_Same(t, _localplayer) and type(s) == "table" and s.ai) then LA.alerted = 1; end
		if (LA_Same(s, _localplayer) and LA_Enemy(t)) then
			-- A silent kill is not automatically an alert; AI attention determines detection.
		end
	end
	if (LA.level == "bunker" and type(t) == "table" and type(s) == "table" and (tonumber(hit.damage) or 0) > 0) then
		local tn = LA_Name(t);
		local sn = LA_Name(s);
		if ((LA_Has(tn, "mut_caged") and LA_IsMerc(s)) or (LA_Has(sn, "mut_caged") and LA_IsMerc(t))) then
			LA_Unlock("bonding-experiences");
		end
	end
end

function LA_AfterDamage()
	local hit = LA.hit;
	if (type(hit) ~= "table" or not LA_Active()) then return; end
	if (type(hit.target_material) == "table" and hit.target_material.type == "head") then LA.head = 1; end
	local t = hit.target;
	if (type(t) == "table" and t.cnt and tonumber(t.cnt.health) and t.cnt.health < 1) then
		LA_Death(t);
	end
end

function LA_Fall()
	local p = _localplayer;
	local pos = p:GetPos();
	local z = pos.z;
	local c = p.cnt;
	if (p.theVehicle or p.ladder or (tonumber(c.health) or 0) < 1) then
		LA.fallPeak = nil;
		LA.fallLast = z;
		return;
	end
	local water = nil;
	if (p.InWater == 1 or c:IsSwimming()) then water = 1; end
	if (LA.fallLast and (LA.fallLast - z > 60 or z - LA.fallLast > 60)) then
		-- A scripted teleport is not a fall.
		LA.fallPeak = nil;
		LA.fallLast = z;
		return;
	end
	if (c.flying and not water) then
		if (not LA.fallPeak or z > LA.fallPeak) then LA.fallPeak = z; end
	else
		if (LA.fallPeak) then
			if ((LA.fallPeak - z) > 150 and c.health >= 1) then
				LA.pendingFall = 1;
			end
			LA.fallPeak = nil;
		end
	end
	if (LA.pendingFall) then
		LA.pendingFall = LA.pendingFall + 1;
		if (c.health < 1) then
			LA.pendingFall = nil;
		elseif (LA.pendingFall >= 3) then
			LA.pendingFall = nil;
			LA_Unlock("flight-simulation");
		end
	end
	LA.fallLast = z;
end

function LA_Objectives()
	if (LA.level ~= "fort" or not Hud or type(Hud.objectives) ~= "table") then return; end
	for i, o in Hud.objectives do
		if (type(o) == "table" and type(o.text) == "string") then
			local s = strlower(o.text);
			if (LA_Has(s, "defendyourselfun") or LA_Has(s, "defend yourself until doyle")) then
				if (not o.completed) then
					LA_FortStart();
				else
					LA_FortStart();
					LA_FortDone();
				end
			end
		end
	end
end

function LA_Tick()
	LA_Install();
	if (not LA_Active()) then return; end
	local p = _localplayer;
	if (not p or not p.cnt) then return; end
	local now = tonumber(_time) or 0;

	-- Respawned player: allow a later death to be recorded.
	if (p.cnt.health and p.cnt.health >= 1) then
		local key = p.id or p;
		if (LA.dead[key]) then LA.dead[key] = nil; end
	elseif (p.cnt.health and p.cnt.health < 1) then
		LA_Death(p);
	end

	LA_CheckWeapon(nil);
	LA_Fall();

	if (not LA.nextScan or now >= LA.nextScan or now < LA.nextScan - 2) then
		LA.nextScan = now + 0.5;
		LA_Difficulty();
		LA_ScanAlerts();
		LA_Objectives();
		if (LA.level == "swamp" or LA.level == "volcano") then
			local names = {"Valerie"};
			if (LA.level == "volcano") then names = {"KRIEGER", "Doyle"}; end
			for i = 1, getn(names) do
				local e = nil;
				if (System.GetEntityByName) then e = System:GetEntityByName(names[i]); end
				if (e and e.cnt and e.cnt.health and e.cnt.health < 1) then LA_Death(e); end
			end
		end
	end
end

-- Wrappers are global functions for Lua 4 compatibility.
function LA_W_Init(self)
	local r = LA.hooks.Init.old(self);
	LA_Safe(LA_Start);
	LA_Safe(LA_Install);
	return r;
end

function LA_W_Update(self, dt)
	local r = LA.hooks.Update.old(self, dt);
	LA_Safe(LA_Tick);
	return r;
end

function LA_W_Shutdown(self)
	local r = LA.hooks.Shutdown.old(self);
	LA.active = nil;
	return r;
end

function LA_W_Damage(self, hit)
	local prev = LA.hit;
	local prevHead = LA.head;
	LA.hit = hit;
	LA_Safe(LA_BeforeDamage);
	local r = LA.hooks.Damage.old(self, hit);
	LA_Safe(LA_AfterDamage);
	LA.hit = prev;
	LA.head = prevHead;
	return r;
end

function LA_W_Apply(self, target, damage, damage_type)
	local r = LA.hooks.Apply.old(self, target, damage, damage_type);
	LA.applyTarget = target;
	LA_Safe(LA_AfterApply);
	return r;
end

function LA_AfterApply()
	local t = LA.applyTarget;
	if (type(t) == "table" and t.cnt and tonumber(t.cnt.health) and t.cnt.health < 1) then
		LA_Death(t);
	end
end

function LA_W_Dead(self)
	LA.deadEntity = self;
	LA_Safe(LA_DeadNow);
	return LA.hooks.Dead.old(self);
end

function LA_DeadNow()
	LA_Death(LA.deadEntity);
end

function LA_W_Broadcast(sender, event)
	LA.evSender = sender;
	LA.evName = event;
	LA_Safe(LA_Event);
	return LA.hooks.Broadcast.old(sender, event);
end

function LA_W_Message(self, msg)
	LA.msg = msg;
	LA_Safe(LA_MessageNow);
	return LA.hooks.Message.old(self, msg);
end

function LA_MessageNow()
	LA_Transition(LA.msg);
end

function LA_W_Cutscene(self, video, msg, page, back, skip)
	LA.video = video;
	LA.msg = msg;
	LA_Safe(LA_CutsceneNow);
	return LA.hooks.Cutscene.old(self, video, msg, page, back, skip);
end

function LA_CutsceneNow()
	if (not LA_Active()) then return; end
	if (LA_Target(LA.msg)) then
		LA_Transition(LA.msg);
	elseif (LA.level == "volcano") then
		local v = strlower(tostring(LA.video or ""));
		if (LA.doyleDead or LA_Has(v, "volcano_end") or LA_Has(v, "ending") or LA_Has(v, "outro")) then
			LA_Final();
		end
	end
end

function LA_W_Push(self, pos, text)
	local r = LA.hooks.Push.old(self, pos, text);
	if (LA_Active()) then LA_Safe(LA_Objectives); end
	return r;
end

function LA_W_CompleteObjective(self, text)
	local r = LA.hooks.CompleteObjective.old(self, text);
	if (LA_Active()) then LA_Safe(LA_Objectives); end
	return r;
end

function LA_W_Grenade(self, params)
	if (LA_Active() and LA.level == "dam" and LA_Same(self, _localplayer)) then
		LA.equipped = 1;
		LA.failed = 1;
	end
	return LA.hooks.Grenade.old(self, params);
end

function LA_Hook(key, tbl, field, wrapper)
	if (type(tbl) ~= "table" or type(tbl[field]) ~= "function") then return; end
	local h = LA.hooks[key];
	if (h and tbl[field] == wrapper and h.tbl == tbl) then return; end
	if (tbl[field] == wrapper) then return; end
	LA.hooks[key] = { old = tbl[field], tbl = tbl };
	tbl[field] = wrapper;
end

function LA_Install()
	LA_Hook("Init", GameRules, "OnInit", LA_W_Init);
	LA_Hook("Update", GameRules, "OnUpdate", LA_W_Update);
	LA_Hook("Shutdown", GameRules, "OnShutdown", LA_W_Shutdown);
	LA_Hook("Damage", GameRules, "OnDamage", LA_W_Damage);
	LA_Hook("Apply", GameRules, "ApplyDamage", LA_W_Apply);
	LA_Hook("Dead", BasicPlayer, "OnBeginDeadState", LA_W_Dead);
	LA_Hook("Message", Game, "SendMessage", LA_W_Message);
	LA_Hook("Cutscene", UI, "PlayCutSceneEx", LA_W_Cutscene);
	LA_Hook("Push", Hud, "PushObjective", LA_W_Push);
	LA_Hook("CompleteObjective", Hud, "CompleteObjective", LA_W_CompleteObjective);
	LA_Hook("Grenade", BasicPlayer, "Server_OnFireGrenade", LA_W_Grenade);
	if (type(BroadcastEvent) == "function" and BroadcastEvent ~= LA_W_Broadcast) then
		LA.hooks.Broadcast = { old = BroadcastEvent };
		BroadcastEvent = LA_W_Broadcast;
	end
end

LA_Install();
if (not LA.ready) then
	LA.ready = 1;
	LA_Log("ready");
end
