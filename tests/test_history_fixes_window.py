"""Wave 2 fixes to the history's part of the window (#475's findings).

Each test names the finding it answers.  The drawing is run against the
hand-written toolkit of ``tests/test_profile_window_drawing_stubbed.py`` in a
child process, as ``tests/test_history_window.py`` does; nothing here touches
the desktop.
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tests.test_history_window import _FAKES, _SCENARIO
from tests.test_profile_window_drawing_stubbed import (
    MEMORY_CEILING_BYTES,
    ROOT,
    TIMEOUT_SECONDS,
)

#: The imports, the extra stand-ins and the helpers of the history's own
#: drawing scenario, up to where it builds the editor.
_PRELUDE = _SCENARIO.split("editor = FakeEditor()")[0]


def _drive(body: str) -> dict:
    done = subprocess.run(
        [sys.executable, "-I", "-c", _FAKES + _PRELUDE + body, str(ROOT), str(MEMORY_CEILING_BYTES)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert done.returncode == 0, (
        f"the stubbed history drawing failed ({done.returncode}):\n{done.stderr[-3000:]}"
    )
    return json.loads(done.stdout.strip().splitlines()[-1])


# ---------------------------------------------------------------------------
# #486: the question about unsaved edits is drawn on the profiles page
# ---------------------------------------------------------------------------

_QUESTION_BODY = r'''
editor = FakeEditor()
part = FakePart()
drawing = GtkProfileWindow(editor)
drawing.attach_history(part)
facts = {}

drawing.show_history(editor.content)
(window,) = [w for w in CREATED if isinstance(w, Window)]
(parts,) = [s for s in find(window, Stack) if [n for n, _ in getattr(s, "names", [])][:1] == ["profiles"]]
facts["opened_at"] = parts.props.get("set_visible_child_name")

# ---- the close button, pressed while the history is in front, with edits unsaved
facts["close_kept_it_up"] = window.emit("close-request")
facts["page_after_the_close_button"] = parts.props.get("set_visible_child_name")

# ---- the close button with nothing unsaved lets the window go, and leaves the page
editor.question = None
drawing.show_history(editor.content)
editor.close_answer = False
facts["close_lets_it_hide"] = window.emit("close-request")
facts["page_when_it_hides"] = parts.props.get("set_visible_child_name")

# ---- History... chosen in the tray while a question stands
editor.close_answer = True
editor.question = "Save the changes?"
drawing.show_history(editor.content)
facts["page_with_a_question_standing"] = parts.props.get("set_visible_child_name")

# ---- and with no question, the history opens as asked
editor.question = None
drawing.show_history(editor.content)
facts["page_with_no_question"] = parts.props.get("set_visible_child_name")
print(json.dumps(facts))
'''


@pytest.fixture(scope="module")
def question_facts() -> dict:
    return _drive(_QUESTION_BODY)


def test_486_closing_the_window_from_the_history_with_edits_unsaved_turns_to_the_question(
    question_facts: dict,
) -> None:
    """The question is drawn in the profiles page's bar; the window that will
    not close has to show the page that holds it."""
    assert question_facts["opened_at"] == "history"
    assert question_facts["close_kept_it_up"] is True
    assert question_facts["page_after_the_close_button"] == "profiles"


def test_486_a_close_that_lets_the_window_hide_does_not_move_the_page(
    question_facts: dict,
) -> None:
    assert question_facts["close_lets_it_hide"] is False
    assert question_facts["page_when_it_hides"] == "history"


def test_486_choosing_history_while_a_question_stands_shows_the_question(
    question_facts: dict,
) -> None:
    assert question_facts["page_with_a_question_standing"] == "profiles"
    assert question_facts["page_with_no_question"] == "history"
