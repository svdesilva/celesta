import { DEFAULT_THRESHOLDS, evaluateGate, memo, parseCsv, signed, summary, toCases, toPairs } from "./gate.js";

const $ = (id) => document.getElementById(id);
const state = { scenario: null, csv: "", cal: "", name: "candidate", thresholds: { ...DEFAULT_THRESHOLDS }, decision: null };
let catalog = { scenarios: [], budgets: {} };

async function init() {
  catalog = await (await fetch("samples/index.json")).json();
  $("chips").innerHTML = catalog.scenarios
    .map((s) => `<button type="button" class="chip" data-key="${s.key}" aria-pressed="false" title="${esc(s.blurb)}">${esc(s.title)}</button>`)
    .join("");
  $("chips").addEventListener("click", (e) => {
    const b = e.target.closest(".chip");
    if (b) loadScenario(b.dataset.key);
  });
  $("run").addEventListener("click", () => {
    state.scenario = null;
    state.csv = $("csv").value;
    state.cal = $("cal").value;
    state.name = "your candidate";
    markChip();
    run();
  });
  $("file").addEventListener("change", (e) => readFile(e.target.files[0], "csv"));
  $("cal-file").addEventListener("change", (e) => readFile(e.target.files[0], "cal"));
  $("thresholds").addEventListener("input", () => {
    readThresholds();
    run();
  });
  $("copy").addEventListener("click", () => copy(memo(state.decision, state.name), $("copy"), "Copied"));
  $("download").addEventListener("click", download);
  $("share").addEventListener("click", share);
  window.addEventListener("resize", () => state.decision && drawChart(state.decision));

  if (!(await fromHash())) await loadScenario(catalog.scenarios[0].key);
}

async function loadScenario(key) {
  const s = catalog.scenarios.find((x) => x.key === key);
  if (!s) return;
  state.scenario = key;
  state.name = s.title.toLowerCase().replace(/^a |^an /, "");
  state.csv = await (await fetch(`samples/${key}.csv`)).text();
  state.cal = s.calibration ? await (await fetch(`samples/${key}.calibration.csv`)).text() : "";
  state.thresholds = {
    ...DEFAULT_THRESHOLDS,
    maxP95LatencyMs: catalog.budgets.max_p95_latency_ms,
    maxMeanCostUsd: catalog.budgets.max_mean_cost_usd,
  };
  $("csv").value = state.csv;
  $("cal").value = state.cal;
  writeThresholds();
  markChip();
  history.replaceState(null, "", `#example=${key}`);
  run();
}

function markChip() {
  for (const c of document.querySelectorAll(".chip")) c.setAttribute("aria-pressed", String(c.dataset.key === state.scenario));
}

function readFile(file, which) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    $(which).value = String(reader.result);
    $("data-box").open = true;
  };
  reader.readAsText(file);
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
}

function run() {
  const err = $("error");
  err.hidden = true;
  try {
    const rows = toCases(parseCsv(state.csv));
    const pairs = state.cal.trim() ? toPairs(parseCsv(state.cal)) : null;
    // Rows without an explicit pass flag pass when they clear the threshold and are not vetoed.
    const cases = rows.map((r) => (r.passed === undefined ? { ...r, passed: r.candidate >= state.thresholds.passThreshold && !r.veto } : r));
    state.decision = evaluateGate(cases, state.thresholds, { calibrationPairs: pairs });
    render(state.decision, rows, pairs);
  } catch (e) {
    err.textContent = e.message;
    err.hidden = false;
    $("data-box").open = true;
  }
}

function render(d, rows, pairs) {
  const v = $("verdict");
  v.textContent = { SHIP: "Ship", HOLD: "Hold", ROLLBACK: "Roll back" }[d.verdict];
  v.className = `verdict ${d.verdict.toLowerCase()}`;
  $("why").textContent = summary(d);
  const s = catalog.scenarios.find((x) => x.key === state.scenario);
  $("data-line").innerHTML =
    (s ? `<strong>${esc(s.title)}.</strong> ${esc(s.blurb)} ` : "<strong>Your data.</strong> ") +
    `${rows.length} cases${pairs ? `, ${pairs.length} judge-versus-human pairs` : ""}. Quality ${d.boot.baselineMean.toFixed(3)} live, ${d.boot.candidateMean.toFixed(3)} candidate.`;
  $("checks").innerHTML = d.checks
    .map((c) => {
      const cls = c.passed ? "pass" : c.severity === "blocker" ? "fail" : "warn";
      const label = c.passed ? "Pass" : c.severity === "blocker" ? "Fail" : "Warning";
      return `<li><span class="tag ${cls}">${label}</span><span><span class="name">${esc(c.name)}</span><span class="detail">${esc(c.detail)}</span></span></li>`;
    })
    .join("");
  $("memo").textContent = memo(d, state.name);
  drawChart(d);
}

function drawChart(d) {
  const svg = $("chart");
  const W = Math.max(300, svg.parentElement.clientWidth);
  const H = W < 480 ? 200 : 220;
  const pad = { l: 8, r: 8, t: 34, b: 28 };
  const deltas = d.boot.deltas;
  const floor = -Math.abs(d.thresholds.maxRegression);
  const lo = Math.min(deltas[0], floor, 0);
  const hi = Math.max(deltas[deltas.length - 1], 0);
  const span = hi - lo || 0.01;
  const x0 = lo - span * 0.08;
  const x1 = hi + span * 0.08;
  const x = (v) => pad.l + ((v - x0) / (x1 - x0)) * (W - pad.l - pad.r);
  const bins = W < 480 ? 22 : 36;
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
      return `<rect class="bar${inside ? " in" : ""}" x="${px.toFixed(1)}" y="${y(c).toFixed(1)}" width="${w.toFixed(1)}" height="${(H - pad.b - y(c)).toFixed(1)}" rx="2"></rect>` +
        `<rect class="hit" x="${x(a).toFixed(1)}" y="${pad.t}" width="${(x(b) - x(a)).toFixed(1)}" height="${H - pad.t - pad.b}" data-a="${a}" data-b="${b}" data-c="${c}"></rect>`;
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
    `<rect class="band" x="${x(d.boot.ciLow)}" y="${pad.t - 6}" width="${Math.max(2, x(d.boot.ciHigh) - x(d.boot.ciLow))}" height="${H - pad.t - pad.b + 6}"></rect>` +
    bars +
    `<line class="axis" x1="${pad.l}" x2="${W - pad.r}" y1="${H - pad.b}" y2="${H - pad.b}"></line>` +
    `<line class="zero" x1="${x(0)}" x2="${x(0)}" y1="${pad.t - 6}" y2="${H - pad.b}"></line>` +
    `<line class="floor" x1="${x(floor)}" x2="${x(floor)}" y1="${pad.t - 6}" y2="${H - pad.b}"></line>` +
    label(floor, `Floor ${signed(floor, 2)}`, "floor-lab", 0) +
    label(0, "No change", "", zeroRow) +
    ticks;
  const tip = $("tip");
  svg.onmousemove = (e) => {
    const r = e.target.closest(".hit");
    if (!r) return (tip.hidden = true);
    const share = (+r.dataset.c / deltas.length) * 100;
    tip.textContent = `${signed(+r.dataset.a)} to ${signed(+r.dataset.b)}: ${share.toFixed(1)}% of resamples`;
    const box = svg.getBoundingClientRect();
    tip.style.left = `${((+r.getAttribute("x") + +r.getAttribute("width") / 2) / W) * box.width}px`;
    tip.style.top = `${(pad.t / H) * box.height}px`;
    tip.hidden = false;
  };
  svg.onmouseleave = () => (tip.hidden = true);
}

function niceTicks(a, b, n) {
  const raw = (b - a) / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const out = [];
  for (let v = Math.ceil(a / step) * step; v <= b + 1e-12; v += step) out.push(Math.abs(v) < 1e-12 ? 0 : v);
  return out;
}

function download() {
  const blob = new Blob([memo(state.decision, state.name)], { type: "text/markdown" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `ship-gate-${state.decision.verdict.toLowerCase()}.md`;
  a.click();
  URL.revokeObjectURL(a.href);
}

async function share() {
  let url;
  if (state.scenario && sameAsDefaults()) url = `${location.origin}${location.pathname}#example=${state.scenario}`;
  else url = `${location.origin}${location.pathname}#d=${await pack({ csv: state.csv, cal: state.cal, t: state.thresholds, name: state.name })}`;
  history.replaceState(null, "", url.slice(url.indexOf("#")));
  copy(url, $("share"), "Link copied");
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
      Object.assign(state, { scenario: null, csv: data.csv, cal: data.cal || "", name: data.name || "candidate", thresholds: { ...DEFAULT_THRESHOLDS, ...data.t } });
      $("csv").value = state.csv;
      $("cal").value = state.cal;
      writeThresholds();
      run();
      return true;
    } catch {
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

async function copy(text, button, done) {
  const before = button.textContent;
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = done;
  } catch {
    button.textContent = "Copy failed";
  }
  setTimeout(() => (button.textContent = before), 1600);
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

init();
