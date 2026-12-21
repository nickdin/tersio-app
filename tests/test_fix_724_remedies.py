"""Only setup's own remedies get the clickable *Set up cleanup…* (GitHub issue #724).

A locked keyring, a wrong ``cleanup_provider`` or ``cleanup_address`` and a
missing library are not repaired by setup, so their line stays the greyed
statement naming their own fix.
"""

from __future__ import annotations

import asyncio

import pytest

from desktops import FakeTerminal
from test_tray_set_up_cleanup import _tray
from tersio import road, tray
from tersio.cleanup import (
    REMEDY_ADDRESS,
    REMEDY_PROVIDER,
    REMEDY_UNLOCK,
    CleanupUnavailable,
    remedy_own_server_password,
    remedy_setup,
)

NOT_SETUPS = [
    pytest.param(REMEDY_UNLOCK, id="locked-keyring"),
    pytest.param(REMEDY_PROVIDER, id="provider"),
    pytest.param(REMEDY_ADDRESS, id="address"),
    pytest.param(road.missing_library_remedy(), id="missing-library"),
    pytest.param(
        "Unlock the desktop keyring (or start its service), then dictate again",
        id="own-server-password-store-locked",
    ),
]


@pytest.mark.parametrize("remedy", NOT_SETUPS)
def test_a_remedy_setup_cannot_repair_keeps_its_greyed_line(remedy: str) -> None:
    """Break: the clickable line is shown for every remedy, so a locked
    keyring's tray line sends the user to the command that fails the same way."""
    obj, _, state = _tray(FakeTerminal())
    asyncio.run(state.record(CleanupUnavailable("why", remedy)))

    entries = [item for item in obj.menu() if item.id == tray.CLEANUP_ITEM]

    assert [(e.label, e.enabled) for e in entries] == [
        (tray.cleanup_off_label(remedy), False)
    ]
    assert tray.SET_UP_CLEANUP_LABEL not in [item.label for item in obj.menu()]


@pytest.mark.parametrize("remedy", NOT_SETUPS)
def test_clicking_the_greyed_line_of_such_a_remedy_opens_no_terminal(remedy: str) -> None:
    """Break: the click handler runs setup whatever the remedy."""
    terminal = FakeTerminal()
    obj, _, state = _tray(terminal)
    asyncio.run(state.record(CleanupUnavailable("why", remedy)))

    asyncio.run(obj.clicked(tray.CLEANUP_ITEM))

    assert terminal.calls == []


@pytest.mark.parametrize(
    "remedy",
    [
        pytest.param(remedy_setup(), id="no-key"),
        pytest.param(
            f"{remedy_own_server_password()} (for the server at http://x), then dictate again",
            id="own-server-password",
        ),
    ],
)
def test_setups_own_remedies_still_get_the_clickable_line(remedy: str) -> None:
    """Break: the narrowing goes too far and hides the button where setup helps."""
    obj, _, state = _tray(FakeTerminal())
    asyncio.run(state.record(CleanupUnavailable("why", remedy)))

    first = obj.menu()[0]

    assert (first.label, first.enabled) == (tray.SET_UP_CLEANUP_LABEL, True)
