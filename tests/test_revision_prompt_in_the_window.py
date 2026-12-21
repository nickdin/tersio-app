"""The revision's prompt in the profile window (GitHub issue #639, spec #624
§ The engine and the prompt).

While the revision key is on the window offers the prompt beside the three
cleanup prompts, read-only, exactly as it is sent: it belongs to no profile,
carries no addition and takes no model note.  With the key off the window is as
it was.  The window is asked through :mod:`tersio.profile_window` with a stand-in
drawing; that it is read-only is the real drawing's, run with the stand-in
toolkit of ``tests/test_profile_window_drawing_stubbed.py``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from test_profile_window import _config, _Drawings, _off, _on, _write
from test_profile_window_drawing_stubbed import (
    _CHILD,
    MEMORY_CEILING_BYTES,
    TIMEOUT_SECONDS,
)
from tersio import profile_window
from tersio.revision_prompt import REVISION_PROMPT

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test here may read or write the user's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


def _opened(monkeypatch: pytest.MonkeyPatch, *, on: bool, cleanup=None):  # noqa: ANN001, ANN202
    """What the window shows when a Tersio running with ``revision_key`` *on*
    opens it, over a settings file that says nothing about the key."""
    drawings = _Drawings(monkeypatch)
    _write(_config())
    window = profile_window.build(
        cleanup=cleanup if cleanup is not None else _on(),
        running=_config(revision_key=on),
    )
    window.open()
    return drawings.shown[0]


def test_every_profile_offers_the_revision_prompt_as_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the prompt is missing, differs from what is sent, carries a
    profile's addition or a model note, or stands in the place of a cleanup
    prompt."""
    shown = _opened(monkeypatch, on=True)

    assert [profile.name for profile in shown.profiles] == ["Standard", "Formell"]
    for profile in shown.profiles:
        assert [view.title for view in profile.prompts] == [
            "Swedish", "English", "Translation", "Revision",
        ]
        revision = profile.prompts[-1]
        assert revision.text == REVISION_PROMPT
        assert revision.mine is None
        assert [field.title for field in profile.addition_fields] == [
            "Swedish addition", "English addition",
        ]


def test_with_the_revision_key_off_the_window_has_the_three_prompts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guard.  Breaks if a Tersio without the revision key talks about it."""
    shown = _opened(monkeypatch, on=False)

    for profile in shown.profiles:
        assert [view.title for view in profile.prompts] == [
            "Swedish", "English", "Translation",
        ]


@pytest.mark.parametrize(
    ("on", "keys"),
    [
        (True, "and so are the translate key and the revision key"),
        (False, "and so is the translate key"),
    ],
)
def test_the_windows_cleanup_off_line_names_the_keys_that_are_off(
    monkeypatch: pytest.MonkeyPatch, on: bool, keys: str
) -> None:
    """With the switch on, breaks if the window's line leaves the revision key
    out; with it off, if it mentions it."""
    shown = _opened(monkeypatch, on=on, cleanup=_off())

    assert shown.cleanup_off.startswith(f"Cleaned dictation is off, {keys} — ")


_DRIVE = r'''
from tersio.config import Config, default_profile
from tersio.profile_window import view
from tersio.revision_prompt import REVISION_PROMPT
from tersio.tray import CleanupState
from tersio.desktop.profile_window_gtk import GtkProfileWindow

cfg = Config(profiles=[default_profile()], active_profile="Standard")
cfg.revision_key = True
content = view(cfg, CleanupState())
# The stand-in's snapshot answers a word no real dial has.
Snap.dial = lambda self, dial: next(
    field.choices[0] for field in self.profile.dial_fields if field.dial == dial
)
editor = FakeEditor()
editor.content = content
GtkProfileWindow(editor).show(content)
shown = [w for w in CREATED if isinstance(w, TextView) and w.buffer.text == REVISION_PROMPT]
print(json.dumps([
    [w.props.get("set_editable"), w.props.get("set_cursor_visible"), sorted(w.buffer.handlers)]
    for w in shown
]))
'''


def test_the_drawing_shows_the_revision_prompt_read_only() -> None:
    """Breaks if the prompt is not drawn, or is drawn where it can be typed in
    or where typing reaches the profiles."""
    program = _CHILD.split("# ------------------------------------------------------------ the run")[0]
    done = subprocess.run(
        [sys.executable, "-I", "-c", program + _DRIVE, str(ROOT), str(MEMORY_CEILING_BYTES)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-3000:]

    # One view, not editable, no cursor, and nothing listening to its text.
    assert json.loads(done.stdout.strip().splitlines()[-1]) == [[False, False, []]]
