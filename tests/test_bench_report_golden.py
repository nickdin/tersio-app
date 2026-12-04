"""The model bench report, compared whole against what it printed before #304.

Ticket #304 said a file whose records all sit under one setting renders as one
section with "its content otherwise what the report shows today for that file".
The older tests in ``test_bench_report.py`` check pieces, none of them the whole
text, so any accidental change to the body would have passed them (finding #309).

The two files in ``tests/golden/`` are the report as ``scripts/bench_report.py``
rendered it at commit ``544f645`` — the base of the wave that made #304 — from the
records built in :func:`_records` below. Today's output must equal them except
for the two changes #304 made on purpose: one new ``## Setting …`` heading
(and the blank line after it), and every heading below it one level deeper.
"""

from __future__ import annotations

import re
from pathlib import Path

from benchrecords import clip, heard
from scripts import bench_report

GOLDEN = Path(__file__).parent / "golden"

CLIPS = [
    clip("clip-01", said="hej då", language="sv"),
    clip("clip-02", said="god morgon", language="sv", seconds=2.0),
    clip("clip-03", said="hello there", language="en"),
]


def _records(extra: dict) -> list[dict]:
    """Three clips heard by two candidates, one load record, `extra` on every clip record."""
    records: list[dict] = []
    for candidate in ("kb-small", "stock-small"):
        records += [
            heard(candidate, "clip-01", "hej då") | extra,
            heard(candidate, "clip-02", "god morgon") | extra,
            heard(candidate, "clip-03", "hello there", language="en") | extra,
        ]
    records.append(
        {"kind": "load", "candidate": "kb-small", "model": "model/kb-small", "load_seconds": 3.0}
    )
    return records


def _as_it_was_at_the_base(rendered: str) -> str:
    """Undo exactly the two changes #304 made: drop the setting heading, lift the rest one level."""
    lines = rendered.split("\n")
    setting = [i for i, line in enumerate(lines) if line.startswith("## Setting ")]
    assert len(setting) == 1, f"expected one setting heading, found {len(setting)}"
    i = setting[0]
    assert lines[i + 1] == "", "the setting heading is followed by a blank line"
    del lines[i : i + 2]
    return "\n".join(re.sub(r"^#(#{2,})", r"\1", line) for line in lines)


def _golden(name: str) -> str:
    return (GOLDEN / name).read_text(encoding="utf-8")


def test_a_file_all_under_auto_is_the_base_report_plus_one_heading_and_one_level():
    rendered = bench_report.render_report(_records({"language_setting": "auto"}), CLIPS)
    assert _as_it_was_at_the_base(rendered).rstrip() == _golden("bench_report_544f645_auto.md").rstrip()


def test_a_file_with_no_setting_recorded_is_the_base_report_plus_one_heading_and_one_level():
    rendered = bench_report.render_report(_records({}), CLIPS)
    assert (
        _as_it_was_at_the_base(rendered).rstrip()
        == _golden("bench_report_544f645_unlabelled.md").rstrip()
    )
