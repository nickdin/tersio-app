"""The note under a locked section must be true when the report also has an `auto` section.

Since #304 a run with the language locked has a section of its own.  The note
that said "Re-run with `--language auto` to measure detection" was written when
a locked run was the whole report; beside a detecting section it tells the
reader to do what the report above already shows (review finding on #304).
"""

from __future__ import annotations

from benchrecords import clip, heard
from scripts import bench_report

CLIPS = [clip("clip-01", said="hej", language="sv")]


def _locked() -> dict:
    return heard("kb-small", "clip-01", "hej", detected=False, confidence=None) | {
        "language_setting": "sv"
    }


def _detecting() -> dict:
    return heard("stock-small", "clip-01", "hej") | {"language_setting": "auto"}


def test_a_locked_section_beside_an_auto_section_does_not_say_to_run_auto_again():
    report = bench_report.render_report([_locked(), _detecting()], CLIPS)

    assert "## Setting `auto`" in report and "## Setting `sv`" in report
    assert "Re-run with `--language auto`" not in report


def test_a_report_with_only_a_locked_section_still_names_the_auto_setting():
    report = bench_report.render_report([_locked()], CLIPS)

    assert "`--language auto`" in report
