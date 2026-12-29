// LegacyAchievements - Millennium frontend.
//
// Feeds LegacyAchievements data into Steam's own Achievements section on the Library game page,
// following the Steam Cartridges pattern:
//   - Steam's React Query cache: ["achievements", appid, "schema" | "schema_v2" | "globalpercentages" | "user_achievements", steamid]
//   - appDetailsStore.GetAchievements / GetAppDetails
//   - AchievementsFullStore (full "View my achievements" page)
//   - urlStore.BuildCachedAchievementIconURL (full https:// and data: icon URLs pass through)
// Only for AppIDs the backend lists, and only while Steam's own official achievement schema for that
// AppID is empty. If Steam's native section never mounts, a Steam-styled fallback card is shown instead.
import { definePlugin, callable } from "@steambrew/client";
import type { JSX } from "react";

const TAG = "[LegacyAchievements]";
const VERSION = "0.49.3";

const log = (...a: unknown[]) => console.log(TAG, ...a);
const warn = (...a: unknown[]) => console.warn(TAG, ...a);
const error = (...a: unknown[]) => console.error(TAG, ...a);

// ------------------------------------------------------------------ backend

const callListSupported = callable<[], string>("list_supported_appids");
const callGetLibrary = callable<[{ appid: number }], string>("get_library_achievements");
const callGetIcons = callable<[{ appid: number; start: number }], string>("get_achievement_icons");
const callDiagnostics = callable<[], string>("legacy_diagnostics");
const callRecordFrontendDiag = callable<[{ payload: string }], string>("record_frontend_diag");
const callGetSettings = callable<[], string>("get_settings");
const callSaveSettings = callable<[{ payload: string }], string>("save_settings");
const callWatcherStatus = callable<[], string>("get_watcher_status");
const callRestartWatcher = callable<[], string>("restart_watcher");
const callStopWatcher = callable<[], string>("stop_watcher");
const callSyncNow = callable<[], string>("sync_now");

interface PluginSettings {
    ok: boolean;
    version?: string;
    site_url: string;
    username: string;
    has_api_token: boolean;
    api_token_masked?: string;
    has_bypass_token: boolean;
    bypass_token_masked?: string;
    auto_start: boolean;
    auto_update?: boolean;
    update_status?: string;
    update_message?: string;
    update_restart_required?: boolean;
    configured: boolean;
    watcher_running: boolean;
    watcher_pid?: number | null;
    supported_count?: number;
    config_path?: string;
    log_path?: string;
    last_log_lines?: string[];
    saved?: boolean;
    error?: string;
}

interface Achievement {
    slug: string;
    title: string;
    description: string;
    points: number;
    category: string;
    order: number;
    hidden: boolean;
    unlocked: boolean;
    unlocked_at: number;
    global_pct: number;
    icon: string;
    icon_locked: string;
}

interface LibraryData {
    ok: boolean;
    appid: number;
    source: "library" | "bundled" | "none";
    path?: string;
    game?: string;
    achievements: Achievement[];
    unlocked: number;
    total: number;
    revision?: string;
    error?: string;
}

async function parseBackend<T>(raw: unknown): Promise<T | undefined> {
    try {
        if (typeof raw === "string") return JSON.parse(raw) as T;
        if (raw && typeof raw === "object") {
            // Some Millennium builds wrap the answer.
            const wrapped = (raw as { returnValue?: unknown; value?: unknown }).returnValue ?? (raw as { value?: unknown }).value;
            if (typeof wrapped === "string") return JSON.parse(wrapped) as T;
            return raw as T;
        }
    } catch (e) {
        warn("backend answer was not JSON:", raw, e);
    }
    return undefined;
}

let supported = new Set<number>();
const data = new Map<number, LibraryData>();
const revisions = new Map<number, string>();

let diagnosticsLogged = false;

async function loadSupported(): Promise<void> {
    const res = await parseBackend<{ ok: boolean; appids: unknown; version?: string; library_dir?: string; plugin_root?: string }>(await callListSupported());
    const ids = Array.isArray(res?.appids) ? res!.appids : [];
    supported = new Set(ids.map((x) => Number(x)).filter((n) => Number.isFinite(n)));
    if (!diagnosticsLogged) {
        diagnosticsLogged = true;
        log("backend", res?.version ?? "?", "supports appids:", [...supported].join(", ") || "(none)", "| library dir:", res?.library_dir ?? "?");
        const diag = await parseBackend<unknown>(await callDiagnostics());
        log("diagnostics:", JSON.stringify(diag));
    }
}

async function refreshData(appid: number, quiet = false): Promise<boolean> {
    try {
        const res = await parseBackend<LibraryData>(await callGetLibrary({ appid }));
        if (!res || !res.ok) {
            if (!quiet) warn("no data for", appid, res?.error ?? "");
            return false;
        }
        const list = Array.isArray(res.achievements) ? res.achievements : [];
        res.achievements = list;
        const rev = res.revision ?? JSON.stringify(list.map((a) => [a.slug, a.unlocked, a.unlocked_at]));
        const changed = revisions.get(appid) !== rev;
        data.set(appid, res);
        revisions.set(appid, rev);
        const iconsChanged = await hydrateLocalIcons(appid, rev);
        if (changed) {
            log(
                "loaded",
                list.length,
                "achievements for",
                appid,
                "from",
                res.source,
                "(" + (res.path ?? "?") + "):",
                res.unlocked + "/" + res.total,
                "unlocked",
                list.filter((a) => a.unlocked).map((a) => a.slug).join(", "),
            );
        }
        return changed || iconsChanged;
    } catch (e) {
        warn("backend call failed for", appid, e);
        return false;
    }
}


interface IconBatch {
    ok: boolean;
    icons?: { slug: string; icon?: string; icon_locked?: string }[];
    next_start?: number;
    done?: boolean;
    error?: string;
}

const localIcons = new Map<number, Map<string, { icon: string; icon_locked: string }>>();
const hydratedRevision = new Map<number, string>();

function applyLocalIcons(appid: number): boolean {
    const d = data.get(appid);
    const cached = localIcons.get(appid);
    if (!d || !cached) return false;
    let changed = false;
    for (const a of d.achievements) {
        const ic = cached.get(a.slug);
        if (!ic) continue;
        if (ic.icon && a.icon !== ic.icon) {
            a.icon = ic.icon;
            changed = true;
        }
        if (ic.icon_locked && a.icon_locked !== ic.icon_locked) {
            a.icon_locked = ic.icon_locked;
            changed = true;
        }
    }
    return changed;
}

async function hydrateLocalIcons(appid: number, rev: string): Promise<boolean> {
    if (hydratedRevision.get(appid) === rev && localIcons.has(appid)) {
        return applyLocalIcons(appid);
    }
    try {
        const collected = new Map<string, { icon: string; icon_locked: string }>();
        let start = 1;
        for (let guard = 0; guard < 40; guard++) {
            const batch = await parseBackend<IconBatch>(await callGetIcons({ appid, start }));
            if (!batch || !batch.ok) return applyLocalIcons(appid);
            for (const ic of batch.icons ?? []) {
                if (!ic || typeof ic.slug !== "string") continue;
                collected.set(ic.slug, { icon: ic.icon || "", icon_locked: ic.icon_locked || "" });
            }
            if (batch.done) break;
            const next = Number(batch.next_start);
            if (!Number.isFinite(next) || next <= start) break;
            start = next;
        }
        localIcons.set(appid, collected);
        hydratedRevision.set(appid, rev);
        return applyLocalIcons(appid);
    } catch (e) {
        warn("local icon batches failed for", appid, e);
        return applyLocalIcons(appid);
    }
}

// ------------------------------------------------------------------ Steam shapes

interface SteamItem {
    strID: string;
    strName: string;
    strDescription: string;
    strImage: string;
    bAchieved: boolean;
    rtUnlocked: number;
    bHidden: boolean;
    flAchieved: number;
}

interface SteamAchievements {
    nTotal: number;
    nAchieved: number;
    vecHighlight: SteamItem[];
    vecAchieved: SteamItem[];
    vecUnachieved: SteamItem[];
    vecAchievedHidden: SteamItem[];
    vecHidden: SteamItem[];
}

function buildSteamAchievements(d: LibraryData): SteamAchievements {
    const achieved: SteamItem[] = [];
    const unachieved: SteamItem[] = [];
    const hidden: SteamItem[] = [];
    for (const a of d.achievements) {
        const item: SteamItem = {
            strID: a.slug,
            strName: a.title,
            strDescription: a.description,
            strImage: a.unlocked ? a.icon || a.icon_locked : a.icon_locked || a.icon,
            bAchieved: !!a.unlocked,
            rtUnlocked: a.unlocked ? a.unlocked_at || 0 : 0,
            bHidden: !!a.hidden,
            flAchieved: typeof a.global_pct === "number" ? a.global_pct : 0,
        };
        if (item.bAchieved) achieved.push(item);
        else if (item.bHidden) hidden.push(item);
        else unachieved.push(item);
    }
    achieved.sort((x, y) => y.rtUnlocked - x.rtUnlocked);
    return {
        nTotal: d.achievements.length,
        nAchieved: achieved.length,
        vecHighlight: achieved.slice(0, 5),
        vecAchieved: achieved,
        vecUnachieved: unachieved,
        vecAchievedHidden: achieved.filter((a) => a.bHidden),
        vecHidden: hidden,
    };
}

const SCHEMA_QUERY_KEYS = ["schema", "schema_v2"] as const;

function buildQueries(appid: number, steamid: string, d: LibraryData) {
    const sorted = [...d.achievements].sort((x, y) => (x.order ?? 0) - (y.order ?? 0));
    const percentages: Record<number, number> = {};
    const user: Record<number, { internal_key: number; unlocked: boolean; unlock_time: number }> = {};
    let unlocked = 0;
    let lastUnlock = 0;
    const items = sorted.map((a, i) => {
        const k = i + 1;
        percentages[k] = typeof a.global_pct === "number" ? a.global_pct : 0;
        user[k] = { internal_key: k, unlocked: !!a.unlocked, unlock_time: a.unlocked ? a.unlocked_at || 0 : 0 };
        if (a.unlocked) {
            unlocked++;
            lastUnlock = Math.max(lastUnlock, a.unlocked_at || 0);
        }
        return {
            internal_key: k,
            api_name: a.slug,
            name: a.title,
            description: a.description,
            hidden: !!a.hidden,
            archived: false,
            icon_achieved: a.icon || a.icon_locked || undefined,
            icon_unachieved: a.icon_locked || a.icon || undefined,
            groupid: 0,
        };
    });
    const completed = items.length > 0 && unlocked === items.length;
    return {
        schema: {
            appid,
            language: "english",
            groups: items.length ? [{ id: 0, archived: false, developeronly: false, ispublic: true, dlcappid: 0, order: -1, achievements: items }] : [],
            schema_hash: 0,
            schema_version: 0,
        },
        percentages: { percentages },
        user: {
            appid,
            steamid,
            achievements: user,
            groups: {
                0: {
                    groupid: 0,
                    is_achievable: items.length > 0,
                    completed_achievements: unlocked,
                    is_completed: completed,
                    time_completed: completed ? lastUnlock || undefined : undefined,
                },
            },
            schema_hash: 0,
        },
    };
}

// ------------------------------------------------------------------ React Query clients

interface Query {
    queryKey: unknown[];
    state: { data?: any; status?: string; fetchStatus?: string };
}
interface QueryClientLike {
    getQueryCache(): { getAll(): Query[]; subscribe(cb: (e: { type: string; query: Query }) => void): () => void };
    setQueryData(key: unknown[], data: unknown): unknown;
    setQueryDefaults?(key: unknown[], options: Record<string, unknown>): void;
}

const clients = new Set<QueryClientLike>();
const subscribed = new WeakSet<QueryClientLike>();
// Objects we injected, tracked by identity. A non-enumerable marker property is added as a second
// signal (it survives nothing that clones, but identity does for anything Steam keeps by reference).
const INJECTED = "__legacyachievements_injected__";
const injectedObjects = new WeakSet<object>();

function markInjected<T>(value: T): T {
    if (value && typeof value === "object") {
        injectedObjects.add(value as object);
        try {
            Object.defineProperty(value, INJECTED, { value: true, enumerable: false, configurable: true });
        } catch {
            /* frozen object: identity tracking still applies */
        }
    }
    return value;
}

function isInjected(value: unknown): boolean {
    if (!value || typeof value !== "object") return false;
    if (injectedObjects.has(value as object)) return true;
    try {
        return (value as Record<string, unknown>)[INJECTED] === true;
    } catch {
        return false;
    }
}

const pinned = new Map<string, unknown>();
const pinnedJson = new Map<string, string>();
const repairs = new Map<string, { n: number; since: number }>();
const gaveUp = new Set<string>();

function isClient(v: any): v is QueryClientLike {
    return !!v && typeof v.getQueryCache === "function" && typeof v.setQueryData === "function";
}

function clientAbove(el: Element): QueryClientLike | undefined {
    const key = Object.keys(el).find((k) => k.startsWith("__reactFiber"));
    for (let f = key ? (el as any)[key] : undefined, n = 0; f && n < 400; f = f.return, n++) {
        const p = f.memoizedProps;
        if (isClient(p?.client)) return p.client;
        if (isClient(p?.value)) return p.value;
    }
    return undefined;
}

function allDocuments(): Document[] {
    const docs: Document[] = [];
    try {
        const windows = (globalThis as any).SteamUIStore?.WindowStore?.SteamUIWindows ?? [];
        for (const w of windows) if (w?.BrowserWindow?.document && !docs.includes(w.BrowserWindow.document)) docs.push(w.BrowserWindow.document);
    } catch {
        /* no window store */
    }
    try {
        const bpm = (globalThis as any).g_PopupManager?.GetExistingPopup?.("SP BPM_uid0")?.window?.document;
        if (bpm && !docs.includes(bpm)) docs.push(bpm);
    } catch {
        /* no BPM */
    }
    if (typeof document !== "undefined" && !docs.includes(document)) docs.push(document);
    return docs;
}

function steamQueryClients(): QueryClientLike[] {
    for (const doc of allDocuments()) {
        let tried = 0;
        for (const el of Array.from(doc.querySelectorAll("div"))) {
            if (!Object.keys(el).some((k) => k.startsWith("__reactFiber"))) continue;
            const c = clientAbove(el);
            if (c) {
                if (!clients.has(c)) {
                    clients.add(c);
                    log("found a Steam React Query client (total", clients.size + ")");
                }
                break;
            }
            if (++tried > 20) break;
        }
    }
    for (const c of clients) watch(c);
    return [...clients];
}

function mayRepair(k: string): boolean {
    if (gaveUp.has(k)) return false;
    const now = Date.now();
    const r = repairs.get(k);
    if (!r || now - r.since > 10_000) {
        repairs.set(k, { n: 1, since: now });
        return true;
    }
    if (++r.n <= 5) return true;
    gaveUp.add(k);
    warn("Steam kept replacing our data for query", k.replace(/\d{15,}/g, "<steamid>"), "- stopped re-pinning it (loop brake)");
    return false;
}

function repair(c: QueryClientLike, q: Query): void {
    const k = JSON.stringify(q.queryKey);
    const want = pinned.get(k);
    if (want === undefined) return;
    if (q.state.data === want || JSON.stringify(q.state.data) === pinnedJson.get(k)) return;
    if (mayRepair(k)) c.setQueryData(q.queryKey, want);
}

function watch(c: QueryClientLike): void {
    if (subscribed.has(c)) return;
    subscribed.add(c);
    try {
        c.getQueryCache().subscribe((e) => {
            if (e?.type !== "updated" && e?.type !== "added") return;
            const q = e.query;
            if (!q || !pinned.has(JSON.stringify(q.queryKey))) return;
            queueMicrotask(() => {
                try {
                    repair(c, q);
                } catch {
                    /* next tick writes it again */
                }
            });
        });
    } catch (e) {
        warn("could not subscribe to a query cache:", e);
    }
}

function pinQueryData(key: unknown[], value: unknown): number {
    const k = JSON.stringify(key);
    const json = JSON.stringify(value);
    markInjected(value);
    const cs = steamQueryClients();
    if (pinnedJson.get(k) === json && pinned.has(k)) {
        for (const c of cs) {
            const q = c.getQueryCache().getAll().find((x) => JSON.stringify(x.queryKey) === k);
            if ((!q || JSON.stringify(q.state.data) !== json) && mayRepair(k)) {
                try {
                    c.setQueryData(key, markInjected(value));
                } catch {
                    /* ignore */
                }
            }
        }
        return cs.length;
    }
    pinned.set(k, value);
    pinnedJson.set(k, json);
    gaveUp.delete(k);
    for (const c of cs) {
        try {
            c.setQueryDefaults?.(["achievements", key[1]], { gcTime: Infinity });
            c.setQueryData(key, value);
        } catch {
            /* one client failing leaves the others */
        }
    }
    return cs.length;
}

/** True when some Steam query client no longer holds exactly the data we pinned for this app. */
function queriesNeedRepair(appid: number): boolean {
    const keys = [...pinned.keys()].filter((k) => {
        try {
            const key = JSON.parse(k);
            return key?.[0] === "achievements" && Number(key?.[1]) === appid;
        } catch {
            return false;
        }
    });
    if (keys.length === 0) return true;
    for (const c of steamQueryClients()) {
        let all: Query[];
        try {
            all = c.getQueryCache().getAll();
        } catch {
            continue;
        }
        for (const k of keys) {
            const q = all.find((x) => JSON.stringify(x.queryKey) === k);
            if (!q) return true;
            if (q.state.data === pinned.get(k) || isInjected(q.state.data)) continue;
            let json: string | undefined;
            try {
                json = JSON.stringify(q.state.data);
            } catch {
                json = undefined;
            }
            if (json !== pinnedJson.get(k)) return true;
        }
    }
    return false;
}

function unpinApp(appid: number): void {
    for (const k of [...pinned.keys()]) {
        try {
            const key = JSON.parse(k);
            if (key?.[0] === "achievements" && Number(key?.[1]) === appid) {
                pinned.delete(k);
                pinnedJson.delete(k);
            }
        } catch {
            /* ignore */
        }
    }
}

/** Existing queries for this app, as Steam holds them (before/while we pin). */
function queriesForApp(appid: number): { client: QueryClientLike; q: Query }[] {
    const out: { client: QueryClientLike; q: Query }[] = [];
    for (const c of steamQueryClients()) {
        try {
            for (const q of c.getQueryCache().getAll()) {
                const key = q.queryKey;
                if (Array.isArray(key) && key[0] === "achievements" && Number(key[1]) === appid) out.push({ client: c, q });
            }
        } catch {
            /* ignore */
        }
    }
    return out;
}

function schemaCount(d: any): number {
    if (!d || typeof d !== "object") return 0;
    let n = 0;
    if (Array.isArray(d.groups)) for (const g of d.groups) n += Array.isArray(g?.achievements) ? g.achievements.length : 0;
    if (Array.isArray(d.achievements)) n += d.achievements.length;
    return n;
}

function currentSteamId(): string | undefined {
    try {
        const id = (window as any).friendStore?.currentUserSteamID?.ConvertTo64BitString?.() ?? (globalThis as any).App?.m_CurrentUserSteamID;
        return typeof id === "string" && id !== "0" && id !== "" ? id : undefined;
    } catch {
        return undefined;
    }
}

// ------------------------------------------------------------------ eligibility

type Verdict = "unknown" | "eligible" | "steam-owned";
const verdicts = new Map<number, Verdict>();
const firstSeen = new Map<number, number>();
const DECISION_WAIT_MS = 1500;
const MAX_DECISION_WAIT_MS = 2000;

/**
 * Raw achievements Steam holds for the app in appDetailsStore, read straight from the map so our
 * GetAchievements / GetAppDetails wrappers can never feed our own data back into this check.
 */
function rawDetailsAchievements(appid: number): unknown {
    try {
        const map = (window as any).appDetailsStore?.m_mapAppData;
        return map?.get?.(appid)?.details?.achievements;
    } catch {
        return undefined;
    }
}

function detailsCountOf(ach: any): number {
    return ach && typeof ach === "object" && typeof ach.nTotal === "number" ? ach.nTotal : 0;
}

/** api_names of every achievement in a Steam schema (schema / schema_v2 shapes). */
function schemaApiNames(d: any): string[] {
    const out: string[] = [];
    if (!d || typeof d !== "object") return out;
    const take = (arr: any) => {
        if (!Array.isArray(arr)) return;
        for (const a of arr) if (a && typeof a.api_name === "string") out.push(a.api_name);
    };
    if (Array.isArray(d.groups)) for (const g of d.groups) take(g?.achievements);
    take(d.achievements);
    return out;
}

/**
 * True when a schema value is data we injected ourselves: same object (identity / marker), or the
 * same content as what we pinned, or exactly the slug list we loaded for this app (covers Steam
 * cloning our object, which drops identity and the marker).
 */
function isOurSchema(appid: number, key: string, value: unknown): boolean {
    if (isInjected(value)) return true;
    if (pinned.has(key) && value === pinned.get(key)) return true;
    let json: string | undefined;
    try {
        json = JSON.stringify(value);
    } catch {
        json = undefined;
    }
    if (pinned.has(key) && json !== undefined && json === pinnedJson.get(key)) return true;
    const d = data.get(appid);
    if (!d || d.achievements.length === 0) return false;
    const names = schemaApiNames(value);
    if (names.length !== d.achievements.length) return false;
    const ours = new Set(d.achievements.map((a) => a.slug));
    return names.every((n) => ours.has(n));
}

/** True when the raw details achievements object is one we wrote (identity, marker, or our slugs). */
function isOurDetails(appid: number, ach: any): boolean {
    if (!ach || typeof ach !== "object") return false;
    if (isInjected(ach) || ach === local.get(appid)) return true;
    if (savedDetails.has(appid) && ach === savedDetails.get(appid)) return false;
    const d = data.get(appid);
    if (!d || !applied.has(appid) || d.achievements.length === 0) return false;
    const ids: string[] = [];
    for (const k of ["vecHighlight", "vecAchieved", "vecUnachieved", "vecAchievedHidden", "vecHidden"]) {
        if (Array.isArray(ach[k])) for (const x of ach[k]) if (x && typeof x.strID === "string") ids.push(x.strID);
    }
    if (ids.length === 0) return false;
    const ours = new Set(d.achievements.map((a) => a.slug));
    return ids.every((n) => ours.has(n));
}

/**
 * Eligible only when Steam's own official schema for the app is empty.
 * "unknown" while Steam may still be loading its schema.
 */
function eligibility(appid: number): Verdict {
    const prev = verdicts.get(appid);
    if (prev === "steam-owned") return prev;

    let officialSchema = 0;
    let sawSchemaQuery = false;
    let fetching = false;
    for (const { q } of queriesForApp(appid)) {
        const kind = q.queryKey[2];
        const k = JSON.stringify(q.queryKey);
        if (kind === "schema" || kind === "schema_v2") {
            sawSchemaQuery = true;
            if (q.state.fetchStatus === "fetching") fetching = true;
            const value = q.state.data;
            if (schemaCount(value) > 0 && !isOurSchema(appid, k, value)) officialSchema = Math.max(officialSchema, schemaCount(value));
        }
    }
    const rawDetails = rawDetailsAchievements(appid);
    const detailsCount = detailsCountOf(rawDetails);
    const detailsOfficial = detailsCount > 0 && !isOurDetails(appid, rawDetails) ? detailsCount : 0;

    if (officialSchema > 0 || detailsOfficial > 0) {
        verdicts.set(appid, "steam-owned");
        log("appid", appid, "has an official Steam achievement schema (" + Math.max(officialSchema, detailsOfficial) + " achievements): leaving Steam untouched");
        if (applied.has(appid)) restoreApp(appid);
        return "steam-owned";
    }

    const now = Date.now();
    if (!firstSeen.has(appid) || now < (firstSeen.get(appid) ?? now)) firstSeen.set(appid, now);
    const waited = now - (firstSeen.get(appid) ?? now);
    if (prev !== "eligible" && ((fetching && waited < MAX_DECISION_WAIT_MS) || (!sawSchemaQuery && waited < DECISION_WAIT_MS))) return "unknown";

    if (prev !== "eligible") {
        verdicts.set(appid, "eligible");
        log(
            "appid",
            appid,
            "official Steam schema is empty (schema query " + (sawSchemaQuery ? "present" : "absent") + ", details nTotal " + detailsCount + "): eligible",
        );
    }
    return "eligible";
}

// ------------------------------------------------------------------ store hooks

const local = new Map<number, SteamAchievements>();
const applied = new Set<number>();
const savedDetails = new Map<number, unknown>();
let detailsHooked = false;
let fullStoreHooked = false;
let iconHooked = false;

function isOurs(appid: unknown): boolean {
    const id = Number(appid) >>> 0;
    return supported.has(id) && local.has(id) && verdicts.get(id) !== "steam-owned";
}

function hookAppDetails(): boolean {
    const store = (window as any).appDetailsStore;
    if (!store) return false;
    if (detailsHooked) return true;
    try {
        if (typeof store.GetAchievements === "function") {
            const orig = store.GetAchievements;
            store.GetAchievements = function (appId: number, ...rest: unknown[]) {
                try {
                    if (isOurs(appId)) return local.get(Number(appId) >>> 0);
                } catch {
                    /* fall through */
                }
                return orig.call(this, appId, ...rest);
            };
        }
        const proto = Object.getPrototypeOf(store);
        const target = proto && typeof proto.GetAppDetails === "function" ? proto : typeof store.GetAppDetails === "function" ? store : undefined;
        if (target) {
            const origDetails = target.GetAppDetails;
            target.GetAppDetails = function (this: any, appId: number, ...rest: unknown[]) {
                const details = origDetails.call(this, appId, ...rest);
                try {
                    if (details && isOurs(appId)) {
                        const ours = local.get(Number(appId) >>> 0);
                        if (ours && details.achievements !== ours) {
                            return new Proxy(details, {
                                get(t, prop, recv) {
                                    if (prop === "achievements") return ours;
                                    return Reflect.get(t, prop, recv);
                                },
                            });
                        }
                    }
                } catch {
                    /* fall through */
                }
                return details;
            };
        }
        detailsHooked = true;
        log("hooked appDetailsStore.GetAchievements" + (target ? " and GetAppDetails" : " (GetAppDetails not found)"));
    } catch (e) {
        warn("could not hook appDetailsStore:", e);
    }
    return detailsHooked;
}

const FULL_STORE_METHODS = ["GetMyAchievements", "GetGlobalAchievements", "LoadMyAchievements"];
let fullStore: any;

const MAX_WEBPACK_MODULES = 6000;
let fullStoreSearchedAt = 0;
let protoOnlyCandidate: any;

function findFullStoreProto(): any {
    if (fullStore) return Object.getPrototypeOf(fullStore);
    // Don't rescan webpack on every tick when the store isn't there yet.
    const now = Date.now();
    if (fullStoreSearchedAt && now - fullStoreSearchedAt < 10_000) return protoOnlyCandidate;
    fullStoreSearchedAt = now;
    // Walk webpack modules for a class/instance exposing the AchievementsFullStore methods.
    const chunk = (window as any).webpackChunksteamui;
    if (!Array.isArray(chunk)) return undefined;
    let req: any;
    try {
        chunk.push([[Symbol("legacyachievements")], {}, (r: any) => (req = r)]);
    } catch {
        return undefined;
    }
    if (!req?.m || typeof req.m !== "object") return undefined;
    const ids = Object.keys(req.m).slice(0, MAX_WEBPACK_MODULES);
    for (const id of ids) {
        let exp: any;
        try {
            exp = req(id);
        } catch {
            continue;
        }
        if (!exp || (typeof exp !== "object" && typeof exp !== "function")) continue;
        let values: unknown[];
        try {
            values = Object.values(exp);
        } catch {
            continue;
        }
        for (const v of values.slice(0, 200)) {
            if (!v || (typeof v !== "object" && typeof v !== "function")) continue;
            let proto: any;
            try {
                proto = typeof v === "function" ? (v as any).prototype : Object.getPrototypeOf(v);
            } catch {
                continue;
            }
            if (!proto || !FULL_STORE_METHODS.every((m) => typeof proto[m] === "function")) continue;
            let isInstance = false;
            try {
                isInstance = typeof v === "object" && typeof (v as any).m_mapMyAchievements?.set === "function";
            } catch {
                isInstance = false;
            }
            if (isInstance) {
                fullStore = v;
                protoOnlyCandidate = undefined;
                return proto;
            }
            // A class with the right methods but no instance: remember it, keep looking for the instance.
            if (typeof v === "function" && !protoOnlyCandidate) protoOnlyCandidate = proto;
        }
    }
    return protoOnlyCandidate;
}

function feedFullStore(appid: number, a: SteamAchievements): void {
    const store = fullStore;
    if (!store?.m_mapMyAchievements?.set) return;
    const achieved: Record<string, any> = {};
    const unachieved: Record<string, any> = {};
    const hidden: Record<string, any> = {};
    const pcts: Record<string, number> = {};
    const shape = (x: SteamItem) => ({ ...x, flCurrentProgress: 0 });
    for (const x of a.vecAchieved) {
        achieved[x.strID] = shape(x);
        pcts[x.strID] = x.flAchieved;
    }
    for (const x of a.vecUnachieved) {
        unachieved[x.strID] = shape(x);
        pcts[x.strID] = x.flAchieved;
    }
    for (const x of a.vecHidden) {
        hidden[x.strID] = shape(x);
        pcts[x.strID] = x.flAchieved;
    }
    const mine = markInjected({ data: { achieved, unachieved, hidden } });
    const mineGlobal = markInjected({ data: pcts });
    store.m_mapMyAchievements.set(appid, mine);
    fedMy.set(appid, mine);
    store.m_mapGlobalAchievements?.set?.(appid, mineGlobal);
    fedGlobal.set(appid, mineGlobal);
}
const fedMy = new Map<number, unknown>();
const fedGlobal = new Map<number, unknown>();

/** True when AchievementsFullStore lost (or never received) the entry we fed it. */
function fullStoreNeedsRepair(appid: number): boolean {
    const store = fullStore;
    if (!store?.m_mapMyAchievements?.get) return false;
    try {
        if (store.m_mapMyAchievements.get(appid) !== fedMy.get(appid)) return true;
        if (store.m_mapGlobalAchievements?.get && fedGlobal.has(appid) && store.m_mapGlobalAchievements.get(appid) !== fedGlobal.get(appid)) return true;
    } catch {
        return false;
    }
    return false;
}

function detailsNeedRepair(appid: number): boolean {
    try {
        const map = (window as any).appDetailsStore?.m_mapAppData;
        const appData = map?.get?.(appid);
        if (!appData?.details) return false;
        return appData.details.achievements !== local.get(appid);
    } catch {
        return false;
    }
}

function hookFullStore(): boolean {
    if (fullStoreHooked) return true;
    let proto: any;
    try {
        proto = findFullStoreProto();
    } catch (e) {
        warn("AchievementsFullStore lookup failed:", e);
    }
    if (!proto) return false;
    try {
        const note = (self: any) => {
            if (!fullStore && typeof self?.m_mapMyAchievements?.set === "function") fullStore = self;
        };
        const origLoad = proto.LoadMyAchievements;
        if (typeof origLoad === "function") {
            proto.LoadMyAchievements = async function (appId: number, ...rest: unknown[]) {
                note(this);
                const id = Number(appId) >>> 0;
                if (isOurs(id)) {
                    feedFullStore(id, local.get(id)!);
                    this.m_mapInflightMyAchievementsRequests?.delete?.(appId);
                    return;
                }
                return origLoad.call(this, appId, ...rest);
            };
        }
        for (const [name, mapName] of [["GetMyAchievements", "m_mapMyAchievements"], ["GetGlobalAchievements", "m_mapGlobalAchievements"]] as const) {
            const orig = proto[name];
            if (typeof orig !== "function") continue;
            proto[name] = function (appId: number, ...rest: unknown[]) {
                note(this);
                const id = Number(appId) >>> 0;
                if (isOurs(id) && !this[mapName]?.has?.(id)) feedFullStore(id, local.get(id)!);
                return orig.call(this, appId, ...rest);
            };
        }
        fullStoreHooked = true;
        log("hooked AchievementsFullStore" + (fullStore ? "" : " (prototype only; store instance learned on first use)"));
    } catch (e) {
        warn("could not hook AchievementsFullStore:", e);
    }
    return fullStoreHooked;
}

function isFullIconUrl(icon: unknown): icon is string {
    return typeof icon === "string" && (/^[a-z][a-z0-9+.-]*:/i.test(icon) || icon.startsWith("//"));
}

function hookIconUrls(): void {
    if (iconHooked) return;
    const s = (window as any).urlStore;
    if (!s) return;
    iconHooked = true;
    const orig = s.BuildCachedAchievementIconURL;
    if (typeof orig !== "function") {
        log("urlStore.BuildCachedAchievementIconURL not present on this Steam build (icons used as given)");
        return;
    }
    s.BuildCachedAchievementIconURL = function (appid: unknown, icon: unknown, ...rest: unknown[]) {
        if (isFullIconUrl(icon) && supported.has(Number(appid) >>> 0)) return icon;
        return orig.call(this, appid, icon, ...rest);
    };
    log("wrapped urlStore.BuildCachedAchievementIconURL: full icon URLs pass through");
}

// ------------------------------------------------------------------ applying

function applyApp(appid: number): void {
    const d = data.get(appid);
    if (!d || d.achievements.length === 0) return;
    const built = markInjected(buildSteamAchievements(d));
    local.set(appid, built);
    hookAppDetails();
    hookFullStore();
    hookIconUrls();

    try {
        const map = (window as any).appDetailsStore?.m_mapAppData;
        const appData = map?.get?.(appid);
        if (appData?.details) {
            if (!savedDetails.has(appid)) savedDetails.set(appid, appData.details.achievements);
            appData.details.achievements = built;
        }
    } catch (e) {
        warn("could not update appDetailsStore data:", e);
    }
    try {
        feedFullStore(appid, built);
    } catch (e) {
        warn("could not feed AchievementsFullStore:", e);
    }

    const steamid = currentSteamId();
    let clientsWritten = 0;
    if (steamid) clientsWritten = applyQueries(appid, steamid, d);
    if (!applied.has(appid)) {
        applied.add(appid);
        log(
            "applied",
            built.nAchieved + "/" + built.nTotal,
            "for appid",
            appid,
            "| query clients:",
            clientsWritten,
            steamid ? "" : "| waiting for sign-in (steamid)",
            "| hooks: details=" + detailsHooked,
            "fullStore=" + fullStoreHooked,
        );
    } else if (steamid && clientsWritten === 0) {
        if (!noClientWarned) {
            noClientWarned = true;
            warn("no Steam React Query client found yet; will retry");
        }
    }
}
let noClientWarned = false;

/**
 * Cheap per-tick check: re-apply only where Steam dropped or replaced our data, and pick up hooks
 * or the signed-in SteamID that were not available when we first applied.
 */
function repairApp(appid: number): void {
    const d = data.get(appid);
    if (!d || d.achievements.length === 0 || !local.has(appid)) return;
    if (!detailsHooked) hookAppDetails();
    if (!fullStoreHooked) hookFullStore();
    if (!iconHooked) hookIconUrls();

    if (detailsNeedRepair(appid)) {
        try {
            const map = (window as any).appDetailsStore?.m_mapAppData;
            const appData = map?.get?.(appid);
            if (appData?.details) {
                if (!savedDetails.has(appid)) savedDetails.set(appid, appData.details.achievements);
                appData.details.achievements = local.get(appid);
            }
        } catch (e) {
            warn("could not repair appDetailsStore data:", e);
        }
    }
    if (fullStoreNeedsRepair(appid) || (!fedMy.has(appid) && fullStore)) {
        try {
            feedFullStore(appid, local.get(appid)!);
        } catch (e) {
            warn("could not feed AchievementsFullStore:", e);
        }
    }
    const steamid = currentSteamId();
    if (!steamid) return;
    if (!wroteQueriesFor.has(appid)) {
        applyQueries(appid, steamid, d);
        return;
    }
    if (queriesNeedRepair(appid)) applyQueries(appid, steamid, d);
}

const wroteQueriesFor = new Set<number>();

function applyQueries(appid: number, steamid: string, d: LibraryData): number {
    const q = buildQueries(appid, steamid, d);
    let clientsWritten = 0;
    for (const key of SCHEMA_QUERY_KEYS) clientsWritten = pinQueryData(["achievements", appid, key], q.schema);
    pinQueryData(["achievements", appid, "globalpercentages"], q.percentages);
    pinQueryData(["achievements", appid, "user_achievements", steamid], q.user);
    if (clientsWritten > 0) wroteQueriesFor.add(appid);
    return clientsWritten;
}

function restoreApp(appid: number): void {
    unpinApp(appid);
    wroteQueriesFor.delete(appid);
    fedMy.delete(appid);
    fedGlobal.delete(appid);
    local.delete(appid);
    applied.delete(appid);
    try {
        const map = (window as any).appDetailsStore?.m_mapAppData;
        const appData = map?.get?.(appid);
        if (appData?.details && savedDetails.has(appid)) appData.details.achievements = savedDetails.get(appid);
    } catch {
        /* ignore */
    }
    removeFallback(appid);
    log("restored Steam's own data for appid", appid);
}

// ------------------------------------------------------------------ current page

function appIdFromLocation(): number | undefined {
    const candidates: string[] = [];
    try {
        const p = (window as any).MainWindowBrowserManager?.m_lastLocation?.pathname;
        if (typeof p === "string") candidates.push(p);
    } catch {
        /* ignore */
    }
    try {
        if (location?.pathname) candidates.push(location.pathname);
        if (location?.hash) candidates.push(location.hash.replace(/^#/, ""));
    } catch {
        /* ignore */
    }
    for (const doc of allDocuments()) {
        try {
            const p = doc.defaultView?.location?.pathname;
            if (p) candidates.push(p);
            const h = doc.defaultView?.location?.hash;
            if (h) candidates.push(h.replace(/^#/, ""));
        } catch {
            /* ignore */
        }
    }
    for (const p of candidates) {
        const m = /\/(?:library\/)?app\/(\d+)/.exec(p);
        if (m) return Number(m[1]);
    }
    return undefined;
}

// ------------------------------------------------------------------ native section detection + fallback

const FALLBACK_ATTR = "data-legacyachievements-card";
const nativeSeen = new Map<number, number>();
const pageEntered = new Map<number, number>();
const FALLBACK_DELAY_MS = 2500;

const classTokenCache = new Map<string, string[]>();

function classTokens(part: string): string[] {
    const cached = classTokenCache.get(part);
    if (cached) return cached;
    const maps = (globalThis as any).MILLENNIUM_API?.classMapList;
    const out: string[] = [];
    if (Array.isArray(maps)) {
        for (const m of maps) {
            if (!m || typeof m !== "object") continue;
            for (const k of Object.keys(m)) if (k.includes(part) && typeof m[k] === "string") out.push(...m[k].split(/\s+/).filter(Boolean));
        }
        // Only cache once Millennium has published its class maps.
        if (maps.length > 0) classTokenCache.set(part, out);
    }
    return out;
}

function hasClassPart(el: Element, part: string): boolean {
    const cn = typeof el.className === "string" ? el.className : "";
    if (cn.includes(part)) return true;
    return classTokens(part).some((t) => el.classList.contains(t));
}

/** True only for elements rendered on the active page, excluding Steam's kept-alive hidden tabs. */
function isOnScreenVisible(el: Element, doc: Document = el.ownerDocument): boolean {
    const r = (el as HTMLElement).getBoundingClientRect?.();
    if (!r || r.width <= 0 || r.height <= 0) return false;
    const view = doc.defaultView;
    const width = view?.innerWidth ?? 1280;
    if (r.right <= 0 || r.left >= width) return false;

    let scrolled = view && view.scrollY > 0 ? view.scrollY : 0;
    let cur: Element | null = el;
    while (cur) {
        if (cur.hasAttribute("hidden") || cur.getAttribute("aria-hidden") === "true" || cur.hasAttribute("inert")) return false;
        const style = view?.getComputedStyle(cur);
        if (style) {
            if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") return false;
            if (style.opacity !== "" && Number(style.opacity) === 0) return false;
            if (style.contentVisibility === "hidden") return false;
        }
        if (cur !== el) scrolled += cur.scrollTop || 0;
        cur = cur.parentElement;
    }
    // Keep native sections that the user has simply scrolled past, so scrolling never creates a duplicate card.
    if (r.bottom <= 0 && !(scrolled > 0 && r.bottom + scrolled > 0)) return false;
    return true;
}

function isVisible(el: Element): boolean {
    return isOnScreenVisible(el);
}


function isAchievementHeading(el: Element): boolean {
    if (el.closest("[" + FALLBACK_ATTR + "], [data-la-settings-btn]")) return false;
    const text = el.textContent ?? "";
    return text.length <= 80 && /^ACHIEVEMENTS$/i.test(text.replace(/\s+/g, " ").trim());
}

function findAchievementHeading(root: Element): Element | undefined {
    const candidates = [root, ...Array.from(root.querySelectorAll("div, span, h1, h2, h3, h4, h5, h6, a, p"))];
    for (const el of candidates) {
        if (!isAchievementHeading(el) || !isVisible(el)) continue;
        let heading = el;
        // Skip section containers whose only text happens to be the heading.
        while (heading === root || heading.querySelector("img, svg, [class*='AchievementList']") ||
               hasClassPart(heading, "AchievementList") || hasClassPart(heading, "AchievementsSection") ||
               hasClassPart(heading, "AchievementsContainer")) {
            const child = Array.from(heading.children).find((c) => isAchievementHeading(c) && isVisible(c));
            if (!child) break;
            heading = child;
        }
        return heading;
    }
    return undefined;
}

/** Whether a container extends beyond the Achievements section into other library sections. */
function containsOtherSections(el: Element): boolean {
    const doc = el.ownerDocument;
    const walker = doc.createTreeWalker(el, 4 /* NodeFilter.SHOW_TEXT */);
    let node: Node | null;
    while ((node = walker.nextNode())) {
        const text = (node.nodeValue ?? "").replace(/\s+/g, " ").trim().toUpperCase();
        if (!text || text.length > 40) continue;
        if (SIDEBAR_HEADINGS.has(text) || text === "ACTIVITY" || text === "COMMUNITY CONTENT") {
            const parent = node.parentElement;
            if (parent && !parent.closest("[" + FALLBACK_ATTR + "]") && isVisible(parent)) return true;
        }
    }
    return false;
}

function enclosingAchievementSection(el: Element): Element {
    if (findAchievementHeading(el)) return el;
    const doc = el.ownerDocument;
    let parent = el.parentElement;
    for (let i = 0; i < 3 && parent; i++, parent = parent.parentElement) {
        if (parent === doc.body || parent === doc.documentElement) break;
        if (containsOtherSections(parent)) break;
        if (findAchievementHeading(parent)) return parent;
    }
    return el;
}

/** Locate the heading belonging to this native section, including deeply nested Steam layouts. */
function settingsHeadingFor(doc: Document, native: Element): { heading: Element; scope: Element } | undefined {
    const inside = findAchievementHeading(native);
    if (inside) return { heading: inside, scope: native };
    let branch: Element = native;
    let parent = native.parentElement;
    for (let i = 0; i < 12 && parent; i++, branch = parent, parent = parent.parentElement) {
        if (parent === doc.body || parent === doc.documentElement) break;
        if (!containsOtherSections(parent)) {
            const heading = findAchievementHeading(parent);
            if (heading) return { heading, scope: parent };
            continue;
        }
        // The parent spans several library sections (or contains a label such as "DLC").
        // Only accept a heading immediately preceding this branch; never borrow another section's heading.
        for (let sib = branch.previousElementSibling; sib; sib = sib.previousElementSibling) {
            if (sib.closest("[" + FALLBACK_ATTR + "], [data-la-settings-btn]") || !isVisible(sib)) continue;
            if (containsOtherSections(sib)) break;
            const heading = findAchievementHeading(sib);
            if (heading) return { heading, scope: parent };
            break;
        }
    }
    return undefined;
}

type SectionKind = "social" | "achievements" | "other";
type SectionLabel = { el: Element; kind: SectionKind; text: string };
const SOCIAL_HEADINGS = new Set([
    "FRIENDS WHO PLAY", "ACTIVITY", "ACTIVITIES", "FRIEND ACTIVITY",
    "FRIENDS ACTIVITY", "FRIENDS' ACTIVITY", "RECENT ACTIVITY", "YOUR ACTIVITY",
    "COMMUNITY ACTIVITY", "COMMUNITY CONTENT",
]);
const SOCIAL_CLASS = /ActivityFeed|ActivityItem|ActivityEntry|ActivityList|ActivityContainer|ActivityStory|ActivityEvent|AppActivity|FriendsActivity|FriendActivity|FriendsWhoPlay|FeedItem|CommunityFeed|NewsFeed|FriendAchievementFooter/;
const OWN_UI = "[" + FALLBACK_ATTR + "], [data-la-settings-btn]";

function normalizedText(text: string | null | undefined): string {
    return (text ?? "").split(" ").join(" ").replace(/\s+/g, " ").trim();
}

function sectionKind(text: string): SectionKind | undefined {
    if (!text || text.length > 100) return undefined;
    const normal = normalizedText(text).toUpperCase();
    if (normal === "ACHIEVEMENTS") return "achievements";
    const base = normal.replace(/[ ]*(?:[(][0-9]+[)]|[0-9]+|:)$/, "").trim();
    if (SOCIAL_HEADINGS.has(normal) || SOCIAL_HEADINGS.has(base)) return "social";
    if (SIDEBAR_HEADINGS.has(normal) || SIDEBAR_HEADINGS.has(base)) return "other";
    return undefined;
}

function isAchievementClass(el: Element): boolean {
    return hasClassPart(el, "AchievementList") || hasClassPart(el, "AchievementsSection") ||
        hasClassPart(el, "AchievementsContainer");
}

/** Per-scan context keeps DOM detection free of stale state after Steam re-renders. */
class NativeSectionContext {
    private labelsCache = new Map<Element, SectionLabel[]>();
    private socialClasses = new Set<string>();

    constructor(private doc: Document) {
        const maps = (globalThis as any).MILLENNIUM_API?.classMapList;
        if (Array.isArray(maps)) {
            for (const m of maps) {
                if (!m || typeof m !== "object") continue;
                for (const k of Object.keys(m)) {
                    if (SOCIAL_CLASS.test(k) && typeof m[k] === "string") {
                        for (const t of m[k].split(/\s+/)) if (t) this.socialClasses.add(t);
                    }
                }
            }
        }
    }

    labels(root: Element): SectionLabel[] {
        const cached = this.labelsCache.get(root);
        if (cached) return cached;
        const labels: SectionLabel[] = [];
        const walker = this.doc.createTreeWalker(root, 4 /* NodeFilter.SHOW_TEXT */);
        let node: Node | null;
        while ((node = walker.nextNode())) {
            const el = node.parentElement;
            if (!el || el.closest(OWN_UI + ", script, style, textarea, input, select, [contenteditable='true']")) continue;
            const text = normalizedText(node.nodeValue);
            if (!text) continue;
            let kind = sectionKind(text);
            let label = el;
            if (!kind) {
                const own = normalizedText(el.textContent);
                kind = sectionKind(own);
                const parent = el.parentElement;
                if (!kind && parent && (parent === root || root.contains(parent)) && parent !== this.doc.body) {
                    const combined = parent.textContent ?? "";
                    if (combined.length <= 100) {
                        kind = sectionKind(combined);
                        if (kind) label = parent;
                    }
                }
            }
            if (kind && !labels.some((l) => l.el === label) && isVisible(label)) {
                labels.push({ el: label, kind, text: normalizedText(label.textContent).toUpperCase() });
            }
        }
        this.labelsCache.set(root, labels);
        return labels;
    }

    private standalone(el: Element): SectionLabel | undefined {
        const labels = this.labels(el);
        if (labels.length !== 1) return undefined;
        const label = labels[0];
        const text = normalizedText(el.textContent).toUpperCase();
        if (text === label.text || sectionKind(text) === label.kind) return label;
        if (text.startsWith(label.text)) {
            const rest = text.slice(label.text.length).trim();
            if (/^(?:VIEW ALL|SEE ALL|SEE MORE|VIEW MORE|ALL|FILTER|[0-9]+|[0-9 ]+FRIENDS?)?$/.test(rest)) return label;
        }
        return undefined;
    }

    /** A wrapped section sits beside other complete sections in the same vertical column. */
    private dedicated(container: Element): boolean {
        const parent = container.parentElement;
        if (!parent || parent === this.doc.body || parent === this.doc.documentElement) return false;
        const r = container.getBoundingClientRect();
        for (const sib of Array.from(parent.children)) {
            if (sib === container || sib.closest(OWN_UI) || !isVisible(sib)) continue;
            const labels = this.labels(sib);
            if (!labels.length || this.standalone(sib)) continue;
            const s = sib.getBoundingClientRect();
            if (Math.abs(s.left - r.left) <= 48 && (s.top >= r.bottom - 8 || s.bottom <= r.top + 8)) return true;
        }
        return false;
    }

    private socialCache = new Map<Element, boolean>();

    social(el: Element): boolean {
        const cached = this.socialCache.get(el);
        if (cached !== undefined) return cached;
        const result = this.detectSocial(el);
        this.socialCache.set(el, result);
        return result;
    }

    private detectSocial(el: Element): boolean {
        for (let cur: Element | null = el; cur && cur !== this.doc.body && cur !== this.doc.documentElement; cur = cur.parentElement) {
            const cn = typeof cur.className === "string" ? cur.className : "";
            if (cur.getAttribute("role") === "feed" || cn.split(/\s+/).some((t) => SOCIAL_CLASS.test(t) || this.socialClasses.has(t))) return true;
        }
        let branch = el;
        let parent = branch.parentElement;
        while (parent && parent !== this.doc.body && parent !== this.doc.documentElement) {
            let previous: Element | undefined;
            for (let sib = branch.previousElementSibling; sib; sib = sib.previousElementSibling) {
                if (sib.closest(OWN_UI) || !isVisible(sib)) continue;
                if (this.labels(sib).length) {
                    previous = sib;
                    break;
                }
            }
            if (previous) {
                const labels = this.labels(previous);
                const last = labels[labels.length - 1];
                if (last.kind === "social") {
                    const header = this.standalone(previous);
                    if (header) {
                        // A new Achievements heading at the same level starts a flat native section,
                        // unless the surrounding container is itself a dedicated social section.
                        const startsAchievements = this.standalone(branch)?.kind === "achievements";
                        if (!startsAchievements) return true;
                    }
                }
                const own = this.labels(parent);
                if (own.length && own[0].kind === "social" && this.dedicated(parent)) {
                    const distinctSidebar = own.some((l) => l.kind === "other");
                    if (!distinctSidebar) return true;
                }
            }
            branch = parent;
            parent = parent.parentElement;
        }
        return false;
    }

    heading(el: Element): boolean {
        return isAchievementHeading(el) &&
            !el.closest("[role='tab'], [role='tablist'], [data-la-settings-modal]") &&
            !this.social(el);
    }

    /** The heading must precede the content, without another section between them. */
    owns(heading: Element, content: Element): boolean {
        if (heading.contains(content)) return true;
        if (!(heading.compareDocumentPosition(content) & 4 /* DOCUMENT_POSITION_FOLLOWING */) && !content.contains(heading)) return false;
        let branch = content;
        while (branch.parentElement && !branch.parentElement.contains(heading)) {
            for (let sib = branch.previousElementSibling; sib; sib = sib.previousElementSibling) {
                if (sib.closest(OWN_UI) || !isVisible(sib)) continue;
                if (this.labels(sib).length) return false;
            }
            branch = branch.parentElement;
        }
        if (content.contains(heading)) return true;
        for (let sib = branch.previousElementSibling; sib; sib = sib.previousElementSibling) {
            if (sib === heading || sib.contains(heading)) {
                // The heading's branch may be a wrapper holding only that heading.
                return true;
            }
            if (sib.closest(OWN_UI) || !isVisible(sib)) continue;
            if (this.labels(sib).length) return false;
        }
        // Support a wrapped heading that shares a branch with preceding content only when
        // both are inside the same container and no intervening section was found.
        return !!branch.parentElement?.contains(heading);
    }

    /** Progress or a recognizable achievement list after the heading. */
    content(root: Element, heading: Element, allowPlainIcons: boolean): boolean {
        const usable = (el: Element): boolean =>
            !el.closest(OWN_UI) && isVisible(el) && !this.social(el) &&
            el !== heading && !el.contains(heading) && this.owns(heading, el);

        // Root may itself be the icon-bearing content.
        if (root.tagName === "IMG" && usable(root)) return allowPlainIcons;

        for (const el of [root, ...Array.from(root.querySelectorAll("*"))]) {
            if (el.closest(OWN_UI)) continue;
            const tag = el.tagName;
            if (tag === "IMG") {
                if (allowPlainIcons && usable(el)) return true;
                continue;
            }
            const listClass = isAchievementClass(el) || hasClassPart(el, "AchievementProgress");
            const progressBar = tag === "PROGRESS" || el.getAttribute("role") === "progressbar";
            const raw = el.textContent ?? "";
            const text = raw.length <= 160 ? normalizedText(raw) : "";
            const progress = !!text && (
                /(?:^|[^0-9/])[0-9][0-9,]*[ ]*[/][ ]*[0-9][0-9,]*(?:$|[^0-9/])/.test(text) ||
                /[0-9](?:[.,][0-9]+)?[ ]*%/.test(text) ||
                /[0-9][0-9,]* of [0-9][0-9,]*/i.test(text) ||
                /^(?:locked|unlocked|hidden|recent|recently unlocked|all|your) achievements$/i.test(text)
            );
            if ((progress || progressBar) && usable(el)) return true;
            if (listClass && usable(el)) {
                for (const img of Array.from(el.querySelectorAll("img"))) {
                    if (usable(img)) return true;
                }
            }
        }
        return false;
    }
}

/** Steam's own Achievements section on the page (not our fallback card). */
function findNativeSection(doc: Document): Element | undefined {
    const ctx = new NativeSectionContext(doc);
    for (const el of Array.from(doc.querySelectorAll("div, section"))) {
        if (el.closest("[" + FALLBACK_ATTR + "]")) continue;
        if (isAchievementClass(el)) {
            if (!isOnScreenVisible(el, doc)) continue;
            const section = enclosingAchievementSection(el);
            if (!isOnScreenVisible(section, doc)) continue;
            const found = settingsHeadingFor(doc, section);
            if (!found || !ctx.heading(found.heading)) continue;
            if (ctx.social(el) || !ctx.owns(found.heading, el)) continue;
            if (ctx.content(section, found.heading, true)) return section;
        }
    }
    // Heading text fallback: a visible "Achievements" heading with achievement content near it.
    for (const el of Array.from(doc.querySelectorAll("div, span, h1, h2, h3, h4, h5, h6"))) {
        if (el.closest(OWN_UI)) continue;
        if (Array.from(el.children).filter((c) => !c.hasAttribute("data-la-settings-btn")).length > 2) continue;
        if (!isAchievementHeading(el) || !isOnScreenVisible(el, doc) || !ctx.heading(el)) continue;
        let box: Element | null = el.parentElement;
        for (let i = 0; i < 4 && box; i++, box = box.parentElement) {
            if (box === doc.body || box === doc.documentElement || containsOtherSections(box)) break;
            if (isOnScreenVisible(box, doc) && ctx.content(box, el, true)) return box;
        }
        // Flat layouts render the heading and its card as siblings within the sidebar.
        let branch: Element = el;
        for (let i = 0; i < 3; i++) {
            let next = branch.nextElementSibling;
            while (next && (next.hasAttribute("data-la-settings-btn") || !isVisible(next))) next = next.nextElementSibling;
            if (next) {
                if (!next.closest("[" + FALLBACK_ATTR + "]") && isOnScreenVisible(next, doc) &&
                    !containsOtherSections(next) && !findAchievementHeading(next) &&
                    ctx.owns(el, next) && ctx.content(next, el, false)) {
                    const parent = branch.parentElement;
                    if (parent && parent !== doc.body && parent !== doc.documentElement) {
                        const candidate = containsOtherSections(parent) ? next : parent;
                        const found = settingsHeadingFor(doc, candidate);
                        if (found && ctx.heading(found.heading)) return candidate;
                    }
                }
                break;
            }
            const parent = branch.parentElement;
            if (!parent || parent === doc.body || parent === doc.documentElement || !isAchievementHeading(parent)) break;
            branch = parent;
        }
    }
    return undefined;
}

const SIDEBAR_HEADINGS = new Set([
    "CONTROLLER",
    "FRIENDS WHO PLAY",
    "ADDITIONAL CONTENT",
    "NOTES",
    "TRADING CARDS",
    "DLC",
    "LINKS",
    "WORKSHOP",
    "SCREENSHOTS",
    "RECORDINGS AND SCREENSHOTS",
]);

function sidebarHeading(text: string): string | undefined {
    if (text.length > 100) return undefined;
    const normal = text.replace(/\s+/g, " ").trim().toUpperCase();
    if (SIDEBAR_HEADINGS.has(normal)) return normal;
    const withoutCount = normal.replace(/\s*(?:\(\d+\)|\d+)$/, "").trim();
    return SIDEBAR_HEADINGS.has(withoutCount) ? withoutCount : undefined;
}

/** Steam's right-hand sidebar, located by its section titles rather than hashed CSS classes. */
function findRightColumnByHeadings(doc: Document): Element | undefined {
    if (!doc.body) return undefined;
    const view = doc.defaultView;
    const headings = new Map<Element, string>();
    const addHeading = (el: Element | null, text: string): void => {
        const title = sidebarHeading(text);
        if (!title || !el || headings.has(el) || !isOnScreenVisible(el, doc)) return;
        if (el.closest("[" + FALLBACK_ATTR + '], [hidden], script, style, textarea, input, select, [contenteditable="true"]')) return;
        headings.set(el, title);
    };
    const walker = doc.createTreeWalker(doc.body, 4 /* NodeFilter.SHOW_TEXT */);
    let node: Node | null;
    while ((node = walker.nextNode())) addHeading(node.parentElement, node.nodeValue ?? "");
    // Steam may split a heading across several spans or add a badge beside it.
    for (const el of Array.from(doc.querySelectorAll("div, span, h1, h2, h3, h4"))) {
        if (el.children.length > 2) continue;
        const text = el.textContent ?? "";
        if (text.length > 100) continue;
        addHeading(el, text);
    }
    if (headings.size === 0) return undefined;

    const isRightSidebar = (column: Element): boolean => {
        if (column === doc.body || column === doc.documentElement || !isVisible(column)) return false;
        const r = column.getBoundingClientRect();
        if (r.width < 120) return false;
        const children = Array.from(column.children).filter(isVisible);

        // Ignore thin dividers, spacers, and decorative overlays.
        const sections = children.filter((c) => {
            const cr = c.getBoundingClientRect();
            if (cr.width < r.width * 0.5 || cr.height <= 8) return false;
            const style = view?.getComputedStyle(c);
            if (style && (style.position === "absolute" || style.position === "fixed") && (c.textContent ?? "").trim() === "") return false;
            return true;
        });
        const knownTitles = titlesIn(column);
        if (sections.length < 1 || (sections.length < 2 && knownTitles.size < 2)) return false;
        for (let i = 0; i < sections.length; i++) {
            const a = sections[i].getBoundingClientRect();
            if (a.left < r.left - 8 || a.right > r.right + 8) return false;
            for (let j = i + 1; j < sections.length; j++) {
                const b = sections[j].getBoundingClientRect();
                const overlap = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
                if (overlap > 8) return false;
            }
        }

        // Find a wider content area to the left, allowing for wrapper elements around the sidebar.
        let branch: Element = column;
        while (branch.parentElement && branch !== doc.body) {
            const parent: Element = branch.parentElement;
            for (const sibling of Array.from(parent.children)) {
                if (sibling === branch || sibling.closest("[" + FALLBACK_ATTR + "]") || !isVisible(sibling)) continue;
                const s = sibling.getBoundingClientRect();
                const verticalOverlap = Math.min(r.bottom, s.bottom) - Math.max(r.top, s.top);
                const toLeft = s.right <= r.left + 48 || s.left + s.width / 2 < r.left;
                if (s.width > r.width && s.left < r.left && toLeft && verticalOverlap > 0) return true;
            }
            branch = parent;
        }
        return false;
    };

    const titlesIn = (column: Element): Set<string> => {
        const titles = new Set<string>();
        for (const [el, title] of headings) if (column.contains(el)) titles.add(title);
        return titles;
    };

    for (const heading of headings.keys()) {
        let section: Element = heading;
        let column = section.parentElement;
        while (column && column !== doc.body && column !== doc.documentElement) {
            const titles = titlesIn(column);
            if (titles.size >= 2) {
                if (isRightSidebar(column)) {
                    // Prefer the outer sidebar when Steam groups some sections in nested wrappers.
                    let outer: Element = column;
                    let parent: Element | null = outer.parentElement;
                    while (parent && parent !== doc.body && parent !== doc.documentElement) {
                        const a = outer.getBoundingClientRect();
                        const b = parent.getBoundingClientRect();
                        if (Math.abs(a.width - b.width) > 32 || Math.abs(a.left - b.left) > 32) break;
                        if (titlesIn(parent).size > titlesIn(outer).size && isRightSidebar(parent)) outer = parent;
                        else if (parent.children.length !== 1) break;
                        parent = parent.parentElement;
                    }
                    return outer;
                }
                // A wrapper may not itself be a suitable container; keep looking at narrow ancestors.
                const parent = column.parentElement;
                if (!parent || parent === doc.body) break;
                const cr = column.getBoundingClientRect();
                const pr = parent.getBoundingClientRect();
                if (cr.width > 0 && pr.width > cr.width + 32) break;
            }
            section = column;
            column = section.parentElement;
        }
    }

    // Secondary fallback: common ancestor of visible sidebar headings on the right side.
    const viewportWidth = view?.innerWidth ?? 1280;
    const rightHeadings = Array.from(headings.entries()).filter(([el]) => el.getBoundingClientRect().left >= viewportWidth * 0.45);
    let bestCommon: Element | undefined;
    let bestCount = 1;
    for (let i = 0; i < rightHeadings.length; i++) {
        for (let j = i + 1; j < rightHeadings.length; j++) {
            if (rightHeadings[i][1] === rightHeadings[j][1]) continue;
            let common: Element | null = rightHeadings[i][0];
            while (common && !common.contains(rightHeadings[j][0])) common = common.parentElement;
            if (!common || common === doc.body || common === doc.documentElement || !isVisible(common)) continue;
            const r = common.getBoundingClientRect();
            if (r.width >= viewportWidth * 0.55) continue;
            // Never use a container that also holds the main column's sections.
            const mainHeadings = Array.from(common.querySelectorAll("div, span, h1, h2, h3, h4")).some((el) => {
                if (el.children.length > 2) return false;
                const text = (el.textContent ?? "").replace(/\s+/g, " ").trim().toUpperCase();
                return (text === "ACTIVITY" || text === "COMMUNITY CONTENT") && isVisible(el);
            });
            if (mainHeadings) continue;
            const count = titlesIn(common).size;
            if (count > bestCount) {
                bestCommon = common;
                bestCount = count;
            }
        }
    }
    if (bestCommon) return bestCommon;

    // A sidebar may show only one of the known headings. Use a full-width section card
    // with sibling cards, without inserting into the heading's own card.
    for (const heading of headings.keys()) {
        let column = heading.parentElement;
        while (column && column !== doc.body && column !== doc.documentElement) {
            if (isRightSidebar(column)) {
                const r = column.getBoundingClientRect();
                const cards = Array.from(column.children).filter((c) => {
                    if (!isVisible(c)) return false;
                    const cr = c.getBoundingClientRect();
                    return cr.width >= r.width * 0.8 && cr.height >= 40 && c.children.length > 0;
                });
                const ownCard = cards.find((c) => c.contains(heading) && c !== heading);
                if (ownCard && cards.length >= 2) {
                    // Require another card that looks like a separate section, not just heading + content.
                    const others = cards.filter((c) => c !== ownCard);
                    const ownChildren = Array.from(ownCard.children);
                    if (ownChildren.length >= 2 && others.some((c) => c.children.length >= 2)) return column;
                }
            }
            column = column.parentElement;
        }
    }
    return undefined;
}

function findRightColumn(doc: Document): Element | undefined {
    const anchored = findRightColumnByHeadings(doc);
    if (anchored) return anchored;
    for (const part of ["RightColumn", "AppDetailsRightColumn", "DetailsColumn"]) {
        for (const el of Array.from(doc.querySelectorAll("div"))) {
            if (!el.closest("[" + FALLBACK_ATTR + "]") && hasClassPart(el, part) && isVisible(el)) return el;
        }
    }
    // Structural: a narrow column on the right half holding "Activity"-style side panels.
    const native = findNativeSection(doc);
    if (native?.parentElement) return native.parentElement;
    const w = doc.defaultView?.innerWidth ?? 1280;
    let best: Element | undefined;
    for (const el of Array.from(doc.querySelectorAll("div"))) {
        if (el.closest("[" + FALLBACK_ATTR + "]")) continue;
        const kids = Array.from(el.children);
        if (kids.length < 2) continue;
        const r = el.getBoundingClientRect();
        if (r.width < 180 || r.width > 520 || r.left < w * 0.5 || r.height < 200) continue;
        if (!best || r.height > best.getBoundingClientRect().height) best = el;
    }
    return best;
}

function esc(s: string): string {
    return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);
}

function fmtDate(sec: number): string {
    if (!sec) return "";
    try {
        return new Date(sec * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
    } catch {
        return "";
    }
}

function renderFallback(card: HTMLElement, appid: number, d: LibraryData): void {
    const total = d.achievements.length;
    const unlocked = d.achievements.filter((a) => a.unlocked).length;
    const pct = total ? Math.round((unlocked / total) * 100) : 0;
    const expanded = card.getAttribute("data-expanded") === "1";
    const sorted = [...d.achievements].sort((a, b) => Number(b.unlocked) - Number(a.unlocked) || (a.order ?? 0) - (b.order ?? 0));
    const tiles = sorted
        .slice(0, 8)
        .map((a) => {
            const src = a.unlocked ? a.icon : a.icon_locked || a.icon;
            return '<div title="' + esc(a.unlocked || !a.hidden ? a.title : "Hidden achievement") + '" style="width:40px;height:40px;border-radius:2px;overflow:hidden;background:#1b2838;flex:0 0 auto;">' +
                (src ? '<img src="' + esc(src) + '" style="width:100%;height:100%;object-fit:cover;' + (a.unlocked ? "" : "opacity:.75;") + '">' : "") + "</div>";
        })
        .join("");
    const rows = sorted
        .map((a) => {
            const src = a.unlocked ? a.icon : a.icon_locked || a.icon;
            const secret = a.hidden && !a.unlocked;
            return (
                '<div style="display:flex;gap:10px;align-items:center;padding:6px 0;border-top:1px solid rgba(255,255,255,.06);">' +
                '<div style="width:48px;height:48px;flex:0 0 auto;background:#1b2838;">' + (src ? '<img src="' + esc(src) + '" style="width:100%;height:100%;object-fit:cover;">' : "") + "</div>" +
                '<div style="min-width:0;flex:1;">' +
                '<div style="color:' + (a.unlocked ? "#fff" : "#8f98a0") + ';font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">' + esc(secret ? "Hidden achievement" : a.title) + "</div>" +
                '<div style="color:#67707b;font-size:12px;">' + esc(secret ? "" : a.description) + "</div>" +
                "</div>" +
                (a.unlocked && a.unlocked_at ? '<div style="color:#67707b;font-size:11px;flex:0 0 auto;">' + esc(fmtDate(a.unlocked_at)) + "</div>" : "") +
                "</div>"
            );
        })
        .join("");
    card.innerHTML =
        '<div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px;">' +
        '<div style="color:#fff;font-size:14px;text-transform:uppercase;letter-spacing:.5px;">Achievements</div>' +
        '<div style="display:flex;align-items:center;gap:8px;"><div style="color:#8f98a0;font-size:12px;">' + unlocked + " / " + total + " · " + pct + '%</div>' +
        '<button type="button" data-la-open-settings data-la-settings-btn="1" title="LegacyAchievements Settings" style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;padding:0;border:none;border-radius:3px;background:rgba(102,192,244,.12);color:#66c0f4;cursor:pointer;">' + GEAR_SVG + "</button></div></div>" +
        '<div style="height:6px;background:#0e141b;border-radius:3px;overflow:hidden;margin-bottom:10px;"><div style="height:100%;width:' + pct + '%;background:linear-gradient(90deg,#417a9b,#66c0f4);"></div></div>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">' + tiles + "</div>" +
        (expanded ? '<div>' + rows + "</div>" : "") +
        '<div data-la-toggle style="cursor:pointer;color:#66c0f4;font-size:12px;margin-top:6px;">' + (expanded ? "Show less" : "View all " + total + " achievements") + "</div>" +
        '<div style="color:#4c5560;font-size:10px;margin-top:6px;">LegacyAchievements · ' + esc(d.source === "bundled" ? "bundled sample" : "local library") + "</div>";
    const toggle = card.querySelector("[data-la-toggle]");
    toggle?.addEventListener("click", () => {
        card.setAttribute("data-expanded", expanded ? "0" : "1");
        renderFallback(card, appid, d);
    });
    const settingsBtn = card.querySelector("[data-la-open-settings]");
    settingsBtn?.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        void openSettingsModal(card.ownerDocument);
    });
}

function removeFallback(appid?: number): void {
    for (const doc of allDocuments()) {
        for (const el of Array.from(doc.querySelectorAll("[" + FALLBACK_ATTR + "]"))) {
            if (appid === undefined || el.getAttribute(FALLBACK_ATTR) === String(appid)) el.remove();
        }
    }
}

function updateFallbackUI(appid: number): void {
    const d = data.get(appid);
    if (!d) return;
    for (const doc of allDocuments()) {
        const native = findNativeSection(doc);
        let existing = doc.querySelector("[" + FALLBACK_ATTR + '="' + appid + '"]') as HTMLElement | null;
        let restoreExpanded = false;
        if (existing && (!existing.isConnected || !isOnScreenVisible(existing, doc))) {
            const hiddenCard = existing;
            restoreExpanded = hiddenCard.getAttribute("data-expanded") === "1";
            settingsDomUpdate(() => hiddenCard.remove());
            existing = null;
        }
        if (native) {
            if (!nativeSeen.has(appid)) {
                log("Steam's native Achievements section is mounted for appid", appid, "(fallback card not needed)");
            }
            nativeSeen.set(appid, Date.now());
            settingsDomUpdate(() => {
                for (const fallback of Array.from(doc.querySelectorAll("[" + FALLBACK_ATTR + "]"))) fallback.remove();
                attachNativeSettingsButton(doc, native, appid);
            });
            continue;
        }
        if (!pageEntered.has(appid)) pageEntered.set(appid, Date.now());
        if (Date.now() - (pageEntered.get(appid) ?? Date.now()) < FALLBACK_DELAY_MS) continue;
        const seen = nativeSeen.get(appid);
        if (seen !== undefined) {
            // Allow brief native re-renders, but recover if Steam removes the native section.
            if (Date.now() - seen < FALLBACK_DELAY_MS) continue;
            nativeSeen.delete(appid);
        }
        const rev = (revisions.get(appid) ?? "") + "|" + d.source;
        if (existing) {
            if (existing.getAttribute("data-rev") !== rev) {
                existing.setAttribute("data-rev", rev);
                renderFallback(existing, appid, d);
            }
            continue;
        }
        const column = findRightColumn(doc);
        if (!column) {
            if (!columnWarned.has(appid)) {
                columnWarned.add(appid);
                warn("native Achievements section not found for appid", appid, "and no right-hand column found for the fallback card");
            }
            continue;
        }
        const card = doc.createElement("div");
        card.setAttribute(FALLBACK_ATTR, String(appid));
        card.setAttribute("data-rev", rev);
        card.setAttribute("data-expanded", restoreExpanded ? "1" : "0");
        card.style.cssText = "background:rgba(0,0,0,.2);padding:14px 16px;margin:0 0 16px 0;border-radius:3px;font-family:inherit;";
        renderFallback(card, appid, d);
        column.insertBefore(card, column.firstChild);
        log("native Achievements section did not mount for appid", appid, "- showing the LegacyAchievements fallback card");
    }
}
const columnWarned = new Set<number>();


// ------------------------------------------------------------------ frontend diagnostics

const FRONTEND_DIAG_INTERVAL_MS = 5000;
const frontendDiagLast = new Map<number, number>();
let frontendDiagTimer: ReturnType<typeof setTimeout> | undefined;
let frontendDiagPending: number | undefined;

function recordFrontendDiag(appid: number): void {
    try {
        if (lastApp !== undefined && lastApp !== appid) return;
        const now = Date.now();
        const previous = frontendDiagLast.get(appid);
        if (previous !== undefined && now >= previous && now - previous < FRONTEND_DIAG_INTERVAL_MS) {
            // Capture the latest state once the throttle expires.
            if (frontendDiagTimer !== undefined && frontendDiagPending === appid) return;
            if (frontendDiagTimer !== undefined) clearTimeout(frontendDiagTimer);
            frontendDiagPending = appid;
            frontendDiagTimer = setTimeout(() => {
                frontendDiagTimer = undefined;
                frontendDiagPending = undefined;
                if (lastApp === appid) recordFrontendDiag(appid);
            }, FRONTEND_DIAG_INTERVAL_MS - (now - previous));
            return;
        }
        frontendDiagLast.set(appid, now);
        const docs = allDocuments();
        const d = data.get(appid);
        let native: Element | undefined;
        let column: Element | undefined;
        let fallbackMounted = false;
        let settingsBtnAttached = false;
        const headingsFound = new Set<string>();
        for (const doc of docs) {
            const n = findNativeSection(doc);
            if (n && !native) native = n;
            const fallback = doc.querySelector("[" + FALLBACK_ATTR + '="' + appid + '"]');
            if (fallback) {
                fallbackMounted = true;
                if (fallback.querySelector("[data-la-settings-btn], [data-la-open-settings]")) settingsBtnAttached = true;
            }
            if (n) {
                const scope = enclosingAchievementSection(n);
                if (scope.querySelector("[data-la-settings-btn]")) settingsBtnAttached = true;
            }
            for (const el of Array.from(doc.querySelectorAll("div, span, h1, h2, h3, h4"))) {
                if (el.children.length > 2) continue;
                const text = el.textContent ?? "";
                if (text.length > 100) continue;
                const title = sidebarHeading(text);
                if (title && !el.closest("[" + FALLBACK_ATTR + "]") && isOnScreenVisible(el, doc)) headingsFound.add(title);
            }
        }
        for (const doc of docs) {
            column = findRightColumn(doc);
            if (column) break;
        }
        const payload = {
            version: VERSION,
            appid,
            supported: supported.has(appid),
            eligibility: verdicts.get(appid) ?? "unknown",
            hasData: !!d,
            dataCount: d?.achievements.length ?? 0,
            nativeFound: !!native,
            nativeClass: native && typeof native.className === "string" ? native.className : "",
            settingsBtnAttached,
            fallbackMounted,
            rightColumnFound: !!column,
            headingsFound: Array.from(headingsFound),
            docsCount: docs.length,
            updatedAt: new Date(now).toISOString(),
        };
        void Promise.resolve(callRecordFrontendDiag({ payload: JSON.stringify(payload) })).catch(() => {
            /* diagnostics must never affect the UI */
        });
    } catch {
        /* diagnostics must never affect the UI */
    }
}

function updateFallback(appid: number): void {
    try {
        updateFallbackUI(appid);
    } finally {
        recordFrontendDiag(appid);
    }
}

// ------------------------------------------------------------------ in-Steam settings UI

const SETTINGS_BTN_ATTR = "data-la-settings-btn";
const SETTINGS_MODAL_ATTR = "data-la-settings-modal";

const GEAR_SVG =
    '<svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" style="display:block;">' +
    '<path d="M19.14 12.94c.04-.31.06-.63.06-.94s-.02-.63-.06-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.49.49 0 0 0-.59-.22l-2.39.96a7.03 7.03 0 0 0-1.62-.94l-.36-2.54a.48.48 0 0 0-.48-.41h-3.84a.48.48 0 0 0-.48.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96a.49.49 0 0 0-.59.22L2.74 8.87a.48.48 0 0 0 .12.61l2.03 1.58c-.04.31-.06.63-.06.94s.02.63.06.94l-2.03 1.58a.49.49 0 0 0-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.37 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.48-.41l.36-2.54c.59-.24 1.13-.57 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32a.49.49 0 0 0-.12-.61l-2.01-1.58zM12 15.6A3.6 3.6 0 1 1 12 8.4a3.6 3.6 0 0 1 0 7.2z"/>' +
    "</svg>";

function statusBadgeHtml(s: PluginSettings | undefined): string {
    if (!s || !s.ok) {
        return '<span style="display:inline-flex;align-items:center;gap:6px;color:#8f98a0;font-size:12px;"><span style="width:8px;height:8px;border-radius:50%;background:#67707b;display:inline-block;"></span>Status unavailable</span>';
    }
    if (s.watcher_running && s.configured) {
        return '<span style="display:inline-flex;align-items:center;gap:6px;color:#a4d007;font-size:12px;font-weight:600;"><span style="width:8px;height:8px;border-radius:50%;background:#a4d007;display:inline-block;box-shadow:0 0 6px #a4d007;"></span>Running' +
            (s.watcher_pid ? " (PID " + esc(String(s.watcher_pid)) + ")" : "") + "</span>";
    }
    if (!s.configured) {
        return '<span style="display:inline-flex;align-items:center;gap:6px;color:#f5b041;font-size:12px;font-weight:600;"><span style="width:8px;height:8px;border-radius:50%;background:#f5b041;display:inline-block;"></span>' +
            (s.watcher_running ? "Running · Not configured" : "Not configured") + "</span>";
    }
    return '<span style="display:inline-flex;align-items:center;gap:6px;color:#e06c75;font-size:12px;font-weight:600;"><span style="width:8px;height:8px;border-radius:50%;background:#e06c75;display:inline-block;"></span>Stopped</span>';
}

function closeSettingsModal(doc: Document): void {
    doc.querySelector("[" + SETTINGS_MODAL_ATTR + "]")?.remove();
}

async function openSettingsModal(doc: Document): Promise<void> {
    closeSettingsModal(doc);

    const overlay = doc.createElement("div");
    overlay.setAttribute(SETTINGS_MODAL_ATTR, "1");
    overlay.style.cssText =
        "position:fixed;inset:0;z-index:99999;background:rgba(10,14,20,.78);display:flex;align-items:center;justify-content:center;font-family:inherit;";

    const modal = doc.createElement("div");
    modal.style.cssText =
        "width:460px;max-width:92vw;max-height:88vh;overflow-y:auto;background:#1b2838;color:#c7d5e0;border:1px solid rgba(102,192,244,.3);border-radius:4px;box-shadow:0 16px 48px rgba(0,0,0,.65);padding:20px 22px;";

    overlay.appendChild(modal);
    overlay.addEventListener("click", (ev) => {
        if (ev.target === overlay) closeSettingsModal(doc);
    });
    const onKey = (ev: KeyboardEvent) => {
        if (ev.key === "Escape") {
            closeSettingsModal(doc);
            doc.removeEventListener("keydown", onKey);
        }
    };
    doc.addEventListener("keydown", onKey);
    doc.body?.appendChild(overlay);

    let settings: PluginSettings | undefined = await parseBackend<PluginSettings>(await callGetSettings());
    let notice = "";
    let noticeOk = true;

    const render = () => {
        const s = settings;
        const apiPlaceholder = s?.has_api_token
            ? "Saved (" + (s.api_token_masked || "••••••••") + ") — leave blank to keep"
            : "Paste your API token from LegacyAchievements";
        const bypassPlaceholder = s?.has_bypass_token
            ? "Saved (" + (s.bypass_token_masked || "••••••••") + ") — leave blank to keep"
            : "Optional — only needed for preview deployments";
        const logs = (s?.last_log_lines ?? []).join("\n");

        modal.innerHTML =
            '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">' +
            '<div><div style="color:#fff;font-size:16px;font-weight:600;letter-spacing:.3px;">LegacyAchievements Settings</div>' +
            '<div style="color:#8f98a0;font-size:11px;margin-top:2px;">All-in-One Plugin v' + esc(VERSION) + " · " + esc(String(s?.supported_count ?? supported.size)) + " supported games</div></div>" +
            '<button type="button" data-la-close style="background:transparent;border:none;color:#8f98a0;font-size:20px;line-height:1;cursor:pointer;padding:2px 6px;">×</button>' +
            "</div>" +
            '<div style="display:flex;justify-content:space-between;align-items:center;background:#141d29;padding:10px 12px;border-radius:3px;margin-bottom:14px;">' +
            '<div><div style="color:#8f98a0;font-size:10px;text-transform:uppercase;letter-spacing:.6px;margin-bottom:2px;">Watcher Status</div>' +
            statusBadgeHtml(s) + "</div>" +
            '<div style="display:flex;gap:6px;">' +
            '<button type="button" data-la-sync style="background:#2a475e;color:#66c0f4;border:none;border-radius:2px;padding:6px 10px;font-size:12px;cursor:pointer;">Sync Now</button>' +
            '<button type="button" data-la-restart style="background:#2a475e;color:#c7d5e0;border:none;border-radius:2px;padding:6px 10px;font-size:12px;cursor:pointer;">Restart</button>' +
            (s?.watcher_running
                ? '<button type="button" data-la-stop style="background:rgba(224,108,117,.18);color:#e06c75;border:none;border-radius:2px;padding:6px 9px;font-size:12px;cursor:pointer;">Stop</button>'
                : "") +
            "</div></div>" +
            (notice
                ? '<div style="margin-bottom:12px;padding:8px 10px;border-radius:3px;font-size:12px;background:' +
                  (noticeOk ? "rgba(164,208,7,.14);color:#a4d007;border:1px solid rgba(164,208,7,.3);" : "rgba(224,108,117,.14);color:#e06c75;border:1px solid rgba(224,108,117,.3);") +
                  '">' + esc(notice) + "</div>"
                : "") +
            '<div style="display:flex;flex-direction:column;gap:10px;">' +
            '<label style="display:block;"><div style="font-size:11px;color:#8f98a0;margin-bottom:4px;">LegacyAchievements Username <span style="color:#67707b;">(optional override)</span></div>' +
            '<input data-la-username type="text" value="' + esc(s?.username ?? "") + '" style="width:100%;box-sizing:border-box;background:#101822;color:#fff;border:1px solid #2a475e;border-radius:2px;padding:7px 9px;font-size:13px;" /></label>' +
            '<label style="display:block;"><div style="font-size:11px;color:#8f98a0;margin-bottom:4px;">API Token <span style="color:#67707b;">(optional, to upload unlocks to your website profile)</span></div>' +
            '<input data-la-token type="password" placeholder="' + esc(apiPlaceholder) + '" style="width:100%;box-sizing:border-box;background:#101822;color:#fff;border:1px solid #2a475e;border-radius:2px;padding:7px 9px;font-size:13px;" /></label>' +
            '<label style="display:block;"><div style="font-size:11px;color:#8f98a0;margin-bottom:4px;">Preview Bypass Token <span style="color:#67707b;">(optional)</span></div>' +
            '<input data-la-bypass type="password" placeholder="' + esc(bypassPlaceholder) + '" style="width:100%;box-sizing:border-box;background:#101822;color:#fff;border:1px solid #2a475e;border-radius:2px;padding:7px 9px;font-size:13px;" /></label>' +
            '<label style="display:block;"><div style="font-size:11px;color:#8f98a0;margin-bottom:4px;">Site URL</div>' +
            '<input data-la-url type="text" value="' + esc(s?.site_url ?? "https://legacyachievements.vercel.app") + '" style="width:100%;box-sizing:border-box;background:#101822;color:#c7d5e0;border:1px solid #2a475e;border-radius:2px;padding:7px 9px;font-size:12px;" /></label>' +
            '<label style="display:flex;align-items:center;gap:8px;font-size:12px;color:#c7d5e0;cursor:pointer;margin-top:2px;">' +
            '<input data-la-autostart type="checkbox"' + (s?.auto_start !== false ? " checked" : "") + ' /> Auto-start watcher silently when Steam opens</label>' +
            '<label style="display:flex;align-items:center;gap:8px;font-size:12px;color:#c7d5e0;cursor:pointer;margin-top:2px;">' +
            '<input data-la-autoupdate type="checkbox"' + (s?.auto_update !== false ? " checked" : "") + ' /> Automatically check for and install updates when Steam starts</label>' +
            (s?.update_restart_required && s?.update_message
                ? '<div style="font-size:11px;color:#a4d007;">' + esc(s.update_message) + '</div>'
                : "") +
            "</div>" +
            '<div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px;">' +
            '<button type="button" data-la-cancel style="background:#2a3542;color:#c7d5e0;border:none;border-radius:2px;padding:8px 14px;font-size:13px;cursor:pointer;">Close</button>' +
            '<button type="button" data-la-save style="background:linear-gradient(90deg,#47bfff,#1a44c2);color:#fff;border:none;border-radius:2px;padding:8px 16px;font-size:13px;font-weight:600;cursor:pointer;">Save</button>' +
            "</div>" +
            '<details style="margin-top:14px;border-top:1px solid rgba(255,255,255,.08);padding-top:10px;">' +
            '<summary style="cursor:pointer;color:#8f98a0;font-size:11px;">Recent Watcher Log</summary>' +
            '<pre style="margin:8px 0 0;padding:8px;background:#0e141b;color:#8f98a0;font-size:10px;line-height:1.4;max-height:130px;overflow:auto;border-radius:2px;white-space:pre-wrap;word-break:break-word;">' +
            esc(logs || "(No watcher log entries yet)") + "</pre></details>";

        modal.querySelector("[data-la-close]")?.addEventListener("click", () => closeSettingsModal(doc));
        modal.querySelector("[data-la-cancel]")?.addEventListener("click", () => closeSettingsModal(doc));

        modal.querySelector("[data-la-save]")?.addEventListener("click", async () => {
            const username = (modal.querySelector("[data-la-username]") as HTMLInputElement | null)?.value.trim() ?? "";
            const api_token = (modal.querySelector("[data-la-token]") as HTMLInputElement | null)?.value.trim() ?? "";
            const vercel_bypass_token = (modal.querySelector("[data-la-bypass]") as HTMLInputElement | null)?.value.trim() ?? "";
            const site_url = (modal.querySelector("[data-la-url]") as HTMLInputElement | null)?.value.trim() ?? "";
            const auto_start = (modal.querySelector("[data-la-autostart]") as HTMLInputElement | null)?.checked ?? true;

            const updateBox = modal.querySelector("[data-la-autoupdate]") as HTMLInputElement | null;
            const payload = JSON.stringify({
                username, api_token, vercel_bypass_token, site_url, auto_start,
                ...(updateBox ? { auto_update: updateBox.checked } : {}),
            });
            const res = await parseBackend<PluginSettings>(await callSaveSettings({ payload }));
            if (res?.ok) {
                settings = res;
                notice = "Settings saved and watcher restarted.";
                noticeOk = true;
                await loadSupported();
                if (lastApp !== undefined && supported.has(lastApp)) {
                    await refreshData(lastApp, true);
                    applyApp(lastApp);
                }
            } else {
                notice = res?.error || "Could not save settings.";
                noticeOk = false;
            }
            render();
        });

        modal.querySelector("[data-la-sync]")?.addEventListener("click", async () => {
            notice = "Syncing catalogs and rarity from LegacyAchievements...";
            noticeOk = true;
            render();
            await parseBackend<PluginSettings>(await callSyncNow());
            await new Promise((r) => setTimeout(r, 1500));
            await loadSupported();
            if (lastApp !== undefined && supported.has(lastApp)) {
                await refreshData(lastApp, true);
                applyApp(lastApp);
            }
            settings = await parseBackend<PluginSettings>(await callGetSettings());
            notice = "Catalog sync triggered (" + supported.size + " games supported).";
            noticeOk = true;
            render();
        });

        modal.querySelector("[data-la-restart]")?.addEventListener("click", async () => {
            settings = await parseBackend<PluginSettings>(await callRestartWatcher());
            notice = settings?.ok ? "Watcher restarted." : "Could not restart watcher.";
            noticeOk = !!settings?.ok;
            render();
        });

        modal.querySelector("[data-la-stop]")?.addEventListener("click", async () => {
            settings = await parseBackend<PluginSettings>(await callStopWatcher());
            notice = "Watcher stopped.";
            noticeOk = true;
            render();
        });
    };

    render();
}

interface SettingsPlacement {
    parent: Element;
    next: Node | null;
}

const settingsAnchors = new WeakMap<Element, { heading: Element; native: Element; alternate: boolean }>();

function nativeSettingsButtons(doc: Document): HTMLElement[] {
    return Array.from(doc.querySelectorAll<HTMLElement>("[" + SETTINGS_BTN_ATTR + "]"))
        .filter((btn) => !btn.closest("[" + FALLBACK_ATTR + "]"));
}

function removeNativeSettingsButtons(doc?: Document): void {
    for (const d of doc ? [doc] : allDocuments()) {
        for (const btn of nativeSettingsButtons(d)) btn.remove();
    }
}

function stackedLayout(el: Element): boolean {
    const style = el.ownerDocument.defaultView?.getComputedStyle(el);
    if (!style) return false;
    return (style.display.includes("flex") && style.flexDirection.startsWith("column")) || style.display.includes("grid");
}

/** Keep the gear on the same line as the heading, including vertical flex and grid sections. */
function settingsPlacement(heading: Element): SettingsPlacement {
    let h = heading;
    while (true) {
        const child = Array.from(h.children).find((c) => isAchievementHeading(c) && isVisible(c));
        if (!child) break;
        const parent = h.parentElement;
        const style = h.ownerDocument.defaultView?.getComputedStyle(h);
        const block = !!style && ["block", "flex", "grid", "list-item", "flow-root"].includes(style.display);
        if (!parent || block || stackedLayout(parent) || parent === h.ownerDocument.body) {
            h = child;
            continue;
        }
        break;
    }

    const parent = h.parentElement;
    const view = h.ownerDocument.defaultView;
    const style = view?.getComputedStyle(h);
    const ownText = Array.from(h.childNodes).find((n) => n.nodeType === 3 && /achievements/i.test(n.nodeValue ?? ""));
    if (ownText && (h.querySelector("img") || hasClassPart(h, "AchievementsSection") || hasClassPart(h, "AchievementList") || hasClassPart(h, "AchievementsContainer"))) {
        let next = ownText.nextSibling;
        while (next && next.nodeType === 1 && (next as Element).hasAttribute(SETTINGS_BTN_ATTR)) next = next.nextSibling;
        return { parent: h, next };
    }

    // A block heading puts a following sibling on the next line. Put the gear inside
    // that heading instead, directly after its label.
    const blockHeading = !!style && ["block", "list-item", "flow-root"].includes(style.display);
    const rowHeading = !!style && (style.display === "flex" || style.display === "inline-flex") && !style.flexDirection.startsWith("column");
    if (!parent || parent === h.ownerDocument.body || parent === h.ownerDocument.documentElement ||
        stackedLayout(parent) || blockHeading || rowHeading) {
        if (!h.querySelector("img, [" + FALLBACK_ATTR + "]") && isAchievementHeading(h) && !stackedLayout(h)) {
            return { parent: h, next: null };
        }
    }
    if (!parent) return { parent: h, next: null };
    let next = h.nextSibling;
    while (next && next.nodeType === 1 && (next as Element).hasAttribute(SETTINGS_BTN_ATTR)) next = next.nextSibling;
    return { parent, next };
}

function settingsButtonClipped(btn: HTMLElement, scope: Element): boolean {
    const r = btn.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return true;
    const view = btn.ownerDocument.defaultView;
    let cur: Element | null = btn;
    while (cur) {
        const style = view?.getComputedStyle(cur);
        if (style) {
            if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") return true;
            if (cur === btn && (style.opacity === "0" || btn.hidden)) return true;
            // Scroll containers naturally clip content as the user scrolls; only fixed clipping
            // inside the Achievements section should move the button.
            if (cur !== btn && /(hidden|clip)/.test(style.overflowX + " " + style.overflowY)) {
                const c = cur.getBoundingClientRect();
                const overlapW = Math.min(r.right, c.right) - Math.max(r.left, c.left);
                const overlapH = Math.min(r.bottom, c.bottom) - Math.max(r.top, c.top);
                if (overlapW < Math.min(r.width, 4) || overlapH < Math.min(r.height, 4)) return true;
            }
        }
        if (cur === scope) break;
        cur = cur.parentElement;
        if (cur && !scope.contains(cur)) break;
    }
    return false;
}

function placementContains(btn: HTMLElement, placement: SettingsPlacement): boolean {
    if (btn.parentElement !== placement.parent) return false;
    let next = btn.nextSibling;
    while (next && next.nodeType === 1 && (next as Element).hasAttribute(SETTINGS_BTN_ATTR)) next = next.nextSibling;
    if (placement.next === null) {
        // Other Steam nodes may follow a button appended to a heading; it is still beside the label.
        return true;
    }
    return next === placement.next;
}

function attachNativeSettingsButton(doc: Document, native: Element, appid: number): void {
    settingsDomUpdate(() => attachNativeSettingsButtonNow(doc, native, appid));
}

function attachNativeSettingsButtonNow(doc: Document, native: Element, appid: number): void {
    const found = settingsHeadingFor(doc, native);
    if (!found) return;
    const { heading, scope } = found;
    const placement = settingsPlacement(heading);
    const existing = nativeSettingsButtons(doc);

    let keep: HTMLElement | undefined;
    for (const btn of existing) {
        const anchor = settingsAnchors.get(btn);
        const usable = btn.isConnected && !!btn.querySelector("svg") && !btn.hidden &&
            btn.style.display !== "none" && btn.style.visibility !== "hidden" && btn.style.opacity !== "0";
        if (!usable) continue;
        const alternate = !!anchor?.alternate && anchor.heading === heading &&
            (scope.contains(btn) || heading.parentElement === btn.parentElement);
        if (alternate || placementContains(btn, placement)) {
            keep = btn;
            break;
        }
    }

    for (const btn of existing) if (btn !== keep) btn.remove();

    if (keep) {
        if (keep.getAttribute("data-appid") !== String(appid)) keep.setAttribute("data-appid", String(appid));
        const previous = settingsAnchors.get(keep);
        settingsAnchors.set(keep, { heading, native, alternate: !!previous?.alternate && previous.heading === heading });
        if (!settingsButtonClipped(keep, scope)) return;
        // Do not churn the DOM if this exact layout was already checked and had no better position.
        const signature = clippingSignature(keep);
        if (unresolvedClipping.get(keep) === signature) return;
        keep.remove();
    }

    const btn = doc.createElement("button");
    btn.type = "button";
    btn.setAttribute(SETTINGS_BTN_ATTR, "1");
    btn.setAttribute("data-appid", String(appid));
    btn.title = "LegacyAchievements Settings";
    btn.setAttribute("aria-label", "LegacyAchievements Settings");
    btn.style.cssText =
        "display:inline-flex;align-items:center;justify-content:center;flex:0 0 auto;width:22px;height:22px;margin-left:8px;padding:0;border:none;border-radius:3px;background:rgba(102,192,244,.12);color:#66c0f4;cursor:pointer;vertical-align:middle;opacity:.85;";
    btn.innerHTML = GEAR_SVG;
    btn.addEventListener("mouseenter", () => { btn.style.opacity = "1"; btn.style.background = "rgba(102,192,244,.24)"; });
    btn.addEventListener("mouseleave", () => { btn.style.opacity = ".85"; btn.style.background = "rgba(102,192,244,.12)"; });
    btn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        void openSettingsModal(doc);
    });
    placement.parent.insertBefore(btn, placement.next);
    settingsAnchors.set(btn, { heading, native, alternate: false });

    if (settingsButtonClipped(btn, scope)) {
        // Try progressively outer positions beside the heading without changing Steam's own styles.
        let branch: Element = heading;
        while (branch.parentElement && branch !== doc.body) {
            const parent: Element = branch.parentElement;
            if (parent === doc.body || parent === doc.documentElement) break;
            if (parent !== placement.parent && !stackedLayout(parent)) {
                parent.insertBefore(btn, branch.nextSibling);
                if (!settingsButtonClipped(btn, scope.contains(parent) ? scope : parent)) {
                    settingsAnchors.set(btn, { heading, native, alternate: true });
                    return;
                }
            }
            if (parent === scope || containsOtherSections(parent)) break;
            branch = parent;
        }
        placement.parent.insertBefore(btn, placement.next);
        unresolvedClipping.set(btn, clippingSignature(btn));
    }
}

const unresolvedClipping = new WeakMap<Element, string>();

function clippingSignature(btn: HTMLElement): string {
    const parts: string[] = [];
    let cur: Element | null = btn;
    for (let i = 0; cur && i < 5; i++, cur = cur.parentElement) {
        const r = cur.getBoundingClientRect();
        parts.push(Math.round(r.width) + "x" + Math.round(r.height));
    }
    return parts.join(",");
}

// ------------------------------------------------------------------ settings button DOM watcher

interface SettingsWatcher {
    observer: MutationObserver;
    listener: (ev: Event) => void;
}

const settingsWatchers = new Map<Document, SettingsWatcher>();
let watchedSettingsApp: number | undefined;
let settingsCheckTimer: ReturnType<typeof setTimeout> | undefined;
let settingsDomDepth = 0;
let settingsBurstStart = 0;
let settingsBurstCount = 0;
let settingsMonitor: ReturnType<typeof setInterval> | undefined;

function settingsUiReady(appid: number): boolean {
    return supported.has(appid) && data.has(appid) && applied.has(appid) && verdicts.get(appid) === "eligible";
}

function ownedSettingsNode(node: Node | null): boolean {
    if (!node) return false;
    const el = node.nodeType === 1 ? node as Element : node.parentElement;
    return !!el?.closest("[" + SETTINGS_BTN_ATTR + "], [" + FALLBACK_ATTR + "], [" + SETTINGS_MODAL_ATTR + "]");
}

function relevantSettingsMutation(record: MutationRecord): boolean {
    if (record.type === "attributes" && record.target.nodeType === 1 &&
        (record.target as Element).hasAttribute(SETTINGS_BTN_ATTR) &&
        !(record.target as Element).closest("[" + FALLBACK_ATTR + "]")) return true;
    if (record.type === "attributes" && record.target.nodeType === 1 &&
        (record.target as Element).hasAttribute(FALLBACK_ATTR)) return true;
    if (ownedSettingsNode(record.target)) return false;
    return true;
}

/** Discard only records produced by our own synchronous DOM writes. */
function settingsDomUpdate<T>(fn: () => T): T {
    if (settingsDomDepth > 0) return fn();
    let external = false;
    for (const w of settingsWatchers.values()) {
        if (w.observer.takeRecords().some(relevantSettingsMutation)) external = true;
    }
    settingsDomDepth++;
    try {
        return fn();
    } finally {
        settingsDomDepth--;
        for (const w of settingsWatchers.values()) w.observer.takeRecords();
        if (external) queueSettingsCheck(30);
    }
}

function stopSettingsWatcher(removeButtons = true): void {
    for (const [doc, w] of settingsWatchers) {
        w.observer.disconnect();
        for (const type of ["scroll", "animationend", "animationcancel", "transitionend", "load"]) {
            doc.removeEventListener(type, w.listener, true);
        }
    }
    settingsWatchers.clear();
    if (settingsCheckTimer !== undefined) clearTimeout(settingsCheckTimer);
    settingsCheckTimer = undefined;
    watchedSettingsApp = undefined;
    if (removeButtons) removeNativeSettingsButtons();
}

function queueSettingsCheck(delay = 0): void {
    if (settingsCheckTimer !== undefined || watchedSettingsApp === undefined) return;
    const now = Date.now();
    if (now - settingsBurstStart >= 1000 || now < settingsBurstStart) {
        settingsBurstStart = now;
        settingsBurstCount = 0;
    }
    settingsBurstCount++;
    const wait = settingsBurstCount > 15 ? Math.max(delay, 500) : delay;
    settingsCheckTimer = setTimeout(() => {
        settingsCheckTimer = undefined;
        try {
            monitorSettingsPage(false);
        } catch (e) {
            error("settings button check failed:", e);
        }
    }, wait);
}

function healthySettingsButton(doc: Document, appid: number): boolean {
    const buttons = nativeSettingsButtons(doc);
    if (buttons.length !== 1 || doc.querySelector("[" + FALLBACK_ATTR + "]")) return false;
    const btn = buttons[0];
    const anchor = settingsAnchors.get(btn);
    if (!anchor || btn.getAttribute("data-appid") !== String(appid)) return false;
    const { heading, native } = anchor;
    if (!heading.isConnected || !native.isConnected || !isAchievementHeading(heading)) return false;
    if (!btn.querySelector("svg") || btn.hidden || btn.style.display === "none" || btn.style.visibility === "hidden" || btn.style.opacity === "0") return false;
    if (!isOnScreenVisible(heading, doc) || !isOnScreenVisible(native, doc)) return false;
    if (!anchor.alternate && !placementContains(btn, settingsPlacement(heading))) return false;
    if (!settingsButtonClipped(btn, settingsHeadingFor(doc, native)?.scope ?? native)) return true;
    return unresolvedClipping.get(btn) === clippingSignature(btn);
}

function reconcileNativeSettings(appid: number, full = true): void {
    if (appIdFromLocation() !== appid || !settingsUiReady(appid)) return;
    let hiddenFallback = false;
    for (const doc of allDocuments()) {
        if (!doc.body) continue;
        if (!full && healthySettingsButton(doc, appid)) continue;
        const native = findNativeSection(doc);
        if (!native) {
            const fallback = doc.querySelector("[" + FALLBACK_ATTR + '="' + appid + '"]');
            if (fallback && !isOnScreenVisible(fallback, doc)) hiddenFallback = true;
            continue;
        }
        settingsDomUpdate(() => {
            for (const fallback of Array.from(doc.querySelectorAll("[" + FALLBACK_ATTR + "]"))) fallback.remove();
            attachNativeSettingsButton(doc, native, appid);
        });
        if (!nativeSeen.has(appid)) nativeSeen.set(appid, Date.now());
    }
    if (hiddenFallback) updateFallback(appid);
}

function syncSettingsWatcher(): void {
    const current = appIdFromLocation();
    const wanted = current !== undefined && supported.has(current) && verdicts.get(current) !== "steam-owned" ? current : undefined;
    if (wanted !== watchedSettingsApp) {
        stopSettingsWatcher(true);
        watchedSettingsApp = wanted;
    }
    if (wanted === undefined) return;

    const docs = allDocuments();
    for (const [doc, w] of settingsWatchers) {
        if (docs.includes(doc)) continue;
        w.observer.disconnect();
        for (const type of ["scroll", "animationend", "animationcancel", "transitionend", "load"]) {
            doc.removeEventListener(type, w.listener, true);
        }
        settingsWatchers.delete(doc);
    }
    for (const doc of docs) {
        if (settingsWatchers.has(doc)) continue;
        const Observer = doc.defaultView?.MutationObserver ?? (typeof MutationObserver !== "undefined" ? MutationObserver : undefined);
        if (!Observer || !doc.documentElement) continue;
        const observer = new Observer((records) => {
            try {
                if (appIdFromLocation() !== watchedSettingsApp) {
                    monitorSettingsPage(true);
                    return;
                }
                if (!records.some(relevantSettingsMutation)) return;
                const now = Date.now();
                if (now - settingsBurstStart >= 1000 || now < settingsBurstStart) {
                    settingsBurstStart = now;
                    settingsBurstCount = 0;
                }
                // MutationObserver runs before paint: restore immediately to avoid flicker.
                if (settingsBurstCount < 15) {
                    settingsBurstCount++;
                    monitorSettingsPage(false);
                } else {
                    queueSettingsCheck(30);
                }
            } catch (e) {
                error("settings observer failed:", e);
            }
        });
        const listener = (ev: Event): void => {
            if (ownedSettingsNode(ev.target as Node | null)) return;
            queueSettingsCheck(30);
        };
        observer.observe(doc.documentElement, {
            childList: true,
            subtree: true,
            characterData: true,
            attributes: true,
            attributeFilter: ["class", "style", "hidden", "aria-hidden", "inert"],
        });
        for (const type of ["scroll", "animationend", "animationcancel", "transitionend", "load"]) {
            doc.addEventListener(type, listener, { capture: true, passive: true });
        }
        settingsWatchers.set(doc, { observer, listener });
    }
}

const settingsPreparing = new Set<number>();
const settingsPrepareLast = new Map<number, number>();

/** Prepare the visible game even if the main polling loop is waiting on backend requests. */
async function prepareSettingsPage(appid: number): Promise<void> {
    if (settingsPreparing.has(appid)) return;
    const now = Date.now();
    const previous = settingsPrepareLast.get(appid);
    if (previous !== undefined && now >= previous && now - previous < 500) return;
    settingsPreparing.add(appid);
    settingsPrepareLast.set(appid, now);
    try {
        if (!data.has(appid)) {
            // The running poll belongs to another page; load this page without waiting for it.
            if (appid === lastApp) return;
            const res = await parseBackend<LibraryData>(await callGetLibrary({ appid }));
            if (!res || !res.ok || !Array.isArray(res.achievements)) return;
            if (!data.has(appid)) {
                data.set(appid, res);
                // Leave revisions unset so the normal poll still applies and hydrates this data.
            }
        }
        if (appIdFromLocation() !== appid || !supported.has(appid)) return;
        if (eligibility(appid) !== "eligible") {
            if (verdicts.get(appid) === "steam-owned") stopSettingsWatcher(true);
            return;
        }
        if (!applied.has(appid)) applyApp(appid);
        reconcileNativeSettings(appid);
    } catch (e) {
        error("could not prepare settings button for", appid, e);
    } finally {
        settingsPreparing.delete(appid);
    }
}

function monitorSettingsPage(full = true): void {
    syncSettingsWatcher();
    const appid = watchedSettingsApp;
    if (appid === undefined) return;
    if (settingsUiReady(appid)) {
        reconcileNativeSettings(appid, full);
    } else if (!ticking && appid !== lastApp) {
        // Navigation happened while the previous polling cycle was finishing.
        void tick();
    } else if (ticking) {
        void prepareSettingsPage(appid);
    }
}

function startSettingsMonitor(): void {
    if (settingsMonitor !== undefined) return;
    settingsMonitor = setInterval(() => {
        try {
            monitorSettingsPage(true);
        } catch (e) {
            error("settings monitor failed:", e);
        }
    }, 1000);
}

// Keep status helper reachable for console debugging
void callWatcherStatus;

// ------------------------------------------------------------------ main loop

let lastApp: number | undefined;
let ticking = false;

let pageGeneration = 0;
const pageTimers: ReturnType<typeof setTimeout>[] = [];

function scheduleFallbackChecks(appid: number): void {
    for (const timer of pageTimers) clearTimeout(timer);
    pageTimers.length = 0;
    const generation = ++pageGeneration;
    for (const delay of [1600, 2100, 2600, 3600, 5100]) {
        pageTimers.push(setTimeout(() => {
            try {
                if (generation !== pageGeneration || lastApp !== appid || appIdFromLocation() !== appid || !supported.has(appid)) return;
                if (!data.has(appid)) return;
                const v = eligibility(appid);
                if (v !== "eligible") return;
                if (!applied.has(appid)) {
                    try {
                        applyApp(appid);
                    } catch (e) {
                        error("could not apply achievements for", appid, e);
                    }
                }
                updateFallback(appid);
            } catch (e) {
                error("fallback check failed:", e);
            }
        }, delay));
    }
}

async function tick(): Promise<void> {
    if (ticking) return;
    ticking = true;
    try {
        const appid = appIdFromLocation();
        if (appid !== lastApp) {
            if (lastApp !== undefined) log("left app page", lastApp);
            if (appid !== undefined) log("viewing app page", appid, supported.has(appid) ? "(supported)" : "(not supported, ignored)");
            if (lastApp !== undefined) {
                removeFallback(lastApp);
                pageEntered.delete(lastApp);
                nativeSeen.delete(lastApp);
            }
            lastApp = appid;
            if (appid !== undefined) {
                const now = Date.now();
                pageEntered.set(appid, now);
                nativeSeen.delete(appid);
                if (!firstSeen.has(appid)) firstSeen.set(appid, now);
                scheduleFallbackChecks(appid);
                recordFrontendDiag(appid);
            } else {
                for (const timer of pageTimers) clearTimeout(timer);
                pageTimers.length = 0;
                pageGeneration++;
            }
        }
        // Keep the gear independent of slow backend refreshes and icon downloads.
        syncSettingsWatcher();
        if (appid !== undefined) {
            try {
                reconcileNativeSettings(appid);
            } catch (e) {
                error("settings button check failed:", e);
            }
        }
        // Update the visible game before refreshing previously visited games.
        const ids = appid !== undefined && supported.has(appid)
            ? [appid, ...Array.from(supported).filter((id) => id !== appid)]
            : Array.from(supported);
        // Keep already-applied apps fresh too (full achievements page can be open).
        for (const id of ids) {
            if (id !== appid && !applied.has(id)) continue;
            try {
                const changed = await refreshData(id, true);
                const v = eligibility(id);
                if (v !== "eligible") {
                    if (v === "steam-owned" && id === appIdFromLocation()) stopSettingsWatcher(true);
                    continue;
                }
                try {
                    if (changed || !applied.has(id)) applyApp(id);
                    else repairApp(id);
                } catch (e) {
                    error("could not update Steam achievements for", id, e);
                }
                if (id === appid && appIdFromLocation() === id) updateFallback(id);
            } catch (e) {
                error("tick failed for", id, e);
            } finally {
                if (id === appid && appIdFromLocation() === id) recordFrontendDiag(id);
            }
        }
    } catch (e) {
        error("tick failed:", e);
    } finally {
        ticking = false;
    }
}

async function start(): Promise<void> {
    log("frontend", VERSION, "starting");
    for (let i = 0; i < 10; i++) {
        try {
            await loadSupported();
            if (supported.size > 0) break;
        } catch (e) {
            warn("backend not ready yet:", e);
        }
        await new Promise((r) => setTimeout(r, 1500));
    }
    for (const id of supported) await refreshData(id);
    hookIconUrls();
    setInterval(() => void tick(), 2000);
    startSettingsMonitor();
    setInterval(() => { void loadSupported(); }, 10000);
    void tick();
}

export default definePlugin(() => {
    start().catch((e) => error("startup failed:", e));
    return {
        title: "LegacyAchievements",
        icon: null as unknown as JSX.Element,
    };
});
