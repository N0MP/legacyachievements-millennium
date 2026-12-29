// Run with: node --test tests/test_frontend_settings.cjs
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

    const flush = async () => {
      for (let i = 0; i < 4; i++) await new Promise((resolve) => {
        const c = new MessageChannel();
        c.port1.onmessage = () => { c.port1.close(); c.port2.close(); resolve(null); };
        c.port2.postMessage(null);
      });
    };
    const steam = (inner = "") =>
      '<div id="ach" class="AppDetailsSectionContainer RightColumnSection" style="display:flex;flex-direction:column">' +
      '<div id="hdr" class="SectionHeader"><div id="label" class="LabelText">Achievements</div></div>' +
      '<div class="AppDetailsSection"><div>You\'ve unlocked 0/33 (0%)</div>' +
      '<div class="BasicAppDetailsAchievementsSectionBody"><h3>Locked Achievements</h3><img style="width:40px;height:40px" alt=""></div></div>' +
      inner + '</div>';
    const buttons = () => Array.from(document.querySelectorAll("[data-la-settings-btn]"));
    const one = (message = "") => {
      const bs = buttons();
      eq(bs.length, 1, message + " button count");
      const r = bs[0].getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0 || getComputedStyle(bs[0]).visibility === "hidden" || getComputedStyle(bs[0]).display === "none")
        throw new Error(message + " button is not visible");
      return bs[0];
    };
    async function enter() {
      plugin.setApp(19900);
      await plugin.tick();
      plugin.advance(2000);
      await plugin.tick();
      await flush();
    }

    await check("prefers the Achievements heading over an earlier activity achievement", async () => {
      layout({
        main: '<div>Activity</div><div id="activity" class="AchievementListItemBase"><img style="width:40px;height:40px" alt="">Unlocked</div>',
        side: section("CONTROLLER") + steam() + section("NOTES"),
      });
      await enter();
      eq(id(plugin.findNativeSection(document)), "ach");
      one();
      eq(document.querySelectorAll("#activity [data-la-settings-btn]").length, 0);
    });

    await check("finds deeply nested headings and flat sibling headings", async () => {
      layout({ side: '<div id="ach"><div id="hdr">Achievements</div><div><div><div><div><div class="BasicAppDetailsAchievementsSectionBody">0/33</div></div></div></div></div></div>' + section("NOTES") });
      await enter();
      one("deep");

      plugin.reset();
      layout({ side: section("CONTROLLER") + '<div id="label">Achievements</div><div id="body">0/33</div>' + section("NOTES") });
      await enter();
      const b = one("flat");
      eq(id(b.parentElement), "label");
    });

    await check("keeps the gear beside the heading in vertical and clipped layouts", async () => {
      layout({ side: steam() + section("NOTES") });
      await enter();
      let b = one();
      const label = document.getElementById("label").getBoundingClientRect();
      const rect = b.getBoundingClientRect();
      if (Math.abs((rect.top + rect.bottom) / 2 - (label.top + label.bottom) / 2) > 12)
        throw new Error("gear is not on the heading line");

      plugin.reset();
      layout({ side: '<div id="ach" class="AchievementsSection"><div id="hdr"><span id="label" style="display:block;width:90px;overflow:hidden;white-space:nowrap">Achievements</span></div><div>0/33</div></div>' });
      await enter();
      b = one("clipped");
      const clippedByLabel = b.parentElement === document.getElementById("label");
      if (clippedByLabel) {
        const br = b.getBoundingClientRect(), lr = b.parentElement.getBoundingClientRect();
        if (br.left >= lr.right - 1) throw new Error("gear remains clipped");
      }
      await plugin.tick();
      eq(one("clipped stable"), b, "stable clipped button");
    });

    await check("attaches when Steam renders the section asynchronously", async () => {
      layout({ side: section("CONTROLLER") + section("NOTES") });
      await enter();
      document.getElementById("sidebar").insertAdjacentHTML("beforeend", steam());
      await flush();
      one("async render");
    });

    await check("restores the gear after React removes it or replaces the section", async () => {
      layout({ side: steam() + section("NOTES") });
      await enter();
      one().remove();
      await flush();
      one("removed");

      const label = document.getElementById("label");
      label.textContent = "Achievements";
      await flush();
      one("text replaced");

      document.getElementById("hdr").outerHTML = '<div id="hdr"><div id="label">Achievements</div></div>';
      await flush();
      one("header replaced");

      document.getElementById("ach").outerHTML = steam();
      await flush();
      one("section replaced");
    });

    await check("replaces hidden and stale gears and removes duplicates", async () => {
      layout({ side: steam() + section("NOTES") });
      await enter();
      const old = one();
      old.style.display = "none";
      await flush();
      const replacement = one("hidden");
      if (replacement === old) throw new Error("hidden button was retained");

      document.getElementById("sidebar").appendChild(replacement.cloneNode(true));
      await flush();
      one("duplicate");

      const hdr = document.getElementById("hdr");
      hdr.style.display = "none";
      hdr.insertAdjacentHTML("afterend", '<div id="hdr2"><div>Achievements</div></div>');
      await flush();
      const moved = one("stale header");
      eq(id(moved.closest("#hdr2")), "hdr2");
    });

    await check("waits for a fade-in and supports sections below and above the viewport", async () => {
      layout({ side: '<div id="fade" style="opacity:0">' + steam() + '</div>' + section("NOTES") });
      await enter();
      eq(buttons().length, 0, "hidden during fade");
      document.getElementById("fade").style.opacity = "1";
      document.getElementById("fade").dispatchEvent(new Event("animationend", { bubbles: true }));
      plugin.runTimersUntil(50);
      await flush();
      one("fade complete");

      plugin.reset();
      layout({ side: '<div style="height:1200px"></div>' + steam() + section("NOTES") });
      const wrapper = document.getElementById("wrapper");
      wrapper.style.height = "300px";
      wrapper.style.overflowY = "auto";
      await enter();
      const b = one("below viewport");
      wrapper.scrollTop = 1150;
      wrapper.dispatchEvent(new Event("scroll"));
      plugin.runTimersUntil(50);
      await flush();
      eq(one("scrolled into view"), b);
      wrapper.scrollTop = wrapper.scrollHeight;
      wrapper.dispatchEvent(new Event("scroll"));
      plugin.runTimersUntil(50);
      await flush();
      await plugin.tick();
      eq(one("scrolled past"), b);
    });

    await check("replaces a fallback card with exactly one native gear", async () => {
      layout({ side: section("CONTROLLER") + section("NOTES") });
      await enter();
      plugin.advance(3000);
      await plugin.tick();
      eq(!!card(), true, "fallback shown");
      document.getElementById("sidebar").insertAdjacentHTML("beforeend", '<div id="label">Achievements</div><div id="body" class="BasicAppDetailsAchievementsSectionBody">0/33</div>');
      await flush();
      eq(card(), null);
      eq(id(one().parentElement), "label");
    });

    await check("updates cached games without waiting for a blocked backend refresh", async () => {
      layout({ side: steam() + section("NOTES") });
      await enter();
      document.getElementById("ach").remove();
      await flush();
      plugin.blockRefresh();
      const pending = plugin.tick();
      try {
        await flush();
        document.getElementById("sidebar").insertAdjacentHTML("afterbegin", steam());
        await flush();
        one("blocked refresh");
      } finally {
        plugin.unblockRefresh();
        await pending;
      }
      one();

      // A blocked poll for a previous game must not prevent the next game from getting its gear.
      plugin.addPrevious(21090);
      plugin.blockRefresh();
      const blocked = plugin.tick();
      try {
        await flush();
        plugin.unblockRefresh(true);
        plugin.navigate(21090);
        await flush();
        plugin.monitor();
        await flush();
        plugin.advance(2000);
        plugin.monitor();
        await flush();
        eq(one("navigated while blocked").getAttribute("data-appid"), "21090");
      } finally {
        plugin.unblockRefresh();
        await blocked;
      }
      await plugin.tick();
      eq(one().getAttribute("data-appid"), "21090");
    });

    await check("does not loop on its own mutations and disconnects when leaving", async () => {
      layout({ side: steam() + section("NOTES") });
      await enter();
      const b = one();
      eq(plugin.observers(), 1);
      let mutations = 0;
      const observer = new MutationObserver((records) => { mutations += records.length; });
      observer.observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true });
      for (let i = 0; i < 5; i++) {
        plugin.monitor();
        await plugin.tick();
        await flush();
      }
      observer.disconnect();
      eq(mutations, 0, "idle checks mutated the DOM");
      eq(one(), b);

      plugin.navigate(null);
      plugin.monitor();
      await flush();
      eq(plugin.observers(), 0, "observer disconnected");
      eq(buttons().length, 0, "button removed on leave");
      document.getElementById("ach").outerHTML = steam();
      await flush();
      eq(buttons().length, 0, "no attachment after leaving");
    });

    await check("never adds a native gear to official Steam achievements", async () => {
      layout({ side: steam() + section("NOTES") });
      plugin.setApp(19900);
      plugin.setQueries([{ queryKey: ["achievements", 19900, "schema"], state: { fetchStatus: "idle", data: { achievements: [{ api_name: "OFFICIAL" }] } } }]);
      await plugin.tick();
      plugin.advance(3000);
      await plugin.tick();
      document.getElementById("ach").appendChild(document.createElement("div"));
      await flush();
      plugin.monitor();
      eq(buttons().length, 0);
      eq(plugin.observers(), 0);
    });

    await check("keeps native settings after friend sections and ignores friend activity", async () => {
      const activity = '<div id="activity"><div>Achievements</div><div class="AchievementListItemBase"><img style="width:40px;height:40px" alt="">1 / 2</div></div>';
      const friends = '<div class="section"><div class="heading">FRIENDS WHO PLAY</div><div class="content">2 friends have played previously</div></div>';
      const variants = [
        { main: '<div>Activity</div>' + activity, side: friends + steam() + section("NOTES"), expected: "ach" },
        { main: "", side: friends + steam() + section("NOTES"), expected: "ach" },
        { main: "", side: '<div>FRIENDS WHO PLAY</div><div>2 friends have played previously</div><div id="label">Achievements</div><div id="body">0/33</div><div>NOTES</div><div>Notes text</div>', expected: "body" },
        { main: '<div>Activity</div>' + activity, side: '<div id="fear"><div><span>Achievements</span></div><div><div class="AchievementList"><img style="width:40px;height:40px" alt=""></div></div></div>' + friends + section("NOTES"), expected: "fear" },
      ];
      for (let i = 0; i < variants.length; i++) {
        plugin.reset();
        const v = variants[i];
        layout({ main: v.main, side: v.side });
        await enter();
        plugin.advance(3000);
        await plugin.tick();
        eq(id(plugin.findNativeSection(document)), v.expected, "native variant " + i);
        one("native variant " + i);
        eq(card(), null, "no duplicate fallback " + i);
        eq(document.querySelectorAll("#activity [data-la-settings-btn]").length, 0, "activity gear " + i);
      }
    });

    await check("monitor restores a hidden fallback card without a polling tick", async () => {
      plugin.setApp(32440);
      layout();
      await plugin.tick();
      plugin.advance(3000);
      await plugin.tick();
      const old = card();
      eq(!!old, true, "fallback mounted");
      old.style.display = "none";
      await flush();
      eq(!!card(), true, "fallback restored");
      if (card() === old) throw new Error("hidden fallback remained");
      eq(getComputedStyle(card()).display === "none", false, "fallback visible");
      eq(document.querySelectorAll("[data-legacyachievements-card]").length, 1, "single fallback");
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

test("Steam native settings button", { timeout: 60000 }, async (t) => {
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
      "let blockedRefresh = null;",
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
      '    if (blockedRefresh && blockedRefresh.allow !== arg.appid) await blockedRefresh.promise;',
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
"debug() { return {watchedSettingsApp, lastApp, ticking, supported:[...supported], data:[...data.keys()], applied:[...applied], verdicts:[...verdicts], calls}; },",,
      "monitor() { monitorSettingsPage(true); },",
      "observers() { return settingsWatchers.size; },",
      "navigate(id) { location.pathname = id === null ? '/library/home' : '/library/app/' + id; },",
      "blockRefresh() { let release; const promise = new Promise(r => release = r); blockedRefresh = {promise, release}; },",
      "unblockRefresh(allowNew) { if (allowNew) { blockedRefresh.allow = 21090; return; } const b = blockedRefresh; blockedRefresh = null; if (b) b.release(); },",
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
      "  if (typeof stopSettingsWatcher === 'function') { stopSettingsWatcher(true); settingsPrepareLast.clear(); settingsBurstCount = 0; settingsBurstStart = now; }",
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
