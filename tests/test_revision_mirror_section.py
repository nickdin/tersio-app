"""The mirror's section for revisions (GitHub issue #638, spec #624 § The record).

Revisions are counted in a section of their own and never among the
dictations; a record with no revision gives the page it always gave, held to
``tests/goldens/638-mirror-without-revisions.html``, which was written by the
reader and the page from before this ticket.  Every test writes its record into
its own ``tmp_path``.
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tersio import mirror, revision
from tersio.revision_reply import REFUSAL_CASES

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 10, 15, 0, tzinfo=ZONE)
GOLDEN = Path(__file__).parent / "goldens" / "638-mirror-without-revisions.html"
#: Stands in the golden for the directory the record was written into.
PLACE = "<record-dir>"


def _stamp(days: float = 0, minutes: float = 0) -> str:
    moment = NOW - timedelta(days=days) + timedelta(minutes=minutes - 120)
    return moment.isoformat(timespec="milliseconds")


def _dictation(stamp: str, **over: object) -> dict:
    line = {
        "timestamp": stamp, "mode": "cleaned", "outcome": "boxed_cleaned",
        "raw_text": "raw <words>", "cleaned_text": "cleaned & words",
        "profile": {"name": "Work", "id": "p1", "polish": 3, "written_language": 3,
                    "freedom": 3, "structure": 3, "emoji": 1,
                    "addition_swedish": "", "addition_english": ""},
        "cleanup_model": "claude-haiku-4-5", "whisper_model": "w", "language": "sv",
        "target_language": None, "audio_peak": 0.4,
    }
    line.update(over)
    return line


def _verdict(target: str, word: str, minutes: float = 1, **over: object) -> dict:
    line = {
        "timestamp": _stamp(0, minutes), "kind": "verdict", "dictation": target,
        "verdict": word, "reason": None, "edited_text": None, "took_part": False,
    }
    line.update(over)
    return line


def plain_lines() -> "list[object]":
    """A record with no revision: a copied, an edited, a late thumbed-down and
    a translated dictation, an old, a quiet and an empty one, a line of an
    unknown kind, a judgment pointing at nothing, one with an unknown word and a
    damaged line.  A text stands for a line that is not JSON."""
    a, b, c, d = _stamp(0, 0), _stamp(0, 2), _stamp(0, 4), _stamp(0, 6)
    old, quiet, empty, odd = _stamp(60), _stamp(0, 8), _stamp(0, 10), _stamp(0, 12)
    return [
        _dictation(a),
        _verdict(a, "copied"),
        _dictation(b),
        _verdict(b, "edited", edited_text="edited words"),
        _dictation(c, mode="raw", outcome="boxed_raw", cleaned_text=None,
                   profile=None, cleanup_model=None, language="en"),
        _verdict(c, "unjudged"),
        _verdict(c, "wrong", 30, late=True),
        _dictation(d, mode="translated", target_language="en"),
        _verdict(d, "never_shown"),
        _dictation(old),
        _dictation(quiet, audio_peak=0.0001),
        _dictation(empty, outcome="empty", raw_text="", cleaned_text=None),
        _dictation(odd),
        _verdict(odd, "applauded"),
        {"timestamp": _stamp(0, 14), "kind": "from-a-newer-tersio"},
        _verdict(_stamp(0, 99), "copied"),
        "not json at all",
    ]


def write(directory: Path, lines: "list[object]") -> Path:
    path = directory / "empirics.jsonl"
    path.write_text(
        "".join(
            (line if isinstance(line, str) else json.dumps(line, ensure_ascii=False)) + "\n"
            for line in lines
        ),
        encoding="utf-8",
    )
    return path


def page_of(directory: Path, lines: "list[object]") -> str:
    record = mirror.read_record(write(directory, lines))
    return mirror.render(record, NOW).replace(str(directory), PLACE)


def _revision(minutes: float, **over: object) -> dict:
    line = {
        "timestamp": _stamp(0, 20 + minutes), "kind": "revision", "source": "marked",
        "points_at": None, "text": "The meeting is on Tuesday.",
        "instruction_heard": "make it shorter", "instruction_sent": "make it shorter",
        "instruction_by": "spoken", "outcome": "revised",
        "revised_text": "Meeting Tuesday.", "refusal_part": None, "failure": None,
        "cleanup_provider": "anthropic", "cleanup_model": "model-one",
        "whisper_model": "w", "language": "en", "confidence": 0.9,
        "audio_duration_s": 1.0,
    }
    line.update(over)
    return line


def revision_lines() -> "list[object]":
    """Two spoken and two typed revisions that reached the user, one dismissed,
    two refusals of one case, one of another, a nothing-to-change, a failure of
    each kind."""
    copied, edited = _revision(0), _revision(1)
    typed = {"instruction_by": "typed", "instruction_heard": None, "audio_duration_s": None}
    typed_copied = _revision(2, **typed)
    thumbed = _revision(
        3, **typed, cleanup_model="model-two",
        text="<script>picked()</script> & \"more\"",
        instruction_sent="<b>instruct</b>", revised_text="<i>revised</i>",
    )
    dismissed = _revision(4)

    def stopped(minutes: float, outcome: str) -> dict:
        return _revision(minutes, outcome=outcome, revised_text=None)

    return [
        copied, _verdict(copied["timestamp"], "copied", 40),
        edited, _verdict(edited["timestamp"], "edited", 41, edited_text="Tuesday <meet>."),
        typed_copied, _verdict(typed_copied["timestamp"], "copied", 42),
        thumbed, _verdict(thumbed["timestamp"], "wrong", 43, late=True),
        dismissed, _verdict(dismissed["timestamp"], "never_shown", 44),
        stopped(5, "question"), stopped(6, "question"), stopped(7, "two_readings"),
        stopped(8, "nothing_to_change"),
        stopped(9, "engine_unreachable"), stopped(10, "unusable_answer"),
    ]


def _section(page: str) -> str:
    start = page.index("<h2>Revisions</h2>")
    end = page.find("<h2>", start + 4)
    return page[start:] if end < 0 else page[start:end]


def _rows(section: str, heading: str) -> "list[list[str]]":
    table = section.split(f"<h3>{heading}</h3>", 1)[1].split("</table>", 1)[0]
    body = table.split("<tbody>", 1)[1]
    return [
        [re.sub(r"<[^>]+>", "", cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row)]
        for row in re.findall(r"<tr>(.*?)</tr>", body)
    ]


def test_a_record_with_no_revision_gives_the_page_it_gave_before(tmp_path: Path) -> None:
    """Breaks if anything of the revision's section, style or notes reaches a
    page whose record holds no revision, or if a dictation's number moves."""
    assert page_of(tmp_path, plain_lines()) == GOLDEN.read_text(encoding="utf-8")


def test_revisions_leave_the_dictations_numbers_as_they_were(tmp_path: Path) -> None:
    """Breaks if a revision is counted as a dictation, or its judgment lands on
    one: everything above the revisions' section must be the page without them."""
    page = page_of(tmp_path, plain_lines() + revision_lines())

    before = GOLDEN.read_text(encoding="utf-8")
    assert page.split("<h2>Revisions</h2>")[0] == before.split("</body>")[0]
    assert "“revision”" not in page


def test_judgments_are_counted_per_model_and_by_how_the_instruction_came(
    tmp_path: Path,
) -> None:
    """Breaks if spoken and typed are added together, two models are, or the
    dismissed revision is counted as copied or edited."""
    section = _section(page_of(tmp_path, revision_lines()))

    # model, instruction, copied, edited, thumbs-down, unjudged, pasted,
    # clipboard, never shown, not judged yet
    assert _rows(section, "Judgments") == [
        ["model-one", "spoken", "1", "1", "0", "0", "0", "0", "1", "0"],
        ["model-one", "typed", "1", "0", "0", "0", "0", "0", "0", "0"],
        ["model-two", "typed", "0", "0", "1", "0", "0", "0", "0", "0"],
    ]


def test_a_pasted_revision_is_counted_apart_from_the_never_shown(tmp_path: Path) -> None:
    """Breaks if a pasted revision is counted as never shown, or in both, or one
    without ``pasted: true`` on its judgment line is counted as pasted."""
    pasted, dismissed, worded = _revision(0), _revision(1), _revision(2)
    section = _section(page_of(tmp_path, [
        pasted, _verdict(pasted["timestamp"], "never_shown", 40, pasted=True),
        dismissed, _verdict(dismissed["timestamp"], "never_shown", 41),
        worded, _verdict(worded["timestamp"], "never_shown", 42, pasted=1),
    ]))

    assert re.findall(r"<th>(.*?)</th>", section)[6:9] == [
        "pasted", "clipboard", "never shown",
    ]
    assert _rows(section, "Judgments") == [
        ["model-one", "spoken", "0", "0", "0", "0", "1", "0", "2", "0"],
    ]


def test_a_revision_on_the_clipboard_is_counted_apart_from_the_never_shown(
    tmp_path: Path,
) -> None:
    """Breaks if a revised text that went to the clipboard is counted as never
    shown (#664), or one without ``clipboard: true`` as on the clipboard."""
    copied, dismissed, worded = _revision(0), _revision(1), _revision(2)
    section = _section(page_of(tmp_path, [
        copied, _verdict(copied["timestamp"], "never_shown", 40, clipboard=True),
        dismissed, _verdict(dismissed["timestamp"], "never_shown", 41),
        worded, _verdict(worded["timestamp"], "never_shown", 42, clipboard=1),
    ]))

    assert _rows(section, "Judgments") == [
        ["model-one", "spoken", "0", "0", "0", "0", "0", "1", "2", "0"],
    ]


def test_refusals_are_counted_by_case_and_failures_apart(tmp_path: Path) -> None:
    """Breaks if a refusal is counted as a failure, two cases share a row, or a
    refusal gets a judgment row."""
    section = _section(page_of(tmp_path, revision_lines()))

    assert _rows(section, "Refusals") == [
        ["can be read two ways", "1"],
        ["a question", "2"],
        ["nothing to change", "1"],
    ]
    assert _rows(section, "Failures") == [
        ["the engine could not be reached", "1"],
        [html.escape("the engine's answer could not be used"), "1"],
    ]


def test_every_refusal_case_is_counted_under_its_own_name(tmp_path: Path) -> None:
    """Breaks if any two cases swap names, or one is given another's (#674):
    each has a count of its own."""
    cases = [
        "does_not_fit", "two_readings", "one_part", "question", "new_text",
        "empty_result", "nothing_to_change",
    ]
    lines: "list[object]" = []
    for count, case in enumerate(cases, start=1):
        lines += [
            _revision(len(lines) + i, outcome=case, revised_text=None)
            for i in range(count)
        ]

    section = _section(page_of(tmp_path, lines))

    assert _rows(section, "Refusals") == [
        ["does not fit the text", "1"],
        ["can be read two ways", "2"],
        ["one part could not be done", "3"],
        ["a question", "4"],
        ["a new text asked for", "5"],
        ["would leave no text", "6"],
        ["nothing to change", "7"],
    ]


def test_unjudged_and_not_judged_yet_are_two_columns(tmp_path: Path) -> None:
    """Breaks if the columns *unjudged* and *not judged yet* change places
    (#674)."""
    replaced = _revision(0)
    section = _section(page_of(tmp_path, [
        replaced, _verdict(replaced["timestamp"], "unjudged", 40),
        _revision(1), _revision(2),
    ]))

    headers = re.findall(r"<th>(.*?)</th>", section)
    (row,) = _rows(section, "Judgments")
    assert (row[headers.index("unjudged")], row[headers.index("not judged yet")]) == (
        "1", "2",
    )


def test_the_edited_and_thumbed_down_are_listed_side_by_side_and_escaped(
    tmp_path: Path,
) -> None:
    """Breaks if a copied or dismissed revision is listed, a column is missing,
    or any text from the record reaches the page unescaped: the picked-up text
    may be somebody else's."""
    section = _section(page_of(tmp_path, revision_lines()))

    listing = section.split("<h3>Edited and thumbed down</h3>", 1)[1]
    assert re.findall(r"<th>(.*?)</th>", listing) == [
        "when", "judgment", "instruction by", "picked up", "instruction",
        "revised", "edited", "recording",
    ]
    rows = _rows(section, "Edited and thumbed down")
    assert [row[1:3] for row in rows] == [
        ["edited", "spoken"],
        ["thumbs-down, judged late", "typed"],
    ]
    assert rows[0][3:7] == [
        "The meeting is on Tuesday.", "make it shorter", "Meeting Tuesday.",
        html.escape("Tuesday <meet>."),
    ]
    assert rows[1][3:7] == [
        html.escape("<script>picked()</script> & \"more\""),
        html.escape("<b>instruct</b>"), html.escape("<i>revised</i>"), "",
    ]
    assert "<script>" not in section and "<b>instruct" not in section
    # A typed instruction has no recording to point at.
    assert rows[0][7].endswith(".wav") and rows[1][7] == ""


def test_a_record_of_only_revisions_is_not_an_empty_page(tmp_path: Path) -> None:
    """Breaks if the page says nothing has been dictated and stops there,
    hiding the section."""
    page = page_of(tmp_path, revision_lines())

    assert "<h2>Revisions</h2>" in page
    assert "<h1>The record is empty</h1>" not in page
    assert "Nothing was dictated in the last 30 days." in page


def test_an_unknown_ending_and_an_unknown_judgment_are_said(tmp_path: Path) -> None:
    """Breaks if a revision a newer Tersio ended some other way is dropped, or
    its unknown judgment word is counted silently or as a dictation's."""
    odd = _revision(0, outcome="<odd>", revised_text=None)
    judged = _revision(1)
    page = page_of(tmp_path, [odd, judged, _verdict(judged["timestamp"], "applauded", 40)])

    assert [html.escape("<odd>"), "1"] in _rows(_section(page), "Failures")
    assert "1 judgment(s) on a revision used a word this page does not know" in page
    assert "those dictations" not in page


def test_a_revision_line_with_no_usable_time_is_a_damaged_line(tmp_path: Path) -> None:
    """Breaks if such a line is counted, or its judgment also called an orphan."""
    broken = _revision(0, timestamp="yesterday")
    record = mirror.read_record(
        write(tmp_path, [broken, _verdict("yesterday", "copied")])
    )

    assert record.revisions == [] and record.dictations == []
    assert record.problems == ["1 line(s) of the record could not be read and are not counted."]


def test_the_mirror_reads_the_words_the_revision_writes() -> None:
    """Breaks if the revision's outcome or typed word, or a refusal case, is
    renamed and the mirror's own copy of it is not."""
    assert (mirror._REVISED, mirror._TYPED) == (revision.REVISED, revision.BY_TYPED)
    named = set(mirror._REFUSAL_NAMES) | set(mirror._FAILURE_NAMES)
    assert named == {*REFUSAL_CASES, revision.NOTHING_TO_CHANGE,
                     revision.ENGINE_UNREACHABLE, revision.UNUSABLE_ANSWER}


def test_the_chain_pointers_survive_the_reading(tmp_path: Path) -> None:
    """Breaks if the reader drops where the text came from or the line it
    pointed at."""
    first = _revision(0)
    second = _revision(1, source="box", points_at=first["timestamp"])

    record = mirror.read_record(write(tmp_path, [first, second]))

    assert [(r.source, r.points_at) for r in record.revisions] == [
        ("marked", None),
        ("box", first["timestamp"]),
    ]
