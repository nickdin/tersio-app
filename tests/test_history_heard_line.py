"""Ticket #573: a History row shows what Whisper heard when it differs from its text.

The **heard line** is ``Heard: `` and the dictation's raw text, under the row's
text.  Whether a row has one is decided in the pure view
(:func:`tersio.history.heard_line`), beside :func:`tersio.history.delivered_text`,
and never in the drawing; the search matches it as well as the row's text.
Every record is written into the test's own ``tmp_path``.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tersio import history
from tersio.emplog import VERDICT_COPIED, VERDICT_EDITED
from tersio.history import Filter, build
from tests.test_history_view import NOW, _at, _dictation, _read, _verdict
from tests.test_history_window import _FAKES
from tests.test_profile_window_drawing_stubbed import (
    MEMORY_CEILING_BYTES,
    ROOT,
    TIMEOUT_SECONDS,
)


def _only(tmp_path: Path, lines: "list[dict]"):  # noqa: ANN202
    """The one dictation the record holds, as the mirror's reader has it."""
    (dictation,) = _read(tmp_path, lines).dictations
    return dictation


def _heard(tmp_path: Path, lines: "list[dict]") -> "str | None":
    dictation = _only(tmp_path, lines)
    return history.heard_line(dictation, history.delivered_text(dictation))


# ---------------------------------------------------------------------------
# When a row has a heard line
# ---------------------------------------------------------------------------


def test_a_cleaned_dictation_the_cleanup_changed_hears_the_raw_text(tmp_path: Path) -> None:
    """Break it catches: a heard line never given (always ``None``), or given as
    the cleaned text instead of the raw one."""
    lines = [_dictation(_at(), raw="eh faktura från telia", cleaned="Faktura från Telia.")]

    assert _heard(tmp_path, lines) == "eh faktura från telia"


def test_a_cleaned_dictation_the_cleanup_left_alone_has_no_heard_line(tmp_path: Path) -> None:
    """Break it catches: the heard line given whenever a raw text exists, without
    comparing it to the row's text."""
    lines = [_dictation(_at(), raw="Faktura från Telia.", cleaned="Faktura från Telia.")]

    assert _heard(tmp_path, lines) is None


def test_a_translation_hears_the_swedish_that_was_said(tmp_path: Path) -> None:
    """Break it catches: a translation left out of the heard line (a check on the
    mode rather than on the texts), or the English given as what was heard."""
    lines = [
        _dictation(
            _at(),
            outcome="boxed_cleaned",
            mode="cleaned",
            raw="skicka mig filen igen",
            cleaned="Please send me the file again.",
            target="en",
        )
    ]

    assert _heard(tmp_path, lines) == "skicka mig filen igen"


def test_a_raw_dictation_the_user_edited_hears_the_raw_text(tmp_path: Path) -> None:
    """Break it catches: raw dictations ruled out of the heard line by their mode,
    so an edit never shows what Whisper heard."""
    when = _at()
    lines = [
        _dictation(when, outcome="boxed_raw", mode="raw", raw="ok jag ringer dig sen"),
        _verdict(when, VERDICT_EDITED, edited="Okej, jag ringer dig sen."),
    ]

    assert _heard(tmp_path, lines) == "ok jag ringer dig sen"


def test_a_raw_dictation_nobody_edited_has_no_heard_line(tmp_path: Path) -> None:
    """Break it catches: the heard line given for every dictation with a raw text,
    which would print a raw row's text twice."""
    when = _at()
    lines = [
        _dictation(when, outcome="boxed_raw", mode="raw", raw="ok jag ringer dig sen"),
        _verdict(when, VERDICT_COPIED),
    ]

    assert _heard(tmp_path, lines) is None


def test_a_missing_or_blank_raw_text_has_no_heard_line(tmp_path: Path) -> None:
    """Break it catches: ``None`` raw text compared as a difference (``Heard: None``),
    or a blank one shown as an empty ``Heard: ``."""
    missing = _dictation(_at(hour=9), cleaned="Faktura från Telia.")
    missing["raw_text"] = None
    blank = _dictation(_at(hour=10), raw="  \n", cleaned="Faktura från Telia.")

    (tmp_path / "missing").mkdir()
    (tmp_path / "blank").mkdir()
    assert _heard(tmp_path / "missing", [missing]) is None
    assert _heard(tmp_path / "blank", [blank]) is None


def test_texts_that_differ_only_by_surrounding_whitespace_have_no_heard_line(
    tmp_path: Path,
) -> None:
    """Break it catches: the texts compared as they stand, so a trailing space or
    line break alone raises the line."""
    lines = [_dictation(_at(), raw=" Faktura från Telia.\n", cleaned="Faktura från Telia.")]

    assert _heard(tmp_path, lines) is None


def test_the_heard_text_is_given_without_the_spaces_round_it(tmp_path: Path) -> None:
    """Break it catches: the raw text handed on as it stands, so a leading space
    from Whisper reads ``Heard:  eh…`` and a trailing break adds an empty line."""
    lines = [_dictation(_at(), raw=" eh faktura från telia\n", cleaned="Faktura från Telia.")]

    assert _heard(tmp_path, lines) == "eh faktura från telia"


# ---------------------------------------------------------------------------
# The row carries it, and the search reads it
# ---------------------------------------------------------------------------


def test_the_row_carries_its_heard_line_and_the_words_it_shows(tmp_path: Path) -> None:
    """Break it catches: :func:`build` never filling the row's heard line, or the
    words drawn without ``Heard: `` (or with it on a row that has none)."""
    lines = [
        _dictation(_at(hour=9), raw="eh faktura från telia", cleaned="Faktura från Telia."),
        _dictation(_at(hour=10), raw="Hej då.", cleaned="Hej då."),
    ]

    rows = build(_read(tmp_path, lines), NOW).rows

    assert [(r.heard, r.heard_words) for r in rows] == [
        (None, None),
        ("eh faktura från telia", "Heard: eh faktura från telia"),
    ]


def test_a_word_only_in_the_heard_line_keeps_the_row(tmp_path: Path) -> None:
    """Break it catches: the search matching the row's text alone, so a word the
    user said but the cleanup dropped never finds the dictation."""
    lines = [
        _dictation(_at(hour=9), raw="eh faktura från telia", cleaned="Faktura från Telia."),
        _dictation(_at(hour=10), raw="något annat", cleaned="Något helt annat."),
    ]

    rows = build(_read(tmp_path, lines), NOW, Filter(words="EH FAKTURA")).rows

    assert [r.text for r in rows] == ["Faktura från Telia."]


def test_a_word_only_in_a_raw_text_the_row_does_not_show_finds_nothing(
    tmp_path: Path,
) -> None:
    """The ticket's case, a word found only in the ``raw_text`` of a row with no
    heard line, cannot arise through :func:`build`: a row has no heard line
    only when its raw text is missing, blank, or its own text but for the spaces
    round it, and the search word is trimmed the same way.  So searching
    ``raw_text`` directly and searching the heard line answer alike, and no
    record tells them apart.  What can arise is the nearest case: an edit that
    put the raw text back, so the row shows no heard line and the cleaned text
    is on no visible line.  Break it catches: the search reading the cleaned
    text, which the row does not show, so a found row would not show the word."""
    when = _at()
    lines = [
        _dictation(when, raw="ok jag ringer dig sen", cleaned="Okej, jag ringer dig sen."),
        _verdict(when, VERDICT_EDITED, edited="ok jag ringer dig sen"),
    ]
    record = _read(tmp_path, lines)

    assert build(record, NOW, Filter(words="Okej")).rows == ()
    assert [r.text for r in build(record, NOW, Filter(words="ringer")).rows] == [
        "ok jag ringer dig sen"
    ]


# ---------------------------------------------------------------------------
# The drawing, against the stand-in toolkit
# ---------------------------------------------------------------------------

_SCENARIO = r'''
import json
from datetime import datetime, timedelta, timezone

from tersio import history as H
from tersio import history_window as HW
from tersio.desktop.profile_window_gtk import GtkProfileWindow  # noqa: E402


class SearchEntry(Entry):
    pass


class Frame(Widget):
    pass


Gtk.SearchEntry = SearchEntry
Gtk.Frame = Frame
SelectionMode.NONE = "none"
Stack.get_visible_child_name = lambda self: self.props.get("set_visible_child_name")
Window.get_visible = lambda self: True
Window.get_focus = lambda self: None


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


def find(root, kind):
    return [w for w in walk(root) if isinstance(w, kind)]


ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)


def row(n, *, heard, fresh):
    return H.HistoryRow(
        stamp="stamp-%d" % n, when=NOW - timedelta(minutes=n), text="text %d" % n,
        language="sv", mode="cleaned", judgment="unjudged", fresh=fresh, late=False,
        audio_path="/nowhere/%d.wav" % n, recording=False, heard=heard,
    )


class FakePart:
    def __init__(self):
        self.rows = ()

    def watch(self, listener):
        pass

    def snapshot(self):
        return HW.HistorySnapshot(
            view=H.HistoryView(rows=tuple(self.rows), total=len(self.rows)),
            filter=H.Filter(), notice=None, problem=None, judging=True,
        )

    def showing(self, flag):
        pass


editor = FakeEditor()
part = FakePart()
part.rows = [
    row(1, heard="eh text ett", fresh=True),
    row(2, heard="eh text två", fresh=False),
    row(3, heard=None, fresh=False),
]
drawing = GtkProfileWindow(editor)
drawing.attach_history(part)
drawing.show_history(editor.content)
(window,) = [w for w in CREATED if isinstance(w, Window)]
(parts,) = [s for s in find(window, Stack) if [n for n, _ in getattr(s, "names", [])][:1] == ["profiles"]]
history_page = parts.children[1]


def history_rows():
    (rows,) = find(history_page, ListBox)
    return rows.children


def is_facts_line(widget, when_words):
    return (
        isinstance(widget, Box) and widget.children and isinstance(widget.children[0], Label)
        and not isinstance(widget.children[0], Button) and widget.children[0].text == when_words
    )


def classes(widget):
    return [args[0] for name, args in widget.calls if name == "add_css_class"]


def words_column(listrow, when_words):
    """What the box holding the row's facts line holds, top to bottom."""
    (column,) = [
        b for b in walk(listrow)
        if isinstance(b, Box) and any(is_facts_line(c, when_words) for c in b.children)
    ]
    described = []
    for child in column.children:
        if is_facts_line(child, when_words):
            described.append(["facts"])
        elif isinstance(child, Frame):
            described.append(["field"])
        elif isinstance(child, Label) and not isinstance(child, Button):
            described.append(["label", child.text, classes(child)])
        else:
            described.append([type(child).__name__])
    return described


def heard_labels(listrow):
    return [
        w.text for w in walk(listrow)
        if isinstance(w, Label) and not isinstance(w, Button) and w.text.startswith("Heard:")
    ]


facts = {}
facts["columns"] = [words_column(r, row_.when_words) for r, row_ in zip(history_rows(), part.rows)]
# The user edits the fresh row's field: the heard line stays as it was drawn.
(field,) = [w for w in walk(history_rows()[0]) if isinstance(w, TextView)]
field.buffer.set_text("eh text ett, changed")
facts["heard_after_edit"] = heard_labels(history_rows()[0])
print(json.dumps(facts))
'''


@pytest.fixture(scope="module")
def drawn() -> dict:
    done = subprocess.run(
        [sys.executable, "-I", "-c", _FAKES + _SCENARIO, str(ROOT), str(MEMORY_CEILING_BYTES)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert done.returncode == 0, (
        f"the stubbed history drawing failed ({done.returncode}):\n{done.stderr[-3000:]}"
    )
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_heard_line_sits_under_the_text_and_above_the_facts_line(drawn: dict) -> None:
    """On a plain row, in ``dim-label``.  Break it catches: the heard line never
    drawn, drawn under the facts line or beside the buttons, or in body text."""
    assert drawn["columns"][1] == [
        ["label", "text 2", []],
        ["label", "Heard: eh text två", ["dim-label"]],
        ["facts"],
    ]


def test_an_editable_row_has_its_heard_line_under_the_field(drawn: dict) -> None:
    """Break it catches: the heard line drawn only on a plain row (the editable
    road's branch forgotten), or put inside or above the frame."""
    assert drawn["columns"][0] == [
        ["field"],
        ["label", "Heard: eh text ett", ["dim-label"]],
        ["facts"],
    ]


def test_a_row_with_no_heard_line_is_drawn_as_before(drawn: dict) -> None:
    """Break it catches: an empty ``Heard: `` (or ``Heard: None``) label drawn
    on a row whose view says it has none."""
    assert drawn["columns"][2] == [["label", "text 3", []], ["facts"]]


def test_editing_the_field_leaves_the_heard_line_as_it_was_drawn(drawn: dict) -> None:
    """Break it catches: a handler on the field's changes that rewrites or hides
    the heard line as the user types."""
    assert drawn["heard_after_edit"] == ["Heard: eh text ett"]
