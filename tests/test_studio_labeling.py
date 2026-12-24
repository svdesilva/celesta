"""celesta Studio labeling: build a calibration set from pass/fail labels."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from celesta.calibration import CalibrationPair, JudgeCalibrator
from celesta.studio import StudioStore, create_app
from celesta.studio.labeling import SAMPLE_LABELING, calibration_pairs, parse_samples

ROWS = [
    {"sample_id": "a", "score": 0.9, "input": "Q1", "output": "A1", "slice": "billing"},
    {"sample_id": "b", "judge_score": 0.2, "judge_confidence": 0.7},
    {"sample_id": "c", "overall_score": 0.8},
]


@pytest.fixture
def store() -> StudioStore:
    return StudioStore()


@pytest.fixture
def client(store: StudioStore) -> TestClient:
    c = TestClient(create_app(store))
    body = "\n".join(json.dumps(r) for r in ROWS).encode()
    c.post("/label/upload", files={"file": ("judged.jsonl", body)})
    return c


def test_upload_shows_first_sample_without_judge_score(client: TestClient) -> None:
    page = client.get("/label").text
    assert "Sample 1 of 3" in page and "<code>a</code>" in page
    assert "Q1" in page and "A1" in page
    assert "0.900" not in page  # blind: the judge's score is not shown before labeling


def test_labeling_advances_and_records(client: TestClient, store: StudioStore) -> None:
    page = client.post("/label/a", data={"verdict": "pass"}).text
    assert "Sample 2 of 3" in page
    client.post("/label/b", data={"verdict": "fail"})
    assert store.labels == {"a": True, "b": False}
    assert "2 of 3 labeled" in client.get("/label").text


def test_finishing_shows_done_notice(client: TestClient) -> None:
    for sid in "abc":
        client.post(f"/label/{sid}", data={"verdict": "pass"})
    assert "Every sample is labeled" in client.get("/label").text


def test_relabel_and_clear(client: TestClient, store: StudioStore) -> None:
    client.post("/label/a", data={"verdict": "pass"})
    page = client.get("/label", params={"sample": "a"}).text
    assert "Currently labeled <strong>pass</strong>" in page
    client.post("/label/a", data={"verdict": "fail"})
    assert store.labels["a"] is False
    client.post("/label/a", data={"verdict": "clear"})
    assert "a" not in store.labels


def test_export_is_a_calibration_pair_list(client: TestClient) -> None:
    client.post("/label/a", data={"verdict": "pass"})
    client.post("/label/b", data={"verdict": "fail"})
    response = client.get("/label/export")
    assert "calibration_pairs.json" in response.headers["content-disposition"]
    pairs = [CalibrationPair.model_validate(p) for p in response.json()]
    assert [(p.sample_id, p.human_score, p.judge_score) for p in pairs] == [
        ("a", 1.0, 0.9),
        ("b", 0.0, 0.2),
    ]
    assert pairs[0].slice_name == "billing" and pairs[1].judge_confidence == 0.7
    JudgeCalibrator().evaluate(pairs)  # usable as-is by the calibrator


def test_bad_verdict_and_unknown_sample(client: TestClient) -> None:
    assert client.post("/label/a", data={"verdict": "maybe"}).status_code == 422
    assert client.post("/label/zzz", data={"verdict": "pass"}).status_code == 404
    assert client.get("/label", params={"sample": "zzz"}).status_code == 404


def test_bad_upload_keeps_previous_samples(client: TestClient, store: StudioStore) -> None:
    response = client.post("/label/upload", files={"file": ("x.json", b'[{"sample_id": "a"}]')})
    assert response.status_code == 400
    assert "record 1 is invalid" in response.text
    assert len(store.samples) == 3


def test_new_upload_resets_labels(client: TestClient, store: StudioStore) -> None:
    client.post("/label/a", data={"verdict": "pass"})
    client.post("/label/sample")
    assert store.labels == {} and len(store.samples) == 30


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "empty"),
        (b'[{"sample_id": "a", "score": 0.5}, {"sample_id": "a", "score": 0.6}]', "unique"),
        (b'{"sample_id": "a", "score": 1.5}', "invalid"),
    ],
)
def test_parse_samples_rejects(data: bytes, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_samples(data)


def test_calibration_pairs_skip_unlabeled() -> None:
    samples = parse_samples(SAMPLE_LABELING.read_bytes())
    pairs = calibration_pairs(samples, {"s002": True})
    assert [p.sample_id for p in pairs] == ["s002"]


def test_sample_set_is_synthetic_and_mixed() -> None:
    samples = parse_samples(SAMPLE_LABELING.read_bytes())
    assert len(samples) == 30
    assert {s.slice_name for s in samples} == {"billing", "product", "account"}
    assert all(s.input and s.output for s in samples)


def test_reset_forgets_labels(client: TestClient, store: StudioStore) -> None:
    client.post("/label/a", data={"verdict": "pass"})
    client.post("/reset")
    assert store.samples == [] and store.labels == {}
