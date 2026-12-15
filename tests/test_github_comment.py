"""Tests for ``celesta.github_comment`` with an in-memory fake of the GitHub REST API."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from celesta.github_comment import (
    MARKER,
    MAX_BODY_CHARS,
    GitHubAPIError,
    comment_body,
    main,
    pr_number_from_event,
    upsert_comment,
)

API = "https://api.example.test"
REPO = "octo/demo"


class FakeGitHub:
    """Stores issue comments for one PR and records every call."""

    def __init__(self, comments: list[dict[str, Any]] | None = None, fail: int = 0) -> None:
        self.comments = list(comments or [])
        self.calls: list[tuple[str, str]] = []
        self.fail = fail
        self.next_id = 1000

    def __call__(self, method: str, url: str, payload: dict[str, Any] | None) -> Any:
        self.calls.append((method, url))
        if self.fail:
            raise GitHubAPIError(self.fail, "Resource not accessible by integration")
        if method == "GET":
            page = int(url.rsplit("page=", 1)[1])
            return self.comments[(page - 1) * 100 : page * 100]
        assert payload is not None
        if method == "POST":
            self.next_id += 1
            comment = {"id": self.next_id, "body": payload["body"]}
            self.comments.append(comment)
        else:
            comment_id = int(url.rsplit("/", 1)[1])
            comment = next(c for c in self.comments if c["id"] == comment_id)
            comment["body"] = payload["body"]
        return {**comment, "html_url": f"https://github.test/c/{comment['id']}"}


def test_creates_comment_when_none_exists() -> None:
    gh = FakeGitHub([{"id": 1, "body": "LGTM"}])
    action, url = upsert_comment(REPO, 7, "# Memo\nSHIP", request=gh, api_url=API)
    assert action == "created"
    assert url.endswith("/1001")
    assert gh.calls[-1] == ("POST", f"{API}/repos/{REPO}/issues/7/comments")
    assert gh.comments[-1]["body"].startswith(MARKER)
    assert "SHIP" in gh.comments[-1]["body"]


def test_rerun_updates_the_same_comment() -> None:
    gh = FakeGitHub()
    upsert_comment(REPO, 7, "first: HOLD", request=gh, api_url=API)
    action, _ = upsert_comment(REPO, 7, "second: SHIP", request=gh, api_url=API)
    assert action == "updated"
    assert len(gh.comments) == 1
    assert "second: SHIP" in gh.comments[0]["body"]
    assert gh.calls[-1] == ("PATCH", f"{API}/repos/{REPO}/issues/comments/1001")


def test_finds_marker_on_a_later_page() -> None:
    noise = [{"id": i, "body": f"comment {i}"} for i in range(150)]
    gh = FakeGitHub([*noise, {"id": 999, "body": f"{MARKER}\nold"}])
    action, _ = upsert_comment(REPO, 7, "new", request=gh, api_url=API)
    assert action == "updated"
    assert [c for c in gh.calls if c[0] == "GET"][-1][1].endswith("page=2")
    assert gh.comments[-1]["body"].endswith("new\n")


def test_long_memo_is_truncated_to_githubs_limit() -> None:
    body = comment_body("x" * (MAX_BODY_CHARS + 500))
    assert len(body) <= MAX_BODY_CHARS
    assert body.startswith(MARKER)
    assert "truncated" in body


def test_pr_number_from_event(tmp_path: Path) -> None:
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 42}}), encoding="utf-8")
    assert pr_number_from_event(event) == 42
    event.write_text(json.dumps({"ref": "refs/heads/main"}), encoding="utf-8")
    assert pr_number_from_event(event) is None
    assert pr_number_from_event(None) is None
    assert pr_number_from_event(tmp_path / "missing.json") is None


@pytest.fixture
def memo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for var in ("GITHUB_REPOSITORY", "GITHUB_EVENT_PATH", "GITHUB_API_URL"):
        monkeypatch.delenv(var, raising=False)
    path = tmp_path / "memo.md"
    path.write_text("# Decision memo\n\nVerdict: SHIP\n", encoding="utf-8")
    return path


def test_main_reads_pr_from_event(
    memo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 3}}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_API_URL", API + "/")
    gh = FakeGitHub()
    assert main(["--memo", str(memo)], request=gh) == 0
    assert gh.calls[-1] == ("POST", f"{API}/repos/{REPO}/issues/3/comments")
    assert "created PR comment" in capsys.readouterr().out


def test_main_skips_outside_pull_requests(memo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGitHub()
    assert main(["--memo", str(memo), "--repo", REPO], request=gh) == 0
    assert gh.calls == []
    assert "::notice" in capsys.readouterr().out


def test_main_warns_instead_of_failing_on_forbidden(
    memo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gh = FakeGitHub(fail=403)
    assert main(["--memo", str(memo), "--repo", REPO, "--pr", "5"], request=gh) == 0
    out = capsys.readouterr().out
    assert "::warning" in out
    assert "fork PRs get a read-only token" in out


def test_main_without_token_warns(
    memo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CELESTA_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert main(["--memo", str(memo), "--repo", REPO, "--pr", "5"]) == 0
    assert "no GitHub token" in capsys.readouterr().out


def test_main_requires_a_repository(memo: Path) -> None:
    assert main(["--memo", str(memo), "--pr", "5"], request=FakeGitHub()) == 2
