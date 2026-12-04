"""The stale-transcription warning and the marks agree for any number of repeats (GitHub issue #326)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_bench_cleanup_report import BASELINE, CANDIDATE, CLIPS, _transcribed, as_stored, record  # noqa: E402

from scripts.bench_cleanup_report import OLDER_TRANSCRIPTION, render_report  # noqa: E402

GOLDEN = Path(__file__).parent / "goldens" / "326-one-stale-draw.md"
TODAYS = [_transcribed("stock-small", "clip-01", "vi ses halv tre", "auto")]


def _draws(raws: list[str]) -> list[dict]:
    return [
        record(BASELINE, "clip-01", "tune", raw=raw) | {"candidate": "stock-small", "draw": number}
        for number, raw in enumerate(raws, start=1)
    ]


def _render(records: list[dict]) -> str:
    return render_report(records, CLIPS, [BASELINE], as_stored(records), transcriptions=TODAYS)


def _counted(rendered: str) -> int:
    return int(re.search(r"⚠ (\d+) score\(s\)", rendered).group(1))


def _what_is_marked(rendered: str) -> int:
    """Stale draws a reader can find under *What each variant returned*: a mark, or a stated count."""
    section = rendered.split("## What each variant returned", 1)[1]
    (line,) = [l for l in section.splitlines() if l.startswith("- **`baseline`**")]
    later = re.search(r"⚠ \*" + OLDER_TRANSCRIPTION + r"\* on (?:the first draw and )?(\d+) later draw", line)
    rest = line.replace(later.group(0), "") if later else line
    first = 1 if (f"⚠ *{OLDER_TRANSCRIPTION}*" in rest or "on the first draw and" in line) else 0
    return first + (int(later.group(1)) if later else 0)


def test_three_stale_draws_are_counted_as_many_as_a_reader_can_find() -> None:
    rendered = _render(_draws(["vi ses halv tio"] * 3))
    assert _counted(rendered) == 3
    assert _what_is_marked(rendered) == 3


def test_later_stale_draws_are_stated_even_when_the_first_draw_is_current() -> None:
    rendered = _render(_draws(["vi ses halv tre", "vi ses halv tio", "vi ses halv tio"]))
    assert _counted(rendered) == 2
    assert _what_is_marked(rendered) == 2


def test_one_stale_draw_renders_the_text_it_rendered_before_the_change() -> None:
    assert _render(_draws(["vi ses halv tio"])) == GOLDEN.read_text()


def _unmarkable(rendered: str) -> int:
    """Stale draws the report says it counts but cannot mark on any line."""
    found = re.search(r"⚠ (\d+) more score\(s\)", rendered)
    return int(found.group(1)) if found else 0


def test_stale_draws_of_a_clip_with_no_first_draw_are_not_counted_among_the_marks() -> None:
    # The baseline has draws 2 and 3 of clip-01 and no draw 1; the candidate has draw 1,
    # so the clip is listed and the baseline's line reads "(not measured)".
    records = _draws(["vi ses halv tio"] * 3)[1:] + [
        record(CANDIDATE, "clip-01", "tune") | {"candidate": "stock-small", "draw": 1},
        record(BASELINE, "clip-02", "tune"),
    ]
    rendered = render_report(
        records, CLIPS, [BASELINE, CANDIDATE], as_stored(records), transcriptions=TODAYS
    )
    section = rendered.split("## What each variant returned", 1)[1]
    assert "- **`baseline`** — *(not measured)*" in section
    assert OLDER_TRANSCRIPTION not in section
    assert "⚠ 2 score(s)" not in rendered
    assert _unmarkable(rendered) == 2


def test_stale_draws_of_a_clip_outside_the_corpus_are_not_counted_among_the_marks() -> None:
    stray = [r | {"clip": "clip-gone"} for r in _draws(["vi ses halv tio"] * 2)]
    todays = TODAYS + [_transcribed("stock-small", "clip-gone", "vi ses halv tre", "auto")]
    records = _draws(["vi ses halv tre"]) + stray
    rendered = render_report(records, CLIPS, [BASELINE], as_stored(records), transcriptions=todays)
    assert "clip-gone" not in rendered.split("## What each variant returned", 1)[1]
    assert "⚠ 2 score(s)" not in rendered
    assert _unmarkable(rendered) == 2


def test_a_line_whose_first_and_later_draws_are_stale_says_it_once() -> None:
    rendered = _render(_draws(["vi ses halv tio"] * 3))
    section = rendered.split("## What each variant returned", 1)[1]
    (line,) = [l for l in section.splitlines() if l.startswith("- **`baseline`**")]
    assert line.count(OLDER_TRANSCRIPTION) == 1
    assert "2 later draw(s)" in line
