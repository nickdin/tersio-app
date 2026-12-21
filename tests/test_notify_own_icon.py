"""Every notice carries Tersio's own picture, not a theme's generic one (issue #687).

The icon of a card used to be a generic theme name -- ``audio-input-microphone``
from the notifier, ``dialog-warning`` from ``run.sh`` -- which each icon theme
draws its own way (a green music note on the laptop).  Both now send the app id,
``io.github.nickdin.Tersio``, the name ``./install.sh`` files the app icon under,
and the ``desktop-entry`` hint naming the same id.

The expected id is written out in full here, from the ticket, and never read
back from ``tersio.identity.APP_ID``: a test that took its expectation from the
code under test would pass whatever the code sent.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

# The run.sh sandbox is test_stale_environment's: the fixtures are imported so
# this file drives the same fake ``busctl`` without a second copy of it.
from test_notify import FakeBus, _body
from test_stale_environment import run_sh, tools  # noqa: F401

from tersio.identity import APP_ID
from tersio.notify import Notifier

OWN_ICON = "io.github.nickdin.Tersio"


def _raise(kind: str) -> FakeBus:
    bus = FakeBus()
    notifier = Notifier(bus)
    if kind == "say":
        asyncio.run(notifier.say("Cleanup was skipped"))
    else:
        asyncio.run(notifier.stay("Cleaned dictation is off"))
    return bus


@pytest.mark.parametrize("kind", ["say", "stay"])
def test_a_card_names_tersios_own_icon_and_the_desktop_entry(kind: str) -> None:
    """The break this forbids: the generic theme name put back as the icon, or the
    id sent on a ``say`` card and not on a ``stay`` card (or the other way round),
    or the ``desktop-entry`` hint left off one of them."""
    body = _body(_raise(kind))
    icon, hints = body[2], body[6]
    assert icon == OWN_ICON
    assert icon not in {"audio-input-microphone", "dialog-warning"}
    assert hints["desktop-entry"].signature == "s"
    assert hints["desktop-entry"].value == OWN_ICON


def test_the_id_the_notifier_sends_is_the_identitys_one_name() -> None:
    """The break this forbids: the id spelled a second time in ``notify.py`` and
    drifting from the identity.  The literal is the ticket's; ``APP_ID`` is read
    only to say the two agree."""
    assert APP_ID == OWN_ICON
    body = _body(_raise("say"))
    assert body[2] == APP_ID
    assert body[6]["desktop-entry"].value == APP_ID


def test_the_urgency_of_a_stay_card_is_still_there_beside_the_new_hint() -> None:
    """The break this forbids: the ``desktop-entry`` hint replacing the hints dict
    instead of joining it, which would drop the Critical urgency that keeps the
    card up on Omarchy (issue #100)."""
    hints = _body(_raise("stay"))[6]
    assert hints["urgency"].value == 2
    assert set(hints) == {"urgency", "desktop-entry"}


def test_a_say_card_keeps_no_urgency() -> None:
    """The break this forbids: urgency made Critical on a dictation's card while
    adding the hint.  Urgency stays as it was (issue #687, out of scope)."""
    assert set(_body(_raise("say"))[6]) == {"desktop-entry"}


def test_the_start_failure_card_names_the_same_icon_and_hint(run_sh) -> None:  # noqa: ANN001, F811
    """The break this forbids: ``run.sh`` keeping ``dialog-warning``, or sending
    the id as the icon but not as the ``desktop-entry`` hint.  The expected value
    is the ticket's literal, and ``APP_ID`` is read to say run.sh's copy of the
    id has not drifted from its one home."""
    run_sh.build_environment(recorded="3.14.2")
    result = run_sh.run(FAKE_RUNNING_VERSION="3.15")

    arguments = result.card_arguments[0]
    values = arguments[arguments.index("Notify") + 2:]
    icon = values[2]
    assert icon == OWN_ICON == APP_ID
    hints = values[values.index("desktop-entry"):values.index("desktop-entry") + 3]
    assert hints == ["desktop-entry", "s", OWN_ICON]


def _icon_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file() and p.name.startswith(OWN_ICON)]


def test_guard_the_start_failure_card_does_not_depend_on_the_icon_being_installed(run_sh) -> None:  # noqa: ANN001, F811
    """Guard (it holds on the base too): the card is the same, and still sent,
    whether or not ``./install.sh`` has filed the app icon.  The run is made twice
    with an icon search path of its own: once over folders holding no
    ``io.github.nickdin.Tersio`` icon, once over folders holding one (under the
    home's own data folder and under a system data folder), and the precondition
    of each run is checked on disk.  The break this forbids: ``run.sh`` holding
    the card back, failing, or changing its icon, because the icon file is
    missing.  The notification specification defines no error for an unknown icon
    name, so none is expected; whether a real service draws a missing icon is a
    hand-drive."""
    run_sh.build_environment(recorded="3.14.2")
    bare = run_sh.root / "bare"
    (bare / "home").mkdir(parents=True)
    (bare / "share").mkdir()
    stocked = run_sh.root / "stocked"
    for place in (stocked / "home" / ".local" / "share", stocked / "share"):
        folder = place / "icons" / "hicolor" / "scalable" / "apps"
        folder.mkdir(parents=True)
        (folder / f"{OWN_ICON}.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    assert _icon_files(bare) == [], "the bare run has no icon anywhere"
    assert len(_icon_files(stocked)) == 2, "the stocked run has the icon in both places"

    sent = [0]  # cards the fake busctl has logged so far; its log accumulates

    def card_with(world: Path, icons: int) -> tuple[list[str], str, int]:
        assert len(_icon_files(world)) == icons, "the run's own world holds what it should"
        before = sent[0]
        result = run_sh.run(
            FAKE_RUNNING_VERSION="3.15",
            HOME=str(world / "home"),
            XDG_DATA_HOME=str(world / "home" / ".local" / "share"),
            XDG_DATA_DIRS=str(world / "share"),
        )
        assert len(result.card_arguments) == before + 1, "one card was sent"
        sent[0] = len(result.card_arguments)
        return result.card_arguments[before], result.stderr, result.exit_code

    missing, missing_err, missing_exit = card_with(bare, 0)
    installed, installed_err, installed_exit = card_with(stocked, 2)

    assert missing == installed, "the card is the same with and without the icon"
    for arguments in (missing, installed):
        values = arguments[arguments.index("Notify") + 2:]
        assert values[2] == OWN_ICON, "and it names the icon either way"
    assert "No card was shown" not in missing_err + installed_err
    assert missing_exit == installed_exit == 1, "the start was refused, as before"
