"""Where three revision tickets meet (GitHub issues #632, #634 and #639).

Each ticket's own tests run its half.  These run the halves together, through
the daemon and the real box presenter over a fake drawing.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from test_cap_ends_dictation import _settle, _until
from test_revision_key import PICKED_UP
from test_revision_typed_instruction import TYPED, Typing
from tersio import tray


def test_a_typed_instructions_result_shows_its_changes_and_the_typed_line(
    tmp_path: Path,
) -> None:
    """Breaks if the result of a typed instruction comes up without what
    changed, or quotes anything but the line the user typed."""
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.type(TYPED)
        await _settle()
        typing.entry.enter()
        await typing.sent()

    asyncio.run(go())

    _text, note, _buttons, _mark = parts.drawing.shown[1]
    layout = parts.drawing.layouts[1]
    assert layout.instruction == "make it more formal"
    assert layout.changes is not None
    assert layout.changes.old == PICKED_UP
    # By hand, in test_revision_shows_changes.py.
    assert note == "2 new or changed · 6 removed"


def test_finish_the_instruction_is_offered_while_one_is_spoken_not_while_typed(
    tmp_path: Path,
) -> None:
    """Breaks if the tray goes on offering *Finish the instruction* once the
    first typed character has ended the recording, or never offered it."""
    typing = Typing()
    parts = typing.parts
    menus: list[list[str]] = []

    async def go() -> None:
        built = tray.Tray(
            pause=tray.Pause(),
            stop=lambda: None,
            recording=parts.dictation.recording,
            finish=parts.dictation.finish_from_tray,
            revision_key=True,
        )

        def finishes() -> list[str]:
            return [i.label for i in built.menu() if i.label.startswith("Finish")]

        await typing.tap()
        menus.append(finishes())
        typing.entry.type(TYPED[0])
        await _until(lambda: parts.recorder.stops == 1)
        await _settle()
        menus.append(finishes())

    asyncio.run(go())

    assert menus == [["Finish the instruction"], []]
