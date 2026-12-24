import assert from "node:assert/strict";
import test from "node:test";

import { evaluateGate, moreCasesNeeded } from "../gate.js";

// Deterministic pseudo-noise so the test does not depend on Math.random.
const wobble = (i) => (((i * 7919) % 101) / 100 - 0.5) * 0.3;
const cases = (n, lift) =>
  Array.from({ length: n }, (_, i) => ({ baseline: 0.7 + wobble(i), candidate: 0.7 + lift + wobble(i * 3 + 1) }));

test("a thin but promising eval set asks for more cases", () => {
  // Pass rate is not under test here, so its minimum is switched off.
  const d = evaluateGate(cases(30, 0.01), { maxRegression: 0.02, minPassRate: 0 });
  assert.equal(d.checks[0].passed, false);
  const more = moreCasesNeeded(d);
  assert.ok(more > 0, `expected a positive count, got ${more}`);
  // Adding that many cases with the same spread should clear the floor.
  const bigger = evaluateGate(cases(30 + more, 0.01), { maxRegression: 0.02, minPassRate: 0 });
  assert.equal(bigger.checks[0].passed, true);
});

test("no advice when the quality check already passes", () => {
  assert.equal(moreCasesNeeded(evaluateGate(cases(400, 0.03), { maxRegression: 0.02 })), null);
});

test("no advice when the candidate is clearly worse", () => {
  assert.equal(moreCasesNeeded(evaluateGate(cases(60, -0.15), { maxRegression: 0.02 })), null);
});

test("no advice when another blocking check also fails", () => {
  const d = evaluateGate(cases(30, 0.01), { maxRegression: 0.02, minPassRate: 0.99, passThreshold: 0.95 });
  assert.equal(d.checks[0].passed, false);
  assert.equal(moreCasesNeeded(d), null);
});
