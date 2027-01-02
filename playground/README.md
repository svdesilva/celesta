# Ship-gate playground

A static page that runs the celesta promotion gate in the browser: paste paired eval scores for what is live and for a candidate, set thresholds, and get **Ship**, **Hold** or **Roll back** with the bootstrap interval, every check, and a decision memo you can copy or download. Share links carry the data after the `#`, compressed, so it never reaches a server.

- `gate.js`: the gate, ported from `celesta.gates.PromotionGate` and `celesta.calibration.JudgeCalibrator`. No dependencies.
- `app.js`, `index.html`, `style.css`: the page.
- `sds.css`: the design system shared with my other project sites. System fonts only, so the page ships no font files and makes no third-party requests.
- `samples/`: four synthetic scenarios and the verdicts the Python package gives them, made by `tools/make_samples.py`.
- `test/parity.test.mjs`: checks the JavaScript gate against those verdicts (`node --test playground/test/*.test.mjs`).

Run it locally with any static server, for example `python -m http.server -d playground`. Deploy it on Netlify with the repository's `netlify.toml`, which publishes this folder as is.

## CSV format

One row per test case, scores from 0 to 1:

```csv
case_id,baseline_score,candidate_score,candidate_passed,candidate_veto,latency_ms,cost_usd
t001,0.82,0.86,1,0,1840,0.0041
```

Only `baseline_score` and `candidate_score` are required. Without `candidate_passed`, a case passes when its candidate score clears the pass threshold and it has no veto. The optional judge check takes a second CSV with `human_score`, `judge_score` and `judge_confidence`.
