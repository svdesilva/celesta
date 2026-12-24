"""Post or update the single celesta Gate comment on a GitHub pull request.

Used by the composite action in ``action.yml`` (``comment: "true"``) and runnable on its own::

    python -m celesta.github_comment --memo memo.md

The comment is found again by a hidden HTML marker, so reruns edit one comment instead of
adding a new one each time. Only the standard library is used, so the action needs no extra
dependencies.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

MARKER = "<!-- celesta-gate -->"
"""Hidden marker that identifies the comment this module owns."""

MAX_BODY_CHARS = 65536
"""GitHub rejects issue comments longer than this."""

DEFAULT_API_URL = "https://api.github.com"

Request = Callable[[str, str, dict[str, Any] | None], Any]
"""``request(method, url, payload)`` returns the decoded JSON response or raises
:class:`GitHubAPIError`."""


class GitHubAPIError(RuntimeError):
    """A GitHub REST call failed."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"GitHub API returned {status}: {message}")
        self.status = status


def urllib_request(token: str) -> Request:
    """Return a :data:`Request` that calls the GitHub REST API with ``token``."""

    def request(method: str, url: str, payload: dict[str, Any] | None) -> Any:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise GitHubAPIError(exc.code, detail or exc.reason) from exc

    return request


def comment_body(memo: str) -> str:
    """Prefix ``memo`` with :data:`MARKER`, truncating it to GitHub's size limit."""
    body = f"{MARKER}\n{memo.rstrip()}\n"
    if len(body) <= MAX_BODY_CHARS:
        return body
    note = "\n\n_Memo truncated; the full memo is in the job summary._\n"
    return body[: MAX_BODY_CHARS - len(note)] + note


def find_comment(repo: str, pr_number: int, *, request: Request, api_url: str) -> int | None:
    """Return the id of the first comment on the PR that carries :data:`MARKER`."""
    page = 1
    while True:
        url = f"{api_url}/repos/{repo}/issues/{pr_number}/comments?per_page=100&page={page}"
        comments = request("GET", url, None)
        if not isinstance(comments, list):
            raise GitHubAPIError(0, f"expected a list of comments, got {type(comments).__name__}")
        for comment in comments:
            if MARKER in str(comment.get("body") or ""):
                return int(comment["id"])
        if len(comments) < 100:
            return None
        page += 1


def upsert_comment(
    repo: str,
    pr_number: int,
    memo: str,
    *,
    request: Request,
    api_url: str = DEFAULT_API_URL,
) -> tuple[Literal["created", "updated"], str]:
    """Create the gate comment on ``pr_number`` or update the existing one.

    Returns the action taken and the comment's ``html_url``.
    """
    body = {"body": comment_body(memo)}
    existing = find_comment(repo, pr_number, request=request, api_url=api_url)
    if existing is None:
        url = f"{api_url}/repos/{repo}/issues/{pr_number}/comments"
        result = request("POST", url, body)
        action: Literal["created", "updated"] = "created"
    else:
        result = request("PATCH", f"{api_url}/repos/{repo}/issues/comments/{existing}", body)
        action = "updated"
    html_url = result.get("html_url", "") if isinstance(result, dict) else ""
    return action, str(html_url)


def pr_number_from_event(event_path: str | os.PathLike[str] | None) -> int | None:
    """Read the pull request number from a GitHub event payload, if the event has one."""
    if not event_path or not Path(event_path).is_file():
        return None
    event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    pull = event.get("pull_request") if isinstance(event, dict) else None
    if isinstance(pull, dict) and isinstance(pull.get("number"), int):
        return int(pull["number"])
    return None


def main(argv: Sequence[str] | None = None, *, request: Request | None = None) -> int:
    """Upsert the comment from a memo file. Returns 0 unless the arguments are invalid.

    API failures (for example the read-only token GitHub gives pull requests from forks) are
    reported as workflow warnings and exit 0: the gate step, not the comment, decides.
    """
    parser = argparse.ArgumentParser(
        prog="python -m celesta.github_comment",
        description="Post or update the celesta Gate memo as a single PR comment.",
    )
    parser.add_argument("--memo", required=True, help="Markdown memo written by celesta gate.")
    parser.add_argument("--pr", type=int, help="PR number (default: from GITHUB_EVENT_PATH).")
    parser.add_argument("--repo", help="owner/name (default: GITHUB_REPOSITORY).")
    args = parser.parse_args(argv)

    repo = args.repo or os.environ.get("GITHUB_REPOSITORY", "")
    pr_number = args.pr or pr_number_from_event(os.environ.get("GITHUB_EVENT_PATH"))
    if not repo:
        print("::error title=celesta gate::no repository; set --repo or GITHUB_REPOSITORY.")
        return 2
    if pr_number is None:
        print("::notice title=celesta gate::not a pull request event; no PR comment posted.")
        return 0
    if request is None:
        token = os.environ.get("CELESTA_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
        if not token:
            print("::warning title=celesta gate::no GitHub token; no PR comment posted.")
            return 0
        request = urllib_request(token)

    memo = Path(args.memo).read_text(encoding="utf-8")
    api_url = os.environ.get("GITHUB_API_URL", DEFAULT_API_URL).rstrip("/")
    try:
        action, url = upsert_comment(repo, pr_number, memo, request=request, api_url=api_url)
    except (GitHubAPIError, urllib.error.URLError) as exc:
        hint = " (fork PRs get a read-only token)" if getattr(exc, "status", 0) == 403 else ""
        print(f"::warning title=celesta gate::could not post the PR comment{hint}: {exc}")
        return 0
    print(f"celesta gate: {action} PR comment {url}".rstrip())
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
