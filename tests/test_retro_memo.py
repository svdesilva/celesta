"""Keep the release retro tied to the record: no invented releases, dates or dead links."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RETRO = ROOT / "docs" / "releases" / "retro.md"
_CHANGELOG_RELEASE = re.compile(r"^## \[(\d+\.\d+\.\d+)\] - (\d{4}-\d{2}-\d{2})$", re.MULTILINE)
_TABLE_ROW = re.compile(
    r"^\| (?:\[)?(\d+\.\d+\.\d+)(?:\]\([^)]*\))? \| (\d{4}-\d{2}-\d{2}) \|", re.MULTILINE
)
_LOCAL_LINK = re.compile(r"\]\((?!https?://|#)([^)#]+)(?:#[^)]*)?\)")
_ANCHOR_LINK = re.compile(r"\]\(#([^)]+)\)")


def _changelog_releases() -> dict[str, str]:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    return dict(_CHANGELOG_RELEASE.findall(text))


def _retro_rows() -> dict[str, str]:
    return dict(_TABLE_ROW.findall(RETRO.read_text(encoding="utf-8")))


def test_retro_lists_releases() -> None:
    assert _retro_rows(), "the releases table has no rows"


def test_retro_releases_and_dates_match_changelog() -> None:
    released = _changelog_releases()
    for version, date in _retro_rows().items():
        assert version in released, f"{version} is not a released version in CHANGELOG.md"
        assert released[version] == date, (
            f"{version}: retro says {date}, CHANGELOG says {released[version]}"
        )


def test_retro_covers_every_release_up_to_its_newest() -> None:
    # A retro may predate later releases, but must not skip one inside the range it covers.
    def key(version: str) -> tuple[int, ...]:
        return tuple(int(part) for part in version.split("."))

    rows = _retro_rows()
    newest = max(rows, key=key)
    expected = {v for v in _changelog_releases() if key(v) <= key(newest)}
    assert expected == set(rows)


def test_retro_links_resolve() -> None:
    text = RETRO.read_text(encoding="utf-8")
    for target in _LOCAL_LINK.findall(text):
        assert (RETRO.parent / target).resolve().is_file(), target
    headings = {
        re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-")
        for h in re.findall(r"^#+ (.+)$", text, re.MULTILINE)
    }
    for anchor in _ANCHOR_LINK.findall(text):
        assert anchor in headings, anchor


def test_retro_is_in_nav() -> None:
    assert "releases/retro.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
