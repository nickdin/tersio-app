"""Save, Rename and Delete after a switch from the tray (GitHub issue #390).

The tray's choice of profile rewrites ``active_profile`` in the settings file
(:func:`tersio.config.write_active_profile`).  The profile window read the file
before that, so its text no longer matched, and every Save was refused with the
offer to Reload, which drops the edits.  Now :func:`tersio.config.write_profiles`
compares the *parsed contents with ``active_profile`` removed*; when those are
equal the write goes ahead, keeps the ``active_profile`` the file holds now, and
applies a rename or delete against that one.

Anything else changed outside the window still refuses, word for word: the
golden ``tests/goldens/390-refusals-outside-the-window.txt`` was saved from the
code before this change and holds the whole of each refusal.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tersio.cleanup import SWEDISH
from tersio.config import config_path, write_active_profile
from tersio.profile_edit import CHANGED_NOTE, DELETE, SAVED_NOTE
from test_profile_window_edit import (
    _edit,
    _formell,
    _on_disk,
    _opened,
    _put,
    _settings,
    _standard,
)

GOLDEN = Path(__file__).parent / "goldens" / "390-refusals-outside-the-window.txt"


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test here may read or write the user's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


def _three(**changed) -> dict:  # noqa: ANN003
    """Standard, Formell and Kort, with Formell active unless *changed* says so."""
    return _settings(_standard(), _formell(), _formell(name="Kort"), **changed)


def _names() -> "list[str]":
    return [entry["name"] for entry in _on_disk()["profiles"]]


# ---------------------------------------------------------------------------
# The three scenarios the ticket names
# ---------------------------------------------------------------------------


def test_save_after_a_tray_switch_keeps_the_edits_and_the_trays_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_three())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    assert write_active_profile("Kort", path=config_path()) is True

    assert editor.save() is True

    assert editor.notice == SAVED_NOTE
    assert editor.offer_reload is False
    assert _on_disk()["profiles"][1]["addition_swedish"] == "Skriv Åsa med å."
    assert _on_disk()["profiles"][1]["polish"] == 3
    assert _on_disk()["active_profile"] == "Kort"


def test_save_after_a_tray_switch_to_another_profile_and_back_on_a_compact_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tray re-serialises the whole file, so a hand-written compact file's
    bytes change even when the choice ends where it began: comparing the raw
    text minus one value would still refuse it."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_three(), separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8",
    )
    _, editor = _opened(monkeypatch)
    _edit(editor)
    assert write_active_profile("Kort", path=path) is True
    assert write_active_profile("Formell", path=path) is True

    assert editor.save() is True

    assert _on_disk()["profiles"][1]["addition_swedish"] == "Skriv Åsa med å."
    assert _on_disk()["active_profile"] == "Formell"


def test_a_rename_after_a_tray_switch_to_the_renamed_profile_follows_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_three(active_profile="Standard"))
    _, editor = _opened(monkeypatch, index=1)
    assert editor.profile.name == "Formell"
    assert write_active_profile("Formell", path=config_path()) is True

    assert editor.rename("Brev") is True

    assert _names() == ["Standard", "Brev", "Kort"]
    assert _on_disk()["active_profile"] == "Brev"


# ---------------------------------------------------------------------------
# The same, for the other things the window writes
# ---------------------------------------------------------------------------


def test_a_rename_after_a_tray_switch_to_another_profile_keeps_that_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_three())
    _, editor = _opened(monkeypatch)
    write_active_profile("Kort", path=config_path())

    assert editor.rename("Brev") is True

    assert _names() == ["Standard", "Brev", "Kort"]
    assert _on_disk()["active_profile"] == "Kort"


def test_a_copy_after_a_tray_switch_keeps_the_trays_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_three())
    _, editor = _opened(monkeypatch)
    write_active_profile("Kort", path=config_path())

    assert editor.copy("Brev") is True

    assert _names() == ["Standard", "Formell", "Kort", "Brev"]
    assert _on_disk()["active_profile"] == "Kort"


def test_a_delete_after_a_tray_switch_to_another_profile_keeps_that_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Formell was active when the window read the file; the tray moved on to
    Kort; deleting Formell must not drag the choice back to Standard."""
    _put(_three())
    _, editor = _opened(monkeypatch)
    assert editor.request_delete() is True
    write_active_profile("Kort", path=config_path())

    editor.answer(DELETE)

    assert _names() == ["Standard", "Kort"]
    assert _on_disk()["active_profile"] == "Kort"


def test_deleting_the_profile_that_is_still_the_active_one_moves_to_standard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tray switch away and back leaves the file naming the profile the
    window read as active, and the delete's move still applies."""
    _put(_three())
    _, editor = _opened(monkeypatch)
    assert editor.request_delete() is True
    write_active_profile("Kort", path=config_path())
    write_active_profile("Formell", path=config_path())

    editor.answer(DELETE)

    assert _names() == ["Standard", "Kort"]
    assert _on_disk()["active_profile"] == "Standard"


def test_a_delete_of_the_profile_the_tray_switched_to_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The safety stays: the user would delete what the tray just chose, so
    nothing is written and the window offers to reload."""
    _put(_three())
    _, editor = _opened(monkeypatch, index=2)
    assert editor.profile.name == "Kort"
    assert editor.request_delete() is True
    write_active_profile("Kort", path=config_path())
    switched = config_path().read_bytes()

    editor.answer(DELETE)

    assert editor.notice == CHANGED_NOTE
    assert editor.offer_reload is True
    assert config_path().read_bytes() == switched


# ---------------------------------------------------------------------------
# Anything but active_profile still refuses, word for word
# ---------------------------------------------------------------------------


def _formell_dial_outside(entry: dict) -> None:
    entry["emoji"] = 2


def _formell_addition_outside(entry: dict) -> None:
    entry["addition_swedish"] = "Skrivet för hand i filen."


def _outside_dials() -> None:
    data = _on_disk()
    _formell_dial_outside(data["profiles"][1])
    _put(data)


def _outside_additions() -> None:
    data = _on_disk()
    _formell_addition_outside(data["profiles"][1])
    _put(data)


def _outside_engine() -> None:
    data = _on_disk()
    data["cleanup_provider"] = "openrouter"
    _put(data)


REFUSED_OUTSIDE = {
    "dials": _outside_dials,
    "additions": _outside_additions,
    "cleanup engine": _outside_engine,
}


def _refusals(monkeypatch: pytest.MonkeyPatch) -> str:
    """What Save answers, and leaves on disk, for each change made outside the
    window, as one text.  The golden was made from this, from the code before
    #390."""
    sections = []
    for label, change in REFUSED_OUTSIDE.items():
        _put(_three())
        _, editor = _opened(monkeypatch)
        _edit(editor)
        change()
        on_disk = config_path().read_text(encoding="utf-8")
        saved = editor.save()
        sections.append(
            f"== {label}\n"
            f"save returned: {saved}\n"
            f"notice: {editor.notice}\n"
            f"offer_reload: {editor.offer_reload}\n"
            f"dirty: {editor.dirty}\n"
            f"file untouched: {config_path().read_text(encoding='utf-8') == on_disk}\n"
            f"{on_disk}\n"
        )
    return "\n".join(sections)


def test_a_change_outside_the_window_refuses_whole_as_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _refusals(monkeypatch) == GOLDEN.read_text(encoding="utf-8")


@pytest.mark.parametrize("label", REFUSED_OUTSIDE)
def test_a_change_outside_the_window_refuses_even_after_a_tray_switch(
    monkeypatch: pytest.MonkeyPatch, label: str
) -> None:
    """The tray's write does not make another difference acceptable."""
    _put(_three())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    REFUSED_OUTSIDE[label]()
    write_active_profile("Kort", path=config_path())
    switched = config_path().read_bytes()

    assert editor.save() is False

    assert editor.notice == CHANGED_NOTE
    assert editor.offer_reload is True
    assert config_path().read_bytes() == switched


def test_a_value_that_only_looks_equal_still_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``true`` became ``1`` outside the window: equal in Python, a change in
    the file."""
    _put(_three())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    data = _on_disk()
    data["sounds"] = 1
    _put(data)
    write_active_profile("Kort", path=config_path())

    assert editor.save() is False

    assert editor.notice == CHANGED_NOTE


def test_a_file_left_half_written_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_three())
    _, editor = _opened(monkeypatch)
    _edit(editor)
    config_path().write_text('{"profiles": [', encoding="utf-8")

    assert editor.save() is False

    assert editor.notice == CHANGED_NOTE
    assert editor.offer_reload is True
    assert editor.addition(SWEDISH) == "Skriv Åsa med å."
    assert editor.dirty is True
