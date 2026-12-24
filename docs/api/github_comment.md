# `celesta.github_comment`

Post the celesta Gate decision memo as a single pull request comment, and update that same
comment on later runs. The [GitHub Action](../github-action.md#pr-comment) uses it when
`comment: "true"`; it only needs the standard library.

- `upsert_comment`: find the comment carrying the hidden `<!-- celesta-gate -->` marker and
  edit it, or create one if the PR has none.
- `comment_body`: the marker plus the memo, truncated to GitHub's 65,536-character limit.
- `pr_number_from_event`: the PR number from a `GITHUB_EVENT_PATH` payload, or `None`.
- `main`: the `python -m celesta.github_comment --memo memo.md` entry point.

## Usage

`upsert_comment` takes a `request(method, url, payload)` callable. In a workflow,
`urllib_request(token)` calls the real API; here an in-memory stand-in shows the behaviour.

```python
from celesta.github_comment import upsert_comment

comments: list[dict] = []


def fake_github(method: str, url: str, payload: dict | None) -> object:
    if method == "GET":
        return comments
    if method == "POST":
        comments.append({"id": len(comments) + 1, **(payload or {})})
        return {**comments[-1], "html_url": "https://github.com/octo/demo/pull/7"}
    comments[0].update(payload or {})  # PATCH the existing comment
    return {**comments[0], "html_url": "https://github.com/octo/demo/pull/7"}


print(upsert_comment("octo/demo", 7, "Verdict: HOLD", request=fake_github))
print(upsert_comment("octo/demo", 7, "Verdict: SHIP", request=fake_github))
assert len(comments) == 1 and "SHIP" in comments[0]["body"]
```

## Reference

::: celesta.github_comment
