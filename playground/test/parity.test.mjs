// The JavaScript gate must reach the same decisions as the Python package on every
// sample. Means and rates match exactly; bootstrap intervals use a different random
// generator, so they may differ by a few thousandths.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { evaluateGate, parseCsv, toCases, toPairs } from "../gate.js";

const dir = new URL("../samples/", import.meta.url);
const expected = JSON.parse(readFileSync(new URL("expected.json", dir), "utf8"));
const { budgets, scenarios } = JSON.parse(readFileSync(new URL("index.json", dir), "utf8"));
const keyOf = {
  "Quality against what is live": "statistical_non_regression",
  "Rubric pass rate": "rubric_pass_rate",
  "Hard failures": "hard_veto_rate",
  "Judge agreement with humans": "judge_calibration",
  Latency: "p95_latency_budget",
  "Cost per task": "mean_cost_budget",
};

for (const s of scenarios) {
  test(`${s.key} matches celesta`, () => {
    const rows = toCases(parseCsv(readFileSync(new URL(`${s.key}.csv`, dir), "utf8")));
    const pairs = s.calibration ? toPairs(parseCsv(readFileSync(new URL(`${s.key}.calibration.csv`, dir), "utf8"))) : null;
    const d = evaluateGate(rows, { maxP95LatencyMs: budgets.max_p95_latency_ms, maxMeanCostUsd: budgets.max_mean_cost_usd }, { calibrationPairs: pairs });
    const want = expected[s.key];
    assert.equal(d.verdict, want.verdict);
    assert.deepEqual(Object.fromEntries(d.checks.map((c) => [keyOf[c.name], c.passed])), want.checks);
    assert.ok(Math.abs(d.boot.baselineMean - want.baseline_mean) < 1e-6);
    assert.ok(Math.abs(d.boot.candidateMean - want.candidate_mean) < 1e-6);
    assert.ok(Math.abs(d.passRate - want.pass_rate) < 1e-6);
    assert.ok(Math.abs(d.vetoRate - want.veto_rate) < 1e-6);
    assert.ok(Math.abs(d.boot.ciLow - want.ci_low) < 0.004, `ci_low ${d.boot.ciLow} vs ${want.ci_low}`);
    assert.ok(Math.abs(d.boot.ciHigh - want.ci_high) < 0.004, `ci_high ${d.boot.ciHigh} vs ${want.ci_high}`);
    if (want.kappa !== null) {
      assert.ok(Math.abs(d.calibration.kappa - want.kappa) < 1e-6);
      assert.ok(Math.abs(d.calibration.ece - want.ece) < 1e-6);
    }
  });
}

test("rejects a CSV without the score columns", () => {
  assert.throws(() => toCases(parseCsv("case,score\na,0.5\n")), /baseline_score/);
});

test("rejects scores outside 0 to 1", () => {
  assert.throws(() => toCases(parseCsv("baseline_score,candidate_score\n0.5,1.4\n")), /Row 2/);
});

test("handles quoted cells and CRLF line endings", () => {
  const rows = parseCsv('case_id,baseline_score,candidate_score\r\n"a, quoted",0.5,0.6\r\n');
  assert.equal(rows[0].case_id, "a, quoted");
  assert.equal(toCases(rows)[0].candidate, 0.6);
});
