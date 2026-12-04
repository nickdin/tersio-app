"""Copying, renaming and deleting profiles in the window (GitHub issue #355).

Driven through :class:`tersio.profile_edit.ProfileEditor`, as
``tests/test_profile_window_edit.py`` drives editing.  What the file holds is
read as plain JSON: loading it would repair an ``active_profile`` that names
nothing, and hide exactly that mistake.
"""
from __future__ import annotations

import ast
import asyncio
import json
import threading
from pathlib import Path

import pytest

from tersio import config as config_module
from tersio import profile_edit, tray
from tersio.cleanup import SWEDISH
from tersio.config import (
    Config,
    LockedProfile,
    config_path,
    renamed_profile_entries,
    write_active_profile,
    write_profiles,
)
from tersio.profile_edit import (
    ANSWER_FIRST,
    CHANGED_NOTE,
    COPIED_NOTE,
    DELETE,
    DELETE_ANSWERS,
    DELETED_NOTE,
    KEEP,
    NAME_EMPTY,
    NAME_TAKEN,
    RENAME_NOTE,
    RENAMED_NOTE,
    SAVE,
    SAVE_FIRST,
)
from test_profile_window_edit import (
    DRAWING,
    _formell,
    _on_disk,
    _opened,
    _put,
    _settings,
    _standard,
)


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test here may read or write the user's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


def _names() -> "list[str]":
    return [entry["name"] for entry in _on_disk()["profiles"]]


def _without_id(entry: dict) -> dict:
    """*entry* as it is without the identity a copy is given (#385)."""
    return {key: value for key, value in entry.items() if key != "id"}


def _three(**changed) -> dict:  # noqa: ANN003
    """Standard, Formell (active) and Kort."""
    return _settings(
        _standard(), _formell(), _formell(name="Kort", polish=0), **changed
    )


def _delete(editor) -> None:  # noqa: ANN001
    assert editor.request_delete() is True
    editor.answer(DELETE)


# ---------------------------------------------------------------------------
# Copy
# ---------------------------------------------------------------------------


def test_a_copy_of_standard_is_editable_and_has_standards_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _settings()
    _put(before)
    _, editor = _opened(monkeypatch, index=0)

    assert editor.copy("Min") is True

    written = _on_disk()
    assert written["profiles"][:2] == before["profiles"]
    # A copy always gets a fresh id (#385); the rest is Standard's own values.
    assert _without_id(written["profiles"][2]) == {**_standard(), "name": "Min"}
    assert written["active_profile"] == "Formell"
    assert editor.profile.name == "Min"
    assert editor.profile.locked is False
    assert editor.notice == COPIED_NOTE.format(name="Min")
    editor.set_dial("polish", "Hard")
    assert editor.save() is True
    assert _on_disk()["profiles"][2]["polish"] == 3
    assert _on_disk()["profiles"][0] == _standard()


def test_a_copy_takes_all_five_dials_both_additions_and_unknown_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _formell(emoji=2, colour="blue")
    _put(_settings(_standard(), source, a_key_from_later=[1]))
    _, editor = _opened(monkeypatch)

    assert editor.copy("  Kopia  ") is True

    # A copy always gets a fresh id (#385); every other key comes across.
    assert _without_id(_on_disk()["profiles"][2]) == {**source, "name": "Kopia"}
    assert _on_disk()["a_key_from_later"] == [1]


@pytest.mark.parametrize(
    "settings",
    [
        {"sounds": False},
        {"profiles": [_formell()], "active_profile": "Standard"},
    ],
    ids=["no profiles key", "no Standard entry"],
)
def test_a_copy_of_a_standard_the_file_does_not_spell_out(
    monkeypatch: pytest.MonkeyPatch, settings: dict
) -> None:
    """The file then holds that Standard too, so that the next load finds the
    active profile and has nothing to repair."""
    _put(settings)
    _, editor = _opened(monkeypatch)
    assert editor.profile.name == "Standard"

    assert editor.copy("Min") is True

    entries = _on_disk()["profiles"]
    assert entries[0] == _standard()
    # A copy always gets a fresh id (#385); Standard's own entry has none.
    assert _without_id(entries[-1]) == {**_standard(), "name": "Min"}
    assert Config.load().repairs == []


@pytest.mark.parametrize(
    "name, reason",
    [
        ("", NAME_EMPTY),
        ("   ", NAME_EMPTY),
        ("Kort", NAME_TAKEN.format(name="Kort")),
        (" Kort ", NAME_TAKEN.format(name="Kort")),
        ("Standard", NAME_TAKEN.format(name="Standard")),
    ],
    ids=["empty", "spaces", "taken", "taken with spaces", "Standard"],
)
@pytest.mark.parametrize("action", ["rename", "copy"])
def test_a_name_that_is_empty_or_taken_is_refused_with_its_reason(
    monkeypatch: pytest.MonkeyPatch, action: str, name: str, reason: str
) -> None:
    before = _put(_three())
    _, editor = _opened(monkeypatch)

    assert getattr(editor, action)(name) is False

    assert editor.notice == reason
    assert config_path().read_bytes() == before
    assert editor.profile.name == "Formell"


def test_standard_is_a_taken_name_where_the_window_lists_no_standard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _put(_settings(_formell()))
    _, editor = _opened(monkeypatch)

    assert editor.rename("Standard") is False

    assert editor.notice == NAME_TAKEN.format(name="Standard")
    assert config_path().read_bytes() == before


# ---------------------------------------------------------------------------
# Rename
# ---------------------------------------------------------------------------


def test_renaming_the_active_profile_moves_active_profile_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _three()
    _put(before)
    _, editor = _opened(monkeypatch)

    assert editor.rename(" Brev ") is True

    written = _on_disk()
    # A profile with no id gets a fresh one at Rename (#408).
    new_id = written["profiles"][1]["id"]
    assert written == {
        **before,
        "profiles": [
            _standard(),
            _formell(name="Brev", id=new_id),
            _formell(name="Kort", polish=0),
        ],
        "active_profile": "Brev",
    }
    assert editor.profile.name == "Brev"
    assert editor.profile.active is True


def test_renaming_another_profile_leaves_active_profile_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_three())
    _, editor = _opened(monkeypatch, index=2)

    assert editor.rename("Brev") is True

    assert _names() == ["Standard", "Formell", "Brev"]
    assert _on_disk()["active_profile"] == "Formell"
    assert editor.profile.name == "Brev"


def test_of_two_profiles_with_one_name_renaming_the_second_keeps_the_first_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_standard(), _formell(), _formell(polish=0)))
    _, editor = _opened(monkeypatch, index=2)

    assert editor.rename("Brev") is True

    assert _names() == ["Standard", "Formell", "Brev"]
    assert _on_disk()["profiles"][2]["polish"] == 0
    assert _on_disk()["active_profile"] == "Formell"


def test_a_rename_says_where_the_old_dictations_stay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_three())
    _, editor = _opened(monkeypatch)
    assert editor.rename_note == RENAME_NOTE
    assert "old name" in RENAME_NOTE

    assert editor.rename("Brev") is True

    assert editor.notice == RENAMED_NOTE.format(name="Brev")
    assert RENAME_NOTE in editor.notice


def test_renaming_to_the_name_it_has_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _put(_three())
    _, editor = _opened(monkeypatch)

    assert editor.rename("Formell") is True

    assert config_path().read_bytes() == before


# ---------------------------------------------------------------------------
# Standard
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "action",
    [lambda editor: editor.rename("Brev"), lambda editor: editor.request_delete()],
    ids=["rename", "delete"],
)
def test_the_editor_refuses_to_rename_or_delete_standard(
    monkeypatch: pytest.MonkeyPatch, action
) -> None:  # noqa: ANN001
    before = _put(_three())
    _, editor = _opened(monkeypatch, index=0)

    with pytest.raises(LockedProfile):
        action(editor)

    assert editor.can_rename_and_delete is False
    assert editor.rename_note is None
    assert editor.question is None
    assert editor.answer(DELETE) is False
    assert config_path().read_bytes() == before


def test_a_yes_to_a_delete_asked_of_another_profile_does_not_reach_standard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _put(_three())
    _, editor = _opened(monkeypatch)
    assert editor.request_delete() is True

    assert editor.request_profile(0) is True
    assert editor.question is None
    editor.answer(DELETE)

    assert config_path().read_bytes() == before


def test_the_writer_refuses_standard_renamed_by_any_other_road() -> None:
    """A guard: the writer refused this before #355."""
    before = _put(_three())
    read_as = before.decode("utf-8")
    entries = json.loads(read_as)["profiles"]
    entries[0] = {**entries[0], "name": "Brev"}

    with pytest.raises(LockedProfile):
        write_profiles(entries, read_as=read_as)

    assert config_path().read_bytes() == before


@pytest.mark.parametrize("which", ["rename", "delete"])
def test_the_writer_refuses_what_the_builders_make_of_standard(which: str) -> None:
    before = _put(_three())
    read_as = before.decode("utf-8")
    if which == "rename":
        entries = renamed_profile_entries(read_as, "Standard", 0, "Brev")
    else:
        entries = config_module.deleted_profile_entries(read_as, "Standard", 0)

    with pytest.raises(LockedProfile):
        write_profiles(entries, read_as=read_as, keep_standard=True)

    assert config_path().read_bytes() == before


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------


def test_delete_asks_first_and_writes_nothing_until_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _put(_three())
    _, editor = _opened(monkeypatch)

    assert editor.request_delete() is True

    assert editor.question == "Delete Formell?"
    assert editor.answers == DELETE_ANSWERS
    assert config_path().read_bytes() == before

    assert editor.answer(KEEP) is False
    assert editor.question is None
    assert config_path().read_bytes() == before


def test_deleting_the_active_profile_leaves_standard_active_everywhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In the file, in the window and on the tray's menu."""
    before = _three()
    _put(before)
    _, editor = _opened(monkeypatch)

    _delete(editor)

    assert _on_disk() == {
        **before,
        "profiles": [_standard(), _formell(name="Kort", polish=0)],
        "active_profile": "Standard",
    }
    assert editor.profile.name == "Standard"
    assert [(p.name, p.tags) for p in editor.content.profiles] == [
        ("Standard", ("active", "locked")),
        ("Kort", ()),
    ]
    assert editor.notice == DELETED_NOTE.format(name="Formell")

    menu = tray.Tray(
        pause=tray.Pause(),
        stop=lambda: None,
        profiles=tray.ProfileList(config_path()),
    )
    asyncio.run(menu.menu_opening())
    assert [i.label for i in menu.menu() if i.label.startswith("Profile: ")] == [
        "Profile: Standard (active)",
        "Profile: Kort",
    ]


def test_deleting_another_profile_keeps_the_active_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_three())
    _, editor = _opened(monkeypatch, index=2)

    _delete(editor)

    assert _names() == ["Standard", "Formell"]
    assert _on_disk()["active_profile"] == "Formell"
    assert editor.profile.name == "Formell"


def test_deleting_the_active_profile_where_the_file_has_no_standard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_formell(), _formell(name="Kort")))
    _, editor = _opened(monkeypatch)

    _delete(editor)

    assert _on_disk()["active_profile"] == "Standard"
    assert _names() == ["Standard", "Kort"]
    assert Config.load().repairs == []


def test_a_tray_switch_to_a_profile_before_the_yes_is_not_deleted_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_three())
    _, editor = _opened(monkeypatch, index=2)
    assert editor.request_delete() is True
    write_active_profile("Kort", path=config_path())
    switched = config_path().read_bytes()

    editor.answer(DELETE)

    assert editor.notice == CHANGED_NOTE
    assert config_path().read_bytes() == switched


# ---------------------------------------------------------------------------
# One write, the same check as Save, from the next dictation
# ---------------------------------------------------------------------------

ACTIONS = {
    "copy": lambda editor: editor.copy("Brev"),
    "rename": lambda editor: editor.rename("Brev"),
    "delete": _delete,
}


@pytest.mark.parametrize("action", ACTIONS)
def test_a_file_changed_on_disk_stops_the_action_and_offers_reload(
    monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    _put(_three())
    _, editor = _opened(monkeypatch)
    changed = _put(_three(sounds=False))

    ACTIONS[action](editor)

    assert editor.notice == CHANGED_NOTE
    assert editor.offer_reload is True
    assert config_path().read_bytes() == changed
    assert editor.profile.name == "Formell"


@pytest.mark.parametrize("action", ACTIONS)
def test_a_write_that_fails_is_said_and_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    before = _put(_three())
    _, editor = _opened(monkeypatch)

    def full_disk(path: Path, payload: str) -> None:
        raise OSError("no space left on device")

    monkeypatch.setattr(config_module, "_write_atomically", full_disk)

    ACTIONS[action](editor)

    assert "Nothing was changed" in editor.notice
    assert "no space left on device" in editor.notice
    assert config_path().read_bytes() == before
    assert editor.profile.name == "Formell"


@pytest.mark.parametrize(
    "action, name, polish",
    [("rename", "Brev", 2), ("delete", "Standard", 1)],
)
def test_the_next_dictations_reread_takes_the_action(
    monkeypatch: pytest.MonkeyPatch, action: str, name: str, polish: int
) -> None:
    _put(_three())
    running = Config.load()
    _, editor = _opened(monkeypatch)

    ACTIONS[action](editor)
    running.reread_profiles()

    assert running.get_active_profile().name == name
    assert running.get_active_profile().polish == polish


@pytest.mark.parametrize(
    "action, expected_active", [("rename", "Brev"), ("delete", "Standard")]
)
def test_the_profiles_and_active_profile_are_one_write_a_tray_switch_waits_for(
    monkeypatch: pytest.MonkeyPatch, action: str, expected_active: str
) -> None:
    """A switch starts as the action is about to write.  At the first write the
    file must already be complete, and the switch comes after it."""
    _put(_three())
    _, editor = _opened(monkeypatch)
    path = config_path()
    write = config_module._write_atomically
    switches: "list[threading.Thread]" = []
    writes: "list[tuple[str, dict]]" = []
    waiting: list = []

    def switch_first(target: Path, payload: str) -> None:
        if not switches:
            switch = threading.Thread(
                target=lambda: write_active_profile("Kort", path=path), daemon=True
            )
            switches.append(switch)
            switch.start()
            # Long enough to write, were nothing holding it back.
            switch.join(timeout=0.5)
            waiting.append(switch.is_alive())
        writes.append((threading.current_thread().name, json.loads(payload)))
        write(target, payload)

    monkeypatch.setattr(config_module, "_write_atomically", switch_first)

    ACTIONS[action](editor)
    switches[0].join(timeout=10)

    assert not switches[0].is_alive()
    assert waiting == [True]
    assert len(writes) == 2
    assert writes[0][1]["active_profile"] == expected_active
    assert "Formell" not in [p["name"] for p in writes[0][1]["profiles"]]
    assert _on_disk()["active_profile"] == "Kort"


# ---------------------------------------------------------------------------
# Unsaved edits and open questions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "action",
    [ACTIONS["copy"], ACTIONS["rename"], lambda editor: editor.request_delete()],
    ids=["copy", "rename", "delete"],
)
def test_an_action_waits_while_there_are_unsaved_edits(
    monkeypatch: pytest.MonkeyPatch, action
) -> None:  # noqa: ANN001
    before = _put(_three())
    _, editor = _opened(monkeypatch)
    editor.set_addition(SWEDISH, "nytt")

    assert action(editor) is False

    assert editor.notice == SAVE_FIRST.format(name="Formell")
    assert editor.question is None
    assert editor.addition(SWEDISH) == "nytt"
    assert config_path().read_bytes() == before


@pytest.mark.parametrize("action", ["copy", "rename"])
def test_an_action_waits_while_a_question_is_up(
    monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    before = _put(_three())
    _, editor = _opened(monkeypatch)
    assert editor.request_delete() is True

    assert ACTIONS[action](editor) is False

    assert editor.notice == ANSWER_FIRST
    assert editor.question == "Delete Formell?"
    assert config_path().read_bytes() == before


def test_an_answer_about_edits_does_not_answer_the_delete_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_three())
    _, editor = _opened(monkeypatch)
    assert editor.request_delete() is True

    with pytest.raises(ValueError):
        editor.answer(SAVE)

    assert editor.question == "Delete Formell?"


@pytest.mark.parametrize(
    "leave",
    [
        lambda window, editor: window.open(),
        lambda window, editor: editor.reload(),
        lambda window, editor: editor.request_close(),
        lambda window, editor: editor.set_dial("polish", "Hard"),
    ],
    ids=["opened again", "reload", "close", "edit"],
)
def test_the_delete_question_is_taken_back(
    monkeypatch: pytest.MonkeyPatch, leave
) -> None:  # noqa: ANN001
    before = _put(_three())
    window, editor = _opened(monkeypatch)
    assert editor.request_delete() is True

    leave(window, editor)
    editor.answer(DELETE)

    assert config_path().read_bytes() == before


# ---------------------------------------------------------------------------
# The drawing, as far as its text can say
# ---------------------------------------------------------------------------


def test_guard_the_drawing_names_the_three_actions_on_the_editor() -> None:
    """A guard of presence, not proof of behaviour: it reads the drawing's
    source for the editor's attribute names.  That Copy, Rename and Delete
    reach the editor when clicked is proved by
    ``tests/test_profile_window_drawing_stubbed.py`` (#368)."""
    asked = {
        node.attr
        for node in ast.walk(ast.parse(DRAWING.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "_editor"
    } | {
        node.attr
        for node in ast.walk(ast.parse(DRAWING.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "editor"
    }
    # Since #382 a redraw reads these from one snapshot of the editor, not
    # from the editor itself.
    read_from_a_snapshot = {
        node.attr
        for node in ast.walk(ast.parse(DRAWING.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "snap"
    }

    assert asked >= {"copy", "rename", "request_delete", "snapshot"}
    assert read_from_a_snapshot >= {
        "answers",
        "can_rename_and_delete",
        "rename_note",
    }
    assert profile_edit.COPY_LABEL == "Copy"
