import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { decisionJson, evaluateGate, inferColumns, parseCsv, readCases, sliceBreakdown, toCases, topMovers } from "../gate.js";

test("common header names are mapped to the gate's columns", () => {
  const m = inferColumns(["ID", "Segment", "Live", "New", "latency"]);
  assert.deepEqual(m, { baseline: "live", candidate: "new", id: "id", slice: "segment", passed: null, veto: null, latencyMs: "latency", costUsd: null });
});

test("0–100 scores are rescaled and reported", () => {
  const { rows, errors, notes } = readCases(parseCsv("id,before,after\na,80,85\nb,70,64\n"));
  assert.deepEqual(errors, []);
  assert.equal(notes.length, 1);
  assert.deepEqual(rows.map((r) => [r.baseline, r.candidate]), [[0.8, 0.85], [0.7, 0.64]]);
});

test("bad rows are listed without stopping the others", () => {
  const { rows, errors } = readCases(parseCsv("baseline_score,candidate_score\n0.5,0.6\nx,0.7\n0.4,1.4\n"));
  assert.equal(rows.length, 1);
  assert.equal(errors.length, 2);
  assert.match(errors[0], /^Row 3: live score/);
  assert.throws(() => toCases(parseCsv("baseline_score,candidate_score\nx,0.7\n")), /Row 2/);
});

test("a missing score column asks for a mapping", () => {
  const { errors } = readCases(parseCsv("foo,bar\n0.1,0.2\n"));
  assert.match(errors[0], /baseline_score/);
});

test("top movers are ordered and split by direction", () => {
  const rows = [
    { id: "a", baseline: 0.5, candidate: 0.2 },
    { id: "b", baseline: 0.5, candidate: 0.9 },
    { id: "c", baseline: 0.5, candidate: 0.45 },
  ];
  const { worst, best } = topMovers(rows, 2);
  assert.deepEqual(worst.map((r) => r.id), ["a", "c"]);
  assert.deepEqual(best.map((r) => r.id), ["b"]);
});

test("a slice that regresses is flagged while the others are not", () => {
  const rows = [];
  for (let i = 0; i < 80; i++) {
    const slice = i % 2 ? "good" : "bad";
    const wobble = ((i * 37) % 11) / 100;
    rows.push({ id: `t${i}`, slice, baseline: 0.7 + wobble, candidate: 0.7 + wobble + (slice === "bad" ? -0.1 : 0.01) });
  }
  const out = sliceBreakdown(rows, { maxRegression: 0.02 });
  assert.deepEqual(out.map((s) => [s.name, s.status, s.flagged]), [["bad", "worse", true], ["good", "ok", false]]);
});

test("a slice with too few cases to rule out a drop is unclear, not flagged", () => {
  const rows = Array.from({ length: 8 }, (_, i) => ({ id: `t${i}`, slice: "thin", baseline: 0.5, candidate: 0.5 + (i % 2 ? 0.08 : -0.08) }));
  const [s] = sliceBreakdown(rows, { maxRegression: 0.02 });
  assert.equal(s.status, "unclear");
  assert.equal(s.flagged, false);
});

test("sample scenarios carry slices and export a complete JSON decision", () => {
  const csv = readFileSync(new URL("../samples/retrieval-bug.csv", import.meta.url), "utf8");
  const rows = toCases(parseCsv(csv));
  assert.deepEqual([...new Set(rows.map((r) => r.slice))].sort(), ["billing", "login", "refunds", "shipping"]);
  const d = evaluateGate(rows, {});
  const j = decisionJson(d, "retrieval bug");
  assert.equal(j.verdict, "ROLLBACK");
  assert.equal(j.cases, 160);
  assert.equal(j.quality.resamples, 2000);
  assert.ok(j.checks.every((c) => typeof c.passed === "boolean"));
  assert.doesNotThrow(() => JSON.stringify(j));
  // Numbers are rounded, so the JSON has no floating-point noise.
  assert.ok(!/\d\.\d{7,}/.test(JSON.stringify(j)));
});
