// Run with: node --test tests/test_frontend_sidebar.cjs
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const http = require("node:http");
const path = require("node:path");
const { spawnSync, spawn } = require("node:child_process");
const { stripTypeScriptTypes, createRequire } = require("node:module");
const { pathToFileURL } = require("node:url");

const root = path.resolve(process.env.LA_PLUGIN || path.join(__dirname, ".."));

function compile() {
  let source = fs.readFileSync(path.join(root, "frontend", "index.tsx"), "utf8");
  source = source.replace(/^import .*;\s*$/gm, "");
  source = source.replace("export default definePlugin(", "definePlugin(");
  for (const dir of [root, path.resolve(__dirname, ".."), "/workspace/legacyachievements-millennium/legacyachievements"]) {
    try {
      const ts = createRequire(path.join(dir, "package.json"))("typescript");
      return ts.transpileModule(source, {
        compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
      }).outputText;
    } catch (e) {
      if (e.code !== "MODULE_NOT_FOUND") throw e;
    }
  }
  if (stripTypeScriptTypes) return stripTypeScriptTypes(source);
  throw new Error("TypeScript is required to run the frontend tests");
}

function browserTests() {
  const results = [];
  const pending = (async () => {
    const plugin = window.__test;
    const eq = (actual, expected, message = "") => {
      if (actual !== expected) throw new Error(message + " expected " + String(expected) + ", got " + String(actual));
    };
    const check = async (name, fn) => {
      try {
        plugin.reset();
        await fn();
        results.push({ name, ok: true });
      } catch (e) {
        results.push({ name, ok: false, error: String(e && e.stack || e) });
      }
    };
    const section = (title) => '<div class="section"><div class="heading"><span>' + title + '</span></div><div class="content">Content</div></div>';
    const morrowind = ["CONTROLLER", "FRIENDS WHO PLAY", "ADDITIONAL CONTENT", "NOTES"];
    function layout(opts = {}) {
      const titles = opts.titles || morrowind;
      const left = opts.left ?? 1250;
      const width = opts.width ?? 340;
      const mainLeft = opts.mainLeft ?? 300;
      document.body.innerHTML =
        '<style>body{margin:0}.section{margin-bottom:12px;padding:10px}.heading{height:24px}.content{height:65px}</style>' +
        '<div id="page" style="position:relative;width:2400px;height:1600px">' +
        '<div id="library" style="position:absolute;left:0;top:0;width:280px;height:1400px"></div>' +
        '<div id="game" style="position:absolute;left:' + mainLeft + 'px;top:0;width:' + (left + width - mainLeft) + 'px;height:1400px">' +
        '<div id="main" style="position:absolute;left:0;top:0;width:' + (left - mainLeft - 20) + 'px;height:1400px">' + (opts.main || "") + '</div>' +
        '<div id="wrapper" style="position:absolute;left:' + (left - mainLeft) + 'px;top:0;width:' + width + 'px">' +
        '<aside id="sidebar">' + (opts.side ?? titles.map(section).join("")) + '</aside></div></div></div>';
      return document.getElementById("sidebar");
    }
    const id = (el) => el ? el.id : undefined;
    const card = () => document.querySelector("[data-legacyachievements-card]");

    await check("finds the uninstalled Morrowind Family Shared sidebar", () => {
      layout();
      eq(id(plugin.findRightColumn(document)), "sidebar");
    });

    await check("supports each requested sidebar heading", () => {
      for (const title of ["CONTROLLER", "FRIENDS WHO PLAY", "ADDITIONAL CONTENT", "NOTES", "TRADING CARDS", "DLC", "LINKS", "WORKSHOP", "SCREENSHOTS"]) {
        const other = title === "NOTES" ? "CONTROLLER" : "NOTES";
        layout({ titles: [title.toLowerCase(), other] });
        eq(id(plugin.findRightColumnByHeadings(document)), "sidebar", title);
      }
    });

    await check("finds sidebars outside the old width and position limits", () => {
      layout({ left: 500, mainLeft: 0, width: 300 });
      eq(id(plugin.findRightColumn(document)), "sidebar", "left of viewport midpoint");
      layout({ left: 1500, width: 650 });
      eq(id(plugin.findRightColumn(document)), "sidebar", "wide sidebar");
    });

    await check("prefers heading anchors over class and generic candidates", () => {
      layout({ main: '<div id="decoy" class="RightColumn" style="width:300px;height:500px"><div>a</div><div>b</div></div>' });
      eq(id(plugin.findRightColumn(document)), "sidebar");
    });

    await check("handles nested section groups", () => {
      layout({ side: section("CONTROLLER") + '<div id="group">' + section("FRIENDS WHO PLAY") + section("NOTES") + '</div>' });
      eq(id(plugin.findRightColumn(document)), "sidebar");
    });

    await check("ignores hidden headings and headings in our own card", () => {
      layout({
        main: '<div style="display:none">' + section("CONTROLLER") + section("NOTES") + '</div>',
        side: '<div style="display:none">' + section("CONTROLLER") + section("NOTES") + '</div>' +
          '<div data-legacyachievements-card="22320">' + section("DLC") + section("LINKS") + '</div>',
      });
      eq(plugin.findRightColumnByHeadings(document), undefined);
    });

    await check("does not inject into the main content or a left-hand column", () => {
      layout({ side: "<div>Other</div>", main: section("LINKS") + section("WORKSHOP") });
      eq(plugin.findRightColumnByHeadings(document), undefined);
      layout({ side: "<div>Other</div>" });
      document.getElementById("library").innerHTML = section("CONTROLLER") + section("NOTES");
      eq(plugin.findRightColumnByHeadings(document), undefined);
    });

    await check("finds headings after more than 4000 elements", () => {
      layout({ main: "<div></div>".repeat(4100) });
      eq(id(plugin.findRightColumn(document)), "sidebar");
    });

    await check("supports a sidebar with one recognized heading", () => {
      layout({ titles: ["CONTROLLER", "Other section"] });
      eq(id(plugin.findRightColumnByHeadings(document)), "sidebar");
    });

    await check("retains the generic width and position fallback", () => {
      const width = window.innerWidth;
      document.body.innerHTML = '<div id="generic" style="margin-left:' + Math.ceil(width * 0.6) + 'px;width:220px"><div style="height:120px">One</div><div style="height:120px">Two</div></div>';
      eq(id(plugin.findRightColumn(document)), "generic");
    });

    await check("missing schema becomes eligible within two seconds", () => {
      eq(plugin.eligibility(22320), "unknown");
      plugin.advance(1499);
      eq(plugin.eligibility(22320), "unknown");
      plugin.advance(1);
      eq(plugin.eligibility(22320), "eligible");
    });

    await check("a fetching schema cannot delay eligibility beyond two seconds", () => {
      plugin.setQueries([{ queryKey: ["achievements", 22320, "schema"], state: { fetchStatus: "fetching", data: undefined } }]);
      eq(plugin.eligibility(22320), "unknown");
      plugin.advance(1999);
      eq(plugin.eligibility(22320), "unknown");
      plugin.advance(1);
      eq(plugin.eligibility(22320), "eligible");
    });

    await check("empty schema is immediately eligible and official achievements remain protected", () => {
      plugin.setQueries([{ queryKey: ["achievements", 22320, "schema"], state: { fetchStatus: "idle", data: { achievements: [] } } }]);
      eq(plugin.eligibility(22320), "eligible");
      plugin.setQueries([{ queryKey: ["achievements", 22320, "schema_v2"], state: { fetchStatus: "idle", data: { achievements: [{ api_name: "OFFICIAL" }] } } }]);
      eq(plugin.eligibility(22320), "steam-owned");
      plugin.advance(10000);
      eq(plugin.eligibility(22320), "steam-owned");
    });

    await check("loads bundled data and injects one fallback card after a short delay", async () => {
      layout();
      await plugin.tick();
      eq(plugin.data.get(22320)?.source, "bundled");
      eq(plugin.data.get(22320)?.achievements.length, 1);
      eq(card(), null);
      plugin.advance(2499);
      await plugin.tick();
      eq(card(), null);
      plugin.advance(1);
      await plugin.tick();
      eq(id(card()?.parentElement), "sidebar");
      await plugin.tick();
      eq(document.querySelectorAll("[data-legacyachievements-card]").length, 1);
    });

    await check("scheduled checks show the fallback without another polling tick", async () => {
      layout();
      await plugin.tick();
      plugin.runTimersUntil(2600);
      eq(id(card()?.parentElement), "sidebar");
    });

    await check("native achievements take priority and removed native sections recover", async () => {
      layout({ side: '<div id="native" class="AchievementsSection section"><div><span>Achievements</span></div><div>0 / 1</div></div>' + section("CONTROLLER") + section("NOTES") });
      await plugin.tick();
      plugin.advance(3000);
      await plugin.tick();
      eq(card(), null);
      document.getElementById("native").remove();
      plugin.advance(1000);
      await plugin.tick();
      eq(card(), null, "brief native rerender");
      plugin.advance(1500);
      await plugin.tick();
      eq(id(card()?.parentElement), "sidebar");
      const native = document.createElement("div");
      native.className = "AchievementsSection";
      native.style.height = "50px";
      native.innerHTML = "<div>Achievements</div><div>0 / 1</div>";
      document.getElementById("sidebar").appendChild(native);
      await plugin.tick();
      eq(card(), null, "native section replaces fallback");
    });

    await check("official Steam achievements never receive a fallback card", async () => {
      layout();
      plugin.setQueries([{ queryKey: ["achievements", 22320, "schema"], state: { fetchStatus: "idle", data: { achievements: [{ api_name: "OFFICIAL" }] } } }]);
      await plugin.tick();
      plugin.advance(5000);
      await plugin.tick();
      eq(card(), null);
    });

    await check("refreshes the current game before previously visited games", async () => {
      layout();
      plugin.addPrevious(10090);
      await plugin.tick();
      eq(plugin.calls[0], 22320);
    });

    await check("a failed refresh does not discard previously loaded bundled data", async () => {
      await plugin.refreshData(22320, true);
      plugin.failRefresh();
      eq(await plugin.refreshData(22320, true), false);
      eq(plugin.data.get(22320)?.source, "bundled");
    });
    await check("attaches one settings button when F.E.A.R. has an inner AchievementList", async () => {
      plugin.setApp(21090);
      layout({ side:
        '<div id="fear"><div id="fear-header"><div><span>aChIeVeMeNtS</span></div><div>0 / 1</div></div>' +
        '<div><div id="inner-list" class="AchievementList" style="height:60px"><img style="width:40px;height:40px" alt=""></div></div></div>' +
        section("NOTES") });
      await plugin.tick();
      plugin.advance(1600);
      await plugin.tick();
      eq(id(plugin.findNativeSection(document)), "fear");
      const buttons = document.querySelectorAll("[data-la-settings-btn]");
      eq(buttons.length, 1);
      eq(buttons[0].parentElement.textContent.trim().toUpperCase(), "ACHIEVEMENTS");
      eq(document.getElementById("fear-header").contains(buttons[0]), true);
      eq(buttons[0].getAttribute("data-appid"), "21090");
      plugin.attachNativeSettingsButton(document, document.getElementById("inner-list"), 21090);
      await plugin.tick();
      eq(document.querySelectorAll("[data-la-settings-btn]").length, 1);
      eq(card(), null);
    });

    await check("ignores hidden kept-alive F.E.A.R. tabs and mounts Morrowind fallback", async () => {
      const hiddenStyles = [
        "position:absolute;left:-5000px;top:0;width:300px",
        "position:absolute;left:5000px;top:0;width:300px",
        "position:absolute;left:0;top:-5000px;width:300px",
        "opacity:0",
        "visibility:hidden",
        "display:none",
      ];
      for (const style of hiddenStyles) {
        plugin.reset();
        layout();
        const old = document.createElement("div");
        old.setAttribute("style", style);
        old.innerHTML = '<div class="AchievementsSection"><div>ACHIEVEMENTS</div><div class="AchievementList"><img style="width:40px;height:40px" alt="">0 / 50</div></div>';
        document.body.prepend(old);
        eq(plugin.findNativeSection(document), undefined, style);
        await plugin.tick();
        plugin.advance(2600);
        await plugin.tick();
        eq(id(card()?.parentElement), "sidebar", style);
        eq(document.getElementById("sidebar").firstElementChild, card(), style);
        eq(old.querySelectorAll("[data-la-settings-btn]").length, 0, style);
        eq(card()?.querySelectorAll("[data-la-settings-btn], [data-la-open-settings]").length, 1, style);
      }
      for (const attr of ["hidden", "aria-hidden"]) {
        plugin.reset();
        layout();
        const old = document.createElement("div");
        old.setAttribute(attr, "true");
        old.innerHTML = '<div class="AchievementsSection"><div>Achievements</div><div>0 / 50</div></div>';
        document.body.prepend(old);
        eq(plugin.findNativeSection(document), undefined, attr);
      }
    });

    await check("ignores empty native achievement placeholders", async () => {
      layout({ side: '<div class="AchievementsSection" style="height:40px"></div>' +
        '<div class="AchievementsContainer"><div>Achievements</div></div>' + morrowind.map(section).join("") });
      eq(plugin.findNativeSection(document), undefined);
      await plugin.tick();
      plugin.advance(2600);
      await plugin.tick();
      eq(document.getElementById("sidebar").firstElementChild, card());
      eq(id(card()?.parentElement), "sidebar");
    });

    await check("mounts at the top of flex and grid sidebars with split headings", async () => {
      for (const display of ["flex", "grid"]) {
        plugin.reset();
        const split = [
          "<span>CON</span><span>TROLLER</span>",
          "<span>FRIENDS WHO</span><span> PLAY</span>",
          "<span>ADDITIONAL</span><span> CONTENT</span>",
          "<span>NO</span><span>TES</span>",
        ];
        layout({
          main: section("ACTIVITY") + section("COMMUNITY CONTENT"),
          side: split.map((h, i) => '<div class="section"><div class="heading">' + h + '</div><div class="content">Content</div></div>' +
            (i === 0 ? '<div style="height:1px"></div>' : "")).join(""),
        });
        const sidebar = document.getElementById("sidebar");
        sidebar.style.display = display;
        if (display === "flex") sidebar.style.flexDirection = "column";
        sidebar.style.gap = "12px";
        document.getElementById("main").style.width = "960px"; // overlaps the sidebar by 10px
        await plugin.tick();
        plugin.advance(2600);
        await plugin.tick();
        eq(id(card()?.parentElement), "sidebar", display);
        eq(sidebar.firstElementChild, card(), display);
      }
    });

    await check("uses the common ancestor when sidebar geometry is unusual", async () => {
      layout({ side: morrowind.map(section).join("") });
      const sidebar = document.getElementById("sidebar");
      // Overlapping sections prevent the primary structural check from accepting this column.
      sidebar.children[1].style.marginTop = "-30px";
      document.getElementById("main").style.display = "none";
      eq(id(plugin.findRightColumnByHeadings(document)), "sidebar");
      await plugin.tick();
      plugin.advance(2600);
      await plugin.tick();
      eq(sidebar.firstElementChild, card());
      eq(id(card()?.parentElement), "sidebar");
    });

    await check("records throttled frontend diagnostics without blocking the UI", async () => {
      layout();
      await plugin.tick();
      eq(plugin.diags.length, 1);
      eq(plugin.diags[0].appid, 22320);
      eq(plugin.diags[0].version, plugin.version);
      plugin.advance(2600);
      await plugin.tick();
      eq(plugin.diags.length, 1);
      plugin.runTimersUntil(5000);
      const last = plugin.diags[plugin.diags.length - 1];
      eq(plugin.diags.length, 2);
      eq(last.fallbackMounted, true);
      eq(last.rightColumnFound, true);
      eq(last.nativeFound, false);
      eq(last.hasData, true);
      eq(last.dataCount, 1);
      eq(last.eligibility, "eligible");
      eq(last.supported, true);
      eq(last.docsCount, 1);
      eq(last.headingsFound.join("|"), morrowind.join("|"));
      for (const key of ["version","appid","supported","eligibility","hasData","dataCount","nativeFound","nativeClass","settingsBtnAttached","fallbackMounted","rightColumnFound","headingsFound","docsCount","updatedAt"]) {
        eq(Object.prototype.hasOwnProperty.call(last, key), true, key);
      }
      plugin.reset();
      layout();
      plugin.failDiag();
      await plugin.tick();
      plugin.advance(2600);
      await plugin.tick();
      eq(id(card()?.parentElement), "sidebar");
    });

    const legoSide = (extra = "") =>
      '<div class="section"><div class="heading">CONTROLLER</div><div class="content">Controller support</div></div>' +
      '<div class="section" id="friends"><div class="heading">FRIENDS WHO PLAY</div><div class="content">2 friends have played previously' + extra + '</div></div>' +
      '<div class="section"><div class="heading">ADDITIONAL CONTENT</div><div class="content">Manual</div></div>' +
      section("NOTES") + section("RECORDINGS AND SCREENSHOTS");
    const friendItem = '<div id="friend-achievement" class="hashedActivityItem"><img style="width:40px;height:40px" alt="">Friend unlocked an achievement</div>';
    async function enterLego(appid = 32440) {
      plugin.setApp(appid);
      await plugin.tick();
      plugin.advance(3000);
      await plugin.tick();
    }
    function expectLegoFallback(message = "") {
      eq(plugin.findNativeSection(document), undefined, message + " native section");
      eq(document.querySelectorAll("[data-legacyachievements-card]").length, 1, message + " fallback count");
      eq(id(card()?.parentElement), "sidebar", message + " fallback parent");
      eq(card()?.getAttribute("data-legacyachievements-card"), "32440", message + " fallback app");
      if (!card() || card().getBoundingClientRect().height <= 0 || getComputedStyle(card()).display === "none" ||
          getComputedStyle(card()).visibility === "hidden" || card().hidden) throw new Error(message + " fallback is not visible");
      eq(card().querySelectorAll("[data-la-settings-btn]").length, 1, message + " fallback settings");
    }

    await check("LEGO Star Wars TCS shows fallback despite mapped friend achievement activity", async () => {
      try {
        window.MILLENNIUM_API = { classMapList: [{ AchievementListItemBase: "hashedActivityItem", ActivityFeed: "hashedFeed" }] };
        plugin.clearClassCache();
        const variants = [
          { main: '<div>Activity</div>' + friendItem },
          { main: friendItem },
          { friends: friendItem },
          { main: '<div class="hashedFeed"><div><div>Achievements</div><div class="hashedActivityItem">1 / 2</div></div></div>' },
          { main: '<div>Activity</div><div><div>Achievements</div>' + friendItem + '<div>1 / 2</div></div>' },
          { friends: '<div><div>Achievements</div>' + friendItem + '<div>1 / 2</div></div>' },
          { flat: true },
        ];
        for (let i = 0; i < variants.length; i++) {
          plugin.reset();
          const v = variants[i];
          const side = v.flat
            ? '<div>CONTROLLER</div><div>Controller support</div><div>FRIENDS WHO PLAY</div>' +
              '<div><div>Achievements</div>' + friendItem + '<div>1 / 2</div></div>' +
              '<div>NOTES</div><div>My notes</div>'
            : legoSide(v.friends || "");
          layout({ main: v.main || "", side });
          await enterLego();
          expectLegoFallback("variant " + i);
          eq(document.querySelectorAll("#main [data-la-settings-btn], #friends [data-la-settings-btn]").length, 0, "no gear in friend activity");
        }
        for (const appid of [22320, 21090]) {
          plugin.reset();
          layout({ main: friendItem.replace("hashedActivityItem", "AchievementListItemBase"), side: legoSide() });
          await enterLego(appid);
          eq(plugin.findNativeSection(document), undefined, "other game " + appid);
          eq(id(card()?.parentElement), "sidebar", "other game fallback " + appid);
        }
        plugin.reset();
        layout({ main: '<div>Activity</div>' });
        document.getElementById("sidebar").innerHTML = legoSide();
        await enterLego();
        document.getElementById("main").insertAdjacentHTML("beforeend", friendItem);
        await plugin.tick();
        expectLegoFallback("late friend activity");
      } finally {
        delete window.MILLENNIUM_API;
        plugin.clearClassCache();
      }
    });

    await check("Achievements labels followed by unrelated content do not suppress the fallback", async () => {
      const variants = [
        { main: '<div id="tabs"><div><div style="display:inline-block">Activity</div></div><div><div>Achievements</div></div><div><img style="width:40px;height:40px" alt="">Friend activity</div></div>' },
        { main: '<div><div role="tablist"><span role="tab">Achievements</span></div><div>1 / 2</div></div>' },
        { side: '<div>Achievements</div><div class="section"><img style="width:40px;height:40px" alt="">Manual</div>' },
        { side: '<div>Achievements</div><div class="section">Controller settings</div>' },
        { side: '<div>Achievements</div><div class="section">Manual</div><div class="section">1 / 2</div>' },
      ];
      for (let i = 0; i < variants.length; i++) {
        plugin.reset();
        layout({ main: variants[i].main || "", side: (variants[i].side || "") + legoSide() });
        await enterLego();
        expectLegoFallback("unrelated variant " + i);
      }
    });

    await check("restores a fallback card hidden inside a visible sidebar", async () => {
      const changes = [
        (c) => { c.style.display = "none"; },
        (c) => { c.style.visibility = "hidden"; },
        (c) => { c.hidden = true; },
        (c) => { c.style.opacity = "0"; },
        (c) => { c.setAttribute("aria-hidden", "true"); },
      ];
      for (const change of changes) {
        plugin.reset();
        layout({ side: legoSide() });
        await enterLego();
        const old = card();
        old.querySelector("[data-la-toggle]").click();
        change(old);
        await plugin.tick();
        expectLegoFallback(String(change));
        if (card() === old) throw new Error("hidden fallback was retained");
        eq(card().getAttribute("data-expanded"), "1", "expanded state preserved");
      }
    });

    await check("zero Steam achievement details and replaced retained sidebars keep a visible fallback", async () => {
      try {
        window.appDetailsStore = { m_mapAppData: new Map([[32440, { details: { achievements: { nTotal: 0 }, dlc: [{ name: "Manual" }] } }]]) };
        layout({ side: legoSide() });
        await enterLego();
        eq(plugin.eligibility(32440), "eligible");
        expectLegoFallback("zero details");

        const old = document.getElementById("wrapper");
        layout({ side: legoSide() });
        old.id = "old";
        old.style.left = "-5000px";
        document.body.prepend(old);
        await plugin.tick();
        expectLegoFallback("retained sidebar");
        eq(old.querySelectorAll("[data-legacyachievements-card]").length, 0, "old sidebar cleaned");
      } finally {
        delete window.appDetailsStore;
      }
    });

  })();
  const finish = (value) => {
    const out = document.createElement("pre");
    out.id = "test-results";
    out.textContent = JSON.stringify(value);
    document.body.appendChild(out);
    fetch("/results", { method: "POST", body: out.textContent });
  };
  pending.then(() => finish(results), (e) => finish([{ name: "test runner", ok: false, error: String(e.stack || e) }]));
}

test("Steam sidebar fallback and eligibility", { timeout: 60000 }, async (t) => {
  const chrome = [process.env.CHROME_BIN, "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]
    .filter(Boolean)
    .find((bin) => spawnSync(bin, ["--version"], { encoding: "utf8" }).status === 0);
  if (!chrome) {
    t.skip("Chrome or Chromium is required for real layout tests");
    return;
  }
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "la-sidebar-"));
  try {
    const compiled = compile();
    const harness = [
      "let now = 100000;",
      "Date.now = () => now;",
      "let timers = [];",
      "let timerId = 0;",
      "const setTimeout = (fn, delay) => { const id = ++timerId; timers.push({id, fn, at: now + delay}); return id; };",
      "const clearTimeout = (id) => { timers = timers.filter(t => t.id !== id); };",
      "const setInterval = () => 0;",
      'const location = { pathname: "/library/app/22320", hash: "" };',
      "let queries = [];",
      "let fail = false;",
      "const calls = [];",
      "const diags = [];",
      "let diagFail = false;",
      "const callable = (name) => async (arg) => {",
      '  if (name === "record_frontend_diag") {',
      '    if (diagFail) throw new Error("diagnostics unavailable");',
      '    diags.push(JSON.parse(arg.payload));',
      '    return JSON.stringify({ok:true});',
      '  }',
      '  if (name === "get_library_achievements") {',
      "    calls.push(arg.appid);",
      '    if (fail) return JSON.stringify({ok:false, error:"temporary failure"});',
      '    return JSON.stringify({ok:true, appid:arg.appid, source:"bundled", unlocked:0, total:1,',
      '      achievements:[{slug:"test",title:"Test",description:"Test achievement",points:1000,order:0,unlocked:false,unlocked_at:0,icon:"",icon_locked:""}]});',
      "  }",
      '  return "{}";',
      "};",
      "const definePlugin = () => {};",
      compiled,
      "steamQueryClients = function () { return [{getQueryCache:() => ({getAll:() => queries})}]; };",
      "applyApp = function (id) { applied.add(id); };",
      "repairApp = function () {};",
      "window.__test = {",
 "clearClassCache() { classTokenCache.clear(); },",
      "findRightColumn, findRightColumnByHeadings, findNativeSection, attachNativeSettingsButton, eligibility, tick, data, refreshData, calls, diags,",
      "version: VERSION,",
      "setApp(id) { supported = new Set([id]); location.pathname = '/library/app/' + id; },",
      "failDiag() { diagFail = true; },",
      "setQueries(q) { queries = q; },",
      "advance(ms) { now += ms; },",
      "failRefresh() { fail = true; },",
      "addPrevious(id) { supported = new Set([id, 22320]); applied.add(id); },",
      "runTimersUntil(ms) {",
      "  const end = now + ms;",
      "  while (true) {",
      "    timers.sort((a,b) => a.at-b.at);",
      "    const next = timers[0];",
      "    if (!next || next.at > end) break;",
      "    timers.shift();",
      "    now = next.at;",
      "    next.fn();",
      "  }",
      "  now = end;",
      "},",
      "reset() {",
      "  timers = []; queries = []; fail = false; calls.length = 0; now = 100000;",
      "  diags.length = 0; diagFail = false; frontendDiagLast.clear(); frontendDiagTimer = undefined; frontendDiagPending = undefined;",
      "  location.pathname = '/library/app/22320';",
      "  supported = new Set([22320]);",
      "  for (const m of [data, revisions, verdicts, firstSeen, nativeSeen, pageEntered, local, savedDetails]) m.clear();",
      "  applied.clear(); lastApp = undefined; ticking = false; document.body.innerHTML = '';",
      "}",
      "};"
    ].join("\n");
    const file = path.join(dir, "test.html");
    const script = "(() => {\n" + harness + "\n})();\n(" + browserTests.toString() + ")();";
    fs.writeFileSync(file, "<!doctype html><html><head><meta charset='utf-8'></head><body><script>" +
      script.replace(/<\/script/gi, "<\\/script") + "</script></body></html>");
    const html = fs.readFileSync(file, "utf8");
    let browser;
    let server;
    let decoded;
    try {
      decoded = await new Promise((resolve, reject) => {
        const timeout = setTimeout(() => reject(new Error("Timed out waiting for browser tests")), 30000);
        server = http.createServer((req, res) => {
          if (req.method === "POST" && req.url === "/results") {
            let body = "";
            req.setEncoding("utf8");
            req.on("data", (chunk) => { body += chunk; });
            req.on("end", () => {
              res.end("ok");
              clearTimeout(timeout);
              resolve(body);
            });
          } else {
            res.setHeader("Content-Type", "text/html; charset=utf-8");
            res.end(html);
          }
        });
        server.on("error", (e) => { clearTimeout(timeout); reject(e); });
        server.listen(0, "127.0.0.1", () => {
          const url = "http://127.0.0.1:" + server.address().port;
          browser = spawn(chrome, [
            "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
            "--no-first-run", "--disable-background-networking", "--window-size=1600,1000",
            "--user-data-dir=" + path.join(dir, "profile"), url,
          ], { stdio: "ignore", detached: true });
          browser.on("error", (e) => { clearTimeout(timeout); reject(e); });
        });
      });
    } finally {
      if (browser && browser.pid) {
        const exited = new Promise((resolve) => browser.once("exit", resolve));
        try { process.kill(-browser.pid, "SIGTERM"); } catch {}
        await Promise.race([exited, new Promise((resolve) => setTimeout(resolve, 1000))]);
      }
      if (server) {
        server.closeAllConnections();
        await new Promise((resolve) => server.close(resolve));
      }
    }
    const results = JSON.parse(decoded);
    assert.ok(results.length > 0);
    const failures = results.filter((r) => !r.ok);
    for (const r of results) t.diagnostic((r.ok ? "PASS " : "FAIL ") + r.name);
    assert.equal(failures.length, 0, failures.map((r) => r.name + ": " + r.error).join("\n"));
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
