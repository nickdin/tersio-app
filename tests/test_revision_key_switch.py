"""The revision key's switch (GitHub issues #629 and #640).

``revision_key`` decides whether the revision key is registered at all, in one
place — :func:`tersio.shortcuts.registered_shortcuts` — which the daemon and
the Hyprland line printer both ask.  It was off by default while the revision
prompt went through its bench (spec #624 § Further Notes: "not released before
it passes"); #640 released the revision and turned the default on.  Off, a
machine that held the four keys before the revision existed is asked for
nothing new: nothing is bound, so KDE opens no Shortcuts window.  On, the same
machine binds all five in one call.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_hotkey_shortcuts import FakePortal, _start

from tersio import daemon, shortcuts
from tersio.config import Config
from tersio.desktop.hyprland import __main__ as printer

FOUR = [
    shortcuts.SHORTCUT_ID,
    shortcuts.SHORTCUT_ID_RAW,
    shortcuts.SHORTCUT_ID_MARK,
    shortcuts.SHORTCUT_ID_TRANSLATE,
]


def _config(*, on: bool) -> Config:
    cfg = Config._defaults()
    cfg.revision_key = on
    return cfg


def test_by_default_the_daemon_claims_all_five_keys() -> None:
    """Breaks if the default is off again (#640 released the revision), or if
    the default set leaves the revision key out or puts it out of order."""
    assert Config._defaults().revision_key is True
    assert [s.id for s in daemon._shortcuts_from(Config._defaults())] == [
        *FOUR,
        shortcuts.SHORTCUT_ID_REVISE,
    ]


def test_turned_on_the_daemon_claims_all_five_with_the_configured_key() -> None:
    """Breaks if turning the switch on does not add the revision key, adds it
    out of order, or loses ``hotkey_revise``."""
    cfg = _config(on=True)
    cfg.hotkey_revise = "F8"

    claimed = daemon._shortcuts_from(cfg)

    assert [s.id for s in claimed] == [*FOUR, shortcuts.SHORTCUT_ID_REVISE]
    assert claimed[-1].trigger == "F8"


def test_a_machine_holding_the_four_old_keys_is_asked_for_nothing_while_off() -> None:
    """A user who turned the key off.  Breaks if the switch-off set still
    contains the revision key: the desktop would find it missing and bind,
    which on KDE opens the Shortcuts window at every start."""
    portal = FakePortal(registered=set(FOUR))

    _start(portal, shortcuts=daemon._shortcuts_from(_config(on=False)))

    assert [m for m, _ in portal.calls if m == "BindShortcuts"] == []


def test_turned_on_the_same_machine_binds_all_five_in_one_call() -> None:
    """Breaks if turning the key on binds the revision key alone, which would
    delete the other four (``BindShortcuts`` replaces the whole set)."""
    portal = FakePortal(registered=set(FOUR))

    _start(portal, shortcuts=daemon._shortcuts_from(_config(on=True)))

    assert portal.bound_ids == [*FOUR, shortcuts.SHORTCUT_ID_REVISE]
    assert len([m for m, _ in portal.calls if m == "BindShortcuts"]) == 1


@pytest.mark.parametrize("on", [False, True], ids=["off", "on"])
def test_the_hyprland_lines_follow_the_switch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], on: bool
) -> None:
    """Breaks if the printer builds its own set: it would print a line for a key
    the daemon does not claim, or leave out one it does."""
    cfg = _config(on=on)
    monkeypatch.setattr(printer.Config, "load", classmethod(lambda cls, *a: cfg))  # noqa: ARG005

    assert printer.main([]) == 0
    out = capsys.readouterr().out

    assert (shortcuts.SHORTCUT_ID_REVISE in out) is on
    for shortcut_id in FOUR:
        assert shortcut_id in out


@pytest.mark.parametrize("written", ['"true"', "1", '"yes"'])
def test_a_value_that_is_not_a_real_boolean_gives_the_default(
    tmp_path: Path, written: str
) -> None:
    """Breaks if ``revision_key`` is left out of the boolean check: ``"true"``
    in quotes, ``1`` or ``"yes"`` would then be kept as written, not as the
    real ``True`` the default is."""
    path = tmp_path / "config.json"
    path.write_text('{"revision_key": ' + written + "}", encoding="utf-8")

    assert Config.load(path).revision_key is True


def test_a_real_false_turns_it_off(tmp_path: Path) -> None:
    """Breaks if a written ``false`` is not honoured now that the default is
    on: the user could not turn the revision key off."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"revision_key": False}), encoding="utf-8")

    assert Config.load(path).revision_key is False


def test_a_real_true_turns_it_on(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"revision_key": True}), encoding="utf-8")

    assert Config.load(path).revision_key is True
