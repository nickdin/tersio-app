"""One section per ``--language`` setting (GitHub issue #304).

A results file is only ever appended to, and a candidate can be measured under
``--language auto`` and later again under ``--language sv``.  The report shows
both, each in a section headed ``## Setting `<setting>` ``; within one setting
the newest record per candidate and clip wins.  A record carrying no
``language_setting`` was written before the field existed and counts as ``sv``
(:func:`scripts.bench_models.language_setting`).
"""

from __future__ import annotations

import re

from benchrecords import clip, heard

from scripts import bench_report

AUTO = {"language_setting": "auto"}
SV = {"language_setting": "sv"}


def _section(report: str, setting: str) -> str:
    """The text of one setting's section, or "" when the report has none."""
    match = re.search(
        rf"^## Setting `{re.escape(setting)}`.*?(?=^## Setting `|^## Not measured|\Z)",
        report,
        flags=re.DOTALL | re.MULTILINE,
    )
    return match.group(0) if match else ""


def _settings(report: str) -> list[str]:
    return re.findall(r"^## Setting `([^`]+)`", report, flags=re.MULTILINE)


def test_an_older_detecting_record_and_a_newer_locked_one_are_both_reported() -> None:
    clips = [clip("clip-01", said="hello", language="en")]
    records = [
        heard("stock-small", "clip-01", "hello there", language="en") | AUTO,
        heard("stock-small", "clip-01", "hej där", language="sv", detected=False,
              confidence=None) | SV,
    ]

    report = bench_report.render_report(records, clips)

    auto, sv = _section(report, "auto"), _section(report, "sv")
    assert "hello there" in auto and "hej där" not in auto
    assert "hej där" in sv and "hello there" not in sv
    assert "1/1" in auto  # the detected English, scored
    assert "1/1" not in sv  # the locked run was never asked to detect


def test_the_locked_section_says_detection_was_not_asked_for_and_the_other_does_not() -> None:
    clips = [clip("clip-01", language="en")]
    records = [
        heard("stock-small", "clip-01", "a", language="en") | AUTO,
        heard("stock-small", "clip-01", "b", language="sv", detected=False,
              confidence=None) | SV,
    ]

    report = bench_report.render_report(records, clips)

    assert "Every measurement here ran with the language fixed" in _section(report, "sv")
    assert "Every measurement here ran with the language fixed" not in _section(report, "auto")


def test_two_records_under_one_setting_leave_only_the_newer_and_count_its_seconds_once() -> None:
    clips = [clip("clip-01", language="sv", seconds=5.0)]
    older = heard("kb-small", "clip-01", "gammal") | AUTO | {"seconds": 100.0}
    newer = heard("kb-small", "clip-01", "ny") | AUTO | {"seconds": 2.5}

    report = bench_report.render_report([older, newer], clips)

    assert "ny" in report and "gammal" not in report
    row = next(ln for ln in report.splitlines() if ln.startswith("| `kb-small`"))
    assert "| 2.5 |" in row  # total: the newer record's seconds alone
    assert "100.0" not in row and "102.5" not in row


def test_a_record_with_no_setting_lands_in_the_sv_section() -> None:
    clips = [clip("clip-01", language="sv")]
    records = [heard("kb-small", "clip-01", "utan inställning")]
    assert "language_setting" not in records[0]

    report = bench_report.render_report(records, clips)

    assert _settings(report) == ["sv"]
    assert "utan inställning" in _section(report, "sv")


def test_a_record_with_no_setting_and_a_newer_sv_one_are_the_same_group() -> None:
    clips = [clip("clip-01", language="sv")]
    records = [
        heard("kb-small", "clip-01", "gammal"),
        heard("kb-small", "clip-01", "ny") | SV,
    ]

    report = bench_report.render_report(records, clips)

    assert _settings(report) == ["sv"]
    assert "ny" in report and "gammal" not in report


def test_a_candidate_appears_only_in_the_sections_it_has_records_for() -> None:
    clips = [clip("clip-01", language="sv")]
    records = [
        heard("kb-small", "clip-01", "a") | AUTO,
        heard("kb-small", "clip-01", "b") | SV,
        heard("kb-medium", "clip-01", "c") | SV,
    ]

    report = bench_report.render_report(records, clips)

    assert "kb-medium" not in _section(report, "auto")
    assert "kb-medium" in _section(report, "sv")
    assert "kb-small" in _section(report, "auto")


def test_a_candidate_measured_under_one_setting_is_not_called_unmeasured() -> None:
    clips = [clip("clip-01", language="sv")]
    report = bench_report.render_report([heard("kb-small", "clip-01", "a") | AUTO], clips)

    assert "`kb-small`" not in report.split("## Not measured")[-1]


def test_a_file_under_one_setting_renders_one_section() -> None:
    clips = [clip("clip-01", said="hej", language="sv")]
    records = [heard("kb-small", "clip-01", "hej") | AUTO]

    report = bench_report.render_report(records, clips)

    assert _settings(report) == ["auto"]


def test_sections_come_detecting_first_then_the_locked_settings() -> None:
    clips = [clip("clip-01", language="sv")]
    records = [
        heard("kb-small", "clip-01", "a") | SV,
        heard("kb-small", "clip-01", "b") | {"language_setting": "en"},
        heard("kb-small", "clip-01", "c") | AUTO,
    ]

    assert _settings(bench_report.render_report(records, clips)) == ["auto", "en", "sv"]


def test_each_heading_says_whether_the_language_was_detected_or_locked() -> None:
    clips = [clip("clip-01", language="sv")]
    records = [heard("kb-small", "clip-01", "a") | AUTO, heard("kb-small", "clip-01", "b") | SV]

    report = bench_report.render_report(records, clips)

    assert re.search(r"^## Setting `auto`.*detected", report, flags=re.MULTILINE)
    assert re.search(r"^## Setting `sv`.*locked to \*\*sv\*\*", report, flags=re.MULTILINE)


def test_the_hearing_and_detection_breakdowns_cover_one_setting_each() -> None:
    clips = [clip("c1", said="hello", language="en"), clip("c2", said="hej", language="sv")]
    records = [
        heard("stock-small", "c1", "hello", language="en") | AUTO,
        heard("stock-small", "c2", "hej", language="sv") | AUTO,
        heard("stock-small", "c1", "hej", language="sv", detected=False,
              confidence=None) | SV,
    ]

    report = bench_report.render_report(records, clips)

    assert "Language detection" in _section(report, "auto")
    assert "Language detection" not in _section(report, "sv")
    assert "2/2" in _section(report, "auto")


def test_other_settings_records_never_make_the_report_advise_deleting_the_file() -> None:
    clips = [clip("c1", language="en"), clip("c2", language="en")]
    records = [
        heard("stock-small", "c1", "a", language="en") | AUTO,
        heard("stock-small", "c2", "b", language="en") | AUTO,
        heard("stock-small", "c1", "c", language="sv", detected=False, confidence=None) | SV,
    ]

    report = bench_report.render_report(records, clips)

    assert "Delete the results file" not in report
    assert "different `--language` setting" not in report


def test_a_short_denominator_within_one_setting_is_still_named() -> None:
    clips = [clip("c1", language="sv"), clip("c2", language="sv")]
    records = [
        heard("kb-small", "c1", "a") | AUTO,
        heard("kb-small", "c2", "b") | AUTO,
        heard("kb-medium", "c1", "a") | AUTO,
    ]

    report = bench_report.render_report(records, clips)

    assert "`kb-medium` on 1 of 2" in _section(report, "auto")
    assert "`kb-small` on" not in report
