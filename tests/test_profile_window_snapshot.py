"""One redraw reads one consistent state, and a stale row click is refused (#382).

The profile window's drawing used to read the editor one property at a time
while a tray opening replaced the reading from another thread, so one redraw
could pair the old list with the new selection.  Now the editor hands the
drawing one :meth:`~tersio.profile_edit.ProfileEditor.snapshot`, made under its
lock, and :meth:`~tersio.profile_edit.ProfileEditor.request_profile` refuses an
index the current reading does not have.

Everything here goes through :mod:`tersio.profile_edit`; nothing imports the
drawing.  The drawing's own half is in ``test_profile_window_drawing_stubbed``.
"""
from __future__ import annotations

import pytest

from tersio.profile_edit import (
    DISCARD,
    AdditionField,
    DialField,
    ProfileEditor,
)
from tersio.profile_window import PromptView, ProfileView, WindowView

WORDS = ("Low", "Mid", "High")


def _profile(name: str, *, polish: str = "Mid", active: bool = False) -> ProfileView:
    return ProfileView(
        name=name,
        active=active,
        locked=False,
        dials=(),
        additions=(),
        prompts=(PromptView("Swedish", f"Rensa texten, {name}.", (0, 5)),),
        dial_fields=(DialField("polish", "Polish", WORDS, polish),),
        addition_fields=(AdditionField("sv", "Swedish addition", f"ord för {name}"),),
    )


def _view(*names: str, chosen: str = "") -> WindowView:
    return WindowView(
        cleanup_off=None,
        profiles=tuple(
            _profile(name, active=name == (chosen or names[0])) for name in names
        ),
    )


def _editor(*views: WindowView) -> ProfileEditor:
    """An editor whose first :meth:`opened` is the first view; the rest are
    what a later opening finds in the file."""
    editor = ProfileEditor(load=lambda: views[-1])
    editor.opened(views[0])
    return editor


def _shown(snapshot) -> "tuple":  # noqa: ANN001
    """Everything the drawing reads about the profile shown, from one reading."""
    shown = snapshot.profile
    return (
        snapshot.chosen,
        shown,
        snapshot.lock_note,
        snapshot.question,
        snapshot.answers,
        snapshot.dirty,
        snapshot.notice,
        snapshot.offer_reload,
        snapshot.can_rename_and_delete,
        snapshot.rename_note,
        None
        if shown is None
        else tuple(snapshot.dial(f.dial) for f in shown.dial_fields),
        None
        if shown is None
        else tuple(snapshot.addition(f.language) for f in shown.addition_fields),
    )


# ---------------------------------------------------------------------------
# The snapshot
# ---------------------------------------------------------------------------


def test_a_snapshot_taken_before_a_shorter_reopening_stays_whole() -> None:
    """The list had three profiles and the third was shown; the tray reopens
    the window on a file with one.  The snapshot taken before still has the
    three, and the third, and the third's own words."""
    editor = _editor(_view("Standard", "Formell", "Kort"), _view("Standard"))
    assert editor.request_profile(2)
    editor.set_dial("polish", "High")
    editor.set_addition("sv", "mina egna ord")
    # Unsaved edits keep the old reading, so discard them to let the reopening
    # replace it, with the snapshot taken first.
    snapshot = editor.snapshot()
    before = _shown(snapshot)

    editor.request_close()
    editor.answer(DISCARD)
    editor.opened(_view("Standard"))

    assert [p.name for p in editor.content.profiles] == ["Standard"]
    assert [p.name for p in snapshot.content.profiles] == ["Standard", "Formell", "Kort"]
    assert snapshot.chosen == 2
    assert snapshot.profile.name == "Kort"
    assert snapshot.dial("polish") == "High"
    assert snapshot.addition("sv") == "mina egna ord"
    assert _shown(snapshot) == before
    # Every field is consistent with the list it came with.
    assert snapshot.content.profiles[snapshot.chosen] is snapshot.profile
    assert snapshot.dial("polish") in snapshot.profile.dial_fields[0].choices


def test_a_snapshot_taken_after_the_reopening_is_the_new_reading() -> None:
    editor = _editor(_view("Standard", "Formell", "Kort"), _view("Standard"))
    assert editor.request_profile(2)
    editor.opened(_view("Standard"))

    snapshot = editor.snapshot()

    assert [p.name for p in snapshot.content.profiles] == ["Standard"]
    assert snapshot.chosen == 0
    assert snapshot.profile.name == "Standard"
    assert snapshot.dial("polish") == "Mid"


def test_a_snapshot_agrees_with_the_properties_it_replaces() -> None:
    editor = _editor(_view("Standard", "Formell"))
    editor.set_dial("polish", "Low")
    snapshot = editor.snapshot()

    assert snapshot.content is editor.content
    assert snapshot.chosen == editor.chosen
    assert snapshot.profile == editor.profile
    assert snapshot.dirty == editor.dirty is True
    assert snapshot.question == editor.question
    assert snapshot.answers == editor.answers
    assert snapshot.lock_note == editor.lock_note
    assert snapshot.can_rename_and_delete == editor.can_rename_and_delete
    assert snapshot.rename_note == editor.rename_note
    assert snapshot.notice == editor.notice
    assert snapshot.offer_reload == editor.offer_reload
    assert snapshot.dial("polish") == editor.dial("polish") == "Low"
    assert snapshot.addition("sv") == editor.addition("sv")


def test_a_snapshot_is_unaffected_by_a_later_edit() -> None:
    editor = _editor(_view("Standard"))
    snapshot = editor.snapshot()

    editor.set_dial("polish", "High")

    assert snapshot.dial("polish") == "Mid"
    assert snapshot.dirty is False
    assert editor.snapshot().dial("polish") == "High"


def test_a_snapshot_of_an_editor_never_opened_is_empty_and_does_not_raise() -> None:
    editor = ProfileEditor(load=lambda: _view("Standard"))

    snapshot = editor.snapshot()

    assert snapshot.content is None
    assert snapshot.chosen is None
    assert snapshot.profile is None
    assert snapshot.question is None


# ---------------------------------------------------------------------------
# A stale row click
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("stale", [3, 7, 100, -1, -4])
def test_a_click_on_a_row_the_reading_does_not_have_is_refused(stale: int) -> None:
    """The list the user clicked in had five rows; the reading has one."""
    editor = _editor(_view("Standard"))
    golden = _shown(editor.snapshot())

    assert editor.request_profile(stale) is False

    assert _shown(editor.snapshot()) == golden
    # Every later read still works.
    assert editor.profile.name == "Standard"
    assert editor.dial("polish") == "Mid"
    assert editor.addition("sv") == "ord för Standard"
    assert editor.question is None


def test_a_stale_click_with_unsaved_edits_changes_nothing_and_asks_nothing() -> None:
    """Not even the unsaved-edits question is raised for a row that is not
    there, and the edits are kept."""
    editor = _editor(_view("Standard", "Formell"))
    editor.set_dial("polish", "High")
    editor.set_addition("sv", "mina egna ord")
    golden = _shown(editor.snapshot())

    assert editor.request_profile(5) is False

    after = editor.snapshot()
    assert _shown(after) == golden
    assert after.question is None
    assert after.dirty is True
    assert after.dial("polish") == "High"
    assert after.addition("sv") == "mina egna ord"
    # The next ordinary click still raises the question it always did.
    assert editor.request_profile(1) is False
    assert editor.question is not None


def test_a_stale_click_after_a_shorter_reopening_leaves_the_editor_readable() -> None:
    """The road the ticket names: the click comes from the old list after the
    tray has reopened the window on a shorter file."""
    editor = _editor(_view("Standard", "Formell", "Kort"), _view("Standard"))
    editor.opened(_view("Standard"))

    assert editor.request_profile(2) is False

    assert editor.chosen == 0
    assert editor.profile.name == "Standard"
    assert editor.dial("polish") == "Mid"
    assert editor.snapshot().profile.name == "Standard"


def test_a_stale_click_with_no_reading_at_all_is_refused() -> None:
    editor = ProfileEditor(load=lambda: _view("Standard"))

    assert editor.request_profile(0) is False

    assert editor.chosen is None
    assert editor.profile is None


def test_a_click_on_a_row_the_reading_has_still_switches_the_profile() -> None:
    """A guard: what the refusal must not touch."""
    editor = _editor(_view("Standard", "Formell"))

    assert editor.request_profile(1) is True

    assert editor.profile.name == "Formell"
