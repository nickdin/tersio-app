"""A typed revision after a lost release pastes into the window read at the press
(GitHub issues #708 and #711 together).

#708 lets a typed instruction past the paste gate although the revision key's
release was lost; #711 reads the focused window at the press, before the box
takes the keyboard, and the session carries it.  The two meet here: the paste
the gate now allows is checked against the window the press read, so it lands
where the user was and nowhere else.

The same test point as ``tests/test_revision_typed_paste_gate.py``: the daemon
over the real box presenter and the real paster, a lost release being a press
the fake listener is never told the end of.
"""

from __future__ import annotations

import asyncio
import functools

import pytest

from test_revision_key import REVISED_TEXT
from test_revision_pasted import KATE, MAIL, Pasting
from test_revision_typed_paste_gate import _typed_after_a_lost_release
from tersio import revision


def test_a_typed_revision_after_a_lost_release_pastes_into_the_window_read_at_the_press(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the gate still counts the revision key's lost release for a
    typed line (#708's side: nothing is pasted), or if the window is read after
    the box took the keyboard (#711's side: the first reading is the box, not
    Kate's window, and the paste is refused)."""
    pasting = Pasting(monkeypatch)

    asyncio.run(_typed_after_a_lost_release(pasting))

    assert pasting.keyboard.pasted == [REVISED_TEXT]
    assert pasting.desk.readings[0][1] == KATE


def test_a_typed_revision_after_a_lost_release_is_not_pasted_into_another_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the session does not carry the window read at the press (#711's
    side: an unknown window guards nothing, and the text is pasted into the mail
    the user moved to while typing)."""
    pasting = Pasting(monkeypatch)

    def move_to_the_mail() -> None:
        pasting.desk.window = MAIL

    asyncio.run(_typed_after_a_lost_release(pasting, move_to_the_mail))

    assert pasting.desk.readings[0][1] == KATE
    assert pasting.keyboard.pasted == []


class _TheReader:
    """The daemon's started window reading (#711): answers the mail at the
    press, a window other than the one the paster's own focus has then."""

    def __init__(self) -> None:
        self.reads = 0

    async def current(self):  # noqa: ANN202
        self.reads += 1
        return MAIL

    async def start(self) -> bool:
        return True

    async def close(self) -> None:
        return None

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


def test_the_paste_is_aimed_at_the_window_the_reader_read_not_the_pasters_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if ``_window_at_the_press`` ignores the ``window_reader`` the daemon
    hands the revision (#711's wiring) and asks the paster's own focus instead
    (#730): the paster's focus answers KATE at the press, the reader MAIL, and
    the user is in MAIL when the text is ready, so only a session carrying the
    reader's window pastes; with the fallback it is compared to KATE and kept in
    the box."""
    reader = _TheReader()
    monkeypatch.setattr(
        revision,
        "Revisions",
        functools.partial(revision.Revisions, window_reader=reader),
    )
    pasting = Pasting(monkeypatch)

    def move_to_the_mail() -> None:
        pasting.desk.window = MAIL

    asyncio.run(_typed_after_a_lost_release(pasting, move_to_the_mail))

    assert reader.reads == 1, "the press read the window through the reader"
    assert pasting.keyboard.pasted == [REVISED_TEXT]
