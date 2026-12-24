"""celesta Studio calibration view."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from celesta.calibration import CalibrationPair, JudgeCalibrator
from celesta.studio import StudioStore, create_app
from celesta.studio.calibration_view import confusion, current_pairs, reliability_points
from celesta.studio.labeling import SAMPLE_LABELING, parse_samples

# Judge right on 6 of 8: one false pass (d) and one false fail (g).
ROWS = [
    ("a", 0.95, True),
    ("b", 0.9, True),
    ("c", 0.85, True),
    ("d", 0.8, False),
    ("e", 0.3, False),
    ("f", 0.2, False),
    ("g", 0.6, True),
    ("h", 0.1, False),
]


@pytest.fixture
def store() -> StudioStore:
    s = StudioStore()
    s.samples = parse_samples(
        "\n".join(
            json.dumps({"sample_id": i, "score": sc, "slice": "x" if i < "e" else "y"})
            for i, sc, _ in ROWS
        ).encode()
    )
    s.labels = {i: label for i, _, label in ROWS}
    return s


@pytest.fixture
def client(store: StudioStore) -> TestClient:
    return TestClient(create_app(store))


def test_page_matches_the_library_report(client: TestClient, store: StudioStore) -> None:
    pairs, source = current_pairs(store)
    expected = JudgeCalibrator().evaluate(pairs)
    page = client.get("/calibration").text
    assert source == "your labels"
    assert f"{expected.cohens_kappa:.3f}" in page
    assert f"{expected.ece:.3f}" in page
    assert f"{expected.false_pass_rate * 100:.1f}%" in page
    assert ("Trustworthy" if expected.is_trustworthy else "Not trustworthy") in page
    assert "By slice" in page


def test_threshold_and_limits_come_from_the_query(client: TestClient, store: StudioStore) -> None:
    page = client.get("/calibration", params={"threshold": 0.5, "min_kappa": 0.1}).text
    pairs, _ = current_pairs(store)
    expected = JudgeCalibrator(pass_threshold=0.5, min_kappa=0.1).evaluate(pairs)
    assert "pass threshold 0.50" in page
    assert f"{expected.cohens_kappa:.3f}" in page


def test_out_of_range_settings_fall_back_to_defaults(client: TestClient) -> None:
    page = client.get("/calibration", params={"threshold": 7}).text
    assert "defaults are shown" in page and "pass threshold 0.75" in page


def test_confusion_counts() -> None:
    pairs = [
        CalibrationPair(sample_id=i, human_score=1.0 if h else 0.0, judge_score=s)
        for i, s, h in ROWS
    ]
    assert confusion(pairs, 0.75) == {
        "both_pass": 3,
        "false_pass": 1,
        "false_fail": 1,
        "both_fail": 3,
    }


def test_reliability_points_map_into_the_plot(store: StudioStore) -> None:
    pairs, _ = current_pairs(store)
    report = JudgeCalibrator().evaluate(pairs)
    points = reliability_points(report)
    assert len(points) == sum(1 for b in report.reliability_bins if b.count)
    for p in points:
        assert 44 <= p["x"] <= 364 and 44 <= p["y"] <= 364
    perfect = next(p for p in points if p["bin"].empirical_accuracy == 1.0)
    assert perfect["y"] == 44  # a bin humans always pass sits on the top edge


def test_needs_two_pairs(store: StudioStore) -> None:
    store.labels = {"a": True}
    page = TestClient(create_app(store)).get("/calibration").text
    assert "One labeled sample is not enough" in page


def test_empty_session_points_to_labeling() -> None:
    page = TestClient(create_app()).get("/calibration").text
    assert (
        'href="/label"' in page
        and "reliability" not in page.split("</h1>")[1].split("<footer")[0].lower()
    )


def test_uploaded_pairs_replace_labels_until_cleared(
    client: TestClient, store: StudioStore
) -> None:
    pairs = [{"sample_id": f"p{i}", "human_score": i % 2, "judge_score": i % 2} for i in range(6)]
    client.post("/calibration/upload", files={"file": ("pairs.json", json.dumps(pairs).encode())})
    assert current_pairs(store)[1] == "pairs.json"
    page = client.get("/calibration").text
    assert "6 pairs from pairs.json" in page and "1.000" in page
    client.post("/calibration/use-labels")
    assert current_pairs(store)[1] == "your labels"


@pytest.mark.parametrize("body", [b"{}", b"[]", b'[{"sample_id": "a"}]', b"nope"])
def test_bad_pairs_upload(client: TestClient, store: StudioStore, body: bytes) -> None:
    response = client.post("/calibration/upload", files={"file": ("bad.json", body)})
    assert response.status_code == 400 and "Could not read bad.json" in response.text
    assert store.uploaded_pairs is None


def test_sample_set_runs_end_to_end() -> None:
    client = TestClient(create_app())
    client.post("/label/sample")
    for s in parse_samples(SAMPLE_LABELING.read_bytes())[:10]:
        client.post(f"/label/{s.sample_id}", data={"verdict": "pass"})
    assert "10 pairs from your labels" in client.get("/calibration").text
