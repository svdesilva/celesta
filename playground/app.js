import {
  DEFAULT_THRESHOLDS,
  COLUMN_ROLES,
  decisionJson,
  evaluateGate,
  inferColumns,
  memo,
  moreCasesNeeded,
  parseCsv,
  readCases,
  signed,
  sliceBreakdown,
  summary,
  toPairs,
  topMovers,
} from "./gate.js";

const $ = (id) => document.getElementById(id);
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
const PRESETS = {
  strict: { minPassRate: 0.9, maxRegression: 0.01, maxVetoRate: 0 },
  balanced: { minPassRate: DEFAULT_THRESHOLDS.minPassRate, maxRegression: DEFAULT_THRESHOLDS.maxRegression, maxVetoRate: 0 },
  lenient: { minPassRate: 0.7, maxRegression: 0.05, maxVetoRate: 0.02 },
};
const ROLE_LABELS = {
  baseline: "Live score *",
  candidate: "Candidate score *",
  id: "Case id",
  slice: "Slice",
  passed: "Candidate passed",
  veto: "Hard failure",
  latencyMs: "Latency (ms)",
  costUsd: "Cost ($)",
};

const state = {
  scenario: null,
  csv: "",
  cal: "",
  mapping: null,
  name: "candidate",
  thresholds: { ...DEFAULT_THRESHOLDS },
  decision: null,
  rows: [],
  format: "md",
  movers: "worst",
};
let catalog = { scenarios: [], budgets: {} };

/* ---------- start-up ---------- */

async function init() {
  catalog = await (await fetch("samples/index.json")).json();
  $("chips").innerHTML = catalog.scenarios
    .map((s, i) => `<button type="button" class="chip" data-key="${s.key}" aria-pressed="false" title="${esc(s.blurb)} (${i + 1})">${esc(s.title)}</button>`)
    .join("");
  $("chips").addEventListener("click", (e) => {
    const b = e.target.closest(".chip");
    if (b) loadScenario(b.dataset.key);
  });

  wireTheme();
  wireDialogs();
  wireImport();
  wireThresholds();
  wireOutputs();
  wireKeys();
  wireSpotlight();
  addEventListener("resize", () => state.decision && drawChart(state.decision, false));

  if (!(await fromHash())) await loadScenario(catalog.scenarios[0].key);
}

/* ---------- theme ---------- */

function wireTheme() {
  const btn = $("theme");
  const sync = () => {
    const dark = document.documentElement.dataset.theme !== "light";
    btn.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
    document.querySelector('meta[name="theme-color"]').content = dark ? "#15120f" : "#f6f1e8";
  };
  btn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem("celesta-theme", next);
    } catch {
      /* private mode: the choice lasts for this page only */
    }
    sync();
    if (state.decision) drawChart(state.decision, false);
  });
  sync();
}

/* ---------- dialogs ---------- */

function wireDialogs() {
  document.addEventListener("click", (e) => {
    const opener = e.target.closest("[data-open]");
    if (opener) openDialog(opener.dataset.open);
  });
  for (const d of document.querySelectorAll("dialog")) {
    // Click on the backdrop closes the window.
    d.addEventListener("click", (e) => {
      if (e.target === d) d.close();
    });
  }
}

function openDialog(id) {
  const d = $(id);
  if (!d || d.open) return;
  for (const other of document.querySelectorAll("dialog[open]")) other.close();
  if (id === "import-dialog") prepareImport();
  d.showModal();
}

/* ---------- import ---------- */

function wireImport() {
  $("csv").addEventListener("input", () => {
    state.importMapping = null;
    validateImport();
  });
  $("cal").addEventListener("input", validateImport);
  $("file").addEventListener("change", async (e) => {
    if (e.target.files[0]) setImportText("csv", await e.target.files[0].text());
  });
  $("cal-file").addEventListener("change", async (e) => {
    if (e.target.files[0]) setImportText("cal", await e.target.files[0].text());
  });
  $("template").addEventListener("click", (e) => {
    e.preventDefault();
    downloadText(TEMPLATE, "ship-gate-template.csv", "text/csv");
  });
  $("cancel-import").addEventListener("click", () => $("import-dialog").close());
  $("run").addEventListener("click", runImport);

  // Drop a CSV anywhere: judge files (with human_score) go to the judge box.
  addEventListener("dragover", (e) => {
    e.preventDefault();
    document.body.classList.add("dragging");
  });
  addEventListener("dragleave", (e) => e.relatedTarget === null && document.body.classList.remove("dragging"));
  addEventListener("drop", async (e) => {
    e.preventDefault();
    document.body.classList.remove("dragging");
    const files = [...(e.dataTransfer?.files ?? [])];
    if (!files.length) return;
    openDialog("import-dialog");
    for (const f of files) {
      const text = await f.text();
      setImportText(/(^|,)\s*human_score\s*(,|$)/im.test(text.split(/\r?\n/)[0]) ? "cal" : "csv", text);
    }
  });
}

function prepareImport() {
  if (!$("csv").value.trim() && state.scenario === null && state.csv) $("csv").value = state.csv;
  $("name").value = state.scenario ? "" : state.name === "your candidate" ? "" : state.name;
  validateImport();
}

function setImportText(which, text) {
  $(which).value = text;
  if (which === "csv") state.importMapping = null;
  validateImport();
}

function validateImport() {
  const text = $("csv").value;
  const v = $("validation");
  const grid = $("map-grid");
  if (!text.trim()) {
    $("mapping").hidden = true;
    v.innerHTML = "";
    $("preview").innerHTML = "";
    $("run").disabled = true;
    return null;
  }
  const records = parseCsv(text);
  const headers = records.length ? Object.keys(records[0]) : [];
  const mapping = state.importMapping ?? inferColumns(headers);
  state.importMapping = mapping;
  $("mapping").hidden = !headers.length;
  grid.innerHTML = Object.keys(COLUMN_ROLES)
    .map((role) => {
      const opts = [`<option value="">${role === "baseline" || role === "candidate" ? "Choose…" : "None"}</option>`]
        .concat(headers.map((h) => `<option value="${esc(h)}"${mapping[role] === h ? " selected" : ""}>${esc(h)}</option>`))
        .join("");
      return `<label><span>${ROLE_LABELS[role]}</span><select data-role="${role}">${opts}</select></label>`;
    })
    .join("");
  grid.onchange = (e) => {
    const sel = e.target.closest("select");
    if (!sel) return;
    state.importMapping = { ...state.importMapping, [sel.dataset.role]: sel.value || null };
    validateImport();
  };

  const { rows, errors, notes } = readCases(records, mapping);
  let calError = null;
  if ($("cal").value.trim()) {
    try {
      toPairs(parseCsv($("cal").value));
    } catch (e) {
      calError = e.message;
    }
  }
  const msgs = [];
  if (rows.length) msgs.push(`<p class="ok">✓ ${rows.length.toLocaleString()} cases ready${mapping.slice ? `, ${new Set(rows.map((r) => r.slice)).size} slices` : ""}.</p>`);
  for (const n of notes) msgs.push(`<p class="note">${esc(n)}</p>`);
  if (errors.length) {
    msgs.push(`<p class="bad">${errors.length === 1 ? "1 problem" : `${errors.length} problems`}${rows.length ? "; those rows will be skipped" : ""}:</p><ul class="bad-list">${errors.slice(0, 5).map((x) => `<li>${esc(x)}</li>`).join("")}${errors.length > 5 ? `<li>…and ${errors.length - 5} more</li>` : ""}</ul>`);
  }
  if (rows.length && rows.length < 30) msgs.push(`<p class="note">Fewer than 30 cases: intervals will be wide and can run optimistic.</p>`);
  if (calError) msgs.push(`<p class="bad">Judge scores: ${esc(calError)}</p>`);
  v.innerHTML = msgs.join("");
  $("preview").innerHTML = rows.length
    ? `<table><caption>First rows, as the gate reads them</caption><thead><tr><th>Case</th>${mapping.slice ? "<th>Slice</th>" : ""}<th>Live</th><th>Candidate</th><th>Change</th></tr></thead><tbody>${rows
        .slice(0, 4)
        .map((r) => `<tr><td>${esc(r.id)}</td>${mapping.slice ? `<td>${esc(r.slice)}</td>` : ""}<td>${r.baseline.toFixed(3)}</td><td>${r.candidate.toFixed(3)}</td><td class="${r.candidate >= r.baseline ? "up" : "down"}">${signed(r.candidate - r.baseline)}</td></tr>`)
        .join("")}</tbody></table>`
    : "";
  $("run").disabled = rows.length < 2 || !!calError;
  return { rows, mapping };
}

function runImport() {
  const ok = validateImport();
  if (!ok || ok.rows.length < 2) return;
  state.scenario = null;
  state.csv = $("csv").value;
  state.cal = $("cal").value;
  state.mapping = ok.mapping;
  state.name = $("name").value.trim() || "your candidate";
  markChip();
  $("import-dialog").close();
  run();
  history.replaceState(null, "", location.pathname);
  $("result").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
  $("result").focus({ preventScroll: true });
  toast(`Gate run on ${ok.rows.length.toLocaleString()} cases`);
}

const TEMPLATE = [
  "case_id,slice,baseline_score,candidate_score,candidate_passed,candidate_veto,latency_ms,cost_usd",
  "t001,billing,0.82,0.86,1,0,1840,0.0041",
  "t002,login,0.64,0.61,0,0,2210,0.0038",
  "t003,refunds,0.91,0.93,1,0,1520,0.0044",
  "",
].join("\n");

/* ---------- examples ---------- */

async function loadScenario(key) {
  const s = catalog.scenarios.find((x) => x.key === key);
  if (!s) return;
  state.scenario = key;
  state.mapping = null;
  state.name = s.title.toLowerCase().replace(/^a |^an /, "");
  state.csv = await (await fetch(`samples/${key}.csv`)).text();
  state.cal = s.calibration ? await (await fetch(`samples/${key}.calibration.csv`)).text() : "";
  state.thresholds = defaultThresholds();
  writeThresholds();
  markChip();
  history.replaceState(null, "", `#example=${key}`);
  run();
}

function markChip() {
  for (const c of document.querySelectorAll(".chip")) c.setAttribute("aria-pressed", String(c.dataset.key === state.scenario));
}

// Examples come with latency and cost budgets; your own data starts without them.
function defaultThresholds() {
  return state.scenario
    ? { ...DEFAULT_THRESHOLDS, maxP95LatencyMs: catalog.budgets.max_p95_latency_ms, maxMeanCostUsd: catalog.budgets.max_mean_cost_usd }
    : { ...DEFAULT_THRESHOLDS };
}

/* ---------- thresholds ---------- */

function wireThresholds() {
  $("thresholds").addEventListener("input", () => {
    readThresholds();
    markPreset();
    run();
  });
  $("reset").addEventListener("click", () => {
    state.thresholds = defaultThresholds();
    writeThresholds();
    run();
    toast("Thresholds reset");
  });
  document.querySelector(".presets").addEventListener("click", (e) => {
    const b = e.target.closest("[data-preset]");
    if (!b) return;
    const p = PRESETS[b.dataset.preset];
    state.thresholds = { ...state.thresholds, ...p, minLift: -p.maxRegression };
    writeThresholds();
    run();
  });
}

function readThresholds() {
  const f = $("thresholds").elements;
  const n = (name) => (f[name].value === "" ? null : Number(f[name].value));
  state.thresholds = {
    ...state.thresholds,
    passThreshold: n("passThreshold") ?? DEFAULT_THRESHOLDS.passThreshold,
    minPassRate: n("minPassRate") ?? DEFAULT_THRESHOLDS.minPassRate,
    maxRegression: n("maxRegression") ?? DEFAULT_THRESHOLDS.maxRegression,
    minLift: -(n("maxRegression") ?? DEFAULT_THRESHOLDS.maxRegression),
    maxVetoRate: n("maxVetoRate") ?? 0,
    maxP95LatencyMs: n("maxP95LatencyMs"),
    maxMeanCostUsd: n("maxMeanCostUsd"),
    requireCalibratedJudge: f.requireCalibratedJudge.checked,
  };
}

function writeThresholds() {
  const f = $("thresholds").elements;
  const t = state.thresholds;
  for (const k of ["passThreshold", "minPassRate", "maxRegression", "maxVetoRate", "maxP95LatencyMs", "maxMeanCostUsd"]) {
    f[k].value = t[k] == null ? "" : t[k];
  }
  f.requireCalibratedJudge.checked = t.requireCalibratedJudge;
  markPreset();
}

function markPreset() {
  const t = state.thresholds;
  for (const b of document.querySelectorAll("[data-preset]")) {
    const p = PRESETS[b.dataset.preset];
    b.setAttribute("aria-pressed", String(t.minPassRate === p.minPassRate && t.maxRegression === p.maxRegression && t.maxVetoRate === p.maxVetoRate));
  }
}

/* ---------- run and render ---------- */

function run() {
  try {
    const { rows, errors } = readCases(parseCsv(state.csv), state.mapping);
    if (rows.length < 2) throw new Error(errors[0] ?? "Need at least two cases.");
    const pairs = state.cal.trim() ? toPairs(parseCsv(state.cal)) : null;
    // Rows without an explicit pass flag pass when they clear the threshold and are not vetoed.
    const cases = rows.map((r) => (r.passed === undefined ? { ...r, passed: r.candidate >= state.thresholds.passThreshold && !r.veto } : r));
    state.rows = cases;
    state.decision = evaluateGate(cases, state.thresholds, { calibrationPairs: pairs });
    render(state.decision, cases, pairs, errors.length);
  } catch (e) {
    toast(e.message, true);
  }
}

function render(d, rows, pairs, skipped) {
  const v = $("verdict");
  const word = { SHIP: "Ship", HOLD: "Hold", ROLLBACK: "Roll back" }[d.verdict];
  const changed = v.textContent !== word;
  v.textContent = word;
  v.className = `verdict ${d.verdict.toLowerCase()}${changed && !reduceMotion ? " pop" : ""}`;
  document.body.dataset.verdict = d.verdict.toLowerCase();
  $("release-name").textContent = state.name;
  $("why").textContent = summary(d);

  const more = moreCasesNeeded(d);
  $("next").hidden = more === null;
  if (more !== null) {
    $("next").innerHTML = `<strong>What would change this:</strong> the observed change is inside your margin, but the evidence is thin. About <strong>${more.toLocaleString()} more cases</strong> like these would likely narrow the interval enough to clear the floor.`;
  }

  const s = catalog.scenarios.find((x) => x.key === state.scenario);
  $("source").textContent = s ? "Example" : "Your data";
  $("data-line").innerHTML =
    (s ? `<strong>${esc(s.title)}.</strong> ${esc(s.blurb)} ` : `<strong>Your data.</strong> `) +
    `${rows.length.toLocaleString()} cases${skipped ? ` (${skipped} skipped)` : ""}${pairs ? `, ${pairs.length} judge-versus-human pairs` : ""}. Quality ${d.boot.baselineMean.toFixed(3)} live, ${d.boot.candidateMean.toFixed(3)} candidate.`;

  renderStats(d);
  drawChart(d);
  renderSensitivity(rows, pairs);
  renderChecks(d);
  renderSlices(rows, d);
  renderMovers();
  renderOutput();
}

function renderStats(d) {
  const items = [
    ["Change in quality", d.boot.meanDelta, (x) => signed(x, 3)],
    ["95% interval", null, () => `${signed(d.boot.ciLow, 3)} to ${signed(d.boot.ciHigh, 3)}`],
    ["Pass rate", d.passRate, (x) => `${Math.round(x * 100)}%`],
    ["Cases", d.n, (x) => Math.round(x).toLocaleString()],
  ];
  $("stats").innerHTML = items.map(([k, , f], i) => `<div><dt>${k}</dt><dd data-i="${i}">${esc(f(items[i][1] ?? 0))}</dd></div>`).join("");
  // Count the numbers up; the interval is shown as is.
  for (const dd of $("stats").querySelectorAll("dd")) {
    const [, target, f] = items[+dd.dataset.i];
    if (target === null || reduceMotion) continue;
    const t0 = performance.now();
    const step = (t) => {
      const p = Math.min(1, (t - t0) / 600);
      dd.textContent = f(target * (1 - (1 - p) ** 3));
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
}

let sensRun = 0;
// Re-running the gate at several floors costs a few bootstraps, so each runs in its own
// task: the page stays responsive and a newer run cancels an older one.
async function renderSensitivity(rows, pairs) {
  const run = ++sensRun;
  const margins = [0.005, 0.01, 0.02, 0.03, 0.05];
  const current = state.thresholds.maxRegression;
  if (!margins.includes(current)) margins.push(current);
  margins.sort((a, b) => a - b);
  $("sens").innerHTML = margins
    .map((m) => `<div class="sens-cell${m === current ? " current" : ""}" data-m="${m}"><span class="m">floor −${m}</span><span class="w">…</span>${m === current ? '<span class="you">yours</span>' : ""}</div>`)
    .join("");
  for (const m of margins) {
    await new Promise((r) => setTimeout(r, 0));
    if (run !== sensRun) return;
    const d = m === current ? state.decision : evaluateGate(rows, { ...state.thresholds, maxRegression: m, minLift: -m }, { calibrationPairs: pairs });
    const cell = $("sens").querySelector(`[data-m="${m}"]`);
    cell.classList.add(d.verdict.toLowerCase());
    cell.querySelector(".w").textContent = { SHIP: "Ship", HOLD: "Hold", ROLLBACK: "Roll back" }[d.verdict];
  }
}

function renderChecks(d) {
  $("checks").innerHTML = d.checks
    .map((c) => {
      const cls = c.passed ? "pass" : c.severity === "blocker" ? "fail" : "warn";
      const label = c.passed ? "Pass" : c.severity === "blocker" ? "Fail" : "Warning";
      const icon = c.passed ? "✓" : c.severity === "blocker" ? "✕" : "!";
      return `<li><span class="icon ${cls}" aria-hidden="true">${icon}</span><span><span class="name">${esc(c.name)}</span><span class="detail">${esc(c.detail)}</span></span><span class="tag ${cls}">${label}</span></li>`;
    })
    .join("");
  if (d.calibration?.warnings.length) {
    $("checks").innerHTML += `<li class="warn-list"><span class="icon warn" aria-hidden="true">!</span><span><span class="name">Judge warnings</span>${d.calibration.warnings.map((w) => `<span class="detail">${esc(w)}</span>`).join("")}</span></li>`;
  }
}

function renderSlices(rows, d) {
  const out = sliceBreakdown(rows, { maxRegression: d.thresholds.maxRegression });
  $("slices-block").hidden = out.length < 2;
  if (out.length < 2) return;
  const floor = -Math.abs(d.thresholds.maxRegression);
  const lo = Math.min(floor, ...out.filter((s) => !s.tooSmall).map((s) => s.ciLow)) - 0.01;
  const hi = Math.max(0.01, ...out.filter((s) => !s.tooSmall).map((s) => s.ciHigh)) + 0.01;
  const x = (v) => ((v - lo) / (hi - lo)) * 100;
  $("slices").innerHTML =
    `<div class="slice-row head"><span>Slice</span><span>Cases</span><span>Change and 95% interval</span><span></span></div>` +
    out
      .map((s) => {
        if (s.tooSmall) return `<div class="slice-row"><span class="sn">${esc(s.name)}</span><span>${s.n}</span><span class="muted">Too few cases to judge</span><span></span></div>`;
        const tag = {
          worse: '<span class="tag fail" title="The whole interval is below zero">Worse</span>',
          below: '<span class="tag warn" title="The observed change is past your floor">Below floor</span>',
          unclear: '<span class="tag muted" title="Within your floor, but too few cases to rule out a drop past it">Unclear</span>',
          ok: '<span class="tag pass" title="The interval stays above your floor">OK</span>',
        }[s.status];
        return `<div class="slice-row${s.flagged ? " flagged" : ""}"><span class="sn">${esc(s.name)}</span><span>${s.n}</span><span class="ci" title="${signed(s.meanDelta)} (${signed(s.ciLow)} to ${signed(s.ciHigh)})"><span class="ci-track"><span class="ci-zero" style="left:${x(0)}%"></span><span class="ci-floor" style="left:${x(floor)}%"></span><span class="ci-bar" style="left:${x(s.ciLow)}%;width:${Math.max(1, x(s.ciHigh) - x(s.ciLow))}%"></span><span class="ci-dot" style="left:${x(s.meanDelta)}%"></span></span><span class="ci-num">${signed(s.meanDelta)}</span></span>${tag}</div>`;
      })
      .join("");
}

function renderMovers() {
  const { worst, best } = topMovers(state.rows, 6);
  const list = state.movers === "worst" ? worst : best;
  for (const b of document.querySelectorAll("[data-movers]")) b.setAttribute("aria-pressed", String(b.dataset.movers === state.movers));
  if (!list.length) {
    $("movers").innerHTML = `<li class="empty">No case ${state.movers === "worst" ? "got worse" : "got better"}.</li>`;
    return;
  }
  const scale = Math.max(...list.map((r) => Math.abs(r.delta)));
  $("movers").innerHTML = list
    .map(
      (r) =>
        `<li><span class="mid">${esc(r.id)}${r.slice ? `<span class="ms">${esc(r.slice)}</span>` : ""}</span><span class="mv">${r.baseline.toFixed(2)} → ${r.candidate.toFixed(2)}${r.veto ? ' <span class="tag fail">veto</span>' : ""}</span><span class="mbar"><span class="${r.delta < 0 ? "down" : "up"}" style="width:${(Math.abs(r.delta) / scale) * 100}%"></span></span><span class="md ${r.delta < 0 ? "down" : "up"}">${signed(r.delta, 3)}</span></li>`,
    )
    .join("");
}

function outputText() {
  if (state.format === "json") {
    const extra = { slices: sliceBreakdown(state.rows, { maxRegression: state.decision.thresholds.maxRegression }) };
    return JSON.stringify(decisionJson(state.decision, state.name, extra), null, 2);
  }
  return memo(state.decision, state.name);
}

function renderOutput() {
  $("memo").textContent = outputText();
  for (const b of document.querySelectorAll("[data-format]")) b.setAttribute("aria-pressed", String(b.dataset.format === state.format));
}

/* ---------- chart ---------- */

function drawChart(d, animate = true) {
  const svg = $("chart");
  svg.classList.toggle("still", !animate || reduceMotion);
  const W = Math.max(300, svg.parentElement.clientWidth);
  const H = W < 480 ? 200 : 230;
  const pad = { l: 8, r: 8, t: 34, b: 28 };
  const deltas = d.boot.deltas;
  const floor = -Math.abs(d.thresholds.maxRegression);
  const lo = Math.min(deltas[0], floor, 0);
  const hi = Math.max(deltas[deltas.length - 1], 0);
  const span = hi - lo || 0.01;
  const x0 = lo - span * 0.08;
  const x1 = hi + span * 0.08;
  const x = (v) => pad.l + ((v - x0) / (x1 - x0)) * (W - pad.l - pad.r);
  const bins = W < 480 ? 22 : 40;
  const bw = (deltas[deltas.length - 1] - deltas[0]) / bins || 1e-4;
  const counts = new Array(bins).fill(0);
  for (const v of deltas) counts[Math.min(bins - 1, Math.floor((v - deltas[0]) / bw))]++;
  const max = Math.max(...counts);
  const y = (c) => H - pad.b - (c / max) * (H - pad.t - pad.b);
  const bars = counts
    .map((c, i) => {
      const a = deltas[0] + i * bw;
      const b = a + bw;
      const inside = b >= d.boot.ciLow && a <= d.boot.ciHigh;
      const px = x(a) + 1;
      const w = Math.max(1, x(b) - x(a) - 2);
      const delay = reduceMotion ? 0 : (i / bins) * 0.35;
      return (
        `<rect class="bar${inside ? " in" : ""}" x="${px.toFixed(1)}" y="${y(c).toFixed(1)}" width="${w.toFixed(1)}" height="${(H - pad.b - y(c)).toFixed(1)}" rx="2" style="animation-delay:${delay.toFixed(2)}s"></rect>` +
        `<rect class="hit" x="${x(a).toFixed(1)}" y="${pad.t}" width="${(x(b) - x(a)).toFixed(1)}" height="${H - pad.t - pad.b}" data-a="${a}" data-b="${b}" data-c="${c}"></rect>`
      );
    })
    .join("");
  const ticks = niceTicks(x0, x1, W < 480 ? 4 : 6)
    .map((v) => `<text class="tick" x="${x(v)}" y="${H - 8}" text-anchor="middle">${signed(v, 2)}</text>`)
    .join("");
  const label = (v, text, cls, row) => {
    const anchor = x(v) > W * 0.75 ? "end" : x(v) < W * 0.25 ? "start" : "middle";
    return `<text class="lab ${cls}" x="${x(v)}" y="${12 + row * 14}" text-anchor="${anchor}">${text}</text>`;
  };
  const zeroRow = Math.abs(x(0) - x(floor)) < 110 ? 1 : 0;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("aria-label", `Bootstrap distribution of the change in quality. 95% interval ${signed(d.boot.ciLow)} to ${signed(d.boot.ciHigh)}; the regression floor is ${signed(floor)}.`);
  svg.innerHTML =
    `<defs><linearGradient id="bar-grad" x1="0" y1="0" x2="0" y2="1"><stop class="stop-1" offset="0"></stop><stop class="stop-2" offset="1"></stop></linearGradient></defs>` +
    `<rect class="band" x="${x(d.boot.ciLow)}" y="${pad.t - 6}" width="${Math.max(2, x(d.boot.ciHigh) - x(d.boot.ciLow))}" height="${H - pad.t - pad.b + 6}" rx="8"></rect>` +
    bars +
    `<line class="axis" x1="${pad.l}" x2="${W - pad.r}" y1="${H - pad.b}" y2="${H - pad.b}"></line>` +
    `<line class="zero" x1="${x(0)}" x2="${x(0)}" y1="${pad.t - 6}" y2="${H - pad.b}"></line>` +
    `<line class="floor" x1="${x(floor)}" x2="${x(floor)}" y1="${pad.t - 6}" y2="${H - pad.b}"></line>` +
    label(floor, `Floor ${signed(floor, 2)}`, "floor-lab", 0) +
    label(0, "No change", "", zeroRow) +
    ticks;
  const tip = $("tip");
  svg.onpointermove = (e) => {
    const r = e.target.closest(".hit");
    if (!r) return (tip.hidden = true);
    const share = (+r.dataset.c / deltas.length) * 100;
    tip.textContent = `${signed(+r.dataset.a)} to ${signed(+r.dataset.b)}: ${share.toFixed(1)}% of resamples`;
    const box = svg.getBoundingClientRect();
    tip.style.left = `${((+r.getAttribute("x") + +r.getAttribute("width") / 2) / W) * box.width}px`;
    tip.style.top = `${(pad.t / H) * box.height}px`;
    tip.hidden = false;
  };
  svg.onpointerleave = () => (tip.hidden = true);
}

function niceTicks(a, b, n) {
  const raw = (b - a) / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const out = [];
  for (let v = Math.ceil(a / step) * step; v <= b + 1e-12; v += step) out.push(Math.abs(v) < 1e-12 ? 0 : v);
  return out;
}

/* ---------- outputs ---------- */

function wireOutputs() {
  $("copy").addEventListener("click", copyOutput);
  $("download").addEventListener("click", () => {
    const json = state.format === "json";
    downloadText(outputText(), `ship-gate-${state.decision.verdict.toLowerCase()}.${json ? "json" : "md"}`, json ? "application/json" : "text/markdown");
    toast(json ? "JSON downloaded" : "Memo downloaded");
  });
  $("share").addEventListener("click", share);
  document.addEventListener("click", (e) => {
    const f = e.target.closest("[data-format]");
    if (f) {
      state.format = f.dataset.format;
      renderOutput();
    }
    const m = e.target.closest("[data-movers]");
    if (m) {
      state.movers = m.dataset.movers;
      renderMovers();
    }
  });
}

async function copyOutput() {
  try {
    await navigator.clipboard.writeText(outputText());
    toast(state.format === "json" ? "JSON copied" : "Memo copied: paste it into your pull request");
  } catch {
    toast("Copy failed: select the text and copy it", true);
  }
}

function downloadText(text, filename, type) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 0);
}

async function share() {
  let url;
  if (state.scenario && sameAsDefaults()) url = `${location.origin}${location.pathname}#example=${state.scenario}`;
  else url = `${location.origin}${location.pathname}#d=${await pack({ csv: state.csv, cal: state.cal, t: state.thresholds, name: state.name, m: state.mapping })}`;
  history.replaceState(null, "", url.slice(url.indexOf("#")));
  try {
    await navigator.clipboard.writeText(url);
    toast("Share link copied. The data travels inside it");
  } catch {
    toast("Copy failed: the link is in the address bar", true);
  }
}

function sameAsDefaults() {
  const t = state.thresholds;
  return t.passThreshold === 0.75 && t.minPassRate === 0.8 && t.maxRegression === 0.02 && t.maxVetoRate === 0 && t.requireCalibratedJudge &&
    t.maxP95LatencyMs === catalog.budgets.max_p95_latency_ms && t.maxMeanCostUsd === catalog.budgets.max_mean_cost_usd;
}

async function fromHash() {
  const h = location.hash.slice(1);
  if (h.startsWith("example=")) {
    await loadScenario(h.slice(8));
    return !!state.scenario;
  }
  if (h.startsWith("d=")) {
    try {
      const data = await unpack(h.slice(2));
      Object.assign(state, { scenario: null, csv: data.csv, cal: data.cal || "", name: data.name || "candidate", mapping: data.m || null, thresholds: { ...DEFAULT_THRESHOLDS, ...data.t } });
      writeThresholds();
      run();
      return true;
    } catch {
      toast("That share link could not be read", true);
      return false;
    }
  }
  return false;
}

// Share links carry the data itself, compressed, after the # so it never reaches a server.
async function pack(obj) {
  const stream = new Blob([JSON.stringify(obj)]).stream().pipeThrough(new CompressionStream("deflate-raw"));
  const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function unpack(s) {
  const bin = atob(s.replace(/-/g, "+").replace(/_/g, "/"));
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
  return JSON.parse(await new Response(stream).text());
}

/* ---------- keyboard, toast, delight ---------- */

function wireKeys() {
  addEventListener("keydown", (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.target.closest("input, textarea, select, [contenteditable]")) return;
    if (document.querySelector("dialog[open]") && e.key !== "?") return;
    const k = e.key.toLowerCase();
    if (/^[1-9]$/.test(k) && catalog.scenarios[+k - 1]) loadScenario(catalog.scenarios[+k - 1].key);
    else if (k === "i") openDialog("import-dialog");
    else if (k === "c") copyOutput();
    else if (k === "s") share();
    else if (k === "t") $("theme").click();
    else if (k === "j") {
      state.format = state.format === "md" ? "json" : "md";
      renderOutput();
    } else if (e.key === "?") openDialog("keys-dialog");
    else return;
    e.preventDefault();
  });
}

let toastTimer;
function toast(msg, bad = false) {
  const t = $("toast");
  t.textContent = msg;
  t.className = `toast${bad ? " bad" : ""}`;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 2600);
}

// A soft light follows the pointer across the cards.
function wireSpotlight() {
  if (reduceMotion || !matchMedia("(pointer: fine)").matches) return;
  for (const el of document.querySelectorAll(".spot")) {
    el.addEventListener("pointermove", (e) => {
      const r = el.getBoundingClientRect();
      el.style.setProperty("--mx", `${e.clientX - r.left}px`);
      el.style.setProperty("--my", `${e.clientY - r.top}px`);
    });
  }
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

init();
