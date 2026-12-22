// The celesta promotion gate, ported to JavaScript so it runs in the browser with no
// server. It mirrors celesta.gates.PromotionGate and celesta.calibration.JudgeCalibrator;
// playground/test/parity.test.mjs checks it against the Python package on every sample.

/** Seedable PRNG (mulberry32), so a page always shows the same interval for the same data. */
export function rng(seed = 42) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export const mean = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0);

/** numpy.percentile with linear interpolation. */
export function percentile(sorted, q) {
  if (sorted.length === 0) return NaN;
  const pos = (q / 100) * (sorted.length - 1);
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

/**
 * Paired bootstrap of candidate − baseline when both lists have the same length,
 * unpaired otherwise. Returns the observed delta, the confidence interval and every
 * resampled delta (for the chart).
 */
export function bootstrapCompare(base, cand, { nResamples = 2000, alpha = 0.05, margin = 0, seed = 42 } = {}) {
  if (!base.length || !cand.length) throw new Error("Both baseline and candidate need at least one score.");
  const r = rng(seed);
  const pick = (n) => Math.floor(r() * n);
  const paired = base.length === cand.length;
  const deltas = new Float64Array(nResamples);
  if (paired) {
    const diffs = cand.map((c, i) => c - base[i]);
    for (let b = 0; b < nResamples; b++) {
      let s = 0;
      for (let i = 0; i < diffs.length; i++) s += diffs[pick(diffs.length)];
      deltas[b] = s / diffs.length;
    }
  } else {
    for (let b = 0; b < nResamples; b++) {
      let sb = 0;
      let sc = 0;
      for (let i = 0; i < base.length; i++) sb += base[pick(base.length)];
      for (let i = 0; i < cand.length; i++) sc += cand[pick(cand.length)];
      deltas[b] = sc / cand.length - sb / base.length;
    }
  }
  const sorted = Array.from(deltas).sort((a, b) => a - b);
  return {
    baselineMean: mean(base),
    candidateMean: mean(cand),
    meanDelta: mean(cand) - mean(base),
    ciLow: percentile(sorted, 100 * (alpha / 2)),
    ciHigh: percentile(sorted, 100 * (1 - alpha / 2)),
    alpha,
    paired,
    pNonInferior: sorted.filter((d) => d < -Math.abs(margin)).length / nResamples,
    deltas: sorted,
  };
}

export const DEFAULT_THRESHOLDS = {
  minPassRate: 0.8,
  maxVetoRate: 0,
  maxRegression: 0.02,
  minLift: -0.02,
  maxP95LatencyMs: null,
  maxMeanCostUsd: null,
  requireCalibratedJudge: true,
  passThreshold: 0.75,
};

/** Judge-versus-human agreement, as celesta.calibration.JudgeCalibrator.evaluate. */
export function calibrate(pairs, { passThreshold = 0.75, minKappa = 0.6, maxEce = 0.12, maxFalsePassRate = 0.15, nBins = 10 } = {}) {
  if (!pairs.length) throw new Error("Calibration needs at least one pair.");
  const h = pairs.map((p) => +(p.human >= passThreshold));
  const j = pairs.map((p) => +(p.judge >= passThreshold));
  const conf = pairs.map((p) => Math.min(1, Math.max(0, p.confidence ?? p.judge)));
  const n = pairs.length;
  const po = mean(h.map((x, i) => +(x === j[i])));
  const ph = mean(h);
  const pj = mean(j);
  const pe = ph * pj + (1 - ph) * (1 - pj);
  const kappa = Math.abs(1 - pe) <= 1e-12 ? (po >= 1 - 1e-12 ? 1 : 0) : (po - pe) / (1 - pe);
  const neg = h.map((x, i) => [x, j[i]]).filter(([x]) => x === 0);
  const pos = h.map((x, i) => [x, j[i]]).filter(([x]) => x === 1);
  const falsePass = neg.length ? mean(neg.map(([, y]) => +(y === 1))) : 0;
  const falseFail = pos.length ? mean(pos.map(([, y]) => +(y === 0))) : 0;
  let ece = 0;
  for (let b = 0; b < nBins; b++) {
    // Same edges as numpy.linspace(0, 1, nBins + 1): i * step, with the last edge exactly 1.
    const step = 1 / nBins;
    const lo = b * step;
    const hi = b === nBins - 1 ? 1 : (b + 1) * step;
    const idx = conf.map((c, i) => [c, i]).filter(([c]) => (b === nBins - 1 ? c >= lo && c <= hi : c >= lo && c < hi));
    if (!idx.length) continue;
    ece += (idx.length / n) * Math.abs(mean(idx.map(([, i]) => h[i])) - mean(idx.map(([c]) => c)));
  }
  const bias = mean(pairs.map((p) => p.judge - p.human));
  const warnings = [];
  if (n < 20) warnings.push(`Only ${n} pairs: calibration estimates are noisy.`);
  if (kappa < minKappa) warnings.push(`Judge and humans agree too little: κ ${kappa.toFixed(2)} is below ${minKappa.toFixed(2)}.`);
  if (ece > maxEce) warnings.push(`Judge confidence is miscalibrated: ECE ${ece.toFixed(2)} is above ${maxEce.toFixed(2)}.`);
  if (falsePass > maxFalsePassRate) warnings.push(`Judge passes ${pct(falsePass)} of answers humans fail (limit ${pct(maxFalsePassRate)}).`);
  if (bias > 0.1) warnings.push(`Judge scores ${bias.toFixed(2)} higher than humans on average.`);
  else if (bias < -0.1) warnings.push(`Judge scores ${(-bias).toFixed(2)} lower than humans on average.`);
  return {
    n,
    kappa,
    ece,
    falsePass,
    falseFail,
    bias,
    trustworthy: kappa >= minKappa && ece <= maxEce && falsePass <= maxFalsePassRate,
    warnings,
  };
}

/**
 * The promotion gate. `rows` are paired cases: { baseline, candidate, passed?, veto?, latencyMs?, costUsd? }.
 * Returns the verdict, every check, the bootstrap evidence and rollback triggers.
 */
export function evaluateGate(rows, thresholds = {}, { calibrationPairs = null, seed = 42 } = {}) {
  const t = { ...DEFAULT_THRESHOLDS, ...thresholds };
  const base = rows.map((r) => r.baseline).filter((x) => Number.isFinite(x));
  const cand = rows.map((r) => r.candidate).filter((x) => Number.isFinite(x));
  const boot = bootstrapCompare(base, cand, { margin: t.maxRegression, seed });
  const passed = rows.map((r) => (r.passed ?? r.candidate >= t.passThreshold));
  const passRate = mean(passed.map(Number));
  const vetoRate = mean(rows.map((r) => +!!r.veto));
  const checks = [];

  const nonInferior = boot.ciLow >= -Math.abs(t.maxRegression) && boot.meanDelta >= t.minLift;
  checks.push({
    name: "Quality against what is live",
    key: "statistical_non_regression",
    passed: nonInferior,
    severity: "blocker",
    detail: `Change ${signed(boot.meanDelta)}, 95% interval ${signed(boot.ciLow)} to ${signed(boot.ciHigh)}; the floor is ${signed(-Math.abs(t.maxRegression))}.`,
  });
  checks.push({
    name: "Rubric pass rate",
    key: "rubric_pass_rate",
    passed: passRate >= t.minPassRate,
    severity: "blocker",
    detail: `${pct(passRate)} pass; the minimum is ${pct(t.minPassRate)}.`,
  });
  checks.push({
    name: "Hard failures",
    key: "hard_veto_rate",
    passed: vetoRate <= t.maxVetoRate,
    severity: "blocker",
    detail: `${pct(vetoRate)} of answers hit a hard veto; the limit is ${pct(t.maxVetoRate)}.`,
  });

  let calibration = null;
  if (calibrationPairs && calibrationPairs.length) {
    calibration = calibrate(calibrationPairs, { passThreshold: t.passThreshold });
    checks.push({
      name: "Judge agreement with humans",
      key: "judge_calibration",
      passed: calibration.trustworthy,
      severity: t.requireCalibratedJudge ? "blocker" : "warning",
      detail: `κ ${calibration.kappa.toFixed(2)}, ECE ${calibration.ece.toFixed(2)}, false passes ${pct(calibration.falsePass)}.`,
    });
  }

  const lat = rows.map((r) => r.latencyMs).filter((x) => Number.isFinite(x));
  if (t.maxP95LatencyMs != null && lat.length) {
    const p95 = percentile([...lat].sort((a, b) => a - b), 95);
    checks.push({
      name: "Latency",
      key: "p95_latency_budget",
      passed: p95 <= t.maxP95LatencyMs,
      severity: "blocker",
      detail: `p95 latency ${Math.round(p95).toLocaleString()} ms; the budget is ${Math.round(t.maxP95LatencyMs).toLocaleString()} ms.`,
    });
  }
  const cost = rows.map((r) => r.costUsd).filter((x) => Number.isFinite(x));
  if (t.maxMeanCostUsd != null && cost.length) {
    const m = mean(cost);
    checks.push({
      name: "Cost per task",
      key: "mean_cost_budget",
      passed: m <= t.maxMeanCostUsd,
      severity: "blocker",
      detail: `$${m.toFixed(4)} per task on average; the budget is $${t.maxMeanCostUsd.toFixed(4)}.`,
    });
  }

  const failedBlockers = checks.filter((c) => !c.passed && c.severity === "blocker");
  const severe = boot.ciHigh < 0 || vetoRate > Math.max(0.05, t.maxVetoRate);
  const verdict = failedBlockers.length === 0 ? "SHIP" : severe ? "ROLLBACK" : "HOLD";
  const rollbackTriggers = [
    `Roll back automatically if the canary's hard-veto rate goes above ${pct(Math.max(0.01, t.maxVetoRate))}.`,
    `Roll back automatically if canary quality falls below the baseline minus ${t.maxRegression.toFixed(2)}.`,
  ];
  if (t.maxP95LatencyMs != null) rollbackTriggers.push(`Page on-call and shed traffic if p95 latency stays above ${Math.round(t.maxP95LatencyMs)} ms for 5 minutes.`);
  return { verdict, checks, boot, passRate, vetoRate, calibration, rollbackTriggers, n: rows.length, thresholds: t };
}

/**
 * How many more paired cases would likely let the quality check pass, assuming the observed
 * change and spread hold: the interval narrows with the square root of the case count.
 * Returns null when the check already passes or more cases would not help (the observed
 * change is itself below the floor or the minimum lift).
 */
export function moreCasesNeeded(d) {
  const q = d.checks.find((c) => c.key === "statistical_non_regression");
  if (!q || q.passed) return null;
  const floor = -Math.abs(d.thresholds.maxRegression);
  const room = d.boot.meanDelta - floor;
  if (room <= 0 || d.boot.meanDelta < d.thresholds.minLift) return null;
  const half = (d.boot.ciHigh - d.boot.ciLow) / 2;
  const total = Math.ceil(d.n * (half / room) ** 2);
  return total > d.n ? total - d.n : null;
}

/** Plain-language reason for the verdict, for the headline. */
export function summary(d) {
  const failed = d.checks.filter((c) => !c.passed && c.severity === "blocker").map((c) => c.name.toLowerCase());
  if (d.verdict === "SHIP") return "Every check passed. The candidate is at least as good as what is live, within the margin you set.";
  if (d.verdict === "ROLLBACK") {
    if (d.boot.ciHigh < 0) return "The candidate is worse than what is live, even at the optimistic end of the interval.";
    return "Too many answers hit a hard failure to keep this in front of users.";
  }
  return `Not yet. ${failed.length === 1 ? "This check failed" : "These checks failed"}: ${failed.join(", ")}.`;
}

/** The decision memo as Markdown, matching celesta's GateDecision.to_markdown. */
export function memo(d, name = "candidate") {
  const lines = [
    `# Launch gate decision: \`${name}\``,
    "",
    `**Verdict:** \`${d.verdict}\``,
    "",
    "## Evidence",
    "",
    "| Metric | Value |",
    "|---|---:|",
    `| Cases | ${d.n} |`,
    `| Baseline mean quality | ${d.boot.baselineMean.toFixed(4)} |`,
    `| Candidate mean quality | ${d.boot.candidateMean.toFixed(4)} |`,
    `| Change (candidate − baseline) | ${signed(d.boot.meanDelta, 4)} |`,
    `| 95% bootstrap interval | ${signed(d.boot.ciLow, 4)} to ${signed(d.boot.ciHigh, 4)} |`,
    `| Candidate pass rate | ${pct(d.passRate)} |`,
    `| Candidate hard-veto rate | ${pct(d.vetoRate)} |`,
    "",
    "## Checks",
    "",
    "| Check | Result | Detail |",
    "|---|---|---|",
    ...d.checks.map((c) => `| ${c.name} | ${c.passed ? "pass" : c.severity === "blocker" ? "**fail**" : "warning"} | ${c.detail} |`),
    "",
    "## If it ships",
    "",
    ...d.rollbackTriggers.map((x) => `- ${x}`),
  ];
  if (d.calibration?.warnings.length) lines.push("", "## Judge warnings", "", ...d.calibration.warnings.map((w) => `- ${w}`));
  lines.push("", "_Computed with the celesta ship gate (github.com/svdesilva/celesta)._");
  return lines.join("\n") + "\n";
}

/** Parse CSV text into objects keyed by lower-cased header. Handles quotes and blank lines. */
export function parseCsv(text) {
  const rows = [];
  let row = [];
  let cell = "";
  let q = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (q) {
      if (ch === '"' && text[i + 1] === '"') { cell += '"'; i++; }
      else if (ch === '"') q = false;
      else cell += ch;
    } else if (ch === '"') q = true;
    else if (ch === ",") { row.push(cell); cell = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(cell); cell = "";
      if (row.some((c) => c.trim() !== "")) rows.push(row);
      row = [];
    } else cell += ch;
  }
  row.push(cell);
  if (row.some((c) => c.trim() !== "")) rows.push(row);
  if (rows.length < 2) return [];
  const head = rows[0].map((h) => h.trim().toLowerCase());
  return rows.slice(1).map((r) => Object.fromEntries(head.map((h, i) => [h, (r[i] ?? "").trim()])));
}

const num = (v) => (v === undefined || v === "" ? undefined : Number(v));
const bool = (v) => (v === undefined || v === "" ? undefined : /^(1|true|yes|y|pass|passed)$/i.test(v));

/** Turn parsed CSV records into gate rows. Throws with a readable message on bad input. */
export function toCases(records) {
  if (!records.length) throw new Error("No rows found. The first line must be a header.");
  const cols = Object.keys(records[0]);
  for (const need of ["baseline_score", "candidate_score"]) {
    if (!cols.includes(need)) throw new Error(`Missing a ${need} column. Columns found: ${cols.join(", ")}.`);
  }
  return records.map((r, i) => {
    const baseline = num(r.baseline_score);
    const candidate = num(r.candidate_score);
    for (const [k, v] of [["baseline_score", baseline], ["candidate_score", candidate]]) {
      if (!Number.isFinite(v) || v < 0 || v > 1) throw new Error(`Row ${i + 2}: ${k} must be a number from 0 to 1.`);
    }
    return {
      id: r.case_id || `case-${i + 1}`,
      baseline,
      candidate,
      passed: bool(r.candidate_passed),
      veto: bool(r.candidate_veto) ?? false,
      latencyMs: num(r.latency_ms),
      costUsd: num(r.cost_usd),
    };
  });
}

/** Turn parsed CSV records into calibration pairs. */
export function toPairs(records) {
  return records.map((r, i) => {
    const human = num(r.human_score);
    const judge = num(r.judge_score);
    if (!Number.isFinite(human) || !Number.isFinite(judge)) throw new Error(`Calibration row ${i + 2}: needs human_score and judge_score.`);
    return { id: r.sample_id || `pair-${i + 1}`, human, judge, confidence: num(r.judge_confidence) };
  });
}

export function pct(x) {
  return `${(x * 100).toFixed(x !== 0 && Math.abs(x) < 0.1 ? 1 : 0)}%`;
}
export function signed(x, digits = 3) {
  return `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(digits)}`;
}
