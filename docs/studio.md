# celesta Studio

celesta Studio is a small web app that runs on your machine. It puts the library's four
everyday jobs behind one window: look at agent traces, label judged samples, check whether
the judge can be trusted, and write the ship/hold memo. Every number on screen comes from
the library itself (`TraceGraph`, `JudgeCalibrator`, `PromotionGate`), so Studio and the
Python API never disagree.

!!! note "Studio or the playground?"
    The [ship-gate playground](https://celesta-studio.netlify.app/) is a static page that runs
    only the gate, in your browser, with nothing to install. Studio runs the real Python
    package and also covers traces, labeling and calibration.

## Install and start

```bash
pip install "celesta[studio]"
celesta studio            # http://127.0.0.1:8765/, opens a browser window
```

The `studio` extra adds FastAPI, Uvicorn, Jinja2 and python-multipart. Options:

| Option | Effect |
|---|---|
| `--host HOST` | Interface to bind. The default, `127.0.0.1`, is reachable only from this machine. |
| `--port PORT` | Port to listen on (default `8765`). |
| `--no-browser` | Do not open a browser window. |
| `--demo` | Public-demo mode (see [below](#public-demo)). |

Studio reads only the files you upload and keeps them in memory: stopping the process
discards them, and **Clear this session** on the home page forgets them sooner. What you
build (labels, memos) comes out as files you download. Each page has a button that loads
synthetic sample data, so you can try everything before bringing your own files.

To embed Studio in another ASGI app, or test it, build it with
`celesta.studio.create_app()`.

## A typical session

1. **Traces:** find where a run spent its time and money, and whether it looped.
2. **Label:** mark a few dozen judged samples pass or fail yourself.
3. **Calibration:** see whether the judge agrees with you closely enough to trust.
4. **Memo:** run the gate on baseline and candidate results, with the judge check, and
   download the memo for the release review.

## Traces

![Trace timeline with the critical path highlighted](assets/studio/traces.png)

Upload a trace export and Studio lists every trace in it with its spans, critical path,
tokens, cost, errors, blocked spans and loops. Open one to see its timeline: spans in tree
order on a shared time axis, with the **critical path** in orange, spans in a **repeated
loop** marked on the left, error messages inline, and cost and time by span kind.

Three formats are accepted, read by the same loaders as the Python API:

- **celesta span JSONL**: one span per line, grouped into traces by `trace_id`:

<!-- studio-example: traces -->
```json
{"trace_id": "t1", "span_id": "root", "name": "summarize_ticket", "kind": "agent", "start_ms": 0, "end_ms": 2310}
{"trace_id": "t1", "span_id": "llm", "parent_id": "root", "name": "draft_summary", "kind": "llm", "start_ms": 530, "end_ms": 1980, "input_tokens": 1840, "output_tokens": 212, "cost_usd": 0.0061}
```

- **OpenTelemetry GenAI** JSON exports (see [`load_otel_genai`](api/otel.md)).
- **Langfuse** trace exports (see [`load_langfuse`](api/langfuse.md)).

## Label

![Labeling a sample, with pass and fail buttons](assets/studio/label.png)

Load the samples your judge scored, then mark each one **Pass** or **Fail** (keys `P` and
`F`). The judge's score stays hidden until you have labeled a sample, so it can't anchor
your call. Labeled samples are listed below the card; click one to change or clear its label.

Each row needs a `sample_id` and the judge's score (`judge_score`, `score` or
`overall_score`, from 0 to 1). `input` and `output` are shown to you if present;
`judge_confidence` and `slice` (or `segment`) are passed through to calibration:

<!-- studio-example: samples -->
```json
{"sample_id": "s001", "judge_score": 0.91, "input": "Ticket #4100: password reset email never arrives.", "output": "Customer reports that password reset email never arrives.", "slice": "account"}
{"sample_id": "s002", "score": 0.34, "output": "Customer asks about pricing for the enterprise plan."}
```

**Download calibration pairs** saves your labels as `calibration_pairs.json`, a list of
`CalibrationPair` objects (a pass is `human_score: 1.0`, a fail `0.0`) that
`celesta calibrate` and `celesta gate --calibration` read directly.

## Calibration

![Calibration report with a reliability diagram](assets/studio/calibration.png)

This page runs `JudgeCalibrator` on your labels and answers one question: can the judge
stand in for a person? It shows:

- **Trustworthy or not**: the judge must clear the kappa, ECE and false-pass limits. A
  gate given an untrustworthy judge holds the release.
- **Cohen's kappa**, raw agreement, **ECE**, the **false-pass** rate (the judge passed it,
  a person failed it: the error that lets regressions ship), the false-fail rate and
  Spearman ρ, plus the calibrator's warnings.
- A **reliability diagram**: judge confidence against how often people passed those
  samples. Points below the diagonal mean the judge is more confident than people are.
- The agreement table at the pass threshold, and per-slice numbers.

The pass threshold and the three limits can be changed on the page; the defaults match
`JudgeCalibrator`. To check a calibration set you already have, upload a calibration pairs
file instead of labeling; **Use my labels instead** switches back. The
[statistics page](statistics.md#3-expected-calibration-error-ece) explains ECE.

## Memo

![Decision memo holding a release on the judge check](assets/studio/memo.png)

Upload per-sample results for the baseline and the candidate (the same files
[`celesta gate`](cli.md#celesta-gate) reads) and, optionally, a
[`celesta.yml`](gate-config.md). Rows pair up by `sample_id`:

<!-- studio-example: results -->
```json
{"sample_id": "t001", "score": 0.826, "latency_ms": 1271, "cost_usd": 0.00421}
{"sample_id": "t002", "score": 0.853, "latency_ms": 1505, "cost_usd": 0.00554, "segment": "billing"}
```

With two or more calibration pairs in the session, a checkbox adds the `judge_calibration`
check. Studio shows the verdict, every check with its severity and the memo, and downloads
the memo as Markdown (`memo-<release>.md`) or the whole decision as JSON. The decision is
identical to `celesta gate` on the same inputs; both call `celesta.cli.run_gate`.

The screenshot shows why the judge check matters. The example candidate **ships** on its
scores alone. With the sample set labeled as in these screenshots, its judge has a 60%
false-pass rate, so the same candidate is **held**: its scores can't be trusted.

## Public demo

`celesta studio --demo` runs Studio as a public demo that can only ever show sample data:

- Each visitor gets a session cookie and their own in-memory session, preloaded with the
  synthetic traces and labeling set. Past 200 sessions, the least recently used is dropped.
- Every route that reads an uploaded file returns `403`, and the upload forms are hidden.
  **Start over** restores the samples.
- A banner says the data is synthetic.

`deploy/studio-demo/Dockerfile` builds the demo image from the repository root (non-root
user, health check on `/healthz`, listens on `$PORT`), and `render.yaml` is a
[Render](https://render.com/) Blueprint for it. Nothing is deployed until a maintainer
connects the repository in Render.

```bash
docker build -f deploy/studio-demo/Dockerfile -t celesta-studio-demo .
docker run --rm -p 8765:8765 celesta-studio-demo   # http://localhost:8765/
```

## Limits

- Studio is a single-process app that keeps everything in memory, sized for an eval set
  or a day's traces, not a data warehouse.
- Locally there is one session shared by every browser tab. Bind `--host` to a wider
  interface only on a network you trust: there is no login.
- Labels are binary pass/fail. For graded human scores, write `CalibrationPair` files
  yourself and upload them on the Calibration page.
