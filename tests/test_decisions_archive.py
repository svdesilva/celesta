"""Tests for the release decisions archive in docs/decisions/."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from celesta.gates import GateDecision

ROOT = Path(__file__).resolve().parents[1]
DECISIONS = ROOT / "docs" / "decisions"


def _load_archiver() -> ModuleType:
    path = ROOT / "examples" / "dogfood" / "archive_decision.py"
    spec = importlib.util.spec_from_file_location("archive_decision", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


archiver = _load_archiver()


@pytest.fixture(scope="module")
def archived(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("decisions")
    assert archiver.main(["0.9.0", "--out", str(out)]) == 0
    return out


def test_archive_writes_memo_json_and_index(archived: Path) -> None:
    decision = GateDecision.model_validate_json((archived / "v0.9.0.json").read_text())
    assert decision.release_name == "celesta v0.9.0"
    assert decision.verdict == "SHIP"
    memo = (archived / "v0.9.0.md").read_text()
    assert memo.startswith(decision.to_markdown().rstrip("\n"))
    assert "## Provenance" in memo and "celesta version: `0.9.0`" in memo
    index = (archived / "index.md").read_text()
    assert "| [v0.9.0](v0.9.0.md) | `SHIP` |" in index


def test_archive_is_deterministic(archived: Path, tmp_path: Path) -> None:
    assert archiver.main(["0.9.0", "--out", str(tmp_path)]) == 0
    for name in ("v0.9.0.md", "v0.9.0.json", "index.md"):
        assert (tmp_path / name).read_bytes() == (archived / name).read_bytes(), name


def test_existing_entry_is_not_overwritten_without_force(tmp_path: Path) -> None:
    (tmp_path / "v1.0.0.md").write_text("historical\n")
    assert archiver.main(["1.0.0", "--out", str(tmp_path)]) == 2
    assert (tmp_path / "v1.0.0.md").read_text() == "historical\n"
    assert archiver.main(["1.0.0", "--out", str(tmp_path), "--force"]) == 0
    assert (tmp_path / "v1.0.0.md").read_text() != "historical\n"


def test_rejects_malformed_version(tmp_path: Path) -> None:
    assert archiver.main(["v1.0", "--out", str(tmp_path)]) == 2
    assert not any(tmp_path.iterdir())


def test_index_orders_releases_newest_first_and_lists_failed_blockers(
    archived: Path, tmp_path: Path
) -> None:
    data = json.loads((archived / "v0.9.0.json").read_text())
    for version in ("0.2.0", "0.10.0"):
        (tmp_path / f"v{version}.json").write_text(json.dumps(data))
    held = dict(data, verdict="HOLD")
    held["checks"] = [dict(c, passed=c["name"] != "rubric_pass_rate") for c in data["checks"]]
    (tmp_path / "v0.9.1.json").write_text(json.dumps(held))
    (tmp_path / "notes.json").write_text("{}")  # not an entry; ignored

    index = archiver.render_index(tmp_path)
    rows = [line for line in index.splitlines() if line.startswith("| [v")]
    assert [r.split("]")[0] for r in rows] == ["| [v0.10.0", "| [v0.9.1", "| [v0.2.0"]
    assert "`HOLD`" in rows[1] and "`rubric_pass_rate`" in rows[1]
    assert rows[0].endswith("| none |")


def test_empty_archive_says_so(tmp_path: Path) -> None:
    assert "No release has been archived yet." in archiver.render_index(tmp_path)


def test_committed_archive_is_consistent() -> None:
    """Every committed entry has a matching memo, and the index is regenerated, not edited."""
    assert (DECISIONS / "index.md").read_text(encoding="utf-8") == archiver.render_index(DECISIONS)
    for json_path in archiver.entries(DECISIONS):
        decision = GateDecision.model_validate_json(json_path.read_text(encoding="utf-8"))
        version = json_path.stem.removeprefix("v")
        assert decision.release_name == f"celesta v{version}"
        memo = json_path.with_suffix(".md").read_text(encoding="utf-8")
        assert memo == archiver.render_entry(decision, version), json_path.name
    stray = {p.name for p in DECISIONS.glob("*.md")} - {"index.md"}
    assert stray == {p.with_suffix(".md").name for p in archiver.entries(DECISIONS)}


def test_archive_is_in_docs_nav() -> None:
    nav = yaml.safe_load(
        (ROOT / "mkdocs.yml").read_text(encoding="utf-8").replace("!!python/name:", "")
    )["nav"]
    releases = next(item["Releases"] for item in nav if "Releases" in item)
    assert {"Release decisions": "decisions/index.md"} in releases
