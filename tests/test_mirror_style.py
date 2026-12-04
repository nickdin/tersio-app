"""Ticket #405: the mirror page takes the design system's style.

``docs/design/stylesheets/mirror.css`` replaces the page's own style, and a rate
reads "78%" with "39 of 50" smaller and muted beside it (the MirrorTable card).
"""

from __future__ import annotations

import re
from pathlib import Path

from test_mirror import VERDICT_EDITED, _build, _Record, record  # noqa: F401

DESIGN_CSS = Path(__file__).parent.parent / "docs" / "design" / "stylesheets" / "mirror.css"


def _style_of(page: str) -> str:
    match = re.search(r"<style>(.*?)</style>", page, flags=re.DOTALL)
    assert match, "the page has no style element"
    return match.group(1)


def test_the_page_carries_the_design_systems_stylesheet_whole(record: _Record) -> None:
    record.dictation(days_ago=2)
    style = _style_of(_build(record))
    assert style.strip() == DESIGN_CSS.read_text(encoding="utf-8").strip()
    # The dark-mode rules are part of "follows light or dark mode".
    assert "@media (prefers-color-scheme: dark)" in style


def test_a_rate_reads_the_percentage_with_its_count_inside_the_muted_span(
    record: _Record,
) -> None:
    for days in (2, 3, 4):
        record.dictation(days_ago=days)
    record.dictation(days_ago=5, verdict=VERDICT_EDITED)
    page = _build(record)
    assert '<td>75% <span class="muted">3 of 4</span></td>' in page
    # The old spelling, the count in brackets inside the cell text, is gone.
    assert "75% (3 of 4)" not in page


def test_a_rate_that_does_not_exist_reads_no_rate_muted(record: _Record) -> None:
    record.dictation(days_ago=2, verdict=None)
    page = _build(record)
    assert '<td><span class="muted">no rate</span></td>' in page
