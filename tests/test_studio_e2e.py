"""End-to-end tests for celesta Studio.

These start the real ``celesta studio`` command in a subprocess and drive it over HTTP the
way a person would: load traces, label samples, check the judge, run the gate and download
the memo. A final test drives the labeling keyboard shortcuts in a real browser when
Playwright and Chromium are available, and is skipped otherwise.
"""

from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path

import httpx
import pytest

from celesta.calibration import CalibrationPair, JudgeCalibrator
from celesta.studio.labeling import SAMPLE_LABELING, parse_samples

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "gate"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "celesta.cli", "studio", "--no-browser", "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{base}/healthz", timeout=0.5).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            if proc.poll() is not None:
                pytest.fail(
                    f"celesta studio exited early:\n{proc.stdout.read() if proc.stdout else ''}"
                )
            time.sleep(0.1)
        else:
            pytest.fail("celesta studio did not start within 10 s")
        yield base
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.fixture
def http(server: str) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=server, follow_redirects=True, timeout=10) as client:
        client.post("/reset")
        yield client


def _good_summary(output: str) -> bool:
    """Ground truth for the synthetic sample set: a faithful summary of the reported issue."""
    return output.startswith("Customer reports that") and "refunded" not in output


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name in {"href", "src"} and value and value.startswith("/"):
                self.hrefs.append(value)


def test_the_whole_journey(http: httpx.Client, tmp_path: Path) -> None:
    # 1. Traces: load the sample, open the run with a retry loop.
    page = http.post("/traces/sample").text
    assert "3 trace(s)" in page
    detail = http.get("/traces/ticket-1043").text
    assert "repeated 3" in detail and "upstream timeout" in detail

    # 2. Label every sample in the synthetic set, the way a careful reviewer would.
    http.post("/label/sample")
    samples = parse_samples(SAMPLE_LABELING.read_bytes())
    for sample in samples:
        verdict = "pass" if _good_summary(sample.output or "") else "fail"
        http.post(f"/label/{sample.sample_id}", data={"verdict": verdict})
    assert "Every sample is labeled" in http.get("/label").text

    # 3. The exported pairs are a valid calibration set.
    pairs_file = tmp_path / "calibration_pairs.json"
    pairs_file.write_bytes(http.get("/label/export").content)
    pairs = [CalibrationPair.model_validate(p) for p in json.loads(pairs_file.read_text())]
    assert len(pairs) == len(samples)

    # 4. The calibration page reports what the library computes, and flags this judge.
    report = JudgeCalibrator().evaluate(pairs)
    calibration = http.get("/calibration").text
    assert f"{report.cohens_kappa:.3f}" in calibration
    assert not report.is_trustworthy and "Not trustworthy" in calibration

    # 5. The gate, given that judge, holds a candidate that otherwise ships.
    files = {
        "config": ("celesta.yml", (EXAMPLE / "celesta.yml").read_bytes()),
        "baseline": ("baseline.jsonl", (EXAMPLE / "baseline.jsonl").read_bytes()),
        "candidate": ("candidate.jsonl", (EXAMPLE / "candidate.jsonl").read_bytes()),
    }
    shipped = http.post("/memo", files=files).text
    assert "SHIP · summarizer-v2" in shipped
    held = http.post("/memo", files=files, data={"use_calibration": "true"}).text
    assert "HOLD · summarizer-v2" in held and "judge_calibration" in held

    # 6. The downloaded memo is the one on screen.
    memo = http.get("/memo/download.md")
    assert memo.headers["content-disposition"].endswith('filename="memo-summarizer-v2.md"')
    assert "**Verdict:** `HOLD`" in memo.text
    assert http.get("/memo/download.json").json()["verdict"] == "HOLD"

    # 7. Clearing the session forgets everything.
    home = http.post("/reset").text
    assert "Nothing loaded" in home and "No decision yet" in home


def test_every_internal_link_resolves(http: httpx.Client) -> None:
    http.post("/traces/sample")
    http.post("/label/sample")
    http.post("/memo/sample")
    seen: set[str] = set()
    queue = ["/"]
    while queue:
        path = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        response = http.get(path)
        assert response.status_code == 200, path
        if "text/html" in response.headers.get("content-type", ""):
            parser = _Links()
            parser.feed(response.text)
            queue.extend(h for h in parser.hrefs if h not in seen)
    assert {"/traces", "/label", "/calibration", "/memo", "/static/studio.css"} <= seen
    assert any(p.startswith("/traces/ticket-") for p in seen)


def test_pages_are_well_formed(http: httpx.Client) -> None:
    http.post("/traces/sample")
    for path in ("/", "/traces", "/traces/ticket-1042", "/label", "/calibration", "/memo"):
        html = http.get(path).text
        assert html.startswith("<!doctype html>"), path
        assert '<html lang="en">' in html and "<title>" in html, path
        assert len(re.findall(r"<h1>", html)) == 1, path
        assert 'aria-current="page"' in html, path


def test_keyboard_shortcuts_label_in_a_browser(server: str) -> None:
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as exc:  # no browser installed for this Playwright version
            pytest.skip(f"Chromium unavailable: {exc}")
        page = browser.new_page()
        page.goto(f"{server}/label")
        with page.expect_navigation():
            page.click("text=Use sample set")
        for key in ("p", "f"):
            page.wait_for_load_state("load")  # label.js is deferred: wait until it is wired up
            with page.expect_navigation():
                page.keyboard.press(key)
        page.wait_for_load_state("load")
        assert page.locator("progress").get_attribute("value") == "2"
        rows = page.locator("table tbody tr td:nth-child(3)").all_inner_texts()
        assert rows == ["pass", "fail"]
        browser.close()
