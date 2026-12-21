"""A capped dictation's box taken down by a failed restore ends its key's swallow (GitHub issue #281).

#263: the press swallowed after a cap ending counts only while that
dictation's box is on screen.  The presenter hears a box leave through its
buttons.  There is one road that takes a box down without any button: a newer
show is abandoned, the real drawing puts the standing box back
(``GtkBox._standing_restore``, issues #228 and #244), and **that restore
raises**, so the drawing takes the window down.  The box is gone, the
presenter still thinks it stands, and the key stayed swallowed for ever.

Driven over the drawing's real ``_show_now`` / ``_hide_now`` /
``_standing_restore`` (the fake-widget seam of
``tests/test_abandoned_draw_restores.py``), the real ``BoxPresenter`` and the
real ``Gesture``.
"""

from __future__ import annotations

import asyncio

import pytest

from test_abandoned_draw_restores import _real_drawing
from test_box import FakeDelivery, FakeNotifier
from test_cap_ends_dictation import _settle
from test_cap_swallow_ends_with_box import (
    AN_HOUR_LATER,
    _driven,
    _press_and_release,
    _tap_then_cap,
)
from test_lost_release import (
    CLEANED_KEY,
    _never_the_real_log,  # noqa: F401  (autouse fixture, reused by import)
)
from tersio import box
from tersio.present import FinishedDictation
from tersio.shortcuts import Gesture


class RealDrawingBox:
    """The presenter's ``Box``, backed by the drawing's real GTK-thread methods.

    ``show`` runs the draw on the spot, the way the GTK thread would a moment
    later.  With *abandon_next* set, the presenter has given up on that show:
    the ticket is abandoned while the draw is under way, and the confirmation
    the presenter holds answers ``False``, as a timed-out wait does.
    """

    def __init__(self) -> None:
        self.drawing, self.window = _real_drawing()
        self.shown: list = []
        self.abandon_next = False

    def show(self, text, note, buttons, *, mark=None, layout=None):  # noqa: ANN001, ANN201
        self.shown.append((text, note, buttons, mark))
        ticket = box.ShowTicket()
        abandoned = self.abandon_next
        self.abandon_next = False
        if abandoned:
            real_finish = ticket.finish

            def finish_after_both_waits(shown: bool) -> bool:
                ticket.confirm(0)
                ticket.confirm(0)
                return real_finish(shown)

            ticket.finish = finish_after_both_waits  # type: ignore[method-assign]
        self.drawing._show_now(text, note, mark, buttons, ticket)  # noqa: SLF001
        return (lambda _timeout: False) if abandoned else ticket.confirm

    def hide(self) -> None:
        self.drawing._hide_now()  # noqa: SLF001


def _failing_on_the_third_note(drawing) -> None:  # noqa: ANN001
    """Draw A, draw B, then the restore of A: only the third write fails."""
    real_set_text = drawing._note.set_text  # noqa: SLF001
    calls: list[str] = []

    def set_text(text: str) -> None:
        calls.append(text)
        if len(calls) == 3:
            raise RuntimeError("the restore failed")
        real_set_text(text)

    drawing._note.set_text = set_text  # type: ignore[method-assign]  # noqa: SLF001


def test_a_box_taken_down_by_a_failed_restore_ends_the_swallow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The finding's test: a restore that fails, then a press an hour later."""
    drawing = RealDrawingBox()
    _failing_on_the_third_note(drawing.drawing)
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven(
        monkeypatch, drawing=drawing
    )
    gesture = listener.gestures[CLEANED_KEY]

    async def drive() -> list:
        await _tap_then_cap(listener, deliver, cap, calls, drawing)
        assert drawing.window.visible, "the capped dictation's box is not up"
        drawing.abandon_next = True
        await presenter.present(FinishedDictation(text="the next one", mode="raw"))
        assert not drawing.window.visible, "the failed restore left a box up"
        await _settle()
        return await _press_and_release(deliver, gesture, AN_HOUR_LATER, 0.1)

    seen = asyncio.run(drive())
    assert seen == [Gesture.START, None], (
        "the box left the screen through a failed restore and the key stayed "
        "swallowed"
    )
    assert (parts["recorder"].starts, parts["recorder"].stops) == (2, 1)
    assert presenter._standing is False, (  # noqa: SLF001
        "the presenter still believes a box is standing"
    )
