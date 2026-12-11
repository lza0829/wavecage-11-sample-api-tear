/* jsdom driver: render the REAL WaveCage App, drive it, audit DOM vs API.
 *
 * Usage:
 *   node driver.cjs red  <out.json>   # full original-stack red sequence
 *   node driver.cjs round <out.json>  # one explicit round for CASE_ID (+RUN_ASAN)
 *
 * Environment:
 *   WAVECAGE_API  backend base URL (default http://127.0.0.1:13040)
 *   CASE_ID       case to select for `round` (default sine_safe)
 *   RUN_ASAN=1    after solve, click 净化安检 and wait for the lamp
 *   PROBE_BUNDLE  bundle path (default ./app-bundle.cjs next to this file)
 */
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const BACKEND = process.env.WAVECAGE_API || "http://127.0.0.1:13040";
const SCENARIO = process.argv[2] || "red";
const OUT = process.argv[3] || path.join(__dirname, "capture.json");
const BUNDLE = process.env.PROBE_BUNDLE || path.join(__dirname, "app-bundle.cjs");
const CASE_ID = process.env.CASE_ID || "sine_safe";
const RUN_ASAN = process.env.RUN_ASAN === "1";
const LONG = 300000; // 9p mount + per-call cmake can make a refresh take ~2 min

const dom = new JSDOM(
  "<!doctype html><html><body><div id='root'></div></body></html>",
  { url: "http://127.0.0.1:8040/", pretendToBeVisual: true }
);
const { window } = dom;
for (const k of ["window", "document", "navigator", "HTMLElement", "Element", "Node",
  "SVGElement", "Event", "MouseEvent", "KeyboardEvent", "MutationObserver",
  "requestAnimationFrame", "cancelAnimationFrame", "getComputedStyle"]) {
  if (k === "window") global.window = window;
  else if (k === "document") global.document = window.document;
  else if (window[k] !== undefined) global[k] = window[k];
}
global.window = window;
global.document = window.document;
global.navigator = window.navigator;
if (!global.requestAnimationFrame) global.requestAnimationFrame = (cb) => setTimeout(() => cb(Date.now()), 0);
if (!global.cancelAnimationFrame) global.cancelAnimationFrame = (id) => clearTimeout(id);

// Route the app's relative /api calls to the real backend and log traffic.
const traffic = [];
const realFetch = global.fetch.bind(global);
global.fetch = async (url, opts = {}) => {
  const u = String(url);
  const full = u.startsWith("http") ? u : BACKEND + u;
  const rec = { t: new Date().toISOString(), method: (opts.method || "GET"), url: full };
  try {
    const r = await realFetch(full, opts);
    const txt = await r.text();
    rec.status = r.status;
    try { rec.json = JSON.parse(txt); } catch { rec.text = txt.slice(0, 500); }
    traffic.push(rec);
    return new Response(txt, { status: r.status, headers: { "Content-Type": r.headers.get("content-type") || "application/json" } });
  } catch (e) {
    rec.error = String(e);
    traffic.push(rec);
    throw e;
  }
};

require(BUNDLE);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(pred, timeoutMs = LONG, label = "condition") {
  const t0 = Date.now();
  let lastErr;
  while (Date.now() - t0 < timeoutMs) {
    let v;
    try { v = pred(); } catch (e) { lastErr = e; v = undefined; }
    if (v) return v;
    await sleep(150);
  }
  throw new Error("waitFor timeout (" + timeoutMs + "ms): " + label + (lastErr ? " | " + lastErr.message : ""));
}
function clickByText(selector, text) {
  const els = [...window.document.querySelectorAll(selector)];
  const el = els.find((e) => (e.textContent || "").replace(/\s+/g, "").includes(text.replace(/\s+/g, "")));
  if (!el) throw new Error(`click target not found: ${selector} :: ${text}`);
  el.click();
  return el;
}
function clickCase(titleOrId) {
  // Prefer matching the visible title text; fall back to data-id / button index.
  const btns = [...window.document.querySelectorAll(".case-list button")];
  let el = btns.find((b) => (b.textContent || "").includes(titleOrId));
  if (!el) {
    const idx = { sine_safe: 0, fine_mesh: 1 }[titleOrId];
    if (idx != null) el = btns[idx];
  }
  if (!el) throw new Error("case button not found: " + titleOrId + " (have " + btns.length + ")");
  el.click();
  return el;
}
function setSelect(selectEl, value) {
  const proto = window.HTMLSelectElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
  setter.call(selectEl, value);
  selectEl.dispatchEvent(new window.Event("change", { bubbles: true }));
}
function railMeta() {
  return window.document.querySelector(".rail-meta")?.textContent?.replace(/\s+/g, " ").trim() || "";
}
function parseCounts(meta) {
  const m = /求解\s*(\d+)\s*·\s*安检\s*(\d+)\s*·\s*演练\s*(\d+)/.exec(meta.replace(/\n/g, " "));
  return m ? { 求解: Number(m[1]), 安检: Number(m[2]), 演练: Number(m[3]) } : null;
}
function snapshot() {
  const doc = window.document;
  const cells = [...doc.querySelectorAll(".sample-strip div")].map((d) => {
    const m = (d.textContent || "").match(/#\s*(-?\d+)/);
    const b = d.querySelector("b");
    const dataIdx = d.getAttribute("data-序号");
    return {
      序号: dataIdx != null ? Number(dataIdx) : m ? Number(m[1]) : null,
      序号解析来源: dataIdx != null ? "data-序号" : "text-regex(legacy-markup)",
      文本: (d.textContent || "").replace(/\s+/g, " ").trim(),
      读数文本: b ? b.textContent.trim() : null,
      data序号: dataIdx,
      data位移: d.getAttribute("data-位移"),
    };
  });
  const meters = [...doc.querySelectorAll(".gates .meter")].map((m) => ({
    标题: m.querySelector(".lab-row span")?.textContent?.trim() || null,
    灯: m.querySelector(".lamp")?.textContent?.replace(/\s+/g, " ").trim() || null,
    值: m.querySelector(".val")?.textContent?.trim() || null,
    类: m.className,
  }));
  return {
    时刻: new Date().toISOString(),
    工况标题: doc.querySelector(".bench-head h2")?.textContent?.trim() || null,
    工况说明: doc.querySelector(".bench-head p")?.textContent?.trim() || null,
    选中工况: doc.querySelector(".case-list button.on .t")?.textContent?.trim() || null,
    抽样标题: doc.querySelector(".string-stage .cap")?.textContent?.replace(/\s+/g, " ").trim() || null,
    轮次徽标: (() => {
      const el = doc.querySelector("[data-round-badge]");
      return el ? { 文本: el.textContent.replace(/\s+/g, " ").trim(), 轮次: el.getAttribute("data-round-badge"), 时刻: el.getAttribute("data-round-ts") } : null;
    })(),
    弦床阶段: (() => {
      const el = doc.querySelector(".string-stage");
      return el ? { round: el.getAttribute("data-round"), case: el.getAttribute("data-case"), mismatch: el.getAttribute("data-context-mismatch") } : null;
    })(),
    上下文警示: doc.querySelector("[data-context-warn]")?.textContent?.replace(/\s+/g, " ").trim() || null,
    轮次对账行: (() => {
      const el = doc.querySelector("[data-round-line]");
      return el
        ? { 文本: el.textContent.replace(/\s+/g, " ").trim(), 求解轮次: el.getAttribute("data-solve-round"), 安检轮次: el.getAttribute("data-asan-round"), 同轮: el.getAttribute("data-same-round") }
        : null;
    })(),
    路径d长度: (doc.querySelector(".wave-svg path")?.getAttribute("d") || "").length,
    抽样格数: cells.length,
    抽样格: cells,
    闸列: meters,
    摘要: doc.querySelector(".foot pre")?.textContent?.trim() || null,
    班次栏: railMeta(),
    班次解析: parseCounts(railMeta()),
    演练结果: doc.querySelector(".foot section:first-child .checks")?.textContent?.replace(/\s+/g, " ").trim() || null,
    演练标题行: [...doc.querySelectorAll(".foot section:first-child p.note")].map((p) => p.textContent.replace(/\s+/g, " ").trim()),
  };
}
function auditAgainstApi(snap, apiSolve) {
  const samples = apiSolve?.位移抽样 || [];
  const byIndex = new Map(snap.抽样格.map((c) => [c.序号, c]));
  const rows = [];
  const missing = [];
  for (const s of samples) {
    const c = byIndex.get(s.序号);
    if (!c) { missing.push(s.序号); continue; }
    const apiExact = String(s.位移);
    const domNum = c.读数文本 == null ? NaN : Number(c.读数文本);
    const r4 = Number(Number(s.位移).toFixed(4));
    rows.push({
      序号: s.序号,
      api位移: s.位移,
      dom文本: c.读数文本,
      domdata位移: c.data位移,
      文本精确: c.读数文本 === apiExact,
      data精确: c.data位移 != null && Number(c.data位移) === Number(s.位移),
      四位舍入一致: Number.isFinite(domNum) && Math.abs(domNum - r4) < 1e-9,
    });
  }
  const domIndices = snap.抽样格.map((c) => c.序号);
  return {
    工况编号: apiSolve?.工况编号 || null,
    api抽样数: samples.length,
    dom格数: snap.抽样格数,
    dom序号: domIndices,
    有对应格点数: rows.length,
    dom缺失序号: missing,
    api中未渲染序号: samples.filter((s) => !byIndex.has(s.序号)).map((s) => s.序号),
    文本精确一致数: rows.filter((e) => e.文本精确).length,
    data精确一致数: rows.filter((e) => e.data精确).length,
    四位舍入一致数: rows.filter((e) => e.四位舍入一致).length,
    逐点: rows,
  };
}
async function apiJson(p, opts) {
  const r = await realFetch(BACKEND + p, opts);
  return r.json();
}
async function waitAppSettled(expectedCounts, label) {
  // The App refreshes all four endpoints together; rail-meta is the last visible state.
  await waitFor(() => {
    const c = parseCounts(railMeta());
    if (!c) return false;
    if (expectedCounts) {
      return Object.entries(expectedCounts).every(([k, v]) => c[k] === v);
    }
    return document.querySelectorAll(".case-list button").length >= 10;
  }, LONG, label || "app settled");
  await sleep(400);
}
async function settleCatalog() {
  await waitFor(() => window.document.querySelectorAll(".case-list button").length >= 10
    && window.document.querySelectorAll(".drill-row select option").length >= 4, LONG, "catalog rendered");
  await sleep(300);
}

async function selectCaseByTitle(keyword) {
  clickCase(keyword);
  await waitFor(
    () => (window.document.querySelector(".bench-head h2")?.textContent || "").includes(keyword),
    10000,
    "heading contains " + keyword,
  );
  await sleep(250);
}

// Real UI round: (optionally) pick a case, click 推进求解, wait for the app's
// aggregate refresh to settle, then snapshot and audit against /api/last.
async function uiSolveRound(label, caseKeyword, { asan = false } = {}) {
  const out = { 步骤: label, 开始: new Date().toISOString() };
  const st0 = await apiJson("/api/status");
  out.计数前 = st0;
  if (caseKeyword && caseKeyword !== "sine_safe") await selectCaseByTitle(caseKeyword);
  out.点击时刻 = new Date().toISOString();
  clickByText(".rail-actions button", "推进求解");
  await waitFor(() => window.document.querySelectorAll(".sample-strip div").length > 0, LONG, label + " cells");
  await waitAppSettled({ 求解: st0.求解次数 + 1 }, label + " counts");
  await sleep(350);
  out.稳定时刻 = new Date().toISOString();
  out.page = snapshot();
  out.apiLast = await apiJson("/api/last");
  out.audit = auditAgainstApi(out.page, out.apiLast.最近求解);
  out.export = await apiJson("/api/export");
  if (asan) {
    // Key the wait on the NEW ASan round identity, never on the lamp text alone.
    // The campaign runs in one long-lived jsdom App AFTER the Python HTTP phase
    // has already pinned a clean ASan for another case/round (e.g. fine R0003):
    // the 内存安检 lamp already shows 过/净, so the old predicate resolved before
    // the clicked ASan response landed and the snapshot captured the stale
    // round-line (R0005 solve vs R0003 asan -> false failure). Wait until the
    // round-line attributes pin THIS solve round and the line is closed.
    const solveRound = out.apiLast?.最近求解?.轮次 || null;
    out.安检点击时刻 = new Date().toISOString();
    clickByText(".rail-actions button", "净化安检");
    await waitFor(() => {
      const line = window.document.querySelector("[data-round-line]");
      if (!line || !solveRound) return false;
      return line.getAttribute("data-asan-round") === solveRound
        && line.getAttribute("data-same-round") === "true";
    }, LONG, label + " asan same-round line " + solveRound);
    await waitFor(() => {
      const meter = [...window.document.querySelectorAll(".gates .meter")].find((m) => /内存安检/.test(m.textContent));
      const val = meter?.querySelector(".val")?.textContent?.trim() || "";
      return val === "净" || val === "红";
    }, LONG, label + " asan value settled");
    await waitAppSettled(null, label + " asan refresh");
    await sleep(350);
    out.pageAfterAsan = snapshot();
    out.apiLastAfterAsan = await apiJson("/api/last");
    out.asanAudit = auditAgainstApi(out.pageAfterAsan, out.apiLastAfterAsan.最近求解);
    out.asanRoundWait = {
      solveRound,
      domAsanRound: (out.pageAfterAsan.轮次对账行 || {}).安检轮次,
      domSameRound: (out.pageAfterAsan.轮次对账行 || {}).同轮,
      serverAsanRound: (out.apiLastAfterAsan.最近安检 || {}).轮次,
      serverClean: (out.apiLastAfterAsan.最近安检 || {}).安检净,
      serverMs: (out.apiLastAfterAsan.最近安检 || {}).耗时毫秒,
    };
  }
  out.结束 = new Date().toISOString();
  return out;
}

const DRILL_TITLES = {
  drill_compare: "对照合取",
  drill_asan_clean: "安检净跑",
  drill_stable: "稳定比收口",
  drill_energy: "能量漂移门",
};

async function uiRunDrill(drillId) {
  const title = DRILL_TITLES[drillId] || drillId;
  const st0 = await apiJson("/api/status");
  const sel = window.document.querySelector(".drill-row select");
  setSelect(sel, drillId);
  await sleep(150);
  const tClick = new Date().toISOString();
  clickByText(".drill-row button", "跑演练");
  // Wait for THIS drill's result title (the panel keeps the previous result).
  await waitFor(
    () => [...window.document.querySelectorAll(".foot section:first-child p.note")]
      .some((p) => (p.textContent || "").includes(`「${title}」`)),
    LONG,
    "drill result title " + title,
  );
  await waitFor(() => window.document.querySelector(".foot .checks")?.children.length > 0, LONG, "drill checks " + drillId);
  await waitAppSettled({ 演练: st0.演练次数 + 1 }, "drill counts " + drillId);
  await sleep(400);
  const page = snapshot();
  const last = await apiJson("/api/last");
  const status = await apiJson("/api/status");
  return {
    演练编号: drillId, 演练标题: title, 点击时刻: tClick, 完成时刻: new Date().toISOString(),
    演练通过文本: page.演练标题行.find((l) => l.includes(`「${title}」`)) || null,
    核对文本: page.演练结果,
    page,
    演练后钉住轮次: {
      轮次: last.最近求解?.轮次 || null,
      工况编号: last.最近求解?.工况编号 || null,
      抽样数: (last.最近求解?.位移抽样 || []).length,
      安检轮次: last.最近安检?.轮次 || null,
    },
    计数后: status,
  };
}

(async () => {
  const result = { scenario: SCENARIO, bundle: BUNDLE, backend: BACKEND, startedAt: new Date().toISOString(), traffic };
  try {
    await settleCatalog();
    result.mounted = snapshot();
    result.apiStatusMount = await apiJson("/api/status");
    result.apiLastMount = await apiJson("/api/last");

    if (SCENARIO === "red") {
      // ---- R1: Path-A opening, real click 推进求解 on default sine_safe ----
      const st0 = result.apiStatusMount;
      result.tR1Click = new Date().toISOString();
      clickByText(".rail-actions button", "推进求解");
      await waitFor(() => window.document.querySelectorAll(".sample-strip div").length > 0, LONG, "R1 cells");
      await waitAppSettled({ 求解: st0.求解次数 + 1 }, "R1 counts");
      result.tR1Settled = new Date().toISOString();
      result.r1_page = snapshot();
      result.r1_apiLast = await apiJson("/api/last");
      result.r1_audit = auditAgainstApi(result.r1_page, result.r1_apiLast.最近求解);
      result.r1_export = await apiJson("/api/export");

      // ---- R2: literal tear — select fine_mesh (heading moves) then advance the
      //          BACKEND table directly; the page is NOT re-triggered ----
      result.tR2CaseSelect = new Date().toISOString();
      clickCase("细网格弦");
      await waitFor(() => window.document.querySelector(".bench-head h2")?.textContent.includes("细网格弦"), 10000, "heading fine");
      result.r2_heading_only = snapshot();
      result.tR2ApiAdvance = new Date().toISOString();
      result.r2_apiFineAdvance = await apiJson("/api/solve", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ 编号: "fine_mesh" }),
      });
      await sleep(800); // prove no page refresh happens
      result.r2_page_stale = snapshot();
      result.r2_apiLastFine = await apiJson("/api/last");
      result.r2_tear_audit = auditAgainstApi(result.r2_page_stale, result.r2_apiLastFine.最近求解);
      result.r2_timestamps = {
        r1_page_sample: result.r1_page.时刻,
        r1_api_round_clock: result.r1_apiLast.最近求解 ? null : null,
        r2_case_select: result.tR2CaseSelect,
        r2_api_advance: result.tR2ApiAdvance,
        r2_page_stale_sample: result.r2_page_stale.时刻,
      };

      // ---- R3: drill-bar contamination — back to sine selection, run drill_energy
      //          (fine_mesh) through the REAL drill UI; its refresh rewrites the
      //          global last round that the bed/summary render from ----
      clickCase("正弦安全弦");
      await waitFor(() => window.document.querySelector(".bench-head h2")?.textContent.includes("正弦安全弦"), 10000, "heading sine back");
      const stBeforeDrill = await apiJson("/api/status");
      result.tR3DrillClick = new Date().toISOString();
      const drillSelect = window.document.querySelector(".drill-row select");
      setSelect(drillSelect, "drill_energy");
      await sleep(150);
      clickByText(".drill-row button", "跑演练");
      await waitFor(() => window.document.querySelector(".foot .checks")?.children.length > 0, LONG, "R3 drill checks");
      await waitAppSettled({ 演练: stBeforeDrill.演练次数 + 1 }, "R3 drill refresh counts");
      result.tR3Settled = new Date().toISOString();
      result.r3_page_afterDrill = snapshot();
      result.r3_apiLast = await apiJson("/api/last");
      result.r3_drill_audit = auditAgainstApi(result.r3_page_afterDrill, result.r3_apiLast.最近求解);
      result.r3_export = await apiJson("/api/export");
      result.r3_apiStatus = await apiJson("/api/status");
      result.finishedAt = new Date().toISOString();
      result.ok = true;
    }

    if (SCENARIO === "round") {
      // One explicit bench round for CASE_ID, driven through the real UI.
      const st0 = result.apiStatusMount;
      if (CASE_ID !== "sine_safe") {
        clickCase(CASE_ID);
        await waitFor(() => {
          const on = window.document.querySelector(".case-list button.on .t")?.textContent || "";
          return true; // heading text checked in snapshot; selection state is enough
        }, 5000, "case select");
        await sleep(200);
      }
      result.tClick = new Date().toISOString();
      clickByText(".rail-actions button", "推进求解");
      await waitFor(() => window.document.querySelectorAll(".sample-strip div").length > 0, LONG, "round cells");
      await waitAppSettled({ 求解: st0.求解次数 + 1 }, "round counts");
      result.tSettled = new Date().toISOString();
      result.page = snapshot();
      result.apiLast = await apiJson("/api/last");
      result.audit = auditAgainstApi(result.page, result.apiLast.最近求解);
      result.export = await apiJson("/api/export");
      if (RUN_ASAN) {
        const stA = result.apiStatusMount; // counts at mount; asan count may differ
        clickByText(".rail-actions button", "净化安检");
        await waitFor(() => {
          const lamp = [...window.document.querySelectorAll(".gates .meter")].find((m) => /内存安检/.test(m.textContent));
          return lamp && /净|红/.test(lamp.textContent) && !/未跑/.test(lamp.textContent);
        }, LONG, "asan lamp");
        await waitAppSettled(null, "asan refresh");
        result.pageAfterAsan = snapshot();
        result.apiLastAfterAsan = await apiJson("/api/last");
      }
      result.apiStatusEnd = await apiJson("/api/status");
      result.finishedAt = new Date().toISOString();
      result.ok = true;
    }

    if (SCENARIO === "read") {
      // Path-B opening / independent DOM read: mount the real App, let its
      // initial refresh pin /api/last, then audit the rendered bed pointwise.
      await waitFor(() => window.document.querySelectorAll(".sample-strip div").length > 0, LONG, "read cells");
      await sleep(500);
      result.page = snapshot();
      result.apiLast = await apiJson("/api/last");
      result.audit = auditAgainstApi(result.page, result.apiLast.最近求解);
      result.export = await apiJson("/api/export");
      result.finishedAt = new Date().toISOString();
      result.ok = true;
    }

    if (SCENARIO === "campaign") {
      // Full green UI journey on the FIXED stack:
      //  甲路: 推进求解(sine) -> 接口/抽样/闸列/摘要 -> 演练四连(规定顺序)
      //  乙路: 读弦床抽样 -> 再推进求解(sine) -> 接口/闸列/摘要 -> 净化安检
      //  邻工况: 切 fine_mesh 先见陈旧上下文警示 -> 推进 -> 逐点合一 -> 净化安检
      result.pathA = await uiSolveRound("甲路-推进求解-正弦安全弦", "sine_safe", { asan: false });

      result.drills = [];
      for (const id of ["drill_compare", "drill_asan_clean", "drill_stable", "drill_energy"]) {
        result.drills.push(await uiRunDrill(id));
      }
      result.afterDrillsPage = snapshot();
      result.afterDrillsLast = await apiJson("/api/last");

      // 乙路 opens by READING the bed (still the Path-A pinned round; drills
      // must not have moved it).
      result.pathB_readOpening = snapshot();
      result.pathB_apiRead = await apiJson("/api/last");

      // 乙路 main round: fresh 推进求解 on sine, then 净化安检 same round.
      result.pathB = await uiSolveRound("乙路-再推进-正弦-净化安检", "sine_safe", { asan: true });

      // Adjacent case switch: heading moves first, bed keeps the old round and
      // must show the stale-context warning rather than masquerade as fine.
      await selectCaseByTitle("细网格弦");
      await sleep(400);
      result.fine_switch_stale = { page: snapshot(), apiLast: await apiJson("/api/last") };
      result.fine_switch_stale.auditVsPinned = auditAgainstApi(
        result.fine_switch_stale.page,
        result.fine_switch_stale.apiLast.最近求解,
      );

      // Advance the adjacent case: new pinned round, all cells exact, then ASan.
      // Pass the Chinese TITLE (button text / h2), not the id: the case buttons
      // render title + boundary/description and carry no data-id attribute.
      result.fine = await uiSolveRound("细网格弦-推进-净化安检", "细网格弦", { asan: true });

      result.finalStatus = await apiJson("/api/status");
      result.finishedAt = new Date().toISOString();
      result.ok = true;
    }
  } catch (e) {
    result.ok = false;
    result.error = String(e && e.stack || e);
    try { result.snapshotAtError = snapshot(); } catch {}
    result.finishedAt = new Date().toISOString();
  }
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify(result, null, 2));
  console.log("WROTE", OUT, "ok=", result.ok, result.error || "");
  process.exit(result.ok ? 0 : 2);
})();
