"""Editing a profile in the window and saving it (GitHub issue #354, ADR-0012).

Everything a click does is :class:`tersio.profile_edit.ProfileEditor`'s, so it
is driven here without drawing anything.  The editor is reached the way the
program reaches it: through :class:`tersio.profile_window.ProfileWindow`, with
the drawing replaced.
"""
from __future__ import annotations

import ast
import json
import logging
import os
import threading
from pathlib import Path

import pytest

from tersio import config as config_module
from tersio import profile_edit, profile_window, tray
from tersio.cleanup import ENGLISH, SWEDISH, build_system_prompt
from tersio.config import (
    Config,
    LockedProfile,
    config_path,
    edited_profile_entries,
    write_active_profile,
    write_profiles,
)
from tersio.profile_edit import (
    CHANGED_NOTE,
    DISCARD,
    LOCKED_NOTE,
    SAVE,
    SAVED_NOTE,
    STAY,
    ProfileEditor,
)
from tersio.profile_window import NOT_A_LEVEL, ProfileWindow

DRAWING = (
    Path(__file__).resolve().parent.parent
    / "tersio"
    / "desktop"
    / "profile_window_gtk.py"
)


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test here may read or write the user's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


class _Drawing:
    """Stands in for the drawing: keeps what it was last asked to show."""

    def __init__(self, editor: ProfileEditor) -> None:
        self.editor = editor
        self.shown: list = []

    def show(self, content) -> None:  # noqa: ANN001
        self.shown.append(content)


def _standard() -> dict:
    return {
        "name": "Standard",
        "polish": 1,
        "written_language": 1,
        "freedom": 0,
        "structure": 0,
        "emoji": 0,
        "addition_swedish": "",
        "addition_english": "",
    }


def _formell(**changed) -> dict:  # noqa: ANN003
    return {
        "name": "Formell",
        "polish": 2,
        "written_language": 3,
        "freedom": 2,
        "structure": 1,
        "emoji": 0,
        "addition_swedish": "Stava det Tersio.",
        "addition_english": "Spell it Tersio.",
        **changed,
    }


def _settings(*profiles: dict, **changed) -> dict:  # noqa: ANN003
    return {
        "cleanup_model": "claude-haiku-4-5",
        "sounds": True,
        "profiles": list(profiles) or [_standard(), _formell()],
        "active_profile": "Formell",
        **changed,
    }


def _put(data: dict) -> bytes:
    """Write *data* as the settings file, the way a hand might lay it out."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
    return path.read_bytes()


def _on_disk() -> dict:
    return json.loads(config_path().read_text(encoding="utf-8"))


def _opened(
    monkeypatch: pytest.MonkeyPatch, index: "int | None" = None
) -> "tuple[ProfileWindow, ProfileEditor]":
    """The window opened on the file, showing *index* if one is given."""
    monkeypatch.setattr(profile_window, "_import_window", lambda: _Drawing)
    window = ProfileWindow(cleanup=tray.CleanupState())
    window.open()
    if index is not None:
        assert window.editor.request_profile(index)
    return window, window.editor


def _edit(editor: ProfileEditor) -> None:
    editor.set_dial("polish", "Hard")
    editor.set_addition(SWEDISH, "Skriv Åsa med å.")


# ---------------------------------------------------------------------------
# Edit, Save, and what reaches the file
# ---------------------------------------------------------------------------


def test_a_saved_dial_and_addition_are_in_the_file_and_nothing_else_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keys this version does not know, an entry that is no profile and
    another profile's unusable addition all stay as the file has them."""
    other = {"name": "Kort", "polish": 9, "addition_swedish": None, "mine": [1]}
    before = _settings(
        _standard(),
        {"polish": 3},
        other,
        _formell(colour="blue"),
        a_key_from_later={"kept": True},
    )
    _put(before)
    _, editor = _opened(monkeypatch)
    assert editor.profile.name == "Formell"

    _edit(editor)
    assert editor.save() is True

    expected = json.loads(json.dumps(before))
    expected["profiles"][3]["polish"] = 3
    expected["profiles"][3]["addition_swedish"] = "Skriv Åsa med å."
    written = _on_disk()
    assert written == expected
    assert list(written) == list(before)
    assert list(written["profiles"][3]) == list(before["profiles"][3])
    assert "Skriv Åsa med å." in config_path().read_text(encoding="utf-8")


def test_every_dial_and_both_additions_can_be_edited_by_their_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)

    editor.set_dial("polish", "Minimal")
    editor.set_dial("written_language", "Keep spoken")
    editor.set_dial("freedom", "Free rewrite")
    editor.set_dial("structure", "Active structuring")
    editor.set_dial("emoji", "Add where they fit")
    editor.set_addition(SWEDISH, "ett")
    editor.set_addition(ENGLISH, "two")
    assert editor.save() is True

    assert _on_disk()["profiles"][1] == _formell(
        polish=0,
        written_language=0,
        freedom=3,
        structure=3,
        emoji=2,
        addition_swedish="ett",
        addition_english="two",
    )


def test_a_value_nobody_edited_is_not_rewritten(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A dial that is no level and an addition that is not text are shown
    repaired, and the file keeps them until they are edited."""
    broken = _formell(polish="lots", freedom=11, addition_english=None)
    _put(_settings(_standard(), broken))
    _, editor = _opened(monkeypatch)

    editor.set_dial("emoji", "Keep if spoken")
    assert editor.save() is True

    assert _on_disk()["profiles"][1] == {**broken, "emoji": 1}


def test_the_fields_hold_the_users_words_as_the_file_has_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_standard(), _formell(addition_swedish="  två rader \n")))
    _, editor = _opened(monkeypatch)

    assert editor.addition(SWEDISH) == "  två rader \n"
    assert editor.addition(ENGLISH) == "Spell it Tersio."
    editor.request_profile(0)
    assert editor.addition(SWEDISH) == ""


def test_nothing_applies_until_save(monkeypatch: pytest.MonkeyPatch) -> None:
    before = _put(_settings())
    running = Config.load(config_path())
    monkeypatch.setattr(profile_window, "_import_window", lambda: _Drawing)
    window = ProfileWindow(cleanup=tray.CleanupState(), running=running)
    window.open()

    _edit(window.editor)
    running.reread_profiles()

    assert config_path().read_bytes() == before
    assert running.get_active_profile().polish == 2
    assert running.get_active_profile().addition_swedish == "Stava det Tersio."


def test_the_next_dictations_reread_takes_the_saved_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    running = Config.load(config_path())
    _, editor = _opened(monkeypatch)

    _edit(editor)
    editor.save()
    running.reread_profiles()

    assert running.get_active_profile().polish == 3
    assert running.get_active_profile().addition_swedish == "Skriv Åsa med å."


def test_after_saving_the_prompt_views_show_the_saved_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    assert "Skriv Åsa med å." not in editor.profile.prompts[0].text

    editor.save()

    saved = Config.load(config_path()).get_active_profile()
    assert editor.profile.prompts[0].text.startswith(
        build_system_prompt(saved, SWEDISH)
    )
    assert "Skriv Åsa med å." in editor.profile.prompts[0].text
    assert editor.dial("polish") == "Hard"
    assert editor.dirty is False
    assert editor.notice == SAVED_NOTE


def test_a_second_save_compares_with_what_the_first_one_wrote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    assert editor.save() is True

    editor.set_dial("emoji", "Keep if spoken")
    assert editor.notice is None
    assert editor.save() is True

    assert _on_disk()["profiles"][1]["emoji"] == 1
    assert _on_disk()["profiles"][1]["polish"] == 3


def test_of_two_profiles_with_one_name_the_one_shown_is_the_one_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = _formell(), _formell(emoji=2)
    _put(_settings(_standard(), first, second))
    _, editor = _opened(monkeypatch, 2)

    editor.set_dial("polish", "Minimal")
    assert editor.save() is True

    assert _on_disk()["profiles"] == [_standard(), first, {**second, "polish": 0}]
    assert editor.chosen == 2


def test_a_profile_is_edited_where_the_file_has_no_standard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The window then shows a Standard the file does not hold, and a save
    adds none."""
    _put(_settings(_formell(), active_profile="gone"))
    _, editor = _opened(monkeypatch, 1)
    assert editor.profile.name == "Formell"

    editor.set_dial("polish", "Hard")
    assert editor.save() is True

    assert _on_disk()["profiles"] == [_formell(polish=3)]
    assert _on_disk()["active_profile"] == "gone"


def test_undoing_an_edit_by_hand_leaves_nothing_to_save(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)

    _edit(editor)
    editor.set_dial("polish", "More")
    editor.set_addition(SWEDISH, "Stava det Tersio.")

    assert editor.dirty is False
    assert editor.request_close() is True


def test_a_dial_that_is_no_level_can_be_chosen_and_put_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_standard(), _formell(polish="lots")))
    _, editor = _opened(monkeypatch)
    field = editor.profile.dial_fields[0]
    assert field.choices == (NOT_A_LEVEL, "Minimal", "Light", "More", "Hard")
    assert editor.dial("polish") == NOT_A_LEVEL

    editor.set_dial("polish", "Light")
    assert editor.dirty is True
    editor.set_dial("polish", NOT_A_LEVEL)
    assert editor.dirty is False


def test_a_word_that_is_not_on_the_dial_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)

    with pytest.raises(ValueError):
        editor.set_dial("emoji", "Hard")

    assert editor.dirty is False


# ---------------------------------------------------------------------------
# Standard is locked
# ---------------------------------------------------------------------------


def test_standard_shows_the_same_fields_and_says_it_is_locked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)
    editable = editor.profile
    assert editor.lock_note is None

    editor.request_profile(0)

    assert editor.profile.locked is True
    assert editor.lock_note == LOCKED_NOTE
    assert "Copy" in LOCKED_NOTE and "locked" in LOCKED_NOTE
    assert [f.title for f in editor.profile.dial_fields] == [
        f.title for f in editable.dial_fields
    ]
    assert [f.title for f in editor.profile.addition_fields] == [
        f.title for f in editable.addition_fields
    ]


def test_standards_fields_refuse_an_edit_and_no_save_writes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _put(_settings())
    _, editor = _opened(monkeypatch, 0)

    for dial in ("polish", "written_language", "freedom", "structure", "emoji"):
        field = next(f for f in editor.profile.dial_fields if f.dial == dial)
        with pytest.raises(LockedProfile):
            editor.set_dial(dial, field.words[-1])
    for language in (SWEDISH, ENGLISH):
        with pytest.raises(LockedProfile):
            editor.set_addition(language, "mine")

    assert editor.dirty is False
    assert editor.save() is True
    assert editor.answer(SAVE) is False
    assert editor.request_close() is True
    assert config_path().read_bytes() == before


def _changed_dial(entries: list) -> None:
    entries[0]["polish"] = 3


def _changed_addition(entries: list) -> None:
    entries[0]["addition_swedish"] = "mine"


def _true_for_one(entries: list) -> None:
    entries[0]["polish"] = True


def _removed(entries: list) -> None:
    del entries[0]


def _renamed_away(entries: list) -> None:
    entries[0]["name"] = "Mine"


def _second_standard(entries: list) -> None:
    entries.append({"name": "Standard", "polish": 3})


def _another_renamed_to_standard(entries: list) -> None:
    entries[1]["name"] = "Standard"


@pytest.mark.parametrize(
    "change",
    [
        _changed_dial,
        _changed_addition,
        _true_for_one,
        _removed,
        _renamed_away,
        _second_standard,
        _another_renamed_to_standard,
    ],
)
def test_the_writer_refuses_every_change_to_standard(change) -> None:  # noqa: ANN001
    before = _put(_settings())
    entries = _on_disk()["profiles"]
    change(entries)

    with pytest.raises(LockedProfile):
        write_profiles(entries, read_as=before.decode("utf-8"))

    assert config_path().read_bytes() == before


def test_an_edit_aimed_at_standard_does_not_get_through_the_writer() -> None:
    before = _put(_settings())
    read_as = before.decode("utf-8")
    entries = edited_profile_entries(
        read_as, "Standard", 0, dials={"polish": 3}, additions={}
    )

    with pytest.raises(LockedProfile):
        write_profiles(entries, read_as=read_as)

    assert config_path().read_bytes() == before


def test_a_standard_edited_by_hand_stays_as_the_file_has_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    by_hand = {**_standard(), "polish": 3}
    _put(_settings(by_hand, _formell()))
    _, editor = _opened(monkeypatch)

    _edit(editor)

    assert editor.save() is True
    assert _on_disk()["profiles"][0] == by_hand


# ---------------------------------------------------------------------------
# Leaving with unsaved edits: save, discard or stay
# ---------------------------------------------------------------------------


def _leave_by_closing(editor: ProfileEditor) -> bool:
    return editor.request_close()


def _leave_by_switching(editor: ProfileEditor) -> bool:
    return editor.request_profile(0)


LEAVING = pytest.mark.parametrize(
    "leave", [_leave_by_closing, _leave_by_switching], ids=["close", "switch"]
)


@LEAVING
def test_leaving_with_unsaved_edits_asks_and_changes_nothing_yet(
    monkeypatch: pytest.MonkeyPatch, leave
) -> None:  # noqa: ANN001
    before = _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    assert editor.question is None

    assert leave(editor) is False

    assert editor.question == profile_edit.UNSAVED_QUESTION.format(name="Formell")
    assert [words for _, words in profile_edit.ANSWERS] == ["Stay", "Discard", "Save"]
    assert editor.profile.name == "Formell"
    assert editor.dirty is True
    assert config_path().read_bytes() == before


@LEAVING
def test_answering_save_writes_and_then_leaves(
    monkeypatch: pytest.MonkeyPatch, leave
) -> None:  # noqa: ANN001
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    leave(editor)

    closes = editor.answer(SAVE)

    assert _on_disk()["profiles"][1]["polish"] == 3
    assert _on_disk()["profiles"][0] == _standard()
    assert editor.dirty is False
    assert editor.question is None
    assert closes is (leave is _leave_by_closing)
    assert editor.profile.name == (
        "Formell" if leave is _leave_by_closing else "Standard"
    )


@LEAVING
def test_answering_discard_drops_the_edits_and_leaves(
    monkeypatch: pytest.MonkeyPatch, leave
) -> None:  # noqa: ANN001
    before = _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    leave(editor)

    closes = editor.answer(DISCARD)

    assert config_path().read_bytes() == before
    assert editor.dirty is False
    assert editor.question is None
    assert closes is (leave is _leave_by_closing)
    assert editor.profile.name == (
        "Formell" if leave is _leave_by_closing else "Standard"
    )
    editor.request_profile(1)
    assert editor.dial("polish") == "More"
    assert editor.addition(SWEDISH) == "Stava det Tersio."


@LEAVING
def test_answering_stay_keeps_the_profile_and_the_edits(
    monkeypatch: pytest.MonkeyPatch, leave
) -> None:  # noqa: ANN001
    before = _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    leave(editor)

    assert editor.answer(STAY) is False

    assert config_path().read_bytes() == before
    assert editor.question is None
    assert editor.profile.name == "Formell"
    assert editor.dial("polish") == "Hard"
    assert editor.addition(SWEDISH) == "Skriv Åsa med å."
    assert leave(editor) is False


@LEAVING
def test_a_save_that_fails_when_leaving_stays_with_the_edits(
    monkeypatch: pytest.MonkeyPatch, leave
) -> None:  # noqa: ANN001
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    leave(editor)
    changed = _put(_settings(sounds=False))

    assert editor.answer(SAVE) is False

    assert config_path().read_bytes() == changed
    assert editor.profile.name == "Formell"
    assert editor.dial("polish") == "Hard"
    assert editor.notice == CHANGED_NOTE
    assert editor.question is None


def test_leaving_without_edits_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)

    assert editor.request_close() is True
    assert editor.request_profile(0) is True
    assert editor.question is None
    assert editor.profile.name == "Standard"


def test_choosing_the_profile_already_shown_asks_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)

    assert editor.request_profile(1) is True

    assert editor.question is None
    assert editor.dirty is True


def test_an_answer_that_is_none_of_the_three_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    editor.request_close()

    with pytest.raises(ValueError):
        editor.answer("yes")

    assert editor.dirty is True
    assert editor.question is not None


def test_opening_from_the_tray_again_keeps_unsaved_edits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """And Save still compares with what was read before the edits."""
    _put(_settings())
    window, editor = _opened(monkeypatch)
    _edit(editor)
    changed = _put(_settings(_standard(), _formell(emoji=2)))

    window.open()

    assert editor.dial("polish") == "Hard"
    assert editor.addition(SWEDISH) == "Skriv Åsa med å."
    assert editor.dirty is True
    assert editor.save() is False
    assert editor.notice == CHANGED_NOTE
    assert config_path().read_bytes() == changed


def test_opening_again_without_edits_shows_the_file_as_it_is_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    window, editor = _opened(monkeypatch)
    _put(_settings(_standard(), _formell(emoji=2)))

    window.open()

    assert editor.dial("emoji") == "Add where they fit"
    editor.set_dial("polish", "Hard")
    assert editor.save() is True


# ---------------------------------------------------------------------------
# The file changed on disk since the window read it
# ---------------------------------------------------------------------------


def _hand_edit_elsewhere() -> None:
    _put(_settings(sounds=False))


def _tray_switch() -> None:
    _put(_settings(active_profile="Standard"))


def _same_size_and_time() -> None:
    """One character changed, and the file's times put back as they were."""
    path = config_path()
    stat = path.stat()
    path.write_bytes(path.read_bytes().replace(b'"emoji": 0', b'"emoji": 2', 1))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def _removed_file() -> None:
    config_path().unlink()


def _half_written() -> None:
    config_path().write_text('{"profiles": [', encoding="utf-8")


def _not_utf8() -> None:
    config_path().write_bytes(b"\xff\xfe\x00")


def _bytes_now() -> "bytes | None":
    path = config_path()
    return path.read_bytes() if path.exists() else None


@pytest.mark.parametrize(
    "change",
    [
        _hand_edit_elsewhere,
        # #390: a tray switch (_tray_switch) is no longer a change that
        # refuses; tests/test_save_after_tray_switch.py holds what it does now.
        _same_size_and_time,
        _removed_file,
        _half_written,
        _not_utf8,
    ],
)
def test_a_file_changed_since_it_was_read_is_reported_and_not_overwritten(
    monkeypatch: pytest.MonkeyPatch, change
) -> None:  # noqa: ANN001
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    change()
    changed = _bytes_now()

    assert editor.save() is False
    assert editor.save() is False

    assert _bytes_now() == changed
    assert editor.notice == CHANGED_NOTE
    assert editor.offer_reload is True
    assert editor.dirty is True
    assert editor.dial("polish") == "Hard"
    assert editor.addition(SWEDISH) == "Skriv Åsa med å."


def test_the_offer_to_reload_stays_while_the_user_goes_on_editing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    # #390: a tray switch no longer refuses, so the change that makes this save
    # refuse is a hand edit of another key.
    _hand_edit_elsewhere()
    editor.save()

    editor.set_dial("emoji", "Keep if spoken")

    assert editor.notice == CHANGED_NOTE
    assert editor.offer_reload is True


def test_reload_shows_the_file_as_it_is_and_the_next_save_goes_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    _put(_settings(_standard(), _formell(emoji=2), active_profile="Standard"))
    editor.save()

    assert editor.reload() is True

    assert editor.dirty is False
    assert editor.offer_reload is False
    assert editor.notice is None
    assert editor.profile.name == "Formell"
    assert editor.profile.active is False
    assert editor.dial("emoji") == "Add where they fit"
    editor.set_dial("polish", "Hard")
    assert editor.save() is True
    assert _on_disk()["active_profile"] == "Standard"
    assert _on_disk()["profiles"][1] == _formell(emoji=2, polish=3)


def test_a_reload_that_cannot_read_the_file_keeps_the_edits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    _half_written()
    editor.save()

    assert editor.reload() is False

    assert editor.dial("polish") == "Hard"
    assert editor.dirty is True
    assert editor.offer_reload is True
    assert "still here" in editor.notice
    assert "could not be read as settings" in editor.notice


def test_discarding_after_the_file_changed_shows_the_new_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    _put(_settings(_standard(), _formell(emoji=2)))
    editor.save()
    editor.request_profile(0)

    editor.answer(DISCARD)

    assert editor.profile.name == "Standard"
    assert editor.notice is None
    assert editor.offer_reload is False
    editor.request_profile(1)
    assert editor.dial("emoji") == "Add where they fit"


# ---------------------------------------------------------------------------
# A write that fails
# ---------------------------------------------------------------------------


def test_a_failed_write_is_reported_and_the_edits_stay(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    before = _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    replace = os.replace

    def no_room(*_args) -> None:  # noqa: ANN002
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(config_module.os, "replace", no_room)
    with caplog.at_level(logging.ERROR):
        assert editor.save() is False

    assert config_path().read_bytes() == before
    assert [p.name for p in config_path().parent.iterdir()] == ["config.json"]
    assert "Not saved" in editor.notice
    assert "No space left on device" in editor.notice
    assert editor.offer_reload is False
    assert editor.dirty is True
    assert editor.dial("polish") == "Hard"
    assert editor.addition(SWEDISH) == "Skriv Åsa med å."
    assert "was not saved" in caplog.text

    monkeypatch.setattr(config_module.os, "replace", replace)
    assert editor.save() is True
    assert _on_disk()["profiles"][1]["polish"] == 3


def test_words_that_cannot_be_written_are_a_failed_save_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Half a character, which UTF-8 cannot hold: not an ``OSError``."""
    before = _put(_settings())
    _, editor = _opened(monkeypatch)
    editor.set_addition(SWEDISH, "\ud800")

    assert editor.save() is False

    assert config_path().read_bytes() == before
    assert [p.name for p in config_path().parent.iterdir()] == ["config.json"]
    assert "Not saved" in editor.notice
    assert editor.dirty is True


# ---------------------------------------------------------------------------
# The drawing, as far as its text can say
# ---------------------------------------------------------------------------


def test_guard_the_drawing_names_every_editor_call_a_click_needs() -> None:
    """A guard of presence, not proof of behaviour: it reads the drawing's
    source for the editor calls and the ``close-request`` signal, like
    ``tests/surfaces.py``.  That each click reaches the editor is proved by
    ``tests/test_profile_window_drawing_stubbed.py`` (#368)."""
    tree = ast.parse(DRAWING.read_text(encoding="utf-8"))
    asked = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "_editor"
    }
    signals = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "connect"
    }

    assert asked >= {
        "set_dial",
        "set_addition",
        "save",
        "reload",
        "answer",
        "request_profile",
        "close_requested",
    }
    assert "close-request" in signals


# ---------------------------------------------------------------------------
# With the tray's switch (#353): the two writers of one file
# ---------------------------------------------------------------------------


def test_a_tray_switch_after_the_window_read_the_file_is_not_saved_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # #390: Save used to be refused here and is now written, keeping the tray's
    # choice.  The name stays: the tray's switch is still not written over.
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    assert write_active_profile("Standard", path=config_path()) is True

    assert editor.save() is True

    assert editor.notice == SAVED_NOTE
    assert _on_disk()["active_profile"] == "Standard"
    assert _on_disk()["profiles"][1]["addition_swedish"] == "Skriv Åsa med å."
    assert _on_disk()["profiles"][1]["polish"] == 3
    assert editor.dirty is False


def test_a_tray_switch_during_a_save_waits_for_it_and_undoes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The switch starts when Save has read the file and not yet written it."""
    _put(_settings())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    path = config_path()
    write = config_module._write_atomically
    switches: "list[threading.Thread]" = []
    while_saving: dict = {}
    switched: list = []

    def switch_first(target: Path, payload: str) -> None:
        if not switches:
            before = path.read_bytes()
            switch = threading.Thread(
                target=lambda: switched.append(
                    write_active_profile("Standard", path=path)
                ),
                daemon=True,
            )
            switches.append(switch)
            switch.start()
            # Long enough to write, were nothing holding it back.
            switch.join(timeout=0.5)
            while_saving["waiting"] = switch.is_alive()
            while_saving["untouched"] = path.read_bytes() == before
        write(target, payload)

    monkeypatch.setattr(config_module, "_write_atomically", switch_first)

    saved = editor.save()
    switches[0].join(timeout=10)

    assert not switches[0].is_alive()
    assert while_saving == {"waiting": True, "untouched": True}
    assert saved is True
    assert switched == [True]
    assert _on_disk()["active_profile"] == "Standard"
    assert _on_disk()["profiles"][1] == _formell(
        polish=3, addition_swedish="Skriv Åsa med å."
    )


# ---------------------------------------------------------------------------
# What the close button's handler answers (#375)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("edited", [True, False], ids=["dirty", "clean"])
def test_a_close_request_keeps_the_window_up_only_to_ask(
    monkeypatch: pytest.MonkeyPatch, edited: bool
) -> None:
    """``True`` is the drawing's "keep the window up", ``False`` "let it
    hide"."""
    _put(_settings())
    _, editor = _opened(monkeypatch)
    if edited:
        _edit(editor)
    asked: "list[str | None]" = []

    keep_up = editor.close_requested(lambda: asked.append(editor.question))

    question = profile_edit.UNSAVED_QUESTION.format(name="Formell")
    assert keep_up is edited
    assert editor.question == (question if edited else None)
    assert asked == ([question] if edited else [])


def test_guard_the_drawings_close_handler_is_one_line_that_returns_the_editors_answer() -> None:
    """A guard of presence, not proof of behaviour: it reads the handler's
    text, so nothing in it may decide or turn the answer round.  That the
    handler passes the editor's answer on when run is proved by
    ``tests/test_profile_window_drawing_stubbed.py`` (#368)."""
    handler = next(
        node
        for node in ast.walk(ast.parse(DRAWING.read_text(encoding="utf-8")))
        if isinstance(node, ast.FunctionDef) and node.name == "_close_requested"
    )
    body = handler.body
    if ast.get_docstring(handler) is not None:
        body = body[1:]

    assert [ast.unparse(statement) for statement in body] == [
        "return self._editor.close_requested(self._draw_status)"
    ]


# ---------------------------------------------------------------------------
# The tray's opening while the drawing reads (#381)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "read, expected",
    [
        (lambda editor: editor.profile.name, "Formell"),
        (lambda editor: editor.lock_note, None),
        (lambda editor: editor.dial("emoji"), "Add where they fit"),
        (lambda editor: editor.addition(ENGLISH), "Spell it Tersio."),
    ],
    ids=["profile", "lock_note", "dial", "addition"],
)
def test_a_read_during_an_opening_sees_one_reading(
    monkeypatch: pytest.MonkeyPatch, read, expected
) -> None:  # noqa: ANN001
    """The tray's thread is held when it has put the first of the position and
    the reading in place and not the second.  A profile added above the one
    shown puts the new position past the end of the old list."""
    _put(_settings())
    window, editor = _opened(monkeypatch)
    other = {**_standard(), "name": "Annan"}
    _put(_settings(_standard(), other, _formell(emoji=2)))
    between = threading.Event()
    go_on = threading.Event()
    tray_thread = threading.Thread(target=window.open, daemon=True)
    set_attribute = ProfileEditor.__setattr__

    def hold_after_the_first(self, name: str, value) -> None:  # noqa: ANN001
        set_attribute(self, name, value)
        if (
            name in ("content", "chosen")
            and threading.current_thread() is tray_thread
            and not between.is_set()
        ):
            between.set()
            go_on.wait(timeout=10)

    monkeypatch.setattr(ProfileEditor, "__setattr__", hold_after_the_first)
    seen: list = []

    def click() -> None:
        try:
            seen.append(read(editor))
        except Exception as exc:  # noqa: BLE001 — asserted on below
            seen.append(exc)

    drawing_thread = threading.Thread(target=click, daemon=True)
    tray_thread.start()
    try:
        assert between.wait(timeout=10)
        drawing_thread.start()
        # Long enough to answer, were nothing holding it back.
        drawing_thread.join(timeout=0.5)
    finally:
        go_on.set()
    tray_thread.join(timeout=10)
    drawing_thread.join(timeout=10)

    assert not tray_thread.is_alive()
    assert seen == [expected]
