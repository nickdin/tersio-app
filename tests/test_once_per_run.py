"""The once-per-run card budget shared by the log and the audio store (GitHub issue #596).

The first three tests are of :class:`tersio.emplog._OncePerRun` itself.  The
rest go through the five functions that each spend one budget, so they hold
whatever the budgets are made of: two budgets for the log, three for the audio
store.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable

import pytest

from tersio import audiostore, emplog

Notify = Callable[[str], None]

#: Each of the five budgets: a way to spend it, the logger its lines go under,
#: and how its error line begins.
BUDGETS: dict[str, tuple[Callable[[Notify], None], str, str]] = {
    "log write": (
        lambda notify: emplog._handle_write_error(OSError("full"), notify),
        "tersio.emplog",
        "empirics: the entry could not be written: ",
    ),
    "log not private": (
        lambda notify: emplog._announce_loose(
            Path("/nowhere/log"), None, OSError("no"), notify
        ),
        "tersio.emplog",
        "empirics: /nowhere/log could not be made private ",
    ),
    "audio write": (
        lambda notify: audiostore._handle_write_error(OSError("full"), notify),
        "tersio.audiostore",
        "audio store: the audio could not be kept: ",
    ),
    "audio cleanup": (
        lambda notify: audiostore._handle_prune_error("read-only", notify),
        "tersio.audiostore",
        "audio store: the old audio could not be cleared: ",
    ),
    "audio not private": (
        lambda notify: audiostore._announce_loose(
            Path("/nowhere/audio"), None, OSError("no"), notify
        ),
        "tersio.audiostore",
        "audio store: /nowhere/audio could not be made private ",
    ),
}


@pytest.fixture(autouse=True)
def _unspent() -> None:
    emplog.reset_first_error_flag()
    audiostore.reset_first_error_flag()


def test_a_caller_with_no_notifier_spends_nothing() -> None:
    """Red if a call with ``notify=None`` takes the budget."""
    once = emplog._OncePerRun("empirics")
    shown: list[str] = []

    once.notify(None, "nobody is listening")
    once.notify(shown.append, "the card")

    assert shown == ["the card"]


def test_a_callback_that_calls_back_in_returns() -> None:
    """Red if the callback runs under the lock: the inner call never comes back."""
    once = emplog._OncePerRun("empirics")
    shown: list[str] = []

    def notify(message: str) -> None:
        shown.append(message)
        once.notify(notify, "from inside the card")

    # On a thread of its own, so a deadlock fails the test instead of the run.
    caller = threading.Thread(
        target=once.notify, args=(notify, "the card"), daemon=True
    )
    caller.start()
    caller.join(timeout=5)

    assert not caller.is_alive()
    assert shown == ["the card"]


def test_a_callback_that_raises_is_logged_and_has_spent_the_budget(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Red if the exception gets out, goes unlogged or unprefixed, or the
    budget is handed back."""
    once = emplog._OncePerRun("audio store")
    shown: list[str] = []

    def broken(message: str) -> None:
        raise RuntimeError("no notification service")

    with caplog.at_level(logging.ERROR):
        once.notify(broken, "the card")
    once.notify(shown.append, "the card again")

    [line] = [record.getMessage() for record in caplog.records]
    assert line.startswith("audio store: the notify callback raised: ")
    assert "no notification service" in line
    assert shown == []


@pytest.mark.parametrize("spent_first", BUDGETS)
def test_spending_one_budget_leaves_the_other_four(spent_first: str) -> None:
    """Red if any two of the five share a budget."""
    shown: list[str] = []
    BUDGETS[spent_first][0](shown.append)
    assert len(shown) == 1

    for name, (spend, _, _) in BUDGETS.items():
        if name == spent_first:
            continue
        cards: list[str] = []
        spend(cards.append)
        assert len(cards) == 1, f"{spent_first!r} used up {name!r}"


@pytest.mark.parametrize("name", BUDGETS)
def test_the_error_is_logged_every_time_and_before_the_one_card(
    name: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Red if the card comes before the line, a spent budget silences the line,
    or a raising callback is reported under another module's name."""
    spend, logger_name, begins = BUDGETS[name]
    lines_when_shown: list[int] = []

    def broken(message: str) -> None:
        lines_when_shown.append(len(caplog.records))
        raise RuntimeError("no notification service")

    with caplog.at_level(logging.ERROR):
        spend(broken)
        spend(broken)

    assert lines_when_shown == [1]
    assert [record.name for record in caplog.records] == [logger_name] * 3
    first, raised, again = [record.getMessage() for record in caplog.records]
    assert first.startswith(begins)
    assert raised.startswith(
        begins.split(":")[0] + ": the notify callback raised: "
    )
    assert again.startswith(begins)
