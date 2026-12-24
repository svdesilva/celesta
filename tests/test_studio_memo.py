"""celesta Studio memo export."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from celesta.cli import main
from celesta.studio import StudioStore, create_app
from celesta.studio.memo_export import SAMPLE_GATE_DIR, memo_filename, parse_config

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "gate"


@pytest.fixture
def store() -> StudioStore:
    return StudioStore()


@pytest.fixture
def client(store: StudioStore) -> TestClient:
    return TestClient(create_app(store))


def _files(config: bool = True) -> dict[str, tuple[str, bytes]]:
    files = {
        "baseline": ("baseline.jsonl", (EXAMPLE / "baseline.jsonl").read_bytes()),
        "candidate": ("candidate.jsonl", (EXAMPLE / "candidate.jsonl").read_bytes()),
    }
    if config:
        files["config"] = ("celesta.yml", (EXAMPLE / "celesta.yml").read_bytes())
    return files


def test_studio_decision_matches_the_cli(
    client: TestClient, store: StudioStore, tmp_path: Path
) -> None:
    out = tmp_path / "decision.json"
    main(
        [
            "gate",
            str(EXAMPLE / "celesta.yml"),
            str(EXAMPLE / "baseline.jsonl"),
            str(EXAMPLE / "candidate.jsonl"),
            "--json",
            str(out),
        ]
    )
    page = client.post("/memo", files=_files()).text
    assert store.decision is not None
    assert store.decision.model_dump(mode="json") == json.loads(out.read_text())
    assert "SHIP · summarizer-v2" in page and "Launch Gate Decision Memo" in page


def test_downloads(client: TestClient, store: StudioStore) -> None:
    client.post("/memo", files=_files())
    md = client.get("/memo/download.md")
    assert md.headers["content-disposition"] == 'attachment; filename="memo-summarizer-v2.md"'
    assert store.decision is not None and md.text == store.decision.to_markdown()
    js = client.get("/memo/download.json")
    assert js.json()["verdict"] == "SHIP"
    assert client.get("/memo/download.txt").status_code == 404


def test_download_before_running_is_404(client: TestClient) -> None:
    assert client.get("/memo/download.md").status_code == 404


def test_release_override_and_default_config(client: TestClient, store: StudioStore) -> None:
    client.post("/memo", files=_files(config=False), data={"release": "  my release  "})
    assert store.decision is not None and store.decision.release_name == "my release"


def test_judge_check_uses_the_session_labels(client: TestClient, store: StudioStore) -> None:
    client.post("/label/sample")
    for sid in ("s001", "s002", "s003", "s004"):
        client.post(f"/label/{sid}", data={"verdict": "fail"})
    page = client.get("/memo").text
    assert "4 pairs from your labels" in page
    client.post("/memo", files=_files(), data={"use_calibration": "true"})
    assert store.decision is not None
    assert any(c.name == "judge_calibration" for c in store.decision.checks)
    client.post("/memo", files=_files())
    assert not any(c.name == "judge_calibration" for c in store.decision.checks)


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"config": ("c.yml", b"thresholds: {nope: 1}\n")}, "nope"),
        ({"baseline": ("b.jsonl", b"")}, "b.jsonl: result file is empty"),
        ({"candidate": ("c.jsonl", b'{"sample_id": "x"}\n')}, "c.jsonl: record 1 is invalid"),
    ],
)
def test_bad_inputs_show_errors(
    client: TestClient, store: StudioStore, override: dict[str, tuple[str, bytes]], message: str
) -> None:
    response = client.post("/memo", files={**_files(), **override})
    assert response.status_code == 400
    assert "Could not run the gate" in response.text and message in response.text
    assert store.decision is None


def test_example_button(client: TestClient, store: StudioStore) -> None:
    client.post("/memo/sample")
    assert store.decision is not None and store.decision.verdict == "SHIP"


def test_bundled_example_matches_the_repo_example() -> None:
    for name in ("celesta.yml", "baseline.jsonl", "candidate.jsonl"):
        assert (SAMPLE_GATE_DIR / name).read_bytes() == (EXAMPLE / name).read_bytes(), name


def test_parse_config_defaults_and_filename() -> None:
    assert parse_config("") == parse_config("{}")
    assert memo_filename("team/agent v2!", "md") == "memo-team-agent-v2.md"
    assert memo_filename("///", "json") == "memo-release.json"
